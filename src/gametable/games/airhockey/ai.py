"""KI für Airhockey: verteidigt das Tor und greift an, wenn der Puck in der eigenen Hälfte gut liegt.

Sie schickt dieselben Eingaben wie das Handy ({"fwd", "right"} aus Sicht des Platzes). Ihr Zielpunkt
wandert höchstens mit `speed` px/s, so ist sie langsamer als der Schläger selbst erlauben würde.
Schwierigkeit 0…1 steuert Tempo, Reaktionszeit und Zielfehler.

- Verteidigen: Puck kommt auf das eigene Tor zu → vor dem Tor dorthin, wo er die Abwehrlinie kreuzt.
- Angreifen: Puck in der eigenen Hälfte und nicht zu schnell → hinter den Puck (von der Torlinie aus
  gesehen), dann durch ihn hindurch auf das gegnerische Tor (mit Zielfehler, manchmal über die Bande).
- Sonst: zurück vor das eigene Tor, seitlich mit dem Puck mitgehen.
"""

from __future__ import annotations

import math

from gametable.games.airhockey.game import HIT_R, PUCK_R, Airhockey
from gametable.games.api import AIController

DEFEND_DEPTH = 1.1          # px vor der Bande (Puck-Mittelpunkt an der Bande = x_lo)
ATTACK_MAX_SPEED = 9.0      # px/s: schnellere Pucks in der eigenen Hälfte werden nur abgewehrt
BEHIND = 1.8                # px hinter dem Puck ausholen


def fold(v: float, lo: float, hi: float) -> float:
    """Position nach Bandenabprallern auf [lo, hi] zurückfalten."""
    span = hi - lo
    t = (v - lo) % (2 * span)
    return lo + (t if t < span else 2 * span - t)


class AirhockeyAI(AIController):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        d = self.difficulty
        self.speed = 9.0 + 17.0 * d                  # px/s, wie schnell die KI „den Finger“ bewegt
        self.reaction = 0.04 + 0.26 * (1 - d)        # s zwischen zwei Lagebeurteilungen
        self.aim_error = 0.4 + 2.6 * (1 - d)         # px Fehler beim Zielen auf das Tor
        self.def_error = 0.2 + 1.4 * (1 - d)         # px Fehler beim Abwehren
        self._timer = 0.0
        self._goal: tuple[float, float] | None = None   # Wunschpunkt (Welt)
        self._hand: tuple[float, float] | None = None   # wo „der Finger“ gerade ist (Welt)
        self._aim_y = 0.0
        self._err = 0.0
        self._attacking = False
        self._defending = False
        self._sent: tuple[float, float] | None = None

    def think(self, game: Airhockey, dt: float) -> list[dict]:   # type: ignore[override]
        me = game.mallets.get(self.pid)
        if me is None or game.ended is not None:
            return []
        seat = me.slot.seat
        if self._hand is None:
            self._hand = (me.x, me.y)
        self._timer -= dt
        if self._timer <= 0 or self._goal is None:
            self._timer = self.reaction
            self._goal = self._plan(game, seat, me)
        hx, hy = self._hand
        gx, gy = self._goal
        dx, dy = gx - hx, gy - hy
        dist = math.hypot(dx, dy)
        step = self.speed * dt
        if dist > step:
            hx, hy = hx + dx * step / dist, hy + dy * step / dist
        else:
            hx, hy = gx, gy
        self._hand = (hx, hy)
        fwd, right = self._to_local(game, seat, hx, hy)
        out = (round(fwd, 3), round(right, 3))
        if out == self._sent:
            return []
        self._sent = out
        return [{"fwd": out[0], "right": out[1]}]

    # --- Planung -----------------------------------------------------------------------------
    def _plan(self, game: Airhockey, seat: str, me) -> tuple[float, float]:
        home_x = game.x_lo + DEFEND_DEPTH if seat == "W" else game.x_hi - DEFEND_DEPTH
        toward = -1 if seat == "W" else 1                # Richtung zum eigenen Tor
        px, py, vx, vy = game.px, game.py, game.pvx, game.pvy
        mine = px < game.mid if seat == "W" else px >= game.mid
        speed = math.hypot(vx, vy)
        if game.serving:
            self._attacking = False
            return home_x, game.h / 2
        incoming = vx * toward > 0.5
        if mine and (speed < ATTACK_MAX_SPEED or not incoming):
            return self._attack(game, seat, me, px, py)
        self._attacking = False
        if incoming:
            t = (home_x - px) / vx
            cross = fold(py + vy * t, PUCK_R, game.h - PUCK_R)
            if t < 0:
                cross = py
            if not self._defending:
                self._err = self.rng.uniform(-self.def_error, self.def_error)
            self._defending = True
            y = min(max(cross + self._err, game.goal_lo - 0.3), game.goal_hi + 0.3)
            return home_x, y
        self._defending = False
        # Puck drüben oder läuft weg: vor dem Tor bleiben, seitlich mitgehen
        y = game.h / 2 + (py - game.h / 2) * 0.5
        return home_x, y


    def _attack(self, game: Airhockey, seat: str, me, px: float, py: float) -> tuple[float, float]:
        goal_x = game.w if seat == "W" else 0.0
        centre = (game.goal_lo + game.goal_hi) / 2
        if not self._attacking:                          # neuer Angriff: Zielpunkt im gegnerischen Tor wählen
            self._attacking = True
            self._aim_y = centre + self.rng.uniform(-self.aim_error, self.aim_error)
            if self.rng.random() < 0.25 * self.difficulty:   # Bandenschuss: Tor an der Bande gespiegelt
                self._aim_y = -self._aim_y if py < game.h / 2 else 2 * game.h - self._aim_y
        # Liegt der Ausholpunkt hinter der Bande, geht dieser Schuss nicht: andere Richtung probieren
        best = None
        for aim_y in (self._aim_y, -centre, 2 * game.h - centre, py):
            ax, ay = goal_x - px, aim_y - py
            n = math.hypot(ax, ay) or 1.0
            ux, uy = ax / n, ay / n
            bx, by = px - ux * BEHIND, py - uy * BEHIND
            cx, cy = game.clamp_rink(bx, by)
            lo, hi = game.half_bounds(seat)
            cx = min(max(cx, lo), hi)
            miss = math.hypot(cx - bx, cy - by)
            if best is None or miss < best[0] - 0.2:
                best = (miss, ux, uy, cx, cy)
            if miss < 0.2:
                break
        _, ux, uy, bx, by = best
        # Schon hinter dem Puck (in Schussrichtung gesehen)? Dann durchziehen.
        rx, ry = px - me.x, py - me.y
        along = rx * ux + ry * uy
        side = abs(rx * uy - ry * ux)
        if along > 0.3 and side < HIT_R * 0.7:
            tx, ty = px + ux * 2.0, py + uy * 2.0
        else:
            tx, ty = bx, by
        lo, hi = game.half_bounds(seat)
        return min(max(tx, lo), hi), min(max(ty, PUCK_R), game.h - PUCK_R)

    @staticmethod
    def _to_local(game: Airhockey, seat: str, x: float, y: float) -> tuple[float, float]:
        """Umkehrung von Airhockey.to_world."""
        depth, across = (x, y) if seat == "W" else (game.w - x, game.h - y)
        fwd = (depth - game.x_lo) / (game.mid - PUCK_R - game.x_lo)
        right = (across - PUCK_R) / (game.h - 2 * PUCK_R)
        return min(max(fwd, 0.0), 1.0), min(max(right, 0.0), 1.0)
