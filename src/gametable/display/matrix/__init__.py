from __future__ import annotations

from typing import Callable

from gametable.config import ConfigError, MatrixConfig
from gametable.display.matrix.api import MatrixBackend, MatrixOutput, OutputStats

__all__ = ["MatrixBackend", "MatrixOutput", "OutputStats", "make_backends"]


def make_backends(cfg: MatrixConfig, sim_publish: Callable[[bytes], None]) -> list[MatrixBackend]:
    backends: list[MatrixBackend] = []
    for name in cfg.backends:
        if name == "sim":
            from gametable.display.matrix.sim import SimMatrixBackend
            backends.append(SimMatrixBackend(cfg.width, cfg.height, sim_publish))
        elif name == "ws281x":
            from gametable.display.matrix.ws281x import Ws281xBackend
            backends.append(Ws281xBackend(cfg))
        elif name == "null":
            from gametable.display.matrix.null import NullMatrixBackend
            backends.append(NullMatrixBackend(cfg.width, cfg.height))
        else:
            raise ConfigError(f"Unbekanntes Matrix-Backend '{name}'")
    return backends
