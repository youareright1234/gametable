"""KI für Pong: sagt voraus, wo der Ball die eigene Bahn erreicht, und fährt hin.

Schwierigkeit 0…1 steuert Reaktionszeit und Zielfehler. Eingaben haben dasselbe Format wie
der Handy-Controller ({"axis": -1|0|1}, lokal aus Sicht des Platzes).
"""

from __future__ import annotations

from gametable.games.api import AIController
from gametable.games.pong.game import HI, LO, Pong, horizontal

DEAD_ZONE = 0.35


def fold(v: float, hi: float = HI) -> float:
    """Position nach Wandreflexionen auf das Innere [LO, hi) zurückfalten."""
    span = hi - LO
    t = (v - LO) % (2 * span)
    return LO + (t if t < span else 2 * span - t)


class PongAI(AIController):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.reaction = 0.05 + 0.3 * (1 - self.difficulty)    # s zwischen zwei Zielberechnungen
        self.max_error = 0.4 + 3.0 * (1 - self.difficulty)    # px; > 1,5 px kann danebengehen
        self._timer = 0.0
        self._target = 5.5
        self._error = 0.0
        self._approaching = False
        self._last_axis: float | None = None

    def think(self, game: Pong, dt: float) -> list[dict]:   # type: ignore[override]
        me = game.paddles.get(self.pid)
        if me is None or not me.alive:
            return []
        self._timer -= dt
        if self._timer <= 0:
            self._timer = self.reaction
            self._retarget(game, me.slot.seat)
        diff = self._target - me.center
        world = 0.0 if abs(diff) < DEAD_ZONE else (1.0 if diff > 0 else -1.0)
        # Welt-Richtung entlang der Bahn → lokale Achse des Platzes
        r = self.seat.right[0] if horizontal(me.slot.seat) else self.seat.right[1]
        axis = world * r
        if axis == self._last_axis:
            return []
        self._last_axis = axis
        return [{"axis": axis}]

    def _retarget(self, game: Pong, seat: str) -> None:
        approaching = self._moving_toward(game, seat)
        if approaching and not self._approaching:
            self._error = self.rng.uniform(-self.max_error, self.max_error)   # neuer Fehler je Anflug
        self._approaching = approaching
        if not approaching:
            self._target = (game.w if horizontal(seat) else game.h) / 2
            return
        x, y, vx, vy = game.x, game.y, game.vx, game.vy
        if horizontal(seat):
            edge = LO if seat == "N" else game.hi_y
            t = (edge - y) / vy
            self._target = fold(x + vx * t, game.hi_x) + self._error
        else:
            edge = LO if seat == "W" else game.hi_x
            t = (edge - x) / vx
            self._target = fold(y + vy * t, game.hi_y) + self._error

    @staticmethod
    def _moving_toward(game: Pong, seat: str) -> bool:
        if game.serve_timer > 0:
            return False
        return {"N": game.vy < 0, "S": game.vy > 0, "W": game.vx < 0, "E": game.vx > 0}[seat]

