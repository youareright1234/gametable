"""Reaktion: Wer drückt zuerst, wenn der Tisch aufleuchtet? (ARCHITECTURE.md 3.1d)

Eine Runde: Die Matrix wartet ruhig (zufällig 2–6 s), dann leuchtet sie weiß auf. Wer als Erster
drückt, bekommt einen Punkt. Wer zu früh drückt, verliert einen Punkt und setzt die Runde aus.
Nach allen Runden gewinnen die meisten Punkte.

Fairness: Gezählt wird nicht die Reihenfolge der Ankunft. Reaktionszeit = Ankunft am Server (genau,
nicht auf den Tick gerundet) − Aufleuchten − halbe Ping-Zeit des Handys. Nach dem ersten Druck wartet
das Spiel COLLECT_S, ob ein langsameres Handy noch eine bessere Zeit bringt.

Das Handy zeigt das Aufleuchten bewusst nicht an: Geschaut wird auf den Tisch. Danach färbt sich das
Viereck in der Mitte in der Farbe des Schnellsten und breitet sich über den Tisch aus.
Eingabe: {"press": 1, "rtt": ms}.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from gametable.display.canvas import Canvas
from gametable.games.api import GameModule, GameResult, PlayerSlot, StatusContent, status_scores

WAIT_MIN, WAIT_MAX = 2.0, 6.0             # s bis zum Aufleuchten
GO_TIMEOUT = 3.0                          # s: drückt niemand, zählt die Runde nicht
COLLECT_S = 0.15                          # s nach dem ersten Druck: andere Handys abwarten
RESULT_S = 2.0                            # s Rundenergebnis
EARLY_FLASH = 0.6                         # s rotes Spielerfeld bei Fehlstart
EXPAND_S = 0.5                            # s: Viereck breitet sich in Siegerfarbe über den Tisch aus
SQUARE = (4, 3)                           # Größe des Vierecks in der Tischmitte (Matrix hat 11 Zeilen)
MAX_RTT_MS = 300.0                        # höhere Ping-Werte zählen nicht (Ausreißer)
GO_RGB = (255, 255, 255)
EARLY_RGB = (255, 0, 0)
IDLE_RGB = (0, 40, 90)


class ReactionSettings(BaseModel):
    rounds: Literal[5, 10, 15] = Field(10, title="Runden")


class Reaction(GameModule):
    def __init__(self, ctx, players: list[PlayerSlot], settings: ReactionSettings | None) -> None:
        super().__init__(ctx, players, settings or ReactionSettings())
        self.rounds = self.settings.rounds   # type: ignore[union-attr]
        self.slots = {p.pid: p for p in players}
        self.points = {p.pid: 0 for p in players}
        self.best_ms: dict[str, float] = {}
        self.round = 0
        self.phase: Literal["intro", "wait", "go", "result"] = "intro"
        self.timer = 0.0
        self.go_t = 0.0
        self.presses: dict[str, float] = {}   # pid → Reaktionszeit in ms
        self.collect: float | None = None
        self.locked: set[str] = set()         # Fehlstart: diese Runde gesperrt
        self.flash: dict[int, float] = {}     # Spielernummer → Restzeit des roten Spielerfelds
        self.winner: str | None = None
        self.ended: GameResult | None = None

    # --- Ablauf --------------------------------------------------------------------------
    def start(self) -> None:
        self._new_round()

    def _new_round(self) -> None:
        self.round += 1
        self.phase = "wait"
        self.timer = self.ctx.rng.uniform(WAIT_MIN, WAIT_MAX)
        self.presses, self.locked, self.collect, self.winner = {}, set(), None, None

    def update(self, dt: float) -> None:
        if self.ended is not None:
            return
        self.flash = {s: left - dt for s, left in self.flash.items() if left > dt}
        self.timer -= dt
        if self.phase == "wait":
            if self.timer <= 0:
                self.phase = "go"
                self.go_t = self.ctx.now
                self.timer = GO_TIMEOUT
        elif self.phase == "go":
            if self.collect is not None:
                self.collect -= dt
            if (self.collect is not None and self.collect <= 0) or self.timer <= 0:
                self._decide()
        elif self.phase == "result" and self.timer <= 0:
            if self.round >= self.rounds:
                self._finish()
            else:
                self._new_round()

    def _decide(self) -> None:
        self.phase = "result"
        self.timer = RESULT_S
        if not self.presses:
            return                            # niemand gedrückt oder alle gesperrt: Runde zählt nicht
        self.winner = min(self.presses, key=lambda pid: self.presses[pid])
        self.points[self.winner] += 1
        for pid, ms in self.presses.items():
            self.best_ms[pid] = min(ms, self.best_ms.get(pid, ms))
        self.ctx.sound("point")
        self.ctx.vibrate(self.winner, [60, 40, 60])

    def _finish(self) -> None:
        ranked = sorted(self.slots, key=lambda pid: (-self.points[pid], self.best_ms.get(pid, 1e9)))
        top = self.points[ranked[0]]
        winners = [pid for pid in ranked if self.points[pid] == top]
        names = " und ".join(self.slots[pid].name for pid in winners)
        text = f"{names} gewinnt mit {top} Punkten" if len(winners) == 1 else f"Unentschieden: {names} mit {top} Punkten"
        best = min(self.best_ms.values(), default=None)
        if best is not None:
            text += f", Bestzeit {round(best)} ms"
        self.ended = GameResult(winners, text, dict(self.points), ranked)

    def result(self) -> GameResult | None:
        return self.ended

    # --- Eingaben ------------------------------------------------------------------------------
    def on_input(self, pid: str, data: dict) -> None:
        if pid not in self.slots or not data.get("press") or pid in self.locked:
            return
        if self.phase == "wait":
            self.locked.add(pid)
            self.points[pid] -= 1
            self.flash[self.slots[pid].number] = EARLY_FLASH
            self.ctx.sound("early")
            self.ctx.vibrate(pid, [250])
            if len(self.locked) == len(self.slots):   # alle zu früh: nächste Runde
                self._decide()
        elif self.phase == "go" and pid not in self.presses:
            try:
                rtt = max(0.0, min(MAX_RTT_MS, float(data.get("rtt") or 0)))
            except (TypeError, ValueError):
                rtt = 0.0
            ms = (self.ctx.now - self.ctx.input_age - self.go_t) * 1000 - rtt / 2
            self.presses[pid] = max(1.0, ms)
            if self.collect is None:
                self.collect = COLLECT_S

    # --- Darstellung ---------------------------------------------------------------------------
    def render(self, canvas: Canvas) -> None:
        for pid, p in self.slots.items():
            if pid in self.locked:
                canvas.lamp(p.number, (0, 0, 0))
        if self.phase == "go":
            canvas.clear(GO_RGB)
            for pid, p in self.slots.items():
                canvas.lamp(p.number, (0, 0, 0) if pid in self.locked else GO_RGB)
        elif self.phase == "result" and self.winner is not None:
            p = self.slots[self.winner]
            since = RESULT_S - self.timer
            self._square(canvas, p.color, min(1.0, since / EXPAND_S))
            if since > EXPAND_S:                  # Tisch ist voll: langsam ausklingen
                level = max(0.15, self.timer / (RESULT_S - EXPAND_S))
                canvas.clear(tuple(int(v * level) for v in p.color))
            for q in self.slots.values():
                canvas.lamp(q.number, q.color if q is p else (0, 0, 0))
        elif self.phase == "wait":                # ruhiges Viereck in der Mitte: es geht gleich los
            pulse = 0.6 + 0.4 * abs((self.ctx.now % 2.0) - 1.0)
            self._square(canvas, tuple(int(v * pulse) for v in IDLE_RGB), 0.0)
        for number in self.flash:
            canvas.lamp(number, EARLY_RGB)

    @staticmethod
    def _square(canvas: Canvas, rgb: tuple[int, int, int], grow: float) -> None:
        """Viereck in der Tischmitte; grow 0…1 wächst es bis über den ganzen Tisch."""
        sw, sh = SQUARE
        w = round(sw + (canvas.width - sw) * grow)
        h = round(sh + (canvas.height - sh) * grow)
        canvas.rect((canvas.width - w) // 2, (canvas.height - h) // 2, w, h, rgb)

    # --- Sichten -------------------------------------------------------------------------------
    def player_view(self, pid: str) -> dict:
        # „go“ wird absichtlich wie „wait“ gemeldet: Das Handy darf nicht vorsagen
        done = self.phase == "result"
        ms = self.presses.get(pid) if done else None
        return {"phase": "result" if done else "wait", "points": self.points[pid], "round": self.round,
                "rounds": self.rounds, "locked": pid in self.locked, "ms": round(ms) if ms else None,
                "best": round(self.best_ms[pid]) if pid in self.best_ms else None,
                "won": done and self.winner == pid,
                "winner": self.slots[self.winner].name if done and self.winner else None,
                "table": [{"name": p.name, "points": self.points[q], "color": "#%02x%02x%02x" % p.color,
                           "me": q == pid} for q, p in sorted(self.slots.items(), key=lambda kv: -self.points[kv[0]])]}

    def status_view(self) -> StatusContent:
        scores = status_scores({p.number: self.points[pid] for pid, p in self.slots.items()})
        return StatusContent(kind="scores", scores=scores, bar=1 - self.round / self.rounds)

    def spectator_view(self) -> dict:
        return {"scores": {p.number: self.points[pid] for pid, p in self.slots.items()},
                "names": {p.number: p.name for p in self.slots.values()}}
