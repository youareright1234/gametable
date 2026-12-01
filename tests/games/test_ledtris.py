import random
import time

import pytest

from gametable.core.records import Records
from gametable.core.runner import GameRunner, RunnerContext
from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import Canvas
from gametable.display.status.render import render as status_render
from gametable.games.api import FieldRect, PlayerSlot
from gametable.games.ledtris.game import CLEAR_TIME, H, LOCK_DELAY, PIECES, SHAPES, W, Ledtris, LedtrisSettings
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


def make_game(seats=("W", "E"), seed=1, best=None, **settings):
    names = {"W": ("w", "Nora", RED), "E": ("e", "Sven", BLUE)}
    players = [PlayerSlot(names[s][0], names[s][1], names[s][2], s, False, i + 1) for i, s in enumerate(seats)]
    ctx = RunnerContext(14, 11, FieldRect(14, 11, 0, 0), random.Random(seed),
                        {p.pid: SEAT_GEOMETRY[p.seat] for p in players}, None)
    ctx.records = {} if best is None else {"hoch": best}       # Rekord gilt für das Spiel allein
    g = Ledtris(ctx, players, LedtrisSettings(**settings))
    g.start()
    return g


def test_every_piece_has_3_or_4_cells_and_no_long_bar():
    assert len(PIECES) == 6
    for name, rots in SHAPES.items():
        assert len(rots) == 4 and all(len(r) in (3, 4) for r in rots)
        assert all(max(max(x, y) for x, y in r) < 3 for r in rots)   # nichts länger als 3


def test_both_players_get_the_same_piece_sequence():
    g = make_game()
    seq_n, seq_s = [], []
    for _ in range(14):
        seq_n.append(g.boards["w"].piece)
        seq_s.append(g.boards["e"].piece)
        g.on_input("w", {"act": "drop"})
        g.on_input("e", {"act": "drop"})
        if g.result() is not None:
            break
    assert seq_n == seq_s


def test_left_right_are_from_own_view_and_n_is_rotated():
    g = make_game()
    s, n = g.boards["e"], g.boards["w"]
    s.grid = [[None] * W for _ in range(H)]
    x0 = s.x
    g.on_input("e", {"act": "left"})
    assert s.x == x0 - 1
    c = Canvas(14, 11)
    g.render(c)
    # W stapelt an der Westkante (obere Hälfte), E an der Ostkante (untere Hälfte); Steine starten gegenüber
    ec, er = s.cells()[0]
    assert c.get(er, 10 - ec) == PIECES[s.piece][1]
    wc, wr = n.cells()[0]
    assert c.get(13 - wr, wc) == PIECES[n.piece][1]
    assert all(0 <= wc < 5 for wc, _ in n.cells())           # W bleibt oben
    assert all(10 - ec >= 6 for ec, _ in s.cells())          # E bleibt unten


def test_piece_falls_toward_own_edge_and_locks():
    g = make_game(("W",))
    b = g.boards["w"]
    y0 = b.y
    for _ in range(40):
        g.update(1 / 30)
    assert b.y > y0
    first = b.piece
    b.y = b.ghost_y()
    g.update(LOCK_DELAY + 0.01)
    assert b.pieces == 1 and any(b.grid[H - 1]) and b.seq == 2 and b.piece is not None
    assert first is not None


def test_full_row_flashes_then_is_removed_and_scores():
    g = make_game()                                          # Brett von S im Duell: 7 breit
    b = g.boards["e"]
    b.grid[H - 1] = [(9, 9, 9)] * (W - 3) + [None] * 3
    b.piece, b.rot = "stab", 0
    b.x, b.y = W - 3, 0
    g.on_input("e", {"act": "drop"})
    assert b.clearing == [H - 1] and b.lines == 1 and b.score == 1 + 10   # 1 Stein + 1 Reihe
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(H - 1, 10) == (255, 255, 255) or c.get(H - 1, 6) == (255, 255, 255)   # Zeile an der Ostkante
    g.update(CLEAR_TIME + 0.01)
    assert not b.clearing and b.score == 1 + 10 + 50    # Brett leer → Bonus
    assert all(cell is None for cell in b.grid[H - 1])  # Reihe ist weg


def test_rotation_kicks_off_the_wall():
    g = make_game()                                          # Brett von S im Duell: 7 breit
    b = g.boards["e"]
    b.grid = [[None] * W for _ in range(H)]
    b.piece, b.rot, b.x, b.y = "stab", 1, W - 1, 3       # senkrecht an der rechten Wand
    g.on_input("e", {"act": "rotate"})
    assert b.rot == 2 and all(0 <= c < W for c, _ in b.cells())


def test_topping_out_ends_duel_immediately_other_wins():
    g = make_game()
    n = g.boards["w"]
    n.score = 999                                        # Punkte zählen dann nicht
    n.grid = [[(9, 9, 9)] * W for _ in range(H)]
    n.grid[H - 1][0] = None                              # keine volle Reihe
    n.piece = None
    g._spawn(n)
    r = g.result()
    assert r is not None and r.winners == ["e"] and "zu hoch" in r.text and r.highscore is None


def test_time_up_higher_score_wins_and_tie_is_draw():
    g = make_game(minutes=2)
    g.boards["w"].score, g.boards["e"].score = 40, 25
    g.time = 2 * 60 - 0.01
    g.update(0.02)
    assert g.result().winners == ["w"] and g.result().text == "Nora gewinnt 40:25"
    g = make_game(minutes=2)
    g.time = 120
    g.update(0.01)
    assert g.result().winners == [] and g.result().text.startswith("Unentschieden")


def test_solo_reports_highscore_and_record_text():
    g = make_game(("W",), best=10)
    g.boards["w"].score = 25
    g.time = 3 * 60
    g.update(0.01)
    r = g.result()
    assert r.highscore == 25 and "neuer Rekord" in r.text
    g = make_game(("W",), best=100)
    g.boards["w"].score = 25
    g.on_player_left("w")
    assert g.result().text == "25 Punkte (Rekord 100)"


def test_player_left_in_duel_forfeits():
    g = make_game()
    g.on_player_left("e")
    assert g.result().winners == ["w"] and "aufgegeben" in g.result().text


def test_status_shows_both_scores_and_time_bar():
    g = make_game()
    g.boards["w"].score, g.boards["e"].score = 12, 7
    g.time = 90
    st = g.status_view()
    assert st.scores == ("12", "7", "", "") and st.bar == pytest.approx(0.5)
    bm = status_render(st, 0)
    assert bm[7 * 4] == 0xFF and bm[7 * 4 + 2] == 0                  # Balken halb voll
    solo = make_game(("W",), best=80).status_view()
    assert solo.scores == ("0", "R80", "", "")


def test_player_view_has_next_piece_and_opponent():
    g = make_game()
    v = g.player_view("e")
    assert v["opponent"] == {"name": "Nora", "score": 0} and v["best"] is None
    assert v["next"] and v["next_color"].startswith("#") and v["time_left"] == 180


def test_runner_grace_expiry_lets_ai_take_over():
    entry = discover()["ledtris"]
    players = [PlayerSlot("w", "Nora", RED, "W", False, 1), PlayerSlot("e", "Sven", BLUE, "E", False, 2)]
    r = GameRunner(entry, players, LedtrisSettings(), Out(), None, None, 14, 11, seed=1)
    r.game.start()
    r.player_disconnected("e")
    assert r.paused
    r.player_removed("e")
    r.tick(1 / 30)
    assert not r.paused and "e" in r.takeover


def test_solo_with_ai_stand_in_gets_no_record():
    g = make_game(("W",))
    g.boards["w"].score = 90
    g.on_player_disconnected("w")
    g.on_player_left("w")
    assert g.result().highscore is None and "Rekord" not in g.result().text


def test_ai_clears_lines_and_harder_beats_easier():
    entry = discover()["ledtris"]
    scores = {"w": 0, "e": 0}
    lines = 0
    for seed in range(3):
        players = [PlayerSlot("w", "Leicht", RED, "W", True, 1), PlayerSlot("e", "Schwer", BLUE, "E", True, 2)]
        r = GameRunner(entry, players, LedtrisSettings(minutes=2), Out(), None, None, 14, 11, seed=seed,
                       ai_difficulty={"w": 0.2, "e": 0.85})
        r.game.start()
        for _ in range(30 * 130):
            r.tick(1 / 30)
            if r.result is not None:
                break
        assert r.result is not None
        lines += r.game.boards["e"].lines
        scores["w"] += r.game.boards["w"].score
        scores["e"] += r.game.boards["e"].score
    assert lines >= 5                                    # räumt wirklich ab
    assert scores["e"] > scores["w"]


def test_random_play_is_fast_and_ends():
    entry = discover()["ledtris"]
    players = [PlayerSlot("w", "Nora", RED, "W", False), PlayerSlot("e", "Sven", BLUE, "E", False)]
    r = GameRunner(entry, players, LedtrisSettings(minutes=2), Out(), None, None, 14, 11, seed=3, margin=60)
    r.game.start()
    rng = random.Random(5)
    times = []
    for _ in range(30 * 130):
        for pid in ("w", "e"):
            if rng.random() < 0.3:
                r.game.on_input(pid, {"act": rng.choice(["left", "right", "rotate", "rotate", "drop"])})
        t0 = time.perf_counter()
        r.tick(1 / 30)
        times.append(time.perf_counter() - t0)
        if r.result is not None:
            break
    assert r.result is not None
    times.sort()
    assert times[int(len(times) * 0.95)] < 0.02    # p95; einzelne Ausreißer (Auslagern, GC) zählen nicht


def test_records_keep_only_better_scores(tmp_path):
    rec = Records(tmp_path / "records.json")
    assert rec.offer("ledtris", 50, "Anna") and not rec.offer("ledtris", 40, "Ben")
    assert Records(tmp_path / "records.json").get("ledtris") == 50
    assert not rec.offer("ledtris", 0, "X")


def test_manifest_seats():
    m = discover()["ledtris"].manifest
    assert m.name == "LEDtris" and m.seats == {1: ("W",), 2: ("W", "E")} and m.seat_mode == "fixed" and m.supports_ai


def test_solo_uses_11_by_14_from_west_with_own_record():
    g = make_game(("W",), best=70)
    b = g.boards["w"]
    assert b.w == 11 and len(b.grid) == 14 and g.variant == "hoch" and g.best == 70
    b.grid[H - 1] = [(9, 9, 9)] * 8 + [None] * 3
    b.piece, b.rot, b.x, b.y = "stab", 0, 8, 0
    g.on_input("w", {"act": "drop"})
    assert b.clearing == [H - 1]                                   # volle Reihe = 11 Felder
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(0, 10) == (255, 255, 255)                         # Reihe liegt an der Westkante
    b.score = 90
    g.on_player_left("w")
    r = g.result()
    assert r.highscore == 90 and r.highscore_variant == "hoch" and "neuer Rekord" in r.text


def test_duel_boards_are_5_by_14_with_free_divider_row():
    g = make_game()
    g.ctx.margin = 60
    assert all(b.w == 5 and len(b.grid) == 14 for b in g.boards.values()) and g.variant == ""
    c = Canvas(14, 11)
    g.render(c)
    assert all(c.get(x, 5) == (60, 60, 60) for x in range(14))


def test_records_are_kept_per_variant(tmp_path):
    rec = Records(tmp_path / "records.json")
    rec.offer("ledtris", 40, "Anna")
    rec.offer("ledtris:hoch", 25, "Ben")
    rec.offer("pong", 3, "X")
    assert Records(tmp_path / "records.json").variants("ledtris") == {"": 40, "hoch": 25}
