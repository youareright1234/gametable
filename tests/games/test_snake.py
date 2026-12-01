import random
import time
from collections import deque

import pytest

from gametable.core.lobby import Lobby
from gametable.core.runner import GameRunner, RunnerContext
from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import Canvas
from gametable.games.api import FieldRect, PlayerSlot
from gametable.games.registry import discover
from gametable.games.snake.game import RESPAWN_S, ROUND_PAUSE, SAFE_HEAD, SHIELD_S, SnakeGame, SnakeSettings, local_to_world

COLORS = {"N": (255, 0, 0), "E": (0, 255, 0), "S": (0, 0, 255), "W": (255, 255, 0)}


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


def make_game(seats=("N", "S"), seed=1, **settings):
    players = [PlayerSlot(s.lower(), f"Spieler {s}", COLORS[s], s, False, i + 1) for i, s in enumerate(seats)]
    ctx = RunnerContext(14, 11, FieldRect(14, 11, 0, 0), random.Random(seed),
                        {p.pid: SEAT_GEOMETRY[p.seat] for p in players}, None)
    g = SnakeGame(ctx, players, SnakeSettings(**settings))
    g.start()
    return g


def place(g, pid, cells, d):
    sn = g.snakes[pid]
    sn.body, sn.dir, sn.queue = deque(cells), d, deque()


def test_snakes_start_at_own_edge_heading_to_the_middle():
    g = make_game(("N", "E", "S", "W"))
    for seat, sn in g.by_seat.items():
        x, y = sn.head
        assert sn.dir == SEAT_GEOMETRY[seat].forward
        assert {"N": y == 1, "S": y == 9, "W": x == 1, "E": x == 12}[seat]
    assert len({sn.head for sn in g.snakes.values()}) == 4 and len(g.food) == 4   # ein Futter je Spieler


def test_directions_are_from_own_seat():
    assert local_to_world("S", "up") == (0, -1) and local_to_world("S", "left") == (-1, 0)
    assert local_to_world("N", "up") == (0, 1) and local_to_world("N", "left") == (1, 0)   # N blickt nach Süden
    assert local_to_world("W", "left") == (0, -1)


def test_reverse_is_ignored_and_turns_are_queued():
    g = make_game()
    s = g.snakes["s"]                                          # fährt nach Norden
    g.on_input("s", {"dir": "down"})
    assert not s.queue
    g.on_input("s", {"dir": "left"})
    g.on_input("s", {"dir": "up"})                             # schnelle Doppelkurve
    assert list(s.queue) == [(-1, 0), (0, -1)]


def test_eating_grows_and_wall_ends_the_snake():
    g = make_game()
    place(g, "s", [(5, 5), (5, 6), (5, 7)], (0, -1))
    g.food = {(5, 4)}
    g._step()
    sn = g.snakes["s"]
    assert sn.grow == 0 and len(sn.body) == 4 and sn.flash > 0 and sn.round_points == 1
    n = g.snakes["n"]
    n.round_points = 5
    place(g, "n", [(0, 3), (1, 3), (2, 3)], (-1, 0))           # fährt links aus der Matrix
    g._step()
    assert not n.alive and n.round_points == 2 and sn.alive     # Hälfte weg (abgerundet behalten)


def test_head_on_both_out_and_tail_cell_is_free():
    g = make_game(("N", "S", "W"))
    place(g, "n", [(5, 4), (5, 3), (5, 2)], (0, 1))
    place(g, "s", [(5, 6), (5, 7), (5, 8)], (0, -1))
    place(g, "w", [(1, 9), (2, 9), (3, 9)], (0, -1))
    g._step()
    assert not g.snakes["n"].alive and not g.snakes["s"].alive and g.snakes["w"].alive
    # In das Feld fahren, das ein Schwanz im selben Schritt verlässt, ist erlaubt
    g = make_game()
    place(g, "s", [(9, 9), (9, 10), (10, 10)], (0, -1))
    g.food = set()
    place(g, "n", [(3, 4), (3, 3), (4, 3), (4, 4)], (1, 0))   # Kopf (3,4) → (4,4) = eigener Schwanz
    g._step()
    assert g.snakes["n"].alive and g.snakes["n"].head == (4, 4)


def test_crashed_snake_restarts_at_own_edge_after_a_moment():
    g = make_game()
    n = g.snakes["n"]
    place(g, "n", [(0, 3), (1, 3), (2, 3)], (-1, 0))
    g._step()
    assert not n.alive
    g.update(RESPAWN_S / 2)
    assert not n.alive and g.player_view("n")["respawn_in"] >= 1
    g.update(RESPAWN_S / 2 + 0.05)
    start, d = g._start_cell("N")
    assert n.alive and n.head[0] == start[0] and n.dir == d     # wieder an der eigenen Kante, Blick zur Mitte


def test_respawn_waits_while_whole_edge_is_unsafe():
    g = make_game()
    n = g.snakes["n"]
    n.alive, n.out_t = False, RESPAWN_S
    start, _ = g._start_cell("N")
    place(g, "s", [(x, start[1]) for x in range(12, 0, -1)], (-1, 0))   # liegt quer vor der ganzen Kante
    assert not g._respawn(n) and not n.alive


def test_respawn_avoids_a_snake_near_the_start():
    """B4: Fährt ein Gegner gerade auf die Startzelle zu, startet die Schlange weiter weg an derselben Kante."""
    g = make_game()
    n = g.snakes["n"]
    n.alive, n.out_t = False, RESPAWN_S
    start, d = g._start_cell("N")
    place(g, "s", [(start[0], start[1] + 3), (start[0], start[1] + 4), (start[0], start[1] + 5)], (0, -1))
    assert g._respawn(n) and n.alive
    x, y = n.head
    assert y == start[1] and n.dir == d                         # weiter an der eigenen Kante, Blick zur Mitte
    assert abs(x - start[0]) + abs(y - (start[1] + 3)) >= SAFE_HEAD
    assert n.shield == SHIELD_S


def test_shielded_snake_and_others_pass_through_each_other():
    """B4: Nach dem Neustart blinkt die Schlange und stößt nirgends an; andere fahren durch sie hindurch."""
    g = make_game()
    n, s = g.snakes["n"], g.snakes["s"]
    place(g, "n", [(5, 4), (5, 3), (5, 2)], (0, 1))             # fährt nach Süden in S hinein
    place(g, "s", [(4, 5), (5, 5), (6, 5), (7, 5)], (-1, 0))
    n.shield = SHIELD_S
    g._step()
    assert n.alive and s.alive and n.head == (5, 5)
    place(g, "s", [(6, 6), (6, 7), (6, 8)], (-1, 0))            # S fährt jetzt in N hinein
    g._step()
    assert n.alive and s.alive and s.head == (5, 6)


def test_shield_runs_out_but_not_while_overlapping():
    g = make_game()
    n, s = g.snakes["n"], g.snakes["s"]
    place(g, "n", [(5, 5), (5, 4), (5, 3)], (0, 1))
    place(g, "s", [(6, 5), (5, 5), (4, 5)], (1, 0))             # überdeckt N bei (5, 5)
    n.shield = 0.01
    g.pause = 1.0                                               # keine Schritte, nur die Zeit läuft
    g.update(0.1)
    assert n.shield > 0                                         # noch überdeckt: Schutz bleibt
    place(g, "s", [(9, 8), (8, 8), (7, 8)], (1, 0))
    g.update(0.1)
    assert n.shield <= 0


def test_shield_does_not_protect_from_the_edge():
    g = make_game()
    n = g.snakes["n"]
    place(g, "n", [(0, 3), (1, 3), (2, 3)], (-1, 0))
    n.shield = SHIELD_S
    g._step()
    assert not n.alive


def test_shielded_snake_blinks():
    g = make_game()
    n = g.snakes["n"]
    n.shield = SHIELD_S
    seen = set()
    for i in range(4):
        g.ctx.now = i / 8
        c = Canvas(14, 11)
        g.render(c)
        seen.add(c.get(*n.head))
    assert len(seen) == 2


def test_round_ends_only_by_time_and_points_add_up():
    g = make_game(("N", "E", "S"), rounds=3, round_s=30)
    g.snakes["n"].alive = g.snakes["e"].alive = False            # nur noch S fährt
    g.update(1 / 30)
    assert g.pause == 0                                          # kein Rundenende, nur weil einer übrig ist
    g.snakes["n"].round_points, g.snakes["e"].round_points, g.snakes["s"].round_points = 4, 4, 1
    g.round_t = 30
    g.update(0.001)
    assert {r["pid"]: r["place"] for r in g.last_round} == {"n": 1, "e": 1, "s": 3}
    assert g.pause == pytest.approx(ROUND_PAUSE) and g.snakes["n"].points == 4
    g.update(ROUND_PAUSE + 0.01)
    assert g.round == 2 and all(sn.alive and sn.round_points == 0 for sn in g.snakes.values())
    g.snakes["s"].round_points = 9
    g.round_t = 30
    g.update(0.001)
    g.update(ROUND_PAUSE + 0.01)
    g.round_t = 30
    g.update(0.001)                                            # Runde 3 ohne Punkte
    r = g.result()
    assert r.winners == ["s"] and r.scores == {"s": 10, "n": 4, "e": 4} and r.ranking[0] == "s"


def test_one_food_per_player_but_at_least_two():
    assert len(make_game(("N", "S")).food) == 2
    assert len(make_game(("N", "E", "S", "W")).food) == 4


def test_render_lamps_and_status():
    g = make_game(("N", "S"))
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(*g.snakes["s"].head) == COLORS["S"] and c.get_lamp(2) == COLORS["S"]
    g.snakes["n"].alive = False
    c = Canvas(14, 11)
    g.render(c)
    assert c.get_lamp(1) == (0, 0, 0)
    st = g.status_view()
    assert st.scores == ("0", "0", "", "") and st.bar == pytest.approx(1.0)


def test_ai_match_ends_fast_and_harder_ai_scores_better():
    """Schwer schlägt leicht – über drei Partien zusammen, eine einzelne kann knapp kippen."""
    totals = {"n": 0, "s": 0}
    times = []
    for seed in (1, 2, 3):
        players = [PlayerSlot(s.lower(), f"KI {s}", COLORS[s], s, True) for s in "NESW"]
        r = GameRunner(discover()["snake"], players, SnakeSettings(rounds=3, round_s=30, tempo="flott"), Out(), None, None,
                       14, 11, seed=seed, ai_difficulty={"n": 0.2, "e": 0.5, "s": 0.85, "w": 0.5})
        r.game.start()
        for _ in range(30 * 400):
            t0 = time.perf_counter()
            r.tick(1 / 30)
            times.append(time.perf_counter() - t0)
            if r.result is not None:
                break
        assert r.result is not None
        totals["n"] += r.result.scores["n"]
        totals["s"] += r.result.scores["s"]
    assert totals["s"] > totals["n"]                           # schwer schlägt leicht
    times.sort()
    assert times[int(len(times) * 0.95)] < 0.02    # p95; einzelne Ausreißer (Auslagern, GC) zählen nicht


def test_lobby_state_reports_ai_difficulty():
    lobby = Lobby()
    host = lobby.join(None, "Anna")[0]
    lobby.set_ai(host.pid, 2, True, 0.85)
    ai = next(p for p in lobby.state()["players"] if p["ai"])
    assert ai["difficulty"] == 0.85
    lobby.set_ai(host.pid, 2, True, 0.2)                     # Stufe umstellen
    assert next(p for p in lobby.state()["players"] if p["ai"])["difficulty"] == 0.2
