"""Pong für 2–4 Spieler (Mensch oder KI). Freie und ausgeschiedene Seiten sind Wände."""

from __future__ import annotations

from gametable.games.api import GameManifest
from gametable.games.pong.ai import PongAI
from gametable.games.pong.game import Pong, PongSettings

MANIFEST = GameManifest(
    id="pong",
    name="Pong",
    min_players=2,
    max_players=4,
    seats={2: ("N", "S"), 3: ("N", "W", "E"), 4: ("N", "E", "S", "W")},
    seat_mode="choose",        # Feld ist quadratisch, alle Bahnen 9 px: jede Belegung ist fair
    supports_ai=True,
    on_disconnect="ai",
    field=(11, 11),
    field_offset=(1, 0),
    tick_hz=30,
    settings_schema=PongSettings,
    description="Halte den Ball im Spiel. Wer alle Leben verliert, scheidet aus.",
)


def field_for(seats: list[str], width: int, height: int) -> tuple[int, int, int, int]:
    """Zwei Spieler genau gegenüber (N–S oder W–O): die ganze Matrix. Sonst quadratisch 11 × 11,
    damit alle Bahnen gleich lang sind (ARCHITECTURE.md 3.1a). → (Breite, Höhe, x0, y0)"""
    if len(seats) == 2 and set(seats) in ({"N", "S"}, {"W", "E"}):
        return width, height, 0, 0
    return 11, 11, 1, 0


def create(ctx, players, settings) -> Pong:
    return Pong(ctx, players, settings)


def create_ai(pid, seat, difficulty, rng) -> PongAI:
    return PongAI(pid, seat, difficulty, rng)
