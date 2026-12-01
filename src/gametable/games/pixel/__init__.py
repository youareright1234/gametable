"""Pixel-Leinwand für 1–4 Spieler: gemeinsam frei auf den Tisch malen, ohne Punkte."""

from __future__ import annotations

from gametable.games.api import GameManifest
from gametable.games.pixel.game import PixelCanvas

MANIFEST = GameManifest(
    id="pixel",
    name="Pixel-Leinwand",
    min_players=1,
    max_players=4,
    seats={1: ("S",), 2: ("N", "S"), 3: ("N", "W", "E"), 4: ("N", "E", "S", "W")},
    seat_mode="choose",        # Steuerung und Raster richten sich nach der eigenen Seite
    supports_ai=False,
    on_disconnect="freeze",    # die anderen malen weiter
    ranked=False,              # kein Gewinner, also nicht im Spieleabend
    tick_hz=30,
    description="Malt gemeinsam auf den Tisch – ohne Punkte, ohne Gewinner. Der Spielleiter beendet das Bild.",
)


def create(ctx, players, settings) -> PixelCanvas:
    return PixelCanvas(ctx, players, settings)
