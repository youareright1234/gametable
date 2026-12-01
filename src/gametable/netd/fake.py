"""Fake-WLAN für Entwicklung und Tests: verändert nichts am echten Netzwerk.

Über den Simulator auslösbar (event()):
  wifi_lost   – Verbindung zum WLAN bricht ab
  wifi_back   – Verbindung ist wieder da
  forget_all  – bekannte Netze vergessen (danach "Neustart" → Hotspot)
  restart     – wie ein Neustart: netd beginnt wieder mit ConnectingKnown
Passwort "falsch123" wird abgelehnt, alles andere ab 8 Zeichen angenommen.
"""

from __future__ import annotations

import asyncio

from gametable.netd.backend import WifiBackend, WifiStatus
from gametable.netproto import Network

WRONG_PSK = "falsch123"


class FakeBackend(WifiBackend):
    def __init__(self, known: dict[str, str] | None = None, connected: str | None = "Nimmerland",
                 delay: float = 1.5) -> None:
        self.known = dict(known if known is not None else {"Nimmerland": "geheim123"})
        self.visible = [Network("Nimmerland", 82), Network("FRITZ!Box 7590 XY", 64),
                        Network("Nachbar-Gast", 41, secure=False), Network("DIRECT-HP-Drucker", 23)]
        self.station: str | None = connected if connected in self.known else None
        self.hotspot: str | None = None
        self.delay = delay
        self._reachable = True              # bekanntes WLAN in Reichweite?
        self.log: list[str] = []
        self.restart_requested = asyncio.Event()

    async def _wait(self, factor: float = 1.0) -> None:
        if self.delay:
            await asyncio.sleep(self.delay * factor)

    async def status(self) -> WifiStatus:
        if self.station and not self.hotspot:
            return WifiStatus(True, self.station, "192.168.178.145")
        return WifiStatus(False)

    async def wait_connected(self, timeout: float, poll: float = 1.0) -> WifiStatus | None:
        # im Simulator nicht die vollen 30 s warten
        return await super().wait_connected(min(timeout, self.delay * 3), poll=min(poll, 0.2))

    async def reconnect_known(self) -> None:
        self.log.append("reconnect_known")
        if self.station is None and not self.hotspot:
            # bekanntes Netz in Reichweite? Dann verbindet "NetworkManager" es wieder
            for n in self.visible:
                if n.ssid in self.known and self._reachable:
                    self.station = n.ssid
                    break

    async def scan(self) -> list[Network]:
        self.log.append("scan")
        await self._wait()
        return list(self.visible)

    async def start_hotspot(self, ssid: str) -> None:
        self.log.append(f"start_hotspot {ssid}")
        self.station = None
        self.hotspot = ssid

    async def stop_hotspot(self) -> None:
        self.log.append("stop_hotspot")
        self.hotspot = None

    async def connect_new(self, ssid: str, psk: str, timeout: float) -> tuple[bool, str | None]:
        self.log.append(f"connect_new {ssid}")
        await self._wait(2)
        net = next((n for n in self.visible if n.ssid == ssid), None)
        if net is None:
            return False, "WLAN nicht gefunden"
        if net.secure and (not psk or psk == WRONG_PSK):
            return False, "Passwort falsch"
        self.known[ssid] = psk
        self.station = ssid
        return True, None

    async def forget(self, ssid: str) -> None:
        self.log.append(f"forget {ssid}")
        self.known.pop(ssid, None)

    # --- Simulator ------------------------------------------------------------------------
    def event(self, name: str) -> bool:
        if name == "wifi_lost":
            self._reachable = False
            if not self.hotspot:
                self.station = None
        elif name == "wifi_back":
            self._reachable = True
            if not self.hotspot and self.station is None:
                self.station = next((n.ssid for n in self.visible if n.ssid in self.known), None)
        elif name == "forget_all":
            self.known.clear()
        elif name == "restart":
            self.hotspot = None
            self.station = None
            self.restart_requested.set()
        else:
            return False
        self.log.append(f"event {name}")
        return True
