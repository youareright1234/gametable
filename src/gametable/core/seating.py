"""Platzwahl nach „Spiel starten“ (ARCHITECTURE.md 6.7): reine Logik ohne Netzwerk.

Der Tisch schlägt jedem Spieler eine Seite vor (seats aus dem Manifest). Bei seat_mode "choose" darf man
auf eine freie Seite wechseln oder mit einer KI tauschen, bei "fixed" steht die Seite fest. Die Partie
beginnt, wenn alle Menschen „Ich stehe hier“ bestätigt haben.
"""

from __future__ import annotations

from gametable.core.lobby import SEATS, LobbyError
from gametable.games.api import GameManifest, PlayerSlot


class Seating:
    def __init__(self, manifest: GameManifest, slots: list[PlayerSlot], settings, ai_difficulty: dict[str, float]) -> None:
        self.manifest, self.slots, self.settings = manifest, slots, settings
        self.ai_difficulty = ai_difficulty
        self.confirmed: set[str] = set()
        for slot, seat in zip(slots, manifest.seats[len(slots)]):
            slot.seat = seat

    @property
    def fixed(self) -> bool:
        return self.manifest.seat_mode == "fixed"

    def _slot(self, pid: str) -> PlayerSlot | None:
        return next((s for s in self.slots if s.pid == pid), None)

    def pick(self, pid: str, seat: str) -> None:
        me = self._slot(pid)
        if me is None:
            raise LobbyError("not_playing", "Du spielst diese Partie nicht mit.")
        if self.fixed:
            raise LobbyError("seat_fixed", "Bei diesem Spiel stehen die Seiten fest.")
        if seat not in SEATS:
            raise LobbyError("bad_seat", "Diese Seite gibt es nicht.")
        other = next((s for s in self.slots if s.seat == seat and s is not me), None)
        if other is not None and not other.is_ai:
            raise LobbyError("seat_taken", f"Dort steht schon {other.name}.")
        if other is not None:
            other.seat = me.seat              # eine KI tauscht einfach mit
        me.seat = seat                        # type: ignore[assignment]
        self.confirmed.discard(pid)

    def confirm(self, pid: str) -> None:
        if self._slot(pid) is None:
            raise LobbyError("not_playing", "Du spielst diese Partie nicht mit.")
        self.confirmed.add(pid)

    def remove(self, pid: str) -> None:
        """Spieler ist gegangen: Platz wird frei."""
        self.slots = [s for s in self.slots if s.pid != pid]
        self.confirmed.discard(pid)

    def humans(self) -> list[PlayerSlot]:
        return [s for s in self.slots if not s.is_ai]

    @property
    def done(self) -> bool:
        return all(s.pid in self.confirmed for s in self.humans())

    def state(self) -> dict:
        return {"game": self.manifest.id, "name": self.manifest.name, "fixed": self.fixed,
                "seats": {s.pid: s.seat for s in self.slots}, "confirmed": sorted(self.confirmed)}
