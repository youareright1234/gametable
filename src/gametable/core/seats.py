"""Sitzplatz-Geometrie: lokale Achsen jedes Platzes in Welt-Koordinaten (ARCHITECTURE.md 3.1).

Jeder Spieler blickt zur Tischmitte. Controller schicken lokale Werte ("+ = nach rechts aus
meiner Sicht"), das Spiel rechnet sie mit to_world() in Welt-Richtungen um.
"""

from __future__ import annotations

from dataclasses import dataclass

from gametable.core.lobby import Seat

Vec = tuple[int, int]


@dataclass(frozen=True)
class SeatGeometry:
    seat: Seat
    right: Vec        # "rechts" aus Sicht des Spielers, in Welt-Koordinaten
    forward: Vec      # Blickrichtung (zur Tischmitte)
    rotation: int     # Grad, um Text/Grafik für diesen Platz lesbar zu drehen

    def to_world(self, local_x: float, local_y: float = 0.0) -> tuple[float, float]:
        """Lokaler Vektor (x = rechts, y = vorne) → Welt-Vektor."""
        return (local_x * self.right[0] + local_y * self.forward[0],
                local_x * self.right[1] + local_y * self.forward[1])


def local_to_world(seat: Seat, name: str) -> Vec | None:
    """"up" (vom Platz weg), "down", "left", "right" aus Sicht des Platzes → Welt-Richtung."""
    g = SEAT_GEOMETRY[seat]
    return {"up": g.forward, "down": (-g.forward[0], -g.forward[1]),
            "right": g.right, "left": (-g.right[0], -g.right[1])}.get(name)


SEAT_GEOMETRY: dict[Seat, SeatGeometry] = {
    "S": SeatGeometry("S", right=(1, 0), forward=(0, -1), rotation=0),
    "W": SeatGeometry("W", right=(0, 1), forward=(1, 0), rotation=90),
    "N": SeatGeometry("N", right=(-1, 0), forward=(0, 1), rotation=180),
    "E": SeatGeometry("E", right=(0, -1), forward=(-1, 0), rotation=270),
}
