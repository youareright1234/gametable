"""Turmbau: Reihum einen Turm bauen, ein Druck lässt den schwingenden Stein fallen (ARCHITECTURE.md 3.1f).

Spielfeld wie bei LEDtris allein: 11 breit, 14 hoch, der Turm wächst von der Westkante nach Osten
(Spalte c = Welt y, Zeile r = 0 fern an der Ostkante, r = 13 an der Westkante). Der Stein schwingt in
Zeile 0 hin und her, mit jedem Stein schneller. Was über den Turm hinausragt, fällt ab, der Turm wird
schmaler. Liegt ein Stein ganz daneben, scheidet der Spieler aus und der Turm beginnt neu; der Letzte
gewinnt. Allein ist dann Schluss, gewertet wird die Punktzahl als Rekord.
Punkte: 1 je Stein, PERFECT_BONUS extra für einen exakten Treffer. Breiter wird der Turm nie.

Runden (B7, 2026-11-15): Mit mehreren Spielern 1, 3 oder 5 Runden. Eine Runde endet, wenn nur noch einer
übrig ist; danach bauen alle wieder mit, und der nächste in der Reihe beginnt. Bei 1 Runde gewinnt wie bisher,
wer zuletzt übrig ist. Bei mehr Runden werden die Punkte addiert, die höchste Summe gewinnt. Allein gibt es
immer nur einen Durchgang (Rekord).

Ab der Mitte des Feldes rutscht der Turm mit jedem Stein eine Zeile nach unten weg.

Fairness: Der Stein landet dort, wo er beim Druck war: Position zurückgerechnet um die Zeit seit Ankunft
(ctx.input_age) und die halbe Ping-Zeit des Handys. Eingabe: {"press": 1, "rtt": ms}.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from gametable.display.canvas import RGB, Canvas
from gametable.display.countdown import digit_cells
from gametable.games.api import GameModule, GameResult, PlayerSlot, StatusContent, solo_scores, status_scores

W, H = 11, 14
START_W = 4                               # Breite von Sockel und erstem Stein
VISIBLE = 7                               # so viele Stockwerke bleiben sichtbar (bis zur Feldmitte)
TEMPO = {"ruhig": 3.0, "normal": 4.0, "flott": 5.0}   # Felder pro Sekunde beim ersten Stein
SPEEDUP = 0.35                            # Felder/s mehr je Stein
MAX_SPEED = 12.0
FALL_RPS = 35.0                           # Zeilen pro Sekunde beim Fallen
PERFECT_BONUS = 2
TURN_S = 15.0                             # s: Wer nicht drückt, dessen Stein fällt von selbst
MISS_S = 1.5                              # s nach einem Fehlwurf, bis es weitergeht
ROUND_PAUSE = 3.0                         # s zwischen zwei Runden (Nummer der nächsten Runde auf dem Tisch)
PERFECT_FLASH = 0.3
MAX_REWIND_S = 0.2                        # höchstens so weit wird zurückgerechnet
MAX_RTT_MS = 300.0
BASE_RGB: RGB = (90, 90, 90)


class TurmbauSettings(BaseModel):
    rounds: Literal[1, 3, 5] = Field(3, title="Runden")
    tempo: Literal["ruhig", "normal", "flott"] = Field("normal", title="Tempo")


@dataclass
class Floor:
    left: int
    width: int
    color: RGB


@dataclass
class Debris:
    """Abgebrochene Felder, die nach unten aus dem Bild fallen."""
    cells: list[int]                      # Spalten
    r: float
    color: RGB


def world(c: int, r: int) -> tuple[int, int]:
    return H - 1 - r, c


class Turmbau(GameModule):
    def __init__(self, ctx, players: list[PlayerSlot], settings: TurmbauSettings | None) -> None:
        super().__init__(ctx, players, settings or TurmbauSettings())
        self.start_speed = TEMPO[self.settings.tempo]   # type: ignore[union-attr]
        self.rounds = self.settings.rounds if len(players) > 1 else 1   # type: ignore[union-attr]
        self.round = 1
        self.slots = {p.pid: p for p in players}
        self.order = [p.pid for p in players]
        self.alive = list(self.order)
        self.scores = {p.pid: 0 for p in players}
        self.out_order: list[str] = []
        self.turn = 0                     # Index in alive
        self.phase: Literal["intro", "swing", "fall", "miss", "pause"] = "intro"
        self.tower: list[Floor] = []
        self.placed = 0                   # Steine am aktuellen Turm (bestimmt das Tempo)
        self.dist = 0.0                   # zurückgelegter Schwingweg
        self.turn_t = 0.0
        self.left = 0                     # Spalte des fallenden Steins
        self.drop_r = 0.0
        self.timer = 0.0
        self.flash = 0.0
        self.debris: list[Debris] = []
        self.tainted = False              # allein: Spieler war weg, die KI hat weitergebaut → kein Rekord
        self.ended: GameResult | None = None

    # --- Zustand -----------------------------------------------------------------------------
    @property
    def active(self) -> str:
        return self.alive[self.turn % len(self.alive)]

    @property
    def top(self) -> Floor:
        return self.tower[-1]

    @property
    def stone_w(self) -> int:
        return self.top.width

    @property
    def speed(self) -> float:
        return min(MAX_SPEED, self.start_speed + SPEEDUP * self.placed)

    @property
    def offset(self) -> int:
        """Stockwerke, die unten aus dem Bild gerutscht sind."""
        return max(0, len(self.tower) - VISIBLE)

    def floor_row(self, floor: int) -> int:
        return H - 1 - (floor - self.offset)

    def pos_at(self, dist: float) -> int:
        """Linke Spalte des Steins nach dem Schwingweg `dist` (hin und her zwischen den Wänden)."""
        span = W - self.stone_w
        d = dist % (2 * span)
        return round(d if d <= span else 2 * span - d)

    @property
    def stone_left(self) -> int:
        return self.pos_at(self.dist)

    # --- Ablauf ------------------------------------------------------------------------------
    def start(self) -> None:
        self._new_tower()
        self._begin_turn()

    def _new_tower(self) -> None:
        self.tower = [Floor((W - START_W) // 2, START_W, BASE_RGB)]
        self.placed = 0

    def _begin_turn(self) -> None:
        self.phase = "swing"
        self.turn_t = TURN_S
        # abwechselnd von der einen oder anderen Seite beginnen
        self.dist = float((W - self.stone_w) if self.ctx.rng.random() < 0.5 else 0)
        self.ctx.vibrate(self.active, [40])

    def _drop(self, dist: float) -> None:
        self.left = self.pos_at(dist)
        self.drop_r = 0.0
        self.phase = "fall"

    def update(self, dt: float) -> None:
        if self.ended is not None:
            return
        self.flash = max(0.0, self.flash - dt)
        for d in self.debris:
            d.r += dt * FALL_RPS * 0.5
        self.debris = [d for d in self.debris if d.r < H]
        if self.phase == "swing":
            self.dist += dt * self.speed
            self.turn_t -= dt
            if self.turn_t <= 0:
                self._drop(self.dist)
        elif self.phase == "fall":
            self.drop_r += dt * FALL_RPS
            if self.drop_r >= self.floor_row(len(self.tower)):
                self._land()
        elif self.phase == "miss":
            self.timer -= dt
            if self.timer <= 0:
                self._after_miss()
        elif self.phase == "pause":
            self.timer -= dt
            if self.timer <= 0:
                self._next_round()

    def _land(self) -> None:
        pid, top, left, width = self.active, self.top, self.left, self.stone_w
        a, b = max(left, top.left), min(left + width, top.left + top.width)
        color = self.slots[pid].color
        if b <= a:                            # ganz daneben
            self.debris.append(Debris(list(range(left, left + width)), self.drop_r, color))
            self.ctx.sound("miss", where="both")
            self.ctx.vibrate(pid, [300])
            self.phase, self.timer = "miss", MISS_S
            return
        cut = [c for c in range(left, left + width) if not a <= c < b]
        if cut:
            self.debris.append(Debris(cut, self.drop_r, color))
        self.tower.append(Floor(a, b - a, color))
        self.placed += 1
        self.scores[pid] += 1
        if not cut:
            self.scores[pid] += PERFECT_BONUS
            self.flash = PERFECT_FLASH
            self.ctx.sound("perfect")
        else:
            self.ctx.sound("land")
        self.turn += 1
        self._begin_turn()

    def _after_miss(self) -> None:
        pid = self.active
        if len(self.alive) == 1 and len(self.order) == 1:
            self._finish()
            return
        self.out_order.append(pid)
        i = self.alive.index(pid)
        self.alive.remove(pid)
        self.turn = i
        if len(self.alive) == 1:
            if self.round < self.rounds:
                self.phase, self.timer = "pause", ROUND_PAUSE
            else:
                self._finish()
            return
        self._new_tower()
        self._begin_turn()

    def _next_round(self) -> None:
        """Alle bauen wieder mit; der Beginn wandert reihum."""
        self.round += 1
        self.alive = list(self.order)
        self.out_order = []
        self.turn = (self.round - 1) % len(self.order)
        self._new_tower()
        self._begin_turn()

    def _finish(self) -> None:
        if len(self.order) == 1:
            pid = self.order[0]
            score, best = self.scores[pid], self.ctx.records.get("")
            text = f"{score} Punkte"
            if not self.tainted and score > 0 and (best is None or score > best):
                text += " – neuer Rekord!"
            elif best is not None:
                text += f" (Rekord {best})"
            self.ended = GameResult([pid], text, dict(self.scores), [pid],
                                    highscore=None if self.tainted else score)
            return
        if self.rounds == 1:
            winner = self.alive[0]
            ranking = [winner, *self.out_order[::-1]]
            self.ended = GameResult([winner], f"{self.slots[winner].name} gewinnt", dict(self.scores), ranking)
            return
        # mehrere Runden: Punktsumme; bei Gleichstand vorn, wer in der letzten Runde länger dabei war
        last = [*self.alive, *self.out_order[::-1]]
        ranking = sorted(self.order, key=lambda q: (-self.scores[q], last.index(q)))
        best = self.scores[ranking[0]]
        winners = [q for q in ranking if self.scores[q] == best]
        names = " und ".join(self.slots[q].name for q in winners)
        text = (f"{names} gewinnt mit {best} Punkten" if len(winners) == 1
                else f"Unentschieden: {names} mit {best} Punkten")
        self.ended = GameResult(winners, text, dict(self.scores), ranking)

    def result(self) -> GameResult | None:
        return self.ended

    # --- Eingaben ------------------------------------------------------------------------------
    def on_input(self, pid: str, data: dict) -> None:
        if self.phase != "swing" or pid != self.active or not data.get("press"):
            return
        try:
            rtt = max(0.0, min(MAX_RTT_MS, float(data.get("rtt") or 0)))
        except (TypeError, ValueError):
            rtt = 0.0
        ago = min(MAX_REWIND_S, self.ctx.input_age + rtt / 2000)
        self._drop(max(0.0, self.dist - ago * self.speed))

    def on_player_disconnected(self, pid: str) -> None:
        if len(self.order) == 1:
            self.tainted = True

    # --- Darstellung ---------------------------------------------------------------------------
    def render(self, canvas: Canvas) -> None:
        pause = self.phase == "pause" and self.ended is None
        for i in range(self.offset, len(self.tower) if not pause else 0):
            f = self.tower[i]
            rgb = (255, 255, 255) if self.flash > 0 and i == len(self.tower) - 1 else f.color
            for c in range(f.left, f.left + f.width):
                canvas.set(*world(c, self.floor_row(i)), rgb)
        if pause:                                         # zwischen den Runden: Nummer der nächsten Runde
            for x, y in digit_cells(str(self.round + 1), "W", canvas.width, canvas.height):
                canvas.set(x, y, (255, 255, 255))
        elif self.tower and self.ended is None:
            color = self.slots[self.active].color
            if self.phase == "swing":
                left = self.stone_left
                for c in range(left, left + self.stone_w):
                    canvas.set(*world(c, 0), color)
            elif self.phase == "fall":
                for c in range(self.left, self.left + self.stone_w):
                    canvas.set(*world(c, int(self.drop_r)), color)
        for d in self.debris:
            for c in d.cells:
                canvas.set(*world(c, int(d.r)), tuple(v // 2 for v in d.color))
        blink = int(self.ctx.now * 4) % 2 == 0
        for pid, p in self.slots.items():
            if pause:
                canvas.lamp(p.number, tuple(v // 4 for v in p.color))
            elif pid not in self.alive:
                canvas.lamp(p.number, (0, 0, 0))
            elif self.alive and pid == self.active and self.ended is None:
                canvas.lamp(p.number, p.color if blink else tuple(v // 4 for v in p.color))
            else:
                canvas.lamp(p.number, tuple(v // 4 for v in p.color))

    # --- Sichten -------------------------------------------------------------------------------
    def player_view(self, pid: str) -> dict:
        solo = len(self.order) == 1
        return {"score": self.scores[pid], "height": max(0, len(self.tower) - 1),
                "my_turn": self.phase == "swing" and pid == self.active, "active": self.slots[self.active].name,
                "alive": pid in self.alive or self.phase == "pause", "round": self.round, "rounds": self.rounds,
                "pause": self.phase == "pause", "best": self.ctx.records.get("") if solo else None, "solo": solo,
                "table": [{"name": p.name, "points": self.scores[q], "color": "#%02x%02x%02x" % p.color,
                           "me": q == pid, "out": q not in self.alive}
                          for q, p in sorted(self.slots.items(), key=lambda kv: -self.scores[kv[0]])]}

    def status_view(self) -> StatusContent:
        if len(self.order) == 1:
            p = self.slots[self.order[0]]
            return StatusContent(kind="scores", scores=solo_scores(p.number, self.scores[p.pid], self.ctx.records.get("")))
        return StatusContent(kind="scores", scores=status_scores({p.number: self.scores[pid] for pid, p in self.slots.items()}))

    def spectator_view(self) -> dict:
        return {"scores": {p.number: self.scores[pid] for pid, p in self.slots.items()},
                "names": {p.number: p.name for p in self.slots.values()}}
