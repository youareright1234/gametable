"""Hardware-Treiber ohne Hardware: Mapping, Codierung und SPI-Bytes gegen die geprüften Testprogramme."""

import sys
import types
from pathlib import Path

import pytest

from gametable.config import MatrixConfig, StatusConfig
from gametable.display.matrix.mapping import chain_order
from gametable.display.matrix.ws281x import Ws281xBackend, build_lut, parse_device
from gametable.display.status.max7219 import Max7219Backend
from gametable.display.status.render import pack

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import led_test  # noqa: E402
import status_test  # noqa: E402


class FakeSpi:
    def __init__(self):
        self.out = []

    def writebytes(self, b):
        self.out.append(list(b))

    def writebytes2(self, b):
        self.out.append(bytes(b))


@pytest.mark.parametrize("serpentine", ["rows", "cols", "none"])
@pytest.mark.parametrize("origin,flip_x,flip_y", [("top_left", 0, 0), ("top_right", 1, 0),
                                                  ("bottom_left", 0, 1), ("bottom_right", 1, 1)])
def test_mapping_matches_led_test(serpentine, origin, flip_x, flip_y):
    ref = led_test.Matrix.__new__(led_test.Matrix)
    ref.w, ref.h, ref.serpentine, ref.flip_x, ref.flip_y = 14, 11, serpentine, flip_x, flip_y
    order = chain_order(14, 11, serpentine, origin)
    assert sorted(order) == list(range(154))                       # jede LED genau einmal
    assert all(order[ref.index(x, y)] == y * 14 + x for y in range(11) for x in range(14))


def test_encoding_matches_led_test():
    assert build_lut(4) == led_test.build_lut(4)
    assert build_lut(3) == led_test.build_lut(3)


def test_ws281x_frame_layout():
    b = Ws281xBackend(MatrixConfig())          # GRB, 4 Bit, 300 µs Reset
    rgb = bytearray(154 * 3)
    rgb[0:3] = bytes((10, 20, 30))             # Pixel (0,0) = LED 0
    buf = b.encode(bytes(rgb))
    reset = len(b.reset)
    assert reset == 120 and len(buf) == 2 * reset + (154 + 8) * 3 * 4   # Matrix + 4 Felder à 2 LEDs
    assert buf[:reset] == bytes(reset) and buf[-reset:] == bytes(reset)
    lut = build_lut(4)
    assert buf[reset:reset + 12] == lut[20] + lut[10] + lut[30]   # G, R, B


def test_ws281x_serpentine_second_row_is_reversed():
    b = Ws281xBackend(MatrixConfig())
    rgb = bytearray(154 * 3)
    rgb[(1 * 14 + 13) * 3 + 1] = 255           # Pixel (13,1) grün = LED 14 bei "rows"
    buf = b.encode(bytes(rgb))
    start = len(b.reset) + 14 * 12
    assert buf[start:start + 4] == build_lut(4)[255]


def test_ws281x_lamps_follow_matrix_in_chain_order():
    b = Ws281xBackend(MatrixConfig(lamp_chain=[3, 2, 1, 0]))     # Kette läuft von rechts
    rgb = bytearray(154 * 3 + 12)
    rgb[154 * 3 + 9:154 * 3 + 12] = bytes((0, 255, 0))           # Feld 4 grün
    buf = b.encode(bytes(rgb))
    start = len(b.reset) + 154 * 12
    lut = build_lut(4)
    assert buf[start:start + 12] == lut[255] + lut[0] + lut[0]   # LED 154 = Paar 0 = ganz rechts = Feld 4
    assert buf[start + 12:start + 24] == buf[start:start + 12]   # beide LEDs des Feldes
    assert buf[start + 24:start + 36] == lut[0] * 3


def test_parse_device():
    assert parse_device("/dev/spidev0.0") == (0, 0)
    assert parse_device("/dev/spidev1.2") == (1, 2)


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_max7219_sends_same_bytes_as_status_test(rotate, mirror, reverse):
    ref = status_test.StatusDisplay.__new__(status_test.StatusDisplay)
    ref.modules, ref.w, ref.h, ref.rotate, ref.mirror, ref.reverse = 4, 32, 8, rotate, mirror, reverse
    ref.fb = [[0] * 32 for _ in range(8)]
    ref.spi = FakeSpi()
    for m in range(4):                         # wie "orient": Ziffer + Eckpunkt je Modul
        ref.draw_columns(list(status_test.FONT[str(m + 1)]), m * 8 + 2)
        ref.set(m * 8, 0)
    ref.show()
    cols = [0] * 32
    for y in range(8):
        for x in range(32):
            if ref.fb[y][x]:
                cols[x] |= 1 << y
    b = Max7219Backend(StatusConfig(rotate=rotate, mirror=mirror, reverse=reverse))
    b.spi = FakeSpi()
    b._last_init = 1e18                        # keine Re-Initialisierung im Test
    b.write(pack(cols))
    assert b.spi.out == ref.spi.out


def test_max7219_flip_rotates_whole_display():
    cols = [0] * 32
    cols[0] = 0x01                             # Pixel oben links
    flipped = Max7219Backend(StatusConfig(flip=True))
    plain = Max7219Backend(StatusConfig())
    for b in (flipped, plain):
        b.spi = FakeSpi()
        b._last_init = 1e18
        b.write(pack(cols))
    # ohne flip: Zeile 0 (Register 1), linkes Modul; mit flip: Zeile 7 (Register 8), rechtes Modul
    assert plain.spi.out[0] == [1, 0, 1, 0, 1, 0, 1, 0x80]
    assert flipped.spi.out[7] == [8, 0x01, 8, 0, 8, 0, 8, 0]


def test_backend_that_fails_to_open_is_skipped():
    from gametable.display.matrix.api import MatrixBackend, MatrixOutput

    class Broken(MatrixBackend):
        def open(self):
            raise OSError("kein SPI")

        def write(self, rgb):
            raise AssertionError("darf nicht aufgerufen werden")

    out = MatrixOutput([Broken(2, 1)], 0.3, 0.8, 2.2, 5.0)
    out.start()
    out.stop()
    assert out.backends == []


def test_lamp_config_is_validated():
    with pytest.raises(ValueError):
        MatrixConfig(lamp_chain=[0, 1, 2, 2])
    with pytest.raises(ValueError):
        MatrixConfig(lamp_columns=[[0], [1], [2], [14]])        # Spalte 14 gibt es nicht
