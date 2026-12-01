"""Netzwerk-Zustandsautomat (ARCHITECTURE.md 7.1).

Boot → ConnectingKnown → Online, sonst Scanning → HotspotSetup. Im Hotspot: "Offline spielen",
"Neu scannen" oder "Mit WLAN verbinden". Online: Verbindung > lost_timeout weg → ConnectingKnown.
Kein automatischer Rückversuch im Offline-Modus (E5).

Alle Übergänge laufen nacheinander unter einem Lock. Befehle werden sofort beantwortet;
lange Aktionen laufen als Hintergrund-Task, ihr Fortschritt kommt über state-Ereignisse.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Callable

from gametable.netd.backend import WifiBackend
from gametable.netproto import (CONNECTING_KNOWN, CONNECTING_NEW, HOTSPOT_MODES, HOTSPOT_OFFLINE, HOTSPOT_SETUP,
                                ONLINE, SCANNING, InvalidInput, NetState, ScanResult, validate_psk,
                                validate_ssid)

log = logging.getLogger(__name__)

Listener = Callable[[NetState], None]


class NetService:
    def __init__(self, backend: WifiBackend, ap_ssid: str = "GameTable", connect_timeout: float = 30.0,
                 lost_timeout: float = 20.0, poll: float = 2.0) -> None:
        self.backend = backend
        self.connect_timeout = connect_timeout
        self.lost_timeout = lost_timeout
        self.poll = poll
        self.state = NetState(ap_ssid=ap_ssid)
        self.scan = ScanResult()
        self._scan_time: float | None = None
        self._listeners: set[Listener] = set()
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._lost_since: float | None = None

    # --- Beobachten -------------------------------------------------------------------
    def subscribe(self, fn: Listener) -> Callable[[], None]:
        self._listeners.add(fn)
        return lambda: self._listeners.discard(fn)

    def _set(self, mode: str, **fields) -> None:
        changed = self.state.mode != mode or any(getattr(self.state, k) != v for k, v in fields.items())
        self.state.mode = mode
        for k, v in fields.items():
            setattr(self.state, k, v)
        if changed:
            log.info("Netzwerk: %s %s", mode, {k: v for k, v in fields.items() if v is not None})
            for fn in list(self._listeners):
                try:
                    fn(self.state)
                except Exception:
                    log.exception("Netzwerk-Listener fehlgeschlagen")

    def scan_dict(self) -> dict:
        age = None if self._scan_time is None else round(time.monotonic() - self._scan_time)
        return {"networks": [n.to_dict() for n in self.scan.networks], "age_s": age}

    # --- Ablauf --------------------------------------------------------------------------
    async def run(self) -> None:
        async with self._lock:
            await self._connect_known()
        while True:
            await asyncio.sleep(self.poll)
            async with self._lock:
                if self.state.mode == ONLINE:
                    await self._watch_online()

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t

    async def _connect_known(self) -> None:
        self._set(CONNECTING_KNOWN, ssid=None, ip=None, error=None)
        st = await self.backend.status()
        if not (st.connected and st.ip):     # bestehende Verbindung nicht antasten
            await self.backend.reconnect_known()
            st = await self.backend.wait_connected(self.connect_timeout)
        if st is not None:
            self._lost_since = None
            self._set(ONLINE, ssid=st.ssid, ip=st.ip, error=None)
        else:
            await self._scan_and_hotspot()

    async def _scan_and_hotspot(self, error: str | None = None) -> None:
        self._set(SCANNING, ssid=None, ip=None, error=error)
        try:
            self.scan = ScanResult(await self.backend.scan())
            self._scan_time = time.monotonic()
        except Exception as e:
            log.warning("Scan fehlgeschlagen: %s", e)
        await self.backend.start_hotspot(self.state.ap_ssid)
        self._set(HOTSPOT_SETUP, ip="10.42.0.1", error=error)

    async def _watch_online(self) -> None:
        st = await self.backend.status()
        if st.connected:
            self._lost_since = None
            if st.ip != self.state.ip or st.ssid != self.state.ssid:
                self._set(ONLINE, ssid=st.ssid, ip=st.ip)
            return
        now = time.monotonic()
        self._lost_since = self._lost_since or now
        if now - self._lost_since > self.lost_timeout:
            log.warning("WLAN seit %.0f s weg – versuche bekannte Netze", now - self._lost_since)
            await self._connect_known()

    # --- Befehle -------------------------------------------------------------------------
    def command(self, cmd: str, args: dict) -> dict:
        """Prüft und startet einen Befehl. Antwortet sofort (dict mit ok, error, Daten)."""
        mode = self.state.mode
        try:
            if cmd == "get_state":
                return {"ok": True, "state": self.state.to_dict()}
            if cmd == "get_scan":
                return {"ok": True, "scan": self.scan_dict()}
            if cmd == "go_offline":
                if mode != HOTSPOT_SETUP:
                    return self._refuse("Offline geht nur aus dem Einrichtungs-Hotspot.")
                self._set(HOTSPOT_OFFLINE, error=None)
                return {"ok": True}
            if cmd == "go_setup":
                if mode == HOTSPOT_OFFLINE:
                    self._set(HOTSPOT_SETUP, error=None)
                elif mode == ONLINE:
                    self._spawn(self._locked(self._scan_and_hotspot))
                else:
                    return self._refuse("Gerade nicht möglich.")
                return {"ok": True}
            if cmd == "rescan":
                if mode not in HOTSPOT_MODES:
                    return self._refuse("Neu scannen geht nur im Hotspot.")
                self._spawn(self._locked(self._rescan))
                return {"ok": True}
            if cmd == "connect":
                ssid = validate_ssid(args.get("ssid"))
                psk = validate_psk(args.get("psk"))
                if mode not in HOTSPOT_MODES:
                    return self._refuse("Ein neues WLAN lässt sich nur im Hotspot einrichten.")
                self._spawn(self._locked(lambda: self._connect_new(ssid, psk)))
                return {"ok": True}
            if cmd == "forget":
                ssid = validate_ssid(args.get("ssid"))
                self._spawn(self.backend.forget(ssid))
                return {"ok": True}
        except InvalidInput as e:
            return self._refuse(str(e))
        return self._refuse(f"Unbekannter Befehl {cmd}")

    @staticmethod
    def _refuse(msg: str) -> dict:
        return {"ok": False, "error": msg}

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _locked(self, fn) -> None:
        async with self._lock:
            try:
                await fn()
            except Exception:
                log.exception("Netzwerk-Aktion fehlgeschlagen")

    async def _rescan(self) -> None:
        if self.state.mode not in HOTSPOT_MODES:
            return
        await self.backend.stop_hotspot()
        await self._scan_and_hotspot()

    async def _connect_new(self, ssid: str, psk: str) -> None:
        if self.state.mode not in HOTSPOT_MODES:
            return
        self._set(CONNECTING_NEW, ssid=ssid, ip=None, error=None)
        await self.backend.stop_hotspot()
        ok, err = await self.backend.connect_new(ssid, psk, self.connect_timeout)
        st = await self.backend.wait_connected(5) if ok else None
        if st is not None:
            self._lost_since = None
            self._set(ONLINE, ssid=st.ssid or ssid, ip=st.ip, error=None)
            return
        msg = err or "Verbindung fehlgeschlagen"
        log.warning("Verbinden mit %s fehlgeschlagen: %s", ssid, msg)
        await self.backend.start_hotspot(self.state.ap_ssid)
        self._set(HOTSPOT_SETUP, ssid=None, ip="10.42.0.1", error=f"{ssid}: {msg}")
