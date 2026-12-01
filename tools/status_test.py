#!/usr/bin/env python3
"""Testprogramm für die Statusanzeige: 4 verkettete MAX7219-Module (32×8) an SPI1
(/dev/spidev1.0, CS auf GPIO18 über dtoverlay=spi1-1cs).

Braucht nur python3-spidev. Der MAX7219 wird direkt angesprochen (ohne luma),
damit Verdrahtung und Ausrichtung unabhängig von Bibliotheken geprüft werden können.

Beispiele:
    python3 tools/status_test.py              # kompletter Durchlauf
    python3 tools/status_test.py selftest     # Display-Test-Register: ALLE LEDs an (ohne Mapping)
    python3 tools/status_test.py orient       # zeigt "1 2 3 4" – Ausrichtung prüfen
    python3 tools/status_test.py walk         # Pixel Zeile für Zeile
    python3 tools/status_test.py scroll --text "HALLO"
    python3 tools/status_test.py bright       # Helligkeitsstufen 0..15

Passt "orient" nicht: --rotate 0/90/180/270, --mirror und --reverse ausprobieren,
bis "1 2 3 4" lesbar von links nach rechts erscheint. Diese Werte später in die Konfiguration übernehmen.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time

# MAX7219-Register
REG_DIGIT0 = 0x01
REG_DECODE = 0x09
REG_INTENSITY = 0x0A
REG_SCANLIMIT = 0x0B
REG_SHUTDOWN = 0x0C
REG_DISPLAYTEST = 0x0F

# 5×7-Font, spaltenweise, Bit 0 = oben
FONT = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00), "!": (0x00, 0x00, 0x5F, 0x00, 0x00),
    "-": (0x08, 0x08, 0x08, 0x08, 0x08), ".": (0x00, 0x60, 0x60, 0x00, 0x00),
    "/": (0x20, 0x10, 0x08, 0x04, 0x02), ":": (0x00, 0x36, 0x36, 0x00, 0x00),
    "?": (0x02, 0x01, 0x59, 0x09, 0x06), "+": (0x08, 0x08, 0x3E, 0x08, 0x08),
    "0": (0x3E, 0x51, 0x49, 0x45, 0x3E), "1": (0x00, 0x42, 0x7F, 0x40, 0x00),
    "2": (0x42, 0x61, 0x51, 0x49, 0x46), "3": (0x21, 0x41, 0x45, 0x4B, 0x31),
    "4": (0x18, 0x14, 0x12, 0x7F, 0x10), "5": (0x27, 0x45, 0x45, 0x45, 0x39),
    "6": (0x3C, 0x4A, 0x49, 0x49, 0x31), "7": (0x41, 0x21, 0x11, 0x09, 0x07),
    "8": (0x36, 0x49, 0x49, 0x49, 0x36), "9": (0x46, 0x49, 0x49, 0x29, 0x1E),
    "A": (0x7C, 0x12, 0x11, 0x12, 0x7C), "B": (0x7F, 0x49, 0x49, 0x49, 0x36),
    "C": (0x3E, 0x41, 0x41, 0x41, 0x22), "D": (0x7F, 0x41, 0x41, 0x41, 0x3E),
    "E": (0x7F, 0x49, 0x49, 0x49, 0x41), "F": (0x7F, 0x09, 0x09, 0x09, 0x01),
    "G": (0x3E, 0x41, 0x41, 0x51, 0x73), "H": (0x7F, 0x08, 0x08, 0x08, 0x7F),
    "I": (0x00, 0x41, 0x7F, 0x41, 0x00), "J": (0x20, 0x40, 0x41, 0x3F, 0x01),
    "K": (0x7F, 0x08, 0x14, 0x22, 0x41), "L": (0x7F, 0x40, 0x40, 0x40, 0x40),
    "M": (0x7F, 0x02, 0x1C, 0x02, 0x7F), "N": (0x7F, 0x04, 0x08, 0x10, 0x7F),
    "O": (0x3E, 0x41, 0x41, 0x41, 0x3E), "P": (0x7F, 0x09, 0x09, 0x09, 0x06),
    "Q": (0x3E, 0x41, 0x51, 0x21, 0x5E), "R": (0x7F, 0x09, 0x19, 0x29, 0x46),
    "S": (0x26, 0x49, 0x49, 0x49, 0x32), "T": (0x03, 0x01, 0x7F, 0x01, 0x03),
    "U": (0x3F, 0x40, 0x40, 0x40, 0x3F), "V": (0x1F, 0x20, 0x40, 0x20, 0x1F),
    "W": (0x3F, 0x40, 0x38, 0x40, 0x3F), "X": (0x63, 0x14, 0x08, 0x14, 0x63),
    "Y": (0x03, 0x04, 0x78, 0x04, 0x03), "Z": (0x61, 0x51, 0x49, 0x45, 0x43),
}
UMLAUTE = str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "SS"})


def text_columns(text: str) -> list[int]:
    """Text → Liste von Spalten-Bytes (Bit 0 = oberste Zeile), 1 Spalte Abstand."""
    cols: list[int] = []
    for ch in text.upper().translate(UMLAUTE):
        cols.extend(FONT.get(ch, FONT["?"]))
        cols.append(0)
    return cols


class StatusDisplay:
    def __init__(self, args: argparse.Namespace) -> None:
        import spidev

        self.modules = args.modules
        self.w, self.h = 8 * self.modules, 8
        self.rotate = args.rotate
        self.mirror = args.mirror
        self.reverse = args.reverse
        self.spi = spidev.SpiDev()
        self.spi.open(args.bus, args.device)
        self.spi.max_speed_hz = args.speed
        self.spi.mode = 0
        self.fb = [[0] * self.w for _ in range(self.h)]   # fb[y][x], 0/1
        self.init(args.intensity)

    # --- Low-Level ---------------------------------------------------------
    def write_all(self, reg: int, values: list[int]) -> None:
        """Ein Register in allen Modulen setzen. values[i] gehört zu Modul i (0 = links).
        Das zuerst gesendete Paar landet im entferntesten Modul der Kette."""
        order = list(range(self.modules))
        if not self.reverse:
            order.reverse()
        buf = []
        for i in order:
            buf += [reg, values[i] & 0xFF]
        self.spi.writebytes(buf)

    def write_reg(self, reg: int, value: int) -> None:
        self.write_all(reg, [value] * self.modules)

    def init(self, intensity: int) -> None:
        self.write_reg(REG_DISPLAYTEST, 0)
        self.write_reg(REG_SCANLIMIT, 7)
        self.write_reg(REG_DECODE, 0)
        self.set_intensity(intensity)
        self.clear()
        self.show()
        self.write_reg(REG_SHUTDOWN, 1)

    def set_intensity(self, level: int) -> None:
        self.write_reg(REG_INTENSITY, max(0, min(15, level)))

    def display_test(self, on: bool) -> None:
        self.write_reg(REG_DISPLAYTEST, 1 if on else 0)

    # --- Framebuffer -------------------------------------------------------
    def clear(self) -> None:
        for row in self.fb:
            row[:] = [0] * self.w

    def set(self, x: int, y: int, on: bool = True) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            self.fb[y][x] = 1 if on else 0

    def draw_columns(self, cols: list[int], x0: int) -> None:
        for i, col in enumerate(cols):
            for y in range(self.h):
                if col >> y & 1:
                    self.set(x0 + i, y)

    def _logical(self, module: int, dx: int, dy: int) -> int:
        """Welcher logische Pixel erscheint an Geräte-Position (dx, dy) des Moduls?"""
        if self.mirror:
            dx = 7 - dx
        if self.rotate == 90:
            lx, ly = dy, 7 - dx
        elif self.rotate == 180:
            lx, ly = 7 - dx, 7 - dy
        elif self.rotate == 270:
            lx, ly = 7 - dy, dx
        else:
            lx, ly = dx, dy
        return self.fb[ly][module * 8 + lx]

    def show(self) -> None:
        for dy in range(8):
            values = []
            for m in range(self.modules):
                byte = 0
                for dx in range(8):
                    if self._logical(m, dx, dy):
                        byte |= 0x80 >> dx
                values.append(byte)
            self.write_all(REG_DIGIT0 + dy, values)

    def close(self) -> None:
        self.clear()
        self.show()
        self.spi.close()


# --- Tests -------------------------------------------------------------------

def test_off(d: StatusDisplay, args: argparse.Namespace) -> None:
    d.clear()
    d.show()
    print("Anzeige aus.")


def test_selftest(d: StatusDisplay, args: argparse.Namespace) -> None:
    print("Display-Test des MAX7219: ALLE 256 LEDs müssen leuchten (unabhängig vom Mapping).")
    print("  Leuchtet ein Modul nicht → Kette/Verdrahtung ab diesem Modul prüfen.")
    d.display_test(True)
    time.sleep(args.hold)
    d.display_test(False)


def test_orient(d: StatusDisplay, args: argparse.Namespace) -> None:
    print('Ausrichtung: erwartet "1 2 3 4", lesbar, Ziffer 1 im linken Modul.')
    print("  Ziffern gedreht/gespiegelt → --rotate / --mirror; Reihenfolge 4 3 2 1 → --reverse")
    print("  Der Punkt markiert die Ecke oben links jedes Moduls.")
    d.clear()
    for m in range(d.modules):
        d.draw_columns(list(FONT[str((m + 1) % 10)]), m * 8 + 2)
        d.set(m * 8, 0)
    d.show()
    time.sleep(args.hold * 3)


def test_walk(d: StatusDisplay, args: argparse.Namespace) -> None:
    print("Pixel Zeile für Zeile: jede Zeile muss links beginnen und nach rechts laufen.")
    for y in range(d.h):
        for x in range(d.w):
            d.clear()
            for xx in range(x + 1):
                d.set(xx, y)
            d.show()
            time.sleep(args.step)
    d.clear()
    d.show()


def test_bright(d: StatusDisplay, args: argparse.Namespace) -> None:
    print("Helligkeitsstufen 0..15 (alles an).")
    for row in d.fb:
        row[:] = [1] * d.w
    d.show()
    for level in range(16):
        d.set_intensity(level)
        print(f"\r  Stufe {level:2d}", end="", flush=True)
        time.sleep(0.4)
    print()
    d.set_intensity(args.intensity)
    d.clear()
    d.show()


def local_ip() -> str:
    try:
        ips = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=2).stdout.split()
        return ips[0] if ips else "KEINE IP"
    except (OSError, subprocess.SubprocessError):
        return "?"


def test_scroll(d: StatusDisplay, args: argparse.Namespace) -> None:
    text = args.text or f"GAMETABLE  {local_ip()}"
    print(f'Lauftext "{text}" mit {args.speed_px:.0f} px/s, {args.duration:.0f} s.')
    cols = text_columns(text + "   ")
    period = 1 / args.speed_px
    start = time.perf_counter()
    offset = -d.w
    worst = 0.0
    while time.perf_counter() - start < args.duration:
        d.clear()
        d.draw_columns(cols, -offset)
        t0 = time.perf_counter()
        d.show()
        worst = max(worst, (time.perf_counter() - t0) * 1000)
        offset = offset + 1 if offset < len(cols) else -d.w
        time.sleep(period)
    print(f"  Schreiben eines Frames max. {worst:.2f} ms")
    d.clear()
    d.show()


TESTS = {
    "off": test_off,
    "selftest": test_selftest,
    "orient": test_orient,
    "walk": test_walk,
    "bright": test_bright,
    "scroll": test_scroll,
}
ALL = ["selftest", "orient", "walk", "bright", "scroll"]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("test", nargs="?", default="all", choices=["all", *TESTS])
    p.add_argument("--modules", type=int, default=4)
    p.add_argument("--rotate", type=int, choices=[0, 90, 180, 270], default=0,
                   help="Drehung jedes 8×8-Moduls")
    p.add_argument("--mirror", action="store_true", help="jedes Modul horizontal spiegeln")
    p.add_argument("--reverse", action="store_true", help="Modulreihenfolge in der Kette umdrehen")
    p.add_argument("-i", "--intensity", type=int, default=2, help="Helligkeit 0..15 (Standard 2)")
    p.add_argument("--text", default="", help="Text für den Lauftext")
    p.add_argument("--speed-px", type=float, default=20.0, help="Lauftext-Geschwindigkeit in px/s")
    p.add_argument("--step", type=float, default=0.03, help="Sekunden pro Schritt bei walk")
    p.add_argument("--hold", type=float, default=2.0, help="Sekunden pro Standbild")
    p.add_argument("-d", "--duration", type=float, default=15.0, help="Dauer des Lauftexts")
    p.add_argument("--bus", type=int, default=1)
    p.add_argument("--device", type=int, default=0)
    p.add_argument("--speed", type=int, default=1_000_000, help="SPI-Takt in Hz")
    args = p.parse_args()

    try:
        d = StatusDisplay(args)
    except FileNotFoundError:
        print(f"/dev/spidev{args.bus}.{args.device} fehlt. dtoverlay=spi1-1cs gesetzt und neu gestartet?",
              file=sys.stderr)
        return 1
    except PermissionError:
        print(f"Keine Rechte für /dev/spidev{args.bus}.{args.device}. Benutzer in Gruppe 'spi'?",
              file=sys.stderr)
        return 1

    print(f"Statusanzeige {d.w}×{d.h} ({d.modules} Module), rotate={d.rotate}, "
          f"mirror={d.mirror}, reverse={d.reverse}\n")
    try:
        for name in (ALL if args.test == "all" else [args.test]):
            TESTS[name](d, args)
            print()
    except KeyboardInterrupt:
        print("\nAbgebrochen.")
    finally:
        d.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
