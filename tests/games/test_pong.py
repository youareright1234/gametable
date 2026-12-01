import random

import pytest

from gametable.core.runner import GameRunner, RunnerContext
from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import Canvas
from gametable.games.api import FieldRect, PlayerSlot
from gametable.games.pong.ai import fold
from gametable.games.pong.game import HI, LO, Pong, PongSettings
from gametable.games.registry import discover

RED, BLUE = (255, 0, 0), (0, 0, 255)


class Out:
    def __init__(self):
        self.sent = []

    def send(self, pid, t, d=None):
        self.sent.append((pid, t, d))

    def broadcast(self, t, d=None):
        self.sent.append(("*", t, d))

    def send_spectators(self, t, d=None):
        self.sent.append(("spec", t, d))

    def runner_state(self, state):
        pass

    def runner_finished(self, result):
        pass


def make_game(seed=1, lives=3):
    players = [PlayerSlot("n", "Nora", RED, "N", False, 1), PlayerSlot("s", "Sven", BLUE, "S", False, 2)]
    ctx = RunnerContext(14, 11, FieldRect(11, 11, 1, 0), random.Random(seed),
                        {p.pid: SEAT_GEOMETRY[p.seat] for p in players}, None)
    g = Pong(ctx, players, PongSettings(lives=lives))
    g.start()
    return g


def test_seat_axes():
    assert SEAT_GEOMETRY["S"].to_world(1) == (1, 0)    # S blickt nach Norden: rechts = +x
    assert SEAT_GEOMETRY["N"].to_world(1) == (-1, 0)   # N blickt nach Süden: rechts = −x
    assert SEAT_GEOMETRY["W"].to_world(1) == (0, 1)
    assert SEAT_GEOMETRY["E"].to_world(1) == (0, -1)


def test_registry_finds_pong_but_not_attract():
    games = discover()
    assert "pong" in games and "attract" not in games
    assert games["pong"].controller_url == "/games/pong/controller/index.js"
    assert (games["pong"].controller_dir / "index.js").exists()


def test_local_right_moves_paddle_right_from_own_view():
    g = make_game()
    n, s = g.paddles["n"].pos, g.paddles["s"].pos
    g.on_input("n", {"axis": 1})
    g.on_input("s", {"axis": 1})
    g.update(0.1)
    assert g.paddles["s"].pos > s      # Süd: rechts = +x
    assert g.paddles["n"].pos < n      # Nord: rechts = −x


def test_paddle_stays_in_lane():
    g = make_game()
    g.on_input("s", {"axis": -1})
    for _ in range(100):
        g.update(0.05)
    assert g.paddles["s"].pos == LO


def test_wall_reflects_ball():
    g = make_game()
    g.serve_timer = 0
    g.x, g.y, g.vx, g.vy = 1.2, 5.0, -6.0, 0.5
    g.update(0.1)
    assert g.vx > 0 and LO <= g.x < HI


def test_paddle_hit_bounces_and_miss_costs_a_life():
    g = make_game()
    g.serve_timer = 0
    s = g.paddles["s"]
    s.pos = 4.0                                    # Schläger auf x = 4, 5, 6
    g.x, g.y, g.vx, g.vy = 5.5, 9.8, 0.0, 6.0
    g.update(0.05)
    assert g.vy < 0 and s.lives == 3 and g.hits == 1
    g.x, g.y, g.vx, g.vy = 1.5, 9.8, 0.0, 6.0      # weit neben dem Schläger
    g.update(0.05)
    assert s.lives == 2 and g.serve_timer > 0 and g.serve_to == "S"


def test_ball_flying_onto_paddle_corner_counts_as_hit():
    # B18: Ball liegt schräg neben dem Schlägerende und fliegt auf den Schläger zu
    g = make_game()
    g.serve_timer = 0
    n = g.paddles["n"]
    n.pos = 4.0                                    # Schläger auf x = 4, 5, 6
    g.x, g.y, g.vx, g.vy = 3.5, 1.2, 2.0, -6.0     # gezeigt auf (3, 1), überquert den Rand bei x ≈ 3,6
    g.update(0.05)
    assert n.lives == 3 and g.vy > 0 and g.hits == 1
    g.x, g.y, g.vx, g.vy = 3.5, 1.2, -2.0, -6.0    # gleiche Stelle, fliegt aber vom Schläger weg
    g.update(0.05)
    assert n.lives == 2


def test_game_over_result():
    g = make_game(lives=1)
    g.serve_timer = 0
    g.paddles["n"].pos = 7.0
    g.x, g.y, g.vx, g.vy = 2.5, 1.2, 0.0, -6.0
    g.update(0.1)
    r = g.result()
    assert r is not None and r.winners == ["s"] and r.text == "Sven gewinnt"


def test_render_draws_paddles_ball_and_lamps():
    g = make_game()
    c = Canvas(14, 11)
    g.serve_timer = 0
    g.x, g.y = 5.5, 5.5
    g.render(c)
    assert c.get(1 + 5, 5) == (255, 255, 255)                     # Ball, Feld um 1 versetzt
    start = round(g.paddles["s"].pos)
    assert c.get(1 + start, 10) == BLUE                          # Schläger Süd
    assert c.get_lamp(1) == RED and c.get_lamp(2) == BLUE         # Spielerfelder in Spielerfarbe
    assert c.get_lamp(3) == (0, 0, 0)                            # freie Nummer: Feld aus
    assert all(c.get(x, y) == (0, 0, 0) for x in (0, 12, 13) for y in range(11))   # kein HUD im Rand


def test_fold_keeps_prediction_inside():
    for v in (-20.0, -1.0, 0.5, 5.0, 12.3, 40.0):
        assert LO <= fold(v) <= HI


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_ai_vs_ai_is_deterministic_and_ends(seed):
    entry = discover()["pong"]

    def play():
        players = [PlayerSlot("a", "A", RED, "N", True), PlayerSlot("b", "B", BLUE, "S", True)]
        r = GameRunner(entry, players, PongSettings(lives=3), Out(), None, None, 14, 11, seed=seed)
        r.game.start()
        ticks = 0
        while r.result is None and ticks < 30 * 300:
            r.tick(1 / 30)
            ticks += 1
        return r.result, ticks

    (r1, t1), (r2, t2) = play(), play()
    assert r1 is not None and r1.winners
    assert (r1.winners, t1) == (r2.winners, t2)                  # gleicher Seed → gleiche Partie


def test_runner_hands_disconnected_player_to_ai_and_back():
    entry = discover()["pong"]
    out = Out()
    players = [PlayerSlot("h", "Hanna", RED, "S", False), PlayerSlot("k", "KI", BLUE, "N", True)]
    r = GameRunner(entry, players, None, out, None, None, 14, 11, seed=1)
    r.game.start()
    r.player_disconnected("h")
    assert "h" in r.takeover and "h" in r.ais
    r.input("h", {"axis": 1})                                    # wird ignoriert, solange die KI fährt
    assert not r.inputs
    r.player_reconnected("h")
    assert "h" not in r.ais
    assert any(t == "game.load" and pid == "h" for pid, t, _ in out.sent)


def run_until_still(g, steps=60):
    for _ in range(steps):
        g.update(1 / 30)


def test_slider_position_is_from_own_view():
    g = make_game()
    g.on_input("s", {"pos": 1.0})       # Süd ganz rechts = großes x
    g.on_input("n", {"pos": 1.0})       # Nord ganz rechts = aus Süd-Sicht links = kleines x
    run_until_still(g)
    assert g.paddles["s"].pos == HI - 3
    assert g.paddles["n"].pos == LO
    g.on_input("s", {"pos": 0.5})
    run_until_still(g)
    assert abs(g.paddles["s"].center - 5.5) < 0.01   # Mitte der Bahn


def test_slider_is_not_faster_than_buttons():
    g = make_game()
    start = g.paddles["s"].pos
    g.on_input("s", {"pos": 1.0})
    g.update(0.1)
    assert abs((g.paddles["s"].pos - start) - 1.4) < 1e-9   # 14 px/s × 0,1 s


def test_keys_switch_back_from_slider():
    g = make_game()
    g.on_input("s", {"pos": 1.0})
    g.on_input("s", {"axis": -1})
    assert g.paddles["s"].target is None and g.paddles["s"].axis == -1


COLORS = {"N": RED, "E": (0, 255, 0), "S": BLUE, "W": (255, 255, 0)}


def four_player_runner(seed, seats=("N", "E", "S", "W"), lives=2):
    players = [PlayerSlot(s.lower(), s, COLORS[s], s, True, "NESW".index(s) + 1) for s in seats]
    r = GameRunner(discover()["pong"], players, PongSettings(lives=lives), Out(), None, None, 14, 11, seed=seed)
    r.game.start()
    return r


@pytest.mark.parametrize("seats", [("N", "E", "S", "W"), ("N", "W", "E"), ("S", "W")])
def test_any_seat_combination_plays_to_the_end(seats):
    r = four_player_runner(7, seats)
    ticks = 0
    while r.result is None and ticks < 30 * 600:
        r.tick(1 / 30)
        ticks += 1
    assert r.result is not None
    assert len(r.result.winners) == 1
    assert sorted(r.result.ranking) == sorted(s.lower() for s in seats)   # alle platziert
    assert r.result.ranking[0] == r.result.winners[0]


def test_eliminated_side_becomes_wall():
    r = four_player_runner(1)
    g = r.game
    g.by_seat["E"].lives = 0
    g.serve_timer = 0
    g.x, g.y, g.vx, g.vy = 9.8, 5.5, 6.0, 0.0
    g.update(0.05)
    assert g.vx < 0                                               # prallt ab wie an einer Wand
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(11, 5) == tuple(v // 5 for v in COLORS["E"])     # gedimmte Wand in Spielerfarbe


def test_goal_blinks_lamp_and_flashes_field():
    r = four_player_runner(1, lives=3)
    g = r.game
    g.serve_timer = 0
    g.by_seat["S"].pos = 1.0
    g.x, g.y, g.vx, g.vy = 8.5, 9.8, 0.0, 6.0          # an S vorbei
    g.update(0.05)
    assert g.by_seat["S"].lives == 2 and "S" in g.blink
    c = Canvas(14, 11)
    g.render(c)
    s_color = COLORS["S"]
    assert c.get(1 + 5, 5) != (0, 0, 0)                            # Spielfeld leuchtet in S-Farbe auf
    assert c.get_lamp(3) == s_color                              # Blinken beginnt mit "an"
    g.update(0.15)
    c = Canvas(14, 11)
    g.render(c)
    assert c.get_lamp(3) == (0, 0, 0)                            # … dann aus
    g.update(0.3)
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(1 + 5, 5) == (0, 0, 0)                            # Aufleuchten ist vorbei
    g.update(1.0)
    c = Canvas(14, 11)
    g.render(c)
    assert not g.blink and c.get_lamp(3) == s_color


def test_eliminated_player_lamp_goes_dark():
    r = four_player_runner(1)
    r.game.by_seat["E"].lives = 0
    c = Canvas(14, 11)
    r.game.render(c)
    assert c.get_lamp(2) == (0, 0, 0) and c.get_lamp(4) == COLORS["W"]


def test_sounds_go_to_table_and_goal_also_to_phones():
    g = make_game()
    g.serve_timer = 0
    g.paddles["s"].pos = 4.0
    g.x, g.y, g.vx, g.vy = 5.5, 9.8, 0.0, 6.0
    g.update(0.05)
    assert ("hit", "device") in g.ctx.sounds
    g.x, g.y, g.vx, g.vy = 1.5, 9.8, 0.0, 6.0
    g.update(0.05)
    assert ("goal", "both") in g.ctx.sounds


@pytest.mark.parametrize("x,y,vx,vy,seat,pos", [
    (1.1, 9.85, -6.0, 6.0, "s", 1.0),     # in die Ecke S/W, Schläger Süd ganz links
    (9.9, 9.85, 6.0, 6.0, "s", 7.0),      # in die Ecke S/O, Schläger Süd ganz rechts
    (1.1, 1.15, -6.0, -6.0, "n", 1.0),    # in die Ecke N/W
    (9.9, 1.15, 6.0, -6.0, "n", 7.0),     # in die Ecke N/O
])
def test_ball_into_corner_is_saved_by_paddle_in_corner(x, y, vx, vy, seat, pos):
    g = make_game()
    g.serve_timer = 0
    g.paddles[seat].pos = pos
    g.x, g.y, g.vx, g.vy = x, y, vx, vy
    g.update(1 / 30)
    assert g.paddles[seat].lives == 3                    # kein Gegentor
    assert g.hits == 1
    assert LO <= g.x < HI and LO <= g.y < HI             # Ball wieder im Feld


def test_corner_goal_still_counts_when_paddle_is_far_away():
    g = make_game()
    g.serve_timer = 0
    g.paddles["s"].pos = 7.0                             # Schläger rechts, Ball kommt links
    g.x, g.y, g.vx, g.vy = 1.1, 9.85, -6.0, 6.0
    g.update(1 / 30)
    assert g.paddles["s"].lives == 2


def test_four_player_corner_goes_to_the_side_crossed_first():
    r = four_player_runner(1, lives=3)
    g = r.game
    g.serve_timer = 0
    g.by_seat["W"].pos = 1.0                             # W-Schläger oben, unten frei
    g.by_seat["S"].pos = 1.0                             # S-Schläger links in der Ecke
    g.x, g.y, g.vx, g.vy = 1.05, 9.8, -6.0, 6.0          # erreicht die Westbahn zuerst (bei y≈9.85)
    g.update(1 / 30)
    assert g.by_seat["W"].lives == 2 and g.by_seat["S"].lives == 3


def test_runner_lights_margin_dim_white_and_sets_player_lamps():
    players = [PlayerSlot("s", "Sven", BLUE, "S", False, 1), PlayerSlot("n", "Nina", RED, "N", False, 2),
               PlayerSlot("w", "Wim", (255, 255, 0), "W", False, 3)]
    r = GameRunner(discover()["pong"], players, PongSettings(), Out(), None, None, 14, 11, seed=1, margin=60)
    r._draw()
    c = r.canvas
    assert all(c.get(x, y) == (60, 60, 60) for x in (0, 12, 13) for y in range(11))   # Rand neben dem Feld
    assert c.get(1 + 2, 2) == (0, 0, 0)                                               # Feld bleibt dunkel
    assert c.get_lamp(1) == BLUE and c.get_lamp(2) == RED and c.get_lamp(4) == (0, 0, 0)


def duel(seats, seed=1, ai=False):
    colors = {"N": RED, "S": BLUE, "W": (255, 255, 0), "E": (0, 255, 0)}
    players = [PlayerSlot(s.lower(), s, colors[s], s, ai, i + 1) for i, s in enumerate(seats)]
    r = GameRunner(discover()["pong"], players, PongSettings(lives=3), Out(), None, None, 14, 11, seed=seed,
                   margin=60, ai_difficulty={s.lower(): 0.6 for s in seats})
    r.game.start()
    return r


def test_two_opposite_players_use_the_whole_table():
    from gametable.games.pong import field_for

    assert field_for(["N", "S"], 14, 11) == (14, 11, 0, 0)
    assert field_for(["W", "E"], 14, 11) == (14, 11, 0, 0)
    assert field_for(["N", "W"], 14, 11) == (11, 11, 1, 0)      # über Eck: quadratisch, faire Bahnen
    assert field_for(["N", "S", "W"], 14, 11) == (11, 11, 1, 0)
    r = duel("NS")
    g = r.game
    assert (g.w, g.h) == (14, 11) and len(g._lane("N")) == 12
    g.on_input("s", {"pos": 1.0})
    for _ in range(60):
        g.update(1 / 30)
    assert g.paddles["s"].pos == 13 - 3                          # Schläger fährt bis an die Ostwand
    r._draw()
    assert all(r.canvas.get(x, 5) != (60, 60, 60) for x in (0, 12, 13))   # kein weißer Rand mehr


def test_west_east_duel_runs_the_long_way():
    r = duel("WE")
    g = r.game
    assert len(g._lane("W")) == 9 and g.hi_x == 13
    g.serve_timer = 0
    g.x, g.y, g.vx, g.vy = 6.0, 1.2, 0.0, -6.0                    # gegen die Nordwand
    g.update(0.1)
    assert g.vy > 0 and all(p.lives == 3 for p in g.paddles.values())   # N ist Wand, kein Tor
    g.by_seat["E"].pos = 1.0
    g.x, g.y, g.vx, g.vy = 12.8, 8.5, 6.0, 0.0                   # an O vorbei
    g.update(0.1)
    assert g.by_seat["E"].lives == 2


@pytest.mark.parametrize("seats", ["NS", "WE"])
def test_ai_duel_on_whole_table_ends(seats):
    r = duel(seats, ai=True)
    for _ in range(30 * 400):
        r.tick(1 / 30)
        if r.result is not None:
            break
    assert r.result is not None


def test_ball_shown_in_front_of_paddle_is_a_hit_even_if_it_slides_off():
    """B5: Im letzten Bild lag der Ball direkt vor dem Schläger (x = 6, Schläger 4–6). Im letzten
    Takt rückt er schräg auf x = 7 – das zählt trotzdem als Treffer, weil man es so gesehen hat."""
    g = make_game()
    g.serve_timer = 0
    s = g.paddles["s"]
    s.pos = 4.0
    g.x, g.y, g.vx, g.vy = 6.9, 9.9, 9.0, 6.0
    g.update(1 / 30)
    assert s.lives == 3 and g.hits == 1 and g.vy < 0


def test_paddle_pulled_away_in_last_tick_still_hits():
    """B5: Der Schläger stand im letzten Bild unter dem Ball und fährt im selben Takt weg."""
    g = make_game()
    g.serve_timer = 0
    s = g.paddles["s"]
    s.pos = 4.4                                    # gezeichnet: 4, 5, 6
    g.on_input("s", {"axis": 1})                   # fährt nach rechts → 5, 6, 7
    g.x, g.y, g.vx, g.vy = 4.5, 9.9, 0.0, 6.0
    g.update(1 / 30)
    assert round(s.pos) == 5 and s.lives == 3 and g.hits == 1


def test_ball_far_from_paddle_in_last_frame_is_still_a_goal():
    g = make_game()
    g.serve_timer = 0
    s = g.paddles["s"]
    s.pos = 4.0
    g.x, g.y, g.vx, g.vy = 7.5, 9.9, 3.0, 6.0      # gezeichnet x = 7, direkt neben dem Schläger
    g.update(1 / 30)
    assert s.lives == 2
