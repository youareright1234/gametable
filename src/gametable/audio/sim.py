"""Simulator-Backend: schickt {"t": "sim.sound", "url": …, "volume": …} an alle /sim/ws-Clients."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from gametable.audio.api import AudioBackend, sound_url


class SimAudioBackend(AudioBackend):
    def __init__(self, publish_text: Callable[[str], None]) -> None:
        self._publish = publish_text   # thread-sicher, übergibt per call_soon_threadsafe

    def load(self, name: str, path: Path) -> None:
        pass   # der Browser lädt die Datei selbst über die URL

    def play(self, name: str, volume: float) -> None:
        self._publish(json.dumps({"t": "sim.sound", "url": sound_url(name), "volume": round(volume, 2)}))
