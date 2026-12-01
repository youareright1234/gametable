#!/usr/bin/env python3
"""Testprogramm für die WS2812B-Matrix (14×11) an SPI0 (/dev/spidev0.0, GPIO10).

Braucht nur python3-spidev (keine Root-Rechte, Benutzer muss in der Gruppe 'spi' sein).
Die WS2812-Bits werden selbst codiert: 1 Datenbit = 4 SPI-Bits bei 3,2 MHz
("1110" = 1, "1000" = 0). Der Pi teilt den Takt auf ~3,1 MHz → 0-Bit ≈ 320 ns High,
1-Bit ≈ 960 ns High. Damit liegen beide Pulse sicher im Toleranzbereich auch der neueren
WS2812B (V5: 0-Bit 220–380 ns). Mit --spi-bits 3 gibt es die alte 3-Bit-Codierung bei 2,4 MHz.

Beispiele:
    python3 tools/led_test.py              # kompletter Durchlauf (alle Tests)
    python3 tools/led_test.py raw          # LEDs in Verdrahtungsreihenfolge 0..161 nacheinander
    python3 tools/led_test.py lamps        # die 4 Spielerfelder hinter der Matrix (LED 154–161) farbig
    python3 tools/led_test.py walk         # logisch Zeile für Zeile – prüft das Pixel-Mapping
    python3 tools/led_test.py orient       # Ecken farbig markieren (Ausrichtung prüfen)
    python3 tools/led_test.py colors       # Rot/Grün/Blau/Weiß vollflächig (Farbreihenfolge, Strom)
    python3 tools/led_test.py rainbow -d 20   # Animation, misst FPS und Schreibzeit
    python3 tools/led_test.py off          # alles aus

Strg+C schaltet die LEDs immer aus.
"""

from __future__ import annotations

import argparse
import colorsys
import math
import sys
import time

MAX_BRIGHTNESS = 0.8          # harte Obergrenze wie max_brightness in der Konfiguration, siehe ARCHITECTURE.md 4.1
MA_PER_CHANNEL = 20.0         # grobe Schätzung: mA pro Farbkanal bei Wert 255
POWER_BUDGET_A = 5.0          # Strombudget für die LEDs (10-A-Netzteil, siehe ARCHITECTURE.md 9.2)
RESET_US = 300               # Low-Pegel für Reset/Latch (neuere WS2812B brauchen > 280 µs)
# SPI-Bits pro Datenbit → (SPI-Takt, Muster für 1, Muster für 0)
ENCODINGS = {
    3: (2_400_000, 0b110, 0b100),
    4: (3_200_000, 0b1110, 0b1000),
}


def build_lut(spi_bits: int) -> list[bytes]:
    """Byte 0..255 → SPI-Bytes (8 Datenbits × spi_bits SPI-Bits)."""
    _, one, zero = ENCODINGS[spi_bits]
    lut = []
    for value in range(256):
        bits = 0
        for i in range(7, -1, -1):
            bits = (bits << spi_bits) | (one if value >> i & 1 else zero)
        lut.append(bits.to_bytes(spi_bits, "big"))
    return lut


class Matrix:
    def __init__(self, args: argparse.Namespace) -> None:
        import spidev  # erst hier, damit --help auch ohne spidev funktioniert

        self.w, self.h = args.width, args.height
        self.lamp_leds = args.lamp_leds
        self.n = self.w * self.h + 4 * self.lamp_leds   # Spielerfelder hängen hinter der Matrix
        self.brightness = args.brightness
        self.budget_ma = args.budget * 1000
        self.limited = False          # True, wenn der letzte Frame heruntergeregelt wurde
        self.order = args.order.upper()
        self.serpentine = args.serpentine
        self.flip_x, self.flip_y = args.flip_x, args.flip_y
        self.spi = spidev.SpiDev()
        self.spi.open(args.bus, args.device)
        self.spi_hz = ENCODINGS[args.spi_bits][0]
        self.lut = build_lut(args.spi_bits)
        # Reset-Pause VOR und NACH den Daten: Falls MOSI zwischen zwei Übertragungen auf High
        # liegt, würde die erste fallende Flanke sonst als "1"-Bit der ersten LED zählen
        # (→ erste LED zeigt Grün, weil Grün das erste Byte ist).
        self.reset = bytes(math.ceil(RESET_US * 1e-6 * self.spi_hz / 8))
        self.spi.max_speed_hz = self.spi_hz
        self.spi.mode = 0
        self.pixels = [(0, 0, 0)] * self.n   # in physischer Reihenfolge
        self.last_write_ms = 0.0

    # --- Mapping ---------------------------------------------------------
    def index(self, x: int, y: int) -> int:
        """Logische Koordinate (0,0 = oben links) → LED-Index in der Kette."""
        if self.flip_x:
            x = self.w - 1 - x
        if self.flip_y:
            y = self.h - 1 - y
        if self.serpentine == "rows":
            return y * self.w + (x if y % 2 == 0 else self.w - 1 - x)
        if self.serpentine == "cols":
            return x * self.h + (y if x % 2 == 0 else self.h - 1 - y)
        return y * self.w + x  # "none": jede Zeile links → rechts

    # --- Zeichnen ----------------------------------------------------------
    def clear(self) -> None:
        self.pixels = [(0, 0, 0)] * self.n

    def fill(self, rgb: tuple[int, int, int]) -> None:
        self.pixels = [rgb] * self.n

    def set_xy(self, x: int, y: int, rgb: tuple[int, int, int]) -> None:
        self.pixels[self.index(x, y)] = rgb

    def set_raw(self, i: int, rgb: tuple[int, int, int]) -> None:
        self.pixels[i] = rgb

    # --- Ausgabe -----------------------------------------------------------
    def scaled(self) -> list[tuple[int, int, int]]:
        """Helligkeit anwenden, danach Strombegrenzung wie MatrixOutput in der Anwendung."""
        b = self.brightness
        px = [(int(r * b), int(g * b), int(bl * b)) for r, g, bl in self.pixels]
        ma = sum(sum(p) for p in px) / 255 * MA_PER_CHANNEL
        self.limited = ma > self.budget_ma
        if self.limited:
            k = self.budget_ma / ma
            px = [(int(r * k), int(g * k), int(bl * k)) for r, g, bl in px]
        return px

    def current_ma(self) -> float:
        return sum(sum(p) for p in self.scaled()) / 255 * MA_PER_CHANNEL

    def show(self) -> None:
        buf = bytearray(self.reset)
        for r, g, b in self.scaled():
            channels = {"R": r, "G": g, "B": b}
            for c in self.order:
                buf += self.lut[channels[c]]
        buf += self.reset
        t0 = time.perf_counter()
        self.spi.writebytes2(buf)
        self.last_write_ms = (time.perf_counter() - t0) * 1000

    def close(self) -> None:
        self.clear()
        self.show()
        self.spi.close()


# --- Tests -------------------------------------------------------------------

def wait(seconds: float) -> None:
    time.sleep(seconds)


def test_off(m: Matrix, args: argparse.Namespace) -> None:
    m.clear()
    m.show()
    print("Alle LEDs aus.")


def test_colors(m: Matrix, args: argparse.Namespace) -> None:
    print(f"Vollflächige Farben (Helligkeit {m.brightness:.0%}, Farbreihenfolge {m.order}).")
    print("  Stimmt die angezeigte Farbe nicht mit dem Text überein → --order anpassen (meist GRB).")
    for name, rgb in [("ROT", (255, 0, 0)), ("GRÜN", (0, 255, 0)),
                      ("BLAU", (0, 0, 255)), ("WEISS", (255, 255, 255))]:
        m.fill(rgb)
        m.show()
        note = f" (auf {m.budget_ma / 1000:.1f} A begrenzt)" if m.limited else ""
        print(f"  {name:6s} geschätzt {m.current_ma() / 1000:4.1f} A{note}")
        wait(args.hold)
    m.clear()
    m.show()


def test_raw(m: Matrix, args: argparse.Namespace) -> None:
    print(f"LEDs in Verdrahtungsreihenfolge 0..{m.n - 1} (ohne Mapping).")
    print("  Erwartet: Start oben links, dann Schlangenlinie. Die letzte LED muss leuchten.")
    for i in range(m.n):
        m.clear()
        m.set_raw(i, (0, 0, 255))
        if i > 0:
            m.set_raw(i - 1, (0, 0, 40))   # kleine Spur zur Orientierung
        m.show()
        print(f"\r  LED {i:3d}", end="", flush=True)
        wait(args.step)
    print()
    m.clear()
    m.show()


def test_walk(m: Matrix, args: argparse.Namespace) -> None:
    print("Logische Pixel Zeile für Zeile (x nach rechts, y nach unten).")
    print("  Erwartet: JEDE Zeile läuft von links nach rechts, Start oben links.")
    print("  Wenn nicht → --serpentine / --flip-x / --flip-y anpassen.")
    for y in range(m.h):
        for x in range(m.w):
            m.clear()
            for xx in range(x + 1):
                m.set_xy(xx, y, (0, 60, 0))
            m.set_xy(x, y, (0, 255, 0))
            m.show()
            print(f"\r  x={x:2d} y={y:2d} → LED {m.index(x, y):3d}", end="", flush=True)
            wait(args.step)
    print()
    m.clear()
    m.show()


def test_orient(m: Matrix, args: argparse.Namespace) -> None:
    w, h = m.w, m.h
    m.clear()
    for x in range(w):
        m.set_xy(x, 0, (60, 0, 0))                     # obere Zeile = Nordkante (Statusanzeige)
    for i in range(1, min(w, h) // 2):                 # Diagonale von oben links (ohne die Ecke selbst)
        m.set_xy(i, i, (80, 40, 0))
    m.set_xy(0, 0, (255, 0, 0))                        # oben links  = rot
    m.set_xy(w - 1, 0, (0, 255, 0))                    # oben rechts = grün
    m.set_xy(0, h - 1, (0, 0, 255))                    # unten links = blau
    m.set_xy(w - 1, h - 1, (255, 255, 255))            # unten rechts = weiß
    m.show()
    print("Ausrichtung:")
    print("  oben links ROT, oben rechts GRÜN, unten links BLAU, unten rechts WEISS")
    print("  dunkelrote Linie = obere Kante (Norden, Seite der Statusanzeige)")
    wait(args.hold * 3)


LAMP_COLORS = [("ROT", (255, 0, 0)), ("GRÜN", (0, 255, 0)), ("BLAU", (0, 0, 255)), ("WEISS", (255, 255, 255))]


def test_lamps(m: Matrix, args: argparse.Namespace) -> None:
    if not m.lamp_leds:
        print("Spielerfelder: übersprungen (--lamp-leds 0)")
        return
    m.clear()
    for x in range(m.w):
        m.set_xy(x, 0, (40, 0, 0))                     # Nordkante zur Orientierung
    first = m.w * m.h
    for pair, (_, rgb) in enumerate(LAMP_COLORS):
        for k in range(m.lamp_leds):
            m.set_raw(first + pair * m.lamp_leds + k, rgb)
    m.show()
    print(f"Spielerfelder (LED {first}–{m.n - 1}): 1. Paar ROT, 2. GRÜN, 3. BLAU, 4. WEISS")
    print("  Notiere die Farben von links nach rechts, so wie man die Statusanzeige liest.")
    print("  lamp_chain in [matrix]: für ROT, GRÜN, BLAU, WEISS die jeweilige Position (0 = ganz links),")
    print("  z. B. links→rechts BLAU GRÜN ROT WEISS → lamp_chain = [2, 1, 0, 3]")
    wait(args.hold * 5)


def test_rainbow(m: Matrix, args: argparse.Namespace) -> None:
    print(f"Regenbogen-Animation, {args.duration:.0f} s bei Ziel {args.fps} FPS.")
    period = 1 / args.fps
    frames = 0
    worst = 0.0
    total = 0.0
    start = next_t = time.perf_counter()
    while (now := time.perf_counter()) - start < args.duration:
        t = now - start
        for y in range(m.h):
            for x in range(m.w):
                hue = (x / m.w + y / m.h * 0.5 + t * 0.2) % 1.0
                v = 0.6 + 0.4 * math.sin(t * 2 + x * 0.5)
                r, g, b = colorsys.hsv_to_rgb(hue, 1.0, v)
                m.set_xy(x, y, (int(r * 255), int(g * 255), int(b * 255)))
        m.show()
        frames += 1
        total += m.last_write_ms
        worst = max(worst, m.last_write_ms)
        next_t += period
        time.sleep(max(0.0, next_t - time.perf_counter()))
    elapsed = time.perf_counter() - start
    print(f"  {frames / elapsed:.1f} FPS erreicht, SPI-Schreiben ⌀ {total / frames:.2f} ms, max {worst:.2f} ms")
    m.clear()
    m.show()


TESTS = {
    "off": test_off,
    "colors": test_colors,
    "orient": test_orient,
    "raw": test_raw,
    "walk": test_walk,
    "rainbow": test_rainbow,
    "lamps": test_lamps,
}
ALL = ["colors", "orient", "lamps", "raw", "walk", "rainbow"]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("test", nargs="?", default="all", choices=["all", *TESTS])
    p.add_argument("--width", type=int, default=14)
    p.add_argument("--height", type=int, default=11)
    p.add_argument("--serpentine", choices=["rows", "cols", "none"], default="rows")
    p.add_argument("--flip-x", action="store_true",
                   help="Pixel 0 liegt rechts statt links (am Tisch so: LED 0 in der Ecke N/O)")
    p.add_argument("--flip-y", action="store_true", help="Pixel 0 liegt unten statt oben")
    p.add_argument("--lamp-leds", type=int, default=2,
                   help="LEDs je Spielerfeld hinter der Matrix (4 Felder, Standard 2; 0 = keine)")
    p.add_argument("--order", default="GRB", help="Farbreihenfolge der LEDs (WS2812B: GRB)")
    p.add_argument("-b", "--brightness", type=float, default=0.2,
                   help=f"0..{MAX_BRIGHTNESS} (Standard 0.2)")
    p.add_argument("--budget", type=float, default=POWER_BUDGET_A,
                   help=f"Strombudget der LEDs in A, darüber wird gedrosselt (Standard {POWER_BUDGET_A})")
    p.add_argument("--step", type=float, default=0.08, help="Sekunden pro Schritt bei raw/walk")
    p.add_argument("--hold", type=float, default=2.0, help="Sekunden pro Standbild")
    p.add_argument("-d", "--duration", type=float, default=10.0, help="Dauer der Animation")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--spi-bits", type=int, choices=sorted(ENCODINGS), default=4,
                   help="SPI-Bits pro Datenbit (4 = 3,2 MHz, Standard; 3 = 2,4 MHz)")
    p.add_argument("--bus", type=int, default=0)
    p.add_argument("--device", type=int, default=0)
    args = p.parse_args()

    if not 0 < args.budget <= POWER_BUDGET_A:
        p.error(f"--budget muss zwischen 0 und {POWER_BUDGET_A} A liegen")
    if not 0 <= args.brightness <= MAX_BRIGHTNESS:
        p.error(f"--brightness muss zwischen 0 und {MAX_BRIGHTNESS} liegen")
    if sorted(args.order.upper()) != ["B", "G", "R"]:
        p.error("--order muss aus R, G und B bestehen, z. B. GRB")

    try:
        m = Matrix(args)
    except FileNotFoundError:
        print(f"/dev/spidev{args.bus}.{args.device} fehlt. SPI aktiviert und neu gestartet?"
              " (dtparam=spi=on in /boot/firmware/config.txt)", file=sys.stderr)
        return 1
    except PermissionError:
        print(f"Keine Rechte für /dev/spidev{args.bus}.{args.device}. Benutzer in Gruppe 'spi'?",
              file=sys.stderr)
        return 1

    print(f"Matrix {m.w}×{m.h} + {4 * m.lamp_leds} Feld-LEDs = {m.n} LEDs, Serpentine '{m.serpentine}', "
          f"Helligkeit {m.brightness:.0%}, SPI {m.spi_hz / 1e6:.1f} MHz, {args.spi_bits} Bit/Datenbit\n")
    try:
        for name in (ALL if args.test == "all" else [args.test]):
            TESTS[name](m, args)
            print()
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
    finally:
        m.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
