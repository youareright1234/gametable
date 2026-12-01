from gametable.display.canvas import Canvas
from gametable.display.countdown import digit_cells, render_countdown, render_go, ring_cells

RED, BLUE, GREEN, YELLOW = (255, 0, 0), (0, 0, 255), (0, 255, 0), (255, 255, 0)
WHITE = (255, 255, 255)


def test_ring_covers_the_edge_once_clockwise():
    ring = ring_cells(14, 11)
    assert len(ring) == 46 and len({(x, y) for x, y, _ in ring}) == 46
    assert ring[0][:2] == (0, 0) and ring[1][:2] == (1, 0)                 # oben nach rechts
    assert {s for *_, s in ring} == {"N", "E", "S", "W"}


def test_digits_face_their_player():
    s, n = set(digit_cells("3", "S", 14, 11)), set(digit_cells("3", "N", 14, 11))
    assert {(13 - x, 10 - y) for x, y in s} == n                           # N ist S um 180° gedreht
    w = digit_cells("3", "W", 14, 11)
    assert all(1 <= x <= 5 for x, _ in w)                                  # liegt an der Westkante
    e = digit_cells("3", "E", 14, 11)
    assert all(8 <= x <= 12 for x, _ in e)


def test_four_digits_inside_ring_without_overlap():
    cells = [set(digit_cells(str(n), seat, 14, 11)) for seat in "NESW" for n in (1, 2, 3)]
    for i in range(0, 12, 3):
        for j in range(i + 3, 12, 3):
            for a in cells[i:i + 3]:
                for b in cells[j:j + 3]:
                    assert not a & b
    assert all(1 <= x <= 12 and 1 <= y <= 9 for c in cells for x, y in c)


def test_ring_in_player_colors_disappears_clockwise():
    c = Canvas(14, 11)
    render_countdown(c, 3, 0.0, [("W", RED), ("E", BLUE)], None)
    assert c.get(0, 5) == RED and c.get(13, 5) == BLUE and c.get(5, 0) == WHITE   # freie Seite weiß
    assert c.get(*digit_cells("3", "W", 14, 11)[0]) == RED
    c = Canvas(14, 11)
    render_countdown(c, 2, 0.5, [("W", RED), ("E", BLUE)], None)
    assert c.get(0, 0) == (0, 0, 0) and c.get(13, 5) == (0, 0, 0)          # erste Hälfte schon weg
    assert c.get(0, 5) == RED                                              # Westseite kommt zuletzt


def test_game_without_seats_shows_one_white_digit_facing_the_game():
    c = Canvas(14, 11)
    render_countdown(c, 1, 0.0, [("N", RED), ("S", BLUE)], "W")
    lit = {(x, y) for y in range(1, 10) for x in range(1, 13) if c.get(x, y) != (0, 0, 0)}
    assert lit == set(digit_cells("1", "W", 14, 11)) and c.get(5, 0) == WHITE


def test_go_flash_lights_whole_ring():
    c = Canvas(14, 11)
    render_go(c)
    assert all(c.get(x, y) == WHITE for x, y, _ in ring_cells(14, 11))
