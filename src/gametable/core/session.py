"""Verbindung zu einem Handy mit eigenem Sender-Task und begrenztem Puffer.

Zustandsnachrichten (lobby.state, game.view, game.spectate) überschreiben ihren noch nicht
gesendeten Vorgänger – die neueste gewinnt. Alle anderen Nachrichten werden der Reihe nach
gepuffert. Läuft der Puffer über, wird die Verbindung getrennt; der Client verbindet sich neu.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from fastapi import WebSocket

log = logging.getLogger(__name__)

COALESCE = {"lobby.state", "game.view", "game.spectate"}
MAX_PENDING = 100
CLOSE_REPLACED = 4001   # dasselbe Token hat sich in einem anderen Tab verbunden
CLOSE_OVERFLOW = 4002
CLOSE_LEFT = 4003       # Tisch verlassen oder entfernt worden – Client verbindet sich nicht neu


class Connection:
    def __init__(self, ws: WebSocket) -> None:
        self.ws = ws
        self.pid: str | None = None
        self._pending: list[list] = []      # [t, d], Reihenfolge bleibt erhalten
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self.closed = False

    def start(self) -> None:
        self._task = asyncio.create_task(self._send_loop())

    def send(self, t: str, d: dict | None = None) -> None:
        if self.closed:
            return
        if t in COALESCE:
            for item in self._pending:
                if item[0] == t:
                    item[1] = d
                    return
        if len(self._pending) >= MAX_PENDING:
            log.warning("Sende-Puffer voll (%s), trenne Verbindung", self.pid)
            asyncio.ensure_future(self.close(CLOSE_OVERFLOW))
            return
        self._pending.append([t, d])
        self._wake.set()

    async def _send_loop(self) -> None:
        try:
            while True:
                await self._wake.wait()
                self._wake.clear()
                batch, self._pending = self._pending, []
                for t, d in batch:
                    await self.ws.send_text(json.dumps({"t": t, "d": d}, separators=(",", ":")))
        except asyncio.CancelledError:
            raise
        except Exception:   # Verbindung weg; der Empfangs-Task räumt auf
            self.closed = True

    async def drain(self, timeout: float = 0.5) -> None:
        """Wartet kurz, bis alles gesendet ist (z. B. eine Fehlermeldung vor dem Schließen)."""
        deadline = asyncio.get_running_loop().time() + timeout
        while (self._pending or self._wake.is_set()) and not self.closed:
            if asyncio.get_running_loop().time() > deadline:
                return
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.01)   # letzter send_text darf noch abschließen

    async def close(self, code: int = 1000) -> None:
        if self.closed:
            return
        self.closed = True
        with contextlib.suppress(Exception):
            await self.ws.close(code)

    async def stop(self) -> None:
        self.closed = True
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
