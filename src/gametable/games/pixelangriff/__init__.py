"""Pixelangriff für 1–4 Spieler (Mensch oder KI): nacheinander Gegnerwellen abschießen, die meisten Punkte gewinnen."""

from __future__ import annotations

from gametable.games.api import GameManifest
from gametable.games.pixelangriff.ai import PixelangriffAI
from gametable.games.pixelangriff.game import Pixelangriff, PixelangriffSettings

MANIFEST = GameManifest(
    id="pixelangriff",
    name="Pixelangriff",
    min_players=1,
    max_players=4,
    seats={1: ("W",), 2: ("N", "S"), 3: ("N", "W", "E"), 4: ("N", "E", "S", "W")},
    seat_mode="none",          # nacheinander am selben Feld, keine Platzwahl …
    facing="W",                # … gespielt wird von der Westkante aus
    supports_ai=True,
    on_disconnect="ai",
    tick_hz=30,
    settings_schema=PixelangriffSettings,
    description="Gegnerwellen rücken an – Daumen nach links oder rechts, geschossen wird von selbst. "
                "Drei Leben, einer nach dem anderen, die meisten Punkte gewinnen.",
)


def create(ctx, players, settings) -> Pixelangriff:
    return Pixelangriff(ctx, players, settings)


def create_ai(pid, seat, difficulty, rng) -> PixelangriffAI:
    return PixelangriffAI(pid, seat, difficulty, rng)
