import dataclasses

import pytest

from gametable.core.lobby import LobbyError
from gametable.core.seating import Seating
from gametable.games.api import PlayerSlot
from gametable.games.registry import discover


def slots(*ai):
    return [PlayerSlot(p, p.upper(), (1, 2, 3), "S", p in ai, i + 1) for i, p in enumerate("abc")]


def seating(game="pong", ai=()):
    return Seating(discover()[game].manifest, slots(*ai), None, {})


def test_table_proposes_seats_from_manifest():
    s = seating()
    assert [x.seat for x in s.slots] == ["N", "W", "E"] and not s.done


def test_pick_free_seat_resets_confirmation():
    s = seating()
    s.confirm("a")
    s.pick("a", "S")
    assert s.slots[0].seat == "S" and "a" not in s.confirmed


def test_seat_of_a_human_is_taken_but_ai_swaps():
    s = seating(ai=("b",))
    with pytest.raises(LobbyError) as err:
        s.pick("a", "E")
    assert err.value.code == "seat_taken"
    s.pick("a", "W")
    assert s.slots[0].seat == "W" and s.slots[1].seat == "N"


def test_all_humans_must_confirm_ai_never():
    s = seating(ai=("b",))
    s.confirm("a")
    assert not s.done
    s.confirm("c")
    assert s.done


def test_leaving_player_no_longer_blocks():
    s = seating()
    s.confirm("a")
    s.confirm("b")
    s.remove("c")
    assert s.done and len(s.slots) == 2


def test_fixed_seats_cannot_be_changed():
    m = dataclasses.replace(discover()["ledtris"].manifest)
    s = Seating(m, slots()[:2], None, {})
    assert [x.seat for x in s.slots] == ["W", "E"] and s.state()["fixed"]
    with pytest.raises(LobbyError):
        s.pick("a", "N")


def test_every_game_declares_a_seat_mode_and_seats_for_all_counts():
    for entry in discover().values():
        m = entry.manifest
        assert m.seat_mode in ("none", "choose", "fixed")
        assert all(len(m.seats[n]) == n for n in range(m.min_players, m.max_players + 1))
