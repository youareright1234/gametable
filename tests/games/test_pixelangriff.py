import random
import time

from gametable.core.runner import GameRunner, RunnerContext
from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import Canvas
from gametable.games.api import FieldRect, PlayerSlot
from gametable.games.pixelangriff.game import (ENEMY_RGB, LIVES, OVER_S, READY_S, SHIP_ROW, WAVE_PAUSE_S, W,
                                               Pixelangriff, PixelangriffSettings, ship_cells, world)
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


def make_game(n=2, seed=1, records=None, **settings):
    players = [PlayerSlot("a", "Anna", RED, "S", False, 1), PlayerSlot("b", "Ben", BLUE, "N", False, 2),
               PlayerSlot("c", "Cleo", GREEN, "W", False, 3)][:n]
    ctx = RunnerContext(14, 11, FieldRect(14, 11, 0, 0), random.Random(seed),
                        {p.pid: SEAT_GEOMETRY[p.seat] for p in players}, None)
    ctx.records = records or {}
    g = Pixelangriff(ctx, players, PixelangriffSettings(**settings))
    g.start()
    return g


def tick(g, dt=1 / 30):
    g.update(dt)
    g.ctx.now += dt


def run(g, seconds):
    for _ in range(int(seconds * 30) + 2):
        tick(g)


def playing(n=2, **kw):
    g = make_game(n, **kw)
    run(g, READY_S)
    assert g.phase == "play" and g.turn.wave == 1
    return g


def test_first_wave_has_four_enemies_and_waves_grow():
    g = playing()
    assert len(g.turn.enemies) == 4 and all(r == 1 for _, r in g.turn.enemies)
    g.turn.enemies = set()
    g._new_wave()
    assert len(g.turn.enemies) == 5 and g.turn.wave == 2


def test_ship_moves_and_stays_inside():
    g = playing()
    x = g.ship_x
    g.on_input("a", {"axis": 1})
    run(g, 0.2)
    assert g.ship_x > x
    run(g, 2)
    assert g.ship_x == W - 1                                         # bis ganz an den Rand
    g.on_input("a", {"axis": -1})
    run(g, 2)
    assert g.ship_x == 0


def test_only_active_player_steers():
    g = playing()
    g.on_input("b", {"axis": 1})
    assert g.turn.axis == 0


def test_autofire_keeps_one_shot_and_hits_enemy():
    g = playing()
    g.turn.bombs = []
    g.turn.enemies = {(g.ship_x, 3), (0, 1)}
    g.turn.step_t = 99
    g.ctx.rng = random.Random(0)
    run(g, 0.8)
    assert (g.ship_x, 3) not in g.turn.enemies and g.scores["a"] == 1
    assert g.turn.shot is not None                                  # sofort der nächste Schuss


def test_clearing_a_wave_gives_bonus_and_starts_next():
    g = playing()
    g.turn.enemies = {(g.ship_x, 5)}
    g.turn.step_t = 99
    run(g, 0.5)
    assert g.phase == "wave" and g.scores["a"] == 1 + 1             # Treffer + Bonus Welle 1
    run(g, WAVE_PAUSE_S)
    assert g.phase == "play" and g.turn.wave == 2


def test_enemies_march_drop_and_turn_at_the_edge():
    g = playing()
    t = g.turn
    t.enemies = {(W - 2, 1)}
    t.dx = 1
    g._step_enemies()
    assert t.enemies == {(W - 1, 1)}
    g._step_enemies()
    assert t.enemies == {(W - 1, 2)} and t.dx == -1


def test_bomb_costs_a_life_then_short_invulnerability():
    g = playing()
    t = g.turn
    t.step_t = 99
    t.bombs = [[float(g.ship_x), float(SHIP_ROW - 2)]]
    t.enemies = {(0, 1)}                                            # Gegner schießen weit weg vom Schiff
    run(g, 0.4)
    assert t.lives == LIVES - 1 and t.invulnerable > 0
    t.bombs = [[float(g.ship_x), float(SHIP_ROW - 1)]]
    run(g, 0.2)
    assert t.lives == LIVES - 1


def test_enemies_reaching_the_ship_end_the_turn_and_next_player_starts():
    g = playing()
    g.turn.enemies = {(0, SHIP_ROW - 2)}
    g.turn.dx = -1                                                   # am Rand: rückt vor
    g._step_enemies()
    assert g.phase == "over" and g.turn.lives == 0
    run(g, OVER_S)
    assert g.phase == "ready" and g.active == "b" and g.done == ["a"]


def test_last_player_done_highest_score_wins():
    g = playing()
    g.scores["a"] = 7
    g._game_over()
    run(g, OVER_S + READY_S)
    assert g.active == "b"
    g.scores["b"] = 3
    g._game_over()
    run(g, OVER_S)
    r = g.result()
    assert r.winners == ["a"] and r.ranking == ["a", "b"] and "Anna gewinnt mit 7" in r.text
    assert r.highscore is None


def test_tie_has_two_winners():
    g = playing()
    g._game_over()
    run(g, OVER_S + READY_S)
    g._game_over()
    run(g, OVER_S)
    assert set(g.result().winners) == {"a", "b"} and "Unentschieden" in g.result().text


def test_solo_record_and_ai_stand_in_gets_none():
    g = playing(1, records={"": 2})
    g.scores["a"] = 5
    g._game_over()
    run(g, OVER_S)
    assert g.result().highscore == 5 and "neuer Rekord" in g.result().text
    assert make_game(1, records={"": 80}).status_view().scores == ("0", "R80", "", "")
    g = playing(1)
    g.on_player_disconnected("a")
    g._game_over()
    run(g, OVER_S)
    assert g.result().highscore is None


def test_render_ship_at_west_edge_enemies_far():
    g = playing()
    c = Canvas(14, 11)
    g.render(c)
    for cc, r in ship_cells(g.ship_x):
        assert c.get(*world(cc, r)) == RED
    assert world(0, SHIP_ROW)[0] == 0                               # Schiff an der Westkante
    assert any(c.get(*world(cc, r)) == ENEMY_RGB for cc, r in g.turn.enemies)


def test_start_and_game_over_screens_render():
    g = make_game()
    c = Canvas(14, 11)
    g.render(c)                                                     # Startbild: Rand in Spielerfarbe
    assert c.get(13, 10) == RED or c.get(0, 0) == RED
    g = playing()
    g.scores["a"] = 12
    g._game_over()
    run(g, 1.0)
    c = Canvas(14, 11)
    g.render(c)
    assert sum(1 for x in range(14) for y in range(11) if c.get(x, y) == RED) > 10


def test_ai_vs_ai_ends_harder_scores_more_and_is_fast():
    totals = {"a": 0, "b": 0}
    times = []
    for seed in range(6):
        players = [PlayerSlot("a", "A", RED, "S", True), PlayerSlot("b", "B", BLUE, "N", True)]
        r = GameRunner(discover()["pixelangriff"], players, PixelangriffSettings(), Out(), None, None, 14, 11,
                       seed=seed, ai_difficulty={"a": 0.2, "b": 0.85})
        r.game.start()
        for _ in range(30 * 900):
            t0 = time.perf_counter()
            r.tick(1 / 30)
            times.append(time.perf_counter() - t0)
            if r.result is not None:
                break
        assert r.result is not None
        for pid in totals:
            totals[pid] += r.result.scores[pid]
    assert totals["b"] > totals["a"]
    assert sorted(times)[int(len(times) * 0.95)] < 0.02


def test_ship_reaches_both_edges_and_hits_enemy_in_corner_column():
    g = playing()
    g.on_input("a", {"axis": -1})
    run(g, 2)
    assert g.ship_x == 0
    g.turn.bombs, g.turn.shot = [], None
    g.turn.enemies = {(0, 4), (W - 1, 1)}
    g.turn.step_t = 99
    run(g, 0.8)
    assert (0, 4) not in g.turn.enemies and g.scores["a"] == 1
    g.on_input("a", {"axis": 1})
    run(g, 2)
    assert g.ship_x == W - 1
    c = Canvas(14, 11)
    g.render(c)                                                     # Flügel außerhalb wird nicht gezeichnet


def test_autofire_off_shoots_only_on_fire():
    g = playing()
    g.on_input("b", {"autofire": False})                            # geht auch, wenn man nicht dran ist
    assert g.autofire["b"] is False
    g.on_input("a", {"autofire": False})
    g.turn.shot, g.turn.bombs = None, []
    g.turn.step_t = 99
    run(g, 0.3)
    assert g.turn.shot is None
    g.on_input("a", {"fire": 1})
    assert g.turn.shot is not None
    shot = g.turn.shot
    g.on_input("a", {"fire": 1})                                    # höchstens ein Schuss unterwegs
    assert g.turn.shot == shot
    assert g.player_view("a")["autofire"] is False and g.player_view("b")["autofire"] is False


def test_fire_is_ignored_for_others_and_outside_play():
    g = make_game()
    g.on_input("a", {"autofire": False})
    g.on_input("a", {"fire": 1})                                    # Startbild: noch nicht
    assert g.turn.shot is None
    run(g, READY_S)
    g.turn.shot = None
    g.on_input("b", {"fire": 1})
    assert g.turn.shot is None


def test_ai_shoots_even_if_player_switched_autofire_off():
    from gametable.games.pixelangriff.ai import PixelangriffAI
    g = playing()
    g.on_input("a", {"autofire": False})
    g.turn.shot = None
    ai = PixelangriffAI("a", SEAT_GEOMETRY["S"], 0.5, random.Random(1))
    for d in ai.think(g, 1 / 30):
        g.on_input("a", d)
    assert g.turn.shot is not None
