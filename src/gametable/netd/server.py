"""Unix-Socket-Server von netd: JSON-Lines (Protokoll in netproto.py)."""

from __future__ import annotations

import asyncio
import contextlib
import grp
import json
import logging
import os
from pathlib import Path

from gametable.netd.statemachine import NetService
from gametable.netproto import NetState

log = logging.getLogger(__name__)

MAX_LINE = 4096


class NetdServer:
    def __init__(self, service: NetService, path: str, group: str | None = "gametable") -> None:
        self.service = service
        self.path = Path(path)
        self.group = group
        self._writers: set[asyncio.StreamWriter] = set()
        self._server: asyncio.base_events.Server | None = None
        service.subscribe(self._on_state)

    async def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(FileNotFoundError):
            self.path.unlink()
        self._server = await asyncio.start_unix_server(self._client, path=str(self.path), limit=MAX_LINE)
        os.chmod(self.path, 0o660)
        if self.group:
            try:
                os.chown(self.path, -1, grp.getgrnam(self.group).gr_gid)
            except (KeyError, PermissionError) as e:
                log.warning("Socket-Gruppe %s nicht gesetzt: %s", self.group, e)
        log.info("netd lauscht auf %s", self.path)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        for w in list(self._writers):
            w.close()

    def _send(self, writer: asyncio.StreamWriter, msg: dict) -> None:
        with contextlib.suppress(Exception):
            writer.write((json.dumps(msg) + "\n").encode())

    def _on_state(self, state: NetState) -> None:
        for w in list(self._writers):
            self._send(w, {"event": "state", "state": state.to_dict()})

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        self._send(writer, {"event": "state", "state": self.service.state.to_dict()})
        try:
            while line := await reader.readline():
                try:
                    msg = json.loads(line)
                    if not isinstance(msg, dict):
                        raise ValueError
                except ValueError:
                    self._send(writer, {"ok": False, "error": "ungültiges JSON"})
                    continue
                args = {k: v for k, v in msg.items() if k not in ("id", "cmd")}
                reply = self.service.command(str(msg.get("cmd", "")), args)
                self._send(writer, {"re": msg.get("id"), **reply})
                await writer.drain()
        except (ConnectionError, asyncio.LimitOverrunError, ValueError):
            pass
        finally:
            self._writers.discard(writer)
            writer.close()
