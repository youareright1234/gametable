import random

import pytest

from gametable.display.canvas import Canvas
from gametable.games.attract import ANIMATIONS, CROSSFADE_S, AttractPlayer, catalog


@pytest.mark.parametrize("aid", list(ANIMATIONS))
def test_animation_runs_and_lights_something(aid):
    anim = ANIMATIONS[aid][1](14, 11, random.Random(3))
    c = Canvas(14, 11)
    lit_frames = 0
    for _ in range(30 * 20):                                # 20 s Spielzeit
        anim.update(1 / 30)
        c.clear()
        anim.render(c)
        lit_frames += any(c.freeze().data)
    assert lit_frames > 300                                 # zeigt die meiste Zeit etwas


def test_player_rotates_in_fixed_order():
    p = AttractPlayer(14, 11, random.Random(1), enabled=["radar", "plasma", "fire"], interval_s=5)
    assert p.enabled == ["plasma", "fire", "radar"]         # Reihenfolge aus dem Katalog
    seen = [p.current_id]
    for _ in range(30 * 16):
        p.update(1 / 30)
        if p.current_id != seen[-1]:
            seen.append(p.current_id)
    assert seen == ["plasma", "fire", "radar", "plasma"]


def test_shuffle_never_repeats_current():
    p = AttractPlayer(14, 11, random.Random(2), interval_s=5, shuffle=True)
    seen = [p.current_id]
    for _ in range(30 * 60):
        p.update(1 / 30)
        if p.current_id != seen[-1]:
            seen.append(p.current_id)
    assert len(seen) > 8 and all(a != b for a, b in zip(seen, seen[1:]))


def test_configure_validates():
    p = AttractPlayer(14, 11, random.Random(1))
    p.configure(enabled=["gibtsnicht"], interval_s=1)
    assert p.enabled == ["plasma"] and p.interval_s == 5     # nie leer, mindestens 5 s
    p.configure(enabled=["fire"])
    assert p.current_id == "fire"                            # abgewählte Animation wird verlassen


def test_single_animation_does_not_switch():
    p = AttractPlayer(14, 11, random.Random(1), enabled=["stars"], interval_s=5)
    for _ in range(30 * 12):
        p.update(1 / 30)
    assert p.current_id == "stars" and p.state()["next_in_s"] is None


def test_crossfade_blends_and_ends():
    p = AttractPlayer(14, 11, random.Random(1), enabled=["plasma", "fire"])
    c = Canvas(14, 11)
    p.show("fire")
    p.update(CROSSFADE_S / 2)
    p.render(c)                                              # gemischtes Bild, keine Ausnahme
    assert p.previous is not None
    p.update(CROSSFADE_S)
    assert p.previous is None
    with pytest.raises(ValueError):
        p.show("gibtsnicht")


def test_catalog_names():
    assert {"id": "fire", "name": "Feuer"} in catalog() and len(catalog()) == 7


def test_lamps_continue_the_north_row_above_their_columns():
    from gametable.games.attract import DEFAULT_LAMP_COLUMNS, north_lamps

    c = Canvas(14, 11)
    c.set(2, 0, (0, 0, 200))                                 # unter Feld 2 (Platz N): blau
    c.set(3, 0, (0, 0, 100))
    c.set(13, 5, (200, 0, 0))                                # Ostkante, aber nicht Nordzeile: zählt nicht
    north_lamps(c, DEFAULT_LAMP_COLUMNS)
    assert c.get_lamp(2) == (0, 0, 150)                      # Mittelwert der beiden Spalten
    assert c.get_lamp(4) == (0, 0, 0) and c.get_lamp(1) == (0, 0, 0)
