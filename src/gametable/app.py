"""FastAPI-Factory. Der Lifespan verdrahtet, startet und stoppt die Komponenten."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import socket
import time
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from gametable import audio as audio_pkg
from gametable.config import Config, load_config
from gametable.core import sysinfo
from gametable.core.admin import AdminPin
from gametable.core.power import Power
from gametable.core.demo import DemoPlayer
from gametable.core.feedback import FeedbackStore
from gametable.core.records import Records
from gametable.core.settings import RuntimeSettings
from gametable.core.watchdog import watchdog_loop
from gametable.core.appstate import AppState
from gametable.core.lobby import Lobby
from gametable.display.canvas import Canvas
from gametable.display.lobby_screen import dim, render_lobby, render_seating, render_tournament
from gametable.display.matrix import MatrixOutput
from gametable.display.matrix import make_backends as make_matrix_backends
from gametable.display.status import StatusContent, StatusService
from gametable.display.status import make_backends as make_status_backends
from gametable.games.attract import AttractPlayer
from gametable.games.registry import discover
from gametable.netclient import LocalNetControl, make_net_control
from gametable.netproto import (CONNECTING_KNOWN, CONNECTING_NEW, HOTSPOT_OFFLINE, HOTSPOT_SETUP, ONLINE, SCANNING,
                                NetState)
from gametable.web import admin as admin_web
from gametable.web import feedback as feedback_web
from gametable.web import printcard
from gametable.web import captive, portal, ws_player, ws_sim

log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "web" / "static"
SCREEN_FPS = 30
START_BACKGROUND = 0.2   # Animation gedimmt hinter den Kanten-Balken (Platzwahl, Turnierpause)


def local_ip() -> str | None:
    """Adresse der Standardroute, ohne Pakete zu senden (UDP-connect setzt nur die Route)."""
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    return None


def idle_text(state: NetState | None = None) -> str:
    """Grundinhalt der Statusanzeige je Netzwerkzustand (ARCHITECTURE.md 7.2)."""
    host = f"{socket.gethostname()}.local"
    mode = state.mode if state else ONLINE
    if mode == CONNECTING_KNOWN:
        return "WLAN …"
    if mode == SCANNING:
        return "Suche Netze …"
    if mode == HOTSPOT_SETUP:
        text = f"WLAN {state.ap_ssid} · Setup"
        return f"{text} · {state.error}" if state.error else text
    if mode == HOTSPOT_OFFLINE:
        return f"Offline · {host}"
    if mode == CONNECTING_NEW:
        return f"Verbinde mit {state.ssid} …"
    ip = (state.ip if state else None) or local_ip()
    return f"{host} · {ip}" if ip else f"{host} · keine IP"


def draw_screen(canvas: Canvas, hub: ws_player.PlayerHub, anim: AttractPlayer, t: float) -> None:
    """In der Lobby bleibt die Animation voll hell, abgedunkelt wird erst nach „Spiel starten“."""
    canvas.clear()
    anim.render(canvas)
    if hub.seating is not None:
        dim(canvas, START_BACKGROUND)
        render_seating(canvas, hub.seating, t)
    elif hub.tournament is not None:
        dim(canvas, START_BACKGROUND)
        render_tournament(canvas, hub.tournament, t)
    elif hub.app_state == AppState.LOBBY:
        render_lobby(canvas, hub.lobby, t)


async def screen_loop(matrix: MatrixOutput, hub: ws_player.PlayerHub, anim: AttractPlayer,
                      width: int, height: int) -> None:
    """Attract und Lobby mit festem Takt. Während eines Spiels zeichnet der GameRunner."""
    canvas = Canvas(width, height)
    period = 1 / SCREEN_FPS
    start = next_t = time.monotonic()
    while True:
        next_t += period
        anim.update(period)
        draw_screen(canvas, hub, anim, time.monotonic() - start)
        if hub.runner is None and not hub.demo_active:   # sonst zeichnet der GameRunner bzw. die Demo
            matrix.show(canvas.freeze())
        delay = next_t - time.monotonic()
        if delay < -5 * period:   # stark im Rückstand → neu synchronisieren statt aufholen
            next_t = time.monotonic()
        await asyncio.sleep(max(0.0, delay))


def create_app(config: Config | None = None) -> FastAPI:
    cfg = config or load_config()
    sim_hub = ws_sim.SimHub()
    lobby = Lobby(max_spectators=cfg.lobby.max_spectators)
    games = discover()
    hub = ws_player.PlayerHub(lobby, cfg.lobby, games)
    net = make_net_control(cfg.netd, local_ip)

    def show_pin(pin: str, seconds: float) -> None:
        if (status := getattr(app.state, "status", None)) is not None:
            status.notify(StatusContent(kind="text", text=f"PIN {pin}"), seconds=seconds)

    admin = AdminPin(cfg.admin.pin, cfg.admin.pin_show_s, show=show_pin)
    settings = RuntimeSettings(cfg.admin.settings_file)
    # Rekorde liegen neben den gespeicherten Einstellungen (z. B. /var/lib/gametable/records.json)
    hub.records = Records(Path(cfg.admin.settings_file).with_name("records.json") if cfg.admin.settings_file else None)
    power = Power(cfg.admin.power)
    sessions = admin_web.AdminSessions(cfg.admin.session_min)
    attract = AttractPlayer(cfg.matrix.width, cfg.matrix.height, random.Random(),
                            enabled=settings.get("attract_enabled", cfg.attract.enabled),
                            interval_s=settings.get("attract_interval_s", cfg.attract.interval_s),
                            shuffle=settings.get("attract_shuffle", cfg.attract.shuffle),
                            lamp_columns=cfg.matrix.lamp_columns)
    hosts = captive.own_hosts()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        sim_hub.attach(asyncio.get_running_loop())
        m = cfg.matrix
        # Im Betrieb geänderte Werte (Admin-Seite) haben Vorrang vor der Konfiguration
        matrix = MatrixOutput(make_matrix_backends(m, sim_hub.publish), settings.get("brightness", m.brightness),
                              m.max_brightness, m.gamma, m.power_budget_a)
        status = StatusService(make_status_backends(cfg.status, sim_hub.publish), fps=cfg.status.fps,
                               contrast=settings.get("status_contrast", cfg.status.contrast))
        audio = audio_pkg.AudioService(audio_pkg.make_backends(cfg.audio, sim_hub.publish_text),
                                       settings.get("volume", cfg.audio.volume))
        hub.status, hub.matrix, hub.audio, hub.size = status, matrix, audio, (m.width, m.height)
        hub.margin = m.margin
        matrix.start()
        status.start()
        audio.start()
        audio.load_dir("core", STATIC / "sounds")
        for gid, entry in games.items():
            audio.load_dir(gid, entry.path / "sounds")
        def on_net(state: NetState) -> None:
            status.set_idle(StatusContent(kind="scroll", text=idle_text(state)))
            sim_hub.publish_text(json.dumps({"t": "sim.net", "state": state.to_dict(),
                                             "fake": isinstance(net, LocalNetControl)}), sticky="net")

        net.subscribe(on_net)
        on_net(net.state)
        await net.start()
        demo = app.state.demo
        tasks = [asyncio.create_task(screen_loop(matrix, hub, attract, m.width, m.height)),
                 asyncio.create_task(demo.loop()),
                 asyncio.create_task(hub.expire_loop())]
        app.state.matrix, app.state.status, app.state.audio = matrix, status, audio

        def health() -> str | None:
            for name, svc in (("Matrix", matrix), ("Statusanzeige", status), ("Ton", audio)):
                if not svc.alive:
                    return f"{name}-Thread läuft nicht mehr"
            return None

        def summary() -> str:
            return f"{hub.app_state.value}, {len(hub.conns)} Handys, Matrix {matrix.stats().fps} FPS"

        app.state.health = health
        tasks.append(asyncio.create_task(watchdog_loop(health, summary)))
        log.info("GameTable gestartet: Matrix %s, Status %s, Audio %s", m.backends, cfg.status.backends,
                 cfg.audio.backends)
        try:
            yield
        finally:
            await hub.stop_game()
            await net.stop()
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            audio.stop()
            status.stop()
            matrix.stop()
            sim_hub.detach()

    app = FastAPI(title="GameTable", lifespan=lifespan)
    app.state.lobby, app.state.hub, app.state.net, app.state.admin = lobby, hub, net, admin
    app.state.attract = attract
    app.state.demo = DemoPlayer(hub, cfg.demo.duration_s, cfg.demo.gap_s, settings.get("demo_enabled", cfg.demo.enabled),
                                settings.get("demo_wait_min", cfg.demo.wait_min), lambda: f"{socket.gethostname()}.local")

    def sim_message(msg: dict) -> None:
        if msg.get("t") == "sim.net_event" and isinstance(net, LocalNetControl):
            net.sim_event(str(msg.get("event")))

    @app.middleware("http")
    async def captive_portal(request: Request, call_next):
        response = captive.captive_response(net.state.mode, request, hosts)
        return response if response is not None else await call_next(request)

    app.include_router(ws_sim.create_router(sim_hub, sim_message))
    app.include_router(portal.create_router(net, admin, STATIC / "portal" / "index.html"))
    app.include_router(printcard.create_router(cfg.netd.ap_ssid))
    app.include_router(admin_web.create_router(app, admin, sessions, settings, power,
                                               STATIC / "admin" / "index.html"))
    # Bewertungsbögen ebenfalls neben den Einstellungen (feedback.json)
    feedback = FeedbackStore(Path(cfg.admin.settings_file).with_name("feedback.json") if cfg.admin.settings_file else None)
    app.state.feedback = feedback
    app.include_router(feedback_web.create_router(feedback, [(gid, e.manifest.name) for gid, e in games.items()],
                                                  sessions, STATIC / "feedback" / "index.html"))
    app.include_router(ws_player.create_router(hub))
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    for gid, entry in games.items():   # nur der Controller-Ordner wird ausgeliefert, kein Python-Code
        sub = entry.manifest.controller.rsplit("/", 1)[0]
        app.mount(f"/games/{gid}/{sub}", StaticFiles(directory=entry.controller_dir), name=f"game-{gid}")
        if (entry.path / "sounds").is_dir():
            app.mount(f"/games/{gid}/sounds", StaticFiles(directory=entry.path / "sounds"), name=f"sounds-{gid}")

    @app.get("/", include_in_schema=False)
    async def shell() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/sim", include_in_schema=False)
    async def sim_page() -> FileResponse:
        return FileResponse(STATIC / "sim" / "index.html")

    @app.get("/latency", include_in_schema=False)
    async def latency_page() -> FileResponse:
        return FileResponse(STATIC / "latency" / "index.html")

    @app.websocket("/latency/ws")
    async def latency_ws(ws: WebSocket) -> None:
        """Echo für die Latenz-Messung; greift nicht in die Lobby ein."""
        await ws.accept()
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                await ws.send_text(await ws.receive_text())

    @app.get("/api/table")
    async def table(request: Request) -> dict:
        """Kurzer Überblick für die Startseite, bevor man sich anmeldet. Namen nur in `resume`: der eine getrennte
        Spieler, der zuletzt von derselben Adresse kam („Bist du Kai?“, falls das Handy sein Token verloren hat)."""
        seated = hub.lobby.seated()
        r = hub.lobby.resumable(request.client.host if request.client else None)
        return {"players": sum(1 for m in seated.values() if not m.ai), "ai": sum(1 for m in seated.values() if m.ai),
                "free": 4 - len(seated), "spectators": len(hub.lobby.queue),
                "playing": hub.runner.manifest.name if hub.runner else None,
                "resume": {"pid": r.pid, "name": r.name, "color": r.color, "number": r.number} if r else None}

    @app.get("/api/stats")
    async def stats() -> dict:
        return {"matrix": app.state.matrix.stats().__dict__, "sim_clients": sim_hub.client_count,
                "players": len(hub.conns), "app_state": hub.app_state.value,
                "net": {**net.state.to_dict(), "available": net.available},
                "game": hub.runner.tick_stats() if hub.runner else hub.last_tick_stats,
                "rss_mb": sysinfo.current_rss_mb(), "health": app.state.health()}

    return app
