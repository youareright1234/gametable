"""Gemeinsame Definitionen für core ↔ netd (ARCHITECTURE.md 7.2).

Protokoll: JSON-Lines über einen Unix-Socket.
  Befehl:   {"id": 1, "cmd": "connect", "ssid": "…", "psk": "…"}
  Antwort:  {"re": 1, "ok": true, …} oder {"re": 1, "ok": false, "error": "…"}
  Ereignis: {"event": "state", "state": {mode, ssid, ip, error, ap_ssid}}
Länger dauernde Befehle (connect, rescan, go_setup) werden sofort bestätigt; ihr Fortschritt
kommt über state-Ereignisse.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

CONNECTING_KNOWN = "connecting_known"
SCANNING = "scanning"
HOTSPOT_SETUP = "hotspot_setup"
HOTSPOT_OFFLINE = "hotspot_offline"
CONNECTING_NEW = "connecting_new"
ONLINE = "online"
MODES = (CONNECTING_KNOWN, SCANNING, HOTSPOT_SETUP, HOTSPOT_OFFLINE, CONNECTING_NEW, ONLINE)
HOTSPOT_MODES = (HOTSPOT_SETUP, HOTSPOT_OFFLINE)

COMMANDS = ("get_state", "get_scan", "rescan", "connect", "go_offline", "go_setup", "forget")


@dataclass
class NetState:
    mode: str = CONNECTING_KNOWN
    ssid: str | None = None          # verbundenes bzw. gerade versuchtes WLAN
    ip: str | None = None
    error: str | None = None         # letzter Fehler (z. B. falsches Passwort), fürs Portal
    ap_ssid: str = "GameTable"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Network:
    ssid: str
    signal: int                      # 0–100
    secure: bool = True

    def to_dict(self) -> dict:
        return {"ssid": self.ssid, "signal": self.signal, "secure": self.secure}


@dataclass
class ScanResult:
    networks: list[Network] = field(default_factory=list)
    age_s: float | None = None


class InvalidInput(ValueError):
    pass


def validate_ssid(ssid: object) -> str:
    if not isinstance(ssid, str) or not ssid:
        raise InvalidInput("Bitte ein WLAN auswählen.")
    if len(ssid.encode("utf-8")) > 32:
        raise InvalidInput("Der WLAN-Name ist zu lang (höchstens 32 Bytes).")
    if any(ord(c) < 32 for c in ssid):
        raise InvalidInput("Der WLAN-Name enthält ungültige Zeichen.")
    return ssid


def validate_psk(psk: object) -> str:
    """Leer = offenes WLAN, sonst 8–63 Zeichen (WPA2/WPA3-Passphrase)."""
    if psk is None or psk == "":
        return ""
    if not isinstance(psk, str) or not 8 <= len(psk) <= 63 or any(ord(c) < 32 for c in psk):
        raise InvalidInput("Das Passwort muss 8 bis 63 Zeichen lang sein.")
    return psk
