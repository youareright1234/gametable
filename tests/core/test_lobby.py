import pytest

from gametable.core.appstate import AppState, next_idle_state
from gametable.core.lobby import PALETTE, Lobby, LobbyError


def join(lobby, name=None, token=None, color=None):
    return lobby.join(token, name, color)[0]


def test_first_players_get_numbers_in_order_and_unique_colors():
    lobby = Lobby()
    a, b, c, d = (join(lobby, n) for n in "ABCD")
    assert [m.number for m in (a, b, c, d)] == [1, 2, 3, 4]
    assert len({m.color for m in (a, b, c, d)}) == 4
    assert lobby.host == a.pid


def test_reconnect_with_token_keeps_player():
    lobby = Lobby()
    a = join(lobby, "Anna")
    lobby.disconnect(a.pid, now=10)
    again, new = lobby.join(a.token, None)
    assert not new and again is a and a.connected
    assert [e.kind for e in lobby.events] == ["join", "lost", "back"]


def test_unknown_token_creates_new_player():
    lobby = Lobby()
    _, new = lobby.join("erfunden", "X")
    assert new


def test_fifth_player_is_spectator_and_moves_up_when_seat_frees():
    lobby = Lobby()
    players = [join(lobby, n) for n in "ABCD"]
    e = join(lobby, "E", color=PALETTE[7])
    assert e.role == "spectator" and lobby.queue == [e.pid]
    lobby.disconnect(players[1].pid, now=0)
    assert lobby.expire(now=30, grace_s=60) == []          # Schonfrist läuft noch
    lobby.expire(now=61, grace_s=60)
    assert e.role == "player" and e.number == 2 and lobby.queue == []
    assert e.color == PALETTE[7]                             # Wunschfarbe war frei
    assert any(ev.kind == "promoted" and ev.pid == e.pid for ev in lobby.events)


def test_queue_limit():
    lobby = Lobby(max_spectators=1)
    for n in "ABCDE":
        join(lobby, n)
    with pytest.raises(LobbyError) as err:
        join(lobby, "F")
    assert err.value.code == "full"


def test_host_moves_to_next_player_when_host_leaves():
    lobby = Lobby()
    a, b = join(lobby, "A"), join(lobby, "B")
    lobby.disconnect(a.pid, now=0)
    assert lobby.host == a.pid                              # während der Schonfrist bleibt er Host
    lobby.expire(now=100, grace_s=60)
    assert lobby.host == b.pid


def test_host_transfer_and_permissions():
    lobby = Lobby()
    a, b = join(lobby, "A"), join(lobby, "B")
    with pytest.raises(LobbyError, match="Spielleiter"):
        lobby.set_ai(b.pid, 3, True)
    lobby.set_host(a.pid, b.pid)
    assert lobby.host == b.pid


def test_color_rules():
    lobby = Lobby()
    a, b = join(lobby, "A"), join(lobby, "B")
    with pytest.raises(LobbyError) as err:
        lobby.set_color(b.pid, a.color)
    assert err.value.code == "color_taken"
    with pytest.raises(LobbyError):
        lobby.set_color(b.pid, "#123456")                   # nicht in der Palette
    free = next(c for c in PALETTE if c not in (a.color, b.color))
    lobby.set_color(b.pid, free.upper())
    assert b.color == free


def test_number_change_and_conflict():
    lobby = Lobby()
    a, b = join(lobby, "A"), join(lobby, "B")
    lobby.set_number(a.pid, 4)
    assert a.number == 4
    with pytest.raises(LobbyError) as err:
        lobby.set_number(a.pid, b.number)
    assert err.value.code == "number_taken"
    with pytest.raises(LobbyError) as err:
        lobby.set_number(a.pid, 5)
    assert err.value.code == "bad_number"
    c = join(lobby, "C")
    assert c.number == 1                                     # kleinste freie Nummer


def test_taking_the_number_of_an_ai_replaces_it():
    lobby = Lobby()
    a = join(lobby, "A")
    lobby.set_ai(a.pid, 3, True)
    lobby.set_number(a.pid, 3)
    assert a.number == 3 and not any(m.ai for m in lobby.members.values())


def test_human_replaces_ai():
    lobby = Lobby()
    a = join(lobby, "A")
    lobby.set_ai(a.pid, 2, True)
    lobby.set_ai(a.pid, 3, True)
    lobby.set_ai(a.pid, 4, True)
    assert len(lobby.seated()) == 4
    b = join(lobby, "B")                                     # alle Plätze besetzt, aber KI zählt als frei
    assert b.role == "player" and b.number == 2
    assert sum(m.ai for m in lobby.members.values()) == 2


def test_spectator_cannot_take_a_number():
    lobby = Lobby()
    for n in "ABCD":
        join(lobby, n)
    e = join(lobby, "E")
    with pytest.raises(LobbyError) as err:
        lobby.set_number(e.pid, 1)
    assert err.value.code == "spectator"
    lobby.set_name(e.pid, "  Eva   Maria  ")               # Name geht auch als Zuschauer
    assert e.name == "Eva Maria"


def test_locked_lobby_makes_newcomers_spectators():
    lobby = Lobby()
    join(lobby, "A")
    lobby.locked = True
    assert join(lobby, "B").role == "spectator"


def test_state_contains_players_in_number_order():
    lobby = Lobby()
    a = join(lobby, "A")
    join(lobby, "B")
    lobby.set_number(a.pid, 4)
    state = lobby.state()
    assert [p["number"] for p in state["players"]] == [2, 4]
    assert state["colors"] == list(PALETTE)


def test_start_needs_game():
    lobby = Lobby()
    a = join(lobby, "A")
    with pytest.raises(LobbyError) as err:
        lobby.check_start(a.pid)
    assert err.value.code == "no_game"


def test_app_state_attract_lobby():
    assert next_idle_state(AppState.ATTRACT, 1) == AppState.LOBBY
    assert next_idle_state(AppState.LOBBY, 0) == AppState.ATTRACT
    assert next_idle_state(AppState.LOBBY, 2) == AppState.LOBBY


def test_leave_frees_seat_and_moves_up_spectator():
    lobby = Lobby()
    players = [join(lobby, n) for n in "ABCD"]
    e = join(lobby, "E")
    lobby.leave(players[1].pid)
    assert players[1].pid not in lobby.members and lobby.by_token(players[1].token) is None
    assert e.role == "player" and e.number == 2
    assert [ev.kind for ev in lobby.events][-2:] == ["leave", "promoted"]


def test_host_leaving_passes_host_on():
    lobby = Lobby()
    a, b = join(lobby, "A"), join(lobby, "B")
    lobby.leave(a.pid)
    assert lobby.host == b.pid


def test_kick_rules():
    lobby = Lobby()
    a, b = join(lobby, "A"), join(lobby, "B")
    with pytest.raises(LobbyError, match="Spielleiter"):
        lobby.kick(b.pid, a.pid)                       # nur der Host
    with pytest.raises(LobbyError):
        lobby.kick(a.pid, a.pid)                       # sich selbst nicht
    lobby.kick(a.pid, b.pid)
    assert b.pid not in lobby.members
    c = join(lobby, "C")
    lobby.kick(None, c.pid)                            # Admin: ohne Host-Prüfung
    assert c.pid not in lobby.members


def test_lobby_screen_lights_lamps_of_seated_players_only():
    from gametable.core.lobby import hex_to_rgb
    from gametable.display.canvas import Canvas
    from gametable.display.lobby_screen import render_lobby

    lobby = Lobby()
    a = join(lobby, "Anna")
    c = Canvas(14, 11)
    c.lamp(2, (9, 9, 9))                                   # Rest der Animation wird überschrieben
    render_lobby(c, lobby, 0.0)
    assert c.get_lamp(a.number) == hex_to_rgb(a.color)
    assert all(c.get_lamp(n) == (0, 0, 0) for n in (1, 2, 3, 4) if n != a.number)


def test_game_without_ai_removes_computer_players():
    lobby = Lobby()
    lobby.games = [{"id": "pong", "supports_ai": True}, {"id": "ledtris", "supports_ai": False}]
    a = join(lobby, "A")
    lobby.select_game(a.pid, "pong")
    lobby.set_ai(a.pid, 2, True)
    lobby.set_ai(a.pid, 3, True)
    assert lobby.select_game(a.pid, "pong") == 0                 # Spiel mit KI: bleiben
    assert lobby.select_game(a.pid, "ledtris") == 2
    assert list(lobby.seated()) == [1] and not any(m.ai for m in lobby.members.values())
    with pytest.raises(LobbyError) as err:
        lobby.set_ai(a.pid, 2, True)
    assert err.value.code == "no_ai"
    lobby.select_game(a.pid, "pong")
    lobby.set_ai(a.pid, 2, True)                                 # wieder möglich
    assert len(lobby.seated()) == 2


# --- Beta-Test 14.11.: Sitzung (B1) und Platztausch (B3) ------------------------------------------
def test_away_keeps_seat_and_hands_over_host():
    lobby = Lobby()
    a, b = join(lobby, "Anna"), join(lobby, "Ben")
    lobby.disconnect(a.pid, now=0)
    assert lobby.mark_away(now=30, grace_s=60) == []
    assert lobby.mark_away(now=61, grace_s=60) == [a]
    assert lobby.mark_away(now=62, grace_s=60) == []                 # nur einmal
    assert a.pid in lobby.members and a.number == 1                  # Nummer bleibt
    assert lobby.host == b.pid                                       # Spielleitung geht weiter
    assert [m.pid for m in lobby.present()] == [b.pid]
    again, new = lobby.join(a.token, None)
    assert again is a and not new and not a.away and a.connected
    assert lobby.expire(now=901, grace_s=900) == []                  # wieder da: kein Ablauf
    lobby.disconnect(a.pid, now=1000)
    assert lobby.expire(now=1899, grace_s=900) == []
    assert lobby.expire(now=1900, grace_s=900) == [a]


def test_resume_by_ip_only_when_unambiguous():
    lobby = Lobby()
    a = lobby.join(None, "Anna", ip="10.0.0.5")[0]
    b = lobby.join(None, "Ben", ip="10.0.0.6")[0]
    assert lobby.resumable("10.0.0.5") is None                       # verbunden: nichts anbieten
    lobby.disconnect(a.pid, now=0)
    assert lobby.resumable("10.0.0.5") is a
    assert lobby.resumable("10.0.0.6") is None and lobby.resumable(None) is None
    wrong, new = lobby.join(None, "X", ip="10.0.0.6", resume=a.pid)  # andere Adresse: neuer Spieler
    assert new and wrong is not a
    back, new = lobby.join(None, "egal", ip="10.0.0.5", resume=a.pid)
    assert back is a and not new and a.connected
    lobby.disconnect(a.pid, now=1)
    c = lobby.join(None, "Cem", ip="10.0.0.5")[0]
    lobby.disconnect(c.pid, now=2)
    assert lobby.resumable("10.0.0.5") is None                       # zwei Kandidaten: nicht raten
    assert b.connected


def test_swap_needs_answer_unless_host():
    lobby = Lobby()
    a, b, c, d = (join(lobby, n) for n in "ABCD")
    other, done = lobby.ask_swap(b.pid, 3)
    assert other is c and not done and (b.number, c.number) == (2, 3)
    with pytest.raises(LobbyError):
        lobby.answer_swap(d.pid, b.pid, True)                        # D wurde nicht gefragt
    assert lobby.answer_swap(c.pid, b.pid, True) is b
    assert (b.number, c.number) == (3, 2)
    with pytest.raises(LobbyError):
        lobby.answer_swap(c.pid, b.pid, True)                        # schon erledigt
    lobby.ask_swap(d.pid, 3)
    assert lobby.answer_swap(b.pid, d.pid, False) is d               # abgelehnt
    assert (b.number, d.number) == (3, 4)
    other, done = lobby.ask_swap(a.pid, 4)                           # Spielleiter tauscht sofort
    assert done and (a.number, d.number) == (4, 1)


def test_swap_request_goes_stale_when_numbers_change():
    lobby = Lobby()
    a, b, c = (join(lobby, n) for n in "ABC")
    lobby.ask_swap(b.pid, 3)
    lobby.set_number(b.pid, 4)                                       # B hat inzwischen gewechselt
    with pytest.raises(LobbyError) as e:
        lobby.answer_swap(c.pid, b.pid, True)
    assert e.value.code == "stale" and (b.number, c.number) == (4, 3)
    with pytest.raises(LobbyError):
        lobby.ask_swap(b.pid, 2)                                    # Nummer 2 ist frei: kein Tausch
    c.connected = False
    with pytest.raises(LobbyError) as e:
        lobby.ask_swap(b.pid, 3)
    assert e.value.code == "offline"
