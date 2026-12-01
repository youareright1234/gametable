import random
import time

from gametable.core.runner import GameRunner, RunnerContext
from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import Canvas
from gametable.games.api import FieldRect, PlayerSlot
from gametable.games.pixelflug.game import (FIGURE_X, FLAP, GAP, GAP_EASY, GAP_START, GRAVITY, H, HOVER_S, PILLAR_RGB,
                                            SPACING, W, Pillar, Pixelflug, PixelflugSettings)
from gametable.games.registry import discover

RED, BLUE = (255, 0, 0), (0, 0, 255)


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
    players = [PlayerSlot("a", "Anna", RED, "S", False, 1), PlayerSlot("b", "Ben", BLUE, "S", False, 2)][:n]
    ctx = RunnerContext(14, 11, FieldRect(14, 11, 0, 0), random.Random(seed),
                        {p.pid: SEAT_GEOMETRY[p.seat] for p in players}, None)
    ctx.records = records or {}
    g = Pixelflug(ctx, players, PixelflugSettings(**settings))
    g.start()
    return g


def tick(g, dt=1 / 30):
    g.update(dt)
    g.ctx.now += dt


def test_registry_finds_pixelflug_as_tournament_game():
    e = discover()["pixelflug"]
    m = e.manifest
    assert m.tournament and m.max_players == 2 and m.seat_mode == "none" and m.facing == "S"
    assert m.seats[2] == ("S", "S")
    assert (e.controller_dir / "index.js").exists()
    for name in ("flap", "point", "crash"):
        assert (e.path / "sounds" / f"{name}.wav").exists()


def test_figures_hover_until_first_press_then_fall():
    g = make_game()
    a, b = g.figures["a"], g.figures["b"]
    y0 = a.y
    for _ in range(15):
        tick(g)
    assert a.y == y0 and not a.started                      # schwebt noch
    g.on_input("a", {"flap": 1})
    assert a.started and a.vy == -FLAP
    for _ in range(int(HOVER_S * 30)):
        tick(g)
    assert b.started and b.y > y0                          # nach der Schwebezeit fällt auch b


def test_flap_lifts_about_jump_height():
    g = make_game(1)
    g.pillars = []
    f = g.figures["a"]
    f.started, f.y = True, 8.0
    g.on_input("a", {"flap": 1})
    top = f.y
    for _ in range(30):
        tick(g)
        top = min(top, f.y)
    jump = FLAP * FLAP / (2 * GRAVITY)
    assert abs((8.0 - top) - jump) < 0.4


def test_physics_does_not_depend_on_frame_rate():
    ys = []
    for dt in (1 / 30, 1 / 60):
        g = make_game(1)
        g.pillars = []
        f = g.figures["a"]
        f.started, f.y = True, 5.0
        g.on_input("a", {"flap": 1})
        for _ in range(round(0.5 / dt)):
            g.update(dt)
        ys.append(f.y)
    assert abs(ys[0] - ys[1]) < 0.15


def test_pillars_come_from_the_east_with_bounded_gaps():
    g = make_game(seed=3)
    assert g.pillars[0].x > W - 1                           # erste Säule noch außerhalb des Bildes
    x0 = g.pillars[0].x
    tick(g)
    assert g.pillars[0].x < x0                              # läuft nach Westen
    for _ in range(30 * 40):
        for f in g.figures.values():                       # Figuren unsterblich halten
            f.alive, f.y = True, 5.0
        tick(g)
    tops = [p.top for p in g.pillars]
    for p in g.pillars:
        assert 1 <= p.top and p.top + p.gap <= H - 1
    assert all(abs(x - y) <= 3 for x, y in zip(tops, tops[1:]))
    xs = [p.x for p in g.pillars]
    assert all(abs((b - a) - SPACING) < 1e-6 for a, b in zip(xs, xs[1:]))


def test_first_gaps_are_larger():
    g = make_game()
    assert g.pillars[0].gap == GAP_START
    while g.made < GAP_EASY + 2:
        g._add_pillar(g.pillars[-1].x + SPACING)
    assert g.pillars[-1].gap == GAP


def test_through_the_gap_scores_for_everyone_still_flying():
    g = make_game()
    g.pillars = [Pillar(FIGURE_X + 0.05, 3, 4)]
    for f in g.figures.values():
        f.started, f.y, f.vy = True, 4.5, 0.0
    g.figures["b"].alive = False
    for _ in range(3):
        g.figures["a"].vy = 0.0
        tick(g)
    assert g.figures["a"].alive and g.figures["a"].score == 1 and g.figures["b"].score == 0


def test_pillar_in_the_figure_column_crashes_outside_the_gap():
    g = make_game()
    g.pillars = [Pillar(FIGURE_X + 0.5, 3, 4)]
    a, b = g.figures["a"], g.figures["b"]
    a.started, a.y, a.vy = True, 2.5, 0.0                   # Zeile 2: über der Lücke
    b.started, b.y, b.vy = True, 4.5, 0.0                   # in der Lücke
    g.update(0.0)
    assert not a.alive and b.alive and g.out_order == ["a"]


def test_top_and_bottom_edge_crash():
    g = make_game()
    g.pillars = []
    a, b = g.figures["a"], g.figures["b"]
    a.started, a.y, a.vy = True, 0.05, -5.0
    b.started, b.y, b.vy = True, H - 0.05, 5.0
    tick(g)
    assert not a.alive and not b.alive


def test_duel_ends_when_both_crashed_and_more_pillars_win():
    g = make_game()
    a, b = g.figures["a"], g.figures["b"]
    a.score, b.score = 4, 6
    a.alive = False
    g.out_order = ["a"]
    b.started, b.y, b.vy = True, H - 0.01, 5.0
    g.pillars = []
    tick(g)
    r = g.result()
    assert r.winners == ["b"] and r.ranking == ["b", "a"] and "6" in r.text and r.highscore is None


def test_tie_goes_to_both_but_ranking_by_who_flew_longer():
    g = make_game()
    for f in g.figures.values():
        f.score, f.started, f.vy = 3, True, 5.0
    g.figures["a"].y = H - 0.01
    g.figures["b"].y = 5.0
    g.pillars = []
    tick(g)
    assert not g.figures["a"].alive and g.result() is None  # b fliegt weiter
    g.figures["b"].y = H - 0.01
    tick(g)
    r = g.result()
    assert set(r.winners) == {"a", "b"} and r.ranking == ["b", "a"] and r.text.startswith("Unentschieden")


def test_solo_record_and_ai_stand_in_gets_none():
    g = make_game(1, records={"": 2})
    f = g.figures["a"]
    f.score, f.started, f.y, f.vy = 5, True, H - 0.01, 5.0
    g.pillars = []
    tick(g)
    r = g.result()
    assert r.highscore == 5 and "neuer Rekord" in r.text
    assert make_game(1, records={"": 80}).status_view().scores == ("0", "R80", "", "")
    g = make_game(1)
    g.on_player_disconnected("a")
    f = g.figures["a"]
    f.started, f.y, f.vy = True, H - 0.01, 5.0
    tick(g)
    assert g.result().highscore is None


def test_render_pillar_figures_and_shared_pixel_alternates():
    g = make_game()
    g.pillars = [Pillar(8.4, 3, 4)]
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(8, 0) == PILLAR_RGB and c.get(8, 4) == (0, 0, 0)    # Säule mit Lücke in Zeile 3–6
    row = g.figures["a"].row
    seen = set()
    for i in range(6):
        g.ctx.now = i / 6
        c = Canvas(14, 11)
        g.render(c)
        seen.add(c.get(FIGURE_X, row))
    assert seen == {RED, BLUE}                              # beide auf demselben Pixel: Farbe wechselt
    assert c.get_lamp(1) == RED and c.get_lamp(2) == BLUE


def test_player_view_and_input_from_crashed_is_ignored():
    g = make_game()
    a = g.figures["a"]
    a.alive = False
    g.on_input("a", {"flap": 1})
    assert a.vy == 0.0
    v = g.player_view("b")
    assert v["alive"] and not v["solo"] and [r["name"] for r in v["table"]] == ["Anna", "Ben"]


def test_ai_vs_ai_ends_harder_scores_more_and_is_fast():
    totals = {"a": 0, "b": 0}
    times = []
    for seed in range(6):
        players = [PlayerSlot("a", "A", RED, "S", True, 1), PlayerSlot("b", "B", BLUE, "S", True, 2)]
        r = GameRunner(discover()["pixelflug"], players, PixelflugSettings(), Out(), None, None, 14, 11, seed=seed,
                       ai_difficulty={"a": 0.2, "b": 0.85})
        r.game.start()
        for _ in range(30 * 400):
            t0 = time.perf_counter()
            r.tick(1 / 30)
            times.append(time.perf_counter() - t0)
            if r.result is not None:
                break
        assert r.result is not None
        totals["a"] += r.result.scores["a"]
        totals["b"] += r.result.scores["b"]
    assert totals["b"] > totals["a"]
    assert sorted(times)[int(len(times) * 0.95)] < 0.02
