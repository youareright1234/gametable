"""GameRunner: fester Zeitschritt, Countdown, Pause, Ergebnis (ARCHITECTURE.md 6.3).

Läuft als Task im Event-Loop. Das Spiel legt Ausgaben nur im Kontext ab; der Runner verteilt
sie nach jedem Tick über `RunnerOutput` (implementiert vom PlayerHub).
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import deque
from dataclasses import asdict
from typing import Literal, Protocol

from pydantic import BaseModel

from gametable.audio import AudioService
from gametable.core.appstate import AppState
from gametable.core.seats import SEAT_GEOMETRY, SeatGeometry
from gametable.display.canvas import Canvas
from gametable.display.countdown import render_countdown, render_go, render_pause
from gametable.display.lobby_screen import dim
from gametable.display.matrix import MatrixOutput
from gametable.display.status import StatusContent, StatusService
from gametable.display.status.api import WIDTH as STATUS_WIDTH
from gametable.display.status.fonts import text_columns
from gametable.games.api import AIController, FieldRect, GameModule, GameResult, PlayerSlot
from gametable.games.registry import GameEntry

log = logging.getLogger(__name__)

COUNTDOWN_S = 3
GO_FRAMES = 6                                  # Startsignal nach dem Countdown (bei 30 FPS = 0,2 s)
RESUME_S = 3.0                                 # nach einer Pause geht es mit diesem Countdown weiter
RESULTS_S = 5.0
VIEW_HZ = 10
SPECTATE_HZ = 5
AI_TAKEOVER_DIFFICULTY = 0.6


class RunnerOutput(Protocol):
    def send(self, pid: str, t: str, d: dict | None = None) -> None: ...
    def broadcast(self, t: str, d: dict | None = None) -> None: ...
    def send_spectators(self, t: str, d: dict | None = None) -> None: ...
    def runner_state(self, state: AppState) -> None: ...
    def runner_finished(self, result: GameResult | None) -> None: ...


class RunnerContext:
    """GameContext-Implementierung: legt alles in Puffer ab."""

    def __init__(self, width: int, height: int, field: FieldRect, rng: random.Random,
                 seats: dict[str, SeatGeometry], logger: logging.Logger) -> None:
        self.width, self.height, self.field, self.rng = width, height, field, rng
        self.now = 0.0
        self.records: dict[str, int] = {}
        self.input_age = 0.0                   # s seit Ankunft der gerade zugestellten Eingabe
        self.margin = 0
        self._seats = seats
        self._logger = logger
        self.sounds: list[tuple[str, str]] = []
        self.fx: list[tuple[str, dict]] = []
        self.events: list[tuple[str | None, str, dict | None]] = []

    def seat(self, pid: str) -> SeatGeometry:
        return self._seats[pid]

    def sound(self, name: str, *, where: Literal["device", "phones", "both"] = "device") -> None:
        self.sounds.append((name, where))

    def vibrate(self, pid: str, pattern_ms: list[int]) -> None:
        self.fx.append((pid, {"vibrate": pattern_ms}))

    def send(self, pid: str, event: str, data: dict | None = None) -> None:
        self.events.append((pid, event, data))

    def broadcast(self, event: str, data: dict | None = None) -> None:
        self.events.append((None, event, data))

    def log(self) -> logging.Logger:
        return self._logger


class GameRunner:
    def __init__(self, entry: GameEntry, players: list[PlayerSlot], settings: BaseModel | None,
                 out: RunnerOutput, matrix: MatrixOutput | None, status: StatusService | None,
                 width: int, height: int, seed: int | None = None,
                 ai_difficulty: dict[str, float] | None = None, audio: AudioService | None = None,
                 margin: int = 0, records: dict[str, int] | None = None,
                 countdown_s: float | None = None) -> None:
        m = entry.manifest
        self.entry, self.manifest = entry, m
        self.players = {p.pid: p for p in players}
        self.out, self.matrix, self.status, self.audio = out, matrix, status, audio
        self.countdown_s = COUNTDOWN_S if countdown_s is None else countdown_s
        self.seed = seed if seed is not None else random.randrange(2**31)
        rng = random.Random(self.seed)
        fw, fh = m.field or (width, height)
        field = FieldRect(fw, fh, *m.field_offset)
        if hasattr(entry.module, "field_for"):      # Spiel wählt das Feld selbst, z. B. Pong zu zweit
            field = FieldRect(*entry.module.field_for([p.seat for p in players], width, height))
        seats = {p.pid: SEAT_GEOMETRY[p.seat] for p in players}
        self.ctx = RunnerContext(width, height, field, rng, seats, logging.getLogger(f"gametable.games.{m.id}"))
        self.ctx.records, self.ctx.margin = dict(records or {}), margin
        self.game: GameModule = entry.module.create(self.ctx, players, settings)
        self.canvas = Canvas(width, height)
        self.margin = margin                   # Helligkeit der Matrixfläche neben dem Spielfeld
        self._ai_rng = random.Random(self.seed + 1)
        self.ais: dict[str, AIController] = {
            p.pid: self._make_ai(p, (ai_difficulty or {}).get(p.pid, 0.5)) for p in players if p.is_ai}
        self.takeover: set[str] = set()        # Menschen, die gerade von der KI vertreten werden
        self.missing: set[str] = set()         # getrennte Menschen (für "pause")
        self.inputs: deque[tuple[str, dict, float]] = deque()
        self._input_stamp = 0.0                # älteste Eingabe seit dem letzten Frame (Latenzmessung)
        self.state = AppState.COUNTDOWN
        self.host_paused = False
        self.paused_by: str | None = None      # Name des Spielleiters, der pausiert hat
        self.resume_left = 0.0                 # > 0: Countdown nach der Pause läuft
        self._pause_info: dict = {"paused": False}
        self.active = True
        self._last_views: dict[str, dict] = {}
        self._last_spectate: dict | None = None
        self._last_view_t = self._last_spec_t = 0.0
        self.result: GameResult | None = None
        self.overruns = 0
        self._tick_ms: deque[float] = deque(maxlen=1800)   # letzte Minute bei 30 Hz
        self.started = time.monotonic()

    # --- Steuerung von außen (Event-Loop) ---------------------------------------------------
    def load_message(self, pid: str) -> dict:
        p = self.players[pid]
        return {"game": self.manifest.id, "name": self.manifest.name, "controller_url": self.entry.controller_url,
                "seat": p.seat, "number": p.number, "color": "#%02x%02x%02x" % p.color,
                "players": [{"pid": q.pid, "name": q.name, "seat": q.seat, "ai": q.is_ai,
                             "color": "#%02x%02x%02x" % q.color} for q in self.players.values()]}

    def humans(self) -> list[str]:
        return [pid for pid, p in self.players.items() if not p.is_ai]

    def input(self, pid: str, data: dict) -> None:
        if pid in self.players and not self.players[pid].is_ai and pid not in self.takeover:
            self.inputs.append((pid, data, time.monotonic()))

    def player_disconnected(self, pid: str) -> None:
        if pid not in self.players or self.players[pid].is_ai:
            return
        self.game.on_player_disconnected(pid)
        if self.manifest.on_disconnect == "freeze":   # Spiel läuft ohne ihn weiter, sein Platz ruht
            self.out.broadcast("notice", {"text": f"{self.players[pid].name} ist weg", "level": "warn"})
            return
        if self.manifest.on_disconnect == "ai" and self.manifest.supports_ai:
            self._take_over(pid)
        else:
            self.missing.add(pid)
        self.out.broadcast("notice", {"text": f"{self.players[pid].name} ist weg"
                                      + (" – die KI übernimmt" if pid in self.takeover else " – Pause"),
                                      "level": "warn"})

    def player_reconnected(self, pid: str) -> None:
        if pid not in self.players:
            return
        if not self.players[pid].is_ai:
            self.takeover.discard(pid)
            self.ais.pop(pid, None)
        self.missing.discard(pid)
        self.game.on_player_reconnected(pid)
        self.out.send(pid, "game.load", self.load_message(pid))
        self._last_views.pop(pid, None)        # aktuelle Sicht beim nächsten Tick neu senden
        if self.state == AppState.COUNTDOWN:
            self.out.send(pid, "game.countdown", {"seconds": self.countdown_s})

    def player_left(self, pid: str) -> None:
        """Spieler hat den Tisch verlassen oder wurde entfernt: Die KI spielt seinen Platz zu Ende."""
        p = self.players.get(pid)
        if p is None or p.is_ai:
            return
        self.game.on_player_disconnected(pid)
        self.missing.discard(pid)
        if self.manifest.supports_ai:
            self._take_over(pid)
        else:
            self.game.on_player_left(pid)
        self.out.broadcast("notice", {"text": f"{p.name} hat den Tisch verlassen"
                                      + (" – die KI übernimmt" if pid in self.takeover else ""), "level": "info"})

    def player_removed(self, pid: str) -> None:
        """Schonfrist abgelaufen: Platz bleibt im Spiel, die KI übernimmt dauerhaft. Ohne KI entscheidet
        das Spiel (on_player_left), sonst bliebe die Partie für immer pausiert."""
        if self.manifest.on_disconnect == "freeze":
            if pid in self.players:
                self.game.on_player_left(pid)
            return
        if pid not in self.missing:
            return
        self.missing.discard(pid)
        if self.manifest.supports_ai:
            self._take_over(pid)
        else:
            self.game.on_player_left(pid)

    def toggle_pause(self, by: str | None = None) -> bool:
        """Spielleiter: Pause an/aus. Weiter geht es mit einem kurzen Countdown (siehe tick)."""
        self.host_paused = not self.host_paused
        self.paused_by = by if self.host_paused else None
        return self.host_paused

    def pause_info(self) -> dict:
        """Für die Handys: pausiert? von wem? auf wen wird gewartet?"""
        return {"paused": self.paused, "by": self.paused_by if self.host_paused else None,
                "waiting": sorted(self.players[pid].name for pid in self.missing)}

    def quit(self) -> None:
        self.active = False

    @property
    def paused(self) -> bool:
        return self.host_paused or bool(self.missing)

    def _make_ai(self, p: PlayerSlot, difficulty: float) -> AIController:
        return self.entry.module.create_ai(p.pid, SEAT_GEOMETRY[p.seat], difficulty, self._ai_rng)

    def _take_over(self, pid: str) -> None:
        self.takeover.add(pid)
        self.ais[pid] = self._make_ai(self.players[pid], AI_TAKEOVER_DIFFICULTY)

    # --- Ablauf --------------------------------------------------------------------------------
    async def run(self) -> None:
        try:
            await self._countdown()
            if self.active:
                self.game.start()
                self._play_sound("core/go")
                self._set_state(AppState.PLAYING)
                await self._play()
            if self.active and self.result is not None:
                await self._results()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Spiel %s abgestürzt", self.manifest.id)
            self.out.broadcast("notice", {"text": "Das Spiel ist abgestürzt.", "level": "warn"})
            self.result = None
        finally:
            if self.status is not None:
                self.status.set_game(None)
            self.out.runner_finished(self.result)

    def _set_state(self, state: AppState) -> None:
        self.state = state
        self.out.runner_state(state)

    async def _countdown(self) -> None:
        self._set_state(AppState.COUNTDOWN)
        for pid in self.humans():
            self.out.send(pid, "game.load", self.load_message(pid))
        if self.status is not None:
            self.status.set_game(self._title())
        start = time.monotonic()
        shown = None
        while self.active:
            left = self.countdown_s - (time.monotonic() - start)
            if left <= 0:
                return
            n = int(left) + 1
            frac = 1 - (left - int(left))            # verstrichener Anteil der aktuellen Sekunde
            if n != shown:
                shown = n
                self.out.broadcast("game.countdown", {"seconds": n})
                self._play_sound("core/countdown")
            self._drain_inputs()
            self._draw()
            dim(self.canvas, 0.25)
            self._countdown_overlay(n, frac)
            self._show()
            await asyncio.sleep(1 / 30)
        if self.active:                              # Startsignal: Rand blitzt kurz weiß
            for _ in range(GO_FRAMES):
                self._draw()
                render_go(self.canvas)
                self._show()
                await asyncio.sleep(1 / 30)

    def _countdown_overlay(self, n: int, frac: float) -> None:
        m = self.manifest
        facing = m.facing if m.seat_mode == "none" else None
        render_countdown(self.canvas, n, frac, [(p.seat, p.color) for p in self.players.values()], facing)

    def _title(self) -> StatusContent:
        """Spielname für den Countdown. Nur einmal setzen: Jeder neue Inhalt startet den Lauftext von vorn,
        deshalb steht die Zahl nur auf der Matrix. Das Tempo reicht, damit ein langer Name ganz durchläuft."""
        name = self.manifest.name
        travel = STATUS_WIDTH + len(text_columns(name))
        speed = max(StatusContent.scroll_speed, travel / max(1.0, self.countdown_s))
        return StatusContent(kind="text", text=name, scroll_speed=speed)

    async def _play(self) -> None:
        period = 1 / self.manifest.tick_hz
        next_t = time.monotonic()
        while self.active:
            next_t += period
            self.tick(period)
            if self.result is not None:
                return
            delay = next_t - time.monotonic()
            if delay < -5 * period:     # stark im Rückstand → neu synchronisieren statt aufholen
                self.overruns += 1
                next_t = time.monotonic()
            await asyncio.sleep(max(0.0, delay))

    def tick(self, dt: float) -> None:
        """Ein Spielschritt. Öffentlich, damit Tests ohne Event-Loop laufen können."""
        t0 = time.perf_counter()
        paused = self.paused
        info = self.pause_info()
        if info != self._pause_info:                 # Pause beginnt, endet oder jemand anderes fehlt
            if self._pause_info["paused"] and not paused:
                self.resume_left = RESUME_S
            self._pause_info = info
            self.out.broadcast("game.paused", info)
            if paused and self.status is not None:
                self.status.set_game(StatusContent(kind="text", text="PAUSE"))
        holding = paused or self.resume_left > 0
        if holding != (self.state == AppState.PAUSED):
            self._set_state(AppState.PAUSED if holding else AppState.PLAYING)
        self._drain_inputs(discard=holding)          # in der Pause zählt kein Tipp (z. B. Fehlstart)
        if not holding:
            for pid, ai in self.ais.items():
                for data in ai.think(self.game, dt):
                    self.game.on_input(pid, data)
            self.game.update(dt)
            self.ctx.now += dt
        self._draw()
        if paused:
            dim(self.canvas, 0.35)
            render_pause(self.canvas)
        elif self.resume_left > 0:
            n_before = int(self.resume_left - 1e-9) + 1
            self.resume_left = max(0.0, self.resume_left - dt)
            dim(self.canvas, 0.25)
            n = int(self.resume_left - 1e-9) + 1
            if self.resume_left > 0:
                if n != n_before or self.resume_left + dt >= RESUME_S:
                    self.out.broadcast("game.countdown", {"seconds": n})
                    if self.status is not None:
                        self.status.set_game(StatusContent(kind="text", text=str(n)))
                self._countdown_overlay(n, 1 - (self.resume_left - int(self.resume_left - 1e-9)))
            else:
                render_go(self.canvas)
        self._show()
        self._publish_views()
        self._flush_ctx()
        if (r := self.game.result()) is not None:
            self.result = r
        self._tick_ms.append((time.perf_counter() - t0) * 1000)

    def tick_stats(self) -> dict:
        """Dauer eines Ticks (KI, update, render, Verteilen) in ms – Budget laut Entwurf < 5 ms."""
        ticks = sorted(self._tick_ms)
        if not ticks:
            return {"game": self.manifest.id, "n": 0, "overruns": self.overruns}
        return {"game": self.manifest.id, "n": len(ticks), "overruns": self.overruns,
                "p50": round(ticks[len(ticks) // 2], 2), "p95": round(ticks[int(len(ticks) * 0.95) - 1], 2),
                "max": round(ticks[-1], 2), "running_s": round(time.monotonic() - self.started)}

    async def _results(self) -> None:
        self._set_state(AppState.RESULTS)
        r = self.result
        assert r is not None
        self.out.broadcast("game.over", {"result": {**asdict(r), "names": {pid: p.name for pid, p in self.players.items()}}})
        self._play_sound("core/win")
        if self.status is not None:
            self.status.set_game(StatusContent(kind="scroll", text=r.text))
        winner_colors = [self.players[pid].color for pid in r.winners if pid in self.players] or [(255, 255, 255)]
        start = time.monotonic()
        while self.active and (t := time.monotonic() - start) < RESULTS_S:
            self._draw()
            dim(self.canvas, 0.3)
            if int(t * 3) % 2 == 0:   # Rahmen in Siegerfarbe blinkt
                color = winner_colors[int(t) % len(winner_colors)]
                self.canvas.rect(0, 0, self.canvas.width, self.canvas.height, color, fill=False)
            self._show()
            await asyncio.sleep(1 / 15)

    # --- Hilfen ------------------------------------------------------------------------------------
    def _draw(self) -> None:
        """Grundbild, dann zeichnet das Spiel darüber: ungenutzte Matrixfläche neben dem Spielfeld
        schwach weiß (damit sie nicht wie Spielfeld wirkt), Spielerfelder in Spielerfarbe."""
        c, f = self.canvas, self.ctx.field
        if self.margin and (f.w, f.h) != (c.width, c.height):
            c.clear((self.margin,) * 3)
            c.rect(f.x0, f.y0, f.w, f.h, (0, 0, 0))
        else:
            c.clear()
        for p in self.players.values():
            c.lamp(p.number, p.color)
        self.game.render(c)

    def _drain_inputs(self, discard: bool = False) -> None:
        while self.inputs:
            pid, data, t = self.inputs.popleft()
            if discard:
                continue
            if not self._input_stamp:
                self._input_stamp = t
            self.ctx.input_age = time.monotonic() - t
            self.game.on_input(pid, data)
        self.ctx.input_age = 0.0               # KI-Eingaben sind sofort „angekommen“

    def _play_sound(self, name: str) -> None:
        if self.audio is not None:
            self.audio.play(name)

    def _show(self) -> None:
        if self.matrix is not None:
            self.matrix.show(self.canvas.freeze(self._input_stamp))
        self._input_stamp = 0.0

    def _publish_views(self) -> None:
        wall = time.monotonic()
        if wall - self._last_view_t >= 1 / VIEW_HZ:
            self._last_view_t = wall
            for pid in self.humans():
                view = self.game.player_view(pid)
                if view != self._last_views.get(pid):
                    self._last_views[pid] = view
                    self.out.send(pid, "game.view", view)
            if (self.status is not None and not self.paused and self.resume_left <= 0
                    and (content := self.game.status_view()) is not None):
                self.status.set_game(content)   # StatusService schreibt nur bei Änderung
        if wall - self._last_spec_t >= 1 / SPECTATE_HZ:
            self._last_spec_t = wall
            spec = self.game.spectator_view()
            if spec != self._last_spectate:
                self._last_spectate = spec
                self.out.send_spectators("game.spectate", spec)

    def _flush_ctx(self) -> None:
        ctx = self.ctx
        for name, where in ctx.sounds:
            if where in ("device", "both"):
                self._play_sound(f"{self.manifest.id}/{name}")
            if where in ("phones", "both"):
                self.out.broadcast("fx", {"sound": name})
        for pid, fx in ctx.fx:
            self.out.send(pid, "fx", fx)
        for pid, event, data in ctx.events:
            msg = {"name": event, "data": data}
            if pid is None:
                self.out.broadcast("game.event", msg)
            else:
                self.out.send(pid, "game.event", msg)
        ctx.sounds.clear()
        ctx.fx.clear()
        ctx.events.clear()

    @property
    def last_spectate(self) -> dict | None:
        return self._last_spectate
