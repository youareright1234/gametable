from gametable.core.appstate import AppState
from gametable.core.runner import RESUME_S, GameRunner
from gametable.display.countdown import render_pause
from gametable.display.canvas import Canvas
from gametable.games.api import PlayerSlot
from gametable.games.registry import discover


class Out:
    def __init__(self):
        self.sent = []

    def send(self, pid, t, d=None):
        self.sent.append((pid, t, d))

    def broadcast(self, t, d=None):
        self.sent.append(("*", t, d))

    def send_spectators(self, *a):
        pass

    def runner_state(self, state):
        pass

    def runner_finished(self, result):
        pass


class Status:
    def __init__(self):
        self.games = []

    def set_game(self, content):
        self.games.append(content)


def runner(game="reaction"):
    out, status = Out(), Status()
    players = [PlayerSlot("a", "Anna", (255, 0, 0), "S", False, 1), PlayerSlot("b", "Ben", (0, 0, 255), "N", False, 2)]
    r = GameRunner(discover()[game], players, None, out, None, status, 14, 11, seed=1)
    r.game.start()
    r.state = AppState.PLAYING
    return r, out, status


def paused_msgs(out):
    return [d for _, t, d in out.sent if t == "game.paused"]


def test_pause_tells_everyone_who_paused_and_freezes_the_game():
    r, out, status = runner()
    r.toggle_pause("Anna")
    now = r.ctx.now
    r.tick(1 / 30)
    assert paused_msgs(out)[-1] == {"paused": True, "by": "Anna", "waiting": []}
    assert status.games[-1].text == "PAUSE" and r.state == AppState.PAUSED
    for _ in range(30):
        r.tick(1 / 30)
    assert r.ctx.now == now                                     # Spielzeit steht


def test_taps_during_pause_do_not_count():
    r, out, _ = runner()
    r.toggle_pause("Anna")
    r.tick(1 / 30)
    r.input("a", {"press": 1})                                 # wäre in der Wartephase ein Fehlstart
    r.tick(1 / 30)
    assert r.game.points["a"] == 0


def test_resume_counts_down_then_continues():
    r, out, status = runner()
    r.toggle_pause("Anna")
    r.tick(1 / 30)
    r.toggle_pause("Anna")
    r.tick(1 / 30)
    assert paused_msgs(out)[-1]["paused"] is False and r.resume_left > 0
    now = r.ctx.now
    countdowns = []
    for _ in range(int(RESUME_S * 30) - 2):
        r.tick(1 / 30)
    countdowns = [d["seconds"] for _, t, d in out.sent if t == "game.countdown"]
    assert countdowns == [3, 2, 1] and r.ctx.now == now          # während des Countdowns steht das Spiel
    for _ in range(4):
        r.tick(1 / 30)
    assert r.resume_left == 0 and r.ctx.now > now and r.state == AppState.PLAYING


def test_disconnect_pause_names_who_is_missing():
    r, out, _ = runner("ledtris")
    r.player_disconnected("b")
    r.tick(1 / 30)
    assert paused_msgs(out)[-1] == {"paused": True, "by": None, "waiting": ["Ben"]}
    r.player_reconnected("b")
    r.tick(1 / 30)
    assert paused_msgs(out)[-1]["paused"] is False and r.resume_left > 0


def test_pause_symbol_is_two_bars():
    c = Canvas(14, 11)
    render_pause(c)
    lit = {(x, y) for y in range(11) for x in range(14) if c.get(x, y) != (0, 0, 0)}
    assert len(lit) == 20 and {x for x, _ in lit} == {4, 5, 8, 9}
