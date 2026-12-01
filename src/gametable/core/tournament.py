"""Turnier „jeder gegen jeden“ für 2-Spieler-Spiele mit 3–4 Spielern (ARCHITECTURE.md 6.6).

Reine Logik ohne Netzwerk: Spielplan, Bereitschaft, Tabelle, Aufgabe. Der PlayerHub startet für jede
Partie einen normalen GameRunner mit den zwei Spielern auf den Plätzen des Manifests (z. B. S und N).

- Spielplan nach dem Kreisverfahren: niemand spielt dreimal hintereinander. Zweimal lässt sich nicht
  ganz vermeiden (bei 4 Spielern folgt auf A–B nur C–D, danach muss wieder jemand von beiden ran).
- Die nächste Partie beginnt, wenn beide Spieler „bereit“ getippt haben (KI ist sofort bereit).
- Tabelle: zuerst Siege, bei Gleichstand die Summe der Punkte aus allen Partien.
- Wer das Turnier verlässt, verliert seine noch offenen Partien kampflos (0 Punkte).

Modus "ko" (Spieleabend mit 4 Spielern, ARCHITECTURE.md 6.9): zwei ausgeloste Partien, dann das Finale der
Sieger und das Spiel um Platz 3 der Verlierer – 4 Partien, vollständige Rangfolge. Unentschieden entscheidet
im K.-o. das Los.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Literal

from gametable.games.api import GameResult, PlayerSlot


@dataclass
class Match:
    a: str                                   # pid auf dem ersten Platz (z. B. S)
    b: str                                   # pid auf dem zweiten Platz (z. B. N)
    winner: str | None = None                # pid, None = unentschieden (wenn done)
    scores: dict[str, int] = field(default_factory=dict)
    done: bool = False
    forfeit: bool = False                    # kampflos (jemand hat das Turnier verlassen)
    label: str = ""                          # K.-o.: "Halbfinale", "Finale", "Spiel um Platz 3"

    def has(self, pid: str) -> bool:
        return pid in (self.a, self.b)


def schedule(pids: list[str]) -> list[tuple[str, str]]:
    """Jeder gegen jeden, Runde für Runde (Kreisverfahren). Die Seiten werden möglichst gleich verteilt."""
    arr: list[str | None] = list(pids) + ([None] if len(pids) % 2 else [])
    n = len(arr)
    out: list[tuple[str, str]] = []
    side = dict.fromkeys(pids, 0)           # +1 je Partie auf dem ersten, −1 auf dem zweiten Platz
    for _ in range(n - 1):
        for i in range(n // 2):
            p, q = arr[i], arr[n - 1 - i]
            if p is not None and q is not None:
                # Wer bisher öfter auf dem zweiten Platz stand, kommt auf den ersten
                out.append((p, q) if side[p] <= side[q] else (q, p))
                side[out[-1][0]] += 1
                side[out[-1][1]] -= 1
        arr = [arr[0], arr[-1], *arr[1:-1]]
    return out


class Tournament:
    def __init__(self, game: str, name: str, players: list[PlayerSlot], seats: tuple[str, str],
                 mode: Literal["league", "ko"] = "league", rng: random.Random | None = None) -> None:
        self.game, self.name, self.seats, self.mode = game, name, seats, mode
        self.rng = rng or random.Random()
        self.players = {p.pid: p for p in players}
        if mode == "ko":
            if len(players) != 4:
                raise ValueError("K.-o. braucht 4 Spieler")
            order = [p.pid for p in players]
            self.rng.shuffle(order)                  # Paarungen ausgelost
            self.matches = [Match(order[0], order[1], label="Halbfinale"),
                            Match(order[2], order[3], label="Halbfinale")]
        else:
            self.matches = [Match(a, b) for a, b in schedule([p.pid for p in players])]
        self.ready: set[str] = set()
        self.running = False                 # eine Partie läuft gerade
        self.gone: set[str] = set()

    # --- Ablauf ------------------------------------------------------------------------
    @property
    def current(self) -> Match | None:
        """Die laufende oder als nächste zu spielende Partie."""
        return next((m for m in self.matches if not m.done), None)

    @property
    def done(self) -> bool:
        return self.current is None

    def set_ready(self, pid: str) -> bool:
        """True, wenn damit beide Spieler der nächsten Partie bereit sind."""
        m = self.current
        if m is None or self.running or not m.has(pid):
            return False
        self.ready.add(pid)
        return self.both_ready()

    def both_ready(self) -> bool:
        m = self.current
        if m is None:
            return False
        auto = {pid for pid in (m.a, m.b) if self.players[pid].is_ai}
        return {m.a, m.b} <= self.ready | auto

    def slots(self) -> list[PlayerSlot]:
        """Die beiden Spieler der nächsten Partie mit ihren Plätzen für diese Partie."""
        m = self.current
        assert m is not None
        a, b = self.players[m.a], self.players[m.b]
        return [PlayerSlot(a.pid, a.name, a.color, self.seats[0], a.is_ai, a.number),   # type: ignore[arg-type]
                PlayerSlot(b.pid, b.name, b.color, self.seats[1], b.is_ai, b.number)]   # type: ignore[arg-type]

    def started(self) -> None:
        self.running = True
        self.ready.clear()

    def record(self, result: GameResult) -> None:
        m = self.current
        assert m is not None
        winners = [w for w in result.winners if m.has(w)]
        m.winner = winners[0] if len(winners) == 1 else None
        if m.winner is None and self.mode == "ko":
            m.winner = self.rng.choice((m.a, m.b))   # im K.-o. braucht es einen Sieger: Los
        m.scores = {pid: int(result.scores.get(pid, 0)) for pid in (m.a, m.b)}
        m.done = True
        self.running = False
        self._forfeit_open()

    def _ko_next(self) -> None:
        """Nach beiden Halbfinals: Finale der Sieger, Spiel um Platz 3 der Verlierer."""
        if self.mode != "ko" or len(self.matches) != 2 or not all(m.done for m in self.matches):
            return
        win = [m.winner for m in self.matches]
        lose = [m.b if m.winner == m.a else m.a for m in self.matches]
        self.matches += [Match(win[0], win[1], label="Finale"),        # type: ignore[arg-type]
                         Match(lose[0], lose[1], label="Spiel um Platz 3")]
        self._forfeit_open()

    def ko_ranking(self) -> list[str]:
        final, third = self.matches[2], self.matches[3]

        def loser(m: Match) -> str:
            return m.b if m.winner == m.a else m.a
        return [final.winner, loser(final), third.winner, loser(third)]   # type: ignore[list-item]

    def player_gone(self, pid: str) -> None:
        """Spieler hat den Tisch verlassen: alle noch nicht begonnenen Partien kampflos verloren.
        Eine laufende Partie entscheidet das Spiel selbst (on_player_left)."""
        if pid not in self.players:
            return
        self.gone.add(pid)
        self.ready.discard(pid)
        self._forfeit_open()

    def _forfeit_open(self) -> None:
        running = self.current if self.running else None
        for m in self.matches:
            if m.done or m is running or not (self.gone & {m.a, m.b}):
                continue
            stays = [p for p in (m.a, m.b) if p not in self.gone]
            m.winner = stays[0] if stays else (self.rng.choice((m.a, m.b)) if self.mode == "ko" else None)
            m.scores = {m.a: 0, m.b: 0}
            m.done = m.forfeit = True
        self._ko_next()

    # --- Tabelle -----------------------------------------------------------------------------
    def table(self) -> list[dict]:
        rows = {pid: {"pid": pid, "name": p.name, "played": 0, "wins": 0, "draws": 0, "losses": 0, "points": 0,
                      "gone": pid in self.gone} for pid, p in self.players.items()}
        for m in self.matches:
            if not m.done:
                continue
            for pid in (m.a, m.b):
                r = rows[pid]
                r["played"] += 1
                r["points"] += m.scores.get(pid, 0)
                if m.winner is None:
                    r["draws"] += 1
                elif m.winner == pid:
                    r["wins"] += 1
                else:
                    r["losses"] += 1
        order = sorted(rows.values(), key=lambda r: (r["gone"], -r["wins"], -r["points"]))
        for i, r in enumerate(order):         # gleiche Siege und Punkte = gleicher Platz
            prev = order[i - 1] if i else None
            same = prev is not None and (prev["wins"], prev["points"], prev["gone"]) == (r["wins"], r["points"], r["gone"])
            r["rank"] = prev["rank"] if same else i + 1
        return order

    def final_result(self) -> GameResult:
        table = self.table()
        if self.mode == "ko" and len(self.matches) == 4 and all(m.done for m in self.matches):
            ranking = self.ko_ranking()
            return GameResult([ranking[0]], f"{self.players[ranking[0]].name} gewinnt das {self.name}-Turnier",
                              {r["pid"]: r["points"] for r in table}, ranking)
        top = [r for r in table if r["rank"] == 1 and not r["gone"]]
        names = " und ".join(r["name"] for r in top)
        wins = top[0]["wins"] if top else 0
        text = (f"{names} gewinnt das Turnier ({wins} {'Sieg' if wins == 1 else 'Siege'})" if len(top) == 1
                else f"Turnier unentschieden: {names}" if top else "Turnier ohne Sieger")
        return GameResult([r["pid"] for r in top], text, {r["pid"]: r["points"] for r in table},
                          [r["pid"] for r in table])

    def state(self) -> dict:
        m = self.current
        return {
            "game": self.game, "name": self.name, "seats": list(self.seats),
            "players": [{"pid": p.pid, "name": p.name, "number": p.number, "color": "#%02x%02x%02x" % p.color}
                        for p in self.players.values()],
            "mode": self.mode,
            "matches": [{"a": x.a, "b": x.b, "winner": x.winner, "scores": x.scores, "done": x.done,
                         "forfeit": x.forfeit, "label": x.label} for x in self.matches],
            "current": self.matches.index(m) if m is not None else None,
            "running": self.running,
            "ready": sorted(self.ready),
            "table": self.table(),
        }
