"""netd-Server und core-Client über einen echten Unix-Socket (mit Fake-Backend)."""

import asyncio

from gametable.netclient import SocketNetControl
from gametable.netd.fake import FakeBackend
from gametable.netd.server import NetdServer
from gametable.netd.statemachine import NetService


def test_client_receives_state_and_sends_commands(tmp_path):
    async def t():
        path = str(tmp_path / "netd.sock")
        svc = NetService(FakeBackend(known={}, connected=None, delay=0), connect_timeout=0.1, poll=0.02)
        server = NetdServer(svc, path, group=None)
        await server.start()
        run = asyncio.create_task(svc.run())
        client = SocketNetControl(path, retry_s=0.05, own_ip=lambda: "1.2.3.4")
        assert client.state.mode == "online" and client.state.ip == "1.2.3.4"   # bis netd antwortet
        modes = []
        client.subscribe(lambda st: modes.append(st.mode))
        await client.start()
        for _ in range(100):
            if client.state.mode == "hotspot_setup":
                break
            await asyncio.sleep(0.02)
        assert client.available and client.state.mode == "hotspot_setup"
        scan = await client.command("get_scan")
        assert scan["ok"] and scan["scan"]["networks"]
        bad = await client.command("connect", ssid="", psk="")
        assert not bad["ok"]
        assert (await client.command("go_offline"))["ok"]
        for _ in range(50):
            if client.state.mode == "hotspot_offline":
                break
            await asyncio.sleep(0.02)
        assert client.state.mode == "hotspot_offline"
        await client.stop()
        run.cancel()
        await server.close()
    asyncio.run(t())


def test_client_without_netd_stays_usable(tmp_path):
    async def t():
        client = SocketNetControl(str(tmp_path / "fehlt.sock"), retry_s=0.05, own_ip=lambda: "1.2.3.4")
        await client.start()
        await asyncio.sleep(0.1)
        assert not client.available and client.state.mode == "online"
        assert not (await client.command("rescan"))["ok"]
        await client.stop()
    asyncio.run(t())


def test_without_netd_state_follows_own_ip(tmp_path):
    async def main():
        ips = [None]
        client = SocketNetControl(str(tmp_path / "fehlt.sock"), retry_s=0.01, own_ip=lambda: ips[0])
        seen = []
        client.subscribe(seen.append)
        assert client.state.mode == "connecting_known"
        await client.start()
        await asyncio.sleep(0.03)
        ips[0] = "192.168.1.5"
        await asyncio.sleep(0.05)
        await client.stop()
        assert client.state.mode == "online" and client.state.ip == "192.168.1.5" and len(seen) == 1

    asyncio.run(main())


def test_null_control_follows_own_ip_also_when_wifi_is_lost():
    from gametable.netclient import NullNetControl

    async def main():
        ips = [None]
        net = NullNetControl(lambda: ips[0], poll_s=0.01)
        seen = []
        net.subscribe(seen.append)
        assert net.state.mode == "connecting_known"              # WLAN noch nicht da
        await net.start()
        ips[0] = "10.0.0.7"
        await asyncio.sleep(0.05)
        assert net.state.mode == "online" and net.state.ip == "10.0.0.7"
        ips[0] = None
        await asyncio.sleep(0.05)
        await net.stop()
        assert net.state.mode == "connecting_known" and len(seen) == 2

    asyncio.run(main())
