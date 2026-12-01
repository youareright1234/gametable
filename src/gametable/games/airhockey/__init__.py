"""Airhockey zu zweit (Mensch oder KI), ab 3 Spielern als Turnier: West gegen Ost über die lange Seite."""

from __future__ import annotations

from gametable.games.airhockey.ai import AirhockeyAI
from gametable.games.airhockey.game import Airhockey, AirhockeySettings
from gametable.games.api import GameManifest

MANIFEST = GameManifest(
    id="airhockey",
    name="Airhockey",
    min_players=2,
    max_players=2,
    seats={2: ("W", "E")},                # gespielt von den kurzen Seiten, Tore in deren Mitte
    seat_mode="fixed",
    supports_ai=True,
    on_disconnect="pause",
    tournament=True,                      # 3–4 Spieler: Turnier jeder gegen jeden, je Partie W gegen O
    tick_hz=30,
    settings_schema=AirhockeySettings,
    description="Dein Handy ist deine Tischhälfte: Wo dein Finger liegt, steht dein Schläger. "
                "Schieß den Puck ins Tor gegenüber. Wer zuerst die eingestellten Tore hat oder bei Zeitende vorn liegt, gewinnt.",
)


def create(ctx, players, settings) -> Airhockey:
    return Airhockey(ctx, players, settings)


def create_ai(pid, seat, difficulty, rng) -> AirhockeyAI:
    return AirhockeyAI(pid, seat, difficulty, rng)
