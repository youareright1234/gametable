"""KI für Pixelflug: hält die Figur auf Höhe der nächsten Lücke.

Sie sagt voraus, wo die Figur im nächsten Takt wäre, und drückt, wenn sie dann unter die
Drückhöhe fiele: Das ist die Mitte des sicheren Bereichs, in dem ein Druck weder oben anstößt (der
Sprung hebt um FLAP² / 2g) noch die Figur unten aus der Lücke fallen lässt. Schwierigkeit 0…1 steuert Zielfehler und gelegentliche Aussetzer; mit steigendem Tempo werden alle Stufen ungenauer, damit auch KI gegen KI irgendwann endet.
"""

from __future__ import annotations

from gametable.games.api import AIController
from gametable.games.pixelflug.game import FLAP, GRAVITY, H, Pixelflug

JUMP = FLAP * FLAP / (2 * GRAVITY)                 # so hoch steigt die Figur nach einem Druck


class PixelflugAI(AIController):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        d = self.difficulty
        self.aim_spread = 0.3 + 0.9 * (1 - d)      # Zeilen Zielfehler je Säule
        self.lapse = 0.03 + 0.4 * (1 - d)          # Aussetzer je Sekunde (bei Starttempo)
        self._pillar = None
        self._aim = 0.0
        self._cool = 0.0
        self._lapse_t = 0.0

    def think(self, game: Pixelflug, dt: float) -> list[dict]:   # type: ignore[override]
        me = game.figures.get(self.pid)
        if me is None or not me.alive:
            return []
        self._cool = max(0.0, self._cool - dt)
        if self._lapse_t > 0:
            self._lapse_t -= dt
            return []
        if self.rng.random() < self.lapse * dt * (game.speed / 4):
            self._lapse_t = 0.15 + 0.2 * self.rng.random()
            return []
        p = game.next_pillar()
        if p is None:
            target = (H - 1) / 2 + 1
        else:
            if p is not self._pillar:               # einmal je Säule zielen
                self._pillar = p
                self._aim = self.rng.gauss(0, self.aim_spread * (game.speed / 4))
            target = p.top + (JUMP + p.gap) / 2 + self._aim
        t = dt
        vy = me.vy if me.started else 0.0
        future = me.y + vy * t + 0.5 * GRAVITY * t * t
        if future > target and self._cool <= 0 and me.y > 0.6:
            self._cool = 0.6 * FLAP / GRAVITY         # nicht sofort wieder drücken
            return [{"flap": 1}]
        return []
