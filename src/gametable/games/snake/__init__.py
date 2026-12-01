"""Snake für 2–4 Spieler (Mensch oder KI): Futter fressen, wachsen, nicht anstoßen – über mehrere Runden."""

from __future__ import annotations

from gametable.games.api import GameManifest
from gametable.games.snake.ai import SnakeAI
from gametable.games.snake.game import SnakeGame, SnakeSettings

MANIFEST = GameManifest(
    id="snake",
    name="Snake",
    min_players=2,
    max_players=4,
    seats={2: ("N", "S"), 3: ("N", "W", "E"), 4: ("N", "E", "S", "W")},
    seat_mode="choose",        # jede Schlange startet an ihrer Kante, jede Belegung geht
    supports_ai=True,
    on_disconnect="ai",
    tick_hz=30,
    settings_schema=SnakeSettings,
    description="Friss das Leuchtfutter und werde länger – aber stoß nirgends an. "
                "Wer länger überlebt, bekommt mehr Punkte.",
)


def create(ctx, players, settings) -> SnakeGame:
    return SnakeGame(ctx, players, settings)


def create_ai(pid, seat, difficulty, rng) -> SnakeAI:
    return SnakeAI(pid, seat, difficulty, rng)
