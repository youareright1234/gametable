"""Reaktion für 2–4 Spieler (Mensch oder KI): Wer drückt zuerst, wenn der Tisch aufleuchtet?"""

from __future__ import annotations

from gametable.games.api import GameManifest
from gametable.games.reaction.ai import ReactionAI
from gametable.games.reaction.game import Reaction, ReactionSettings

MANIFEST = GameManifest(
    id="reaction",
    name="Reaktion",
    min_players=2,
    max_players=4,
    seats={2: ("N", "S"), 3: ("N", "W", "E"), 4: ("N", "E", "S", "W")},
    seat_mode="none",          # der Platz spielt keine Rolle
    supports_ai=True,
    on_disconnect="ai",
    tick_hz=30,
    settings_schema=ReactionSettings,
    description="Schau auf den Tisch: Sobald er aufleuchtet, drück so schnell du kannst. "
                "Wer zu früh drückt, verliert einen Punkt.",
)


def create(ctx, players, settings) -> Reaction:
    return Reaction(ctx, players, settings)


def create_ai(pid, seat, difficulty, rng) -> ReactionAI:
    return ReactionAI(pid, seat, difficulty, rng)
