"""Pixel-Leinwand: Alle malen frei auf der ganzen Matrix, ohne Punkte und ohne Gewinner (ARCHITECTURE.md 3.1e).

Zwei Arten zu malen (der Spieler wählt am Handy):
- Daumen: {"move": "up"|"down"|"left"|"right"|null} bewegt den eigenen Leuchtpunkt, solange der Daumen
  geschoben ist, aus Sicht des eigenen Platzes. Ist der Stift unten, malt er jedes Feld, über das er fährt.
  {"pen": 1} schaltet den Stift um.
- Raster: {"paint": [[c, r], …]} malt Felder direkt, in den Koordinaten der eigenen Sicht (siehe cell_to_world).
{"cursor": true|false} meldet die gewählte Art: Der Leuchtpunkt erscheint nur bei der Daumen-Steuerung.

{"color": i} wählt die Farbe (−1 = Radierer), {"clear": 1} löscht die Leinwand. Das Spiel endet, wenn der
Host es beendet oder alle gegangen sind.
"""

from __future__ import annotations

from dataclasses import dataclass

from gametable.core.seats import local_to_world
from gametable.display.canvas import RGB, Canvas
from gametable.games.api import GameModule, GameResult, PlayerSlot, Seat, StatusContent

ERASER = -1
PALETTE: list[RGB] = [(255, 30, 30), (255, 120, 0), (255, 220, 0), (0, 220, 60),
                      (0, 210, 220), (30, 80, 255), (190, 40, 255), (255, 255, 255)]
MOVE_S = 0.13                             # s pro Feld, solange der Daumen geschoben ist
MAX_PAINT = 40                            # Felder je Nachricht


def cell_to_world(seat: Seat, c: int, r: int) -> tuple[int, int]:
    """Raster aus Sicht des Platzes → Matrix. r = 0 ist die ferne Seite. N/S sehen 14 × 11, W/E 11 × 14."""
    if seat == "S":
        return c, r
    if seat == "N":
        return 13 - c, 10 - r
    if seat == "W":
        return 13 - r, c
    return r, 10 - c


@dataclass
class Painter:
    slot: PlayerSlot
    x: int
    y: int
    color: int
    pen: bool = True
    move: tuple[int, int] | None = None
    move_t: float = 0.0
    cursor: bool = True                   # Leuchtpunkt zeigen (nur Daumen-Steuerung)
    left: bool = False


class PixelCanvas(GameModule):
    def __init__(self, ctx, players: list[PlayerSlot], settings) -> None:
        super().__init__(ctx, players, settings)
        self.w, self.h = ctx.width, ctx.height
        self.grid: list[list[int | None]] = [[None] * self.w for _ in range(self.h)]   # Palette-Index
        starts = {"S": (6, 8), "N": (7, 2), "W": (2, 5), "E": (11, 5)}
        self.painters = {p.pid: Painter(p, *starts[p.seat], color=i % len(PALETTE))
                         for i, p in enumerate(players)}
        self.ended: GameResult | None = None

    def update(self, dt: float) -> None:
        for p in self.painters.values():
            if p.move is None:
                continue
            p.move_t -= dt
            if p.move_t <= 0:
                p.move_t += MOVE_S
                self._step(p)

    def _step(self, p: Painter) -> None:
        p.x = max(0, min(self.w - 1, p.x + p.move[0]))   # type: ignore[index]
        p.y = max(0, min(self.h - 1, p.y + p.move[1]))   # type: ignore[index]
        if p.pen:
            self._paint(p, p.x, p.y)

    def _paint(self, p: Painter, x: int, y: int) -> None:
        self.grid[y][x] = None if p.color == ERASER else p.color

    def result(self) -> GameResult | None:
        return self.ended

    # --- Eingaben ------------------------------------------------------------------------------
    def on_input(self, pid: str, data: dict) -> None:
        p = self.painters.get(pid)
        if p is None or p.left:
            return
        if "cursor" in data:
            p.cursor = bool(data["cursor"])
            if not p.cursor:
                p.move = None
        if "move" in data:
            d = local_to_world(p.slot.seat, str(data["move"]))
            p.move = d
            if d is not None:
                p.move_t = MOVE_S
                self._step(p)                 # sofort reagieren, dann wiederholen
        if data.get("pen"):
            p.pen = not p.pen
            if p.pen:
                self._paint(p, p.x, p.y)
        if "color" in data:
            try:
                i = int(data["color"])
            except (TypeError, ValueError):
                return
            if i == ERASER or 0 <= i < len(PALETTE):
                p.color = i
        if data.get("clear"):
            self.grid = [[None] * self.w for _ in range(self.h)]
            self.ctx.sound("clear")
        paint = data.get("paint")
        if isinstance(paint, list):
            for cell in paint[:MAX_PAINT]:
                try:
                    x, y = cell_to_world(p.slot.seat, int(cell[0]), int(cell[1]))
                except (TypeError, ValueError, IndexError):
                    continue
                if 0 <= x < self.w and 0 <= y < self.h:
                    self._paint(p, x, y)

    def on_player_left(self, pid: str) -> None:
        if (p := self.painters.get(pid)) is not None:
            p.left, p.move = True, None
        if all(q.left for q in self.painters.values()):
            self.ended = GameResult([], "Leinwand geschlossen", {}, [])

    def on_player_disconnected(self, pid: str) -> None:
        if (p := self.painters.get(pid)) is not None:
            p.move = None                     # sonst fährt der Punkt ohne Daumen weiter

    # --- Darstellung ---------------------------------------------------------------------------
    def render(self, canvas: Canvas) -> None:
        for y, row in enumerate(self.grid):
            for x, i in enumerate(row):
                if i is not None:
                    canvas.set(x, y, PALETTE[i])
        blink = int(self.ctx.now * 4) % 2 == 0
        for p in self.painters.values():
            if p.left:
                canvas.lamp(p.slot.number, (0, 0, 0))
                continue
            rgb = (40, 40, 40) if p.color == ERASER else PALETTE[p.color]
            canvas.lamp(p.slot.number, rgb)   # Spielerfeld zeigt die gewählte Farbe
            if p.cursor and (blink or p.pen):
                # Stift unten: blinkt zwischen Farbe und Weiß; Stift oben: blinkt aus
                canvas.set(p.x, p.y, rgb if blink else (255, 255, 255))

    # --- Sichten -------------------------------------------------------------------------------
    def _rows(self, seat: Seat) -> list[str]:
        """Bild aus Sicht des Platzes, je Feld ein Zeichen: "." oder Palette-Index."""
        cols, rows = (self.w, self.h) if seat in ("N", "S") else (self.h, self.w)
        out = []
        for r in range(rows):
            line = ""
            for c in range(cols):
                x, y = cell_to_world(seat, c, r)
                i = self.grid[y][x]
                line += "." if i is None else str(i)
            out.append(line)
        return out

    def player_view(self, pid: str) -> dict:
        p = self.painters[pid]
        return {"rows": self._rows(p.slot.seat), "color": p.color, "pen": p.pen,
                "palette": ["#%02x%02x%02x" % c for c in PALETTE]}

    def status_view(self) -> StatusContent:
        return StatusContent(kind="text", text="Malen")
