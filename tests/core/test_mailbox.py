import threading

from gametable.core.mailbox import Mailbox


def test_newest_wins_and_counts_dropped():
    mb: Mailbox[int] = Mailbox()
    assert mb.put(1) is False
    assert mb.put(2) is True          # 1 war noch ungelesen
    assert mb.get(timeout=0) == 2
    assert mb.get(timeout=0) is None


def test_get_times_out():
    assert Mailbox().get(timeout=0.01) is None


def test_close_wakes_waiting_reader():
    mb: Mailbox[int] = Mailbox()
    result = []
    t = threading.Thread(target=lambda: result.append(mb.get(timeout=5)))
    t.start()
    mb.close()
    t.join(timeout=1)
    assert not t.is_alive()
    assert result == [None]
