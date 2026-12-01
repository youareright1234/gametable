"""Netzwerk-Zustandsautomat gegen das Fake-Backend (ARCHITECTURE.md 7.1)."""

import asyncio

import pytest

from gametable.netd.fake import WRONG_PSK, FakeBackend
from gametable.netd.statemachine import NetService
from gametable.netproto import (CONNECTING_KNOWN, HOTSPOT_OFFLINE, HOTSPOT_SETUP, ONLINE, InvalidInput,
                                validate_psk, validate_ssid)


def service(**kw):
    backend = FakeBackend(delay=0, **kw)
    svc = NetService(backend, connect_timeout=0.2, lost_timeout=0.1, poll=0.02)
    seen = []
    svc.subscribe(lambda st: seen.append(st.mode))
    return svc, backend, seen


async def until(svc, mode, timeout=2.0):
    end = asyncio.get_running_loop().time() + timeout
    while svc.state.mode != mode:
        if asyncio.get_running_loop().time() > end:
            raise AssertionError(f"{mode} nicht erreicht, ist {svc.state.mode}")
        await asyncio.sleep(0.01)


def run(coro):
    return asyncio.run(coro)


def test_boot_with_known_wifi_goes_online():
    async def t():
        svc, backend, seen = service()
        task = asyncio.create_task(svc.run())
        await until(svc, ONLINE)
        assert svc.state.ssid == "Nimmerland" and svc.state.ip
        assert backend.hotspot is None
        task.cancel()
    run(t())


def test_boot_without_known_wifi_scans_then_hotspot():
    async def t():
        svc, backend, seen = service(known={}, connected=None)
        task = asyncio.create_task(svc.run())
        await until(svc, HOTSPOT_SETUP)
        assert seen[:3] == ["scanning", "hotspot_setup"] or "scanning" in seen
        assert backend.hotspot == "GameTable"
        assert backend.log.index("scan") < backend.log.index("start_hotspot GameTable")   # Scan VOR dem Hotspot
        assert [n["ssid"] for n in svc.scan_dict()["networks"]][0] == "Nimmerland"
        task.cancel()
    run(t())


def test_offline_and_back_to_setup():
    async def t():
        svc, backend, _ = service(known={}, connected=None)
        task = asyncio.create_task(svc.run())
        await until(svc, HOTSPOT_SETUP)
        assert svc.command("go_offline", {})["ok"]
        assert svc.state.mode == HOTSPOT_OFFLINE and backend.hotspot          # Hotspot bleibt an
        assert not svc.command("go_offline", {})["ok"]                        # nur aus Setup
        assert svc.command("go_setup", {})["ok"]
        assert svc.state.mode == HOTSPOT_SETUP
        task.cancel()
    run(t())


def test_connect_new_success_stops_hotspot_and_goes_online():
    async def t():
        svc, backend, seen = service(known={}, connected=None)
        task = asyncio.create_task(svc.run())
        await until(svc, HOTSPOT_SETUP)
        assert svc.command("connect", {"ssid": "FRITZ!Box 7590 XY", "psk": "supergeheim"})["ok"]
        await until(svc, ONLINE)
        assert "connecting_new" in seen
        assert svc.state.ssid == "FRITZ!Box 7590 XY" and backend.hotspot is None
        assert "FRITZ!Box 7590 XY" in backend.known                           # Profil gespeichert
        task.cancel()
    run(t())


def test_connect_new_wrong_password_returns_to_hotspot_with_error():
    async def t():
        svc, backend, seen = service(known={}, connected=None)
        task = asyncio.create_task(svc.run())
        await until(svc, HOTSPOT_SETUP)
        seen.clear()
        svc.command("connect", {"ssid": "FRITZ!Box 7590 XY", "psk": WRONG_PSK})
        for _ in range(100):
            if svc.state.error:
                break
            await asyncio.sleep(0.01)
        assert seen == ["connecting_new", "hotspot_setup"]
        assert svc.state.mode == HOTSPOT_SETUP and "Passwort falsch" in svc.state.error
        assert backend.hotspot == "GameTable"
        task.cancel()
    run(t())


def test_connect_is_only_allowed_from_hotspot_and_validates_input():
    async def t():
        svc, _, _ = service()
        task = asyncio.create_task(svc.run())
        await until(svc, ONLINE)
        assert not svc.command("connect", {"ssid": "X", "psk": "12345678"})["ok"]
        r = svc.command("connect", {"ssid": "x" * 33, "psk": "12345678"})
        assert not r["ok"] and "zu lang" in r["error"]
        task.cancel()
    run(t())


def test_online_loss_longer_than_timeout_reconnects_or_falls_back_to_hotspot():
    async def t():
        svc, backend, seen = service()
        task = asyncio.create_task(svc.run())
        await until(svc, ONLINE)
        seen.clear()
        backend.event("wifi_lost")
        await until(svc, HOTSPOT_SETUP)                    # bekanntes WLAN bleibt weg → Hotspot
        assert seen == [CONNECTING_KNOWN, "scanning", HOTSPOT_SETUP]
        backend.event("wifi_back")
        await asyncio.sleep(0.3)
        assert svc.state.mode == HOTSPOT_SETUP             # E5: kein automatischer Rückversuch
        task.cancel()
    run(t())


def test_short_loss_is_ignored():
    async def t():
        svc, backend, seen = service()
        svc.lost_timeout = 5.0
        task = asyncio.create_task(svc.run())
        await until(svc, ONLINE)
        backend.event("wifi_lost")
        await asyncio.sleep(0.1)
        backend.event("wifi_back")
        await asyncio.sleep(0.1)
        assert svc.state.mode == ONLINE and CONNECTING_KNOWN not in seen[1:]
        task.cancel()
    run(t())


def test_online_admin_switch_goes_to_hotspot():
    async def t():
        svc, backend, _ = service()
        task = asyncio.create_task(svc.run())
        await until(svc, ONLINE)
        assert svc.command("go_setup", {})["ok"]
        await until(svc, HOTSPOT_SETUP)
        assert backend.hotspot
        task.cancel()
    run(t())


def test_rescan_restarts_hotspot():
    async def t():
        svc, backend, _ = service(known={}, connected=None)
        task = asyncio.create_task(svc.run())
        await until(svc, HOTSPOT_SETUP)
        backend.log.clear()
        svc.command("rescan", {})
        await asyncio.sleep(0.2)
        assert backend.log[:3] == ["stop_hotspot", "scan", "start_hotspot GameTable"]
        assert svc.state.mode == HOTSPOT_SETUP
        task.cancel()
    run(t())


@pytest.mark.parametrize("ssid,ok", [("Heim", True), ("", False), ("ä" * 17, False), ("a\nb", False)])
def test_validate_ssid(ssid, ok):
    if ok:
        assert validate_ssid(ssid) == ssid
    else:
        with pytest.raises(InvalidInput):
            validate_ssid(ssid)


@pytest.mark.parametrize("psk,ok", [("", True), ("12345678", True), ("1234567", False), ("x" * 64, False)])
def test_validate_psk(psk, ok):
    if ok:
        assert validate_psk(psk) == psk
    else:
        with pytest.raises(InvalidInput):
            validate_psk(psk)


def test_existing_connection_is_not_touched_at_start():
    async def t():
        svc, backend, _ = service()
        task = asyncio.create_task(svc.run())
        await until(svc, ONLINE)
        assert "reconnect_known" not in backend.log      # kein "nmcli device connect" bei bestehender Verbindung
        task.cancel()
    run(t())
