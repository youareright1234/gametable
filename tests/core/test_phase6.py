import asyncio
import os
import socket

from gametable.core import sysinfo
from gametable.core.settings import RuntimeSettings
from gametable.core.watchdog import sd_notify, watchdog_loop


def test_sd_notify_and_watchdog(tmp_path, monkeypatch):
    path = str(tmp_path / "notify.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    srv.bind(path)
    srv.settimeout(2)
    monkeypatch.setenv("NOTIFY_SOCKET", path)
    monkeypatch.setenv("WATCHDOG_USEC", "100000")       # alle 50 ms
    assert sd_notify("STATUS=Test")
    assert srv.recv(100) == b"STATUS=Test"
    healthy = [None]

    async def run():
        task = asyncio.create_task(watchdog_loop(lambda: healthy[0], lambda: "läuft"))
        await asyncio.sleep(0.12)
        healthy[0] = "Matrix-Thread läuft nicht mehr"
        await asyncio.sleep(0.12)
        task.cancel()
    asyncio.run(run())
    msgs = []
    srv.settimeout(0.1)
    try:
        while True:
            msgs.append(srv.recv(200).decode())
    except OSError:
        pass
    assert msgs[0] == "READY=1"
    assert any(m.startswith("WATCHDOG=1") for m in msgs)
    assert msgs[-1].startswith("STATUS=Fehler")                 # krank → kein WATCHDOG=1 mehr
    srv.close()


def test_no_notify_socket_is_harmless(monkeypatch):
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    assert not sd_notify("READY=1")


def test_runtime_settings_roundtrip(tmp_path):
    p = tmp_path / "s" / "settings.json"
    s = RuntimeSettings(str(p))
    s.set("brightness", 0.45)
    assert RuntimeSettings(str(p)).get("brightness", 0.3) == 0.45
    p.write_text("kaputt")
    assert RuntimeSettings(str(p)).get("brightness", 0.3) == 0.3     # kaputte Datei → Standardwerte
    assert RuntimeSettings(None).get("volume", 0.8) == 0.8


def test_sysinfo_snapshot():
    snap = sysinfo.snapshot()
    assert len(snap["load"]) == 3 and snap["rss_mb"] and snap["rss_mb"] > 0
