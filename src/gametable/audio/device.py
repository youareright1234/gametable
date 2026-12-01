"""Ton am Tisch über pygame.mixer (SDL, ohne Fenster), Ausgabe auf dem analogen Klinkenausgang.

Der Mixer bleibt dauerhaft offen (kein Knacken durch ständiges Öffnen, siehe ARCHITECTURE.md 9.2).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from gametable.audio.api import AudioBackend

log = logging.getLogger(__name__)


class DeviceAudioBackend(AudioBackend):
    def __init__(self, alsa_device: str = "Headphones", buffer: int = 512) -> None:
        self.alsa_device = alsa_device
        self.buffer = buffer
        self._sounds: dict[str, object] = {}
        self._mixer = None

    def open(self) -> None:
        os.environ.setdefault("SDL_AUDIODRIVER", "alsa")
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame
        import pygame._sdl2.audio as sdl2_audio

        # Gerätenamen gibt SDL erst bei geöffnetem Audio heraus
        pygame.mixer.init()
        names = sdl2_audio.get_audio_device_names(False)
        pygame.mixer.quit()
        device = next((n for n in names if self.alsa_device.lower() in n.lower()), None)
        if device is None:
            log.warning("Audiogerät '%s' nicht gefunden (vorhanden: %s) – nehme Standardgerät",
                        self.alsa_device, ", ".join(names) or "keine")
        pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=self.buffer, devicename=device)
        pygame.mixer.set_num_channels(16)
        self._mixer = pygame.mixer
        log.info("Ton über %s (%s)", device or "Standardgerät", pygame.mixer.get_init())

    def load(self, name: str, path: Path) -> None:
        if self._mixer is not None:
            self._sounds[name] = self._mixer.Sound(str(path))

    def play(self, name: str, volume: float) -> None:
        sound = self._sounds.get(name)
        if sound is None:
            return
        channel = sound.play()   # type: ignore[attr-defined]
        if channel is not None:
            channel.set_volume(max(0.0, min(1.0, volume)))

    def close(self) -> None:
        if self._mixer is not None:
            self._mixer.quit()
            self._mixer = None
