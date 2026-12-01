"""Admin-Seite: Anmeldung, Übersicht, Regler (dauerhaft), Spieler entfernen, Ein/Aus (simuliert)."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from gametable.app import create_app
from gametable.config import AdminConfig, Config


@pytest.fixture
def admin_client(tmp_path):
    cfg = Config(admin=AdminConfig(pin="4711", settings_file=str(tmp_path / "settings.json")))
    app = create_app(cfg)
    with TestClient(app) as c:
        token = c.post("/api/admin/login", json={"pin": "4711"}).json()["token"]
        c.headers["X-Admin-Token"] = token
        yield app, c, tmp_path


def test_login_required(admin_client):
    app, c, _ = admin_client
    assert c.post("/api/admin/login", json={"pin": "0000"}).json()["code"] == "pin"
    assert c.get("/api/admin/overview", headers={"X-Admin-Token": "falsch"}).json()["code"] == "auth"
    assert c.get("/admin").status_code == 200


def test_overview_contents(admin_client):
    app, c, _ = admin_client
    d = c.get("/api/admin/overview").json()
    assert d["ok"] and d["power"] == "simulate" and d["health"] is None
    assert {"temp_c", "undervoltage", "uptime_s", "memory_mb", "rss_mb"} <= d["system"].keys()
    assert d["settings"]["max_brightness"] == 0.8


def test_settings_are_applied_clamped_and_persisted(admin_client):
    app, c, tmp = admin_client
    assert c.post("/api/admin/brightness", json={"value": 2.0}).json()["value"] == 0.8   # geklemmt
    assert c.post("/api/admin/contrast", json={"value": 9}).json()["value"] == 9
    assert c.post("/api/admin/volume", json={"value": 0.4}).json()["value"] == 0.4
    assert app.state.matrix.brightness == 0.8 and app.state.status.contrast == 9
    saved = json.loads((tmp / "settings.json").read_text())
    assert saved == {"brightness": 0.8, "status_contrast": 9, "volume": 0.4}
    # nach einem Neustart gelten die gespeicherten Werte
    app2 = create_app(Config(admin=AdminConfig(pin="4711", settings_file=str(tmp / "settings.json"))))
    with TestClient(app2):
        assert app2.state.matrix.brightness == 0.8 and app2.state.status.contrast == 9
        assert app2.state.audio.volume == 0.4


def test_admin_kicks_player(admin_client):
    app, c, _ = admin_client
    with c.websocket_connect("/ws") as ws:
        ws.send_json({"t": "hello", "d": {"proto": 2, "name": "Anna"}})
        pid = None
        while pid is None:
            m = ws.receive_json()
            if m["t"] == "welcome":
                pid = m["d"]["pid"]
        assert c.post("/api/admin/kick", json={"pid": pid}).json()["ok"]
        while (m := ws.receive_json())["t"] != "bye":
            pass
        assert m["d"]["reason"] == "kicked"


def test_power_is_simulated_in_dev(admin_client):
    app, c, _ = admin_client
    d = c.post("/api/admin/power", json={"action": "poweroff"}).json()
    assert d["ok"] and d["simulated"]
    assert c.post("/api/admin/power", json={"action": "rm -rf"}).status_code == 422
    time.sleep(3.3)
    assert app.state  # Prozess läuft weiter (nur simuliert)


def test_attract_settings_via_admin_are_persisted(admin_client):
    app, c, tmp = admin_client
    d = c.get("/api/admin/overview").json()["attract"]
    assert len(d["available"]) == 7 and d["interval_s"] == 60
    r = c.post("/api/admin/attract", json={"enabled": ["fire", "stars"], "interval_s": 120, "shuffle": True}).json()
    assert r["ok"] and r["attract"]["enabled"] == ["fire", "stars"] and r["attract"]["shuffle"]
    assert app.state.attract.current_id in ("fire", "stars")
    assert c.post("/api/admin/attract", json={"interval_s": 2}).status_code == 422     # < 5 s
    assert c.post("/api/admin/attract/show", json={"id": "stars"}).json()["attract"]["current"] == "stars"
    assert not c.post("/api/admin/attract/show", json={"id": "nope"}).json()["ok"]
    saved = json.loads((tmp / "settings.json").read_text())
    assert saved["attract_enabled"] == ["fire", "stars"] and saved["attract_interval_s"] == 120
    app2 = create_app(Config(admin=AdminConfig(pin="4711", settings_file=str(tmp / "settings.json"))))
    assert app2.state.attract.enabled == ["fire", "stars"] and app2.state.attract.shuffle


def test_demo_settings_via_admin_are_persisted(admin_client):
    _, c, tmp = admin_client
    demo = c.get("/api/admin/overview").json()["demo"]
    assert demo["enabled"] and demo["wait_min"] == 15 and "Pixel-Leinwand" not in demo["games"] and "LEDtris" in demo["games"]
    r = c.post("/api/admin/demo", json={"enabled": False, "wait_min": 30}).json()
    assert r["demo"]["enabled"] is False and r["demo"]["wait_min"] == 30
    saved = (tmp / "settings.json").read_text()
    assert '"demo_enabled": false' in saved and '"demo_wait_min": 30' in saved
    assert c.post("/api/admin/demo/show").json()["ok"]


def test_demo_show_refused_while_someone_is_at_the_table(admin_client):
    _, c, _ = admin_client
    with c.websocket_connect("/ws") as ws:
        ws.send_json({"t": "hello", "d": {"proto": 2, "name": "Anna"}})
        while ws.receive_json()["t"] != "lobby.state":
            pass
        assert not c.post("/api/admin/demo/show").json()["ok"]
