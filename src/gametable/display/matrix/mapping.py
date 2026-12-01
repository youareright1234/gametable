"""Pixel-Mapping: logische Pixel (zeilenweise, (0,0) oben links) → Position in der LED-Kette.

Dieselbe Logik wie tools/led_test.py: serpentine "rows"/"cols"/"none", origin = Ecke, an der LED 0 sitzt.
"""

from __future__ import annotations

from typing import Literal

Serpentine = Literal["rows", "cols", "none"]
Origin = Literal["top_left", "top_right", "bottom_left", "bottom_right"]


def chain_index(x: int, y: int, width: int, height: int, serpentine: Serpentine, origin: Origin) -> int:
    """Logische Koordinate → Index in der Kette."""
    if origin in ("top_right", "bottom_right"):
        x = width - 1 - x
    if origin in ("bottom_left", "bottom_right"):
        y = height - 1 - y
    if serpentine == "rows":
        return y * width + (x if y % 2 == 0 else width - 1 - x)
    if serpentine == "cols":
        return x * height + (y if x % 2 == 0 else height - 1 - y)
    return y * width + x


def chain_order(width: int, height: int, serpentine: Serpentine, origin: Origin) -> list[int]:
    """order[k] = logischer Pixelindex der k-ten LED in der Kette."""
    order = [-1] * (width * height)
    for y in range(height):
        for x in range(width):
            order[chain_index(x, y, width, height, serpentine, origin)] = y * width + x
    if -1 in order:
        raise ValueError("Mapping erreicht nicht alle LEDs")
    return order
