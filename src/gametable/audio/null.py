from __future__ import annotations

from pathlib import Path

from gametable.audio.api import AudioBackend


class NullAudioBackend(AudioBackend):
    """Verwirft alles. Für Tests und für Betrieb ohne Lautsprecher."""

    def load(self, name: str, path: Path) -> None:
        pass

    def play(self, name: str, volume: float) -> None:
        pass
