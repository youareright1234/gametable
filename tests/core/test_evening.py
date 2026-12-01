import asyncio
import random

import pytest

from gametable.config import LobbyConfig
from gametable.core import runner as runner_mod
from gametable.core.evening import Evening, eligible, place_points
from gametable.core.lobby import Lobby, LobbyError
from gametable.core.tournament import Tournament
from gametable.games.api import GameResult, PlayerSlot
from gametable.games.registry import discover
from gametable.web.ws_player import PlayerHub


def slots(n):
    return [PlayerSlot(p, p.upper(), (10 * i, 0, 0), "S", False, i + 1) for i, p in enumerate("abcd"[:n])]


def test_place_points_with_shared_first_place():
    r = GameResult(["a"], "", {}, ["a", "b", "c", "d"])
    assert place_points(r, list("abcd")) == {"a": 4, "b": 2, "c": 1, "d": 0}
    assert place_points(GameResult(["a"], "", {}, ["a", "c", "b"]), list("abc")) == {"a": 4, "c": 2, "b": 0}
    tie = place_points(GameResult(["a", "b"], "", {}, ["a", "b", "c", "d"]), list("abcd"))
    assert tie == {"a": 3, "b": 3, "c": 1, "d": 0}                      # (4 + 2) / 2
    assert place_points(GameResult(["b"], "", {"a": 1}, []), list("ab")) == {"b": 4, "a": 0}


def test_eligible_games():
    games = discover()
    assert not eligible(games["pixel"], 3)                               # kein Gewinner
    assert eligible(games["ledtris"], 4) and eligible(games["ledtris"], 3)   # als Turnier
    assert eligible(games["pong"], 4) and not eligible(games["reaction"], 1)


def test_evening_totals_standings_and_winner():
    games = discover()
    ev = Evening([games["pong"], games["snake"]], slots(3))
    ev.record(GameResult(["a"], "Pong", {}, ["a", "b", "c"]))
    assert not ev.done and ev.current is games["snake"]
    ev.record(GameResult(["b"], "Snake", {}, ["b", "c", "a"]))
    assert ev.done
    table = ev.standings()
    assert [(r["pid"], r["points"]) for r in table] == [("b", 6), ("a", 4), ("c", 2)]   # 2 + 4, 4 + 0, 0 + 2
    assert ev.final_result().winners == ["b"]


def test_equal_totals_share_the_evening():
    ev = Evening([discover()["pong"]] * 2, slots(2))
    ev.record(GameResult(["a"], "", {}, ["a", "b"]))
    ev.record(GameResult(["b"], "", {}, ["b", "a"]))
    table = ev.standings()
    assert table[0]["rank"] == table[1]["rank"] == 1
    r = ev.final_result()
    assert sorted(r.winners) == ["a", "b"] and "unentschieden" in r.text


def test_player_leaving_gets_nothing_more_and_two_needed():
    ev = Evening([discover()["pong"]] * 3, slots(3))
    ev.player_gone("c")
    ev.record(GameResult(["a"], "", {}, ["a", "c", "b"]))
    assert ev.totals == {"a": 4, "b": 0, "c": 0}                        # c zählt nicht mehr mit (2 Spieler: 4/0)
    ev.player_gone("b")
    assert ev.done


def test_knockout_bracket_gives_full_ranking():
    t = Tournament("ledtris", "LEDtris", slots(4), ("W", "E"), mode="ko", rng=random.Random(1))
    assert [m.label for m in t.matches] == ["Halbfinale", "Halbfinale"]
    semis = list(t.matches)
    for m in semis:
        t.started()
        t.record(GameResult([m.a], "", {m.a: 5, m.b: 1}))
    assert len(t.matches) == 4 and t.matches[2].label == "Finale"
    final, third = t.matches[2], t.matches[3]
    assert {final.a, final.b} == {semis[0].a, semis[1].a} and {third.a, third.b} == {semis[0].b, semis[1].b}
    t.started()
    t.record(GameResult([final.b], "", {}))
    t.started()
    t.record(GameResult([], "", {}))                                   # Unentschieden: Los entscheidet
    assert t.done
    r = t.final_result()
    assert r.ranking[:2] == [final.b, final.a] and len(set(r.ranking)) == 4 and third.winner in r.ranking[2:]


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(runner_mod, "COUNTDOWN_S", 0.05)
    monkeypatch.setattr(runner_mod, "RESULTS_S", 0.05)
    monkeypatch.setattr(runner_mod, "GO_FRAMES", 0)


def test_hub_runs_a_whole_evening_with_a_knockout(fast):
    async def main():
        lobby = Lobby()
        hub = PlayerHub(lobby, LobbyConfig(), discover())
        sent = []
        hub.broadcast = lambda t, d=None, exclude=None: sent.append((t, d))   # type: ignore[method-assign]
        for n in ("Anna", "Ben", "Cleo", "Dora"):
            lobby.join(None, n)
        host = lobby.host
        with pytest.raises(LobbyError):
            hub.evening_start(host, ["pixel"])
        hub.evening_start(host, ["turmbau", "ledtris"])
        ev = hub.evening
        assert ev is not None and hub.runner is not None               # Turmbau startet direkt (Platz egal)
        hub.runner.game.ended = GameResult(["p1"], "Anna gewinnt", {}, ["p1", "p2", "p3", "p4"])
        while hub.runner is not None:
            await asyncio.sleep(0.01)
        assert ev.totals["p1"] == 4 and not ev.playing and hub.app_state.value == "lobby"
        assert hub.state()["evening"]["next"] == "LEDtris"
        hub.evening_next()
        tour = hub.tournament
        assert tour is not None and tour.mode == "ko"
        while hub.tournament is not None:
            m = tour.current
            hub.tournament_ready(m.a)
            hub.tournament_ready(m.b)
            r = hub.runner
            while r.state.value != "playing":
                await asyncio.sleep(0.01)
            r.game.on_player_left(m.b)                                  # m.a gewinnt
            while hub.runner is r:
                await asyncio.sleep(0.01)
        assert hub.evening is None and not lobby.locked
        over = [d for t, d in sent if t == "evening.over"]
        assert over and len(over[0]["evening"]["results"]) == 2
        assert sum(over[0]["evening"]["standings"][i]["points"] for i in range(4)) == 14   # 7 + 7

    asyncio.run(main())


def test_host_can_end_the_evening_between_games(fast):
    async def main():
        lobby = Lobby()
        hub = PlayerHub(lobby, LobbyConfig(), discover())
        sent = []
        hub.broadcast = lambda t, d=None, exclude=None: sent.append((t, d))   # type: ignore[method-assign]
        for n in ("Anna", "Ben"):
            lobby.join(None, n)
        hub.evening_start(lobby.host, ["turmbau", "turmbau"])
        hub.runner.game.ended = GameResult(["p1"], "", {}, ["p1", "p2"])
        while hub.runner is not None:
            await asyncio.sleep(0.01)
        hub.abort_evening()
        assert hub.evening is None and ("game.over", {"result": None}) in sent and not lobby.locked

    asyncio.run(main())


def test_pixelflug_tournament_both_stand_south(fast):
    """Pixelflug mit 3 Spielern: Turnier, beide Spieler einer Partie an der Südkante (3.1h)."""
    async def main():
        lobby = Lobby()
        hub = PlayerHub(lobby, LobbyConfig(), discover())
        sent = []
        hub.broadcast = lambda t, d=None, exclude=None: sent.append((t, d))   # type: ignore[method-assign]
        for n in ("Anna", "Ben", "Cleo"):
            lobby.join(None, n)
        lobby.select_game(lobby.host, "pixelflug")
        hub.start_game(lobby.host)
        tour = hub.tournament
        assert tour is not None and tour.seats == ("S", "S") and len(tour.matches) == 3
        notes = [d["text"] for t, d in sent if t == "notice"]
        assert any("beide an S" in n for n in notes)
        m = tour.current
        hub.tournament_ready(m.a)
        hub.tournament_ready(m.b)
        assert hub.runner is not None and {p.seat for p in hub.runner.players.values()} == {"S"}
        hub.abort_tournament()

    asyncio.run(main())
