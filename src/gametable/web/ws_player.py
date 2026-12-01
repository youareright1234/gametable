"""/ws – Spieler-Protokoll (siehe ARCHITECTURE.md 5.2–5.4).

Alles läuft im Event-Loop-Thread: Lobby und Spiel brauchen keine Locks. Nach jeder Aktion verteilt
flush() Ereignisse (Statusanzeige, Hinweise, neue welcome-Nachrichten) und den Lobby-Zustand.
Der PlayerHub ist zugleich die RunnerOutput-Seite des GameRunners.
"""

from __future__ import annotations

import asyncio
import random
import contextlib
import logging
import re
import time
from dataclasses import asdict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError as SettingsError

from gametable.audio import AudioService
from gametable.config import LobbyConfig
from gametable.core.appstate import AppState, next_idle_state
from gametable.core.lobby import Lobby, LobbyError, hex_to_rgb
from gametable.core.records import Records
from gametable.core.runner import GameRunner
from gametable.core.evening import Evening, eligible
from gametable.core.seating import Seating
from gametable.core.session import CLOSE_LEFT, CLOSE_REPLACED, Connection
from gametable.core.tournament import Tournament
from gametable.display.matrix import MatrixOutput
from gametable.display.status import StatusContent, StatusService
from gametable.games.api import GameResult, PlayerSlot
from gametable.games.registry import GameEntry
from gametable.web.protocol import MODELS, PROTO, Envelope, Hello, ValidationError

log = logging.getLogger(__name__)

class PlayerHub:
    def __init__(self, lobby: Lobby, cfg: LobbyConfig, games: dict[str, GameEntry] | None = None,
                 status: StatusService | None = None) -> None:
        self.lobby = lobby
        self.cfg = cfg
        self.games = games or {}
        self.status = status
        self.matrix: MatrixOutput | None = None
        self.audio: AudioService | None = None
        self.size = (14, 11)
        self.margin = 0                       # Helligkeit neben dem Spielfeld (MatrixConfig.margin)
        self.records = Records(None)          # dauerhafte Rekorde; app.py setzt die Datei
        self.conns: dict[str, Connection] = {}
        self.app_state = AppState.ATTRACT
        self.runner: GameRunner | None = None
        self._seat_entry: GameEntry | None = None
        self.tournament: Tournament | None = None
        self.seating: Seating | None = None   # Platzwahl läuft (nach „Spiel starten“, vor dem Countdown)
        self.evening: Evening | None = None   # Spieleabend läuft (mehrere Spiele nacheinander)
        self._rng = random.Random()
        self.demo_active = False              # Spiele-Demo zeichnet gerade auf die Matrix
        self._tour_entry: GameEntry | None = None
        self._tour_settings = None
        self.last_tick_stats: dict | None = None
        self._runner_task: asyncio.Task | None = None
        self._sent_version = -1
        lobby.games = [g.manifest.light() for g in self.games.values()]

    # --- Verteilen (auch RunnerOutput) -----------------------------------------------
    def send(self, pid: str, t: str, d: dict | None = None) -> None:
        if (conn := self.conns.get(pid)) is not None:
            conn.send(t, d)

    def broadcast(self, t: str, d: dict | None = None, exclude: str | None = None) -> None:
        for pid, conn in self.conns.items():
            if pid != exclude:
                conn.send(t, d)

    def send_spectators(self, t: str, d: dict | None = None) -> None:
        players = self.runner.players if self.runner else {}
        for pid, conn in self.conns.items():
            if pid not in players:
                conn.send(t, d)

    def runner_state(self, state: AppState) -> None:
        self.app_state = state
        self._sent_version = -1
        self.flush()

    def runner_finished(self, result: GameResult | None) -> None:
        log.info("Spiel beendet: %s", result.text if result else "abgebrochen")
        if self.runner is not None:
            self.last_tick_stats = self.runner.tick_stats()
            if (result is not None and result.highscore is not None and self.tournament is None
                    and self.evening is None):
                players = self.runner.players
                name = next((players[p].name for p in result.ranking or result.winners if p in players),
                            next(iter(players.values())).name if players else "")
                key = self.runner.manifest.id + (f":{result.highscore_variant}" if result.highscore_variant else "")
                if self.records.offer(key, result.highscore, name):
                    log.info("Neuer Rekord in %s: %d (%s)", key, result.highscore, name)
        self.runner = None
        self._runner_task = None
        if self.tournament is not None:
            if result is None:                # Abbruch durch Host/Admin oder Absturz beendet das Turnier
                self._end_tournament(None)
            else:
                self.tournament.record(result)
                self._tournament_progress()
            self.flush()
            return
        if self.evening is not None:
            self._evening_record(result)
            self.flush()
            return
        self.lobby.end_game()
        self.app_state = AppState.LOBBY
        if result is None:
            self.broadcast("game.over", {"result": None})
        self.flush()

    def _welcome(self, pid: str) -> None:
        if (m := self.lobby.members.get(pid)) is not None:
            self.send(pid, "welcome", {**self.lobby.welcome(m), "app_state": self.app_state.value, "proto": PROTO})

    def _notify_status(self, text: str) -> None:
        if self.status is not None:
            self.status.notify(StatusContent(kind="text", text=text), seconds=3.0)

    def state(self) -> dict:
        return {**self.lobby.state(), "app_state": self.app_state.value,
                "playing": self.runner.manifest.id if self.runner else None,
                "tournament": self.tournament.state() if self.tournament else None,
                "seating": self.seating.state() if self.seating else None,
                "evening": self.evening.state() if self.evening else None}

    def flush(self) -> None:
        events, self.lobby.events = self.lobby.events, []
        for ev in events:
            if ev.kind == "join":
                self._notify_status(f"{ev.name} +")
            elif ev.kind == "leave":
                self._notify_status(f"{ev.name} -")
                self.broadcast("notice", {"text": f"{ev.name} hat die Lobby verlassen", "level": "info"})
            elif ev.kind == "lost":
                self.broadcast("notice", {"text": f"{ev.name} hat die Verbindung verloren", "level": "warn"},
                               exclude=ev.pid)
            elif ev.kind == "back":
                self.broadcast("notice", {"text": f"{ev.name} ist wieder da", "level": "info"}, exclude=ev.pid)
            elif ev.kind == "away":
                log.info("Länger weg: %s (%s)", ev.name, ev.pid)
            elif ev.kind in ("promoted", "role"):
                self._welcome(ev.pid)
        if self.runner is None:
            new_state = next_idle_state(self.app_state, len(self.lobby.present()))
            if new_state != self.app_state:
                log.info("App-Zustand: %s → %s", self.app_state.value, new_state.value)
                self.app_state = new_state
        if self.lobby.version != self._sent_version:
            self._sent_version = self.lobby.version
            self.broadcast("lobby.state", self.state())
            # Warteschlangenplatz ändert sich für alle Zuschauer dahinter
            for pid in self.lobby.queue:
                self._welcome(pid)

    async def expire_loop(self) -> None:
        """Zwei Schonfristen: Nach grace_s macht ein laufendes Spiel ohne den Getrennten weiter (er bleibt in der
        Lobby und kann zurückkommen), nach lobby_grace_s verliert er auch Nummer und Farbe."""
        while True:
            await asyncio.sleep(1.0)
            self.expire_step(time.monotonic())

    def expire_step(self, now: float) -> None:
        for m in self.lobby.mark_away(now, self.cfg.grace_s):
            self._drop_from_game(m.pid)
        for m in self.lobby.expire(now, max(self.cfg.lobby_grace_s, self.cfg.grace_s)):
            if not m.away:
                self._drop_from_game(m.pid)
        self.flush()

    def _drop_from_game(self, pid: str) -> None:
        if self.runner is not None:
            self.runner.player_removed(pid)
        if self.tournament is not None:
            self.tournament.player_gone(pid)
            if self.runner is None:
                self._tournament_progress()
        if self.seating is not None:
            self.seating.remove(pid)
            self._seating_progress()
        self._evening_gone(pid)

    # --- Spiel starten / steuern ---------------------------------------------------------
    def start_game(self, pid: str) -> None:
        lobby = self.lobby
        lobby.check_start(pid)
        if self.runner is not None:
            raise LobbyError("running", "Es läuft schon ein Spiel.")
        entry = self.games[lobby.game]   # type: ignore[index]
        m = entry.manifest
        seated = lobby.seated()
        n = len(seated)
        tournament = m.tournament and m.max_players == 2 and 3 <= n <= 4
        if not m.supports_ai and any(mem.ai for mem in seated.values()):
            raise LobbyError("players", f"{m.name} hat keine KI. Bitte die KI-Plätze ausschalten.")
        if not tournament and not m.min_players <= n <= m.max_players:
            count = (f"genau {m.min_players}" if m.min_players == m.max_players
                     else f"{m.min_players} bis {m.max_players}")
            hint = "Schalte KI-Plätze aus oder lass Spieler den Tisch verlassen." if n > m.max_players \
                else "Setze eine KI auf einen freien Platz."
            raise LobbyError("players", f"{m.name} braucht {count} Spieler, besetzt sind {n} "
                                        f"(KI zählt mit). {hint}")
        humans = [mem for mem in seated.values() if not mem.ai]
        if offline := [mem.name for mem in humans if not mem.connected]:
            raise LobbyError("offline", f"Nicht verbunden: {', '.join(offline)}. Kurz warten oder unter "
                                        "„Spieler verwalten“ entfernen.")
        try:
            settings = m.settings_schema.model_validate(lobby.settings) if m.settings_schema else None
        except SettingsError:
            raise LobbyError("bad_settings", "Ungültige Spieleinstellungen.") from None
        slots = [PlayerSlot(mem.pid, mem.name, hex_to_rgb(mem.color or "#ffffff"), "S", mem.ai, number)
                 for number, mem in sorted(seated.items())]
        difficulty = {mem.pid: mem.difficulty for mem in seated.values() if mem.ai}
        lobby.locked = True
        lobby.version += 1
        self._start_entry(entry, settings, slots, difficulty)

    def _start_entry(self, entry: GameEntry, settings, slots: list[PlayerSlot], difficulty: dict[str, float]) -> None:
        """Ein Spiel starten: Turnier (2-Spieler-Spiel mit 3–4), direkt (Platz egal) oder über die Platzwahl."""
        m, n = entry.manifest, len(slots)
        two_player_group = m.max_players == 2 and 3 <= n <= 4
        if two_player_group and (m.tournament or self.evening is not None):
            mode = "ko" if self.evening is not None and n == 4 else "league"
            self.tournament = Tournament(m.id, m.name, slots, m.seats[2], mode=mode, rng=self._rng)   # type: ignore[arg-type]
            self._tour_entry, self._tour_settings = entry, settings
            log.info("Turnier %s (%s) mit %s", m.name, mode, ", ".join(s.name for s in slots))
            how = "K.-o. mit Spiel um Platz 3, 4 Partien" if mode == "ko" else \
                f"jeder gegen jeden, {len(self.tournament.matches)} Partien"
            self.broadcast("notice", {"text": f"{m.name}-Turnier: {how}", "level": "info"})
            self._tournament_progress()
            return
        if m.seat_mode == "none":
            for slot, seat in zip(slots, m.seats[n]):
                slot.seat = seat
            self._launch(entry, slots, settings, difficulty)
            return
        self.seating = Seating(m, slots, settings, difficulty)
        self._seat_entry = entry
        if self.status is not None:
            self.status.set_game(StatusContent(kind="scroll", text=f"{m.name} - bitte an die Plätze"))

    # --- Platzwahl (core/seating.py) ---------------------------------------------------
    def _seating_progress(self) -> None:
        """Nach jeder Änderung: starten, wenn alle stehen; abbrechen, wenn zu wenige übrig sind."""
        s = self.seating
        if s is None:
            return
        self.lobby.version += 1
        if len(s.slots) < s.manifest.min_players:
            self.broadcast("notice", {"text": "Zu wenige Spieler – zurück zur Auswahl.", "level": "warn"})
            self.cancel_seating()
            return
        members = self.lobby.members
        if s.done and all(h.pid in members and members[h.pid].connected for h in s.humans()):
            self.seating = None
            self._launch(self._seat_entry, s.slots, s.settings, s.ai_difficulty)   # type: ignore[arg-type]

    def cancel_seating(self) -> None:
        self.seating = None
        if self.evening is not None:             # Abbruch im Spieleabend beendet den Abend
            self._end_evening(None)
            return
        self.lobby.end_game()
        if self.status is not None:
            self.status.set_game(None)

    def _launch(self, entry: GameEntry, slots: list[PlayerSlot], settings, ai_difficulty: dict[str, float]) -> None:
        m = entry.manifest
        self.runner = GameRunner(entry, slots, settings, self, self.matrix, self.status, *self.size,
                                 ai_difficulty=ai_difficulty, audio=self.audio, margin=self.margin,
                                 records=self.records.variants(m.id))
        log.info("Starte %s mit %s (Seed %d)", m.name, ", ".join(f"{s.name}@{s.seat}" for s in slots),
                 self.runner.seed)
        self._runner_task = asyncio.create_task(self.runner.run())

    # --- Turnier (jeder gegen jeden, core/tournament.py) -----------------------------------
    def tournament_ready(self, pid: str) -> None:
        tour = self.tournament
        if tour is None:
            raise LobbyError("no_tournament", "Gerade läuft kein Turnier.")
        if self.runner is not None:              # doppelt getippt, die Partie läuft schon
            return
        m = tour.current
        if m is None or not m.has(pid):
            raise LobbyError("not_next", "Du spielst die nächste Partie nicht.")
        tour.set_ready(pid)
        self.lobby.version += 1
        self._maybe_start_match()

    def _maybe_start_match(self) -> None:
        """Startet die nächste Partie, sobald beide bereit und verbunden sind."""
        tour = self.tournament
        if tour is None or self.runner is not None or not tour.both_ready():
            return
        slots = tour.slots()
        if not all(self.lobby.members.get(s.pid) and self.lobby.members[s.pid].connected for s in slots if not s.is_ai):
            return
        tour.started()
        self.lobby.version += 1
        difficulty = {s.pid: self.lobby.members[s.pid].difficulty for s in slots if s.is_ai and s.pid in self.lobby.members}
        self._launch(self._tour_entry, slots, self._tour_settings, difficulty)   # type: ignore[arg-type]

    def _tournament_progress(self) -> None:
        """Nach einer Partie oder einer Aufgabe: nächste Paarung ansagen oder das Turnier beenden."""
        tour = self.tournament
        if tour is None or self.runner is not None:
            return
        self.lobby.version += 1
        active = [p for p in tour.players if p not in tour.gone]
        if tour.done or len(active) < 2:
            self._end_tournament(tour.final_result())
            return
        m = tour.current
        assert m is not None
        a, b = tour.players[m.a].name, tour.players[m.b].name
        sa, sb = tour.seats
        same = sa == sb                      # z. B. Pixelflug: beide an der Südkante
        if self.status is not None:
            pair = f"{a} gegen {b}" if same else f"{a} ({sa}) gegen {b} ({sb})"
            self.status.set_game(StatusContent(kind="scroll", text=f"{pair} - bitte bereit"))
        text = f"Nächste Partie: {a} gegen {b}, beide an {sa}" if same else f"Nächste Partie: {a} an {sa} gegen {b} an {sb}"
        self.broadcast("notice", {"text": text, "level": "info"})
        self._maybe_start_match()            # z. B. KI gegen KI

    def _end_tournament(self, final: GameResult | None) -> None:
        tour = self.tournament
        self.tournament = None
        if self.evening is not None:             # Turnier war ein Spiel des Abends
            self._evening_record(final)
            return
        self.lobby.end_game()
        self.app_state = AppState.LOBBY
        if self.status is not None:
            self.status.set_game(None)
        if final is None:
            log.info("Turnier abgebrochen")
            self.broadcast("game.over", {"result": None})
            self.broadcast("notice", {"text": "Das Turnier wurde abgebrochen.", "level": "warn"})
            return
        log.info("Turnier beendet: %s", final.text)
        assert tour is not None
        if self.status is not None:
            self.status.notify(StatusContent(kind="scroll", text=final.text), seconds=15)
        if self.audio is not None:
            self.audio.play("core/win")
        self.broadcast("tour.over", {"result": {**asdict(final), "names": {p: s.name for p, s in tour.players.items()}},
                                     "tournament": tour.state()})

    def abort_tournament(self) -> None:
        if self.tournament is None:
            return
        if self.runner is not None:
            self.runner.quit()                 # runner_finished(None) beendet dann das Turnier
        else:
            self._end_tournament(None)
            self.flush()

    async def stop_game(self) -> None:
        if self._runner_task is not None:
            self._runner_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._runner_task

    def remove_player(self, target: str, reason: str, by: str | None = None) -> None:
        """Tisch verlassen (reason "left") oder entfernen ("kicked", by = Host-pid oder None = Admin)."""
        member = self.lobby.leave(target) if reason == "left" else self.lobby.kick(by, target)
        if self.runner is not None:
            self.runner.player_left(target)
        if self.tournament is not None:
            self.tournament.player_gone(target)
            self._tournament_progress()
        if self.seating is not None:
            self.seating.remove(target)
            self._seating_progress()
        self._evening_gone(target)
        conn = self.conns.pop(target, None)   # vor dem Schließen austragen: kein "Verbindung verloren"
        if conn is not None:
            conn.send("bye", {"reason": reason})

            async def close_later() -> None:
                await conn.drain()
                await conn.close(CLOSE_LEFT)
            asyncio.ensure_future(close_later())
        if reason == "kicked" and not member.ai:
            self.broadcast("notice", {"text": f"{member.name} wurde entfernt", "level": "info"})
        self.flush()

    # --- Spieleabend (core/evening.py) --------------------------------------------------
    def evening_start(self, pid: str, game_ids: list[str]) -> None:
        lobby = self.lobby
        lobby._require_host(pid)
        if self.runner is not None or self.evening is not None:
            raise LobbyError("running", "Es läuft schon ein Spiel.")
        seated = lobby.seated()
        n = len(seated)
        entries = []
        for gid in game_ids:
            entry = self.games.get(gid)
            if entry is None or not eligible(entry, n):
                raise LobbyError("bad_game", f"{entry.manifest.name if entry else gid} passt nicht für {n} Spieler.")
            if not entry.manifest.supports_ai and any(mem.ai for mem in seated.values()):
                raise LobbyError("players", f"{entry.manifest.name} hat keine KI. Bitte die KI-Plätze ausschalten.")
            entries.append(entry)
        if not entries:
            raise LobbyError("no_game", "Bitte mindestens ein Spiel für den Abend auswählen.")
        if n < 2:
            raise LobbyError("players", "Für einen Spieleabend braucht es mindestens 2 Spieler (KI zählt mit).")
        if offline := [mem.name for mem in seated.values() if not mem.ai and not mem.connected]:
            raise LobbyError("offline", f"Nicht verbunden: {', '.join(offline)}. Kurz warten oder unter "
                                        "„Spieler verwalten“ entfernen.")
        slots = [PlayerSlot(mem.pid, mem.name, hex_to_rgb(mem.color or "#ffffff"), "S", mem.ai, number)
                 for number, mem in sorted(seated.items())]
        self.evening = Evening(entries, slots)
        lobby.locked = True
        lobby.version += 1
        log.info("Spieleabend: %s mit %s", ", ".join(e.manifest.name for e in entries), ", ".join(s.name for s in slots))
        self.broadcast("notice", {"text": f"Spieleabend mit {len(entries)} Spielen – los geht's mit "
                                          f"{entries[0].manifest.name}", "level": "info"})
        self.evening_next()

    def evening_next(self) -> None:
        """Nächstes Spiel des Abends starten (Spielleiter tippt „Nächstes Spiel“)."""
        ev = self.evening
        if ev is None or ev.playing or self.runner is not None:
            raise LobbyError("running", "Gerade läuft schon ein Spiel.")
        if ev.done:
            self._end_evening(ev.final_result())
            return
        entry = ev.current
        assert entry is not None
        members = self.lobby.members
        slots = [PlayerSlot(p.pid, members[p.pid].name, hex_to_rgb(members[p.pid].color or "#ffffff"), "S", p.is_ai,
                            members[p.pid].number or p.number)
                 for p in ev.players.values() if p.pid not in ev.gone and p.pid in members]
        m = entry.manifest
        difficulty = {p.pid: members[p.pid].difficulty for p in slots if p.is_ai}
        ev.started()
        self.lobby.version += 1
        self._start_entry(entry, m.settings_schema() if m.settings_schema else None, slots, difficulty)

    def _evening_record(self, result: GameResult | None) -> None:
        ev = self.evening
        if ev is None:
            return
        if result is None:                       # Spiel abgebrochen: der ganze Abend endet
            self._end_evening(None)
            return
        ev.record(result)
        self.app_state = AppState.LOBBY
        self.lobby.version += 1
        if ev.done:
            self._end_evening(ev.final_result())
            return
        lead = ev.standings()[0]
        if self.status is not None:
            self.status.set_game(StatusContent(kind="scroll", text=f"Spieleabend - {lead['name']} führt mit "
                                                                   f"{lead['points']:g} Punkten"))

    def _evening_gone(self, pid: str) -> None:
        ev = self.evening
        if ev is None:
            return
        ev.player_gone(pid)
        if not ev.playing and self.runner is None and self.tournament is None and ev.done:
            self._end_evening(ev.final_result())

    def abort_evening(self) -> None:
        if self.evening is None:
            return
        if self.runner is not None:
            self.runner.quit()                   # runner_finished(None) beendet dann den Abend
        elif self.tournament is not None:
            self.tournament = None
            self._end_evening(None)
        elif self.seating is not None:
            self.cancel_seating()
        else:
            self._end_evening(None)

    def _end_evening(self, final: GameResult | None) -> None:
        ev = self.evening
        self.evening = None
        self.lobby.end_game()
        self.app_state = AppState.LOBBY
        if self.status is not None:
            self.status.set_game(None)
        if final is None or ev is None:
            log.info("Spieleabend abgebrochen")
            self.broadcast("game.over", {"result": None})
            self.broadcast("notice", {"text": "Der Spieleabend wurde beendet.", "level": "warn"})
            return
        log.info("Spieleabend beendet: %s", final.text)
        if self.status is not None:
            self.status.notify(StatusContent(kind="scroll", text=final.text), seconds=15)
        if self.audio is not None:
            self.audio.play("core/win")
        self.broadcast("evening.over", {"result": {**asdict(final), "names": {p: s.name for p, s in ev.players.items()}},
                                        "evening": ev.state()})

    def _seat_action(self, pid: str, t: str, d) -> None:
        s = self.seating
        if s is None:
            if t == "seat.confirm":              # doppelt getippt, die Partie läuft schon
                return
            raise LobbyError("no_seating", "Gerade läuft keine Platzwahl.")
        if t == "seat.pick":
            s.pick(pid, d.seat)
        elif t == "seat.confirm":
            s.confirm(pid)
        else:
            self._require_host(pid)
            self.cancel_seating()
            return
        self._seating_progress()

    def _require_host(self, pid: str) -> None:
        if self.lobby.host != pid:
            raise LobbyError("not_host", "Das kann nur der Spielleiter.")

    # --- Verbindung -------------------------------------------------------------------
    async def handle(self, ws: WebSocket) -> None:
        await ws.accept()
        conn = Connection(ws)
        conn.start()
        ip = ws.client.host if ws.client else None
        agent = _short_agent(ws.headers.get("user-agent", ""))
        reason = "vom Server getrennt"
        try:
            env = Envelope.model_validate_json(await self._receive(ws))
            if env.t != "hello":
                conn.send("error", {"code": "no_hello", "msg": "Erste Nachricht muss hello sein."})
                return
            hello = Hello.model_validate(env.d)
            if hello.proto != PROTO:
                log.info("Alte Seite (Protokoll %s) von %s, %s", hello.proto, ip, agent)
                conn.send("error", {"code": "proto", "msg": f"Protokoll {PROTO} erwartet."})
                return
            try:
                member, new = self.lobby.join(hello.token, hello.name, hello.color, ip=ip, resume=hello.resume)
            except LobbyError as e:
                log.info("Abgewiesen (%s): %s, %s", e.code, ip, agent)
                conn.send("error", {"code": e.code, "msg": e.msg})
                return
            if (old := self.conns.get(member.pid)) is not None:
                await old.close(CLOSE_REPLACED)
            conn.pid = member.pid
            self.conns[member.pid] = conn
            how = "Neu" if new else "Wieder da" if hello.token and self.lobby.by_token(hello.token) else "Wieder da (Rückfrage)"
            log.info("%s: %s (%s, %s) von %s, %s%s", how, member.name, member.pid, member.role, ip, agent,
                     " – altes Token unbekannt" if new and hello.token else "")
            self._welcome(member.pid)
            self._sent_version = -1   # neuer Client braucht den Zustand sofort
            self.flush()
            if self.tournament is not None and self.runner is None:
                self._maybe_start_match()        # wartete die nächste Partie auf diesen Spieler?
            self._seating_progress()             # wartete die Platzwahl auf ihn?
            if self.runner is not None:
                if member.pid in self.runner.players:
                    self.runner.player_reconnected(member.pid)
                elif self.runner.last_spectate is not None:
                    conn.send("game.spectate", self.runner.last_spectate)
            while True:
                self.dispatch(conn, await self._receive(ws))
        except (WebSocketDisconnect, TimeoutError, ValidationError) as e:
            reason = f"Code {e.code}" if isinstance(e, WebSocketDisconnect) else type(e).__name__
        finally:
            if conn.pid is not None and self.conns.get(conn.pid) is conn:
                m = self.lobby.members.get(conn.pid)
                log.info("Getrennt: %s (%s) von %s, %s", m.name if m else "?", conn.pid, ip, reason)
                del self.conns[conn.pid]
                self.lobby.disconnect(conn.pid, time.monotonic())
                if self.runner is not None:
                    self.runner.player_disconnected(conn.pid)
                self.flush()
            await conn.drain()        # bereits eingereihte Fehlermeldungen noch senden lassen
            await conn.stop()
            with contextlib.suppress(Exception):
                await ws.close()

    async def _receive(self, ws: WebSocket) -> str:
        return await asyncio.wait_for(ws.receive_text(), timeout=self.cfg.heartbeat_timeout_s)

    def dispatch(self, conn: Connection, text: str) -> None:
        pid = conn.pid
        assert pid is not None
        try:
            env = Envelope.model_validate_json(text)
        except ValidationError:
            conn.send("error", {"code": "bad_msg", "msg": "Ungültige Nachricht."})
            return
        if env.t == "in":
            if self.runner is not None:
                self.runner.input(pid, env.d)
            return
        model = MODELS.get(env.t)
        if model is None or env.t == "hello":
            conn.send("error", {"code": "unknown", "msg": f"Unbekannter Typ {env.t}", "re": env.id})
            return
        try:
            d = model.model_validate(env.d)
        except ValidationError:
            conn.send("error", {"code": "bad_msg", "msg": f"Ungültige Daten für {env.t}", "re": env.id})
            return
        lobby = self.lobby
        try:
            busy = (self.runner is not None or self.tournament is not None or self.seating is not None
                    or self.evening is not None)
            if busy and env.t.startswith("lobby.") and env.t not in (
                    "lobby.set_name", "lobby.leave", "lobby.kick"):
                raise LobbyError("running", "Während eines Spiels geht das nicht.")
            match env.t:
                case "ping":
                    conn.send("pong", {"c": d.c, "s": time.time() * 1000})
                case "lobby.set_name":
                    lobby.set_name(pid, d.name)
                case "lobby.set_color":
                    lobby.set_color(pid, d.color)
                case "lobby.set_number":
                    lobby.set_number(pid, d.number)
                case "lobby.swap":
                    other, done = lobby.ask_swap(pid, d.number)
                    me = lobby.members[pid]
                    if done:
                        self.broadcast("notice", {"text": f"{me.name} und {other.name} haben die Plätze getauscht",
                                                  "level": "info"})
                    else:
                        self.send(other.pid, "swap.ask", {"pid": pid, "name": me.name, "color": me.color,
                                                          "number": me.number, "yours": other.number})
                        conn.send("notice", {"text": f"Anfrage an {other.name} gesendet", "level": "info"})
                case "lobby.swap_answer":
                    asker = lobby.answer_swap(pid, d.pid, d.accept)
                    me = lobby.members[pid]
                    if d.accept:
                        self.broadcast("notice", {"text": f"{asker.name} und {me.name} haben die Plätze getauscht",
                                                  "level": "info"})
                    else:
                        self.send(asker.pid, "notice", {"text": f"{me.name} möchte lieber nicht tauschen",
                                                        "level": "info"})
                case "lobby.select_game":
                    if lobby.select_game(pid, d.game, d.settings):
                        name = self.games[d.game].manifest.name
                        self.broadcast("notice", {"text": f"{name} geht nur ohne Computer. Die Computer-Spieler "
                                                          "wurden entfernt.", "level": "info"})
                case "lobby.set_ai":
                    lobby.set_ai(pid, d.number, d.enabled, d.difficulty)
                case "lobby.set_host":
                    lobby.set_host(pid, d.pid)
                case "lobby.start":
                    self.start_game(pid)
                case "lobby.leave":
                    self.remove_player(pid, "left")
                    return
                case "lobby.kick":
                    self.remove_player(d.pid, "kicked", by=pid)
                case "game.pause":
                    self._require_host(pid)
                    if self.runner is not None:
                        member = self.lobby.members.get(pid)
                        self.runner.toggle_pause(member.name if member else None)
                case "game.quit":
                    self._require_host(pid)
                    if self.seating is not None:
                        self.cancel_seating()
                    elif self.evening is not None and self.runner is None and self.tournament is None:
                        self._end_evening(None)
                    elif self.tournament is not None:
                        self.abort_tournament()
                    elif self.runner is not None:
                        self.runner.quit()
                case "evening.start":
                    self.evening_start(pid, d.games)
                case "evening.next":
                    self._require_host(pid)
                    self.evening_next()
                case "evening.end":
                    self._require_host(pid)
                    self.abort_evening()
                case "seat.pick" | "seat.confirm" | "seat.cancel":
                    self._seat_action(pid, env.t, d)
                case "tour.ready":
                    self.tournament_ready(pid)
        except LobbyError as e:
            conn.send("error", {"code": e.code, "msg": e.msg, "re": env.id})
        self.flush()


def _short_agent(ua: str) -> str:
    """Gerät und Browser grob aus dem User-Agent, für das Log (z. B. „Android 10; K, Chrome 130“)."""
    dev = re.search(r"\((?:Linux; )?(Android [\d.]+(?:; [^;)]+)?|iPhone|iPad|Windows[^;)]*|Macintosh|X11)", ua)
    br = re.search(r"(SamsungBrowser|Firefox|FxiOS|CriOS|EdgA|Edg|Chrome|Version)/(\d+)", ua)
    name = {"Version": "Safari", "CriOS": "Chrome iOS", "FxiOS": "Firefox iOS", "EdgA": "Edge"}.get(br.group(1), br.group(1)) if br else "?"
    return f"{dev.group(1) if dev else '?'}, {name} {br.group(2) if br else ''}".strip()


def create_router(hub: PlayerHub) -> APIRouter:
    router = APIRouter()

    @router.websocket("/ws")
    async def player_ws(ws: WebSocket) -> None:
        await hub.handle(ws)

    return router
