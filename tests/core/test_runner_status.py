import asyncio

import pytest

from gametable.core import runner as runner_mod
from gametable.core.runner import GameRunner
from gametable.display.status import StatusContent
from gametable.display.status.api import WIDTH
from gametable.display.status.fonts import text_columns
from gametable.display.status.render import render
from gametable.games.api import PlayerSlot
from gametable.games.registry import discover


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


class Status:
    def __init__(self):
        self.games = []

    def set_game(self, content):
        self.games.append(content)


def runner(game, status, countdown=None):
    players = [PlayerSlot("a", "A", (255, 0, 0), "S", False), PlayerSlot("b", "B", (0, 0, 255), "N", False)]
    return GameRunner(discover()[game], players, None, Out(), None, status, 14, 11, seed=1, countdown_s=countdown)


@pytest.mark.parametrize("game", ["pixel", "pong", "ledtris", "snake", "reaction", "turmbau", "pixelangriff", "pixelflug", "airhockey"])
def test_countdown_sets_title_once_so_the_scroll_does_not_restart(game):
    status = Status()
    r = runner(game, status, countdown=0.25)

    async def main():
        await r._countdown()

    asyncio.run(main())
    assert len(status.games) == 1 and status.games[0].text == r.manifest.name


def test_long_name_scrolls_completely_during_countdown():
    title = runner("pixel", Status())._title()
    width = len(text_columns(title.text))
    assert width > WIDTH
    last_col = (WIDTH + width) / title.scroll_speed                  # s, bis der Text ganz durch ist
    assert last_col <= runner_mod.COUNTDOWN_S + 1e-6
    assert render(title, last_col) != render(title, 0)


def test_short_name_keeps_normal_speed():
    assert runner("pong", Status())._title().scroll_speed >= StatusContent.scroll_speed
