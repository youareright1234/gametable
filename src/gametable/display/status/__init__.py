from __future__ import annotations

from typing import Callable

from gametable.config import ConfigError, StatusConfig
from gametable.display.status.api import StatusBackend, StatusContent
from gametable.display.status.service import StatusService

__all__ = ["StatusBackend", "StatusContent", "StatusService", "make_backends"]


def make_backends(cfg: StatusConfig, sim_publish: Callable[[bytes], None]) -> list[StatusBackend]:
    backends: list[StatusBackend] = []
    for name in cfg.backends:
        if name == "sim":
            from gametable.display.status.sim import SimStatusBackend
            backends.append(SimStatusBackend(sim_publish))
        elif name == "max7219":
            from gametable.display.status.max7219 import Max7219Backend
            backends.append(Max7219Backend(cfg))
        elif name == "null":
            from gametable.display.status.null import NullStatusBackend
            backends.append(NullStatusBackend())
        else:
            raise ConfigError(f"Unbekanntes Status-Backend '{name}'")
    return backends
