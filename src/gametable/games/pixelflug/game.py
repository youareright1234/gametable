"""Pixelflug: durch die Lücken fliegen, ein Druck hebt die eigene Figur an (ARCHITECTURE.md 3.1h, Idee S1).

Feld: die ganze Matrix, 14 breit × 11 hoch, gespielt von der Südkante. Aus Sicht der Spieler laufen die
Säulen von rechts (Ost, x = 13) nach links (West). Alle Figuren fliegen in derselben Spalte FIGURE_X und
erreichen jede Säule also gleichzeitig. Liegen zwei Figuren auf demselben Pixel, wechselt die Farbe im Takt.

Physik in Pixeln und Sekunden, unabhängig von der Bildrate: Schwerkraft zieht nach unten (Süden, +y),
ein Druck setzt die Geschwindigkeit auf −FLAP. Positionen sind Kommazahlen, gezeichnet wird abgerundet.
Kollision wird gegen das gezeichnete Bild geprüft: Säulenspalte == FIGURE_X und die Zeile der Figur liegt
nicht in der Lücke. Oberer und unterer Rand zählen ebenfalls als Absturz.

Bis zum ersten eigenen Druck (höchstens HOVER_S) schwebt jede Figur auf der Stelle.
Zu zweit: Jede durchflogene Säule gibt einen Punkt. Wer abstürzt, scheidet aus, der andere fliegt weiter;
das Spiel endet, wenn alle abgestürzt sind. Die höhere Punktzahl gewinnt. Allein: Rekord.
Mit 3–4 Spielern startet der Core ein Turnier (Manifest tournament=True).

Eingabe: {"flap": 1}.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from gametable.display.canvas import RGB, Canvas
from gametable.games.api import GameModule, GameResult, PlayerSlot, StatusContent, solo_scores, status_scores

# --- Alle Stellschrauben an einer Stelle ---------------------------------------------------------
W, H = 14, 11
FIGURE_X = 3                              # Spalte der Figuren (von West gezählt)
GRAVITY = 20.0                            # px/s² nach unten (weich: 2026-11-15 von 34 gesenkt)
FLAP = 8.2                                # px/s nach oben nach einem Druck (Sprunghöhe FLAP² / 2g ≈ 1,7 px)
MAX_FALL = 8.0                            # px/s, schneller fällt keine Figur
HOVER_S = 2.0                             # s: so lange schwebt eine Figur höchstens bis zum ersten Druck
TEMPO = {"ruhig": 3.0, "normal": 3.8, "flott": 4.6}   # Säulentempo in px/s zu Beginn
SPEEDUP = 0.03                            # px/s mehr je Sekunde Spielzeit
MAX_SPEED = 7.0
SPACING = 7                               # Spalten von Säule zu Säule
FIRST_X = 13.0 + 4                        # die erste Säule kommt nach gut einer Sekunde ins Bild
GAP_START, GAP = 5, 4                     # Lückenhöhe: die ersten GAP_EASY Säulen größer, dann GAP
GAP_EASY = 3
GAP_SHIFT = 3                             # höchstens so viele Zeilen wandert die Lücke von Säule zu Säule
CRASH_FADE = 0.8                          # s, bis eine abgestürzte Figur verschwunden ist
POINT_FLASH = 0.15

PILLAR_RGB: RGB = (70, 80, 90)
PILLAR_EDGE: RGB = (130, 145, 160)        # Lückenkante etwas heller, damit man sie gut sieht


class PixelflugSettings(BaseModel):
    tempo: Literal["ruhig", "normal", "flott"] = Field("normal", title="Tempo")


@dataclass
class Pillar:
    x: float
    top: int                              # erste Zeile der Lücke
    gap: int
    passed: bool = False

    @property
    def col(self) -> int:
        return int(self.x)

    def blocks(self, row: int) -> bool:
        return not self.top <= row < self.top + self.gap


@dataclass
class Figure:
    slot: PlayerSlot
    y: float = (H - 1) / 2
    vy: float = 0.0
    alive: bool = True
    started: bool = False                 # schon einmal gedrückt (oder Schwebezeit vorbei)
    out_t: float = 0.0
    score: int = 0
    flash: float = 0.0

    @property
    def row(self) -> int:
        return int(self.y) if self.y >= 0 else -1


class Pixelflug(GameModule):
    def __init__(self, ctx, players: list[PlayerSlot], settings: PixelflugSettings | None) -> None:
        super().__init__(ctx, players, settings or PixelflugSettings())
        self.start_speed = TEMPO[self.settings.tempo]   # type: ignore[union-attr]
        self.figures: dict[str, Figure] = {p.pid: Figure(p) for p in players}
        self.solo = len(players) == 1
        self.t = 0.0
        self.pillars: list[Pillar] = []
        self.made = 0                     # erzeugte Säulen (bestimmt die Lückenhöhe)
        self.out_order: list[str] = []
        self.tainted = False              # allein: zwischendurch hat die KI geflogen → kein Rekord
        self.ended: GameResult | None = None

    # --- Zustand ---------------------------------------------------------------------------------
    @property
    def speed(self) -> float:
        return min(MAX_SPEED, self.start_speed + SPEEDUP * self.t)

    def alive(self) -> list[Figure]:
        return [f for f in self.figures.values() if f.alive]

    def next_pillar(self) -> Pillar | None:
        """Die nächste Säule, die noch nicht hinter den Figuren liegt."""
        return next((p for p in self.pillars if p.col >= FIGURE_X), None)

    # --- Ablauf ----------------------------------------------------------------------------------
    def start(self) -> None:
        self._add_pillar(FIRST_X)

    def _add_pillar(self, x: float) -> None:
        gap = GAP_START if self.made < GAP_EASY else GAP
        lo, hi = 1, H - 1 - gap              # Lücke nie direkt am Rand
        if self.pillars:
            prev = self.pillars[-1].top
            lo, hi = max(lo, prev - GAP_SHIFT), min(hi, prev + GAP_SHIFT)
        top = self.ctx.rng.randint(lo, hi)
        self.pillars.append(Pillar(x, top, gap))
        self.made += 1

    def update(self, dt: float) -> None:
        if self.ended is not None:
            return
        self.t += dt
        for f in self.figures.values():
            f.flash = max(0.0, f.flash - dt)
            if not f.alive:
                f.out_t += dt
                continue
            if not f.started:
                if self.t < HOVER_S:
                    continue
                f.started = True
            f.vy = min(MAX_FALL, f.vy + GRAVITY * dt)
            f.y += f.vy * dt
        step = self.speed * dt
        for p in self.pillars:
            p.x -= step
        self.pillars = [p for p in self.pillars if p.x > -1]
        if not self.pillars or self.pillars[-1].x <= W - 1:   # letzte Säule ist im Bild: nächste rechts davon
            last = self.pillars[-1].x if self.pillars else W - 1.0
            self._add_pillar(last + SPACING)
        self._collide()
        if not self.alive():
            self._finish()

    def _collide(self) -> None:
        """Gegen das gezeichnete Bild: Spalte FIGURE_X, Zeile der Figur."""
        crashed: list[Figure] = []
        for f in self.alive():
            if f.y < 0 or f.y >= H:
                crashed.append(f)
                continue
            if any(p.col == FIGURE_X and p.blocks(f.row) for p in self.pillars):
                crashed.append(f)
        for f in crashed:
            f.alive = False
            f.out_t = 0.0
            f.y = min(max(f.y, 0.0), H - 0.01)
            self.out_order.append(f.slot.pid)
            self.ctx.vibrate(f.slot.pid, [300])
        if crashed:
            self.ctx.sound("crash", where="both")
        for p in self.pillars:                    # Säule ganz hinter den Figuren: Punkt für alle, die noch fliegen
            if not p.passed and p.col < FIGURE_X:
                p.passed = True
                for f in self.alive():
                    f.score += 1
                    f.flash = POINT_FLASH
                if self.alive():
                    self.ctx.sound("point")

    def _finish(self) -> None:
        if self.solo:
            f = next(iter(self.figures.values()))
            best = self.ctx.records.get("")
            text = f"{f.score} Säulen"
            if not self.tainted and f.score > 0 and (best is None or f.score > best):
                text += " – neuer Rekord!"
            elif best is not None:
                text += f" (Rekord {best})"
            self.ended = GameResult([f.slot.pid], text, {f.slot.pid: f.score}, [f.slot.pid],
                                    highscore=None if self.tainted else f.score)
            return
        # höchste Punktzahl vorn; bei Gleichstand, wer länger geflogen ist
        order = self.out_order[::-1]
        ranking = sorted(self.figures, key=lambda pid: (-self.figures[pid].score, order.index(pid)))
        best = self.figures[ranking[0]].score
        winners = [pid for pid in ranking if self.figures[pid].score == best]
        if len(winners) == 1:
            text = f"{self.figures[winners[0]].slot.name} gewinnt mit {best} Säulen"
        else:
            text = f"Unentschieden mit {best} Säulen"
        self.ended = GameResult(winners, text, {pid: f.score for pid, f in self.figures.items()}, ranking)

    def result(self) -> GameResult | None:
        return self.ended

    # --- Eingaben --------------------------------------------------------------------------------
    def on_input(self, pid: str, data: dict) -> None:
        f = self.figures.get(pid)
        if f is None or not f.alive or not data.get("flap"):
            return
        f.started = True
        f.vy = -FLAP
        self.ctx.sound("flap")

    def on_player_disconnected(self, pid: str) -> None:
        if self.solo:
            self.tainted = True

    # --- Darstellung -----------------------------------------------------------------------------
    def render(self, canvas: Canvas) -> None:
        for p in self.pillars:
            if not 0 <= p.col < W:
                continue
            for y in range(H):
                if p.blocks(y):
                    edge = y == p.top - 1 or y == p.top + p.gap
                    canvas.set(p.col, y, PILLAR_EDGE if edge else PILLAR_RGB)
        # Abgestürzte zuerst (verblassen), Fliegende darüber
        for f in sorted(self.figures.values(), key=lambda f: f.alive):
            c = f.slot.color
            if not f.alive:
                if f.out_t < CRASH_FADE and int(f.out_t * 10) % 2 == 0:
                    level = 0.6 * (1 - f.out_t / CRASH_FADE)
                    canvas.set(FIGURE_X, f.row, tuple(int(v * level) for v in c))
                continue
            canvas.set(FIGURE_X, f.row, (255, 255, 255) if f.flash > 0 else c)
        # Zwei Fliegende auf demselben Pixel: Farbe wechselt im Takt
        flying = self.alive()
        if len(flying) > 1:
            rows: dict[int, list[Figure]] = {}
            for f in flying:
                rows.setdefault(f.row, []).append(f)
            for row, group in rows.items():
                if len(group) > 1:
                    pick = group[int(self.ctx.now * 6) % len(group)]
                    canvas.set(FIGURE_X, row, pick.slot.color)
        for f in self.figures.values():
            canvas.lamp(f.slot.number, f.slot.color if f.alive else (0, 0, 0))

    # --- Sichten ---------------------------------------------------------------------------------
    def player_view(self, pid: str) -> dict:
        f = self.figures[pid]
        return {"score": f.score, "alive": f.alive, "started": f.started, "solo": self.solo,
                "best": self.ctx.records.get("") if self.solo else None,
                "table": [{"name": o.slot.name, "points": o.score, "color": "#%02x%02x%02x" % o.slot.color,
                           "me": o is f, "out": not o.alive}
                          for o in sorted(self.figures.values(), key=lambda o: -o.score)]}

    def status_view(self) -> StatusContent:
        if self.solo:
            f = next(iter(self.figures.values()))
            return StatusContent(kind="scores", scores=solo_scores(f.slot.number, f.score, self.ctx.records.get("")))
        return StatusContent(kind="scores", scores=status_scores({f.slot.number: f.score for f in self.figures.values()}))

    def spectator_view(self) -> dict:
        return {"scores": {f.slot.number: f.score for f in self.figures.values()},
                "names": {f.slot.number: f.slot.name for f in self.figures.values()}}
