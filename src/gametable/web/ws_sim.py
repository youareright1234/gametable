"""/sim/ws – Simulator-Verbindung.

Server → Sim: binär 0x01 | W | H | rgb… (Matrix) und 0x02 | 32 Bytes (Status),
Text-JSON für Ereignisse wie {"t": "sim.sound", …}.
Jeder Client hat einen eigenen Sender-Task; bei Anzeige-Daten gewinnt pro Typ die neueste,
damit ein langsamer Browser niemanden bremst. Ereignisse werden begrenzt gepuffert.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

log = logging.getLogger(__name__)


MAX_EVENTS = 50


class SimClient:
    def __init__(self) -> None:
        self._pending: dict[int, bytes] = {}
        self._events: list[str] = []
        self._wake = asyncio.Event()

    def push(self, msg: bytes) -> None:
        self._pending[msg[0]] = msg
        self._wake.set()

    def push_text(self, msg: str) -> None:
        if len(self._events) < MAX_EVENTS:   # zu langsamer Browser: Ereignisse verwerfen
            self._events.append(msg)
            self._wake.set()

    async def send_loop(self, ws: WebSocket) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            batch, self._pending = self._pending, {}
            events, self._events = self._events, []
            for msg in batch.values():
                await ws.send_bytes(msg)
            for text in events:
                await ws.send_text(text)


class SimHub:
    """Verteilt Anzeige-Daten an alle Simulator-Clients. publish() ist aus jedem Thread erlaubt."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._clients: set[SimClient] = set()
        self._latest: dict[int, bytes] = {}
        self._sticky: dict[str, str] = {}   # z. B. letzter sim.net-Zustand für neue Browser

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def detach(self) -> None:
        self._loop = None

    def publish(self, msg: bytes) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        with contextlib.suppress(RuntimeError):   # Loop wurde gerade beendet
            loop.call_soon_threadsafe(self._deliver, msg)

    def publish_text(self, msg: str, sticky: str | None = None) -> None:
        """Ereignis (JSON-Text) an alle Simulatoren, aus jedem Thread erlaubt.
        sticky: unter diesem Schlüssel merken und neuen Browsern sofort schicken."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(self._deliver_text, msg, sticky)

    def _deliver_text(self, msg: str, sticky: str | None = None) -> None:
        if sticky:
            self._sticky[sticky] = msg
        for client in self._clients:
            client.push_text(msg)

    def _deliver(self, msg: bytes) -> None:
        self._latest[msg[0]] = msg
        for client in self._clients:
            client.push(msg)

    def add_client(self) -> SimClient:
        client = SimClient()
        for msg in self._latest.values():   # neuer Browser sieht sofort den aktuellen Stand
            client.push(msg)
        for text in self._sticky.values():
            client.push_text(text)
        self._clients.add(client)
        return client

    def remove_client(self, client: SimClient) -> None:
        self._clients.discard(client)

    @property
    def client_count(self) -> int:
        return len(self._clients)


def create_router(hub: SimHub, on_message: Callable[[dict], None] | None = None) -> APIRouter:
    router = APIRouter()

    @router.websocket("/sim/ws")
    async def sim_ws(ws: WebSocket) -> None:
        await ws.accept()
        client = hub.add_client()
        sender = asyncio.create_task(client.send_loop(ws))
        log.info("Simulator verbunden (%d aktiv)", hub.client_count)
        try:
            while True:
                text = await ws.receive_text()   # z. B. {"t": "sim.net_event", "event": "wifi_lost"}
                try:
                    msg = json.loads(text)
                except ValueError:
                    continue
                if isinstance(msg, dict) and on_message is not None:
                    on_message(msg)
        except WebSocketDisconnect:
            pass
        finally:
            hub.remove_client(client)
            sender.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await sender
            log.info("Simulator getrennt (%d aktiv)", hub.client_count)

    return router
