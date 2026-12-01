"""Druckseite mit QR-Codes für den Tisch (ARCHITECTURE.md 7.5): /print

Zwei gleiche Karten auf einem A4-Blatt. Code 1 verbindet das Handy mit dem offenen Hotspot des Tisches,
Code 2 öffnet die Seite. Das Passwort des Heim-WLANs kommt bewusst nicht auf die Karte.
Die Codes erzeugt segno auf dem Pi selbst, die Seite funktioniert also auch im Hotspot ohne Internet.
"""

from __future__ import annotations

import html
import socket

import segno
from fastapi import APIRouter
from fastapi.responses import HTMLResponse


def wifi_payload(ssid: str) -> str:
    """WLAN-QR-Code für ein offenes Netz. Sonderzeichen werden nach dem WIFI:-Format maskiert."""
    escaped = "".join("\\" + c if c in '\;,:"' else c for c in ssid)
    return f"WIFI:T:nopass;S:{escaped};;"


def qr_svg(data: str, label: str) -> str:
    svg = segno.make(data, error="m").svg_inline(scale=1, border=2, dark="#000", light="#fff",
                                                 svgclass="qr", omitsize=True)
    return svg.replace("<svg ", f'<svg role="img" aria-label="{html.escape(label)}" ', 1)


def card(ssid: str, url: str) -> str:
    s, u = html.escape(ssid), html.escape(url)
    return f'''<section class="card">
  <img class="logo" src="/static/logo.svg" alt="GameTable">
  <p class="lead">Dein Handy ist der Controller. So spielst du mit:</p>
  <div class="steps">
    <div class="step">
      {qr_svg(wifi_payload(ssid), f"WLAN {ssid}")}
      <h2>1 · WLAN verbinden</h2>
      <p>Kamera auf den Code richten und mit <strong>{s}</strong> verbinden. Kein Passwort.</p>
      <p class="small">Nur nötig, wenn der Tisch kein Heim-WLAN hat. Sonst gleich weiter mit 2.</p>
    </div>
    <div class="step">
      {qr_svg(url, f"Adresse {url}")}
      <h2>2 · Seite öffnen</h2>
      <p>Code scannen oder im Browser eingeben:</p>
      <p class="url">{u}</p>
    </div>
  </div>
</section>'''


PAGE = '''<!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GameTable – QR-Karte</title>
<style>
@font-face {{ font-family: Lexend; font-weight: 400; src: url("/static/fonts/lexend-400.woff2") format("woff2"); }}
@font-face {{ font-family: Lexend; font-weight: 800; src: url("/static/fonts/lexend-800.woff2") format("woff2"); }}
@page {{ size: A4 portrait; margin: 10mm; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font: 400 15px/1.4 Lexend, system-ui, sans-serif; color: #000; background: #e9ebf0; }}
.bar {{ max-width: 190mm; margin: 0 auto; padding: 16px; display: flex; gap: 12px; align-items: center; justify-content: space-between; flex-wrap: wrap; }}
.bar p {{ margin: 0; color: #333; }}
.bar button {{ font: inherit; font-weight: 800; padding: 10px 18px; border: 0; border-radius: 8px; background: #090b12; color: #fff; cursor: pointer; }}
.sheet {{ max-width: 190mm; margin: 0 auto 24px; background: #fff; }}
.card {{ height: 138mm; padding: 9mm 10mm; border-bottom: 1px dashed #999; display: flex; flex-direction: column; gap: 4mm; }}
.card:last-child {{ border-bottom: 0; }}
.logo {{ height: 8mm; width: auto; align-self: flex-start; }}
.lead {{ margin: 0; font-size: 15pt; font-weight: 800; }}
.steps {{ flex: 1; display: grid; grid-template-columns: 1fr 1fr; gap: 10mm; }}
.step h2 {{ margin: 3mm 0 1mm; font-size: 14pt; }}
.step p {{ margin: 0 0 1.5mm; font-size: 11pt; }}
.step .small {{ font-size: 9pt; color: #444; }}
.qr {{ display: block; width: 52mm; height: 52mm; }}
.url {{ font-size: 15pt !important; font-weight: 800; word-break: break-all; }}
@media print {{
  body {{ background: #fff; }}
  .bar {{ display: none; }}
  .sheet {{ max-width: none; margin: 0; }}
}}
@media (max-width: 560px) {{
  .steps {{ grid-template-columns: 1fr; }}
  .card {{ height: auto; }}
}}
</style>
</head>
<body>
<div class="bar">
  <p>Zwei Karten auf einem A4-Blatt, an der gestrichelten Linie teilen.</p>
  <button type="button" onclick="window.print()">Drucken</button>
</div>
<main class="sheet">
{cards}
</main>
</body>
</html>'''


def create_router(ap_ssid: str, url: str | None = None) -> APIRouter:
    router = APIRouter()

    @router.get("/print", include_in_schema=False)
    async def print_card() -> HTMLResponse:
        target = url or f"http://{socket.gethostname()}.local"
        one = card(ap_ssid, target)
        return HTMLResponse(PAGE.format(cards=one + "\n" + one), headers={"Cache-Control": "no-cache"})

    return router
