import random
import time

from gametable.core.runner import GameRunner, RunnerContext
from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import Canvas
from gametable.games.api import FieldRect, PlayerSlot
from gametable.games.reaction.game import (COLLECT_S, EARLY_RGB, EXPAND_S, GO_RGB, GO_TIMEOUT, RESULT_S, Reaction,
                                           ReactionSettings)
from gametable.games.registry import discover

RED, BLUE, GREEN = (255, 0, 0), (0, 0, 255), (0, 255, 0)


class Out:
    def send(self, *a):
        pass

    def broadcast(self, *a):
        pass

    def send_spectators(self, *a):
        pass

    def runner_state(self, s):
        pass

    def runner_finished(self, r):
        pass


def make_game(n=2, seed=1, **settings):
    players = [PlayerSlot("a", "Anna", RED, "S", False, 1), PlayerSlot("b", "Ben", BLUE, "N", False, 2),
               PlayerSlot("c", "Cleo", GREEN, "W", False, 3)][:n]
    ctx = RunnerContext(14, 11, FieldRect(14, 11, 0, 0), random.Random(seed),
                        {p.pid: SEAT_GEOMETRY[p.seat] for p in players}, None)
    g = Reaction(ctx, players, ReactionSettings(**settings))
    g.start()
    return g


def tick(g, dt=1 / 30):
    g.update(dt)
    g.ctx.now += dt


def to_go(g):
    while g.phase != "go":
        tick(g)


def test_table_lights_up_after_random_wait_and_phone_is_not_told():
    g = make_game()
    assert g.phase == "wait" and 2.0 <= g.timer <= 6.0
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(0, 0) == (0, 0, 0)
    to_go(g)
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(0, 0) == GO_RGB and c.get(13, 10) == GO_RGB
    assert g.player_view("a")["phase"] == "wait"                   # Handy verrät nichts


def test_first_press_wins_after_collect_window():
    g = make_game()
    to_go(g)
    tick(g), tick(g), tick(g), tick(g), tick(g), tick(g)           # + der Takt des Aufleuchtens = 233 ms
    g.on_input("a", {"press": 1})
    assert g.phase == "go" and g.winner is None                    # noch im Sammelfenster
    for _ in range(int(COLLECT_S * 30) + 2):
        tick(g)
    assert g.phase == "result" and g.winner == "a" and g.points == {"a": 1, "b": 0}
    assert 220 < g.player_view("a")["ms"] < 245


def test_slow_wifi_is_compensated_by_ping():
    g = make_game()
    to_go(g)
    for _ in range(9):
        tick(g)                                                    # 333 ms nach dem Aufleuchten
    g.on_input("a", {"press": 1, "rtt": 0})                        # 333 ms, gutes WLAN
    tick(g)
    g.on_input("b", {"press": 1, "rtt": 200})                      # kommt später, aber 200 ms Ping: 266 ms
    for _ in range(6):
        tick(g)
    assert g.winner == "b"


def test_input_age_counts_real_arrival_not_the_tick():
    g = make_game()
    to_go(g)
    for _ in range(9):
        tick(g)
    g.ctx.input_age = 0.03                                         # kam 30 ms vor diesem Tick an
    g.on_input("a", {"press": 1})
    assert 290 < g.presses["a"] < 315


def test_false_start_costs_point_and_locks_round():
    g = make_game()
    g.on_input("a", {"press": 1})
    assert g.points["a"] == -1 and "a" in g.locked and g.phase == "wait"
    g.on_input("a", {"press": 1})
    assert g.points["a"] == -1                                     # nur einmal
    c = Canvas(14, 11)
    g.render(c)
    assert c.get_lamp(1) == EARLY_RGB                              # rotes Spielerfeld
    to_go(g)
    g.on_input("a", {"press": 1})
    assert not g.presses


def test_all_early_or_nobody_voids_round():
    g = make_game()
    g.on_input("a", {"press": 1})
    g.on_input("b", {"press": 1})
    assert g.phase == "result" and g.winner is None
    g = make_game()
    to_go(g)
    for _ in range(int(GO_TIMEOUT * 30) + 2):
        tick(g)
    assert g.phase == "result" and g.winner is None and g.points == {"a": 0, "b": 0}
    assert g.player_view("a")["winner"] is None


def test_game_ends_after_rounds_with_ranking():
    g = make_game(3, rounds=5)
    for i in range(5):
        to_go(g)
        g.on_input("b" if i < 3 else "a", {"press": 1})
        while g.phase != "result":
            tick(g)
        if i < 4:
            while g.phase == "result":
                tick(g)
    for _ in range(int(RESULT_S * 30) + 2):
        tick(g)
    r = g.result()
    assert r.winners == ["b"] and r.ranking[:2] == ["b", "a"] and r.scores == {"a": 2, "b": 3, "c": 0}
    assert "Ben gewinnt mit 3 Punkten" in r.text and "Bestzeit" in r.text


def test_status_scores_and_bar():
    g = make_game()
    st = g.status_view()
    assert st.scores == ("0", "0", "", "") and 0.8 < st.bar < 1


def test_ai_levels_and_runner_match():
    colors = {"N": RED, "E": GREEN, "S": BLUE, "W": (255, 255, 0)}
    players = [PlayerSlot(s.lower(), f"KI {s}", colors[s], s, True) for s in "NS"]
    r = GameRunner(discover()["reaction"], players, ReactionSettings(rounds=15), Out(), None, None, 14, 11, seed=3,
                   ai_difficulty={"n": 0.2, "s": 0.85})
    r.game.start()
    times = []
    for _ in range(30 * 200):
        t0 = time.perf_counter()
        r.tick(1 / 30)
        times.append(time.perf_counter() - t0)
        if r.result is not None:
            break
    assert r.result is not None and r.result.scores["s"] > r.result.scores["n"]   # schwer schlägt leicht
    assert sorted(times)[int(len(times) * 0.95)] < 0.02


def test_square_waits_in_center_then_spreads_in_winner_color():
    g = make_game()
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(5, 4) != (0, 0, 0) and c.get(8, 6) != (0, 0, 0)     # Viereck 4 × 3 in der Mitte
    assert c.get(4, 5) == (0, 0, 0) and c.get(6, 3) == (0, 0, 0)
    to_go(g)
    g.on_input("a", {"press": 1})
    while g.phase != "result":
        tick(g)
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(6, 5) == RED and c.get(0, 0) == (0, 0, 0)            # beginnt als Viereck in Spielerfarbe
    for _ in range(int(EXPAND_S * 30) // 2):
        tick(g)
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(3, 5) == RED and c.get(0, 0) == (0, 0, 0)            # wächst nach außen
    for _ in range(int(EXPAND_S * 30) // 2 + 1):
        tick(g)
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(0, 0)[0] > 150 and c.get(13, 10)[0] > 150            # ganzer Tisch
