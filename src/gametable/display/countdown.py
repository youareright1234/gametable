"""Countdown vor dem Spiel (ARCHITECTURE.md 6.3): Zahl an jedem Platz, Rand läuft je Sekunde ab.

Jeder Spieler bekommt seine eigene Zahl in seiner Farbe, an seiner Tischkante und zu ihm gedreht – so
sieht man gleich, wo man stehen muss. Der Rand ist an jeder Seite in der Farbe des Spielers, der dort
steht (freie Seiten weiß), und verschwindet im Lauf jeder Sekunde im Uhrzeigersinn. Spiele ohne Plätze
(seat_mode "none") zeigen eine weiße Zahl zur Seite `facing` des Manifests.
"""

from __future__ import annotations

from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import RGB, Canvas
from gametable.display.status.fonts import FONT_3X5, text_columns

WHITE: RGB = (255, 255, 255)
GLYPH_H = 5


def ring_cells(width: int, height: int) -> list[tuple[int, int, str]]:
    """Rand im Uhrzeigersinn ab oben links, mit der Seite, zu der die Zelle gehört."""
    cells = [(x, 0, "N") for x in range(width)]
    cells += [(width - 1, y, "E") for y in range(1, height)]
    cells += [(x, height - 1, "S") for x in range(width - 2, -1, -1)]
    cells += [(0, y, "W") for y in range(height - 2, 0, -1)]
    return cells


def digit_cells(text: str, seat: str, width: int, height: int) -> list[tuple[int, int]]:
    """Ziffern zum Spieler an `seat` gedreht, eine Zelle vor seiner Kante, etwas links von der Mitte
    (aus seiner Sicht), damit sich bei vier Spielern die Zahlen nicht überlappen."""
    g = SEAT_GEOMETRY[seat]
    cols = text_columns(text, FONT_3X5)
    w = len(cols)
    cx, cy = (width - 1) / 2, (height - 1) / 2
    ex = cx - g.forward[0] * (cx - 1)          # Mitte der eigenen Kante, eine Zelle nach innen
    ey = cy - g.forward[1] * (cy - 1)
    bx = round(ex - (w + 0.5) * g.right[0])
    by = round(ey - (w + 0.5) * g.right[1])
    out = []
    for gx, col in enumerate(cols):
        for gy in range(GLYPH_H):
            if col >> gy & 1:
                up = GLYPH_H - 1 - gy              # Zeile 0 des Zeichens liegt am weitesten vom Spieler weg
                out.append((bx + gx * g.right[0] + up * g.forward[0], by + gx * g.right[1] + up * g.forward[1]))
    return out


def render_countdown(canvas: Canvas, n: int, frac: float, seats: list[tuple[str, RGB]], facing: str | None) -> None:
    """n = angezeigte Zahl, frac = 0…1 verstrichener Anteil der aktuellen Sekunde.
    seats = (Platz, Farbe) je Spieler; facing gesetzt = eine weiße Zahl zu dieser Seite (Spiele ohne Plätze)."""
    colors = {} if facing else {seat: color for seat, color in seats}
    ring = ring_cells(canvas.width, canvas.height)
    for x, y, side in ring[int(len(ring) * max(0.0, min(1.0, frac))):]:
        canvas.set(x, y, colors.get(side, WHITE))
    for seat, color in ([(facing, WHITE)] if facing else seats):
        for x, y in digit_cells(str(n), seat, canvas.width, canvas.height):
            canvas.set(x, y, color)


def render_go(canvas: Canvas) -> None:
    """Startsignal: der ganze Rand blitzt weiß."""
    for x, y, _ in ring_cells(canvas.width, canvas.height):
        canvas.set(x, y, WHITE)


def render_pause(canvas: Canvas) -> None:
    """Pausen-Zeichen: zwei senkrechte Balken in der Mitte."""
    top = (canvas.height - 5) // 2
    for x0 in (canvas.width // 2 - 3, canvas.width // 2 + 1):
        canvas.rect(x0, top, 2, 5, WHITE)
