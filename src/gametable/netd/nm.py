"""WLAN über NetworkManager (nmcli), nur wlan0.

nmcli wird immer mit einer Argumentliste als Subprozess gestartet, nie über eine Shell –
SSID und Passwort können so keine Befehle einschleusen. Läuft als root (gametable-netd.service).
"""

from __future__ import annotations

import asyncio
import logging
import re

from gametable.netd.backend import WifiBackend, WifiStatus
from gametable.netproto import Network

log = logging.getLogger(__name__)

IFACE = "wlan0"
AP_PROFILE = "gametable-ap"
AP_ADDRESS = "10.42.0.1/24"
PROFILE_PREFIX = "gametable-wifi-"


def split_terse(line: str) -> list[str]:
    r"""Eine Zeile aus `nmcli -t` zerlegen: Felder durch ':', darin '\:' und '\\' maskiert."""
    fields, cur, i = [], [], 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            cur.append(line[i + 1])
            i += 2
            continue
        if c == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    fields.append("".join(cur))
    return fields


def parse_scan(text: str) -> list[Network]:
    """Ausgabe von `nmcli -t -f SSID,SIGNAL,SECURITY dev wifi list` → Netze, je SSID das stärkste."""
    best: dict[str, Network] = {}
    for line in text.splitlines():
        parts = split_terse(line)
        if len(parts) < 3 or not parts[0]:
            continue                    # versteckte Netze ohne Namen überspringen
        ssid, signal, security = parts[0], parts[1], parts[2]
        try:
            sig = int(signal)
        except ValueError:
            sig = 0
        net = Network(ssid, sig, secure=security not in ("", "--"))
        if ssid not in best or sig > best[ssid].signal:
            best[ssid] = net
    return sorted(best.values(), key=lambda n: -n.signal)


def profile_name(ssid: str) -> str:
    return PROFILE_PREFIX + re.sub(r"[^A-Za-z0-9_.-]", "_", ssid)[:40]


class NmBackend(WifiBackend):
    def __init__(self, runner=None) -> None:
        self._run_override = runner     # für Tests: async (args) -> (rc, stdout, stderr)

    async def nmcli(self, *args: str, timeout: float = 20.0) -> tuple[int, str, str]:
        if self._run_override is not None:
            return await self._run_override(list(args))
        proc = await asyncio.create_subprocess_exec(
            "nmcli", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return 124, "", "Zeitüberschreitung"
        return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")

    async def status(self) -> WifiStatus:
        rc, out, _ = await self.nmcli("-t", "-f", "GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS",
                                      "device", "show", IFACE)
        if rc != 0:
            return WifiStatus(False)
        values: dict[str, str] = {}
        for line in out.splitlines():
            key, _, val = line.partition(":")
            values.setdefault(key, val)
        state = values.get("GENERAL.STATE", "")
        conn = values.get("GENERAL.CONNECTION", "")
        if not state.startswith("100") or not conn or conn == AP_PROFILE:
            return WifiStatus(False)
        ip = values.get("IP4.ADDRESS[1]", "").split("/")[0] or None
        rc, ssid, _ = await self.nmcli("-g", "802-11-wireless.ssid", "connection", "show", conn)
        return WifiStatus(True, ssid.strip() or conn, ip)

    async def reconnect_known(self) -> None:
        # NetworkManager wählt selbst das beste bekannte Profil (autoconnect)
        await self.nmcli("device", "set", IFACE, "autoconnect", "yes")
        await self.nmcli("device", "connect", IFACE, timeout=30)

    async def scan(self) -> list[Network]:
        rc, out, err = await self.nmcli("-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                                        "ifname", IFACE, "--rescan", "yes", timeout=30)
        if rc != 0:
            raise RuntimeError(err.strip() or f"nmcli rc={rc}")
        return parse_scan(out)

    async def _ensure_ap_profile(self, ssid: str) -> None:
        rc, out, _ = await self.nmcli("-t", "-f", "NAME", "connection", "show")
        if AP_PROFILE not in out.splitlines():
            rc, _, err = await self.nmcli(
                "connection", "add", "type", "wifi", "ifname", IFACE, "con-name", AP_PROFILE,
                "autoconnect", "no", "ssid", ssid,
                "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg",
                "ipv4.method", "shared", "ipv4.addresses", AP_ADDRESS, "ipv6.method", "disabled")
            if rc != 0:
                raise RuntimeError(f"Hotspot-Profil anlegen: {err.strip()}")
        else:
            await self.nmcli("connection", "modify", AP_PROFILE, "802-11-wireless.ssid", ssid)

    async def start_hotspot(self, ssid: str) -> None:
        await self._ensure_ap_profile(ssid)
        rc, _, err = await self.nmcli("connection", "up", AP_PROFILE, timeout=30)
        if rc != 0:
            log.error("Hotspot starten fehlgeschlagen: %s", err.strip())

    async def stop_hotspot(self) -> None:
        await self.nmcli("connection", "down", AP_PROFILE)

    async def connect_new(self, ssid: str, psk: str, timeout: float) -> tuple[bool, str | None]:
        name = profile_name(ssid)
        await self.nmcli("connection", "delete", name)        # altes Profil gleichen Namens
        args = ["--wait", str(int(timeout)), "device", "wifi", "connect", ssid]
        if psk:
            args += ["password", psk]
        args += ["ifname", IFACE, "name", name]
        rc, _, err = await self.nmcli(*args, timeout=timeout + 10)
        if rc == 0:
            return True, None
        await self.nmcli("connection", "delete", name)        # kein halbes Profil zurücklassen
        msg = err.strip().removeprefix("Error:").strip()
        if "Secrets were required" in msg or "802-1X supplicant" in msg or "password" in msg.lower():
            msg = "Passwort falsch"
        elif "No network with SSID" in msg:
            msg = "WLAN nicht gefunden"
        return False, msg or "Verbindung fehlgeschlagen"

    async def forget(self, ssid: str) -> None:
        await self.nmcli("connection", "delete", profile_name(ssid))
