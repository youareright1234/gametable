"""WS2812B über SPI0 (spidev), eigene Bit-Codierung – geprüft mit tools/led_test.py (ARCHITECTURE.md 4.1).

1 Datenbit = 4 SPI-Bits bei 3,2 MHz ("1110" = 1, "1000" = 0), wahlweise 3 SPI-Bits bei 2,4 MHz.
Vor und nach jedem Frame liegt eine Low-Pause (reset_us), sonst zeigt die erste LED Grün.
Hinter der letzten Matrix-LED folgen die Spielerfelder 1–4: 4 × lamp_leds LEDs (lamp_chain).
Der Backend-Name bleibt "ws281x", die Bibliothek rpi_ws281x wird nicht gebraucht.
"""

from __future__ import annotations

import math

from gametable.config import MatrixConfig
from gametable.display.canvas import LAMP_BYTES
from gametable.display.matrix.api import MatrixBackend
from gametable.display.matrix.mapping import chain_order

# SPI-Bits pro Datenbit → (SPI-Takt, Muster für 1, Muster für 0)
ENCODINGS = {
    3: (2_400_000, 0b110, 0b100),
    4: (3_200_000, 0b1110, 0b1000),
}


def build_lut(spi_bits: int) -> list[bytes]:
    """Byte 0…255 → SPI-Bytes (8 Datenbits × spi_bits SPI-Bits)."""
    _, one, zero = ENCODINGS[spi_bits]
    lut = []
    for value in range(256):
        bits = 0
        for i in range(7, -1, -1):
            bits = (bits << spi_bits) | (one if value >> i & 1 else zero)
        lut.append(bits.to_bytes(spi_bits, "big"))
    return lut


def parse_device(path: str) -> tuple[int, int]:
    """"/dev/spidev0.0" → (0, 0)"""
    bus, dev = path.rsplit("spidev", 1)[1].split(".")
    return int(bus), int(dev)


class Ws281xBackend(MatrixBackend):
    physical = True

    def __init__(self, cfg: MatrixConfig) -> None:
        super().__init__(cfg.width, cfg.height)
        self.cfg = cfg
        self.hz = ENCODINGS[cfg.spi_bits][0]
        self.lut = build_lut(cfg.spi_bits)
        self.reset = bytes(math.ceil(cfg.reset_us * 1e-6 * self.hz / 8))
        # Für jede LED der Kette: Byte-Offsets der Kanäle im logischen RGB-Frame, in Farbreihenfolge
        channel = {"R": 0, "G": 1, "B": 2}
        offsets = [channel[c] for c in cfg.color_order.upper()]
        order = chain_order(cfg.width, cfg.height, cfg.serpentine, cfg.origin)
        self.frame_bytes = cfg.width * cfg.height * 3 + LAMP_BYTES
        self.byte_order = [3 * px + o for px in order for o in offsets]
        for pos in cfg.lamp_chain:              # Paar i der Kette liegt an Position lamp_chain[i]
            base = cfg.width * cfg.height * 3 + 3 * pos
            self.byte_order += [base + o for _ in range(cfg.lamp_leds) for o in offsets]
        self.spi = None

    def encode(self, rgb: bytes) -> bytes:
        lut = self.lut
        rgb = rgb.ljust(self.frame_bytes, b"\0")   # ohne Felder-Bytes: Felder aus
        return self.reset + b"".join([lut[rgb[i]] for i in self.byte_order]) + self.reset

    def open(self) -> None:
        import spidev

        bus, dev = parse_device(self.cfg.spi_device)
        self.spi = spidev.SpiDev()
        self.spi.open(bus, dev)
        self.spi.max_speed_hz = self.hz
        self.spi.mode = 0
        self.write(bytes(self.frame_bytes))

    def write(self, rgb: bytes) -> None:
        if self.spi is not None:
            self.spi.writebytes2(self.encode(rgb))

    def close(self) -> None:
        if self.spi is not None:
            self.write(bytes(self.frame_bytes))   # alle LEDs aus
            self.spi.close()
            self.spi = None
