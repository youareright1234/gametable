"""KI für Snake: wählt bei jedem Schritt die Richtung mit dem meisten freien Platz, mit Zug zum Futter.

Schwierigkeit 0…1: leichte KI schaut nur einen Schritt voraus und macht öfter zufällige Züge,
schwere KI zählt den erreichbaren Platz (Flutfüllung) und meidet Felder neben fremden Köpfen.
Eingaben wie vom Handy: {"dir": "up"|"down"|"left"|"right"} aus Sicht des eigenen Platzes.
"""

from __future__ import annotations

from collections import deque

from gametable.games.api import AIController
from gametable.games.snake.game import SnakeGame, Vec, world_to_local

DIRS: list[Vec] = [(0, -1), (1, 0), (0, 1), (-1, 0)]


class SnakeAI(AIController):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        d = self.difficulty
        self.lookahead = d >= 0.35                    # Flutfüllung statt nur „nicht sofort sterben“
        self.random_move = 0.25 * (1 - d)             # Anteil zufälliger (aber sicherer) Züge
        self.blunder = 0.04 * (1 - d)                 # Anteil echter Fehler
        self.cautious = d >= 0.7                      # Felder neben fremden Köpfen meiden
        self._last_head: Vec | None = None

    def think(self, game: SnakeGame, dt: float) -> list[dict]:   # type: ignore[override]
        me = game.snakes.get(self.pid)
        if me is None or not me.alive or game.pause > 0 or me.head == self._last_head:
            return []
        self._last_head = me.head                    # einmal pro Schritt entscheiden
        blocked = {c for sn in game.snakes.values() if sn.alive for c in list(sn.body)[:-1]}
        blocked |= {c for sn in game.snakes.values() if not sn.alive for c in sn.body}
        options = [d for d in DIRS if d != (-me.dir[0], -me.dir[1])]
        safe = [d for d in options if self._free(game, self._add(me.head, d), blocked)]
        if not safe or self.rng.random() < self.blunder:
            choice = self.rng.choice(options)
        elif self.rng.random() < self.random_move:
            choice = self.rng.choice(safe)
        else:
            choice = max(safe, key=lambda d: self._score(game, me, d, blocked))
        if choice == me.dir:
            return []
        return [{"dir": world_to_local(me.slot.seat, choice)}]

    @staticmethod
    def _add(a: Vec, b: Vec) -> Vec:
        return a[0] + b[0], a[1] + b[1]

    @staticmethod
    def _free(game: SnakeGame, c: Vec, blocked: set[Vec]) -> bool:
        return 0 <= c[0] < game.w and 0 <= c[1] < game.h and c not in blocked

    def _score(self, game: SnakeGame, me, d: Vec, blocked: set[Vec]) -> float:
        nxt = self._add(me.head, d)
        score = 0.0
        if self.lookahead:
            need = min(40, len(me.body) * 3 + 12)     # genug Platz reicht, mehr zu zählen kostet nur Zeit
            score += self._space(game, nxt, blocked, need)
        if self.cautious:
            others = [sn.head for sn in game.snakes.values() if sn.alive and sn is not me]
            if any(abs(nxt[0] - x) + abs(nxt[1] - y) == 1 for x, y in others):
                score -= 8
        if game.food:
            dist = min(abs(nxt[0] - fx) + abs(nxt[1] - fy) for fx, fy in game.food)
            score -= dist * 0.6
        return score

    def _space(self, game: SnakeGame, start: Vec, blocked: set[Vec], limit: int) -> int:
        seen = {start}
        todo = deque([start])
        while todo and len(seen) < limit:
            c = todo.popleft()
            for d in DIRS:
                n = self._add(c, d)
                if n not in seen and self._free(game, n, blocked):
                    seen.add(n)
                    todo.append(n)
        return len(seen)
