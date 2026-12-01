"""Captive-Portal-Verhalten je Netzwerkzustand (ARCHITECTURE.md 7.2).

HotspotSetup:   Connectivity-Checks und fremde Hosts → 302 auf http://10.42.0.1/portal,
                das Handy öffnet dann von selbst die Einrichtungsseite.
HotspotOffline: Connectivity-Checks bekommen die erwartete Erfolgsantwort, damit das Handy
                im WLAN "GameTable" bleibt; fremde Hosts → Lobby.
Online:         nichts davon (die Anfragen erreichen uns dann gar nicht).
"""

from __future__ import annotations

import socket
from typing import Callable

from fastapi import Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response

from gametable.netproto import HOTSPOT_OFFLINE, HOTSPOT_SETUP

AP_IP = "10.42.0.1"
PORTAL_URL = f"http://{AP_IP}/portal"

APPLE_SUCCESS = "<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>"
# Pfad → Erfolgsantwort, wie sie Android, Apple, Windows und Firefox erwarten
SUCCESS: dict[str, Callable[[], Response]] = {
    "/generate_204": lambda: Response(status_code=204),
    "/gen_204": lambda: Response(status_code=204),
    "/hotspot-detect.html": lambda: Response(APPLE_SUCCESS, media_type="text/html"),
    "/library/test/success.html": lambda: Response(APPLE_SUCCESS, media_type="text/html"),
    "/connecttest.txt": lambda: PlainTextResponse("Microsoft Connect Test"),
    "/ncsi.txt": lambda: PlainTextResponse("Microsoft NCSI"),
    "/redirect": lambda: Response(status_code=204),
    "/canonical.html": lambda: Response(
        '<meta http-equiv="refresh" content="0;url=https://support.mozilla.org/kb/captive-portal"/>',
        media_type="text/html"),
    "/success.txt": lambda: PlainTextResponse("success\n"),
}


def own_hosts() -> set[str]:
    name = socket.gethostname()
    return {AP_IP, f"{name}.local", name, "localhost", "127.0.0.1", "testserver"}


def captive_response(mode: str, request: Request, hosts: set[str]) -> Response | None:
    """None = normal weiterbearbeiten."""
    if mode not in (HOTSPOT_SETUP, HOTSPOT_OFFLINE):
        return None
    host = (request.headers.get("host") or "").split(":")[0].lower()
    path = request.url.path
    ours = host in hosts
    if mode == HOTSPOT_SETUP:
        if path in SUCCESS or not ours:
            return RedirectResponse(PORTAL_URL, status_code=302)
        return None
    if path in SUCCESS:
        return SUCCESS[path]()
    if not ours:
        return RedirectResponse(f"http://{AP_IP}/", status_code=302)
    return None
