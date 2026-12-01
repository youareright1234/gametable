"""Darstellung außerhalb des Spiels: Lobby, Platzwahl und Pausen zwischen Turnierpartien.

Lobby: Die Animation läuft weiter, jeder Spieler hat sein Spielerfeld in seiner Farbe. Verbunden =
voll, getrennt = blinkt, KI = gedimmt. Felder freier Nummern bleiben dunkel. Die Matrix zeigt keine
Tischseiten mehr, die kommen erst mit der Platzwahl.
"""

from __future__ import annotations

import math

from gametable.core.lobby import Lobby, Seat, hex_to_rgb
from gametable.display.canvas import Canvas


def seat_cells(seat: Seat, width: int, height: int) -> list[tuple[int, int]]:
    """Kante des Sitzplatzes ohne die Ecken (je 2 px Abstand)."""
    if seat == "N":
        return [(x, 0) for x in range(2, width - 2)]
    if seat == "S":
        return [(x, height - 1) for x in range(2, width - 2)]
    if seat == "W":
        return [(0, y) for y in range(2, height - 2)]
    return [(width - 1, y) for y in range(2, height - 2)]


def dim(canvas: Canvas, factor: float) -> None:
    for y in range(canvas.height):
        for x in range(canvas.width):
            r, g, b = canvas.get(x, y)
            canvas.set(x, y, (int(r * factor), int(g * factor), int(b * factor)))


def _lamps_off(canvas: Canvas) -> None:
    for number in (1, 2, 3, 4):
        canvas.lamp(number, (0, 0, 0))


def _pulse(t: float) -> float:
    return 0.3 + 0.7 * (0.5 + 0.5 * math.sin(t * math.tau))


def _scaled(rgb: tuple[int, int, int], level: float) -> tuple[int, int, int]:
    return int(rgb[0] * level), int(rgb[1] * level), int(rgb[2] * level)


def render_lobby(canvas: Canvas, lobby: Lobby, t: float) -> None:
    _lamps_off(canvas)
    for number, m in lobby.seated().items():
        if m.ai:
            level = 0.35
        elif not m.connected:
            level = 0.8 if int(t * 2) % 2 == 0 else 0.0
        else:
            level = 1.0
        canvas.lamp(number, _scaled(hex_to_rgb(m.color or "#ffffff"), level))


def render_seating(canvas: Canvas, seating, t: float) -> None:
    """Platzwahl: Jeder Spieler leuchtet an seiner Tischseite, pulsierend bis „Ich stehe hier“."""
    _lamps_off(canvas)
    for s in seating.slots:
        level = 1.0 if s.is_ai or s.pid in seating.confirmed else _pulse(t)
        rgb = _scaled(s.color, level)
        for x, y in seat_cells(s.seat, canvas.width, canvas.height):
            canvas.set(x, y, rgb)
        canvas.lamp(s.number, rgb)


def render_tournament(canvas: Canvas, tour, t: float) -> None:
    """Zwischen zwei Turnierpartien: die beiden nächsten Spieler leuchten an ihren Plätzen
    (Kante und Spielerfeld) – pulsierend, bis sie „Ich stehe hier“ getippt haben."""
    _lamps_off(canvas)
    m = tour.current
    if m is None or tour.running:
        return
    for seat, pid in zip(tour.seats, (m.a, m.b)):
        rgb = _scaled(tour.players[pid].color, 1.0 if pid in tour.ready else _pulse(t))
        for x, y in seat_cells(seat, canvas.width, canvas.height):
            canvas.set(x, y, rgb)
        canvas.lamp(tour.players[pid].number, rgb)
