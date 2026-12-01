import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from gametable.app import create_app
from gametable.config import Config


@pytest.fixture
def client():
    with TestClient(create_app(Config())) as c:
        yield c


def recv_until(ws, t, limit=20):
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["t"] == t:
            return msg["d"]
    raise AssertionError(f"{t} nicht empfangen")


def hello(ws, **d):
    ws.send_json({"t": "hello", "d": {"proto": 2, **d}})
    return recv_until(ws, "welcome")


def test_join_gets_welcome_and_state(client):
    with client.websocket_connect("/ws") as ws:
        me = hello(ws, name="Anna")
        assert me["role"] == "player" and me["number"] == 1 and me["host"] is True
        state = recv_until(ws, "lobby.state")
        assert state["players"][0]["name"] == "Anna"
    assert client.app.state.hub.app_state.value == "lobby"


def test_reload_keeps_same_player(client):
    with client.websocket_connect("/ws") as ws:
        first = hello(ws, name="Anna")
    with client.websocket_connect("/ws") as ws:
        again = hello(ws, token=first["token"])
        assert again["pid"] == first["pid"] and again["name"] == "Anna"


def test_four_players_then_spectator(client):
    socks = [client.websocket_connect("/ws") for _ in range(5)]
    try:
        roles = []
        for i, cm in enumerate(socks):
            ws = cm.__enter__()
            roles.append(hello(ws, name=f"S{i}")["role"])
        assert roles == ["player"] * 4 + ["spectator"]
    finally:
        for cm in reversed(socks):
            cm.__exit__(None, None, None)


def test_actions_and_errors(client):
    with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        hello(a, name="A")
        hello(b, name="B")
        b.send_json({"t": "lobby.set_ai", "d": {"number": 3, "enabled": True}, "id": 7})
        err = recv_until(b, "error")
        assert err["code"] == "not_host" and err["re"] == 7
        a.send_json({"t": "lobby.set_number", "d": {"number": 4}})
        state = recv_until(a, "lobby.state")
        while [p["number"] for p in state["players"] if p["name"] == "A"] != [4]:
            state = recv_until(a, "lobby.state")


def test_ping_pong(client):
    with client.websocket_connect("/ws") as ws:
        hello(ws)
        ws.send_json({"t": "ping", "d": {"c": 123.5}})
        assert recv_until(ws, "pong")["c"] == 123.5


def test_wrong_protocol_version(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"t": "hello", "d": {"proto": 99}})
        assert recv_until(ws, "error")["code"] == "proto"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_same_token_in_second_tab_replaces_first(client):
    with client.websocket_connect("/ws") as first:
        me = hello(first)
        with client.websocket_connect("/ws") as second:
            assert hello(second, token=me["token"])["pid"] == me["pid"]
            with pytest.raises(WebSocketDisconnect) as closed:
                while True:
                    first.receive_json()
            assert closed.value.code == 4001


def test_shell_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "<title>GameTable</title>" in r.text
    for path in ("/static/app.js", "/static/sdk/gametable.js", "/static/lobby/lobby.js", "/static/shell.css",
                 "/static/wake.js", "/static/keepawake.mp4"):
        assert client.get(path).status_code == 200


def confirm_all(*socks):
    """Platzwahl: alle bestätigen „Ich stehe hier“."""
    for ws in socks:
        ws.send_json({"t": "seat.confirm", "d": {}})


def test_start_pong_against_ai(client):
    with client.websocket_connect("/ws") as ws:
        me = hello(ws, name="Anna")
        assert me["number"] == 1
        ws.send_json({"t": "lobby.start", "d": {}})
        assert recv_until(ws, "error")["code"] == "no_game"
        ws.send_json({"t": "lobby.select_game", "d": {"game": "pong", "settings": {"lives": 1}}})
        ws.send_json({"t": "lobby.start", "d": {}})
        assert recv_until(ws, "error")["code"] == "players"          # allein geht nicht
        ws.send_json({"t": "lobby.set_ai", "d": {"number": 2, "enabled": True, "difficulty": 0.9}})
        ws.send_json({"t": "lobby.start", "d": {}})
        state = recv_until(ws, "lobby.state", limit=50)
        while not state["seating"]:
            state = recv_until(ws, "lobby.state", limit=50)
        assert state["seating"]["seats"][me["pid"]] == "N" and not state["seating"]["fixed"]
        ws.send_json({"t": "seat.pick", "d": {"seat": "E"}})
        ws.send_json({"t": "lobby.set_name", "d": {"name": "Anna2"}})   # Name geht weiter
        confirm_all(ws)
        load = recv_until(ws, "game.load", limit=50)
        assert load["game"] == "pong" and load["seat"] == "E" and load["number"] == 1
        assert load["controller_url"] == "/games/pong/controller/index.js"
        assert recv_until(ws, "game.countdown")["seconds"] == 3
        state = recv_until(ws, "lobby.state", limit=50)
        assert state["playing"] == "pong" and state["seating"] is None
        ws.send_json({"t": "game.quit", "d": {}})
        assert recv_until(ws, "game.over", limit=200)["result"] is None
        state = recv_until(ws, "lobby.state", limit=50)
        while state["playing"]:
            state = recv_until(ws, "lobby.state", limit=50)
        assert state["app_state"] == "lobby"


def test_game_without_seats_starts_directly(client):
    with client.websocket_connect("/ws") as ws:
        hello(ws, name="Anna")
        ws.send_json({"t": "lobby.select_game", "d": {"game": "turmbau"}})
        ws.send_json({"t": "lobby.start", "d": {}})
        assert recv_until(ws, "game.load", limit=50)["game"] == "turmbau"
        ws.send_json({"t": "game.quit", "d": {}})
        assert recv_until(ws, "game.over", limit=200)["result"] is None


def test_controller_files_are_served(client):
    assert client.get("/games/pong/controller/index.js").status_code == 200
    assert client.get("/games/pong/controller/style.css").status_code == 200
    assert client.get("/games/pong/game.py").status_code == 404


def test_pong_with_two_humans_and_two_ai(client):
    with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        hello(a, name="Anna")                                    # Nummer 1, Spielleiter
        hello(b, name="Ben")                                     # Nummer 2
        a.send_json({"t": "lobby.select_game", "d": {"game": "pong"}})
        a.send_json({"t": "lobby.set_ai", "d": {"number": 3, "enabled": True}})
        a.send_json({"t": "lobby.set_ai", "d": {"number": 4, "enabled": True}})
        a.send_json({"t": "lobby.start", "d": {}})
        state = recv_until(b, "lobby.state", limit=50)
        while not state["seating"]:
            state = recv_until(b, "lobby.state", limit=50)
        assert sorted(state["seating"]["seats"].values()) == ["E", "N", "S", "W"]
        a.send_json({"t": "seat.confirm", "d": {}})
        b.send_json({"t": "seat.confirm", "d": {}})
        load = recv_until(a, "game.load", limit=50)
        assert {p["seat"] for p in load["players"]} == {"N", "E", "S", "W"}
        assert sum(p["ai"] for p in load["players"]) == 2
        assert recv_until(b, "game.load", limit=50)["seat"] == "E"
        a.send_json({"t": "game.quit", "d": {}})
        assert recv_until(a, "game.over", limit=300)["result"] is None


def test_seat_conflict_and_cancel(client):
    with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        hello(a, name="Anna")
        hello(b, name="Ben")
        a.send_json({"t": "lobby.select_game", "d": {"game": "ledtris"}})
        a.send_json({"t": "lobby.start", "d": {}})
        state = recv_until(a, "lobby.state", limit=50)
        while not state["seating"]:
            state = recv_until(a, "lobby.state", limit=50)
        assert state["seating"]["fixed"] and sorted(state["seating"]["seats"].values()) == ["E", "W"]
        a.send_json({"t": "seat.pick", "d": {"seat": "N"}})
        assert recv_until(a, "error")["code"] == "seat_fixed"
        b.send_json({"t": "seat.cancel", "d": {}})
        assert recv_until(b, "error")["code"] == "not_host"
        a.send_json({"t": "seat.cancel", "d": {}})
        while recv_until(a, "lobby.state", limit=50)["seating"]:
            pass


def test_sounds_are_served(client):
    assert client.get("/static/sounds/countdown.wav").status_code == 200
    assert client.get("/games/pong/sounds/hit.wav").status_code == 200


def test_leave_closes_with_4003_and_frees_seat(client):
    with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        hello(a, name="Anna")
        mb = hello(b, name="Ben")
        b.send_json({"t": "lobby.leave", "d": {}})
        assert recv_until(b, "bye")["reason"] == "left"
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                b.receive_json()
        assert closed.value.code == 4003
        state = recv_until(a, "lobby.state")
        while any(p["pid"] == mb["pid"] for p in state["players"]):
            state = recv_until(a, "lobby.state")
    with client.websocket_connect("/ws") as again:              # altes Token gilt nicht mehr
        assert hello(again, token=mb["token"])["pid"] != mb["pid"]


def test_host_kicks_player(client):
    with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        hello(a, name="Anna")
        mb = hello(b, name="Ben")
        b.send_json({"t": "lobby.kick", "d": {"pid": mb["pid"]}})          # Ben ist nicht Host
        assert recv_until(b, "error")["code"] == "not_host"
        a.send_json({"t": "lobby.kick", "d": {"pid": mb["pid"]}})
        assert recv_until(b, "bye")["reason"] == "kicked"
        assert "entfernt" in recv_until(a, "notice")["text"]


def test_leaving_during_game_hands_seat_to_ai(client):
    with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        hello(a, name="Anna")
        mb = hello(b, name="Ben")
        a.send_json({"t": "lobby.select_game", "d": {"game": "pong"}})
        a.send_json({"t": "lobby.start", "d": {}})
        state = recv_until(b, "lobby.state", limit=50)
        while not state["seating"]:
            state = recv_until(b, "lobby.state", limit=50)
        confirm_all(a, b)
        recv_until(b, "game.load", limit=50)
        b.send_json({"t": "lobby.leave", "d": {}})
        recv_until(b, "bye")
        runner = client.app.state.hub.runner
        assert runner is not None and mb["pid"] in runner.takeover
        a.send_json({"t": "game.quit", "d": {}})
        recv_until(a, "game.over", limit=300)


def test_switching_to_game_without_ai_removes_computers_and_starts(client):
    with client.websocket_connect("/ws") as ws:
        hello(ws, name="Anna")
        ws.send_json({"t": "lobby.select_game", "d": {"game": "pong"}})
        ws.send_json({"t": "lobby.set_ai", "d": {"number": 2, "enabled": True}})
        ws.send_json({"t": "lobby.select_game", "d": {"game": "pixel"}})
        assert "Computer" in recv_until(ws, "notice", limit=30)["text"]
        ws.send_json({"t": "lobby.start", "d": {}})              # allein, ohne Fehlermeldung zur KI
        state = recv_until(ws, "lobby.state", limit=50)
        while not state["seating"]:
            state = recv_until(ws, "lobby.state", limit=50)
        assert not any(p["ai"] for p in state["players"])
        ws.send_json({"t": "seat.cancel", "d": {}})


def test_swap_request_and_answer(client):
    with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b, \
            client.websocket_connect("/ws") as c:
        hello(a, name="Anna")
        mb = hello(b, name="Ben")
        mc = hello(c, name="Cem")
        b.send_json({"t": "lobby.swap", "d": {"number": 3}})
        ask = recv_until(c, "swap.ask")
        assert ask["pid"] == mb["pid"] and ask["name"] == "Ben" and ask["yours"] == 3
        assert "Cem" in recv_until(b, "notice")["text"]
        c.send_json({"t": "lobby.swap_answer", "d": {"pid": mb["pid"], "accept": True}})
        state = recv_until(a, "lobby.state")
        while {p["name"]: p["number"] for p in state["players"]}.get("Ben") != 3:
            state = recv_until(a, "lobby.state")
        assert {p["name"]: p["number"] for p in state["players"]}["Cem"] == 2
        a.send_json({"t": "lobby.swap", "d": {"number": 2}})            # Spielleiter: ohne Rückfrage
        state = recv_until(a, "lobby.state")
        while {p["name"]: p["number"] for p in state["players"]}.get("Anna") != 2:
            state = recv_until(a, "lobby.state")
        assert mc["pid"] in [p["pid"] for p in state["players"] if p["number"] == 1]


def test_lost_token_offers_resume_on_same_address(client):
    with client.websocket_connect("/ws") as a:
        hello(a, name="Anna")
        with client.websocket_connect("/ws") as b:
            mb = hello(b, name="Ben")
        hub = client.app.state.hub
        assert not hub.lobby.members[mb["pid"]].connected
        t = client.get("/api/table").json()
        assert t["resume"] == {"pid": mb["pid"], "name": "Ben", "color": hub.lobby.members[mb["pid"]].color,
                               "number": 2}
        with client.websocket_connect("/ws") as b2:                   # neuer Tab ohne Token
            again = hello(b2, resume=mb["pid"])
            assert again["pid"] == mb["pid"] and again["token"] == mb["token"]
        assert client.get("/api/table").json()["resume"]["pid"] == mb["pid"]


def test_away_player_stays_in_lobby_and_game_goes_on(client):
    hub = client.app.state.hub
    with client.websocket_connect("/ws") as a:
        ma = hello(a, name="Anna")
        with client.websocket_connect("/ws") as b:
            mb = hello(b, name="Ben")
        m = hub.lobby.members[mb["pid"]]
        hub.expire_step(m.disconnected_at + hub.cfg.grace_s + 1)
        assert m.away and mb["pid"] in hub.lobby.members
        hub.expire_step(m.disconnected_at + hub.cfg.lobby_grace_s + 1)
        assert mb["pid"] not in hub.lobby.members
        assert hub.lobby.host == ma["pid"]
