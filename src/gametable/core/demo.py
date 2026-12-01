"""Spiele-Demo im Leerlauf (ARCHITECTURE.md 6.8): Steht der Tisch lange leer, stellt er die Spiele vor.

Nur wenn niemand am Tisch ist. Jedes Spiel mit KI läuft kurz mit KI-Spielern, dazwischen die normalen
Animationen. Ohne Ton, ohne Rekorde, ohne Handys. Sobald sich jemand anmeldet, endet die Demo sofort.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Callable

from gametable.core.appstate import AppState
from gametable.core.lobby import PALETTE, hex_to_rgb
from gametable.core.runner import GameRunner
from gametable.display.status import StatusContent
from gametable.games.api import GameManifest, GameResult, PlayerSlot
from gametable.games.registry import GameEntry

log = logging.getLogger(__name__)

CHECK_S = 1.0
DEMO_DIFFICULTY = 0.85                     # die KI soll gut aussehen


class _NoOutput:
    """RunnerOutput ohne Handys."""

    def send(self, pid: str, t: str, d: dict | None = None) -> None:
        pass

    def broadcast(self, t: str, d: dict | None = None) -> None:
        pass

    def send_spectators(self, t: str, d: dict | None = None) -> None:
        pass

    def runner_state(self, state: AppState) -> None:
        pass

    def runner_finished(self, result: GameResult | None) -> None:
        pass


def demo_games(games: dict[str, GameEntry]) -> list[GameEntry]:
    """Alle Spiele, die sich mit KI allein zeigen lassen (die Pixel-Leinwand also nicht)."""
    return [g for g in games.values() if g.manifest.supports_ai]


def demo_slots(m: GameManifest) -> list[PlayerSlot]:
    n = m.max_players
    return [PlayerSlot(f"demo{i}", f"KI {i + 1}", hex_to_rgb(PALETTE[i]), seat, True, i + 1)
            for i, seat in enumerate(m.seats[n])]


class DemoPlayer:
    def __init__(self, hub, duration_s: float, gap_s: float, enabled: bool, wait_min: float,
                 hint: Callable[[], str] = lambda: "gametable.local") -> None:
        self.hub = hub
        self.duration_s, self.gap_s = duration_s, gap_s
        self.enabled, self.wait_min = enabled, wait_min
        self.hint = hint
        self.current: str | None = None    # Name des gerade gezeigten Spiels
        self.show_now = False              # Admin: „Jetzt zeigen“
        self._idle_since: float | None = None
        self._next = 0

    @property
    def idle(self) -> bool:
        hub = self.hub
        return hub.app_state == AppState.ATTRACT and hub.runner is None and hub.tournament is None and hub.seating is None

    def state(self) -> dict:
        return {"enabled": self.enabled, "wait_min": self.wait_min, "showing": self.current,
                "games": [g.manifest.name for g in demo_games(self.hub.games)]}

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(CHECK_S)
            if not self.idle:
                self._idle_since = None
                self.show_now = False
                continue
            now = time.monotonic()
            if self._idle_since is None:
                self._idle_since = now
            due = self.enabled and now - self._idle_since >= self.wait_min * 60
            if due or self.show_now:
                await self._sequence()

    async def _sequence(self) -> None:
        """Spiel, Animationen, nächstes Spiel – bis jemand kommt oder die Demo abgeschaltet wird."""
        games = demo_games(self.hub.games)
        self.show_now = False
        once = not self.enabled                # „Jetzt zeigen“ bei abgeschalteter Demo: einmal durch
        for i in range(len(games) if once else 1_000_000):
            entry = games[self._next % len(games)]
            self._next += 1
            await self._show(entry)
            if not self.idle or (not self.enabled and not once):
                return
            end = time.monotonic() + self.gap_s
            while self.idle and time.monotonic() < end:
                await asyncio.sleep(0.2)
            if not self.idle:
                return

    async def _show(self, entry: GameEntry) -> None:
        hub, m = self.hub, entry.manifest
        slots = demo_slots(m)
        settings = m.settings_schema() if m.settings_schema else None
        r = GameRunner(entry, slots, settings, _NoOutput(), hub.matrix, None, *hub.size,
                       ai_difficulty={s.pid: DEMO_DIFFICULTY for s in slots}, audio=None, margin=hub.margin,
                       seed=random.randrange(2**31))
        self.current = m.name
        hub.demo_active = True
        if hub.status is not None:
            hub.status.set_game(StatusContent(kind="scroll", text=f"{m.name} - jetzt mitspielen: {self.hint()}"))
        log.info("Demo: %s", m.name)
        try:
            r.game.start()
            period = 1 / m.tick_hz
            end = time.monotonic() + self.duration_s
            next_t = time.monotonic()
            while self.idle and time.monotonic() < end and r.result is None:
                next_t += period
                r.tick(period)
                await asyncio.sleep(max(0.0, next_t - time.monotonic()))
        except Exception:
            log.exception("Demo %s abgestürzt", m.id)
        finally:
            self.current = None
            hub.demo_active = False
            if hub.status is not None:
                hub.status.set_game(None)
