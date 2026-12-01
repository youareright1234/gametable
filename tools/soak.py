#!/usr/bin/env python3
"""Lasttest / Langzeittest (Phase 6): Bots spielen wie Handys in schlechtem WLAN Pong in Dauerschleife.

    .venv/bin/python tools/soak.py --minutes 120            # Abnahme: 2 h ohne Neustart
    .venv/bin/python tools/soak.py --url ws://gametable.local --minutes 10

- Host-Bot + weitere Bots (Standard: 2 Menschen-Bots + 2 KI) → Pong mit 3 Leben, immer wieder.
- Jede Nachricht wird mit zufälliger Verzögerung gesendet (schlechtes WLAN), Regler 10× pro Sekunde.
- Bots trennen gelegentlich die Verbindung und kommen mit ihrem Token zurück (Reconnect).
- Alle 30 s: Speicher des Dienstes, Tick-Zeit, Latenz, verworfene Frames. Am Ende eine Bewertung.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import time
import urllib.request

import websockets


class Bot:
    def __init__(self, name: str, url: str, rng: random.Random, args: argparse.Namespace, stats: dict) -> None:
        self.name, self.url, self.rng, self.args, self.stats = name, url, rng, args, stats
        self.token: str | None = None
        self.ws = None
        self.me: dict = {}
        self.state: dict = {}
        self.in_game = False

    async def send(self, t: str, d: dict | None = None) -> None:
        await asyncio.sleep(self.rng.uniform(0, self.args.jitter_ms) / 1000)   # schlechtes WLAN
        if self.ws is not None:
            try:
                await self.ws.send(json.dumps({"t": t, "d": d or {}}))
            except websockets.ConnectionClosed:
                pass

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                async with websockets.connect(f"{self.url}/ws", open_timeout=10) as ws:
                    self.ws = ws
                    await ws.send(json.dumps({"t": "hello", "d": {"proto": 2, "name": self.name, "token": self.token}}))
                    tasks = [asyncio.create_task(self._ping()), asyncio.create_task(self._steer())]
                    lifetime = self.rng.expovariate(1 / self.args.reconnect_s) if self.args.reconnect_s else 1e9
                    try:
                        await asyncio.wait_for(self._receive(ws, stop), timeout=lifetime)
                    except asyncio.TimeoutError:
                        self.stats["reconnects"] += 1          # absichtlich trennen
                    finally:
                        for t in tasks:
                            t.cancel()
                        self.ws = None
            except (OSError, websockets.WebSocketException) as e:
                self.stats["connect_errors"] += 1
                if self.stats["connect_errors"] <= 3:
                    print(f"  {self.name}: Verbindung fehlgeschlagen ({e})")
            await asyncio.sleep(self.rng.uniform(0.5, 3))

    async def _receive(self, ws, stop: asyncio.Event) -> None:
        async for raw in ws:
            msg = json.loads(raw)
            t, d = msg["t"], msg.get("d") or {}
            self.stats["messages"] += 1
            if t == "welcome":
                self.me, self.token = d, d["token"]
            elif t == "lobby.state":
                self.state = d
                self.in_game = bool(d.get("playing"))
                seating = d.get("seating")
                if seating and self.me.get("pid") in seating["seats"] and self.me.get("pid") not in seating["confirmed"]:
                    await ws.send(json.dumps({"t": "seat.confirm", "d": {}}))
            elif t == "game.load":
                self.in_game = True
            elif t == "game.over":
                self.in_game = False
                self.stats["game_over"].set()      # gemeinsames Signal: der Host kann wechseln
            elif t == "error" and d.get("code") not in ("running", "players", "offline"):
                self.stats["errors"].append(f"{self.name}: {d.get('code')} {d.get('msg')}")
            if stop.is_set():
                return

    async def _ping(self) -> None:
        while True:
            await asyncio.sleep(2)
            await self.send("ping", {"c": time.perf_counter() * 1000})

    async def _steer(self) -> None:
        pos = 0.5
        while True:
            await asyncio.sleep(0.1)
            if self.in_game:
                pos = min(1, max(0, pos + self.rng.uniform(-0.15, 0.15)))
                await self.send("in", {"pos": round(pos, 3)})


async def host_loop(all_bots: list[Bot], args, stats, stop: asyncio.Event) -> None:
    """Der Bot, der gerade Host ist (das wechselt bei Abbrüchen), startet eine Partie nach der anderen."""
    while not stop.is_set():
        await asyncio.sleep(1)
        host = next((b for b in all_bots if b.ws is not None and b.state.get("host") == b.me.get("pid")), None)
        if host is None or host.state.get("playing") or host.state.get("seating"):
            continue
        st = host.state
        taken = {p["number"] for p in st["players"]}
        for number in (1, 2, 3, 4):
            if number not in taken and len(taken) < 4:
                await host.send("lobby.set_ai", {"number": number, "enabled": True, "difficulty": 0.7})
                taken.add(number)
        if st.get("game") != "pong":
            await host.send("lobby.select_game", {"game": "pong", "settings": {"lives": args.lives, "speed": "schnell"}})
        stats["game_over"].clear()
        await asyncio.sleep(0.5)
        await host.send("lobby.start", {})
        await asyncio.sleep(2)
        if not any(b.in_game for b in all_bots):
            continue                                        # Start abgelehnt
        try:
            await asyncio.wait_for(stats["game_over"].wait(), timeout=600)
            stats["games"] += 1
        except asyncio.TimeoutError:
            pass


def server_stats(http: str) -> dict | None:
    try:
        return json.load(urllib.request.urlopen(f"{http}/api/stats", timeout=5))
    except OSError:
        return None


async def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="ws://localhost:8000", help="ws://host[:port] des Tisches")
    p.add_argument("--minutes", type=float, default=5)
    p.add_argument("--bots", type=int, default=2, help="Menschen-Bots (Rest der 4 Plätze: KI)")
    p.add_argument("--lives", type=int, default=3)
    p.add_argument("--jitter-ms", type=float, default=80, help="zufällige Sendeverzögerung 0…n ms")
    p.add_argument("--reconnect-s", type=float, default=90, help="mittlere Zeit bis zu einem Verbindungsabbruch (0 = nie)")
    p.add_argument("--seed", type=int, default=1)
    args = p.parse_args()
    http = args.url.replace("ws://", "http://").replace("wss://", "https://")
    rng = random.Random(args.seed)
    stats = {"games": 0, "reconnects": 0, "connect_errors": 0, "messages": 0, "errors": [],
             "game_over": asyncio.Event()}
    bots = [Bot(f"Bot{i + 1}", args.url, random.Random(rng.random()), args, stats) for i in range(args.bots)]
    stop = asyncio.Event()

    first = server_stats(http)
    if first is None:
        print(f"Server {http} nicht erreichbar.")
        return 2
    print(f"Lasttest {args.minutes:.0f} min gegen {http}: {args.bots} Bots, Jitter bis {args.jitter_ms:.0f} ms, "
          f"Abbruch ⌀ alle {args.reconnect_s:.0f} s")
    rss0, worst = first.get("rss_mb"), {"tick_p95": 0.0, "lat_p95": 0.0}
    tasks = [asyncio.create_task(b.run(stop)) for b in bots]
    await asyncio.sleep(1)
    tasks.append(asyncio.create_task(host_loop(bots, args, stats, stop)))
    end = time.monotonic() + args.minutes * 60
    last = first
    while time.monotonic() < end:
        await asyncio.sleep(min(30, max(0.1, end - time.monotonic())))
        st = server_stats(http)
        if st is None:
            stats["errors"].append("Server nicht erreichbar")
            print("  !! Server nicht erreichbar")
            continue
        last = st
        g, lat = st.get("game") or {}, st["matrix"].get("input_to_led_ms") or {}
        worst["tick_p95"] = max(worst["tick_p95"], g.get("p95", 0))
        worst["lat_p95"] = max(worst["lat_p95"], lat.get("p95", 0))
        left = (end - time.monotonic()) / 60
        print(f"  {left:5.1f} min übrig · Partien {stats['games']} · Speicher {st.get('rss_mb')} MB · "
              f"Tick p95 {g.get('p95', '–')} ms · Eingabe→LED p95 {lat.get('p95', '–')} ms · "
              f"Matrix {st['matrix']['fps']} FPS, verworfen {st['matrix']['dropped']} · Reconnects {stats['reconnects']}"
              + (f" · ZUSTAND: {st['health']}" if st.get("health") else ""))
    stop.set()
    for t in tasks:
        t.cancel()
    growth = (last.get("rss_mb") or 0) - (rss0 or 0)
    print("\nErgebnis")
    print(f"  Partien {stats['games']}, Nachrichten {stats['messages']}, absichtliche Abbrüche {stats['reconnects']}, "
          f"Verbindungsfehler {stats['connect_errors']}")
    print(f"  Speicher {rss0} → {last.get('rss_mb')} MB ({growth:+.1f} MB), Tick p95 max {worst['tick_p95']} ms, "
          f"Eingabe→LED p95 max {worst['lat_p95']} ms")
    problems = list(stats["errors"])
    if worst["tick_p95"] > 5:
        problems.append(f"Tick p95 {worst['tick_p95']} ms > Budget 5 ms")
    if growth > 30:
        problems.append(f"Speicher wächst um {growth:.0f} MB")
    if stats["games"] == 0:
        problems.append("keine Partie beendet")
    if last.get("health"):
        problems.append(f"Dienst meldet: {last['health']}")
    print("  BESTANDEN" if not problems else "  PROBLEME:\n    " + "\n    ".join(problems[:20]))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
