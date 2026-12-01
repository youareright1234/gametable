import asyncio

import pytest

from gametable.config import LobbyConfig
from gametable.core import runner as runner_mod
from gametable.core.lobby import Lobby
from gametable.core.tournament import Tournament, schedule
from gametable.games.api import GameResult, PlayerSlot
from gametable.games.registry import discover
from gametable.web.ws_player import PlayerHub


def slots(n):
    return [PlayerSlot(p, p.upper(), (10 * i, 0, 0), s, False) for i, (p, s) in enumerate(zip("abcd", "SNWE"[:n]))]


def test_schedule_every_pair_once_and_nobody_three_times_in_a_row():
    for n in (3, 4):
        pids = list("abcd"[:n])
        games = schedule(pids)
        pairs = {frozenset(g) for g in games}
        assert len(games) == n * (n - 1) // 2 == len(pairs)
        assert all(not set(games[i]) & set(games[i + 1]) & set(games[i + 2]) for i in range(len(games) - 2))
    games = schedule(list("abcd"))
    assert not set(games[0]) & set(games[1])                          # innerhalb einer Runde getrennt
    for n, lo, hi in ((3, 1, 1), (4, 1, 2)):                        # Seiten möglichst ausgeglichen
        g = schedule(list("abcd"[:n]))
        assert all(lo <= sum(x[0] == p for x in g) <= hi for p in "abcd"[:n])


def finish(t, winner, scores):
    m = t.current
    t.started()
    t.record(GameResult([winner] if winner else [], "", scores))
    return m


def test_ready_needs_both_players_of_next_match():
    t = Tournament("ledtris", "LEDtris", slots(3), ("N", "S"))
    m = t.current
    third = next(p for p in "abc" if not m.has(p))
    assert not t.set_ready(third)
    assert not t.set_ready(m.a) and t.set_ready(m.b)
    a, b = t.slots()
    assert (a.pid, a.seat, b.pid, b.seat) == (m.a, "N", m.b, "S")


def test_table_ranks_by_wins_then_points_and_final_result():
    t = Tournament("ledtris", "LEDtris", slots(3), ("N", "S"))
    results = {frozenset("ab"): ("a", {"a": 30, "b": 10}), frozenset("bc"): ("b", {"b": 50, "c": 0}),
               frozenset("ac"): (None, {"a": 20, "c": 20})}
    while not t.done:
        m = t.current
        w, sc = results[frozenset((m.a, m.b))]
        finish(t, w, sc)
    table = t.table()
    assert [r["pid"] for r in table] == ["b", "a", "c"]               # b: 1 Sieg, 60 P.; a: 1 Sieg, 50 P.
    assert table[1]["draws"] == 1 and table[2]["losses"] == 1
    r = t.final_result()
    assert r.winners == ["b"] and r.text == "B gewinnt das Turnier (1 Sieg)" and r.ranking == ["b", "a", "c"]


def test_leaving_forfeits_open_matches_but_not_the_running_one():
    t = Tournament("ledtris", "LEDtris", slots(4), ("N", "S"))
    running = t.current
    t.started()
    t.player_gone(running.a)
    assert not running.done                                       # entscheidet das Spiel selbst
    t.record(GameResult([running.b], "", {running.a: 3, running.b: 9}))
    forfeits = [m for m in t.matches if m.forfeit]
    assert len(forfeits) == 2 and all(m.winner != running.a for m in forfeits)
    assert t.table()[-1]["pid"] == running.a and t.table()[-1]["gone"]


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(runner_mod, "COUNTDOWN_S", 0.05)
    monkeypatch.setattr(runner_mod, "RESULTS_S", 0.05)


def test_hub_runs_a_3_player_ledtris_tournament(fast):
    async def main():
        lobby = Lobby()
        hub = PlayerHub(lobby, LobbyConfig(), discover())
        sent = []
        hub.broadcast = lambda t, d=None, exclude=None: sent.append((t, d))   # type: ignore[method-assign]
        [lobby.join(None, n) for n in ("Anna", "Ben", "Cleo")]
        host = lobby.host
        lobby.select_game(host, "ledtris", {"minutes": 2})
        hub.start_game(host)
        tour = hub.tournament
        assert tour is not None and len(tour.matches) == 3 and hub.runner is None
        assert hub.state()["tournament"]["current"] == 0
        played = 0
        while hub.tournament is not None:
            m = tour.current
            hub.tournament_ready(m.a)
            assert hub.runner is None
            hub.tournament_ready(m.b)
            r = hub.runner
            assert r is not None and {p.seat for p in r.players.values()} == {"W", "E"}
            while r.game.result() is None and r.state.value != "playing":
                await asyncio.sleep(0.01)
            r.game.boards[m.a].score = 5
            r.game.on_player_left(m.b)                             # m.b gibt auf → m.a gewinnt
            while hub.runner is r:
                await asyncio.sleep(0.01)
            played += 1
        assert played == 3
        over = [d for t, d in sent if t == "tour.over"]
        assert over and len(over[0]["result"]["ranking"]) == 3
        assert not lobby.locked                                    # Lobby wieder offen

    asyncio.run(main())


def test_hub_abort_ends_tournament(fast):
    async def main():
        lobby = Lobby()
        hub = PlayerHub(lobby, LobbyConfig(), discover())
        sent = []
        hub.broadcast = lambda t, d=None, exclude=None: sent.append((t, d))   # type: ignore[method-assign]
        [lobby.join(None, n) for n in ("Anna", "Ben", "Cleo", "Dora")]
        lobby.select_game(lobby.host, "ledtris", {})
        hub.start_game(lobby.host)
        assert len(hub.tournament.matches) == 6
        hub.abort_tournament()
        assert hub.tournament is None and ("game.over", {"result": None}) in sent

    asyncio.run(main())
