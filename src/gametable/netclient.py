"""Netzwerk-Steuerung aus Sicht des core (ARCHITECTURE.md 7).

  SocketNetControl – spricht mit dem netd-Dienst über den Unix-Socket (Reconnect automatisch).
  LocalNetControl  – Zustandsautomat mit Fake-Backend im core-Prozess (Entwicklung, Simulator).
  NullNetControl   – Betrieb ohne netd: Zustand folgt der eigenen IP.
Der core läuft auch ohne netd weiter. Er startet, ohne auf das WLAN zu warten: Solange netd nichts meldet,
prüft er seine eigene Adresse laufend (keine Adresse = "verbindet", Statusanzeige „WLAN …“).
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
from abc import ABC, abstractmethod
from typing import Callable

from gametable.config import NetdConfig
from gametable.netproto import CONNECTING_KNOWN, ONLINE, NetState

log = logging.getLogger(__name__)

Listener = Callable[[NetState], None]
OwnIp = Callable[[], "str | None"]
OWN_IP_POLL_S = 2.0


class NetControl(ABC):
    def __init__(self) -> None:
        self.state = NetState()
        self.available = False          # netd erreichbar?
        self._listeners: set[Listener] = set()

    def subscribe(self, fn: Listener) -> None:
        self._listeners.add(fn)

    def _publish(self, state: NetState) -> None:
        self.state = state
        for fn in list(self._listeners):
            try:
                fn(state)
            except Exception:
                log.exception("Netzwerk-Listener fehlgeschlagen")

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    @abstractmethod
    async def command(self, cmd: str, **args) -> dict: ...


def own_state(own_ip: OwnIp) -> NetState:
    ip = own_ip()
    return NetState(mode=ONLINE if ip else CONNECTING_KNOWN, ip=ip)


class NullNetControl(NetControl):
    def __init__(self, own_ip: OwnIp = lambda: None, poll_s: float = OWN_IP_POLL_S) -> None:
        super().__init__()
        self.own_ip, self.poll_s = own_ip, poll_s
        self.state = own_state(own_ip)
        self.available = True
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._watch())

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(self.poll_s)
            state = own_state(self.own_ip)
            if state != self.state:
                self._publish(state)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def command(self, cmd: str, **args) -> dict:
        if cmd == "get_state":
            return {"ok": True, "state": self.state.to_dict()}
        if cmd == "get_scan":
            return {"ok": True, "scan": {"networks": [], "age_s": None}}
        return {"ok": False, "error": "Netzwerk-Verwaltung ist ausgeschaltet."}


class LocalNetControl(NetControl):
    """netd-Zustandsautomat im selben Prozess – für die Entwicklung mit dem Fake-Backend."""

    def __init__(self, cfg: NetdConfig, backend=None) -> None:
        super().__init__()
        from gametable.netd.fake import FakeBackend
        from gametable.netd.statemachine import NetService

        self.backend = backend or FakeBackend()
        self.service = NetService(self.backend, ap_ssid=cfg.ap_ssid, connect_timeout=cfg.connect_timeout_s,
                                  lost_timeout=cfg.lost_timeout_s, poll=1.0)
        self.service.subscribe(lambda st: self._publish(NetState(**st.to_dict())))
        self.state = NetState(**self.service.state.to_dict())
        self.available = True
        self._task: asyncio.Task | None = None
        self._restart_task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self.service.run())
        if hasattr(self.backend, "restart_requested"):
            self._restart_task = asyncio.create_task(self._watch_restart())

    async def _watch_restart(self) -> None:
        """Simulator: "Neustart" → Zustandsautomat beginnt von vorn."""
        while True:
            await self.backend.restart_requested.wait()
            self.backend.restart_requested.clear()
            if self._task:
                self._task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._task
            self._task = asyncio.create_task(self.service.run())

    async def stop(self) -> None:
        for t in (self._restart_task, self._task):
            if t:
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await t
        await self.service.stop()

    async def command(self, cmd: str, **args) -> dict:
        return self.service.command(cmd, args)

    def sim_event(self, name: str) -> bool:
        event = getattr(self.backend, "event", None)
        return bool(event and event(name))


class SocketNetControl(NetControl):
    def __init__(self, path: str, retry_s: float = 2.0, own_ip: OwnIp = lambda: None) -> None:
        super().__init__()
        # Bis netd antwortet, folgt der Zustand der eigenen IP (core läuft auch ohne netd)
        self.own_ip = own_ip
        self.state = own_state(own_ip)
        self.path = path
        self.retry_s = retry_s
        self._writer: asyncio.StreamWriter | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._ids = itertools.count(1)
        self._task: asyncio.Task | None = None
        self._warned = False

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _loop(self) -> None:
        while True:
            try:
                reader, self._writer = await asyncio.open_unix_connection(self.path)
                self.available = True
                self._warned = False
                log.info("Mit netd verbunden (%s)", self.path)
                while line := await reader.readline():
                    self._handle(json.loads(line))
            except (OSError, ValueError) as e:
                if not self._warned:
                    log.warning("netd nicht erreichbar (%s) – versuche es weiter", e)
                    self._warned = True
                state = own_state(self.own_ip)
                if state != self.state:
                    self._publish(state)
            finally:
                self.available = False
                self._writer = None
                for fut in self._pending.values():
                    if not fut.done():
                        fut.set_result({"ok": False, "error": "netd nicht erreichbar"})
                self._pending.clear()
            await asyncio.sleep(self.retry_s)

    def _handle(self, msg: dict) -> None:
        if msg.get("event") == "state":
            self._publish(NetState(**{k: v for k, v in msg["state"].items() if k in NetState.__dataclass_fields__}))
        elif (fut := self._pending.pop(msg.get("re"), None)) is not None and not fut.done():
            fut.set_result(msg)

    async def command(self, cmd: str, **args) -> dict:
        if self._writer is None:
            return {"ok": False, "error": "netd nicht erreichbar"}
        mid = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        self._writer.write((json.dumps({"id": mid, "cmd": cmd, **args}) + "\n").encode())
        try:
            return await asyncio.wait_for(fut, 5.0)
        except asyncio.TimeoutError:
            self._pending.pop(mid, None)
            return {"ok": False, "error": "netd antwortet nicht"}


def make_net_control(cfg: NetdConfig, own_ip: OwnIp = lambda: None) -> NetControl:
    if cfg.mode == "socket":
        return SocketNetControl(cfg.socket, own_ip=own_ip)
    if cfg.mode == "fake":
        return LocalNetControl(cfg)
    return NullNetControl(own_ip)
