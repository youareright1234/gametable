"""Pi ausschalten / neu starten (ToDo T1, ARCHITECTURE.md 7.3).

Der core läuft ohne Root-Rechte. `systemctl poweroff|reboot` fragt über D-Bus logind, und eine
polkit-Regel (deploy/polkit/50-gametable-power.rules) erlaubt das genau dem Benutzer "gametable".
Bewusste Ausnahme von "Subprozesse nur in netd": ein einzelner, fester Befehl ohne Benutzereingaben.
Im Modus "simulate" (Entwicklung) wird nur protokolliert – sonst ginge der Entwicklungs-Pi aus.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Literal

log = logging.getLogger(__name__)

Action = Literal["poweroff", "reboot"]


class Power:
    def __init__(self, mode: Literal["systemctl", "simulate"] = "simulate") -> None:
        self.mode = mode
        self.last: Action | None = None

    async def run(self, action: Action) -> tuple[bool, str | None]:
        if action not in ("poweroff", "reboot"):
            return False, "Unbekannte Aktion"
        self.last = action
        if self.mode == "simulate":
            log.warning("SIMULIERT: systemctl %s (power = \"simulate\")", action)
            return True, None
        proc = await asyncio.create_subprocess_exec(
            "systemctl", action, "--no-wall", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            _, err = await asyncio.wait_for(proc.communicate(), 15)
        except asyncio.TimeoutError:
            return True, None          # das System fährt vermutlich schon herunter
        if proc.returncode:
            msg = err.decode(errors="replace").strip()
            log.error("systemctl %s fehlgeschlagen: %s", action, msg)
            return False, msg or f"Fehlercode {proc.returncode}"
        return True, None
