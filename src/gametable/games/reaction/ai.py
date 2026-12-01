"""KI für Reaktion: drückt nach einer menschenähnlichen Reaktionszeit, leichte KI auch mal zu früh."""

from __future__ import annotations

from gametable.games.api import AIController
from gametable.games.reaction.game import Reaction


class ReactionAI(AIController):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.base = 0.42 - 0.20 * self.difficulty     # s: leicht ≈ 380 ms, schwer ≈ 250 ms
        self.early_chance = 0.15 * (1 - self.difficulty)   # Fehlstart je Runde
        self._round = 0
        self._delay = 0.0
        self._early_at: float | None = None
        self._waited = 0.0

    def think(self, game: Reaction, dt: float) -> list[dict]:   # type: ignore[override]
        if game.round != self._round:                 # neue Runde: Reaktion und Fehlstart auswürfeln
            self._round = game.round
            self._delay = max(0.15, self.rng.gauss(self.base, 0.04))
            self._early_at = self.rng.uniform(0.5, 2.0) if self.rng.random() < self.early_chance else None
            self._waited = 0.0
        if self.pid in game.locked or self.pid in game.presses:
            return []
        if game.phase == "wait":
            self._waited += dt
            if self._early_at is not None and self._waited >= self._early_at:
                return [{"press": 1}]
        elif game.phase == "go" and game.ctx.now - game.go_t >= self._delay:
            return [{"press": 1}]
        return []
