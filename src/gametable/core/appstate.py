"""App-Zustandsautomat (siehe ARCHITECTURE.md 6.5).

Phase 1 nutzt nur Attract ↔ Lobby. Countdown, Playing, Paused und Results folgen mit dem GameRunner.
"""

from __future__ import annotations

from enum import Enum


class AppState(str, Enum):
    ATTRACT = "attract"
    LOBBY = "lobby"
    COUNTDOWN = "countdown"
    PLAYING = "playing"
    PAUSED = "paused"
    RESULTS = "results"


def next_idle_state(current: AppState, humans: int) -> AppState:
    """Attract → Lobby beim ersten Menschen, Lobby → Attract wenn alle weg sind (nach der Schonfrist)."""
    if current == AppState.ATTRACT and humans > 0:
        return AppState.LOBBY
    if current == AppState.LOBBY and humans == 0:
        return AppState.ATTRACT
    return current
