import random

import pytest

from gametable.core.runner import GameRunner, RunnerContext
from gametable.core.seats import SEAT_GEOMETRY
from gametable.display.canvas import Canvas
from gametable.games.api import FieldRect, PlayerSlot
from gametable.games.pixel.game import ERASER, MOVE_S, PALETTE, PixelCanvas, cell_to_world
from gametable.games.registry import discover

RED, BLUE = (255, 0, 0), (0, 0, 255)


class Out:
    def __init__(self):
        self.sent = []

    def send(self, *a):
        pass

    def broadcast(self, t, d=None):
        self.sent.append((t, d))

    def send_spectators(self, *a):
        pass

    def runner_state(self, s):
        pass

    def runner_finished(self, r):
        pass


def make_game(seats=("S", "N")):
    players = [PlayerSlot(s.lower(), s, RED, s, False, i + 1) for i, s in enumerate(seats)]
    ctx = RunnerContext(14, 11, FieldRect(14, 11, 0, 0), random.Random(1),
                        {p.pid: SEAT_GEOMETRY[p.seat] for p in players}, None)
    return PixelCanvas(ctx, players, None)


def test_move_paints_cells_in_own_view_and_stops_on_release():
    g = make_game()
    p = g.painters["s"]
    x, y = p.x, p.y
    g.on_input("s", {"move": "left"})
    assert (p.x, p.y) == (x - 1, y) and g.grid[y][x - 1] == p.color     # sofort ein Feld
    g.update(MOVE_S + 0.01)
    assert p.x == x - 2
    g.on_input("s", {"move": None})
    g.update(1.0)
    assert p.x == x - 2
    n = g.painters["n"]
    x = n.x
    g.on_input("n", {"move": "left"})                                 # N blickt nach Süden: links = Osten
    assert n.x == x + 1


def test_pen_up_moves_without_painting_and_edge_stops():
    g = make_game()
    p = g.painters["s"]
    g.on_input("s", {"pen": 1})
    assert not p.pen
    g.on_input("s", {"move": "up"})
    assert g.grid[p.y][p.x] is None
    g.on_input("s", {"move": None})
    p.x = 0
    g.on_input("s", {"move": "left"})
    assert p.x == 0


def test_palette_eraser_and_clear():
    g = make_game()
    p = g.painters["s"]
    g.on_input("s", {"color": 3})
    g.on_input("s", {"paint": [[1, 1]]})
    assert g.grid[1][1] == 3
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(1, 1) == PALETTE[3] and c.get_lamp(1) == PALETTE[3]   # Spielerfeld zeigt die Farbe
    g.on_input("s", {"color": ERASER})
    g.on_input("s", {"paint": [[1, 1]]})
    assert g.grid[1][1] is None and p.color == ERASER
    g.on_input("s", {"color": 99})
    assert p.color == ERASER                                            # ungültig
    g.grid[0][0] = 1
    g.on_input("n", {"clear": 1})
    assert all(c is None for row in g.grid for c in row)


@pytest.mark.parametrize("seat,cols,rows", [("S", 14, 11), ("N", 14, 11), ("W", 11, 14), ("E", 11, 14)])
def test_grid_view_matches_seat_and_paint_lands_where_seen(seat, cols, rows):
    g = make_game((seat,))
    assert sorted({cell_to_world(seat, c, r) for c in range(cols) for r in range(rows)}) == \
        sorted((x, y) for x in range(14) for y in range(11))             # jede LED genau einmal
    g.on_input(seat.lower(), {"color": 2, "paint": [[0, 0]]})
    view = g.player_view(seat.lower())["rows"]
    assert len(view) == rows and len(view[0]) == cols and view[0][0] == "2"


def test_bad_paint_input_is_ignored():
    g = make_game()
    g.on_input("s", {"paint": [[99, 99], "x", [1], [2, 2]]})
    assert g.grid[2][2] is not None


def test_cursor_only_shows_with_thumb_control():
    g = make_game(("S",))
    p = g.painters["s"]
    g.ctx.now = 0.0                                          # Blinkphase „an“
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(p.x, p.y) != (0, 0, 0)                      # Daumen: Leuchtpunkt sichtbar
    g.on_input("s", {"cursor": False})
    g.on_input("s", {"paint": [[1, 1]]})
    g.update(5.0)
    for g.ctx.now in (0.0, 0.3):                             # beide Blinkphasen
        c = Canvas(14, 11)
        g.render(c)
        assert c.get(p.x, p.y) == (0, 0, 0)                  # Raster: kein Leuchtpunkt, auch nach Sekunden
    assert c.get(1, 1) == PALETTE[p.color]
    g.on_input("s", {"cursor": True})
    g.ctx.now = 0.0
    c = Canvas(14, 11)
    g.render(c)
    assert c.get(p.x, p.y) != (0, 0, 0)                      # zurück auf Daumen


def test_disconnect_keeps_running_and_game_ends_when_all_gone():
    players = [PlayerSlot("a", "A", RED, "S", False), PlayerSlot("b", "B", BLUE, "N", False)]
    out = Out()
    r = GameRunner(discover()["pixel"], players, None, out, None, None, 14, 11, seed=1)
    r.game.start()
    r.game.on_input("a", {"move": "up"})
    r.player_disconnected("a")
    assert not r.paused and r.game.painters["a"].move is None           # keine Pause, Punkt bleibt stehen
    r.tick(1 / 30)
    r.player_removed("a")
    r.tick(1 / 30)
    assert r.result is None
    r.player_left("b")
    r.tick(1 / 30)
    assert r.result is not None and r.result.text == "Leinwand geschlossen"


def test_manifest():
    m = discover()["pixel"].manifest
    assert m.min_players == 1 and m.on_disconnect == "freeze" and not m.supports_ai and m.settings_schema is None
