"""Lobby: Mitglieder, Spielernummern, Farben, Host, KI-Plätze und Zuschauer-Warteschlange.

Die Nummer 1–4 bestimmt das Spielerfeld. Tischseiten gibt es hier nicht: Die legt core/seating.py
nach der Spielwahl fest, falls das Spiel sie braucht.

Reine, synchrone Logik ohne I/O. Die Zeit wird von außen übergeben (testbar).
Der Web-Teil ruft die Methoden auf, prüft danach `version` und verschickt `state()` bei Änderung.
"""

from __future__ import annotations

import itertools
import secrets
from dataclasses import dataclass, field
from typing import Literal

Seat = Literal["N", "E", "S", "W"]
SEATS: tuple[Seat, ...] = ("N", "E", "S", "W")
NUMBERS: tuple[int, ...] = (1, 2, 3, 4)
# Feste Palette: auf den LEDs gut unterscheidbar, auch für die Matrix-Darstellung
PALETTE: tuple[str, ...] = ("#ff3b30", "#34c759", "#0a84ff", "#ffcc00",
                            "#ff2d92", "#32d2e6", "#ff9500", "#ffffff")
NAME_MAX = 12
Role = Literal["player", "spectator"]


class LobbyError(Exception):
    def __init__(self, code: str, msg: str) -> None:
        super().__init__(msg)
        self.code, self.msg = code, msg


@dataclass
class Member:
    pid: str
    name: str
    order: int                      # Beitrittsreihenfolge
    role: Role = "player"
    token: str | None = None        # None bei KI
    color: str | None = None
    number: int | None = None       # Spielernummer 1–4; None = Zuschauer
    connected: bool = True
    disconnected_at: float | None = None
    ai: bool = False
    difficulty: float = 0.5
    ip: str | None = None           # letzte Adresse des Handys (Rückfrage „Bist du …?“ ohne Token)
    away: bool = False              # länger als die Spiel-Schonfrist getrennt (Spiel und Spielleitung abgegeben)

    @property
    def is_human_player(self) -> bool:
        return self.role == "player" and not self.ai


@dataclass
class LobbyEvent:
    kind: Literal["join", "leave", "lost", "back", "promoted", "role", "away"]
    pid: str
    name: str


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


class Lobby:
    def __init__(self, max_spectators: int = 8) -> None:
        self.max_spectators = max_spectators
        self.members: dict[str, Member] = {}
        self._tokens: dict[str, str] = {}
        self.queue: list[str] = []          # Zuschauer in Beitrittsreihenfolge
        self.host: str | None = None
        self.game: str | None = None
        self.settings: dict = {}
        self.games: list[dict] = []         # verfügbare Spiele (manifest-light), ab Phase 2
        self.locked = False                 # True während eines Spiels: neue Handys werden Zuschauer
        self.version = 0                    # steigt bei jeder Änderung
        self.events: list[LobbyEvent] = []  # vom Aufrufer abzuholen (Statusanzeige, Hinweise)
        self.swaps: dict[tuple[str, str], tuple[int, int]] = {}   # Tauschanfragen (von, an) → Nummern beim Fragen
        self._order = itertools.count()
        self._ids = itertools.count(1)

    # --- Abfragen -------------------------------------------------------------
    def by_token(self, token: str | None) -> Member | None:
        pid = self._tokens.get(token or "")
        return self.members.get(pid) if pid else None

    def seated(self) -> dict[int, Member]:
        """Spieler am Tisch: Nummer → Mitglied."""
        return {m.number: m for m in self.members.values() if m.role == "player" and m.number}

    def humans(self) -> list[Member]:
        return [m for m in self.members.values() if not m.ai]

    def present(self) -> list[Member]:
        """Menschen, die verbunden sind oder erst kurz weg (zählen für Lobby ↔ Leerlauf)."""
        return [m for m in self.humans() if m.connected or not m.away]

    def resumable(self, ip: str | None) -> Member | None:
        """Der eine getrennte Mensch, der zuletzt von dieser Adresse kam. Bei mehreren: keiner (nicht raten)."""
        if not ip:
            return None
        found = [m for m in self.humans() if not m.connected and m.ip == ip]
        return found[0] if len(found) == 1 else None

    def _used_colors(self, exclude: str | None = None) -> set[str]:
        return {m.color for m in self.members.values() if m.color and m.pid != exclude}

    def _free_color(self, wish: str | None = None) -> str:
        used = self._used_colors()
        if wish in PALETTE and wish not in used:
            return wish
        return next((c for c in PALETTE if c not in used), PALETTE[0])

    def _free_number(self) -> int | None:
        """Erst ganz freie Nummern, dann die einer KI (ein Mensch ersetzt eine KI)."""
        seated = self.seated()
        for number in NUMBERS:
            if number not in seated:
                return number
        for number in NUMBERS:
            if seated[number].ai:
                return number
        return None

    # --- Beitritt / Verbindung ---------------------------------------------------
    def join(self, token: str | None, name: str | None, color: str | None = None,
             ip: str | None = None, resume: str | None = None) -> tuple[Member, bool]:
        """Bekanntes Token → derselbe Spieler (Reconnect). Ohne gültiges Token, aber mit `resume` = pid des
        einen getrennten Spielers von dieser Adresse (Startseite: „Weiter als Kai“) ebenfalls.
        Sonst neues Mitglied. Gibt (Mitglied, neu?) zurück. LobbyError("full"), wenn auch die Warteschlange voll ist."""
        m = self.by_token(token)
        if m is None and resume and (r := self.resumable(ip)) is not None and r.pid == resume:
            m = r
        if m is not None:
            m.ip = ip or m.ip
            if not m.connected:
                m.connected, m.disconnected_at, m.away = True, None, False
                self.events.append(LobbyEvent("back", m.pid, m.name))
                self._changed()
            return m, False

        number = None if self.locked else self._free_number()
        if number is None and len(self.queue) >= self.max_spectators:
            raise LobbyError("full", "Alle Plätze und die Warteschlange sind voll.")
        uid = next(self._ids)
        m = Member(pid=f"p{uid}", name=self._clean_name(name) or f"Spieler {number or uid}",
                   order=next(self._order), token=secrets.token_urlsafe(16), ip=ip)
        self.members[m.pid] = m
        self._tokens[m.token] = m.pid
        if number is not None:
            self._take_number(m, number, color)
        else:
            m.role = "spectator"
            m.color = color if color in PALETTE else None   # Wunschfarbe für später
            self.queue.append(m.pid)
        self.events.append(LobbyEvent("join", m.pid, m.name))
        self._fix_host(announce=False)   # die welcome-Nachricht enthält die Host-Rolle schon
        self._changed()
        return m, True

    def disconnect(self, pid: str, now: float) -> None:
        m = self.members.get(pid)
        if m and m.connected and not m.ai:
            m.connected, m.disconnected_at = False, now
            self.events.append(LobbyEvent("lost", m.pid, m.name))
            self._changed()

    def leave(self, pid: str) -> Member:
        """Spieler verlässt den Tisch sofort (ohne Schonfrist); sein Token wird ungültig."""
        m = self._get(pid)
        if m.ai:
            raise LobbyError("bad_target", "Eine KI kann den Tisch nicht verlassen.")
        self._remove(m)
        self.events.append(LobbyEvent("leave", m.pid, m.name))
        self._promote()
        self._fix_host()
        self._changed()
        return m

    def kick(self, pid: str | None, target: str) -> Member:
        """Host entfernt einen Spieler (pid=None: Admin, ohne Host-Prüfung)."""
        if pid is not None:
            self._require_host(pid)
            if pid == target:
                raise LobbyError("bad_target", "Zum Gehen „Tisch verlassen“ benutzen.")
        m = self._get(target)
        if m.ai:
            self._remove(m)
            self._promote()
            self._changed()
            return m
        return self.leave(target)

    def mark_away(self, now: float, grace_s: float) -> list[Member]:
        """Spieler, die länger als grace_s getrennt sind, gelten als „weg“: Sie bleiben in der Lobby (Nummer und
        Farbe), aber ein laufendes Spiel macht ohne sie weiter, und die Spielleitung geht an den Nächsten.
        Gibt die neu Weggegangenen zurück (jeder nur einmal)."""
        gone = [m for m in self.humans() if not m.connected and not m.away
                and m.disconnected_at is not None and now - m.disconnected_at >= grace_s]
        for m in gone:
            m.away = True
            self.events.append(LobbyEvent("away", m.pid, m.name))
            if self.host == m.pid:
                nxt = sorted((x for x in self.members.values() if x.is_human_player and x.connected),
                             key=lambda x: x.order)
                if nxt:
                    self.host = nxt[0].pid
                    self.events.append(LobbyEvent("role", nxt[0].pid, nxt[0].name))
                    self.events.append(LobbyEvent("role", m.pid, m.name))
        if gone:
            self._changed()
        return gone

    def expire(self, now: float, grace_s: float) -> list[Member]:
        """Entfernt Mitglieder, deren Schonfrist abgelaufen ist (in der Lobby lang, z. B. 15 min)."""
        gone = [m for m in self.members.values()
                if not m.connected and m.disconnected_at is not None and now - m.disconnected_at >= grace_s]
        for m in gone:
            self._remove(m)
            self.events.append(LobbyEvent("leave", m.pid, m.name))
        if gone:
            self._promote()
            self._fix_host()
            self._changed()
        return gone

    # --- Aktionen der Spieler ------------------------------------------------------
    def set_name(self, pid: str, name: str) -> None:
        m = self._get(pid)
        clean = self._clean_name(name)
        if not clean:
            raise LobbyError("bad_name", "Der Name darf nicht leer sein.")
        if clean != m.name:
            m.name = clean
            self._changed()

    def set_color(self, pid: str, color: str) -> None:
        m = self._get(pid)
        color = color.lower()
        if color not in PALETTE:
            raise LobbyError("bad_color", "Diese Farbe gibt es nicht.")
        if color in self._used_colors(exclude=pid):
            raise LobbyError("color_taken", "Diese Farbe ist schon vergeben.")
        if color != m.color:
            m.color = color
            self._changed()

    def set_number(self, pid: str, number: int) -> None:
        m = self._player(pid)
        if number not in NUMBERS:
            raise LobbyError("bad_number", "Diese Nummer gibt es nicht.")
        other = self.seated().get(number)
        if other is m:
            return
        if other is not None and not other.ai:
            raise LobbyError("number_taken", f"Nummer {number} hat schon {other.name}.")
        if other is not None:
            self._remove(other)
        m.number = number
        self._changed()

    def ask_swap(self, pid: str, number: int) -> tuple[Member, bool]:
        """Mit einem anderen Menschen die Nummer tauschen. Gibt (anderer, schon getauscht?) zurück.
        Der Spielleiter tauscht sofort, sonst wird gefragt: Die Anfrage merkt sich beide Nummern."""
        m = self._player(pid)
        if number not in NUMBERS:
            raise LobbyError("bad_number", "Diese Nummer gibt es nicht.")
        other = self.seated().get(number)
        if other is None or other.ai or other is m:
            raise LobbyError("bad_target", "Tauschen geht nur mit einem anderen Spieler.")
        if self.host == pid:
            self._swap(m, other)
            return other, True
        if not other.connected:
            raise LobbyError("offline", f"{other.name} ist gerade nicht verbunden.")
        self.swaps[(m.pid, other.pid)] = (m.number, other.number)   # type: ignore[assignment]
        return other, False

    def answer_swap(self, pid: str, asker: str, accept: bool) -> Member:
        """Antwort auf eine Tauschanfrage. Gibt den Fragenden zurück. Haben sich die Nummern seit der Frage
        geändert, gilt die Anfrage nicht mehr."""
        req = self.swaps.pop((asker, pid), None)
        a, me = self.members.get(asker), self._get(pid)
        if req is None or a is None:
            raise LobbyError("stale", "Diese Tauschanfrage gilt nicht mehr.")
        if accept:
            if (a.number, me.number) != req or a.role != "player" or me.role != "player":
                raise LobbyError("stale", "Die Plätze haben sich inzwischen geändert – bitte neu fragen.")
            self._swap(a, me)
        return a

    def _swap(self, a: Member, b: Member) -> None:
        a.number, b.number = b.number, a.number
        self.swaps = {k: v for k, v in self.swaps.items() if a.pid not in k and b.pid not in k}
        self._changed()

    # --- Aktionen des Hosts ----------------------------------------------------------
    def set_ai(self, pid: str, number: int, enabled: bool, difficulty: float = 0.5) -> None:
        self._require_host(pid)
        if number not in NUMBERS:
            raise LobbyError("bad_number", "Diese Nummer gibt es nicht.")
        current = self.seated().get(number)
        if current is not None and not current.ai:
            raise LobbyError("number_taken", "Diese Nummer gehört einem Menschen.")
        difficulty = max(0.0, min(1.0, difficulty))
        if enabled and not (self._game_info(self.game) or {}).get("supports_ai", True):
            raise LobbyError("no_ai", "Dieses Spiel kann nicht mit Computer-Spielern gespielt werden.")
        if enabled:
            if current is None:
                current = Member(pid=f"p{next(self._ids)}", name=f"KI {number}", order=next(self._order), ai=True)
                self.members[current.pid] = current
                self._take_number(current, number, None)
            current.difficulty = difficulty
        elif current is not None:
            self._remove(current)
            self._promote()
        self._changed()

    def set_host(self, pid: str, target: str) -> None:
        self._require_host(pid)
        t = self.members.get(target)
        if t is None or not t.is_human_player or not t.connected:
            raise LobbyError("bad_target", "Spielleiter kann nur ein verbundener Spieler werden.")
        if self.host != target:
            self.host = target
            self.events.append(LobbyEvent("role", target, t.name))
            self.events.append(LobbyEvent("role", pid, self.members[pid].name))
            self._changed()

    def _game_info(self, game: str | None) -> dict | None:
        return next((g for g in self.games if g["id"] == game), None)

    def select_game(self, pid: str, game: str, settings: dict | None = None) -> int:
        """Wählt das Spiel. Kann es keine KI, verlassen Computer-Spieler den Tisch.
        Gibt zurück, wie viele das waren."""
        self._require_host(pid)
        info = self._game_info(game)
        if info is None:
            raise LobbyError("unknown_game", "Dieses Spiel gibt es nicht.")
        self.game, self.settings = game, settings or {}
        removed = 0
        if not info.get("supports_ai", True):
            for m in [m for m in self.members.values() if m.ai]:
                self._remove(m)
                removed += 1
            self._promote()
        self._changed()
        return removed

    def end_game(self) -> None:
        """Nach einem Spiel: Lobby wieder offen, Zuschauer rücken nach."""
        self.locked = False
        self._promote()
        self._fix_host()
        self._changed()

    def check_start(self, pid: str) -> None:
        self._require_host(pid)
        if self.game is None:
            raise LobbyError("no_game", "Bitte zuerst ein Spiel auswählen.")

    # --- Zustand für die Clients --------------------------------------------------------
    def state(self) -> dict:
        players = [self.seated()[n] for n in NUMBERS if n in self.seated()]
        return {
            "players": [{"pid": m.pid, "name": m.name, "color": m.color, "number": m.number,
                         "connected": m.connected, "ai": m.ai,
                         "difficulty": m.difficulty if m.ai else None} for m in players],
            "queue": [{"pid": pid, "name": self.members[pid].name} for pid in self.queue],
            "game": self.game,
            "settings": self.settings,
            "games": self.games,
            "host": self.host,
            "colors": list(PALETTE),
            "numbers": list(NUMBERS),
        }

    def welcome(self, m: Member) -> dict:
        return {"pid": m.pid, "token": m.token, "role": m.role, "color": m.color, "number": m.number,
                "host": self.host == m.pid, "name": m.name,
                "queue_pos": self.queue.index(m.pid) + 1 if m.pid in self.queue else None}

    # --- intern -----------------------------------------------------------------------------
    def _changed(self) -> None:
        self.version += 1

    def _get(self, pid: str) -> Member:
        m = self.members.get(pid)
        if m is None:
            raise LobbyError("unknown_player", "Unbekannter Spieler.")
        return m

    def _player(self, pid: str) -> Member:
        m = self._get(pid)
        if m.role != "player":
            raise LobbyError("spectator", "Zuschauer können das nicht.")
        return m

    def _require_host(self, pid: str) -> None:
        if self.host != pid:
            raise LobbyError("not_host", "Das kann nur der Spielleiter.")

    @staticmethod
    def _clean_name(name: str | None) -> str:
        return " ".join((name or "").split())[:NAME_MAX]

    def _take_number(self, m: Member, number: int, color_wish: str | None) -> None:
        current = self.seated().get(number)
        if current is not None and current.ai:
            self._remove(current)   # Mensch ersetzt KI
        m.role, m.number = "player", number
        m.color = self._free_color(color_wish or m.color)

    def _remove(self, m: Member) -> None:
        self.members.pop(m.pid, None)
        self.swaps = {k: v for k, v in self.swaps.items() if m.pid not in k}
        if m.token:
            self._tokens.pop(m.token, None)
        if m.pid in self.queue:
            self.queue.remove(m.pid)

    def _promote(self) -> None:
        """Zuschauer rücken nach, solange Plätze frei sind (nicht während eines Spiels)."""
        while self.queue and not self.locked and (number := self._free_number()) is not None:
            m = self.members[self.queue.pop(0)]
            wish, m.color = m.color, None
            self._take_number(m, number, wish)
            self.events.append(LobbyEvent("promoted", m.pid, m.name))

    def _fix_host(self, announce: bool = True) -> None:
        """Host = erster Spieler; geht er, wird der nächste (nach Beitritt) Host."""
        h = self.members.get(self.host or "")
        if h is not None and h.is_human_player:
            return
        candidates = sorted((m for m in self.members.values() if m.is_human_player),
                            key=lambda m: (not m.connected, m.order))
        new = candidates[0].pid if candidates else None
        if new != self.host:
            self.host = new
            if new and announce:
                self.events.append(LobbyEvent("role", new, self.members[new].name))
