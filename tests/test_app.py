import pytest
from fastapi.testclient import TestClient

from gametable.app import create_app
from gametable.config import Config, ConfigError, load_config


def test_shipped_configs_are_valid():
    load_config("config/dev.toml")
    load_config("config/pi.toml")


def test_unknown_key_is_rejected(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text('[matrix]\nwidht = 14\n')
    with pytest.raises(ConfigError, match="widht"):
        load_config(p)


def test_brightness_above_max_is_rejected(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text('[matrix]\nbrightness = 0.8\nmax_brightness = 0.5\n')
    with pytest.raises(ConfigError):
        load_config(p)


def test_sim_websocket_receives_matrix_and_status():
    app = create_app(Config())
    with TestClient(app) as client, client.websocket_connect("/sim/ws") as ws:
        seen = set()
        for _ in range(50):
            msg = ws.receive_bytes()
            seen.add(msg[0])
            if msg[0] == 0x01:
                assert msg[1:3] == bytes((14, 11)) and len(msg) == 3 + 14 * 11 * 3 + 4 * 3   # Matrix + Spielerfelder
            elif msg[0] == 0x02:
                assert len(msg) == 33
            if seen == {0x01, 0x02}:
                break
        assert seen == {0x01, 0x02}


def test_sim_page_is_served():
    with TestClient(create_app(Config())) as client:
        r = client.get("/sim")
        assert r.status_code == 200 and "GameTable Simulator" in r.text
        assert client.get("/static/sim/sim.js").status_code == 200
        assert client.get("/api/stats").json()["matrix"]["frames"] >= 0


def test_audio_backends_in_shipped_configs():
    assert load_config("config/dev.toml").audio.backends == ["sim"]
    assert load_config("config/pi.toml").audio.backends == ["device"]


def test_hardware_backends_in_pi_config():
    cfg = load_config("config/pi.toml")
    assert cfg.matrix.backends == ["ws281x"]
    assert cfg.status.backends == ["max7219"]


def test_latency_echo():
    with TestClient(create_app(Config())) as client:
        assert client.get("/latency").status_code == 200
        with client.websocket_connect("/latency/ws") as ws:
            ws.send_text('{"c": 1.5}')
            assert ws.receive_text() == '{"c": 1.5}'


def test_table_overview_for_start_page():
    from fastapi.testclient import TestClient

    from gametable.app import create_app
    from gametable.config import load_config

    with TestClient(create_app(load_config())) as client:
        t = client.get("/api/table").json()
        assert t == {"players": 0, "ai": 0, "free": 4, "spectators": 0, "playing": None, "resume": None}
        page = client.get("/").text
        assert 'id="view-start"' in page and "Am Tisch anmelden" in page


def test_animation_stays_bright_in_lobby_and_dims_only_after_start():
    import random

    from gametable.app import draw_screen
    from gametable.config import LobbyConfig
    from gametable.core.appstate import AppState
    from gametable.core.lobby import Lobby
    from gametable.display.canvas import Canvas
    from gametable.games.attract import AttractPlayer
    from gametable.games.registry import discover
    from gametable.web.ws_player import PlayerHub

    lobby = Lobby()
    hub = PlayerHub(lobby, LobbyConfig(), discover())
    host = lobby.join(None, "Anna")[0]
    lobby.set_ai(host.pid, 2, True)
    anim = AttractPlayer(14, 11, random.Random(1), enabled=["plasma"])

    def brightness():
        c = Canvas(14, 11)
        draw_screen(c, hub, anim, 0.0)
        return sum(c.freeze().data)

    idle = brightness()
    hub.app_state = AppState.LOBBY
    lobby.select_game(host.pid, "pong")
    assert brightness() == idle                                  # Lobby und Spielwahl dunkeln nicht ab
    hub.start_game(host.pid)
    assert hub.seating is not None and brightness() < idle / 2   # erst nach „Spiel starten“


def test_status_shows_wifi_until_ip_is_known():
    from gametable.app import idle_text
    from gametable.netclient import own_state

    assert idle_text(own_state(lambda: None)) == "WLAN …"
    assert idle_text(own_state(lambda: "192.168.1.5")).endswith("192.168.1.5")


def test_core_service_does_not_wait_for_network():
    from pathlib import Path

    unit = (Path(__file__).parents[1] / "deploy/systemd/gametable-core.service").read_text()
    assert "network-online.target\nWants" not in unit and "Wants=network-online" not in unit
    assert "After=sound.target gametable-netd.service" in unit
