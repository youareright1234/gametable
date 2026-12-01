"""Spieleabend: mehrere Spiele nacheinander mit Gesamtwertung (ARCHITECTURE.md 6.9).

Reine Logik ohne Netzwerk. Der Spielleiter wählt die Spiele, gespielt wird in dieser Reihenfolge. Jedes Spiel
bringt Platzpunkte (4/2/1/0, bei 3 Spielern 4/2/0, zu zweit 4/0); bei geteiltem Platz wird geteilt. Wer am
Ende die meisten Punkte hat, gewinnt den Abend. Zwischen den Spielen zeigt der Tisch den Zwischenstand, der
Spielleiter startet das nächste Spiel. 2-Spieler-Spiele laufen bei 3 Spielern als „jeder gegen jeden“, bei 4
Spielern als K.-o. mit Spiel um Platz 3 (core/tournament.py).
"""

from __future__ import annotations

from gametable.games.api import GameResult, PlayerSlot
from gametable.games.registry import GameEntry

PLACE_POINTS = {2: [4, 0], 3: [4, 2, 0], 4: [4, 2, 1, 0]}


def eligible(entry: GameEntry, n: int) -> bool:
    """Kann dieses Spiel mit n Spielern Teil eines Abends sein?"""
    m = entry.manifest
    if not m.ranked:
        return False
    return m.min_players <= n <= m.max_players or (m.max_players == 2 and 3 <= n <= 4)


def place_points(result: GameResult, pids: list[str]) -> dict[str, float]:
    """Platzpunkte für ein Spiel. Reihenfolge aus result.ranking (fehlende hinten), mehrere Sieger teilen
    sich die oberen Plätze."""
    table = PLACE_POINTS[len(pids)]
    order = [p for p in result.ranking if p in pids]
    order += [p for p in sorted(pids, key=lambda p: -result.scores.get(p, 0)) if p not in order]
    winners = [p for p in result.winners if p in pids]
    groups: list[list[str]] = [winners] if winners else []      # Sieger immer vorn, mehrere teilen sich Platz 1
    groups += [[p] for p in order if p not in winners]
    out, pos = {}, 0
    for group in groups:
        share = sum(table[pos:pos + len(group)]) / len(group)
        for p in group:
            out[p] = share
        pos += len(group)
    return out


class Evening:
    def __init__(self, games: list[GameEntry], players: list[PlayerSlot]) -> None:
        self.games = games
        self.players = {p.pid: p for p in players}
        self.totals: dict[str, float] = {p.pid: 0.0 for p in players}
        self.results: list[dict] = []             # je gespieltem Spiel: Name, Text, Plätze, Punkte
        self.index = 0                            # nächstes bzw. laufendes Spiel
        self.playing = False
        self.gone: set[str] = set()

    @property
    def current(self) -> GameEntry | None:
        return self.games[self.index] if self.index < len(self.games) else None

    @property
    def done(self) -> bool:
        return self.current is None or len(self.active()) < 2

    def active(self) -> list[str]:
        return [p for p in self.players if p not in self.gone]

    def started(self) -> None:
        self.playing = True

    def record(self, result: GameResult) -> None:
        """Ein Spiel ist vorbei: Platzpunkte für alle, die noch dabei sind."""
        pids = self.active()
        points = place_points(result, pids)
        for p, v in points.items():
            self.totals[p] += v
        entry = self.games[self.index]
        order = sorted(points, key=lambda p: -points[p])
        self.results.append({"game": entry.manifest.id, "name": entry.manifest.name, "text": result.text,
                             "points": points, "order": order})
        self.index += 1
        self.playing = False

    def player_gone(self, pid: str) -> None:
        if pid in self.players:
            self.gone.add(pid)

    def standings(self) -> list[dict]:
        rows = sorted(self.players.values(), key=lambda p: (p.pid in self.gone, -self.totals[p.pid]))
        out = []
        for i, p in enumerate(rows):
            same = out and out[-1]["points"] == self.totals[p.pid] and out[-1]["gone"] == (p.pid in self.gone)
            out.append({"pid": p.pid, "name": p.name, "color": "#%02x%02x%02x" % p.color, "points": self.totals[p.pid],
                        "rank": out[-1]["rank"] if same else i + 1, "gone": p.pid in self.gone})
        return out

    def final_result(self) -> GameResult:
        table = self.standings()
        top = [r for r in table if r["rank"] == 1 and not r["gone"]]
        names = " und ".join(r["name"] for r in top)
        pts = top[0]["points"] if top else 0
        text = (f"{names} gewinnt den Spieleabend mit {pts:g} Punkten" if len(top) == 1
                else f"Spieleabend unentschieden: {names} mit {pts:g} Punkten" if top else "Spieleabend ohne Sieger")
        return GameResult([r["pid"] for r in top], text, {r["pid"]: round(r["points"]) for r in table},
                          [r["pid"] for r in table])

    def state(self) -> dict:
        nxt = self.current
        return {"games": [g.manifest.name for g in self.games], "index": self.index, "playing": self.playing,
                "next": nxt.manifest.name if nxt is not None and not self.done else None,
                "standings": self.standings(), "results": self.results}
