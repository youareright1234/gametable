import re

from fastapi.testclient import TestClient

from gametable.app import create_app
from gametable.config import load_config
from gametable.web.printcard import qr_svg, wifi_payload


def test_wifi_payload_for_open_network_escapes_special_characters():
    assert wifi_payload("GameTable") == "WIFI:T:nopass;S:GameTable;;"
    assert wifi_payload('Tisch;1:"a"') == 'WIFI:T:nopass;S:Tisch\;1\\:\\"a\\";;'


def test_qr_is_inline_svg_with_label():
    svg = qr_svg("http://gametable.local", "Adresse")
    assert svg.startswith("<svg") and 'aria-label="Adresse"' in svg and "<path" in svg


def test_print_page_has_two_cards_with_hotspot_and_address():
    with TestClient(create_app(load_config())) as client:
        r = client.get("/print")
        assert r.status_code == 200
        text = r.text
        assert text.count('<section class="card">') == 2
        assert text.count("<svg") == 4
        assert "GameTable" in text and re.search(r"http://[^<]+\.local", text)
        assert "Passwort" not in text.replace("Kein Passwort", "")      # kein Heim-WLAN-Passwort
