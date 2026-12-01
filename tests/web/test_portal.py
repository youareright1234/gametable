"""Captive-Portal, WLAN-Portal und Admin-PIN über die echte App."""

import time

import pytest
from fastapi.testclient import TestClient

from gametable.app import create_app, idle_text
from gametable.config import Config, NetdConfig
from gametable.core.admin import AdminPin
from gametable.netproto import NetState


@pytest.fixture
def null_app():
    app = create_app(Config())                     # netd.mode = "off"
    with TestClient(app) as c:
        yield app, c


@pytest.fixture
def fake_app():
    app = create_app(Config(netd=NetdConfig(mode="fake", connect_timeout_s=0.3, lost_timeout_s=0.2)))
    app.state.net.backend.delay = 0
    with TestClient(app) as c:
        yield app, c


def wait_mode(app, mode, timeout=3.0):
    end = time.monotonic() + timeout
    while app.state.net.state.mode != mode:
        assert time.monotonic() < end, f"{mode} nicht erreicht, ist {app.state.net.state.mode}"
        time.sleep(0.02)


def test_captive_setup_redirects_checks_and_foreign_hosts(null_app):
    app, c = null_app
    app.state.net.state = NetState(mode="hotspot_setup")
    for path in ("/generate_204", "/hotspot-detect.html", "/connecttest.txt", "/canonical.html"):
        r = c.get(path, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "http://10.42.0.1/portal", path
    r = c.get("/irgendwas", headers={"host": "www.example.com"}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].endswith("/portal")
    assert c.get("/portal").status_code == 200                    # eigener Host: normal
    assert c.get("/", follow_redirects=False).status_code == 200  # Lobby geht auch im Setup


def test_captive_offline_answers_success(null_app):
    app, c = null_app
    app.state.net.state = NetState(mode="hotspot_offline")
    assert c.get("/generate_204").status_code == 204
    assert "Success" in c.get("/hotspot-detect.html").text
    assert c.get("/connecttest.txt").text == "Microsoft Connect Test"
    assert c.get("/ncsi.txt").text == "Microsoft NCSI"
    r = c.get("/", headers={"host": "connectivitycheck.gstatic.com"}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "http://10.42.0.1/"


def test_online_has_no_captive_behaviour(null_app):
    app, c = null_app
    assert app.state.net.state.mode == "online"
    assert c.get("/generate_204").status_code == 404


def test_idle_text_per_mode():
    assert idle_text(NetState(mode="hotspot_setup")) == "WLAN GameTable · Setup"
    assert idle_text(NetState(mode="connecting_new", ssid="Heim")) == "Verbinde mit Heim …"
    assert idle_text(NetState(mode="online", ip="192.168.1.9")).endswith("· 192.168.1.9")
    assert idle_text(NetState(mode="hotspot_offline")).startswith("Offline · ")


def test_portal_flow_with_fake_netd(fake_app):
    app, c = fake_app
    wait_mode(app, "online")
    st = c.get("/api/net").json()
    assert st["state"]["ssid"] == "Nimmerland" and st["pin_required"]
    # Online: WLAN wechseln nur mit PIN
    assert c.post("/api/net/setup", json={"pin": "0000"}).json()["code"] == "pin"
    assert c.post("/api/admin/pin").json()["ok"]
    pin = app.state.admin._pin
    assert c.post("/api/net/setup", json={"pin": pin}).json()["ok"]
    wait_mode(app, "hotspot_setup")
    st = c.get("/api/net").json()
    assert not st["pin_required"] and st["scan"]["networks"]
    # Setup: Verbinden ohne PIN, falsches Passwort → zurück in den Hotspot mit Fehler
    assert c.post("/api/net/connect", json={"ssid": "FRITZ!Box 7590 XY", "psk": "falsch123"}).json()["ok"]
    end = time.monotonic() + 3
    while not app.state.net.state.error:
        assert time.monotonic() < end
        time.sleep(0.02)
    assert app.state.net.state.mode == "hotspot_setup"
    assert c.post("/api/net/connect", json={"ssid": "FRITZ!Box 7590 XY", "psk": "richtig123"}).json()["ok"]
    wait_mode(app, "online")
    assert app.state.net.state.ssid == "FRITZ!Box 7590 XY"


def test_offline_needs_pin_to_return_to_setup(fake_app):
    app, c = fake_app
    wait_mode(app, "online")
    app.state.net.sim_event("forget_all")
    app.state.net.sim_event("restart")
    wait_mode(app, "hotspot_setup")
    assert c.post("/api/net/offline").json()["ok"]
    assert app.state.net.state.mode == "hotspot_offline"
    assert c.post("/api/net/connect", json={"ssid": "Nimmerland", "psk": "geheim123"}).json()["code"] == "pin"
    assert c.post("/api/net/setup", json={}).json()["code"] == "pin"


def test_sim_net_state_is_sent_to_simulator(fake_app):
    app, c = fake_app
    with c.websocket_connect("/sim/ws") as ws:
        for _ in range(50):
            m = ws.receive()
            if m.get("text") and '"sim.net"' in m["text"]:
                assert '"fake": true' in m["text"]
                break
        else:
            raise AssertionError("kein sim.net")


def test_admin_pin_rules():
    now = [0.0]
    shown = []
    pin = AdminPin(show_s=60, show=lambda p, s: shown.append(p), clock=lambda: now[0])
    assert not pin.check("1234")                           # ohne Anforderung gibt es keine PIN
    assert pin.request() and len(shown[0]) == 4
    assert not pin.request()                               # nicht ständig neu anfordern
    assert pin.check(shown[0])
    now[0] += 60 + 601
    assert not pin.check(shown[0])                         # abgelaufen
    fixed = AdminPin(fixed="4711", clock=lambda: now[0])
    for _ in range(5):
        assert not fixed.check("0000")
    assert not fixed.check("4711")                         # nach 5 Fehlversuchen gesperrt
    now[0] += 61
    assert fixed.check("4711")
