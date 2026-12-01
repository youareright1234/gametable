"""LEDtris: eigenes Fallblock-Spiel für 1–2 Spieler – allein auf Rekord oder als Duell über den Tisch."""

from __future__ import annotations

from gametable.games.api import GameManifest
from gametable.games.ledtris.ai import LedtrisAI
from gametable.games.ledtris.game import Ledtris, LedtrisSettings

MANIFEST = GameManifest(
    id="ledtris",
    name="LEDtris",
    min_players=1,
    max_players=2,
    seats={1: ("W",), 2: ("W", "E")},     # gespielt von den kurzen Seiten: W oben, E unten (3.1b)
    seat_mode="fixed",
    supports_ai=True,
    on_disconnect="pause",
    tournament=True,                      # 3–4 Spieler: Turnier jeder gegen jeden, je Partie W gegen E
    tick_hz=30,
    settings_schema=LedtrisSettings,
    description="Steine stapeln, volle Reihen abräumen. Allein auf Rekord oder zu zweit gegeneinander – "
                "wer zu hoch stapelt, verliert sofort.",
)


def create(ctx, players, settings) -> Ledtris:
    return Ledtris(ctx, players, settings)


def create_ai(pid, seat, difficulty, rng) -> LedtrisAI:
    return LedtrisAI(pid, seat, difficulty, rng)
