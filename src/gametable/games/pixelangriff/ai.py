"""KI für Pixelangriff: weicht Schüssen aus, die auf das Schiff zukommen, sonst fährt sie unter den
untersten Gegner. Schießt immer, wenn kein eigener Schuss unterwegs ist (auch wenn der Spieler, für
den sie einspringt, das Dauerfeuer abgeschaltet hat).

Schwierigkeit 0…1: wie oft sie neu entscheidet, wie weit sie Schüsse kommen sieht, wie genau sie zielt.
"""

from __future__ import annotations

from gametable.games.api import AIController
from gametable.games.pixelangriff.game import SHIP_ROW, W, Pixelangriff


class PixelangriffAI(AIController):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        d = self.difficulty
        self.every = 0.35 - 0.25 * d          # s zwischen zwei Entscheidungen
        self.look = 2.5 + 5.0 * d             # so viele Zeilen über dem Schiff sieht sie Schüsse
        self.miss = 0.4 * (1 - d)             # Anteil Entscheidungen mit Ziel daneben
        self._t = 0.0
        self._axis = 0

    def _danger(self, game: Pixelangriff, x: int) -> bool:
        return any(abs(int(b[0]) - x) <= 1 and SHIP_ROW - self.look <= b[1] <= SHIP_ROW
                   for b in game.turn.bombs)

    def _decide(self, game: Pixelangriff) -> int:
        t = game.turn
        x = game.ship_x
        if self._danger(game, x):
            safe = [c for c in range(W) if not self._danger(game, c)]
            if safe:
                target = min(safe, key=lambda c: abs(c - x))
                return (target > x) - (target < x)
        if not t.enemies:
            return 0
        low = max(r for _, r in t.enemies)
        cols = [c for c, r in t.enemies if r == low]
        target = min(cols, key=lambda c: abs(c - x))
        target += t.dx                         # dorthin, wo der Gegner gleich steht
        if self.rng.random() < self.miss:
            target += self.rng.choice((-2, 2))
        target = max(0, min(W - 1, target))
        step = (target > x) - (target < x)
        if step and self.difficulty >= 0.4 and self._danger(game, x + step):
            return 0                            # nicht in einen Schuss hineinfahren
        return step

    def think(self, game: Pixelangriff, dt: float) -> list[dict]:   # type: ignore[override]
        if game.active != self.pid or game.phase not in ("play", "wave"):
            if self._axis:
                self._axis = 0
                return [{"axis": 0}]
            return []
        out = [{"fire": 1}] if game.phase == "play" and game.turn.shot is None else []
        self._t -= dt
        if self._t > 0:
            return out
        self._t = self.every
        axis = self._decide(game)
        if axis != self._axis:
            self._axis = axis
            out.append({"axis": axis})
        return out
