from gametable.display.canvas import Canvas


def test_set_get_and_clipping():
    c = Canvas(14, 11)
    c.set(0, 0, (255, 0, 0))
    c.set(13, 10, (1, 2, 3))
    c.set(-1, 0, (9, 9, 9))           # außerhalb → ignoriert
    c.set(14, 0, (9, 9, 9))
    assert c.get(0, 0) == (255, 0, 0)
    assert c.get(13, 10) == (1, 2, 3)
    assert c.get(99, 99) == (0, 0, 0)


def test_values_are_clamped():
    c = Canvas(2, 2)
    c.set(0, 0, (300, -5, 128))
    assert c.get(0, 0) == (255, 0, 128)


def test_freeze_is_row_major_snapshot():
    c = Canvas(3, 2)
    c.set(1, 1, (10, 20, 30))
    f = c.freeze()
    assert len(f.data) == 3 * 2 * 3
    assert f.data[(1 * 3 + 1) * 3:(1 * 3 + 1) * 3 + 3] == bytes((10, 20, 30))
    c.clear((5, 5, 5))
    assert f.pixel(1, 1) == (10, 20, 30)   # Snapshot bleibt unverändert


def test_line_and_rect():
    c = Canvas(5, 5)
    c.line(0, 0, 4, 4, (1, 1, 1))
    assert all(c.get(i, i) == (1, 1, 1) for i in range(5))
    c.clear()
    c.rect(1, 1, 3, 3, (2, 2, 2), fill=False)
    assert c.get(1, 1) == (2, 2, 2) and c.get(3, 3) == (2, 2, 2)
    assert c.get(2, 2) == (0, 0, 0)


def test_sub_canvas_offsets_and_clips():
    c = Canvas(14, 11)
    field = c.sub(1, 0, 11, 11)       # 11×11-Spielfeld wie bei Pong
    field.set(0, 0, (7, 7, 7))
    field.set(11, 0, (9, 9, 9))       # außerhalb des Feldes, obwohl in der Matrix
    assert c.get(1, 0) == (7, 7, 7)
    assert c.get(12, 0) == (0, 0, 0)
    field.clear((1, 1, 1))
    assert c.get(0, 0) == (0, 0, 0) and c.get(11, 10) == (1, 1, 1) and c.get(12, 10) == (0, 0, 0)


def test_lamps_are_part_of_the_frame_and_cleared():
    c = Canvas(2, 2)
    c.lamp(4, (300, 5, -1))                                # wird geklemmt
    f = c.freeze()
    assert f.lamp(4) == (255, 5, 0) and f.lamp(1) == (0, 0, 0) and len(f.lamps) == 12
    c.clear()
    assert c.freeze().lamps == bytes(12)
