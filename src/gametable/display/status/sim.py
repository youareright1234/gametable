"""Simulator-Backend: schickt die Bitmap binär an alle /sim/ws-Clients (0x02 | 32 Bytes)."""

from __future__ import annotations

from typing import Callable

from gametable.display.status.api import BITMAP_BYTES, StatusBackend


class SimStatusBackend(StatusBackend):
    def __init__(self, publish: Callable[[bytes], None]) -> None:
        self._publish = publish

    def write(self, bitmap: bytes) -> None:
        self._publish(b"\x02" + bitmap)

    def close(self) -> None:
        self._publish(b"\x02" + bytes(BITMAP_BYTES))
