"""Pixelangriff: Gegnerwellen abschießen, nacheinander, die meisten Punkte gewinnen (ARCHITECTURE.md 3.1g).

Spielfeld wie bei LEDtris allein und Turmbau: 11 breit, 14 hoch, gespielt wird von der Westkante aus
(Spalte c = Welt y, Zeile r = 0 fern an der Ostkante, r = 13 an der Westkante). Das Schiff steht unten
(Zeilen 12–13, drei Pixel breit mit Spitze), die Gegner (je ein Pixel) ziehen oben gemeinsam hin und her
und rücken am Rand eine Zeile vor. Das Schiff schießt von selbst, sobald kein eigener Schuss unterwegs ist;
gesteuert wird nur links/rechts. Eingabe: {"axis": -1 | 0 | 1} (aus Sicht der Westkante).
Dauerfeuer kann jeder Spieler am Handy abschalten ({"autofire": false}), dann schießt {"fire": 1}.
Das Schiff fährt bis ganz an den Rand (der äußere Flügel ragt dann hinaus), damit es jede Spalte trifft.

Ablauf je Spieler: Startbild (Spielernummer, Rand läuft ab) → Wellen bis zum letzten Leben oder bis ein
Gegner die Höhe des Schiffs erreicht → Game-Over-Bild mit den Punkten. Dann ist der Nächste dran.
Am Ende gewinnt die höchste Punktzahl. Allein zählt die Punktzahl als Rekord.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from gametable.display.canvas import RGB, Canvas
from gametable.display.countdown import ring_cells
from gametable.display.status.fonts import FONT_3X5, text_columns
from gametable.games.api import GameModule, GameResult, PlayerSlot, StatusContent, solo_scores, status_scores

W, H = 11, 14
SHIP_ROW = 13                             # Unterkante des Schiffs; die Spitze steht eine Zeile darüber
LIVES = 3
SHIP_SPEED = 9.0                          # Felder pro Sekunde
SHOT_SPEED = 16.0                         # eigener Schuss, Zeilen pro Sekunde
BOMB_SPEED = 7.0                          # gegnerischer Schuss
STEP_S = {"ruhig": 0.75, "normal": 0.6, "flott": 0.48}   # s je Schritt der Gegner in Welle 1
WAVE_SPEEDUP = 0.88                       # Schrittzeit × 0,88 je Welle
MIN_STEP_S = 0.12
BOMB_RATE = {"ruhig": 0.5, "normal": 0.7, "flott": 0.9}  # gegnerische Schüsse je s in Welle 1
MAX_BOMB_RATE = 3.0
PER_ROW = 4                               # Gegner je Reihe (mit je einer Spalte Abstand)
MAX_ENEMIES = 16
INVULNERABLE_S = 2.0
READY_S = 2.5                             # Startbild je Spieler
WAVE_PAUSE_S = 1.5                        # zwischen zwei Wellen
OVER_S = 3.0                              # Game-Over-Bild
EXPLODE_S = 0.8                           # davon: Schiff blitzt

ENEMY_RGB: RGB = (150, 40, 255)           # violett, in keiner Spielerfarbe
SHOT_RGB: RGB = (255, 255, 255)
BOMB_RGB: RGB = (255, 70, 0)
WHITE: RGB = (255, 255, 255)


class PixelangriffSettings(BaseModel):
    tempo: Literal["ruhig", "normal", "flott"] = Field("normal", title="Tempo")


@dataclass
class Turn:
    """Zustand des Spielers, der gerade dran ist."""
    pid: str
    ship: float = (W - 1) / 2
    axis: int = 0
    lives: int = LIVES
    wave: int = 0
    enemies: set[tuple[int, int]] = field(default_factory=set)
    wave_size: int = 0
    dx: int = 1
    step_t: float = 0.0
    shot: tuple[int, float] | None = None           # (Spalte, Zeile)
    bombs: list[list[float]] = field(default_factory=list)   # [Spalte, Zeile]
    invulnerable: float = 0.0
    play_t: float = 0.0                             # Spielzeit dieses Spielers (mehr Schüsse mit der Zeit)


def world(c: int, r: int) -> tuple[int, int]:
    return H - 1 - r, c


def ship_cells(x: int) -> list[tuple[int, int]]:
    return [(x - 1, SHIP_ROW), (x, SHIP_ROW), (x + 1, SHIP_ROW), (x, SHIP_ROW - 1)]


def text_cells(text: str, r0: int) -> list[tuple[int, int]]:
    """Text in Feld-Koordinaten, waagerecht zentriert (aus Sicht der Westkante lesbar)."""
    cols = text_columns(text, FONT_3X5)
    c0 = (W - len(cols)) // 2
    return [(c0 + gx, r0 + gy) for gx, col in enumerate(cols) for gy in range(5) if col >> gy & 1]


def dim(rgb: RGB, f: float) -> RGB:
    return tuple(int(v * f) for v in rgb)   # type: ignore[return-value]


class Pixelangriff(GameModule):
    def __init__(self, ctx, players: list[PlayerSlot], settings: PixelangriffSettings | None) -> None:
        super().__init__(ctx, players, settings or PixelangriffSettings())
        self.tempo = self.settings.tempo   # type: ignore[union-attr]
        self.slots = {p.pid: p for p in players}
        self.order = [p.pid for p in players]
        self.scores = {p.pid: 0 for p in players}
        self.done: list[str] = []
        self.index = 0
        self.turn = Turn(self.order[0])
        self.phase: Literal["ready", "play", "wave", "over"] = "ready"
        self.timer = READY_S
        self.autofire = {p.pid: True for p in players}   # am Handy abschaltbar
        self.flash = 0.0                  # Feld leuchtet kurz bei einem Treffer aufs Schiff
        self.tainted = False              # allein: Spieler war weg, die KI hat übernommen → kein Rekord
        self.ended: GameResult | None = None

    # --- Zustand -----------------------------------------------------------------------------
    @property
    def active(self) -> str:
        return self.turn.pid

    @property
    def ship_x(self) -> int:
        return round(self.turn.ship)

    @property
    def step_s(self) -> float:
        t = self.turn
        base = max(MIN_STEP_S, STEP_S[self.tempo] * WAVE_SPEEDUP ** (t.wave - 1))
        # je weniger Gegner übrig sind, desto schneller werden sie
        left = len(t.enemies) / t.wave_size if t.wave_size else 1.0
        return max(MIN_STEP_S, base * (0.6 + 0.4 * left))

    @property
    def bomb_rate(self) -> float:
        t = self.turn
        rate = BOMB_RATE[self.tempo] * (1 + 0.2 * (t.wave - 1)) * (1 + t.play_t / 120)
        return min(MAX_BOMB_RATE, rate)

    @property
    def max_bombs(self) -> int:
        return min(4, 1 + self.turn.wave // 2)

    # --- Ablauf ------------------------------------------------------------------------------
    def start(self) -> None:
        self._begin_turn(0)

    def _begin_turn(self, index: int) -> None:
        self.index = index
        self.turn = Turn(self.order[index])
        self.phase, self.timer = "ready", READY_S
        self.ctx.vibrate(self.active, [40, 60, 40])

    def _new_wave(self) -> None:
        t = self.turn
        t.wave += 1
        n = min(MAX_ENEMIES, 3 + t.wave)
        t.enemies = set()
        rows = (n + PER_ROW - 1) // PER_ROW
        for row in range(rows):
            k = min(PER_ROW, n - row * PER_ROW)
            c0 = (W - (2 * k - 1)) // 2
            for i in range(k):
                t.enemies.add((c0 + 2 * i, 1 + 2 * row))
        t.wave_size = n
        t.dx = 1 if t.wave % 2 else -1
        t.step_t = self.step_s
        t.shot, t.bombs = None, []
        self.phase = "play"

    def update(self, dt: float) -> None:
        if self.ended is not None:
            return
        self.flash = max(0.0, self.flash - dt)
        if self.phase == "ready":
            self.timer -= dt
            if self.timer <= 0:
                self._new_wave()
        elif self.phase == "wave":
            self._move_ship(dt)
            self.timer -= dt
            if self.timer <= 0:
                self._new_wave()
        elif self.phase == "over":
            self.timer -= dt
            if self.timer <= 0:
                self._next_player()
        elif self.phase == "play":
            self._play(dt)

    def _move_ship(self, dt: float) -> None:
        t = self.turn
        t.ship = max(0.0, min(W - 1.0, t.ship + t.axis * SHIP_SPEED * dt))

    def _play(self, dt: float) -> None:
        t = self.turn
        t.play_t += dt
        t.invulnerable = max(0.0, t.invulnerable - dt)
        self._move_ship(dt)
        if t.shot is None and self.autofire[t.pid]:   # Dauerfeuer: höchstens ein Schuss unterwegs
            self._fire()
        if t.shot is not None:
            self._move_shot(dt)
        if self.phase != "play":
            return
        self._move_bombs(dt)
        if self.phase != "play":
            return
        t.step_t -= dt
        if t.step_t <= 0:
            t.step_t += self.step_s
            self._step_enemies()
            if self.phase != "play":
                return
        if (t.enemies and len(t.bombs) < self.max_bombs
                and self.ctx.rng.random() < self.bomb_rate * dt):
            self._drop_bomb()

    def _fire(self) -> None:
        t = self.turn
        if t.shot is None:                            # höchstens ein eigener Schuss unterwegs
            t.shot = (self.ship_x, float(SHIP_ROW - 2))

    def _move_shot(self, dt: float) -> None:
        t = self.turn
        assert t.shot is not None
        c, r = t.shot
        r2 = r - SHOT_SPEED * dt
        # Zeile für Zeile prüfen, damit der Schuss nichts überspringt
        for row in range(int(r), max(int(r2), 0) - 1, -1):
            if (c, row) in t.enemies:
                t.enemies.discard((c, row))
                t.shot = None
                self._enemy_hit()
                return
            for b in t.bombs:
                if int(b[0]) == c and int(b[1]) in (row, row - 1):   # Schüsse treffen sich
                    t.bombs.remove(b)
                    t.shot = None
                    return
        t.shot = None if r2 < 0 else (c, r2)

    def _enemy_hit(self) -> None:
        t = self.turn
        self.scores[t.pid] += 1
        self.ctx.sound("boom")
        if not t.enemies:
            self.scores[t.pid] += t.wave             # Bonus: Nummer der geschafften Welle
            self.ctx.sound("wave")
            t.bombs = []
            self.phase, self.timer = "wave", WAVE_PAUSE_S

    def _move_bombs(self, dt: float) -> None:
        t = self.turn
        ship = set(ship_cells(self.ship_x))
        keep = []
        for b in t.bombs:
            b[1] += BOMB_SPEED * dt
            if (int(b[0]), int(b[1])) in ship and t.invulnerable <= 0:
                self._ship_hit()
                if self.phase != "play":
                    return
                continue
            if b[1] < H:
                keep.append(b)
        t.bombs = keep

    def _ship_hit(self) -> None:
        t = self.turn
        t.lives -= 1
        t.invulnerable = INVULNERABLE_S
        self.flash = 0.25
        self.ctx.vibrate(t.pid, [200])
        if t.lives <= 0:
            self._game_over()
        else:
            self.ctx.sound("hit")

    def _step_enemies(self) -> None:
        t = self.turn
        if not t.enemies:
            return
        cols = [c for c, _ in t.enemies]
        if (t.dx > 0 and max(cols) >= W - 1) or (t.dx < 0 and min(cols) <= 0):
            t.enemies = {(c, r + 1) for c, r in t.enemies}   # am Rand: eine Zeile vor, dann umkehren
            t.dx = -t.dx
        else:
            t.enemies = {(c + t.dx, r) for c, r in t.enemies}
        if t.shot is not None and (t.shot[0], int(t.shot[1])) in t.enemies:   # in den Schuss gelaufen
            t.enemies.discard((t.shot[0], int(t.shot[1])))
            t.shot = None
            self._enemy_hit()
            if self.phase != "play":
                return
        ship = set(ship_cells(self.ship_x))
        if any(r >= SHIP_ROW - 1 for _, r in t.enemies) or t.enemies & ship:
            t.lives = 0                                    # Gegner sind unten angekommen
            self.flash = 0.25
            self.ctx.vibrate(t.pid, [400])
            self._game_over()

    def _drop_bomb(self) -> None:
        t = self.turn
        cols = sorted({c for c, _ in t.enemies})
        c = self.ctx.rng.choice(cols)
        r = max(rr for cc, rr in t.enemies if cc == c)   # der unterste Gegner dieser Spalte schießt
        t.bombs.append([float(c), float(r + 1)])

    def _game_over(self) -> None:
        self.turn.shot, self.turn.bombs = None, []
        self.phase, self.timer = "over", OVER_S
        self.ctx.sound("over", where="both")

    def _next_player(self) -> None:
        self.done.append(self.active)
        if self.index + 1 < len(self.order):
            self._begin_turn(self.index + 1)
        else:
            self._finish()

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
        ranking = sorted(self.order, key=lambda q: -self.scores[q])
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
        if "autofire" in data and pid in self.autofire:   # Einstellung geht auch, wenn man nicht dran ist
            self.autofire[pid] = bool(data["autofire"])
        if pid != self.active:
            return
        if data.get("fire") and self.phase == "play":
            self._fire()
        if "axis" in data:
            try:
                axis = int(data["axis"])
            except (TypeError, ValueError):
                return
            self.turn.axis = max(-1, min(1, axis))

    def on_player_disconnected(self, pid: str) -> None:
        if len(self.order) == 1:
            self.tainted = True

    # --- Darstellung ---------------------------------------------------------------------------
    def _set(self, canvas: Canvas, c: int, r: int, rgb: RGB) -> None:
        if 0 <= c < W and 0 <= r < H:
            canvas.set(*world(c, r), rgb)

    def render(self, canvas: Canvas) -> None:
        t, p = self.turn, self.slots[self.active]
        now = self.ctx.now
        if self.phase == "ready":
            self._render_ready(canvas, p)
        elif self.phase == "over":
            self._render_over(canvas, p)
        else:
            if self.flash > 0:
                canvas.clear(dim(BOMB_RGB, 0.25))
            for c, r in t.enemies:
                self._set(canvas, c, r, ENEMY_RGB)
            if t.shot is not None:
                self._set(canvas, t.shot[0], int(t.shot[1]), SHOT_RGB)
            for b in t.bombs:
                self._set(canvas, int(b[0]), int(b[1]), BOMB_RGB)
            if t.invulnerable <= 0 or int(now * 8) % 2 == 0:
                for c, r in ship_cells(self.ship_x):
                    self._set(canvas, c, r, p.color)
            if self.phase == "wave":                     # Nummer der nächsten Welle
                for c, r in text_cells(str(t.wave + 1), 3):
                    self._set(canvas, c, r, WHITE)
            for i in range(t.lives):                     # Leben als Punkte in der hintersten Ecke
                self._set(canvas, W - 1 - 2 * i, 0, dim(p.color, 0.35))
        blink = int(now * 4) % 2 == 0
        for pid, s in self.slots.items():
            if pid == self.active and self.ended is None:
                canvas.lamp(s.number, s.color if blink else dim(s.color, 0.25))
            else:
                canvas.lamp(s.number, dim(s.color, 0.25))

    def _render_ready(self, canvas: Canvas, p: PlayerSlot) -> None:
        """Startbild: Spielernummer in der eigenen Farbe, Schiff unten, Rand läuft ab wie beim Countdown."""
        frac = 1 - max(0.0, self.timer) / READY_S
        ring = ring_cells(canvas.width, canvas.height)
        for x, y, _ in ring[int(len(ring) * frac):]:
            canvas.set(x, y, p.color)
        for c, r in text_cells(str(p.number), 4):
            self._set(canvas, c, r, p.color)
        for c, r in ship_cells(round((W - 1) / 2)):
            self._set(canvas, c, r - 1, p.color)

    def _render_over(self, canvas: Canvas, p: PlayerSlot) -> None:
        """Game Over: Schiff blitzt, dann gedimmtes Feld, Rahmen blinkt, Punktzahl in der Mitte."""
        t = self.turn
        shown = OVER_S - self.timer
        for c, r in t.enemies:
            self._set(canvas, c, r, dim(ENEMY_RGB, 0.3))
        if shown < EXPLODE_S:
            rgb = WHITE if int(shown * 10) % 2 == 0 else BOMB_RGB
            for c, r in ship_cells(self.ship_x):
                self._set(canvas, c, r, rgb)
            return
        if int(shown * 3) % 2 == 0:
            canvas.rect(0, 0, canvas.width, canvas.height, p.color, fill=False)
        for c, r in text_cells(str(self.scores[t.pid]), 5):
            self._set(canvas, c, r, p.color)

    # --- Sichten -------------------------------------------------------------------------------
    def player_view(self, pid: str) -> dict:
        solo = len(self.order) == 1
        mine = pid == self.active and self.ended is None
        return {"score": self.scores[pid], "lives": self.turn.lives if mine else None,
                "wave": max(1, self.turn.wave) if mine else None, "my_turn": mine,
                "phase": self.phase, "active": self.slots[self.active].name, "autofire": self.autofire[pid],
                "played": pid in self.done, "best": self.ctx.records.get("") if solo else None, "solo": solo,
                "table": [{"name": p.name, "points": self.scores[q], "color": "#%02x%02x%02x" % p.color,
                           "me": q == pid, "active": q == self.active and self.ended is None,
                           "played": q in self.done}
                          for q, p in sorted(self.slots.items(), key=lambda kv: -self.scores[kv[0]])]}

    def status_view(self) -> StatusContent:
        if len(self.order) == 1:
            p = self.slots[self.order[0]]
            return StatusContent(kind="scores", scores=solo_scores(p.number, self.scores[p.pid], self.ctx.records.get("")))
        return StatusContent(kind="scores", scores=status_scores({p.number: self.scores[pid] for pid, p in self.slots.items()}))

    def spectator_view(self) -> dict:
        return {"scores": {p.number: self.scores[pid] for pid, p in self.slots.items()},
                "names": {p.number: p.name for p in self.slots.values()}}
