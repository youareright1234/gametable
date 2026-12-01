"""RGB-Zeichenfläche für die Matrix in logischen Koordinaten.

(0,0) ist oben links, x nach rechts, y nach unten. Alles außerhalb der Fläche wird
stillschweigend abgeschnitten, damit Spiele nicht selbst prüfen müssen.
Text gibt es mit der schmalen 3×5-Schrift der Statusanzeige (z. B. für den Countdown).
Dazu kommen die vier Spielerfelder an der Nordkante (lamp), eine Farbe je Spielernummer 1–4 (links → rechts).
"""

from __future__ import annotations

from dataclasses import dataclass

from gametable.display.status.fonts import FONT_3X5, text_columns

RGB = tuple[int, int, int]
BLACK: RGB = (0, 0, 0)
LAMP_COUNT = 4               # Spielerfelder = Spielernummern 1–4, von links nach rechts
LAMP_BYTES = LAMP_COUNT * 3


@dataclass(frozen=True)
class Frame:
    """Unveränderlicher Snapshot: width*height*3 Bytes, zeilenweise, (0,0) zuerst."""

    width: int
    height: int
    data: bytes
    stamp: float = 0.0   # time.monotonic() der ältesten Eingabe, die in diesen Frame einging (Latenzmessung)
    lamps: bytes = bytes(LAMP_BYTES)   # Spielerfelder 1–4, je 3 Bytes

    def pixel(self, x: int, y: int) -> RGB:
        i = (y * self.width + x) * 3
        return self.data[i], self.data[i + 1], self.data[i + 2]

    def lamp(self, number: int) -> RGB:
        i = (number - 1) * 3
        return self.lamps[i], self.lamps[i + 1], self.lamps[i + 2]


def _clamp(v: int) -> int:
    return 0 if v < 0 else 255 if v > 255 else int(v)


class _Surface:
    width: int
    height: int

    def set(self, x: int, y: int, rgb: RGB) -> None:
        raise NotImplementedError

    def get(self, x: int, y: int) -> RGB:
        raise NotImplementedError

    def clear(self, rgb: RGB = BLACK) -> None:
        self.rect(0, 0, self.width, self.height, rgb)

    def rect(self, x: int, y: int, w: int, h: int, rgb: RGB, fill: bool = True) -> None:
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                if fill or yy in (y, y + h - 1) or xx in (x, x + w - 1):
                    self.set(xx, yy, rgb)

    def line(self, x0: int, y0: int, x1: int, y1: int, rgb: RGB) -> None:
        """Bresenham, beide Endpunkte inklusive."""
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while True:
            self.set(x0, y0, rgb)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def text(self, x: int, y: int, text: str, rgb: RGB, font: dict[str, tuple[int, ...]] = FONT_3X5) -> int:
        """Zeichnet Text mit der linken oberen Ecke bei (x, y). Gibt die Breite in Pixeln zurück."""
        cols = text_columns(text, font)
        for i, col in enumerate(cols):
            for row in range(8):
                if col >> row & 1:
                    self.set(x + i, y + row, rgb)
        return len(cols)

    def sub(self, x0: int, y0: int, w: int, h: int) -> SubCanvas:
        """Ausschnitt mit eigenen Koordinaten, z. B. das 11×11-Spielfeld von Pong."""
        return SubCanvas(self, x0, y0, w, h)


class Canvas(_Surface):
    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self._buf = bytearray(width * height * 3)
        self._lamps = bytearray(LAMP_BYTES)

    def set(self, x: int, y: int, rgb: RGB) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            i = (y * self.width + x) * 3
            self._buf[i] = _clamp(rgb[0])
            self._buf[i + 1] = _clamp(rgb[1])
            self._buf[i + 2] = _clamp(rgb[2])

    def get(self, x: int, y: int) -> RGB:
        if 0 <= x < self.width and 0 <= y < self.height:
            i = (y * self.width + x) * 3
            return self._buf[i], self._buf[i + 1], self._buf[i + 2]
        return BLACK

    def clear(self, rgb: RGB = BLACK) -> None:
        """Löscht auch die Spielerfelder."""
        self._buf[:] = bytes((_clamp(rgb[0]), _clamp(rgb[1]), _clamp(rgb[2]))) * (self.width * self.height)
        self._lamps[:] = bytes(LAMP_BYTES)

    def lamp(self, number: int, rgb: RGB) -> None:
        """Spielerfeld der Spielernummer 1–4 setzen."""
        if 1 <= number <= LAMP_COUNT:
            i = (number - 1) * 3
            self._lamps[i:i + 3] = bytes((_clamp(rgb[0]), _clamp(rgb[1]), _clamp(rgb[2])))

    def get_lamp(self, number: int) -> RGB:
        i = (number - 1) * 3
        return self._lamps[i], self._lamps[i + 1], self._lamps[i + 2]

    def load(self, data: bytes) -> None:
        """Fertiges Bild (width*height*3 Bytes, zeilenweise) übernehmen, z. B. eine Überblendung."""
        if len(data) != len(self._buf):
            raise ValueError("falsche Bildgröße")
        self._buf[:] = data

    def freeze(self, stamp: float = 0.0) -> Frame:
        return Frame(self.width, self.height, bytes(self._buf), stamp, bytes(self._lamps))


class SubCanvas(_Surface):
    def __init__(self, parent: _Surface, x0: int, y0: int, width: int, height: int) -> None:
        self.parent, self.x0, self.y0 = parent, x0, y0
        self.width, self.height = width, height

    def set(self, x: int, y: int, rgb: RGB) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            self.parent.set(self.x0 + x, self.y0 + y, rgb)

    def get(self, x: int, y: int) -> RGB:
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.parent.get(self.x0 + x, self.y0 + y)
        return BLACK
