"""python -m gametable.netd → netd als eigener Prozess (root, gametable-netd.service)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys

from gametable.config import ConfigError, load_config
from gametable.netd.nm import NmBackend
from gametable.netd.server import NetdServer
from gametable.netd.statemachine import NetService


async def run(socket_path: str, ap_ssid: str, connect_timeout: float, lost_timeout: float) -> None:
    service = NetService(NmBackend(), ap_ssid=ap_ssid, connect_timeout=connect_timeout,
                         lost_timeout=lost_timeout)
    server = NetdServer(service, socket_path)
    await server.start()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    task = asyncio.create_task(service.run())
    await stop.wait()
    task.cancel()
    await service.stop()
    await server.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="gametable-netd", description="GameTable Netzwerk-Dienst (wlan0)")
    p.add_argument("--config", default=None, help="TOML-Datei (Standard: $GAMETABLE_CONFIG)")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(name)s: %(message)s")
    try:
        cfg = load_config(args.config).netd
    except ConfigError as e:
        print(f"Konfigurationsfehler: {e}", file=sys.stderr)
        return 2
    asyncio.run(run(cfg.socket, cfg.ap_ssid, cfg.connect_timeout_s, cfg.lost_timeout_s))
    return 0


if __name__ == "__main__":
    sys.exit(main())
