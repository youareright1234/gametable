"""Snake: 2–4 Schlangen auf der ganzen Matrix, mit Futter, über mehrere Runden (ARCHITECTURE.md 3.1c).

Jede Schlange startet an ihrer Tischkante und fährt zur Mitte. Futter gibt einen Punkt und lässt sie um ein
Feld wachsen. Wer gegen den Rand, sich selbst oder eine andere Schlange fährt, verliert die Hälfte seiner
Punkte aus dieser Runde und startet nach RESPAWN_S neu an seiner Kante, mit Länge 3 – nur an einer Stelle mit
Abstand zu allen anderen Schlangen, und danach SHIELD_S lang blinkend und unverwundbar (B4). Eine Runde dauert die
eingestellte Zeit, niemand scheidet aus. Die Punkte aller Runden werden addiert; am Ende gewinnt die höchste
Summe (Entscheidungen 2026-11-11, ARCHITECTURE.md 3.1c).

Steuerung aus Sicht des eigenen Platzes: {"dir": "up"|"down"|"left"|"right"} – "up" = vom Spieler weg
(zur Tischmitte), "left" = auf dem Tisch nach links (Daumen-Joystick, Tastatur, KI). Umkehren wird ignoriert.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from gametable.core.seats import SEAT_GEOMETRY, local_to_world
from gametable.display.canvas import Canvas
from gametable.games.api import GameModule, GameResult, PlayerSlot, Seat, StatusContent, status_scores

Vec = tuple[int, int]
START_LEN = 3
FOOD_COUNT = 2                            # mindestens; mit mehr Spielern liegt je Spieler ein Futter aus
RESPAWN_S = 3.0                           # s nach dem Anstoßen bis zum Neustart an der eigenen Kante
SHIELD_S = 1.5                            # s nach dem Neustart: blinkt, stößt nirgends an, andere fahren hindurch
SAFE_HEAD = 4                             # Neustart: Mindestabstand (Felder, Manhattan) zu fremden Köpfen
SAFE_BODY = 2                             # … und zu fremden Gliedern
SAFE_AHEAD = 5                            # … und so viele Felder vor dem Kopf müssen frei sein
ROUND_PAUSE = 3.0                         # s zwischen zwei Runden (Stand ansehen, neue Runde ansagen)
SPEEDUP = 0.06                            # Felder/s mehr je Sekunde Rundenzeit
MAX_SPEED = 9.0
TEMPO = {"ruhig": 3.0, "normal": 4.0, "flott": 5.0}   # Felder pro Sekunde zu Rundenbeginn
CRASH_FADE = 0.8                          # s, bis eine angestoßene Schlange verschwunden ist
EAT_FLASH = 0.25
FOOD_RGB = (255, 255, 255)
MAX_QUEUE = 2                             # vorgemerkte Richtungswechsel (schnelles Doppeltippen)


class SnakeSettings(BaseModel):
    rounds: Literal[3, 5, 7] = Field(5, title="Runden")
    round_s: Literal[30, 60, 90] = Field(60, title="Sekunden je Runde")
    tempo: Literal["ruhig", "normal", "flott"] = Field("normal", title="Tempo")


def world_to_local(seat: Seat, d: Vec) -> str:
    return next(n for n in ("up", "down", "left", "right") if local_to_world(seat, n) == d)


@dataclass
class Snake:
    slot: PlayerSlot
    body: deque[Vec] = field(default_factory=deque)   # Kopf zuerst
    dir: Vec = (0, -1)
    queue: deque[Vec] = field(default_factory=deque)
    grow: int = 0
    alive: bool = True
    out_t: float = 0.0                    # Zeit seit dem Anstoßen (Ausblenden, Neustart)
    flash: float = 0.0
    shield: float = 0.0                   # > 0: gerade neu gestartet, unverwundbar (B4)
    points: int = 0                       # Summe der abgeschlossenen Runden
    round_points: int = 0                 # Futter in der laufenden Runde
    round_place: int | None = None

    @property
    def total(self) -> int:
        return self.points + self.round_points

    @property
    def head(self) -> Vec:
        return self.body[0]


class SnakeGame(GameModule):
    def __init__(self, ctx, players: list[PlayerSlot], settings: SnakeSettings | None) -> None:
        super().__init__(ctx, players, settings or SnakeSettings())
        s: SnakeSettings = self.settings   # type: ignore[assignment]
        self.rounds = s.rounds
        self.round_s = float(s.round_s)
        self.food_count = max(FOOD_COUNT, len(players))
        self.start_speed = TEMPO[s.tempo]
        self.w, self.h = ctx.width, ctx.height
        self.snakes: dict[str, Snake] = {p.pid: Snake(p) for p in players}
        self.by_seat: dict[Seat, Snake] = {sn.slot.seat: sn for sn in self.snakes.values()}
        self.round = 0
        self.round_t = 0.0
        self.step_acc = 0.0
        self.pause = 0.0                  # > 0: Pause vor der nächsten Runde
        self.food: set[Vec] = set()
        self.ended: GameResult | None = None
        self.last_round: list[dict] = []  # Ergebnis der letzten Runde für die Handys

    # --- Runden ----------------------------------------------------------------------------
    def start(self) -> None:
        self._new_round()

    def _start_cell(self, seat: Seat) -> tuple[Vec, Vec]:
        """Eine Zelle vor der eigenen Kante, etwas links der Mitte (aus eigener Sicht), Blick zur Mitte."""
        g = SEAT_GEOMETRY[seat]
        cx, cy = (self.w - 1) / 2, (self.h - 1) / 2
        # Mittelpunkt der eigenen Kante, eine Zelle nach innen
        ex = cx - g.forward[0] * (cx - 1)
        ey = cy - g.forward[1] * (cy - 1)
        x, y = ex - 2 * g.right[0], ey - 2 * g.right[1]
        return (int(round(x)), int(round(y))), g.forward

    def _new_round(self) -> None:
        self.round += 1
        self.round_t = self.step_acc = 0.0
        self.food = set()
        for sn in self.snakes.values():
            self._place_snake(sn)
            sn.flash, sn.round_points, sn.round_place = 0.0, 0, None
        for _ in range(self.food_count):
            self._place_food()
        if self.round > 1:
            self.ctx.sound("round")

    def _place_snake(self, sn: Snake, start: Vec | None = None) -> None:
        default, d = self._start_cell(sn.slot.seat)
        start = start or default
        sn.body = deque([start] * START_LEN)          # wächst beim Losfahren aus der Startzelle heraus
        sn.dir, sn.queue, sn.grow = d, deque(), 0
        sn.alive, sn.out_t, sn.shield = True, 0.0, 0.0

    def _respawn(self, sn: Snake) -> bool:
        """Neustart an der eigenen Kante (B4): an der üblichen Startzelle oder, wenn dort jemand in der Nähe
        ist, an der nächstgelegenen sicheren Zelle derselben Kante. Sicher heißt: Abstand zu fremden Köpfen
        und Gliedern, und die Felder vor dem Kopf sind frei. Gibt es keine, wird später erneut versucht."""
        start = self._safe_start(sn)
        if start is None:
            return False
        _, d = self._start_cell(sn.slot.seat)
        self.food -= {(start[0] + d[0] * i, start[1] + d[1] * i) for i in range(START_LEN)}
        self._place_snake(sn, start)
        sn.shield = SHIELD_S
        self.ctx.sound("round")
        return True

    def _safe_start(self, sn: Snake) -> Vec | None:
        default, d = self._start_cell(sn.slot.seat)
        along = (abs(d[1]), abs(d[0]))                # entlang der eigenen Kante
        others = [o for o in self.snakes.values() if o is not sn and o.alive]
        heads = [o.head for o in others]
        body = {c for o in others for c in o.body}
        candidates = []
        for k in range(-max(self.w, self.h), max(self.w, self.h) + 1):
            x, y = default[0] + along[0] * k, default[1] + along[1] * k
            if 1 <= x < self.w - 1 and 1 <= y < self.h - 1:
                candidates.append((abs(k), (x, y)))
        for _, (x, y) in sorted(candidates):
            ahead = [(x + d[0] * i, y + d[1] * i) for i in range(SAFE_AHEAD)]
            if any(c in body for c in ahead):
                continue
            if any(abs(x - hx) + abs(y - hy) < SAFE_HEAD for hx, hy in heads):
                continue
            if any(abs(x - bx) + abs(y - by) < SAFE_BODY for bx, by in body):
                continue
            return x, y
        return None

    def _place_food(self) -> None:
        taken = self._occupied() | self.food
        heads = {sn.head for sn in self.snakes.values() if sn.alive}
        free = [(x, y) for y in range(self.h) for x in range(self.w)
                if (x, y) not in taken and all(abs(x - hx) + abs(y - hy) > 2 for hx, hy in heads)]
        if free:
            self.food.add(self.ctx.rng.choice(free))

    def _occupied(self) -> set[Vec]:
        return {c for sn in self.snakes.values() if sn.alive for c in sn.body}

    @property
    def speed(self) -> float:
        return min(MAX_SPEED, self.start_speed + SPEEDUP * self.round_t)

    def alive(self) -> list[Snake]:
        return [sn for sn in self.snakes.values() if sn.alive]

    # --- Ablauf ------------------------------------------------------------------------------
    def update(self, dt: float) -> None:
        if self.ended is not None:
            return
        for sn in self.snakes.values():
            sn.flash = max(0.0, sn.flash - dt)
            if sn.shield > 0:
                sn.shield -= dt
                if sn.shield <= 0 and self._overlaps(sn):
                    sn.shield = 1e-6                 # erst ablaufen, wenn die Schlange niemanden mehr überdeckt
            if not sn.alive:
                sn.out_t += dt
                if self.pause <= 0 and sn.out_t >= RESPAWN_S:
                    self._respawn(sn)
        if self.pause > 0:
            self.pause -= dt
            if self.pause <= 0:
                self._new_round()
            return
        self.round_t += dt
        self.step_acc += dt * self.speed
        while self.step_acc >= 1.0 and self.pause <= 0:
            self.step_acc -= 1.0
            self._step()
        if self.pause <= 0 and self.round_t >= self.round_s:
            self._end_round()

    def _overlaps(self, sn: Snake) -> bool:
        mine = set(sn.body)
        return any(mine & set(o.body) for o in self.snakes.values() if o is not sn and o.alive)

    def _step(self) -> None:
        moving = self.alive()
        for sn in moving:
            while sn.queue:
                d = sn.queue.popleft()
                if d != (-sn.dir[0], -sn.dir[1]) and d != sn.dir:
                    sn.dir = d
                    break
        # Neue Köpfe berechnen; Schwänze, die sich wegbewegen, geben ihr Feld in diesem Schritt frei
        new_heads = {sn.slot.pid: (sn.head[0] + sn.dir[0], sn.head[1] + sn.dir[1]) for sn in moving}
        eats = {pid for pid, h in new_heads.items() if h in self.food}
        blocked: set[Vec] = set()
        for sn in moving:
            if sn.shield > 0:                        # Geschützte sind für andere durchlässig
                continue
            cells = list(sn.body)
            if sn.grow == 0 and sn.slot.pid not in eats:
                cells = cells[:-1]                   # Schwanz rückt nach
            blocked.update(cells)
        for sn in self.snakes.values():              # Ausgeschiedene blockieren, solange sie ausblenden
            if not sn.alive and sn.out_t < CRASH_FADE:
                blocked.update(sn.body)
        crashed: set[str] = set()
        heads_seen: dict[Vec, list[str]] = {}
        shielded = {sn.slot.pid for sn in moving if sn.shield > 0}
        for pid, (x, y) in new_heads.items():
            if not (0 <= x < self.w and 0 <= y < self.h):
                crashed.add(pid)                     # der Rand gilt auch für Geschützte
            elif pid not in shielded:
                heads_seen.setdefault((x, y), []).append(pid)
                if (x, y) in blocked:
                    crashed.add(pid)
        for pids in heads_seen.values():             # Kopf an Kopf: beide raus
            if len(pids) > 1:
                crashed.update(pids)
        # Zwei Schlangen tauschen die Köpfe (fahren durcheinander hindurch) → beide raus
        for a in moving:
            for b in moving:
                if a is b or a.slot.pid in shielded or b.slot.pid in shielded:
                    continue
                if new_heads[a.slot.pid] == b.head and new_heads[b.slot.pid] == a.head:
                    crashed.update((a.slot.pid, b.slot.pid))
        for sn in moving:
            pid = sn.slot.pid
            if pid in crashed:
                continue
            sn.body.appendleft(new_heads[pid])
            if pid in eats:
                sn.grow += 1
                sn.round_points += 1
                sn.flash = EAT_FLASH
                self.food.discard(new_heads[pid])
                self.ctx.sound("eat")
            if sn.grow > 0:
                sn.grow -= 1
            else:
                sn.body.pop()
        if crashed:
            for pid in sorted(crashed):
                sn = self.snakes[pid]
                sn.alive = False
                sn.round_points //= 2                 # Hälfte der Rundenpunkte ist weg (abgerundet behalten)
                self.ctx.vibrate(pid, [300])
            self.ctx.sound("crash", where="both")
        while len(self.food) < self.food_count:
            before = len(self.food)
            self._place_food()
            if len(self.food) == before:
                break

    def _end_round(self) -> None:
        """Rundenpunkte zur Summe, Platz der Runde nach Rundenpunkten (gleiche Punkte = gleicher Platz)."""
        ranked = sorted(self.snakes.values(), key=lambda sn: -sn.round_points)
        for sn in ranked:                             # erst alle Plätze, dann Punkte übertragen
            sn.round_place = 1 + sum(1 for o in ranked if o.round_points > sn.round_points)
        self.last_round = [{"pid": sn.slot.pid, "place": sn.round_place, "points": sn.round_points} for sn in ranked]
        for sn in ranked:
            sn.points += sn.round_points
            sn.round_points = 0
        if self.round >= self.rounds:
            self._finish()
        else:
            self.pause = ROUND_PAUSE

    def _finish(self) -> None:
        ranked = sorted(self.snakes.values(), key=lambda sn: sn.points, reverse=True)
        best = ranked[0].points
        winners = [sn for sn in ranked if sn.points == best]
        names = " und ".join(sn.slot.name for sn in winners)
        text = (f"{names} gewinnt mit {best} Punkten" if len(winners) == 1
                else f"Unentschieden: {names} mit {best} Punkten")
        self.ended = GameResult([sn.slot.pid for sn in winners], text,
                                {sn.slot.pid: sn.points for sn in ranked}, [sn.slot.pid for sn in ranked])

    def result(self) -> GameResult | None:
        return self.ended

    # --- Eingaben ------------------------------------------------------------------------------
    def on_input(self, pid: str, data: dict) -> None:
        sn = self.snakes.get(pid)
        if sn is None or not sn.alive:
            return
        last = sn.queue[-1] if sn.queue else sn.dir   # Kurven beziehen sich auf die zuletzt vorgemerkte Richtung
        d = local_to_world(sn.slot.seat, str(data.get("dir", "")))
        if d is None:
            return
        if d in (last, (-last[0], -last[1])):
            return                                # geradeaus oder Umkehren: nichts vormerken
        if len(sn.queue) < MAX_QUEUE:
            sn.queue.append(d)

    # --- Darstellung ---------------------------------------------------------------------------
    def render(self, canvas: Canvas) -> None:
        pulse = 0.55 + 0.45 * (1 if int(self.ctx.now * 4) % 2 == 0 else 0.4)
        for x, y in self.food:
            canvas.set(x, y, tuple(int(v * pulse) for v in FOOD_RGB))
        for sn in self.snakes.values():
            c = sn.slot.color
            if not sn.alive:
                if sn.out_t < CRASH_FADE:
                    level = 0.5 * (1 - sn.out_t / CRASH_FADE) if int(sn.out_t * 10) % 2 else 0.7
                    for x, y in sn.body:
                        canvas.set(x, y, tuple(int(v * level) for v in c))
                canvas.lamp(sn.slot.number, (0, 0, 0))
                continue
            blink = 0.25 if sn.shield > 0 and int(self.ctx.now * 8) % 2 else 1.0   # Schutz nach Neustart
            for i in range(len(sn.body) - 1, -1, -1):   # Kopf zuletzt: liegt zu Rundenbeginn auf den Gliedern
                level = blink * (1.0 if i == 0 else max(0.25, 0.6 - 0.03 * i))
                canvas.set(*sn.body[i], tuple(int(v * level) for v in c))
            canvas.lamp(sn.slot.number, (255, 255, 255) if sn.flash > 0 else c)
        if self.pause > 0:                         # zwischen den Runden: Nummer der nächsten Runde
            text = str(self.round + 1)
            w = canvas.text(0, 0, text, (0, 0, 0))
            canvas.text((canvas.width - w) // 2, (canvas.height - 5) // 2, text, (255, 255, 255))

    # --- Sichten -------------------------------------------------------------------------------
    def player_view(self, pid: str) -> dict:
        sn = self.snakes[pid]
        return {"points": sn.total, "round_points": sn.round_points, "length": len(sn.body), "alive": sn.alive,
                "respawn_in": None if sn.alive else max(0, round(RESPAWN_S - sn.out_t)),
                "round": self.round, "rounds": self.rounds, "pause": self.pause > 0,
                "time_left": max(0, round(self.round_s - self.round_t)),
                "place": sn.round_place if self.pause > 0 else None,
                "table": [{"name": o.slot.name, "points": o.total, "color": "#%02x%02x%02x" % o.slot.color,
                           "me": o is sn} for o in sorted(self.snakes.values(), key=lambda o: -o.total)]}

    def status_view(self) -> StatusContent:
        scores = status_scores({sn.slot.number: sn.total for sn in self.snakes.values()})
        bar = 0.0 if self.pause > 0 else max(0.0, 1 - self.round_t / self.round_s)
        return StatusContent(kind="scores", scores=scores, bar=bar)

    def spectator_view(self) -> dict:
        return {"scores": {sn.slot.number: sn.total for sn in self.snakes.values()},
                "names": {sn.slot.number: sn.slot.name for sn in self.snakes.values()}}
