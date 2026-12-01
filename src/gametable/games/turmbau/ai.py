"""KI für Turmbau: drückt, wenn der Stein über dem Turm steht – mit einem Zielfehler je Stein.

Schwierigkeit 0…1 steuert den Fehler; mit steigendem Tempo trifft auch die schwere KI schlechter.
"""

from __future__ import annotations

from gametable.games.api import AIController
from gametable.games.turmbau.game import W, Turmbau


class TurmbauAI(AIController):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.spread = 0.3 + 1.6 * (1 - self.difficulty)   # Felder Standardabweichung
        self._stone = -1
        self._target = 0

    def think(self, game: Turmbau, dt: float) -> list[dict]:   # type: ignore[override]
        if game.phase != "swing" or game.active != self.pid:
            return []
        stone = len(game.tower) * 100 + game.placed       # einmal je Stein zielen
        if stone != self._stone:
            self._stone = stone
            error = self.rng.gauss(0, self.spread * (game.speed / 6))
            self._target = max(0, min(W - game.stone_w, round(game.top.left + error)))
        if game.stone_left == self._target:
            return [{"press": 1}]
        return []
