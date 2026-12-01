"""Portal-API für das WLAN (ARCHITECTURE.md 7.2/7.3).

Im Einrichtungs-Hotspot geht alles ohne PIN (sonst kommt man nach einem Umzug nie wieder ins WLAN).
In allen anderen Zuständen brauchen WLAN-Änderungen die Admin-PIN.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel

from gametable.core.admin import AdminPin
from gametable.netclient import NetControl
from gametable.netproto import HOTSPOT_SETUP


class PinBody(BaseModel):
    pin: str | None = None


class ConnectBody(PinBody):
    ssid: str
    psk: str = ""


def create_router(net: NetControl, admin: AdminPin, page) -> APIRouter:
    router = APIRouter()

    def needs_pin() -> bool:
        return net.state.mode != HOTSPOT_SETUP

    def denied() -> dict:
        return {"ok": False, "error": "PIN erforderlich oder falsch.", "code": "pin"}

    async def guarded(body: PinBody | None, cmd: str, **args) -> dict:
        if needs_pin() and not admin.check(body.pin if body else None):
            return denied()
        return await net.command(cmd, **args)

    @router.get("/portal", include_in_schema=False)
    async def portal_page() -> FileResponse:
        return FileResponse(page, headers={"Cache-Control": "no-cache"})

    @router.get("/api/net")
    async def net_state() -> dict:
        scan = await net.command("get_scan")
        return {"state": net.state.to_dict(), "available": net.available,
                "scan": scan.get("scan", {"networks": [], "age_s": None}), "pin_required": needs_pin()}

    @router.post("/api/net/connect")
    async def connect(body: ConnectBody) -> dict:
        return await guarded(body, "connect", ssid=body.ssid, psk=body.psk)

    @router.post("/api/net/rescan")
    async def rescan(body: PinBody | None = None) -> dict:
        return await guarded(body, "rescan")

    @router.post("/api/net/offline")
    async def offline(body: PinBody | None = None) -> dict:
        return await net.command("go_offline")      # nur aus HotspotSetup möglich, dort ohne PIN

    @router.post("/api/net/setup")
    async def setup(body: PinBody | None = None) -> dict:
        return await guarded(body, "go_setup")

    @router.post("/api/admin/pin")
    async def show_pin() -> dict:
        if not admin.request():
            return {"ok": False, "error": "Bitte kurz warten und erneut versuchen."}
        return {"ok": True, "seconds": admin.show_s}

    @router.post("/api/admin/check")
    async def check_pin(body: PinBody | None = None) -> dict:
        return {"ok": admin.check(body.pin if body else None)}

    return router
