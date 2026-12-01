import random
import time

from gametable.core.runner import GameRunner, RunnerContext
from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import Canvas
from gametable.games.api import FieldRect, PlayerSlot
from gametable.games.registry import discover
from gametable.games.turmbau.game import (BASE_RGB, H, MAX_SPEED, MISS_S, PERFECT_BONUS, ROUND_PAUSE, START_W, TURN_S,
                                          VISIBLE, W, Turmbau, TurmbauSettings, world)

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


def make_game(n=2, seed=1, records=None, **settings):
    players = [PlayerSlot("a", "Anna", RED, "S", False, 1), PlayerSlot("b", "Ben", BLUE, "N", False, 2),
               PlayerSlot("c", "Cleo", GREEN, "W", False, 3)][:n]
    ctx = RunnerContext(14, 11, FieldRect(14, 11, 0, 0), random.Random(seed),
                        {p.pid: SEAT_GEOMETRY[p.seat] for p in players}, None)
    ctx.records = records or {}
    g = Turmbau(ctx, players, TurmbauSettings(**settings))
    g.start()
    return g


def tick(g, dt=1 / 30):
    g.update(dt)
    g.ctx.now += dt


def drop_at(g, left):
    """Stein mit linker Spalte `left` fallen lassen, bis er gelandet ist."""
    assert g.phase == "swing"
    g.dist = float(left)
    g.on_input(g.active, {"press": 1})
    while g.phase == "fall":
        tick(g)


def test_stone_swings_between_walls():
    g = make_game()
    g.dist = 0.0
    seen = set()
    for _ in range(200):
        seen.add(g.stone_left)
        g.dist += 0.25
    assert seen == set(range(W - START_W + 1))


def test_perfect_hit_scores_bonus_and_keeps_width():
    g = make_game()
    pid = g.active
    drop_at(g, g.top.left)
    assert g.scores[pid] == 1 + PERFECT_BONUS and g.top.width == START_W and g.placed == 1
    assert g.active != pid                                         # reihum


def test_overhang_falls_off_and_tower_gets_narrower():
    g = make_game()
    pid, left = g.active, g.top.left
    drop_at(g, left + 1)
    assert g.scores[pid] == 1 and g.top.width == START_W - 1 and g.top.left == left + 1
    assert g.debris and g.debris[0].cells == [left + START_W]
    assert g.stone_w == START_W - 1                                # nächster Stein ist schmaler


def test_miss_eliminates_and_new_tower_starts_last_one_wins():
    g = make_game(3, rounds=1)
    first = g.active
    g.top.left, g.top.width = 7, 4
    drop_at(g, 0)
    assert g.phase == "miss"
    for _ in range(int(MISS_S * 30) + 2):
        tick(g)
    assert first not in g.alive and len(g.tower) == 1 and g.top.width == START_W and g.placed == 0
    second = g.active
    g.top.left, g.top.width = 7, 4
    drop_at(g, 0)
    for _ in range(int(MISS_S * 30) + 2):
        tick(g)
    r = g.result()
    winner = g.alive[0]
    assert r.winners == [winner] and r.ranking == [winner, second, first] and r.highscore is None


def test_solo_ends_with_highscore_and_shows_record():
    g = make_game(1, records={"": 2})
    drop_at(g, g.top.left)                                         # 3 Punkte
    g.top.left, g.top.width = 7, 4
    drop_at(g, 0)
    for _ in range(int(MISS_S * 30) + 2):
        tick(g)
    r = g.result()
    assert r.highscore == 3 and "neuer Rekord" in r.text
    st = make_game(1, records={"": 80}).status_view()
    assert st.scores == ("0", "R80", "", "")                       # Rekord neben den eigenen Punkten


def test_solo_with_ai_stand_in_gets_no_record():
    g = make_game(1)
    g.on_player_disconnected("a")
    g.top.left, g.top.width = 7, 4
    drop_at(g, 0)
    for _ in range(int(MISS_S * 30) + 2):
        tick(g)
    assert g.result().highscore is None


def test_only_active_player_can_drop():
    g = make_game()
    other = next(p for p in g.order if p != g.active)
    g.on_input(other, {"press": 1})
    assert g.phase == "swing"


def test_press_lands_where_the_stone_was_when_pressed():
    g = make_game()
    speed = g.speed
    g.dist = 2.0 + speed * 0.1                                     # 100 ms später wäre er 1 Schritt weiter
    g.ctx.input_age = 0.05
    g.on_input(g.active, {"press": 1, "rtt": 100})                 # 50 ms + 50 ms zurück
    assert g.left == 2


def test_speed_rises_and_is_capped():
    g = make_game()
    assert g.speed == 4.0
    g.placed = 10
    assert g.speed > 7
    g.placed = 100
    assert g.speed == MAX_SPEED


def test_tower_scrolls_from_the_middle():
    g = make_game()
    for _ in range(VISIBLE + 3):
        drop_at(g, g.top.left)
    assert len(g.tower) == VISIBLE + 4 and g.offset == 4
    assert g.floor_row(len(g.tower) - 1) == H - VISIBLE            # Spitze bleibt in der Feldmitte
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(*world(g.top.left, g.floor_row(4))) != (0, 0, 0)  # unterstes sichtbares Stockwerk
    assert c.get(*world(g.top.left, H - VISIBLE - 1)) == (0, 0, 0) # darüber frei


def test_render_geometry_grows_from_west():
    g = make_game()
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(0, g.top.left) == BASE_RGB                        # Sockel an der Westkante
    assert any(c.get(13, y) == g.slots[g.active].color for y in range(11))   # Stein schwingt an der Ostkante


def test_turn_timeout_drops_the_stone():
    g = make_game()
    g.turn_t = 0.01
    tick(g)
    assert g.phase == "fall" and TURN_S > 0


def test_ai_vs_ai_ends_harder_wins_more_and_is_fast():
    wins = {"a": 0, "b": 0}
    times = []
    for seed in range(8):
        players = [PlayerSlot("a", "A", RED, "S", True), PlayerSlot("b", "B", BLUE, "N", True)]
        r = GameRunner(discover()["turmbau"], players, TurmbauSettings(rounds=1), Out(), None, None, 14, 11, seed=seed,
                       ai_difficulty={"a": 0.2, "b": 0.85})
        r.game.start()
        for _ in range(30 * 240):
            t0 = time.perf_counter()
            r.tick(1 / 30)
            times.append(time.perf_counter() - t0)
            if r.result is not None:
                break
        assert r.result is not None
        wins[r.result.winners[0]] += 1
    assert wins["b"] > wins["a"]
    assert sorted(times)[int(len(times) * 0.95)] < 0.02


def miss(g):
    """Aktiver Spieler setzt ganz daneben, die Fehlwurf-Pause läuft ab."""
    g.top.left, g.top.width = 7, 4
    drop_at(g, 0)
    for _ in range(int(MISS_S * 30) + 2):
        tick(g)


def test_default_is_three_rounds_but_solo_plays_one():
    assert make_game(2).rounds == 3
    assert make_game(1).rounds == 1


def test_rounds_add_points_and_everyone_builds_again():
    """B7: Nach einer Runde bauen alle wieder mit, der Beginn wandert, die Punkte bleiben."""
    g = make_game(2, rounds=3)
    a = g.active
    drop_at(g, g.top.left)                                         # a: 3 Punkte
    miss(g)                                                        # b setzt daneben → Runde 1 vorbei
    assert g.result() is None and g.phase == "pause" and g.round == 1
    assert g.player_view("b")["pause"] and g.player_view("b")["alive"]
    for _ in range(int(ROUND_PAUSE * 30) + 2):
        tick(g)
    assert g.round == 2 and g.phase == "swing" and g.alive == g.order and len(g.tower) == 1
    assert g.active == g.order[1]                                  # Runde 2 beginnt der Zweite
    assert g.scores[a] == 3


def test_after_last_round_highest_total_wins():
    g = make_game(2, rounds=3)
    a, b = g.order
    for rnd in range(3):
        if rnd == 1:                                               # nur in Runde 2 punktet b dreimal genau
            for _ in range(3):
                while g.active != b:
                    drop_at(g, g.top.left + 1)                     # a: 1 Punkt, Turm wird schmaler
                drop_at(g, g.top.left)
        miss(g)
        if rnd < 2:
            for _ in range(int(ROUND_PAUSE * 30) + 2):
                tick(g)
    r = g.result()
    assert r is not None and g.round == 3
    assert g.scores[b] > g.scores[a]
    assert r.winners == [b] and r.ranking == [b, a] and "Punkten" in r.text


def test_tie_after_rounds_names_both():
    g = make_game(2, rounds=3)
    for rnd in range(3):
        miss(g)
        if rnd < 2:
            for _ in range(int(ROUND_PAUSE * 30) + 2):
                tick(g)
    r = g.result()
    assert set(r.winners) == {"a", "b"} and r.text.startswith("Unentschieden")


def test_pause_shows_next_round_number_on_the_table():
    g = make_game(2, rounds=3)
    miss(g)
    c = Canvas(14, 11)
    g.render(c)
    lit = {(x, y) for x in range(14) for y in range(11) if c.get(x, y) != (0, 0, 0)}
    assert lit and all(c.get(x, y) == (255, 255, 255) for x, y in lit)   # nur die weiße Zahl, kein Turm
