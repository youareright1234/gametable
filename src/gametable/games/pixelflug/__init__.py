"""Pixelflug für 1–2 Spieler (Mensch oder KI), ab 3 als Turnier: durch die Lücken fliegen (Idee S1)."""

from __future__ import annotations

from gametable.games.api import GameManifest
from gametable.games.pixelflug.ai import PixelflugAI
from gametable.games.pixelflug.game import Pixelflug, PixelflugSettings

MANIFEST = GameManifest(
    id="pixelflug",
    name="Pixelflug",
    min_players=1,
    max_players=2,
    seats={1: ("S",), 2: ("S", "S")},     # alle schauen von der Südkante, Säulen kommen von rechts
    seat_mode="none",
    facing="S",
    supports_ai=True,
    on_disconnect="pause",
    tournament=True,                      # 3–4 Spieler: Turnier jeder gegen jeden
    tick_hz=30,
    settings_schema=PixelflugSettings,
    description="Drück, um deine Figur anzuheben – sonst sinkt sie. Flieg durch die Lücken. "
                "Wer anstößt, ist raus, die meisten Säulen gewinnen.",
)


def create(ctx, players, settings) -> Pixelflug:
    return Pixelflug(ctx, players, settings)


def create_ai(pid, seat, difficulty, rng) -> PixelflugAI:
    return PixelflugAI(pid, seat, difficulty, rng)
