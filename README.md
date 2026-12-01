# GameTable

Partyspiel-Konsole auf dem Raspberry Pi. Eine LED-Matrix mit 14 × 11 Pixeln liegt flach als Tisch, bis zu vier Spieler stehen drumherum und steuern mit dem Handy im Browser. Man braucht keine App: QR-Code scannen, Namen eingeben, mitspielen.

- 9 Spiele für 1–4 Spieler, freie Plätze übernimmt auf Wunsch ein Computergegner (3 Stufen)
- Turniermodus „jeder gegen jeden“ für Duell-Spiele, Spieleabend mit Gesamtwertung
- Läuft mit und ohne Heim-WLAN: Ohne WLAN öffnet der Tisch einen eigenen Hotspot mit Captive-Portal
- Simulator im Browser: Entwickeln und Ausprobieren geht ganz ohne LEDs, auch auf einem normalen PC
- Etwa 38 ms vom Fingertipp bis zur LED (gemessen auf dem Pi 3B)

## Inhalt

- [Spiele](#spiele)
- [Wie es funktioniert](#wie-es-funktioniert)
- [Hardware](#hardware)
- [Installation auf dem Raspberry Pi](#installation-auf-dem-raspberry-pi)
- [Bedienung](#bedienung)
- [Ausprobieren ohne Hardware](#ausprobieren-ohne-hardware)
- [Entwickeln](#entwickeln)
- [Ein eigenes Spiel schreiben](#ein-eigenes-spiel-schreiben)
- [Projektstruktur](#projektstruktur)

## Spiele

| Spiel | Spieler | Worum es geht |
|---|---|---|
| Pong | 2–4 | Ball im Spiel halten, wer alle Leben verliert, scheidet aus |
| LEDtris | 1–2, Turnier mit 3–4 | Steine stapeln und Reihen abräumen, allein auf Rekord oder im Duell |
| Snake | 2–4 | Futter fressen, wachsen, nicht anstoßen, über mehrere Runden |
| Reaktion | 2–4 | Wer drückt zuerst, wenn der Tisch aufleuchtet? |
| Turmbau | 1–4 | Reihum einen Turm bauen, was übersteht, fällt ab |
| Pixelangriff | 1–4 | Gegnerwellen abschießen, die Spieler nacheinander |
| Pixelflug | 1–2, Turnier mit 3–4 | Durch die Lücken fliegen, ein Druck hebt die Figur an |
| Airhockey | 2, Turnier mit 3–4 | West gegen Ost, das Handy ist das Touchfeld der eigenen Hälfte |
| Pixel-Leinwand | 1–4 | Gemeinsam frei auf den Tisch malen |

Steht der Tisch leer, laufen Animationen oder eine Spiele-Demo.

Leitgedanke beim Entwurf: Man schaut auf den Tisch, nicht aufs Handy. Die Steuerungen lassen sich blind bedienen (Schieberegler, Daumenfläche, ein großer Knopf), Ergebnisse und Hinweise erscheinen auf der Matrix und der Statusanzeige.

## Wie es funktioniert

```mermaid
flowchart LR
    Phone["Handys<br/>(Browser)"] <-- "WebSocket JSON" --> Web
    Sim["Simulator /sim"] <-- WebSocket --> Web

    subgraph Core["gametable-core (ohne Root-Rechte)"]
        Web["FastAPI / uvicorn"] --> Lobby["Lobby, Turnier"] --> Runner["GameRunner<br/>30 Hz"] --> Games["Spielmodule<br/>+ KI"]
        Runner --> Matrix["Matrix-Thread"]
        Runner --> Status["Statusanzeige-Thread"]
        Runner --> Audio["Ton-Thread"]
    end

    subgraph Netd["gametable-netd (root)"]
        NSM["WLAN-Zustandsautomat<br/>nmcli"]
    end

    Matrix --> LED["WS2812B 14×11<br/>SPI0"]
    Status --> MAX["MAX7219 32×8<br/>SPI1"]
    Audio --> Jack["Klinke"]
    Web <-- "Unix-Socket" --> NSM
```

**Zwei Prozesse.** `gametable-core` enthält Webserver, Lobby, Spiele und Anzeigen und läuft als eigener Benutzer ohne Root-Rechte (Port 80 über `CAP_NET_BIND_SERVICE`). `gametable-netd` verwaltet als root das WLAN über NetworkManager. Die beiden sprechen JSON-Zeilen über einen Unix-Socket. Der Core läuft auch ohne netd.

**Ein Event-Loop, Geräte in Threads.** Alles, was Spielzustand verändert, läuft im asyncio-Loop von uvicorn, deshalb braucht der Spielzustand keine Locks. Matrix, Statusanzeige und Ton haben je einen eigenen Thread. Der Loop legt Frames nur in einer Mailbox mit einem Platz ab und wartet nie auf ein Gerät. Jeder Handy-Client hat einen eigenen Sender mit begrenztem Puffer, ein langsames Handy bremst also niemanden.

**Spiele sind reine Logik.** Ein Spielmodul macht kein I/O, kein `await` und liest keine Uhr. Es bekommt Eingaben und einen festen Zeitschritt und zeichnet auf eine Leinwand. Dadurch sind Spiele deterministisch und gut testbar, die KI erzeugt dieselben Eingaben wie ein Mensch. Der Server ist autoritativ: Handys schicken nur Absichten, nie Spielzustand.

**Handy-Steuerung kommt vom Spiel.** Jedes Spiel bringt seinen Controller als ES-Modul (HTML/JS/CSS) mit. Eine gemeinsame Client-Shell kümmert sich um Anmeldung, Lobby, Reconnect, Vibration und Ton.

**Hardware nur hinter Schnittstellen.** Für Matrix, Statusanzeige und Ton gibt es je ein Hardware-, ein Simulator- und ein Null-Backend. Welches läuft, steht nur in der Konfiguration. Die Matrix-Ausgabe begrenzt Helligkeit und berechneten Strom (`power_budget_a`) und rechnet Gamma und die Schlangenlinien-Verdrahtung der LEDs um.

**WLAN.** Findet der Tisch beim Start ein bekanntes WLAN, ist er dort unter `http://gametable.local` erreichbar. Sonst öffnet er den offenen Hotspot `GameTable`. Darin leitet ein Captive-Portal auf die WLAN-Einrichtung um, oder man spielt direkt offline. Ein DNS-Wildcard (dnsmasq) und die Antworten auf die Connectivity-Checks von Android, iOS und Windows sorgen dafür, dass die Handys im Hotspot bleiben.

**Betrieb.** systemd-Dienst mit Watchdog (`Type=notify`): Hängt der Core, startet systemd ihn neu. Das Journal bleibt über Neustarts erhalten.

Alle Entwurfsentscheidungen, das WebSocket-Protokoll, die Spielregeln im Detail und das Latenzbudget stehen in [ARCHITECTURE.md](ARCHITECTURE.md).

## Hardware

| Teil | Anschluss |
|---|---|
| Raspberry Pi 3B, Raspberry Pi OS Trixie (Debian 13, 64 Bit), Python 3.13 | |
| WS2812B-Matrix 14 × 11 (154 LEDs), Zeilen in Schlangenlinie | SPI0 MOSI (GPIO10) |
| 4 Spielerfelder mit je 2 WS2812B, hinter der Matrix in derselben Kette (LED 154–161) | über die Matrix |
| Statusanzeige 32 × 8 aus 4 kaskadierten MAX7219-Modulen | SPI1 (MOSI GPIO20, SCLK GPIO21, CS GPIO18) |
| Ton | Klinkenausgang des Pi |
| 5-V-Netzteil mit 10 A nur für die LEDs, Pi und Statusanzeige mit eigener Versorgung | gemeinsame Masse |

Die WS2812B werden ohne Zusatzbibliothek über SPI angesteuert: Jedes Datenbit wird in 4 SPI-Bits bei 3,2 MHz kodiert. Dafür braucht es einen festen Core-Takt (`core_freq=250`) und einen größeren SPI-Puffer, beides richtet das Installationsskript ein.

Die Software begrenzt den LED-Strom auf 7,5 A. Wer ein schwächeres Netzteil nutzt, setzt `power_budget_a` in der Konfiguration herunter.

Andere Matrixgrößen und Verdrahtungen stellt man in der Konfiguration ein (`width`, `height`, `serpentine`, `origin`, `color_order`). Die Spiele sind allerdings auf 14 × 11 ausgelegt.

## Installation auf dem Raspberry Pi

**1. Pi vorbereiten.** Raspberry Pi OS Lite (64 Bit, Trixie) mit dem Raspberry Pi Imager aufspielen. Dabei den Hostnamen `gametable` setzen, denn der Tisch ist später unter `http://<hostname>.local` erreichbar. SSH und WLAN gleich im Imager einrichten.

**2. Installieren.**

```bash
sudo apt install -y git
git clone https://github.com/youareright1234/gametable.git
cd gametable
sudo deploy/install.sh
sudo reboot
```

`install.sh` kann man mehrfach ausführen. Es erledigt:

- Pakete (`python3-venv`, `python3-spidev`, `rsync`, `iw`)
- Systembenutzer `gametable` in den Gruppen `spi`, `gpio`, `audio`
- `/etc/gametable/config.toml` aus der Vorlage `config/pi.toml`, eine vorhandene Datei bleibt unverändert
- SPI0, SPI1, Ton und Core-Takt in `/boot/firmware/config.txt`, SPI-Puffer in `cmdline.txt`, jeweils mit Sicherungskopie
- WLAN-Stromsparen aus (sonst steigt die Latenz deutlich), Journal dauerhaft speichern
- polkit-Regel, damit die Admin-Seite den Pi herunterfahren darf
- systemd-Dienst `gametable-core`, danach das erste Release nach `/opt/gametable`

Der Neustart ist nur beim ersten Mal nötig, damit die Boot-Einstellungen greifen. Danach läuft der Tisch unter `http://gametable.local`.

**3. Ausrichtung bestimmen.** Wo LED 0 sitzt und wie die MAX7219-Module liegen, hängt vom Aufbau ab. Beides wird einmal interaktiv bestimmt und in `/etc/gametable/config.toml` eingetragen:

```bash
sudo systemctl stop gametable-core       # SPI kann nur ein Prozess belegen
python3 tools/led_test.py orient         # Ecken der Matrix farbig markieren
python3 tools/status_test.py orient      # Ausrichtung der MAX7219-Module
sudo systemctl start gametable-core
```

Die Test-Werkzeuge brauchen nur `python3-spidev` und einen Benutzer in der Gruppe `spi`. `tools/led_test.py` ohne Argument prüft Verdrahtung, Farbreihenfolge und Strom der Reihe nach.

**4. Optional: WLAN-Verwaltung mit Hotspot.**

```bash
sudo deploy/install-netd.sh
```

Danach verwaltet GameTable `wlan0` selbst. Das Skript nur mit angestecktem LAN-Kabel ausführen: Findet der Tisch kein bekanntes WLAN, wechselt er in den Hotspot, und Verbindungen über WLAN brechen ab. `eth0` bleibt immer unangetastet.

**Neue Version einspielen.**

```bash
git pull
sudo deploy/release.sh
```

`release.sh` kopiert den Stand nach `/opt/gametable/app`, installiert in ein eigenes venv, macht einen Probestart ohne Hardware und startet den Dienst erst dann neu. Schlägt der Probestart fehl, läuft die alte Version weiter.

Logs: `journalctl -u gametable-core -f`

## Bedienung

| Adresse | Zweck |
|---|---|
| `http://gametable.local` | Anmelden, Spiel wählen, spielen. Wer zuerst kommt, ist Spielleiter. |
| `http://gametable.local/admin` | Helligkeit, Lautstärke, Animationen, Spiele-Demo, Spieler entfernen, Herunterfahren. Die PIN erscheint auf der Statusanzeige (Nachweis, dass man am Tisch steht). |
| `http://gametable.local/portal` | WLAN einrichten (mit netd) |
| `http://gametable.local/print` | Karte mit QR-Codes für Hotspot und Startseite zum Ausdrucken |

## Ausprobieren ohne Hardware

Der Simulator zeigt Matrix, Spielerfelder und Statusanzeige im Browser und spielt den Ton ab. Das WLAN ist dabei nur simuliert, die Zustände lassen sich auf der Simulator-Seite umschalten. Das geht auf jedem Rechner mit Python ≥ 3.11:

```bash
git clone https://github.com/youareright1234/gametable.git
cd gametable
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m gametable --config config/dev.toml
```

Dann `http://localhost:8000/sim` öffnen und in weiteren Tabs oder auf dem Handy (`http://<rechner-ip>:8000`) als Spieler anmelden. Computergegner füllen fehlende Plätze auf.

## Entwickeln

Entwickelt wird direkt auf dem Pi, zum Beispiel mit VS Code Remote-SSH.

```bash
python3 -m venv --system-site-packages .venv     # spidev kommt aus dem Systempaket
.venv/bin/pip install -e '.[dev,audio]'

tools/dev.sh                     # Server mit Auto-Reload, Simulator unter http://gametable.local:8000/sim
.venv/bin/python -m pytest -q    # Tests
```

`tools/dev.sh` stoppt den laufenden Dienst, weil nur ein Prozess die SPI-Geräte belegen kann, und startet ihn nach Strg+C wieder. In `config/dev.toml` lassen sich Hardware und Simulator auch gleichzeitig einschalten (`backends = ["sim", "ws281x"]`).

| Werkzeug | Zweck |
|---|---|
| `tools/led_test.py` | Matrix und Spielerfelder prüfen, Ausrichtung bestimmen |
| `tools/status_test.py` | Statusanzeige prüfen, Ausrichtung bestimmen |
| `tools/soak.py` | Lasttest mit simulierten Handys |
| `tools/make_sounds.py` | Klangeffekte synthetisch erzeugen |
| `tools/make_dotfont.py` | Punktschrift und Logo für die Weboberfläche erzeugen |

Abhängigkeiten zur Laufzeit: FastAPI, uvicorn, pydantic, segno (QR-Codes) und optional pygame für den Ton. Das Frontend ist reines HTML/CSS/JavaScript ohne Build-Schritt.

## Ein eigenes Spiel schreiben

Ein Spiel ist ein Paket unter `src/gametable/games/<id>/`. Der Tisch findet es beim Start von selbst.

```
src/gametable/games/meinspiel/
├── __init__.py          # MANIFEST, create(), optional create_ai()
├── game.py              # Spiellogik (GameModule)
├── ai.py                # optional: Computergegner
├── controller/
│   ├── index.js         # Handy-Steuerung als ES-Modul
│   └── style.css
└── sounds/              # WAV-Dateien für den Tisch
```

```python
MANIFEST = GameManifest(
    id="meinspiel", name="Mein Spiel",
    min_players=2, max_players=4,
    seats={2: ("N", "S"), 3: ("N", "W", "E"), 4: ("N", "E", "S", "W")},
    supports_ai=True, on_disconnect="ai", tick_hz=30,
)

def create(ctx, players, settings):
    return MeinSpiel(ctx, players, settings)
```

Die Spielklasse erbt von `GameModule` und implementiert `start()`, `update(dt)`, `render(canvas)`, `on_input(pid, data)`, `result()` sowie die Sichten für Handy und Statusanzeige (`player_view`, `status_view`). Regeln: kein I/O, kein `await`, Zeit nur über `dt`, Zufall nur über `ctx.rng`, höchstens 5 ms pro Takt auf dem Pi 3B. Die vollständige Schnittstelle steht in [ARCHITECTURE.md, Abschnitt 3](ARCHITECTURE.md#3-schnittstelle-für-spielmodule). `reaction` ist das kleinste Spiel und ein guter Ausgangspunkt.

## Projektstruktur

| Ordner | Inhalt |
|---|---|
| `src/gametable/core/` | Lobby, GameRunner, Turnier, Spieleabend, Platzwahl, Demo, Watchdog |
| `src/gametable/display/` | Matrix (WS2812B über SPI, Simulator) und Statusanzeige (MAX7219, Schrift, Lauftext) |
| `src/gametable/audio/` | Ton am Tisch (pygame) und im Simulator |
| `src/gametable/games/` | Spiele, KI und Leerlauf-Animationen |
| `src/gametable/web/` | Webserver, WebSocket, Captive-Portal, Handy-Seiten, Admin, Simulator |
| `src/gametable/netd/` | WLAN-Dienst mit Hotspot |
| `config/` | `dev.toml` (Simulator, Port 8000) und `pi.toml` (Hardware, Port 80) |
| `deploy/` | Installation, Release, systemd, Boot-Einstellungen, NetworkManager, polkit |
| `tests/` | pytest, rund 450 Tests |
| `tools/` | Hardware-Tests, Lasttest, Erzeugen von Klängen und Schrift |

Weitere Dokumentation:

- [ARCHITECTURE.md](ARCHITECTURE.md): Architektur, Protokoll, Spielregeln, Entscheidungen und Umsetzungsstand (Arbeitsdokument)
- [CHANGELOG.md](CHANGELOG.md): Änderungen je Version

## Lizenz

[MIT](LICENSE)
