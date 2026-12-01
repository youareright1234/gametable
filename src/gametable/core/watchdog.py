"""systemd-Watchdog (sd_notify ohne Zusatzpaket).

Mit Type=notify und WatchdogSec= im Dienst: READY=1 nach dem Start, danach regelmäßig WATCHDOG=1 –
aber nur, solange der Event-Loop läuft und die Anzeige-Threads leben. Hängt der core oder stirbt
ein Thread, bleibt das Signal aus und systemd startet den Dienst neu. Ohne NOTIFY_SOCKET (Entwicklung,
Tests) passiert nichts.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
from typing import Callable

log = logging.getLogger(__name__)


def sd_notify(message: str) -> bool:
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return False
    if addr.startswith("@"):
        addr = "\0" + addr[1:]          # abstrakter Namensraum
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect(addr)
            s.sendall(message.encode())
        return True
    except OSError as e:
        log.warning("sd_notify fehlgeschlagen: %s", e)
        return False


def watchdog_interval() -> float | None:
    """Halbe WatchdogSec aus WATCHDOG_USEC, sonst None."""
    usec = os.environ.get("WATCHDOG_USEC")
    return int(usec) / 2e6 if usec and usec.isdigit() else None


async def watchdog_loop(healthy: Callable[[], str | None], status: Callable[[], str]) -> None:
    """healthy() gibt None zurück, wenn alles läuft, sonst einen Grund."""
    sd_notify("READY=1")
    interval = watchdog_interval()
    if interval is None:
        return
    log.info("systemd-Watchdog aktiv (alle %.1f s)", interval)
    while True:
        await asyncio.sleep(interval)
        problem = healthy()
        if problem is None:
            sd_notify(f"WATCHDOG=1\nSTATUS={status()}")
        else:
            log.error("Watchdog: %s – melde mich nicht mehr, systemd startet neu", problem)
            sd_notify(f"STATUS=Fehler: {problem}")
