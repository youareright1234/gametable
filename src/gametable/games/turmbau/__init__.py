"""Turmbau für 1–4 Spieler (Mensch oder KI): reihum einen Turm bauen, wer danebensetzt, scheidet aus."""

from __future__ import annotations

from gametable.games.api import GameManifest
from gametable.games.turmbau.ai import TurmbauAI
from gametable.games.turmbau.game import Turmbau, TurmbauSettings

MANIFEST = GameManifest(
    id="turmbau",
    name="Turmbau",
    min_players=1,
    max_players=4,
    seats={1: ("W",), 2: ("N", "S"), 3: ("N", "W", "E"), 4: ("N", "E", "S", "W")},
    seat_mode="none",          # reihum am selben Turm, keine Platzwahl …
    facing="W",                # … aber gebaut wird von der Westkante aus: alle schauen von dort
    supports_ai=True,
    on_disconnect="ai",
    tick_hz=30,
    settings_schema=TurmbauSettings,
    description="Der Stein schwingt hin und her – drück, wenn er über dem Turm steht. Was übersteht, fällt ab. "
                "Wer danebensetzt, scheidet aus.",
)


def create(ctx, players, settings) -> Turmbau:
    return Turmbau(ctx, players, settings)


def create_ai(pid, seat, difficulty, rng) -> TurmbauAI:
    return TurmbauAI(pid, seat, difficulty, rng)
