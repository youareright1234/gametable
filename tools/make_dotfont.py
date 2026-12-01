#!/usr/bin/env python3
"""Erzeugt aus dem Font der Statusanzeige die Punktschrift fürs Webportal.

    .venv/bin/python tools/make_dotfont.py

web/static/dotfont.js: Zeichen → Spalten (Bit 0 = oben), web/static/logo.svg: Schriftzug aus LED-Punkten.
"""

from __future__ import annotations

import json
from pathlib import Path

from gametable.core.lobby import PALETTE
from gametable.display.status.fonts import FONT_5X7

STATIC = Path(__file__).resolve().parents[1] / "src" / "gametable" / "web" / "static"
LOGO = "GAMETABLE"
LOGO_COLORS = [PALETTE[i] for i in (5, 2, 4, 0, 6, 3, 1, 5, 2)]   # Spielerfarben, wie die LEDs am Tisch


def main() -> None:
    (STATIC / "dotfont.js").write_text("// Erzeugt von tools/make_dotfont.py – Font der Statusanzeige, Bit 0 = oben.\n"
                                       f"export const FONT = {json.dumps({k: list(v) for k, v in FONT_5X7.items()}, ensure_ascii=False)};\n")
    dots, x = [], 0
    for ch, color in zip(LOGO, LOGO_COLORS):
        for col in FONT_5X7[ch]:
            for y in range(7):
                if col >> y & 1:
                    dots.append(f'<circle cx="{x * 2 + 1}" cy="{y * 2 + 1}" r=".82" fill="{color}"/>')
            x += 1
        x += 1
    (STATIC / "logo.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {(x - 1) * 2} 14" '
                                     f'role="img" aria-label="GameTable">{"".join(dots)}</svg>\n')


if __name__ == "__main__":
    main()
