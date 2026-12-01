"""LEDtris: eigenes Fallblock-Duell über den Tisch (ARCHITECTURE.md 3.1b).

Gespielt wird von den kurzen Tischseiten aus, die Steine fallen entlang der langen Seite. Jeder Spieler
hat ein eigenes Brett in **lokalen** Koordinaten: Spalte c von links nach rechts aus seiner Sicht, Zeile
r = 0 an der fernen Seite (dort erscheinen die Steine), r = 13 an seiner Tischkante (dort stapelt er).
W spielt die obere Hälfte (Welt x = 13 − r, y = c), E die untere (x = r, y = 10 − c), je 5 × 14; die
Zeile y = 5 dazwischen bleibt frei. Allein von W aus auf 11 × 14. Deshalb gelten "links/rechts/drehen"
für beide ohne Umrechnung.

Eigener Steinsatz aus 3er- und 4er-Formen (kein langer 4er-Stab), beide bekommen dieselbe Folge.
Allein: Punkte-Rekord auf Zeit. Zu zweit: nach Ablauf der Zeit gewinnt die höhere Punktzahl;
wer zu hoch stapelt, beendet die Partie sofort und verliert.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from gametable.display.canvas import RGB, Canvas
from gametable.games.api import GameModule, GameResult, PlayerSlot, Seat, StatusContent, solo_scores, status_scores

W, H = 5, 14                              # Brett im Duell (Breite, Höhe)
SOLO_W = 11                               # Breite allein: die ganze Matrix, von W aus
DIVIDER_Y = 5                             # freie Zeile zwischen den Duell-Brettern

# Name → (Zellen in Grundlage, Farbe)
PIECES: dict[str, tuple[tuple[tuple[int, int], ...], RGB]] = {
    "stab":   (((0, 0), (1, 0), (2, 0)), (255, 40, 120)),            # 3 in einer Reihe
    "winkel": (((0, 0), (0, 1), (1, 1)), (255, 190, 0)),             # 3 über Eck
    "block":  (((0, 0), (1, 0), (0, 1), (1, 1)), (40, 130, 255)),     # 2 × 2
    "gabel":  (((0, 0), (1, 0), (2, 0), (1, 1)), (170, 60, 255)),
    "haken":  (((0, 0), (0, 1), (0, 2), (1, 2)), (0, 220, 110)),
    "stufe":  (((1, 0), (2, 0), (0, 1), (1, 1)), (255, 95, 15)),
}
ORDER = list(PIECES)

LINE_POINTS = {1: 10, 2: 30, 3: 60}       # mehr als 3 Reihen gehen mit diesen Steinen nicht
STREAK_BONUS = 5                          # je weitere Abräum-Runde in Folge
CLEAN_BONUS = 50                          # Brett nach dem Abräumen ganz leer
LOCK_DELAY = 0.5                          # s, die ein aufliegender Stein noch geschoben werden kann
MAX_LOCK_RESETS = 10
CLEAR_TIME = 0.3                          # s, die volle Reihen weiß aufleuchten
SPEEDUP_EVERY = 20.0                      # s: so oft wird es schneller
SPEEDUP = 0.88
MIN_FALL = 0.12                           # s pro Reihe, schneller wird es nie
TEMPO = {"ruhig": 1.0, "normal": 0.8, "flott": 0.6}   # s pro Reihe zu Beginn


class LedtrisSettings(BaseModel):
    minutes: Literal[2, 3, 5] = Field(3, title="Minuten")
    tempo: Literal["ruhig", "normal", "flott"] = Field("normal", title="Tempo")


def _normalize(cells) -> tuple[tuple[int, int], ...]:
    mx, my = min(x for x, _ in cells), min(y for _, y in cells)
    return tuple(sorted((x - mx, y - my) for x, y in cells))


def _rotations(cells) -> list[tuple[tuple[int, int], ...]]:
    """Alle 4 Lagen im Uhrzeigersinn (aus Sicht des Spielers)."""
    out = [_normalize(cells)]
    for _ in range(3):
        out.append(_normalize([(-y, x) for x, y in out[-1]]))
    return out


SHAPES = {name: _rotations(cells) for name, (cells, _) in PIECES.items()}


def _size(cells) -> tuple[int, int]:
    return max(x for x, _ in cells) + 1, max(y for _, y in cells) + 1


@dataclass
class Board:
    slot: PlayerSlot
    w: int = W
    grid: list[list[RGB | None]] = field(default_factory=list)
    seq: int = 0                          # Index in der gemeinsamen Steinfolge
    piece: str | None = None
    rot: int = 0
    x: int = 0
    y: int = 0
    fall_t: float = 0.0
    lock_t: float = 0.0
    lock_resets: int = 0
    clearing: list[int] = field(default_factory=list)
    clear_t: float = 0.0
    score: int = 0
    lines: int = 0
    streak: int = 0
    pieces: int = 0
    topped: bool = False
    left: bool = False                    # hat aufgegeben (Tisch verlassen / Schonfrist abgelaufen)
    flash: float = 0.0                    # Spielerfeld leuchtet weiß nach dem Abräumen

    def __post_init__(self) -> None:
        if not self.grid:
            self.grid = [[None] * self.w for _ in range(H)]

    @property
    def out(self) -> bool:
        return self.topped or self.left

    def cells(self, rot: int | None = None, x: int | None = None, y: int | None = None):
        shape = SHAPES[self.piece][self.rot if rot is None else rot]   # type: ignore[index]
        x = self.x if x is None else x
        y = self.y if y is None else y
        return [(x + cx, y + cy) for cx, cy in shape]

    def fits(self, cells) -> bool:
        return all(0 <= c < self.w and 0 <= r < H and self.grid[r][c] is None for c, r in cells)

    def ghost_y(self) -> int:
        y = self.y
        while self.fits(self.cells(y=y + 1)):
            y += 1
        return y


class Ledtris(GameModule):
    def __init__(self, ctx, players: list[PlayerSlot], settings: LedtrisSettings | None) -> None:
        super().__init__(ctx, players, settings or LedtrisSettings())
        s: LedtrisSettings = self.settings   # type: ignore[assignment]
        self.duration = s.minutes * 60.0
        self.start_fall = TEMPO[s.tempo]
        solo = len(players) == 1
        # Rekord-Variante "hoch" = 11 × 14. Ältere Rekorde (ohne Variante 7 × 11, "ganz" 14 × 11) gelten nicht mehr
        self.variant = "hoch" if solo else ""
        self.boards: dict[str, Board] = {p.pid: Board(p, SOLO_W if solo else W) for p in players}
        self.by_seat: dict[Seat, Board] = {b.slot.seat: b for b in self.boards.values()}
        self.sequence: list[str] = []         # gemeinsame Steinfolge, wächst in gemischten Sätzen
        self.time = 0.0
        self.ended: GameResult | None = None
        self.tainted = False                  # allein: Spieler war weg, die KI hat übernommen → kein Rekord

    # --- Steinfolge ---------------------------------------------------------------------
    def _piece_at(self, i: int) -> str:
        while len(self.sequence) <= i:
            bag = ORDER[:]
            self.ctx.rng.shuffle(bag)
            self.sequence += bag
        return self.sequence[i]

    def _spawn(self, b: Board) -> None:
        b.piece = self._piece_at(b.seq)
        b.seq += 1
        b.rot = 0
        w, _ = _size(SHAPES[b.piece][0])
        b.x, b.y = (b.w - w) // 2, 0
        b.fall_t = b.lock_t = 0.0
        b.lock_resets = 0
        if not b.fits(b.cells()):
            b.piece = None
            b.topped = True
            self.ctx.sound("topout", where="both")
            self.ctx.vibrate(b.slot.pid, [400])
            self._finish(topped=b)

    # --- Lebenszyklus -------------------------------------------------------------------
    def start(self) -> None:
        for b in self.boards.values():
            self._spawn(b)

    def fall_interval(self) -> float:
        return max(MIN_FALL, self.start_fall * SPEEDUP ** int(self.time // SPEEDUP_EVERY))

    def update(self, dt: float) -> None:
        if self.ended is not None:
            return
        self.time += dt
        for b in self.boards.values():
            b.flash = max(0.0, b.flash - dt)
            if not b.out:
                self._update_board(b, dt)
            if self.ended is not None:
                return
        if self.time >= self.duration:
            self._finish()

    def _update_board(self, b: Board, dt: float) -> None:
        if b.clearing:
            b.clear_t -= dt
            if b.clear_t <= 0:
                self._remove_rows(b)
                self._spawn(b)
            return
        if b.piece is None:
            return
        if b.fits(b.cells(y=b.y + 1)):
            b.lock_t = 0.0
            b.fall_t += dt
            if b.fall_t >= self.fall_interval():
                b.fall_t = 0.0
                b.y += 1
        else:
            b.lock_t += dt
            if b.lock_t >= LOCK_DELAY:
                self._lock(b)

    def _lock(self, b: Board) -> None:
        color = PIECES[b.piece][1]   # type: ignore[index]
        for c, r in b.cells():
            b.grid[r][c] = color
        b.piece = None
        b.pieces += 1
        b.score += 1
        full = [r for r in range(H) if all(b.grid[r])]
        if not full:
            b.streak = 0
            self.ctx.sound("lock")
            self._spawn(b)
            return
        b.streak += 1
        b.lines += len(full)
        b.score += LINE_POINTS[min(len(full), 3)] + STREAK_BONUS * (b.streak - 1)
        b.clearing, b.clear_t = full, CLEAR_TIME
        b.flash = CLEAR_TIME * 2
        self.ctx.sound("clear")
        self.ctx.vibrate(b.slot.pid, [40, 40, 40])

    def _remove_rows(self, b: Board) -> None:
        keep = [row for r, row in enumerate(b.grid) if r not in b.clearing]
        b.grid = [[None] * b.w for _ in b.clearing] + keep    # nachrücken Richtung eigene Kante
        b.clearing = []
        if all(cell is None for row in b.grid for cell in row):
            b.score += CLEAN_BONUS

    # --- Eingaben -----------------------------------------------------------------------------
    def on_input(self, pid: str, data: dict) -> None:
        """{"act": "left"|"right"|"rotate"|"drop"} – aus Sicht des eigenen Platzes."""
        b = self.boards.get(pid)
        if b is None or b.out or b.piece is None or self.ended is not None:
            return
        act = data.get("act")
        if act in ("left", "right"):
            dx = -1 if act == "left" else 1
            if b.fits(b.cells(x=b.x + dx)):
                b.x += dx
                self._moved(b)
        elif act == "rotate":
            self._rotate(b)
        elif act == "drop":
            b.y = b.ghost_y()
            self._lock(b)

    def _moved(self, b: Board) -> None:
        """Geschobener Stein, der aufliegt, bekommt noch einmal Zeit – aber nicht endlos."""
        if b.lock_t > 0 and b.lock_resets < MAX_LOCK_RESETS:
            b.lock_t = 0.0
            b.lock_resets += 1

    def _rotate(self, b: Board) -> None:
        rot = (b.rot + 1) % 4
        ow, oh = _size(SHAPES[b.piece][b.rot])   # type: ignore[index]
        nw, nh = _size(SHAPES[b.piece][rot])     # type: ignore[index]
        x0, y0 = b.x + (ow - nw) // 2, b.y + (oh - nh) // 2   # um die Mitte drehen
        for dy in (0, -1):                       # am Rand oder Stapel ausweichen
            for dx in (0, -1, 1, -2, 2):
                if b.fits(b.cells(rot, x0 + dx, max(0, y0 + dy))):
                    b.rot, b.x, b.y = rot, x0 + dx, max(0, y0 + dy)
                    self._moved(b)
                    return

    def on_player_disconnected(self, pid: str) -> None:
        if len(self.boards) == 1:
            self.tainted = True

    def on_player_left(self, pid: str) -> None:
        if (b := self.boards.get(pid)) is not None and self.ended is None:
            b.left = True
            self._finish(topped=b)

    # --- Ende --------------------------------------------------------------------------------
    def _finish(self, topped: Board | None = None) -> None:
        boards = list(self.boards.values())
        pid = {b.slot.pid: b for b in boards}
        scores = {p: b.score for p, b in pid.items()}
        if len(boards) == 1:
            b = boards[0]
            best = self.best
            text = f"{b.score} Punkte"
            if not self.tainted and b.score > 0 and (best is None or b.score > best):
                text += " – neuer Rekord!"
            elif best is not None:
                text += f" (Rekord {best})"
            self.ended = GameResult([b.slot.pid], text, scores, [b.slot.pid],
                                    highscore=None if self.tainted else b.score,
                                    highscore_variant=self.variant)
            return
        if topped is not None:
            other = next(b for b in boards if b is not topped)
            why = "hat aufgegeben" if topped.left else "hat zu hoch gestapelt"
            self.ended = GameResult([other.slot.pid], f"{topped.slot.name} {why} – {other.slot.name} gewinnt",
                                    scores, [other.slot.pid, topped.slot.pid])
            return
        ranked = sorted(boards, key=lambda b: b.score, reverse=True)
        a, z = ranked
        if a.score == z.score:
            self.ended = GameResult([], f"Unentschieden {a.score}:{z.score}", scores, [])
        else:
            self.ended = GameResult([a.slot.pid], f"{a.slot.name} gewinnt {a.score}:{z.score}", scores,
                                    [a.slot.pid, z.slot.pid])

    def result(self) -> GameResult | None:
        return self.ended

    # --- Darstellung -------------------------------------------------------------------------
    @property
    def best(self) -> int | None:
        """Rekord für das Spiel allein (ganze Matrix)."""
        return self.ctx.records.get(self.variant)

    @staticmethod
    def _world(seat: Seat, c: int, r: int) -> tuple[int, int]:
        return (H - 1 - r, c) if seat == "W" else (r, SOLO_W - 1 - c)

    def render(self, canvas: Canvas) -> None:
        for seat, b in self.by_seat.items():
            pc = b.slot.color
            tint = tuple(int(v * 0.16) for v in pc)
            for r in range(H):
                for c in range(b.w):
                    cell = b.grid[r][c]
                    if r in b.clearing:
                        rgb = (255, 255, 255) if int(b.clear_t * 20) % 2 == 0 else (90, 90, 90)
                    elif cell is None:
                        rgb = tint
                    elif b.out:
                        rgb = tuple(v // 5 for v in cell)    # ausgeschieden: Stapel gedimmt
                    else:
                        rgb = cell
                    canvas.set(*self._world(seat, c, r), rgb)
            if b.piece is not None and not b.out:
                color = PIECES[b.piece][1]
                gy = b.ghost_y()
                if gy != b.y:
                    for c, r in b.cells(y=gy):
                        canvas.set(*self._world(seat, c, r), tuple(v // 4 for v in color))
                for c, r in b.cells():
                    canvas.set(*self._world(seat, c, r), color)
            if b.out:
                canvas.lamp(b.slot.number, (0, 0, 0))
            elif b.flash > 0:
                canvas.lamp(b.slot.number, (255, 255, 255) if int(b.flash * 10) % 2 == 0 else pc)
        if len(self.by_seat) == 2 and self.ctx.margin:   # Zeile zwischen den Brettern wie ungenutzter Rand
            canvas.rect(0, DIVIDER_Y, canvas.width, 1, (self.ctx.margin,) * 3)

    # --- Sichten -----------------------------------------------------------------------------
    @property
    def time_left(self) -> float:
        return max(0.0, self.duration - self.time)

    def player_view(self, pid: str) -> dict:
        b = self.boards[pid]
        nxt = self._piece_at(b.seq)
        others = [o for o in self.boards.values() if o is not b]
        return {"score": b.score, "lines": b.lines, "time_left": int(self.time_left + 0.999),
                "next": [list(c) for c in SHAPES[nxt][0]], "next_color": "#%02x%02x%02x" % PIECES[nxt][1],
                "opponent": {"name": others[0].slot.name, "score": others[0].score} if others else None,
                "best": self.best if not others else None, "out": b.out}

    def status_view(self) -> StatusContent:
        bar = self.time_left / self.duration
        if len(self.boards) == 1:
            b = next(iter(self.boards.values()))
            scores = solo_scores(b.slot.number, b.score, self.best)
        else:
            scores = status_scores({b.slot.number: b.score for b in self.boards.values()})
        return StatusContent(kind="scores", scores=scores, bar=bar)

    def spectator_view(self) -> dict:
        return {"scores": {b.slot.number: b.score for b in self.boards.values()},
                "names": {b.slot.number: b.slot.name for b in self.boards.values()},
                "time_left": int(self.time_left + 0.999)}
