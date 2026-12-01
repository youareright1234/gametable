"""Statusanzeige: verkettete MAX7219-Module an SPI1, direkt über spidev (ohne luma).

Dieselbe Ansteuerung und dieselben Ausrichtungs-Optionen wie tools/status_test.py:
rotate (je Modul), mirror, reverse (Modulreihenfolge) – mit `status_test.py orient` bestimmen.
flip dreht die ganze Anzeige um 180° (lesbar von der anderen Tischseite).
Alle 60 s werden die Register neu gesetzt (Selbstheilung nach Störungen, ARCHITECTURE.md 9.2).
"""

from __future__ import annotations

import time

from gametable.config import StatusConfig
from gametable.display.status.api import HEIGHT, WIDTH, StatusBackend

REG_DIGIT0 = 0x01
REG_DECODE = 0x09
REG_INTENSITY = 0x0A
REG_SCANLIMIT = 0x0B
REG_SHUTDOWN = 0x0C
REG_DISPLAYTEST = 0x0F
REINIT_S = 60.0


def unpack(bitmap: bytes) -> list[list[int]]:
    """32 Bytes zeilenweise (MSB = links) → fb[y][x] mit 0/1."""
    return [[bitmap[y * (WIDTH // 8) + x // 8] >> (7 - x % 8) & 1 for x in range(WIDTH)] for y in range(HEIGHT)]


class Max7219Backend(StatusBackend):
    def __init__(self, cfg: StatusConfig) -> None:
        self.cfg = cfg
        self.modules = cfg.cascaded
        self.width = 8 * self.modules
        self.spi = None
        self._contrast = cfg.contrast
        self._last_init = 0.0
        self._last_bitmap: bytes | None = None

    # --- Low-Level (wie status_test.py) ----------------------------------------------
    def _write_all(self, reg: int, values: list[int]) -> None:
        """values[i] gehört zu Modul i (0 = links). Das zuerst gesendete Paar landet im letzten Modul."""
        order = list(range(self.modules))
        if not self.cfg.reverse:
            order.reverse()
        buf: list[int] = []
        for i in order:
            buf += [reg, values[i] & 0xFF]
        self.spi.writebytes(buf)   # type: ignore[union-attr]

    def _write_reg(self, reg: int, value: int) -> None:
        self._write_all(reg, [value] * self.modules)

    def _init_registers(self) -> None:
        self._write_reg(REG_DISPLAYTEST, 0)
        self._write_reg(REG_SCANLIMIT, 7)
        self._write_reg(REG_DECODE, 0)
        self._write_reg(REG_INTENSITY, self._contrast)
        self._write_reg(REG_SHUTDOWN, 1)
        self._last_init = time.monotonic()

    def _logical(self, fb: list[list[int]], module: int, dx: int, dy: int) -> int:
        """Welcher logische Pixel erscheint an Geräte-Position (dx, dy) des Moduls?"""
        if self.cfg.mirror:
            dx = 7 - dx
        r = self.cfg.rotate
        if r == 90:
            lx, ly = dy, 7 - dx
        elif r == 180:
            lx, ly = 7 - dx, 7 - dy
        elif r == 270:
            lx, ly = 7 - dy, dx
        else:
            lx, ly = dx, dy
        x, y = module * 8 + lx, ly
        if self.cfg.flip:
            x, y = WIDTH - 1 - x, HEIGHT - 1 - y
        return fb[y][x] if x < WIDTH else 0

    # --- StatusBackend -----------------------------------------------------------------
    def open(self) -> None:
        import spidev

        self.spi = spidev.SpiDev()
        self.spi.open(self.cfg.spi_port, self.cfg.spi_device)
        self.spi.max_speed_hz = self.cfg.speed_hz
        self.spi.mode = 0
        self._init_registers()
        self.write(bytes(WIDTH * HEIGHT // 8))

    def write(self, bitmap: bytes) -> None:
        if self.spi is None:
            return
        if time.monotonic() - self._last_init > REINIT_S:
            self._init_registers()
        fb = unpack(bitmap)
        for dy in range(8):
            values = []
            for m in range(self.modules):
                byte = 0
                for dx in range(8):
                    if self._logical(fb, m, dx, dy):
                        byte |= 0x80 >> dx
                values.append(byte)
            self._write_all(REG_DIGIT0 + dy, values)
        self._last_bitmap = bitmap

    def set_contrast(self, level: int) -> None:
        self._contrast = max(0, min(15, level))
        if self.spi is not None:
            self._write_reg(REG_INTENSITY, self._contrast)

    def close(self) -> None:
        if self.spi is not None:
            self.write(bytes(WIDTH * HEIGHT // 8))
            self._write_reg(REG_SHUTDOWN, 0)
            self.spi.close()
            self.spi = None
