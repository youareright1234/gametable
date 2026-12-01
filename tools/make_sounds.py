#!/usr/bin/env python3
"""Erzeugt die Klänge als kleine WAV-Dateien (Mono, 22,05 kHz, 16 Bit) – ohne externe Programme.

    python3 tools/make_sounds.py

Allgemeine Klänge → src/gametable/web/static/sounds/, Spiele → src/gametable/games/<id>/sounds/.
Die Dateien liegen im Repo; das Skript ist nur nötig, wenn ein Klang geändert werden soll.
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

RATE = 22050
ROOT = Path(__file__).resolve().parents[1] / "src" / "gametable"


def tone(freqs: list[float], dur: float, wave_form: str = "square", vol: float = 0.5,
         attack: float = 0.004, release: float = 0.6) -> list[float]:
    """Ton, dessen Frequenz linear durch `freqs` gleitet; Hüllkurve gegen Knacken."""
    n = int(RATE * dur)
    out, phase = [], 0.0
    for i in range(n):
        t = i / n
        seg = t * (len(freqs) - 1)
        k = min(int(seg), len(freqs) - 2) if len(freqs) > 1 else 0
        f = freqs[0] if len(freqs) == 1 else freqs[k] + (freqs[k + 1] - freqs[k]) * (seg - k)
        phase += 2 * math.pi * f / RATE
        if wave_form == "square":
            v = 1.0 if math.sin(phase) >= 0 else -1.0
        elif wave_form == "triangle":
            v = 2 / math.pi * math.asin(math.sin(phase))
        else:
            v = math.sin(phase)
        env = min(1.0, i / (attack * RATE + 1))
        if t > 1 - release:
            env *= max(0.0, (1 - t) / release)
        out.append(v * env * vol)
    return out


def notes(seq: list[tuple[float, float]], **kw) -> list[float]:
    out: list[float] = []
    for f, d in seq:
        out += tone([f], d, **kw)
    return out


def save(path: Path, samples: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, s)) * 32000)) for s in samples))
    print(f"{path.relative_to(ROOT.parent.parent)}  {len(samples) / RATE * 1000:.0f} ms")


def main() -> None:
    core = ROOT / "web" / "static" / "sounds"
    save(core / "countdown.wav", tone([660], 0.12, "square", 0.35))
    save(core / "go.wav", tone([990], 0.35, "square", 0.4, release=0.5))
    save(core / "win.wav", notes([(523, 0.11), (659, 0.11), (784, 0.11), (1047, 0.4)], wave_form="triangle", vol=0.6))

    pong = ROOT / "games" / "pong" / "sounds"
    save(pong / "hit.wav", tone([880], 0.05, "square", 0.35, release=0.4))
    save(pong / "wall.wav", tone([440], 0.035, "triangle", 0.5, release=0.5))
    save(pong / "goal.wav", tone([420, 110], 0.45, "square", 0.35, release=0.4))

    ledtris = ROOT / "games" / "ledtris" / "sounds"
    save(ledtris / "lock.wav", tone([180, 120], 0.05, "triangle", 0.55, release=0.5))
    save(ledtris / "clear.wav", notes([(784, 0.06), (988, 0.06), (1319, 0.14)], wave_form="square", vol=0.3))
    save(ledtris / "topout.wav", tone([600, 300, 90], 0.7, "square", 0.35, release=0.4))

    snake = ROOT / "games" / "snake" / "sounds"
    save(snake / "eat.wav", tone([700, 1100], 0.07, "square", 0.3, release=0.5))
    save(snake / "crash.wav", tone([300, 60], 0.4, "square", 0.4, release=0.5))
    save(snake / "round.wav", notes([(523, 0.08), (784, 0.16)], wave_form="triangle", vol=0.5))

    reaction = ROOT / "games" / "reaction" / "sounds"
    save(reaction / "point.wav", notes([(660, 0.07), (990, 0.14)], wave_form="square", vol=0.3))
    save(reaction / "early.wav", tone([160, 110], 0.3, "square", 0.4, release=0.4))

    save(ROOT / "games" / "pixel" / "sounds" / "clear.wav", tone([900, 200], 0.25, "triangle", 0.4, release=0.5))

    turmbau = ROOT / "games" / "turmbau" / "sounds"
    save(turmbau / "land.wav", tone([240, 140], 0.07, "triangle", 0.55, release=0.5))
    save(turmbau / "perfect.wav", notes([(880, 0.06), (1320, 0.12)], wave_form="square", vol=0.3))
    save(turmbau / "miss.wav", tone([500, 80], 0.5, "square", 0.35, release=0.4))

    pixelangriff = ROOT / "games" / "pixelangriff" / "sounds"
    save(pixelangriff / "boom.wav", tone([520, 90], 0.09, "square", 0.3, release=0.6))
    save(pixelangriff / "hit.wav", tone([260, 70], 0.35, "square", 0.4, release=0.5))
    save(pixelangriff / "wave.wav", notes([(659, 0.07), (880, 0.07), (1175, 0.14)], wave_form="square", vol=0.3))
    save(pixelangriff / "over.wav", notes([(392, 0.15), (330, 0.15), (262, 0.15), (196, 0.4)], wave_form="triangle", vol=0.55))

    pixelflug = ROOT / "games" / "pixelflug" / "sounds"
    save(pixelflug / "flap.wav", tone([520, 760], 0.045, "triangle", 0.35, release=0.5))
    save(pixelflug / "point.wav", notes([(880, 0.05), (1175, 0.09)], wave_form="square", vol=0.25))
    save(pixelflug / "crash.wav", tone([380, 70], 0.45, "square", 0.38, release=0.4))

    airhockey = ROOT / "games" / "airhockey" / "sounds"
    save(airhockey / "hit.wav", tone([1250, 700], 0.035, "triangle", 0.55, release=0.5))
    save(airhockey / "wall.wav", tone([330], 0.03, "triangle", 0.4, release=0.5))
    save(airhockey / "goal.wav", notes([(523, 0.08), (659, 0.08), (784, 0.16)], wave_form="square", vol=0.3))


if __name__ == "__main__":
    main()
