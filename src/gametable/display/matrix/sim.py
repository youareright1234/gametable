"""Simulator-Backend: schickt Frames binär an alle /sim/ws-Clients (0x01 | W | H | rgb… | felder…).

Die vier Spielerfelder folgen nach W*H*3 Bytes, je 3 Bytes, Nummer 1–4 von links nach rechts.
"""

from __future__ import annotations

from typing import Callable

from gametable.display.canvas import LAMP_BYTES
from gametable.display.matrix.api import MatrixBackend


class SimMatrixBackend(MatrixBackend):
    physical = False

    def __init__(self, width: int, height: int, publish: Callable[[bytes], None]) -> None:
        super().__init__(width, height)
        self._publish = publish   # thread-sicher, übergibt per call_soon_threadsafe an den Event-Loop
        self._header = bytes((0x01, width, height))
        self._size = width * height * 3 + LAMP_BYTES

    def write(self, rgb: bytes) -> None:
        self._publish(self._header + rgb.ljust(self._size, b"\0"))

    def close(self) -> None:
        self._publish(self._header + bytes(self._size))
