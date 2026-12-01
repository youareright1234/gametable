import asyncio

from gametable.config import LobbyConfig
from gametable.core import demo as demo_mod
from gametable.core.appstate import AppState
from gametable.core.demo import DemoPlayer, demo_games, demo_slots
from gametable.core.lobby import Lobby
from gametable.games.registry import discover
from gametable.web.ws_player import PlayerHub


class Status:
    def __init__(self):
        self.games = []

    def set_game(self, content):
        self.games.append(content)


class Matrix:
    def __init__(self):
        self.frames = 0

    def show(self, frame):
        self.frames += 1


def make(enabled=True, wait_min=15.0, duration=0.1, gap=0.0):
    hub = PlayerHub(Lobby(), LobbyConfig(), discover())
    hub.status, hub.matrix = Status(), Matrix()
    return hub, DemoPlayer(hub, duration, gap, enabled, wait_min)


def test_all_games_with_ai_are_shown_but_not_the_canvas():
    names = {g.manifest.id for g in demo_games(discover())}
    assert names == {"pong", "ledtris", "snake", "reaction", "turmbau", "pixelangriff", "pixelflug", "airhockey"}


def test_demo_slots_use_every_seat_with_unique_numbers():
    for g in demo_games(discover()):
        slots = demo_slots(g.manifest)
        assert len(slots) == g.manifest.max_players and all(s.is_ai for s in slots)
        assert [s.seat for s in slots] == list(g.manifest.seats[g.manifest.max_players])   # Pixelflug: beide an S
        assert len({s.number for s in slots}) == len(slots)


def test_show_runs_game_title_on_status_no_side_effects():
    hub, d = make()
    entry = hub.games["snake"]
    asyncio.run(d._show(entry))
    assert hub.matrix.frames > 0 and not hub.demo_active and d.current is None
    assert "Snake" in hub.status.games[0].text and "gametable.local" in hub.status.games[0].text
    assert hub.status.games[-1] is None                     # Grundanzeige zurück
    assert hub.records.best == {} and hub.last_tick_stats is None


def test_every_demo_game_runs():
    for g in demo_games(discover()):
        hub, d = make(duration=0.15)
        asyncio.run(d._show(g))
        assert hub.matrix.frames > 0, g.manifest.id


def test_join_ends_demo_at_once():
    async def main():
        hub, d = make(duration=30)
        task = asyncio.create_task(d._show(hub.games["pong"]))
        await asyncio.sleep(0.1)
        assert hub.demo_active and d.current == "Pong"
        hub.app_state = AppState.LOBBY                      # jemand hat sich angemeldet
        await asyncio.wait_for(task, 1)
        assert not hub.demo_active

    asyncio.run(main())


def test_waits_until_table_stood_empty_long_enough(monkeypatch):
    async def main():
        monkeypatch.setattr(demo_mod, "CHECK_S", 0.01)
        hub, d = make(wait_min=0.001, duration=0.01)            # 60 ms
        seen = []
        d._sequence = lambda: seen.append(1) or asyncio.sleep(0)
        task = asyncio.create_task(d.loop())
        await asyncio.sleep(0.03)
        assert not seen
        await asyncio.sleep(0.1)
        task.cancel()
        assert seen

    asyncio.run(main())


def test_disabled_never_starts_but_show_now_does(monkeypatch):
    async def main():
        monkeypatch.setattr(demo_mod, "CHECK_S", 0.01)
        hub, d = make(enabled=False, wait_min=0.0001)
        seen = []
        d._sequence = lambda: seen.append(1) or setattr(d, "show_now", False) or asyncio.sleep(0)
        task = asyncio.create_task(d.loop())
        await asyncio.sleep(0.05)
        assert not seen
        d.show_now = True
        await asyncio.sleep(0.05)
        task.cancel()
        assert seen

    asyncio.run(main())


def test_no_demo_while_people_are_at_the_table():
    hub, d = make()
    assert d.idle
    hub.app_state = AppState.LOBBY
    assert not d.idle
