import random
import time

import pytest

import gametable.games.airhockey.game as G
from gametable.core.runner import GameRunner, RunnerContext
from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import Canvas
from gametable.games.airhockey.ai import AirhockeyAI, fold
from gametable.games.airhockey.game import (CENTER_LINE, CORNER_R, END_WALL, HIT_R, MALLET_SPEED, PUCK_MAX, PUCK_R, SERVE_DELAY,
                                            STUCK_S, Airhockey, AirhockeySettings)
from gametable.games.api import FieldRect, PlayerSlot
from gametable.games.registry import discover

RED, BLUE = (255, 0, 0), (0, 0, 255)
DT = 1 / 30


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


def make_game(seed=1, ai=False, **settings):
    players = [PlayerSlot("w", "Wanda", RED, "W", ai, 1), PlayerSlot("e", "Emil", BLUE, "E", ai, 2)]
    ctx = RunnerContext(14, 11, FieldRect(14, 11, 0, 0), random.Random(seed),
                        {p.pid: SEAT_GEOMETRY[p.seat] for p in players}, None)
    g = Airhockey(ctx, players, AirhockeySettings(**settings) if settings else None)
    g.start()
    return g


def still(g, x, y):
    g.px, g.py, g.pvx, g.pvy = x, y, 0.0, 0.0


def park(g):
    """Beide Schläger weit weg vom Geschehen: in die Ecken der eigenen Torlinie."""
    for pid, seat in (("w", "W"), ("e", "E")):
        x, y = g.to_world(seat, 0.0, 0.0)
        m = g.mallets[pid]
        m.x = m.tx = x
        m.y = m.ty = y


def test_registry_finds_airhockey_as_tournament_game():
    e = discover()["airhockey"]
    m = e.manifest
    assert m.seats == {2: ("W", "E")} and m.seat_mode == "fixed" and m.tournament and m.supports_ai
    assert (m.min_players, m.max_players) == (2, 2)
    assert (e.controller_dir / "index.js").exists()
    assert all((e.path / "sounds" / f"{n}.wav").exists() for n in ("hit", "wall", "goal"))


def test_touch_field_maps_to_own_half_from_own_view():
    g = make_game()
    assert g.to_world("W", 0, 0) == (1 + PUCK_R, PUCK_R)          # W: links = Norden (y klein), vor der Bande
    assert g.to_world("W", 1, 1) == (7 - PUCK_R, 11 - PUCK_R)     # vorne = Mittellinie
    assert g.to_world("E", 0, 0) == (13 - PUCK_R, 11 - PUCK_R)    # O: links = Süden
    assert g.to_world("E", 1, 1) == (7 + PUCK_R, PUCK_R)
    assert g.to_world("W", 5, -3) == g.to_world("W", 1, 0)        # außerhalb wird begrenzt


def test_mallet_follows_finger_at_limited_speed():
    g = make_game()
    m = g.mallets["w"]
    g.ctx.now = 0
    still(g, 11, 2)                                              # Puck weit weg
    x0 = m.x
    g.on_input("w", {"fwd": 1, "right": 0.5})
    g.update(DT)
    assert m.x - x0 == pytest.approx(MALLET_SPEED * DT, abs=1e-6)
    for _ in range(30):
        g.update(DT)
    assert (m.x, m.y) == pytest.approx(g.to_world("W", 1, 0.5))


def test_bad_input_is_ignored():
    g = make_game()
    m = g.mallets["w"]
    before = (m.tx, m.ty)
    for data in ({}, {"fwd": "x", "right": 1}, {"fwd": float("nan"), "right": 0}, {"fwd": None, "right": 0}):
        g.on_input("w", data)
    g.on_input("nobody", {"fwd": 1, "right": 1})
    assert (m.tx, m.ty) == before


def test_hit_gives_puck_the_mallets_swing_up_to_max():
    g = make_game()
    park(g)
    m = g.mallets["w"]
    m.x = m.tx = 2.0
    m.y = m.ty = 5.5
    still(g, 2.0 + HIT_R + 0.3, 5.5)
    g.on_input("w", {"fwd": 1, "right": 0.5})                    # volle Fahrt nach vorn, mitten durch den Puck
    for _ in range(3):
        g.update(DT)
    assert g.pvx == pytest.approx(PUCK_MAX) and abs(g.pvy) < 1e-6 and g.hits == 1   # doppelter Schwung, gedeckelt


def test_soft_push_moves_puck_without_counting_a_hit():
    g = make_game()
    park(g)
    m = g.mallets["w"]
    m.x, m.y, m.tx, m.ty = 2.0, 5.5, 2.0, 5.5
    still(g, 2.0 + HIT_R + 0.01, 5.5)
    for i in range(1, 31):                                       # Finger schiebt langsam, 1,5 px/s
        g.on_input("w", {"fwd": (2.0 + 0.05 * i - 1 - PUCK_R) / 5, "right": 0.5})
        g.update(DT)
    assert g.px > 2.0 + HIT_R + 1.0 and g.hits == 0


def test_walls_reflect_and_slow_down():
    g = make_game()
    park(g)
    g.px, g.py, g.pvx, g.pvy = 7.0, 1.0, 0.0, -10.0
    g.update(DT * 3)
    assert g.pvy > 0 and abs(g.pvy) < 10


def test_goal_counts_for_the_other_side_and_conceder_gets_the_puck():
    g = make_game()
    park(g)
    g.px, g.py, g.pvx, g.pvy = 2.0, 5.5, -12.0, 0.0             # mitten auf das Tor von W
    for _ in range(10):
        g.update(DT)
        if g.serving:
            break
    assert g.mallets["e"].goals == 1 and g.mallets["w"].goals == 0
    assert g.blink == {"W": pytest.approx(G.GOAL_BLINK - 0, abs=0.1)} or "W" in g.blink
    assert g.px < 7 and (g.pvx, g.pvy) == (0, 0)                 # liegt still in der Hälfte von W
    for _ in range(int(SERVE_DELAY / DT) + 2):
        g.update(DT)
    assert not g.serving and g.px < 7


def test_puck_bounces_off_the_visible_end_wall_and_scores_only_through_the_goal():
    g = make_game()
    park(g)
    g.px, g.py, g.pvx, g.pvy = 3.0, 1.5, -12.0, 0.0             # Zeile 1: neben dem Tor
    for _ in range(10):
        g.update(DT)
        assert g.px >= 1 + PUCK_R - 1e-9
    assert g.pvx > 0 and g.mallets["e"].goals == 0


def test_beside_the_goal_is_a_wall():
    g = make_game()
    park(g)
    g.px, g.py, g.pvx, g.pvy = 12.0, 2.2, 12.0, 0.0             # Zeile 2 liegt neben dem Tor (Tor: 3–7)
    for _ in range(10):
        g.update(DT)
    assert g.mallets["w"].goals == 0 and g.pvx < 0


def test_corners_are_round_and_puck_does_not_get_stuck():
    g = make_game()
    park(g)
    m = g.mallets["w"]
    m.x, m.y, m.tx, m.ty = 3.0, 8.0, 3.0, 8.0
    still(g, 2.0, 10.0)
    g.on_input("w", {"fwd": 0, "right": 1})                      # in die Ecke drücken (W: rechts = Süden)
    for _ in range(int(2 * STUCK_S / DT)):
        g.update(DT)
        lx, ly = 1 + PUCK_R + CORNER_R, PUCK_R + CORNER_R
        if g.px < lx and g.py > 11 - ly:                         # innerhalb des Eckbogens geblieben
            assert (g.px - lx) ** 2 + (g.py - (11 - ly)) ** 2 <= CORNER_R ** 2 + 1e-6
        assert g.px >= 1 + PUCK_R - 1e-9                         # nie in der Bandenspalte
    assert g.hits < 20                                           # kein Dauerklappern zwischen Schläger und Bande


def test_resting_puck_gets_a_nudge_to_the_middle():
    g = make_game()
    park(g)
    still(g, 3.5, 2.0)
    for _ in range(int(STUCK_S / DT) + 2):
        g.update(DT)
    assert g.pvx > 0 and g.pvy > 0


def test_first_to_ten_wins():
    g = make_game()
    g = make_game(goals=5)
    g.mallets["e"].goals = 4
    g.mallets["w"].goals = 3
    park(g)
    g.px, g.py, g.pvx, g.pvy = 2.0, 5.5, -12.0, 0.0
    for _ in range(10):
        g.update(DT)
    r = g.result()
    assert r is not None and r.winners == ["e"] and r.ranking == ["e", "w"]
    assert r.text == "Emil gewinnt 5:3" and r.scores == {"w": 3, "e": 5}


def test_time_up_with_a_tie_is_a_draw():
    g = make_game()
    park(g)
    still(g, 7.0, 5.5)
    g.mallets["w"].goals = g.mallets["e"].goals = 2
    g.time = 120 - DT / 2                                       # Standard: 2 Minuten
    g.update(DT)
    r = g.result()
    assert r is not None and set(r.winners) == {"w", "e"} and r.text == "Unentschieden 2:2"
    assert g.status_view().bar == 0


def test_puck_and_mallet_are_one_full_pixel_where_their_centre_is():
    g = make_game()
    park(g)
    still(g, 7.0, 5.0)                                           # genau zwischen vier Pixeln
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(7, 5) == (255, 255, 255)
    assert [c.get(x, y) for x, y in ((6, 4), (7, 4), (6, 5))] == [CENTER_LINE] * 3   # Nachbarn: nur Mittellinie
    still(g, 7.95, 5.95)
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(7, 5) == (255, 255, 255) and c.get(8, 6) == (0, 0, 255 // 16)
    m = g.mallets["w"]
    assert c.get(int(m.x), int(m.y)) == RED


def test_render_marks_goals_and_halves_in_player_colours():
    g = make_game()
    park(g)
    still(g, 7.0, 0.5)
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(0, 5)[0] > c.get(0, 5)[2] and c.get(13, 5)[2] > c.get(13, 5)[0]   # Tor W rot, Tor O blau
    assert c.get(3, 9) == (255 // 16, 0, 0) and c.get(10, 9) == (0, 0, 255 // 16)
    assert all(c.get(x, y) == END_WALL for x in (0, 13) for y in (0, 1, 2, 8, 9, 10))   # Bande neben dem Tor
    assert all(c.get(x, y) == CENTER_LINE for x in (6, 7) for y in range(1, 11))       # Mittellinie, 2 breit
    assert c.get_lamp(1) == RED and c.get_lamp(2) == BLUE


def test_settings_set_goals_and_time():
    assert AirhockeySettings().goals == 10 and AirhockeySettings().minutes == 2   # Standard wie im Prototyp
    g = make_game(goals=15, minutes=5)
    assert g.goals_to_win == 15 and g.duration == 300 and g.player_view("w")["time_left"] == 300
    g.mallets["e"].goals = 10
    park(g)
    g.px, g.py, g.pvx, g.pvy = 2.0, 5.5, -12.0, 0.0
    for _ in range(10):
        g.update(DT)
    assert g.mallets["e"].goals == 11 and g.result() is None                # 11 Tore reichen bei 15 nicht
    g.time = 300 - DT / 2
    g.update(DT)
    assert g.result() is not None and g.result().winners == ["e"]
    with pytest.raises(ValueError):
        AirhockeySettings(goals=7)


def test_views():
    g = make_game()
    g.mallets["w"].goals = 4
    v = g.player_view("e")
    assert v == {"goals": 0, "opp_goals": 4, "opp_name": "Wanda", "opp_color": "#ff0000", "time_left": 120,
                 "to_win": 10}
    assert g.status_view().scores == ("4", "0", "", "")


def test_fold():
    assert fold(3, 0.5, 10.5) == 3
    assert fold(12, 0.5, 10.5) == 9
    assert fold(-1, 0.5, 10.5) == 2


def test_ai_input_has_phone_format_and_stays_in_own_half():
    g = make_game(ai=True)
    ai = AirhockeyAI("e", SEAT_GEOMETRY["E"], 0.8, random.Random(1))
    seen = []
    for _ in range(300):
        for data in ai.think(g, DT):
            assert set(data) == {"fwd", "right"} and 0 <= data["fwd"] <= 1 and 0 <= data["right"] <= 1
            seen.append(data)
            g.on_input("e", data)
        g.update(DT)
        assert g.mallets["e"].x >= 7 + PUCK_R - 1e-6
    assert seen


def test_ai_vs_ai_scores_stronger_wins_and_is_fast():
    goals = {"a": 0, "b": 0}
    times = []
    for seed in range(3):
        players = [PlayerSlot("a", "A", RED, "W", True, 1), PlayerSlot("b", "B", BLUE, "E", True, 2)]
        r = GameRunner(discover()["airhockey"], players, AirhockeySettings(minutes=2), Out(), None, None, 14, 11, seed=seed,
                       ai_difficulty={"a": 0.2, "b": 0.85})
        r.game.start()
        for _ in range(int(121 * 30)):
            t0 = time.perf_counter()
            r.tick(DT)
            times.append(time.perf_counter() - t0)
            if r.result is not None:
                break
        assert r.result is not None
        goals["a"] += r.result.scores["a"]
        goals["b"] += r.result.scores["b"]
    assert goals["b"] > goals["a"] and goals["b"] >= 3
    assert sorted(times)[int(len(times) * 0.95)] < 0.02
