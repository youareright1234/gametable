"""Airhockey zu zweit über die lange Seite: West gegen Ost auf der ganzen Matrix (Prototyp).

Welt-Koordinaten wie überall: Pixel i deckt [i, i+1) ab, Mittelpunkte liegen bei i + 0,5.
Puck und Schläger sind Kreise mit Kommazahl-Positionen. Gezeichnet wird jeder als ein volles Pixel,
und zwar das, in dem sein Mittelpunkt liegt (weich über mehrere Pixel verteilt irritierte am Tisch).

Jeder hat eine Hälfte (W: x < 7, O: x ≥ 7), dazwischen eine schwache Mittellinie (Spalten 6 und 7).
Die Schmalseiten (Spalte 0 bzw. 13) sind sichtbare Bande, mittig darin liegt das eigene Tor (GOAL_W Zeilen).
Erreicht der Puck im Tor die Bandenspalte, ist es ein Tor; daneben prallt er ab.
Die Längsseiten haben keine eigene Bandenspalte: Dort ist der Rand der Matrix die Bande.
Der Schläger fährt zur Stelle, auf die der Finger zeigt (Touchfeld = eigene Hälfte), höchstens mit
MALLET_SPEED. Beim Treffen bekommt der Puck den Schwung des Schlägers mit.

Ende: wer zuerst die eingestellte Zahl Tore hat, oder nach der eingestellten Zeit; dann gewinnt, wer vorn liegt.
Alle Stellschrauben stehen hier oben.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from gametable.display.canvas import Canvas
from gametable.games.api import GameModule, GameResult, PlayerSlot, Seat, StatusContent, status_scores

GOAL_W = 5                              # Torbreite in Zeilen, mittig an der Schmalseite

PUCK_R = 0.5                            # Abstand des Puck-Mittelpunkts zur Bande beim Abprallen
HIT_R = 1.0                             # Mittelpunktabstand Schläger–Puck bei Berührung (= Pixel berühren sich)
MALLET_SPEED = 24.0                     # px/s: so schnell folgt der Schläger dem Finger
PUCK_MAX = 18.0                         # px/s Höchsttempo des Pucks
FRICTION = 0.25                         # 1/s: Puck verliert je Sekunde etwa 22 % Tempo
WALL_BOUNCE = 0.9                       # Anteil des Tempos, der an der Bande bleibt
HIT_BOUNCE = 0.9                        # Abprall am Schläger (zusätzlich zum Schwung des Schlägers)
HIT_QUIET = 0.15                        # s: so lange nach einem Treffer zählt derselbe Schläger nicht erneut
STEP = 0.25                             # px: höchstens so weit bewegt sich etwas je Teilschritt
FACEOFF_SPEED = 3.0                     # px/s: Anstoß aus der Mitte rollt langsam zu einer Seite
SERVE_DELAY = 1.0                       # s Pause nach einem Tor, der Puck blinkt
CORNER_R = 1.2                          # abgerundete Ecken (für den Puck-Mittelpunkt): kein Festklemmen
STUCK_S = 3.0                           # s: liegt der Puck so lange fast still, bekommt er einen Schubs
STUCK_SPEED = 0.4                       # px/s: darunter gilt er als still
NUDGE_SPEED = 2.5                       # px/s Schubs zur Tischmitte

GOAL_FLASH = 0.35                       # s: Feld leuchtet in der Farbe dessen auf, der getroffen hat
GOAL_BLINK = 1.0                        # s: getroffenes Tor blinkt
PUCK = (255, 255, 255)
END_WALL = (60, 60, 60)                 # Bande an den Schmalseiten neben dem Tor
CENTER_LINE = (32, 32, 32)              # Mittellinie, schwächer als die Bande
END = 1                                 # Breite der Bandenspalte an jeder Schmalseite


class AirhockeySettings(BaseModel):
    goals: Literal[5, 10, 15] = Field(10, title="Tore zum Sieg")
    minutes: Literal[2, 3, 5] = Field(2, title="Minuten")


@dataclass
class Mallet:
    slot: PlayerSlot
    x: float
    y: float
    tx: float                            # Ziel vom Touchfeld (Welt)
    ty: float
    vx: float = 0.0                      # Tempo im letzten Teilschritt (für den Schwung beim Treffen)
    vy: float = 0.0
    sx: float = 0.0                      # geplanter Weg in diesem Takt
    sy: float = 0.0
    goals: int = 0
    last_hit: float = -1.0               # Spielzeit des letzten hörbaren Treffers


class Airhockey(GameModule):
    def __init__(self, ctx, players: list[PlayerSlot], settings: AirhockeySettings | None) -> None:
        super().__init__(ctx, players, settings or AirhockeySettings())
        s: AirhockeySettings = self.settings   # type: ignore[assignment]
        self.goals_to_win = s.goals
        self.duration = s.minutes * 60.0
        self.w, self.h = float(ctx.field.w), float(ctx.field.h)
        self.mid = self.w / 2
        self.x_lo, self.x_hi = END + PUCK_R, self.w - END - PUCK_R   # Puck-Mittelpunkt zwischen den Banden
        self.goal_lo = (ctx.field.h - GOAL_W) // 2           # erste Torzeile
        self.goal_hi = self.goal_lo + GOAL_W                  # erste Zeile nach dem Tor
        self.mallets: dict[str, Mallet] = {}
        for p in players:
            x, y = self.to_world(p.seat, 0.15, 0.5)          # Start: mittig vor dem eigenen Tor
            self.mallets[p.pid] = Mallet(p, x, y, x, y)
        self.by_seat: dict[Seat, Mallet] = {m.slot.seat: m for m in self.mallets.values()}
        self.px, self.py = self.mid, self.h / 2
        self.pvx = self.pvy = 0.0
        self.time = 0.0
        self.serve_timer = 0.0
        self.serve_to: Seat | None = None                   # nach einem Tor: Puck liegt in dieser Hälfte
        self.flash: tuple[Seat, float] | None = None        # (wer getroffen hat, Restzeit)
        self.blink: dict[Seat, float] = {}                  # getroffenes Tor → Restzeit des Blinkens
        self.hits = 0
        self.still = 0.0                                    # s, die der Puck schon fast stillliegt
        self.ended: GameResult | None = None

    # --- Geometrie ---------------------------------------------------------------------------
    def to_world(self, seat: Seat, fwd: float, right: float) -> tuple[float, float]:
        """Touchfeld (fwd 0 = eigene Torlinie … 1 = Mittellinie, right 0 = links … 1 = rechts aus eigener
        Sicht) → Mittelpunkt des Schlägers in Welt-Koordinaten, innerhalb der eigenen Hälfte."""
        fwd, right = min(max(fwd, 0.0), 1.0), min(max(right, 0.0), 1.0)
        depth = self.x_lo + fwd * (self.mid - PUCK_R - self.x_lo)
        across = PUCK_R + right * (self.h - 2 * PUCK_R)
        if seat == "W":                                     # blickt nach +x, rechts = +y
            return depth, across
        return self.w - depth, self.h - across             # O: blickt nach −x, rechts = −y

    def half_bounds(self, seat: Seat) -> tuple[float, float]:
        return (self.x_lo, self.mid - PUCK_R) if seat == "W" else (self.mid + PUCK_R, self.x_hi)

    def in_goal_mouth(self, y: float) -> bool:
        return self.goal_lo <= y < self.goal_hi

    @property
    def time_left(self) -> float:
        return max(0.0, self.duration - self.time)

    @property
    def serving(self) -> bool:
        return self.serve_timer > 0

    # --- Lebenszyklus ------------------------------------------------------------------------
    def start(self) -> None:
        self._faceoff()

    def _faceoff(self) -> None:
        """Anstoß: Puck in der Mitte, rollt langsam zu einer zufälligen Seite."""
        self.px, self.py = self.mid, self.h / 2
        angle = self.ctx.rng.uniform(-math.radians(30), math.radians(30))
        side = self.ctx.rng.choice((-1, 1))
        self.pvx, self.pvy = side * math.cos(angle) * FACEOFF_SPEED, math.sin(angle) * FACEOFF_SPEED

    def update(self, dt: float) -> None:
        if self.ended is not None:
            return
        self.blink = {seat: left - dt for seat, left in self.blink.items() if left > dt}
        if self.flash is not None:
            self.flash = (self.flash[0], self.flash[1] - dt) if self.flash[1] > dt else None
        self.time += dt
        if self.time >= self.duration:
            self._finish()
            return
        if self.serving:
            self.serve_timer -= dt
            self._plan_mallets(dt)
            self._move_mallets(1, dt)
            if not self.serving:
                self.pvx = self.pvy = 0.0                    # Puck liegt still in der Hälfte des Getroffenen
            return
        # Teilschritte: weder Puck noch Schläger bewegen sich mehr als STEP px weit
        speed = math.hypot(self.pvx, self.pvy) + MALLET_SPEED
        steps = max(1, math.ceil(speed * dt / STEP))
        h = dt / steps
        damp = math.exp(-FRICTION * h)
        self._plan_mallets(dt)
        for _ in range(steps):
            self._move_mallets(steps, dt)
            self.px += self.pvx * h
            self.py += self.pvy * h
            self.pvx *= damp
            self.pvy *= damp
            for m in self.mallets.values():
                self._collide(m)
            if self._walls():
                return
        self._unstick(dt)

    def _unstick(self, dt: float) -> None:
        """Liegt der Puck lange still (z. B. an der Bande, wo kein Schläger ihn herausholt), rollt er zur Mitte."""
        if math.hypot(self.pvx, self.pvy) >= STUCK_SPEED:
            self.still = 0.0
            return
        self.still += dt
        if self.still < STUCK_S:
            return
        self.still = 0.0
        dx, dy = self.mid - self.px, self.h / 2 - self.py
        n = math.hypot(dx, dy)
        if n > 1e-6:
            self.pvx, self.pvy = dx / n * NUDGE_SPEED, dy / n * NUDGE_SPEED

    def _plan_mallets(self, dt: float) -> None:
        """Weg jedes Schlägers in diesem Takt: zum Ziel, höchstens MALLET_SPEED. Er wird gleichmäßig
        auf die Teilschritte verteilt, damit das Tempo beim Treffen stimmt."""
        step = MALLET_SPEED * dt
        for m in self.mallets.values():
            dx, dy = m.tx - m.x, m.ty - m.y
            dist = math.hypot(dx, dy)
            k = 1.0 if dist <= step else step / dist
            m.sx, m.sy = dx * k, dy * k
            m.vx, m.vy = m.sx / dt, m.sy / dt

    def _move_mallets(self, steps: int, dt: float) -> None:
        for m in self.mallets.values():
            m.x += m.sx / steps
            m.y += m.sy / steps
            m.vx, m.vy = m.sx / dt, m.sy / dt

    def _collide(self, m: Mallet) -> None:
        dx, dy = self.px - m.x, self.py - m.y
        dist = math.hypot(dx, dy)
        if dist >= HIT_R:
            return
        if dist < 1e-6:                                      # genau übereinander: zum Gegner wegschieben
            nx, ny = (1.0, 0.0) if m.slot.seat == "W" else (-1.0, 0.0)
        else:
            nx, ny = dx / dist, dy / dist
        # Puck aus dem Schläger schieben, an der Bande festhalten
        self.px, self.py = self.clamp_rink(m.x + nx * HIT_R, m.y + ny * HIT_R)
        rest = math.hypot(self.px - m.x, self.py - m.y)
        if rest < HIT_R - 1e-6:                              # Puck klemmt an der Bande: Schläger weicht und bremst
            dx, dy = self.px - m.x, self.py - m.y
            d = math.hypot(dx, dy) or 1.0
            m.x, m.y = self.px - dx / d * HIT_R, self.py - dy / d * HIT_R
            lo, hi = self.half_bounds(m.slot.seat)
            m.x, m.y = min(max(m.x, lo), hi), min(max(m.y, PUCK_R), self.h - PUCK_R)
            m.vx = m.vy = m.sx = m.sy = 0.0                  # Rest des Wegs in diesem Takt verfällt
        rel = (self.pvx - m.vx) * nx + (self.pvy - m.vy) * ny
        if rel >= 0:                                         # entfernen sich schon voneinander
            return
        self.pvx -= (1 + HIT_BOUNCE) * rel * nx
        self.pvy -= (1 + HIT_BOUNCE) * rel * ny
        speed = math.hypot(self.pvx, self.pvy)
        if speed > PUCK_MAX:
            self.pvx, self.pvy = self.pvx * PUCK_MAX / speed, self.pvy * PUCK_MAX / speed
        # Leises Anschieben und Nachschieben direkt nach einem Treffer zählen nicht und klingen nicht
        if -rel > 2.0 and self.time - m.last_hit > HIT_QUIET:
            m.last_hit = self.time
            self.hits += 1
            self.ctx.sound("hit")
            if not m.slot.is_ai:
                self.ctx.vibrate(m.slot.pid, [25])

    def _corner(self, x: float, y: float) -> tuple[float, float] | None:
        """Mittelpunkt des Eckbogens, falls (x, y) im Bereich einer abgerundeten Ecke liegt."""
        lx, hx = self.x_lo + CORNER_R, self.x_hi - CORNER_R
        ly, hy = PUCK_R + CORNER_R, self.h - PUCK_R - CORNER_R
        cx = lx if x < lx else hx if x > hx else None
        cy = ly if y < ly else hy if y > hy else None
        return None if cx is None or cy is None else (cx, cy)

    def clamp_rink(self, x: float, y: float) -> tuple[float, float]:
        """Nächster erlaubter Puck-Mittelpunkt (Rechteck mit abgerundeten Ecken)."""
        x = min(max(x, self.x_lo), self.x_hi)
        y = min(max(y, PUCK_R), self.h - PUCK_R)
        c = self._corner(x, y)
        if c is not None:
            dx, dy = x - c[0], y - c[1]
            d = math.hypot(dx, dy)
            if d > CORNER_R:
                x, y = c[0] + dx / d * CORNER_R, c[1] + dy / d * CORNER_R
        return x, y

    def _walls(self) -> bool:
        """Banden und Tore. Gibt True zurück, wenn ein Tor fiel."""
        c = self._corner(self.px, self.py)
        if c is not None:
            dx, dy = self.px - c[0], self.py - c[1]
            d = math.hypot(dx, dy)
            if d > CORNER_R:                                 # Abprall am Eckbogen
                nx, ny = dx / d, dy / d
                self.px, self.py = c[0] + nx * CORNER_R, c[1] + ny * CORNER_R
                vn = self.pvx * nx + self.pvy * ny
                if vn > 0:
                    self.pvx -= (1 + WALL_BOUNCE) * vn * nx
                    self.pvy -= (1 + WALL_BOUNCE) * vn * ny
                    self.ctx.sound("wall")
                return False
        lo_y, hi_y = PUCK_R, self.h - PUCK_R
        if self.py < lo_y:
            self.py, self.pvy = 2 * lo_y - self.py, abs(self.pvy) * WALL_BOUNCE
            self.ctx.sound("wall")
        elif self.py > hi_y:
            self.py, self.pvy = 2 * hi_y - self.py, -abs(self.pvy) * WALL_BOUNCE
            self.ctx.sound("wall")
        for seat, line in (("W", self.x_lo), ("E", self.x_hi)):
            crossed = self.px < line if seat == "W" else self.px > line
            if not crossed:
                continue
            if self.in_goal_mouth(self.py):
                self._goal(against=seat)
                return True
            self.px = 2 * line - self.px
            self.pvx = (abs(self.pvx) if seat == "W" else -abs(self.pvx)) * WALL_BOUNCE
            self.ctx.sound("wall")
        return False

    def _goal(self, against: Seat) -> None:
        loser = self.by_seat.get(against)
        scorer_seat: Seat = "E" if against == "W" else "W"
        scorer = self.by_seat.get(scorer_seat)
        if scorer is not None:
            scorer.goals += 1
        self.flash = (scorer_seat, GOAL_FLASH)
        self.blink[against] = GOAL_BLINK
        self.ctx.sound("goal", where="both")
        if loser is not None and not loser.slot.is_ai:
            self.ctx.vibrate(loser.slot.pid, [250])
        if scorer is not None and scorer.goals >= self.goals_to_win:
            self._finish()
            return
        # Wer das Tor bekam, hat den Puck: still in der Mitte seiner Hälfte
        self.serve_to = against
        self.px = self.mid / 2 if against == "W" else self.w - self.mid / 2
        self.py = self.h / 2
        self.pvx = self.pvy = 0.0
        self.serve_timer = SERVE_DELAY

    def _finish(self) -> None:
        ms = list(self.mallets.values())
        scores = {m.slot.pid: m.goals for m in ms}
        ms.sort(key=lambda m: -m.goals)
        if len(ms) == 2 and ms[0].goals == ms[1].goals:
            self.ended = GameResult([m.slot.pid for m in ms], f"Unentschieden {ms[0].goals}:{ms[1].goals}",
                                    scores, [m.slot.pid for m in ms])
            return
        a, b = ms[0], ms[-1]
        self.ended = GameResult([a.slot.pid], f"{a.slot.name} gewinnt {a.goals}:{b.goals}",
                                scores, [m.slot.pid for m in ms])

    def result(self) -> GameResult | None:
        return self.ended

    # --- Eingaben ----------------------------------------------------------------------------
    def on_input(self, pid: str, data: dict) -> None:
        """{"fwd": 0…1, "right": 0…1}: Stelle auf dem Touchfeld aus eigener Sicht
        (fwd 0 = eigene Torlinie, 1 = Mittellinie; right 0 = links, 1 = rechts)."""
        m = self.mallets.get(pid)
        if m is None:
            return
        try:
            fwd, right = float(data["fwd"]), float(data["right"])
        except (KeyError, TypeError, ValueError):
            return
        if not (math.isfinite(fwd) and math.isfinite(right)):
            return
        m.tx, m.ty = self.to_world(m.slot.seat, fwd, right)

    def on_player_disconnected(self, pid: str) -> None:
        if (m := self.mallets.get(pid)) is not None:
            m.tx, m.ty = m.x, m.y                            # Schläger bleibt stehen

    # --- Darstellung -------------------------------------------------------------------------
    def render(self, canvas: Canvas) -> None:
        f = self.ctx.field
        field = canvas.sub(f.x0, f.y0, f.w, f.h)
        field.clear()
        mid = int(self.mid)
        for seat, m in self.by_seat.items():                 # eigene Hälfte leicht in Spielerfarbe
            x0 = 0 if seat == "W" else mid
            field.rect(x0, 0, mid if seat == "W" else f.w - mid, f.h, tuple(c // 16 for c in m.slot.color))
        if self.flash is not None:
            seat, left = self.flash
            if (m := self.by_seat.get(seat)) is not None:
                level = 0.5 * left / GOAL_FLASH
                field.clear(tuple(int(c * level) for c in m.slot.color))
        field.rect(mid - 1, 0, 2, f.h, CENTER_LINE)            # Mittellinie: 14 Spalten haben keine Mittelspalte
        for x in (0, f.w - 1):                               # Bande an den Schmalseiten, das Tor liegt darin
            field.rect(x, 0, 1, f.h, END_WALL)
        for seat in ("W", "E"):                              # Tore in der Farbe des Verteidigers
            m = self.by_seat.get(seat)
            color = tuple(c // 3 for c in m.slot.color) if m else (60, 60, 60)
            if seat in self.blink and self.ended is None:
                color = PUCK if int((GOAL_BLINK - self.blink[seat]) * 8) % 2 == 0 else (0, 0, 0)
            x = 0 if seat == "W" else f.w - 1
            for y in range(self.goal_lo, self.goal_hi):
                field.set(x, y, color)
        for m in self.mallets.values():
            field.set(int(m.x), int(m.y), m.slot.color)
        if not self.serving or int(self.serve_timer * 6) % 2 == 0:
            field.set(int(self.px), int(self.py), PUCK)
        for m in self.mallets.values():
            canvas.lamp(m.slot.number, m.slot.color)

    # --- Sichten -----------------------------------------------------------------------------
    def player_view(self, pid: str) -> dict:
        m = self.mallets[pid]
        other = next((o for o in self.mallets.values() if o is not m), None)
        return {"goals": m.goals, "opp_goals": other.goals if other else 0,
                "opp_name": other.slot.name if other else "", "opp_color": "#%02x%02x%02x" % other.slot.color if other else "",
                "time_left": int(self.time_left + 0.999), "to_win": self.goals_to_win}

    def spectator_view(self) -> dict:
        return {"goals": {m.slot.number: m.goals for m in self.mallets.values()},
                "names": {m.slot.number: m.slot.name for m in self.mallets.values()},
                "time_left": int(self.time_left + 0.999)}

    def status_view(self) -> StatusContent:
        return StatusContent(kind="scores", scores=status_scores({m.slot.number: m.goals for m in self.mallets.values()}),
                             bar=self.time_left / self.duration)
