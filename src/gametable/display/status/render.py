"""StatusContent → 32×8-Bitmap. Reine Funktionen ohne Zustand, damit sie leicht testbar sind."""

from __future__ import annotations

from gametable.display.status.api import BITMAP_BYTES, HEIGHT, WIDTH, StatusContent
from gametable.display.status.fonts import FONT_3X5, FONT_5X7, text_columns

SCROLL_GAP = 12   # Pixel Abstand, bevor der Lauftext von vorn beginnt


def pack(columns: list[int]) -> bytes:
    """WIDTH Spalten-Bytes (Bit 0 = oben) → zeilenweise gepackte Bitmap (MSB = links)."""
    out = bytearray(BITMAP_BYTES)
    for x, col in enumerate(columns[:WIDTH]):
        for y in range(HEIGHT):
            if col >> y & 1:
                out[y * (WIDTH // 8) + x // 8] |= 0x80 >> (x % 8)
    return bytes(out)


def _place(screen: list[int], cols: list[int], x0: int, shift: int = 0) -> None:
    for i, col in enumerate(cols):
        x = x0 + i
        if 0 <= x < WIDTH:
            screen[x] |= (col << shift) & 0xFF


def text_fits(text: str) -> bool:
    return len(text_columns(text)) <= WIDTH


def render(content: StatusContent | None, t: float) -> bytes:
    """t = Sekunden seit dieser Inhalt angezeigt wird (für den Lauftext)."""
    screen = [0] * WIDTH
    if content is None:
        pass
    elif content.kind == "bitmap":
        return (content.bitmap or b"").ljust(BITMAP_BYTES, b"\0")[:BITMAP_BYTES]
    elif content.kind == "text" and text_fits(content.text or ""):
        cols = text_columns(content.text or "")
        _place(screen, cols, (WIDTH - len(cols)) // 2)
    elif content.kind in ("text", "scroll"):
        # Endlosband: Kopien im Abstand SCROLL_GAP, läuft nach links; beginnt am rechten Rand
        cols = text_columns(content.text or "")
        period = len(cols) + SCROLL_GAP
        x = WIDTH - int(t * content.scroll_speed)
        if x <= -len(cols):                                   # erste sichtbare Kopie suchen
            x += ((-len(cols) - x) // period + 1) * period
        while x < WIDTH:
            _place(screen, cols, x)
            x += period
    elif content.kind == "scores":
        scores = tuple(s for s in (content.scores or ())[:4] if s != "")
        field = WIDTH // max(1, len(scores))
        for i, score in enumerate(scores):
            cols = text_columns(score)
            shift = 0
            if len(cols) > field:
                cols, shift = text_columns(score, FONT_3X5), 1
            _place(screen, cols[:field], i * field + (field - len(cols[:field])) // 2, shift)
        if content.bar is not None:
            for x in range(round(max(0.0, min(1.0, content.bar)) * WIDTH)):
                screen[x] |= 1 << (HEIGHT - 1)
    return pack(screen)
