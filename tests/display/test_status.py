from gametable.display.status.api import StatusContent
from gametable.display.status.fonts import text_columns
from gametable.display.status.render import pack, render
from gametable.display.status.service import StatusService


def pixels(bitmap: bytes) -> set[tuple[int, int]]:
    return {(x, y) for y in range(8) for x in range(32) if bitmap[y * 4 + x // 8] & (0x80 >> (x % 8))}


def test_pack_msb_is_left_pixel():
    cols = [0] * 32
    cols[0] = 0x01      # x=0, y=0
    cols[31] = 0x80     # x=31, y=7
    assert pixels(pack(cols)) == {(0, 0), (31, 7)}


def test_short_text_is_centered_and_static():
    c = StatusContent(kind="text", text="HI")
    a = render(c, 0)
    assert a == render(c, 10)
    xs = {x for x, _ in pixels(a)}
    width = len(text_columns("HI"))
    assert min(xs) == (32 - width) // 2


def test_scroll_moves_left_and_wraps():
    c = StatusContent(kind="scroll", text="GAMETABLE", scroll_speed=10)
    assert pixels(render(c, 0)) == set()                   # beginnt rechts außerhalb
    one = pixels(render(c, 0.5))                            # 5 px hereingelaufen
    assert one and min(x for x, _ in one) == 27
    slow = StatusContent(kind="scroll", text="GAMETABLE", scroll_speed=1)
    period = len(text_columns("GAMETABLE")) + 12
    for t in (100, 117, 140):                               # nach dem ersten Durchlauf periodisch
        assert render(slow, t) == render(slow, t + period)
        assert pixels(render(slow, t))                      # nie komplett leer


def test_long_text_kind_text_scrolls():
    c = StatusContent(kind="text", text="DIESER TEXT IST ZU LANG")
    assert render(c, 0) != render(c, 1)


def test_scores_use_four_fields():
    bm = render(StatusContent(kind="scores", scores=("1", "2", "10", "-")), 0)
    px = pixels(bm)
    for field in range(4):
        assert any(field * 8 <= x < field * 8 + 8 for x, _ in px)


def test_priorities_notice_game_idle():
    s = StatusService([], fps=20)
    idle = StatusContent(kind="text", text="IDLE")
    game = StatusContent(kind="text", text="1:0")
    note = StatusContent(kind="text", text="ANNA+")
    s.set_idle(idle)
    s.tick(0.0)
    assert s._shown == idle
    s.set_game(game)
    s.tick(0.1)
    assert s._shown == game
    s.notify(note, seconds=1.0)
    s.tick(0.2)
    assert s._shown == note
    s.tick(1.3)                    # Hinweis abgelaufen
    assert s._shown == game
    s.set_game(None)
    s.tick(1.4)
    assert s._shown == idle


def test_unchanged_bitmap_is_not_written_again():
    s = StatusService([], fps=20)
    s.set_idle(StatusContent(kind="text", text="OK"))
    assert s.tick(0.0) is not None
    assert s.tick(0.05) is None


def test_empty_scores_leave_their_width_to_the_others():
    two = render(StatusContent(kind="scores", scores=("12", "", "7", "")), 0)
    assert two == render(StatusContent(kind="scores", scores=("12", "7")), 0)
    assert two != render(StatusContent(kind="scores", scores=("12", "7", "0", "0")), 0)
