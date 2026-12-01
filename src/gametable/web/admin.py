"""Admin-API und -Seite (ARCHITECTURE.md 7.3, Phase 6).

Anmelden mit der PIN (/api/admin/login) liefert ein Sitzungs-Token, das session_min Minuten gilt.
Alle anderen Admin-Aufrufe brauchen es im Header X-Admin-Token.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from typing import Callable

from fastapi import APIRouter, Header
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from gametable.core import sysinfo
from gametable.core.admin import AdminPin
from gametable.core.lobby import LobbyError
from gametable.core.power import Power
from gametable.core.settings import RuntimeSettings
from gametable.display.status import StatusContent

POWER_DELAY_S = 3.0   # Zeit für Hinweise an die Handys und "AUS" auf der Anzeige


class LoginBody(BaseModel):
    pin: str


class ValueBody(BaseModel):
    value: float


class PidBody(BaseModel):
    pid: str


class AttractBody(BaseModel):
    enabled: list[str] | None = None
    interval_s: float | None = Field(None, ge=5, le=3600)
    shuffle: bool | None = None


class DemoBody(BaseModel):
    enabled: bool | None = None
    wait_min: float | None = Field(None, ge=1, le=240)


class ShowBody(BaseModel):
    id: str


class PowerBody(BaseModel):
    action: str = Field(pattern="^(poweroff|reboot)$")


class AdminSessions:
    def __init__(self, minutes: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = minutes * 60
        self._clock = clock
        self._tokens: dict[str, float] = {}

    def create(self) -> str:
        now = self._clock()
        self._tokens = {t: exp for t, exp in self._tokens.items() if exp > now}
        token = secrets.token_urlsafe(24)
        self._tokens[token] = now + self.ttl
        return token

    def valid(self, token: str | None) -> bool:
        exp = self._tokens.get(token or "")
        return exp is not None and exp > self._clock()


def create_router(app, admin: AdminPin, sessions: AdminSessions, settings: RuntimeSettings,
                  power: Power, page) -> APIRouter:
    router = APIRouter()
    st = app.state

    def denied() -> dict:
        return {"ok": False, "code": "auth", "error": "Bitte mit der PIN anmelden."}

    @router.get("/admin", include_in_schema=False)
    async def admin_page() -> FileResponse:
        return FileResponse(page, headers={"Cache-Control": "no-cache"})

    @router.post("/api/admin/login")
    async def login(body: LoginBody) -> dict:
        if not admin.check(body.pin):
            return {"ok": False, "code": "pin", "error": "PIN falsch."}
        return {"ok": True, "token": sessions.create(), "minutes": sessions.ttl / 60}

    @router.get("/api/admin/overview")
    async def overview(x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        hub, lobby, matrix = st.hub, st.lobby, st.matrix
        members = [{"pid": m.pid, "name": m.name, "number": m.number, "role": m.role, "ai": m.ai,
                    "connected": m.connected, "host": lobby.host == m.pid} for m in lobby.members.values()]
        return {
            "ok": True,
            "system": sysinfo.snapshot(),
            "matrix": matrix.stats().__dict__,
            "game": hub.runner.tick_stats() if hub.runner else hub.last_tick_stats,
            "app_state": hub.app_state.value,
            "playing": (f"{hub.tournament.name}-Turnier" if hub.tournament else None)
                       or (hub.runner.manifest.name if hub.runner else None),
            "members": members,
            "net": {**st.net.state.to_dict(), "available": st.net.available},
            "settings": {"brightness": matrix.brightness, "max_brightness": matrix.max_brightness,
                         "status_contrast": st.status.contrast, "volume": st.audio.volume},
            "power": power.mode,
            "attract": st.attract.state(),
            "demo": st.demo.state(),
            "health": st.health(),
        }

    @router.post("/api/admin/brightness")
    async def brightness(body: ValueBody, x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        st.matrix.set_brightness(body.value)
        settings.set("brightness", st.matrix.brightness)
        return {"ok": True, "value": st.matrix.brightness}

    @router.post("/api/admin/contrast")
    async def contrast(body: ValueBody, x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        st.status.set_contrast(int(body.value))
        settings.set("status_contrast", st.status.contrast)
        return {"ok": True, "value": st.status.contrast}

    @router.post("/api/admin/volume")
    async def volume(body: ValueBody, x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        st.audio.volume = max(0.0, min(1.0, body.value))
        settings.set("volume", st.audio.volume)
        st.audio.play("core/countdown")          # Hörprobe
        return {"ok": True, "value": st.audio.volume}

    @router.post("/api/admin/attract")
    async def attract_settings(body: AttractBody, x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        st.attract.configure(enabled=body.enabled, interval_s=body.interval_s, shuffle=body.shuffle)
        a = st.attract
        settings.set("attract_enabled", a.enabled)
        settings.set("attract_interval_s", a.interval_s)
        settings.set("attract_shuffle", a.shuffle)
        return {"ok": True, "attract": a.state()}

    @router.post("/api/admin/attract/show")
    async def attract_show(body: ShowBody, x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        try:
            st.attract.show(body.id)
        except ValueError:
            return {"ok": False, "error": "Diese Animation gibt es nicht."}
        return {"ok": True, "attract": st.attract.state()}

    @router.post("/api/admin/demo")
    async def demo_settings(body: DemoBody, x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        d = st.demo
        if body.enabled is not None:
            d.enabled = body.enabled
            settings.set("demo_enabled", body.enabled)
        if body.wait_min is not None:
            d.wait_min = body.wait_min
            settings.set("demo_wait_min", body.wait_min)
        return {"ok": True, "demo": d.state()}

    @router.post("/api/admin/demo/show")
    async def demo_show(x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        if not st.demo.idle:
            return {"ok": False, "error": "Die Demo läuft nur, wenn niemand am Tisch angemeldet ist."}
        st.demo.show_now = True
        return {"ok": True, "demo": st.demo.state()}

    @router.post("/api/admin/kick")
    async def kick(body: PidBody, x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        try:
            st.hub.remove_player(body.pid, "kicked")
        except LobbyError as e:
            return {"ok": False, "error": e.msg}
        return {"ok": True}

    @router.post("/api/admin/quit")
    async def quit_game(x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        if st.hub.evening is not None:
            st.hub.abort_evening()
            return {"ok": True}
        if st.hub.seating is not None:
            st.hub.cancel_seating()
            return {"ok": True}
        if st.hub.tournament is not None:
            st.hub.abort_tournament()
            return {"ok": True}
        if st.hub.runner is None:
            return {"ok": False, "error": "Es läuft kein Spiel."}
        st.hub.runner.quit()
        return {"ok": True}

    @router.post("/api/admin/power")
    async def power_action(body: PowerBody, x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        off = body.action == "poweroff"
        text = "Der Tisch wird ausgeschaltet." if off else "Der Tisch startet neu."
        st.hub.broadcast("notice", {"text": text, "level": "warn"})
        st.status.notify(StatusContent(kind="text", text="AUS" if off else "NEUSTART"), seconds=60)
        await st.hub.stop_game()

        async def later() -> None:
            await asyncio.sleep(POWER_DELAY_S)
            await power.run(body.action)   # type: ignore[arg-type]
        asyncio.ensure_future(later())
        return {"ok": True, "simulated": power.mode == "simulate", "delay_s": POWER_DELAY_S}

    return router
