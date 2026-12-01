from __future__ import annotations

from typing import Callable

from gametable.audio.api import AudioBackend, AudioService, sound_url
from gametable.config import AudioConfig

__all__ = ["AudioBackend", "AudioService", "make_backends", "sound_url"]


def make_backends(cfg: AudioConfig, sim_publish_text: Callable[[str], None]) -> list[AudioBackend]:
    backends: list[AudioBackend] = []
    for name in cfg.backends:
        if name == "sim":
            from gametable.audio.sim import SimAudioBackend
            backends.append(SimAudioBackend(sim_publish_text))
        elif name == "device":
            from gametable.audio.device import DeviceAudioBackend
            backends.append(DeviceAudioBackend(cfg.alsa_device, cfg.buffer))
        else:
            from gametable.audio.null import NullAudioBackend
            backends.append(NullAudioBackend())
    return backends
