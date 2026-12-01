"""Bewertungsseite: Seite, Fragen, Speichern je Handy, Admin-Auswertung mit PIN."""

import pytest
from fastapi.testclient import TestClient

from gametable.app import create_app
from gametable.config import AdminConfig, Config

FID = "Handy_1234567890abcd"


@pytest.fixture
def client(tmp_path):
    app = create_app(Config(admin=AdminConfig(pin="4711", settings_file=str(tmp_path / "settings.json"))))
    with TestClient(app) as c:
        yield c, tmp_path


def login(c):
    return {"X-Admin-Token": c.post("/api/admin/login", json={"pin": "4711"}).json()["token"]}


def test_page_and_form(client):
    c, _ = client
    r = c.get("/bewerten")
    assert r.status_code == 200 and "feedback.js" in r.text
    sections = c.get("/api/feedback/form").json()["sections"]
    games = next(it for s in sections for it in s["items"] if it["type"] == "games")
    assert ["pixel", "Pixel-Leinwand"] in games["rows"] and ["ledtris", "LEDtris"] in games["rows"]
    assert c.get("/static/feedback/feedback.css").status_code == 200


def test_lobby_links_to_the_sheet(client):
    c, _ = client
    assert 'href="/bewerten"' in c.get("/").text


def test_save_load_and_overwrite(client):
    c, tmp = client
    assert c.get(f"/api/feedback/{FID}").json() == {"ok": True, "answers": None}
    assert c.put(f"/api/feedback/{FID}", json={"answers": {"typ": 1, "quatsch": 1}}).json() == {"ok": True, "saved": 1}
    assert c.put(f"/api/feedback/{FID}", json={"answers": {"typ": 2, "note": 1}}).json()["ok"]
    assert c.get(f"/api/feedback/{FID}").json()["answers"] == {"typ": 2, "note": 1}
    assert (tmp / "feedback.json").exists()
    assert not c.get("/api/feedback/kurz").json()["ok"]
    assert not c.put("/api/feedback/kurz", json={"answers": {}}).json()["ok"]


def test_admin_needs_pin_and_sees_everything(client):
    c, _ = client
    c.put(f"/api/feedback/{FID}", json={"answers": {"bestes": "Die Lichter"}})
    assert c.get("/api/admin/feedback").json()["code"] == "auth"
    assert c.get("/api/admin/feedback.csv").json()["code"] == "auth"
    assert c.post("/api/admin/feedback/clear").json()["code"] == "auth"
    h = login(c)
    d = c.get("/api/admin/feedback", headers=h).json()
    assert d["ok"] and d["entries"][0]["answers"] == {"bestes": "Die Lichter"} and d["sections"]
    r = c.get("/api/admin/feedback.csv", headers=h)
    assert r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    assert "Die Lichter" in r.text
    assert c.post("/api/admin/feedback/clear", headers=h).json() == {"ok": True, "deleted": 1}
    assert c.get(f"/api/feedback/{FID}").json()["answers"] is None
