"""KI für LEDtris: bewertet für jeden Stein alle Lagen und fährt die beste an.

Bewertung wie ein vorsichtiger Spieler: volle Reihen sind gut, Löcher, hohe Türme und unebene Stapel
schlecht. Schwierigkeit 0…1 steuert das Tempo der Züge und wie stark die Bewertung verrauscht ist.
Eingaben wie vom Handy: {"act": "left"|"right"|"rotate"|"drop"}.
"""

from __future__ import annotations

from gametable.games.api import AIController
from gametable.games.ledtris.game import H, SHAPES, Board, Ledtris


def score_grid(grid: list[list[bool]], w: int, touched: set[int]) -> float:
    """Bewertet ein Brett mit abgelegtem Stein: je höher, desto besser. touched = Zeilen des Steins."""
    full = {r for r in touched if all(grid[r])}
    heights: list[int] = []
    holes = 0
    for c in range(w):
        top, gaps = H, 0
        for r in range(H - 1, -1, -1):
            if r in full:
                continue
            if grid[r][c]:
                top, holes = r, holes + gaps
                gaps = 0
            else:
                gaps += 1
        heights.append(H - top - sum(1 for r in full if r > top))
    bumps = sum(abs(a - b) for a, b in zip(heights, heights[1:]))
    return len(full) * 8 - holes * 6 - max(heights) * 1.5 - sum(heights) * 0.3 - bumps * 0.7


class LedtrisAI(AIController):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.step_s = 0.28 - 0.18 * self.difficulty   # s zwischen zwei Eingaben
        self.noise = 7.0 * (1 - self.difficulty)
        self._seq = -1
        self._target: tuple[int, int] = (0, 0)
        self._timer = 0.0
        self._tries = 0

    def _plan(self, b: Board) -> tuple[int, int]:
        grid = [[cell is not None for cell in row] for row in b.grid]
        tops = [next((r for r in range(H) if grid[r][c]), H) for c in range(b.w)]
        best, best_score = (b.rot, b.x), -1e9
        shapes = SHAPES[b.piece]                           # type: ignore[index]
        for rot, shape in enumerate(shapes):
            if shape in shapes[:rot]:
                continue                                   # gleiche Form wie eine frühere Lage
            width = max(x for x, _ in shape) + 1
            for x in range(b.w - width + 1):
                y = min(tops[x + cx] - 1 - cy for cx, cy in shape)   # fällt gerade nach unten
                if y < 0:
                    continue
                cells = [(x + cx, y + cy) for cx, cy in shape]
                for c, r in cells:
                    grid[r][c] = True
                s = score_grid(grid, b.w, {r for _, r in cells})
                for c, r in cells:
                    grid[r][c] = False
                if self.noise:
                    s += self.rng.gauss(0, self.noise)
                if s > best_score:
                    best, best_score = (rot, x), s
        return best

    def think(self, game: Ledtris, dt: float) -> list[dict]:   # type: ignore[override]
        b = game.boards.get(self.pid)
        if b is None or b.piece is None or b.out or game.ended is not None:
            return []
        if b.seq != self._seq:                                 # neuer Stein
            self._seq = b.seq
            self._target = self._plan(b)
            self._tries = 0
        self._timer -= dt
        if self._timer > 0:
            return []
        self._timer = self.step_s
        self._tries += 1
        rot, x = self._target
        if self._tries > 14:                                   # kommt nicht hin (Rand, Stapel): ablegen
            return [{"act": "drop"}]
        if b.rot != rot:
            return [{"act": "rotate"}]
        if b.x != x:
            return [{"act": "left" if b.x > x else "right"}]
        return [{"act": "drop"}]
