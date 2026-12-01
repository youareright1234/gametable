"""Pong auf dem 11×11-Feld, zu zweit gegenüber auf der ganzen Matrix (ARCHITECTURE.md 3.1a).

Feld-Koordinaten: Pixel i deckt [i, i+1) ab. Der Ball bewegt sich im Inneren [1, w−1) × [1, h−1);
Zeile/Spalte 0 und w−1 bzw. h−1 sind die Schlägerbahnen (N: y=0, S: y=h−1, W: x=0, E: x=w−1).
Die Feldgröße kommt aus ctx.field (siehe field_for in __init__.py).
Seiten ohne Spieler und ausgeschiedene Seiten sind Wände. Die Ecken sind Blöcke.
Die Leben stehen auf der Statusanzeige; die Spielerfelder leuchten, solange der Spieler dabei ist,
und blinken nach einem Gegentor, während das Spielfeld kurz in seiner Farbe aufleuchtet.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from gametable.display.canvas import Canvas
from gametable.games.api import GameModule, GameResult, PlayerSlot, Seat, StatusContent, status_scores

SIZE = 11                               # quadratisches Feld bei 3–4 Spielern
LO, HI = 1.0, SIZE - 1.0                # Inneres des quadratischen Feldes (KI-Tests, fold)
PADDLE_LEN = 3
PADDLE_SPEED = 14.0                     # px/s
SERVE_DELAY = 1.0                       # s bis zum Aufschlag
MAX_BOUNCE = math.radians(55)           # Abprallwinkel am Schlägerrand
SPEEDS = {"langsam": (4.5, 9.0), "normal": (6.0, 12.0), "schnell": (8.0, 15.0)}   # Start, Maximum in px/s
SPEEDUP = 1.06

WALL = (55, 55, 55)
CORNER = (35, 35, 35)
BALL = (255, 255, 255)
GOAL_BLINK = 1.0                        # s: Spielerfeld blinkt nach einem Gegentor
GOAL_FLASH = 0.35                       # s: Spielfeld leuchtet in der Farbe dessen auf, der das Tor bekam


class PongSettings(BaseModel):
    lives: int = Field(5, ge=1, le=5, title="Leben")
    speed: Literal["langsam", "normal", "schnell"] = Field("normal", title="Tempo")


@dataclass
class Paddle:
    slot: PlayerSlot
    pos: float                           # erstes Pixel des Schlägers entlang der Bahn
    lives: int
    axis: float = 0.0                    # Welt-Richtung entlang der Bahn: -1, 0, +1
    target: float | None = None          # Zielposition vom Schieberegler (hat Vorrang vor axis)

    @property
    def alive(self) -> bool:
        return self.lives > 0

    @property
    def center(self) -> float:
        return self.pos + PADDLE_LEN / 2


def horizontal(seat: Seat) -> bool:
    """N/S-Bahnen laufen entlang x, W/E-Bahnen entlang y."""
    return seat in ("N", "S")


class Pong(GameModule):
    def __init__(self, ctx, players: list[PlayerSlot], settings: PongSettings | None) -> None:
        super().__init__(ctx, players, settings or PongSettings())
        s: PongSettings = self.settings   # type: ignore[assignment]
        self.start_speed, self.max_speed = SPEEDS[s.speed]
        self.w, self.h = ctx.field.w, ctx.field.h
        self.hi_x, self.hi_y = self.w - 1.0, self.h - 1.0
        self.paddles: dict[str, Paddle] = {p.pid: Paddle(p, (self._len(p.seat) - PADDLE_LEN) / 2, s.lives)
                                           for p in players}
        self.by_seat: dict[Seat, Paddle] = {p.slot.seat: p for p in self.paddles.values()}
        self.x, self.y = self.w / 2, self.h / 2
        self.vx = self.vy = 0.0
        self.speed = self.start_speed
        self.serve_timer = SERVE_DELAY
        self.serve_to: Seat | None = None
        self.last_goal: Seat | None = None
        self.blink: dict[Seat, float] = {}     # Platz → Restzeit des Tor-Blinkens
        self.hits = 0
        self.out_order: list[str] = []          # ausgeschiedene Spieler in Reihenfolge
        # Zuletzt gezeichnetes Bild (B5): Ballpixel und Schlägeranfang je Platz vor diesem Takt
        self.drawn_ball: tuple[int, int] = (int(self.x), int(self.y))
        self.drawn_start: dict[Seat, int] = {}

    def _len(self, seat: Seat) -> int:
        """Länge der Bahn entlang der Bewegungsrichtung des Schlägers (mit Eckblöcken)."""
        return self.w if horizontal(seat) else self.h

    def hi(self, seat: Seat) -> float:
        return self.hi_x if horizontal(seat) else self.hi_y

    # --- Lebenszyklus -------------------------------------------------------------
    def start(self) -> None:
        self._prepare_serve(None)

    def _alive_seats(self) -> list[Seat]:
        return [seat for seat, p in self.by_seat.items() if p.alive]

    def _prepare_serve(self, toward: Seat | None) -> None:
        self.x, self.y = self.w / 2, self.h / 2
        self.vx = self.vy = 0.0
        self.speed = self.start_speed
        self.serve_timer = SERVE_DELAY
        alive = self._alive_seats()
        self.serve_to = toward if toward in alive else (self.ctx.rng.choice(alive) if alive else None)

    def _serve(self) -> None:
        seat = self.serve_to or "S"
        angle = self.ctx.rng.uniform(-math.radians(35), math.radians(35))
        along, across = math.sin(angle) * self.speed, math.cos(angle) * self.speed
        # "across" zeigt auf die Seite, die den Aufschlag bekommt
        if seat == "N":
            self.vx, self.vy = along, -across
        elif seat == "S":
            self.vx, self.vy = along, across
        elif seat == "W":
            self.vx, self.vy = -across, along
        else:
            self.vx, self.vy = across, along

    def update(self, dt: float) -> None:
        self.blink = {seat: left - dt for seat, left in self.blink.items() if left > dt}
        self.drawn_ball = (int(self.x), int(self.y))
        self.drawn_start = {seat: round(p.pos) for seat, p in self.by_seat.items()}
        for p in self.paddles.values():
            if p.alive:
                if p.target is not None:   # zum Ziel fahren, aber nicht schneller als PADDLE_SPEED
                    step = PADDLE_SPEED * dt
                    p.pos += max(-step, min(step, p.target - p.pos))
                else:
                    p.pos += p.axis * PADDLE_SPEED * dt
                p.pos = min(max(p.pos, LO), self.hi(p.slot.seat) - PADDLE_LEN)
        if self.result() is not None:
            return
        if self.serve_timer > 0:
            self.serve_timer -= dt
            if self.serve_timer <= 0:
                self._serve()
            return
        # Teilschritte ≤ 0,5 px, damit der Ball keine Bahn überspringt
        steps = max(1, math.ceil(self.speed * dt / 0.5))
        h = dt / steps
        for _ in range(steps):
            self.x += self.vx * h
            self.y += self.vy * h
            # In einer Ecke kann der Ball zwei Ränder im selben Teilschritt erreichen. Dann zählt
            # der zuerst überquerte Rand; nach dessen Abprall wird der zweite erneut geprüft.
            for _ in range(2):
                crossed = self._first_crossed()
                if crossed is None:
                    break
                seat, ago = crossed
                if self._edge(seat, ago):
                    return

    def _first_crossed(self) -> tuple[Seat, float] | None:
        """Welcher Rand wurde zuerst überquert, und wie lange ist das her (in s)?"""
        found: list[tuple[float, Seat]] = []
        if self.y < LO and self.vy < 0:
            found.append(((LO - self.y) / -self.vy, "N"))
        if self.y >= self.hi_y and self.vy > 0:
            found.append(((self.y - self.hi_y) / self.vy, "S"))
        if self.x < LO and self.vx < 0:
            found.append(((LO - self.x) / -self.vx, "W"))
        if self.x >= self.hi_x and self.vx > 0:
            found.append(((self.x - self.hi_x) / self.vx, "E"))
        if not found:
            return None
        ago, seat = max(found)        # am längsten her = zuerst überquert
        return seat, ago

    def _edge(self, seat: Seat, ago: float = 0.0) -> bool:
        """Ball erreicht die Bahn von `seat`. Gibt True zurück, wenn ein Tor fiel.
        `ago`: so lange ist das Überqueren her – die Trefferstelle wird am Überquerungspunkt gemessen."""
        p = self.by_seat.get(seat)
        if p is None or not p.alive:
            self._reflect(seat)
            return False
        if horizontal(seat):
            along = self.x - self.vx * ago
        else:
            along = self.y - self.vy * ago
        along = min(max(along, LO), self.hi(seat) - 1e-9)
        if self._covers(seat, p, int(along)):
            self._bounce(seat, p, along)
            return False
        p.lives -= 1
        if p.lives == 0:
            self.out_order.append(p.slot.pid)
        self.last_goal = seat
        self.blink[seat] = GOAL_BLINK
        self.ctx.sound("goal", where="both")
        self.ctx.vibrate(p.slot.pid, [250])
        self._prepare_serve(seat)
        return True

    def _covers(self, seat: Seat, p: Paddle, pixel: int) -> bool:
        """Trifft der Ball den Schläger? Pixelgenau wie gezeichnet (B5): Es zählt die Trefferstelle
        gegen den Schläger jetzt, und außerdem das zuletzt gezeigte Bild. Stand der Ball dort schon
        direkt vor dem Schläger, ist das ein Treffer, auch wenn Ball oder Schläger im letzten Takt
        noch ein Pixel weitergerückt sind."""
        def on(start: int, px: int) -> bool:
            return start <= px < start + PADDLE_LEN
        if on(round(p.pos), pixel):
            return True
        bx, by = self.drawn_ball
        along, across = (bx, by) if horizontal(seat) else (by, bx)
        adjacent = {"N": int(LO), "W": int(LO), "S": int(self.hi_y) - 1, "E": int(self.hi_x) - 1}[seat]
        if across != adjacent:                 # Ball war im letzten Bild noch nicht an dieser Bahn
            return False
        drawn = self.drawn_start.get(seat, round(p.pos))
        if on(drawn, along) or on(round(p.pos), along) or on(drawn, pixel):
            return True
        # Kulanz an der Ecke (B18): Lag der Ball schräg neben dem Schlägerende und flog auf den Schläger
        # zu, sieht das wie ein Treffer auf die Ecke aus – auch wenn er den Rand knapp daneben überquert.
        v_along = self.vx if horizontal(seat) else self.vy
        for start in {drawn, round(p.pos)}:
            if (along == start - 1 and v_along > 0) or (along == start + PADDLE_LEN and v_along < 0):
                return True
        return False

    def _reflect(self, seat: Seat) -> None:
        if seat == "N":
            self.y, self.vy = 2 * LO - self.y, abs(self.vy)
        elif seat == "S":
            self.y, self.vy = 2 * self.hi_y - self.y, -abs(self.vy)
        elif seat == "W":
            self.x, self.vx = 2 * LO - self.x, abs(self.vx)
        else:
            self.x, self.vx = 2 * self.hi_x - self.x, -abs(self.vx)
        self.ctx.sound("wall")

    def _bounce(self, seat: Seat, p: Paddle, along: float) -> None:
        """Abprallwinkel hängt von der Trefferstelle ab: Mitte gerade, Rand schräg."""
        self._reflect(seat)
        self.hits += 1
        self.speed = min(self.speed * SPEEDUP, self.max_speed)
        offset = max(-1.0, min(1.0, (along - p.center) / (PADDLE_LEN / 2 + 0.5)))
        a, c = math.sin(offset * MAX_BOUNCE) * self.speed, math.cos(offset * MAX_BOUNCE) * self.speed
        if horizontal(seat):
            self.vx, self.vy = a, c if seat == "N" else -c
        else:
            self.vx, self.vy = (c if seat == "W" else -c), a
        self.ctx.sound("hit")
        self.ctx.vibrate(p.slot.pid, [30])

    def result(self) -> GameResult | None:
        alive = [p for p in self.paddles.values() if p.alive]
        if len(alive) > 1:
            return None
        winners = [p.slot.pid for p in alive]
        text = f"{alive[0].slot.name} gewinnt" if alive else "Unentschieden"
        ranking = winners + self.out_order[::-1]   # wer zuletzt ausschied, ist Zweiter
        return GameResult(winners, text, {p.slot.pid: p.lives for p in self.paddles.values()}, ranking)

    # --- Eingaben -----------------------------------------------------------------------
    def on_input(self, pid: str, data: dict) -> None:
        """{"pos": 0…1} = Schieberegler (links → rechts aus Sicht des Platzes),
        {"axis": -1|0|1} = Tasten/KI (nach links/rechts fahren)."""
        p = self.paddles.get(pid)
        if p is None:
            return
        geo = self.ctx.seat(pid)
        r = geo.right[0] if horizontal(p.slot.seat) else geo.right[1]   # +1 oder −1
        try:
            if "pos" in data:
                local = max(0.0, min(1.0, float(data["pos"])))
                world = local if r > 0 else 1.0 - local
                p.target = LO + world * (self.hi(p.slot.seat) - PADDLE_LEN - LO)
                p.axis = 0.0
            else:
                p.axis = max(-1.0, min(1.0, float(data.get("axis", 0)))) * r
                p.target = None
        except (TypeError, ValueError):
            return

    def on_player_disconnected(self, pid: str) -> None:
        if (p := self.paddles.get(pid)) is not None:
            p.axis, p.target = 0.0, None      # kontinuierliche Eingabe auf neutral

    # --- Darstellung ----------------------------------------------------------------------
    def render(self, canvas: Canvas) -> None:
        f = self.ctx.field
        field = canvas.sub(f.x0, f.y0, f.w, f.h)
        if self.result() is not None:          # Ergebnisbild: update() läuft nicht mehr, nichts nachleuchten
            self.blink.clear()
        for seat, left in self.blink.items():
            since = GOAL_BLINK - left
            if since < GOAL_FLASH:             # Aufleuchten, klingt schnell ab
                level = 0.5 * (1 - since / GOAL_FLASH)
                field.clear(tuple(int(c * level) for c in self.by_seat[seat].slot.color))
        for x, y in ((0, 0), (self.w - 1, 0), (0, self.h - 1), (self.w - 1, self.h - 1)):
            field.set(x, y, CORNER)
        for seat in ("N", "E", "S", "W"):
            p = self.by_seat.get(seat)
            cells = self._lane(seat)
            if p is None:
                color = WALL
            elif not p.alive:
                color = tuple(c // 5 for c in p.slot.color)   # ausgeschieden: gedimmte Wand
            else:
                tint = tuple(c // 14 for c in p.slot.color)    # Bahn leicht in Spielerfarbe
                for x, y in cells:
                    field.set(x, y, tint)
                start = round(p.pos)
                for i in range(start, start + PADDLE_LEN):
                    field.set(*((i, cells[0][1]) if horizontal(seat) else (cells[0][0], i)), p.slot.color)
                continue
            for x, y in cells:
                field.set(x, y, color)
        if self.serve_timer > 0:
            if int(self.serve_timer * 6) % 2 == 0:
                field.set(int(self.x), int(self.y), BALL)
        else:
            field.set(int(self.x), int(self.y), BALL)
        self._render_lamps(canvas)

    def _lane(self, seat: Seat) -> list[tuple[int, int]]:
        w, h = self.w, self.h
        if seat == "N":
            return [(i, 0) for i in range(1, w - 1)]
        if seat == "S":
            return [(i, h - 1) for i in range(1, w - 1)]
        if seat == "W":
            return [(0, i) for i in range(1, h - 1)]
        return [(w - 1, i) for i in range(1, h - 1)]

    def _render_lamps(self, canvas: Canvas) -> None:
        """Spielerfeld an, solange der Spieler dabei ist; nach einem Gegentor blinkt es."""
        for seat, p in self.by_seat.items():
            on = p.alive
            if seat in self.blink:
                on = int((GOAL_BLINK - self.blink[seat]) * 8) % 2 == 0
            canvas.lamp(p.slot.number, p.slot.color if on else (0, 0, 0))

    # --- Sichten -------------------------------------------------------------------------
    def player_view(self, pid: str) -> dict:
        p = self.paddles[pid]
        s: PongSettings = self.settings   # type: ignore[assignment]
        return {"lives": p.lives, "max_lives": s.lives, "alive": p.alive}

    def spectator_view(self) -> dict:
        return {"lives": {p.slot.number: p.lives for p in self.paddles.values()},
                "names": {p.slot.number: p.slot.name for p in self.paddles.values()}}

    def status_view(self) -> StatusContent:
        return StatusContent(kind="scores", scores=status_scores({p.slot.number: p.lives for p in self.paddles.values()}))
