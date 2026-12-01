"""Schnittstelle zum WLAN (nur wlan0). Implementiert von nm.py (nmcli) und fake.py (Simulator/Tests)."""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

from gametable.netproto import Network


@dataclass(frozen=True)
class WifiStatus:
    connected: bool                  # als Station mit einem WLAN verbunden (nicht: Hotspot)
    ssid: str | None = None
    ip: str | None = None


class WifiBackend(ABC):
    @abstractmethod
    async def status(self) -> WifiStatus: ...

    async def reconnect_known(self) -> None:
        """Bekannte WLANs anstoßen (NetworkManager-Autoconnect)."""

    async def wait_connected(self, timeout: float, poll: float = 1.0) -> WifiStatus | None:
        end = time.monotonic() + timeout
        while True:
            st = await self.status()
            if st.connected and st.ip:
                return st
            if time.monotonic() >= end:
                return None
            await asyncio.sleep(poll)

    @abstractmethod
    async def scan(self) -> list[Network]: ...

    @abstractmethod
    async def start_hotspot(self, ssid: str) -> None: ...

    @abstractmethod
    async def stop_hotspot(self) -> None: ...

    @abstractmethod
    async def connect_new(self, ssid: str, psk: str, timeout: float) -> tuple[bool, str | None]:
        """Neues WLAN verbinden und Profil speichern. Bei Fehler wird das Profil wieder gelöscht."""

    @abstractmethod
    async def forget(self, ssid: str) -> None: ...
