# GameTable – Architektur

Stand: 2026-10-28 · Status: Phase 0–4 abgenommen, Phase 5 und 6 umgesetzt (Tests am Gerät offen)

Dieses Dokument beschreibt die Architektur einer Partyspiel-Konsole auf einem Raspberry Pi 3B.
Spieler steuern über den Handy-Browser. Das Spiel läuft auf einer RGB-LED-Matrix mit
**14 Pixeln Breite × 11 Pixeln Höhe**, die **flach als Tisch** liegt. Die Spieler sitzen an den vier Seiten.

**Plattform (tatsächlich vorgefunden):** Raspberry Pi 3B, Raspberry Pi OS **Trixie** (Debian 13), 64 Bit, **Python 3.13**. Die ursprüngliche Planung ging von Bookworm/Python 3.11 aus, an der Architektur ändert das nichts.

**Festgelegte Grundentscheidungen** (aus der Klärung):

| Thema | Entscheidung |
|---|---|
| Aufbau | Matrix liegt flach als Tisch, Spieler an 4 Seiten, „links/rechts“ immer aus Sicht des eigenen Sitzplatzes |
| Handy-UI | Jedes Spiel bringt **eigenen Controller-Code** (HTML/JS) mit, eingebettet in eine gemeinsame Client-Shell |
| Prozesse | Zwei systemd-Dienste: `gametable-core` (ohne Root-Rechte) und `gametable-netd` (Root), verbunden über einen Unix-Socket |
| Extras | Sound am Gerät, Sound/Vibration am Handy, Admin-Schutz. **Kein** Hardware-Taster (Erweiterungspunkt bleibt vorgesehen) |
| Matrix | 14 breit × 11 hoch. Statusanzeige an der **Nordkante** |
| Pong | **Quadratisches Spielfeld 11×11**, die 3 übrigen Spalten sind Anzeige-Spalten |
| Beitritt | **Gedruckter QR-Code**, Hotspot **offen** (ohne Passwort) |
| Entwicklung | Windows-PC mit **VS Code Remote-SSH direkt auf dem Pi**. Code liegt auf dem Pi, der Simulator läuft auf dem Pi, der Browser auf dem PC |

Weitere getroffene und noch offene Entscheidungen: siehe Abschnitt 9.1.

---

## 1. Komponenten und Verantwortlichkeiten

```mermaid
flowchart LR
    subgraph Phones["Handys (Browser)"]
        Shell["Client-Shell<br/>(Lobby, Reconnect, SDK)"]
        Ctrl["Spiel-Controller<br/>(pro Spiel, ES-Modul)"]
        Shell --- Ctrl
    end
    Sim["Simulator-Seite /sim<br/>(Matrix + Statusanzeige + Sound)"]

    subgraph Core["Prozess: gametable-core (User 'gametable')"]
        Web["Web-Schicht<br/>FastAPI/uvicorn<br/>HTTP, WS /ws, WS /sim/ws,<br/>Captive-Portal, Connectivity-Checks"]
        Sess["SessionManager<br/>Spieler, Tokens, Reconnect"]
        Lobby["Lobby / AppState<br/>Spielauswahl, Farben, Sitzplätze, KI"]
        Runner["GameRunner<br/>fester 30-Hz-Takt"]
        Games["Spielmodule<br/>(pong, tron, …)<br/>+ KI-Controller"]
        Admin["AdminService<br/>PIN, Kick, WLAN-Menü"]
        NetC["NetdClient"]
        MOut["MatrixOutput<br/>(Thread)"]
        SOut["StatusService<br/>(Thread)"]
        AOut["AudioService<br/>(Thread)"]
    end

    subgraph Netd["Prozess: gametable-netd (root)"]
        NSM["Netzwerk-Zustandsautomat"]
        NM["nmcli-Adapter"]
    end

    subgraph HW["Hardware / OS"]
        LED["WS2812B 14×11<br/>SPI0"]
        MAX["MAX7219 32×8<br/>SPI1"]
        SND["Audio (USB/Klinke)"]
        NMD["NetworkManager<br/>+ dnsmasq + Avahi"]
    end

    Shell <-- "WebSocket JSON" --> Web
    Sim <-- "WebSocket (binär + JSON)" --> Web
    Web --> Sess --> Lobby --> Runner --> Games
    Web --> Admin
    Runner --> MOut --> LED
    Runner --> SOut --> MAX
    Runner --> AOut --> SND
    MOut -. "Sim-Backend" .-> Web
    SOut -. "Sim-Backend" .-> Web
    Admin --> NetC
    NetC <-- "Unix-Socket JSON-Lines" --> NSM
    NSM --> NM --> NMD
```

| Komponente | Verantwortung | Läuft in |
|---|---|---|
| **Web-Schicht** | Liefert die statischen Dateien (Shell, Controller, Portal, Simulator), betreibt die WebSocket-Endpunkte, beantwortet Captive-Portal- und Connectivity-Check-Anfragen je nach Netzwerkmodus. Enthält keine Spiellogik. | core, Event-Loop |
| **SessionManager** | Spieler-Identität (Token im `localStorage`), Verbindungsstatus, Reconnect mit Schonfrist, ein Sende-Puffer pro Client (die neueste Nachricht gewinnt). | core, Event-Loop |
| **Lobby / AppState** | App-Zustandsautomat (Attract → Lobby → Countdown → Spiel → Ergebnis), Sitzplatz- und Farbvergabe, Host-Rolle, KI-Plätze, Spieleinstellungen. | core, Event-Loop |
| **GameRunner** | Takt mit festem Zeitschritt, Eingaben einspeisen, `update`/`render` aufrufen, Ausgaben verteilen (Matrix, Status, Handys, Sound), Überlauf-Überwachung. | core, Event-Loop (Task) |
| **Spielmodule** | Reine, synchrone Spiellogik ohne I/O und ohne `await`. Liefern Frame, Statusinhalt, Handy-Ansichten und Events. | core, vom Runner aufgerufen |
| **KI-Controller** | Belegen freie Plätze. Erzeugen **dieselben Eingaben** wie ein Mensch, für das Spiel ist das transparent. | core, vom Runner aufgerufen |
| **MatrixOutput** | Übernimmt den neuesten Frame (Mailbox mit einem Platz), wendet Helligkeitsgrenze, Gamma und Pixel-Mapping an, schreibt in das Backend (ws281x/Sim/Null). | core, eigener Thread |
| **StatusService** | Inhaltsmodell mit Prioritäten (Hinweis > Spiel > Leerlauf), Lauftext, Layout, Rendern auf 32×8 mit 1 Bit pro Pixel, Ausgabe an das Backend (max7219/Sim/Null). | core, eigener Thread |
| **AudioService** | Vorgeladene Effekte, nicht-blockierendes Abspielen. Backend: Gerät/Sim/Null. | core, eigener Thread |
| **AdminService** | Admin-PIN (wird auf der Statusanzeige angezeigt), WLAN-Menü, Kick, Spielabbruch, Helligkeit, Herunterfahren. | core, Event-Loop |
| **NetdClient** | Verbindung zu netd mit automatischem Reconnect, Status-Abo, Befehle. core läuft auch ohne netd. | core, Event-Loop |
| **netd** | Besitzt den Netzwerk-Zustandsautomaten (WLAN, Hotspot-Setup, Offline-Modus), ruft `nmcli` auf, meldet Zustand und IP. | eigener Prozess, root |

**Leitprinzipien**

1. **Spiellogik ist rein.** Sie macht kein I/O, kein `asyncio` und hat keinen Zugriff auf Hardware. Damit ist sie testbar, deterministisch (Seed) und kann den Loop nicht blockieren.
2. **Ausgaben sind „fire and forget“.** Der Game-Loop übergibt nur Daten (Frame, Statusinhalt, Sound-Event) und wartet nie auf ein Gerät.
3. **Hardware nur hinter Interfaces.** Ob echte Hardware, Simulator oder Null-Backend, entscheidet ausschließlich die Konfiguration.
4. **Der Server ist autoritativ.** Handys schicken nur Absichten (Eingaben), nie Spielzustand.

---

## 2. Ordnerstruktur

```
gametable/
├── ARCHITECTURE.md
├── pyproject.toml                  # Paket "gametable", Entry-Points: gametable-core, gametable-netd
├── config/
│   ├── dev.toml                    # Entwicklung (auf dem Pi): Sim-Backends (+ optional Hardware), Fake-netd, Port 8000
│   └── pi.toml                     # Produktivbetrieb: ws281x, max7219, echtes netd, Port 80 (installiert als /etc/gametable/config.toml)
├── src/gametable/
│   ├── __main__.py                 # python -m gametable  → core
│   ├── config.py                   # TOML laden (tomllib), validieren (pydantic)
│   ├── app.py                      # FastAPI-Factory, Lifespan: Komponenten verdrahten/starten/stoppen
│   ├── core/
│   │   ├── appstate.py             # App-Zustandsautomat (Attract/Lobby/Countdown/Playing/Results)
│   │   ├── session.py              # Spieler, Tokens, Reconnect-Schonfrist, Sende-Puffer
│   │   ├── lobby.py                # Sitzplätze, Farben, Host, KI-Plätze, Spiel-Settings
│   │   ├── runner.py               # GameRunner (fester Zeitschritt)
│   │   ├── seats.py                # Sitzplatz-Geometrie, lokale ↔ Welt-Achsen, Rotation
│   │   ├── admin.py                # PIN, Admin-Aktionen
│   │   └── mailbox.py              # Thread-sichere Mailbox mit einem Platz (die neueste Nachricht gewinnt)
│   ├── games/
│   │   ├── api.py                  # GameModule, GameContext, Manifest, PlayerSlot, AIController
│   │   ├── registry.py             # Spiele über Unterpakete finden
│   │   ├── attract/                # Leerlauf-/Bildschirmschoner-Animation (selbst ein Spielmodul)
│   │   └── pong/
│   │       ├── __init__.py         # MANIFEST + Factory
│   │       ├── game.py             # Spiellogik
│   │       ├── ai.py               # KI-Controller
│   │       ├── controller/         # Handy-UI: index.js (ES-Modul), style.css, Assets
│   │       └── sounds/             # *.wav
│   ├── display/
│   │   ├── canvas.py               # RGB-Zeichenfläche (Pixel, Rechteck, Linie, Mini-Font, Rotation)
│   │   ├── matrix/
│   │   │   ├── api.py              # MatrixBackend (ABC), MatrixOutput (Thread)
│   │   │   ├── mapping.py          # Serpentinen-/Rotations-Mapping (konfigurierbar)
│   │   │   ├── ws281x.py           # WS2812B über SPI0, eigene Bit-Codierung (spidev)
│   │   │   ├── sim.py              # sendet Frames an /sim/ws
│   │   │   └── null.py
│   │   └── status/
│   │       ├── api.py              # StatusBackend (ABC), StatusContent-Modell
│   │       ├── service.py          # StatusService (Thread, Prioritäten, Lauftext)
│   │       ├── fonts/              # Bitmap-Fonts 5×7 / 3×5
│   │       ├── max7219.py          # MAX7219 direkt über spidev, SPI1
│   │       ├── sim.py
│   │       └── null.py
│   ├── audio/
│   │   ├── api.py                  # AudioBackend (ABC), AudioService (Thread)
│   │   ├── device.py               # z. B. pygame.mixer (SDL, ohne Fenster)
│   │   ├── sim.py                  # leitet Sound-Events an /sim weiter
│   │   └── null.py
│   ├── web/
│   │   ├── ws_player.py            # /ws  – Spieler-Protokoll
│   │   ├── ws_sim.py               # /sim/ws – Simulator
│   │   ├── captive.py              # Connectivity-Check-Routen, Portal-Redirect
│   │   ├── portal.py               # Portal-API (Scan-Liste, Verbinden, Offline)
│   │   ├── admin.py                # Admin-API
│   │   ├── protocol.py             # Pydantic-Modelle der WS-Nachrichten
│   │   └── static/
│   │       ├── index.html          # Client-Shell (SPA)
│   │       ├── sdk/gametable.js     # Client-SDK für Spiel-Controller
│   │       ├── lobby/              # Lobby-UI
│   │       ├── portal/             # Captive-Portal-UI
│   │       ├── admin/
│   │       └── sim/                # Simulator: Matrix-, Status-, Audio-Ansicht, Tastatur-Spieler
│   ├── netproto.py                 # gemeinsame Nachrichten core ↔ netd
│   ├── netclient.py                # NetdClient (core-Seite)
│   └── netd/
│       ├── __main__.py             # python -m gametable.netd
│       ├── statemachine.py
│       ├── nm.py                   # nmcli-Wrapper (asyncio-Subprozess, keine Shell)
│       └── fake.py                 # Fake-Backend für den PC (Zustände per Sim-UI auslösbar)
├── deploy/
│   ├── systemd/gametable-core.service
│   ├── systemd/gametable-netd.service
│   ├── networkmanager/dnsmasq-shared.d/gametable.conf   # DNS-Wildcard im Hotspot
│   ├── boot/config.txt.snippet      # SPI0, spi1-1cs, core_freq
│   ├── boot/cmdline.txt.snippet     # spidev.bufsiz
│   ├── install.sh                   # einmalig: User, Gruppen, venv, Units, Boot-Snippets
│   └── release.sh                   # Arbeitskopie → /opt/gametable kopieren, Abhängigkeiten, Dienste neu starten
├── tools/
│   ├── dev.sh                       # Dienst stoppen, core im Vordergrund mit dev.toml + Auto-Reload starten
│   ├── led_test.py                  # Testmuster / Pixel-Mapping prüfen
│   ├── status_test.py
│   └── make_sounds.py               # WAV-Klänge erzeugen
│   (Latenz-Messung: Seite /latency im core, siehe 6.4)
└── tests/
    ├── games/                       # Spiellogik ohne Hardware, deterministisch per Seed
    ├── core/
    └── netd/                        # Zustandsautomat gegen Fake-nmcli
```

Die Spiele liegen bewusst **im Paket** (Discovery über `gametable.games.*`). Ein Plugin-System für externe Pakete ist erst später nötig.

---

## 3. Schnittstelle für Spielmodule

### 3.1 Koordinaten und Sitzplätze

Die Welt-Koordinaten entsprechen der Matrix: `x` nach rechts (0…W-1), `y` nach unten (0…H-1), (0,0) = Pixel 0 oben links.
Konfiguriert ist **W=14, H=11**. Am Tisch sitzt LED 0 in der Ecke N/O (`origin = "top_right"`, Schlangenlinie zeilenweise, bestimmt 2026-10-28). Die Seite „oben“ (y=0) heißt **N**, dort sitzt die Statusanzeige.
N und S sind die langen Tischkanten (14 px), W und E die kurzen (11 px).

```
            N (y = 0)   [1][2] ▬▬ Statusanzeige 32×8 ▬▬ [3][4]     [1]…[4] = Spielerfelder
         ┌──────────────────────────┐
         │                          │
  W      │                          │      E
 (x = 0) │        14 × 11           │  (x = 13)
         │                          │
         │                          │
         └──────────────────────────┘
            S (y = 10)
```

Jeder Spieler blickt zur Tischmitte. `seats.py` liefert pro Sitz die lokalen Achsen:

| Sitz | Blickrichtung | „rechts“ (Welt) | „vorne“ (Welt) | Rotation für Text/Grafik |
|---|---|---|---|---|
| S | Norden | (+1, 0) | (0, −1) | 0° |
| W | Osten | (0, +1) | (+1, 0) | 90° |
| N | Süden | (−1, 0) | (0, +1) | 180° |
| E | Westen | (0, −1) | (−1, 0) | 270° |

Der Controller schickt **lokale** Werte, z. B. `axis: -1…+1` mit „+ = nach rechts aus meiner Sicht“. Das Spiel wandelt sie mit `ctx.seat(pid).to_world(local)` um. Weil jedes Spiel eigene Eingaben definiert, liegt die Umrechnung in einer gemeinsamen Hilfsbibliothek und wird nicht pauschal im Netzwerkcode erledigt. Die Achsenlogik existiert trotzdem nur einmal.

**Spielfeld als Ausschnitt:** Ein Spiel kann im Manifest ein Spielfeld anfordern, das kleiner ist als die Matrix (`field=(11, 11)`). Der Core bietet dann `ctx.field` (Breite, Höhe, Versatz) und eine `Canvas.sub(field)`-Ansicht an. Das Spiel rechnet nur in Feld-Koordinaten. **Die übrigen Pixel füllt der GameRunner schwach weiß** (`[matrix] margin`, Standard 60 von 255), damit sie nicht wie Spielfeld wirken. Spiele zeichnen dort nichts (Entscheidung 2026-10-29: Punkte im Rand haben beim Spielen irritiert).

**Spielerfelder (Hardware-Erweiterung 2026-10-29, seit 2026-10-31 je Spielernummer):** An der Nordkante sitzen neben der Statusanzeige vier Felder mit je 2 WS2812B, zwei links und zwei rechts. Feld 1–4 von links nach rechts gehört zur **Spielernummer 1–4**, unabhängig von der Tischseite. Die Zahlen auf der Statusanzeige (`kind="scores"`, Tupel je Nummer) stehen in derselben Reihenfolge, sodass Zahl und Feld zusammengehören.

| Zustand | Spielerfelder |
|---|---|
| Leerlauf | setzen die Animation fort: Mittelwert der obersten Matrixzeile unter dem Feld (`lamp_columns`, Standard Spalten 0–1, 2–3, 10–11, 12–13). Bis 2026-10-29 zeigte jedes Feld die Farbe „seiner“ Tischkante – das passte nicht, weil alle Felder an der Nordkante liegen. |
| Lobby | vergebene Nummern in Spielerfarbe (getrennt blinkend, KI gedimmt), freie aus |
| Spiel | Standard vom GameRunner: jeder Spieler in seiner Farbe. Das Spiel kann sie in `render()` mit `canvas.lamp(number, rgb)` überschreiben |

Pong: Feld an, solange der Spieler dabei ist, ausgeschieden → aus. Nach einem Gegentor blinkt sein Feld 1 s lang, und das Spielfeld leuchtet 0,35 s in seiner Farbe auf (abklingend).

### 3.1a Pong-Geometrie (Entscheidung E2: quadratisch)

```
 x: 0 1 2 3 4 5 6 7 8 9 10 11 12 13
    ┌─┬─────────────────────┬─┬───┐
    │░│■ ═══ N ═══        ■│░│ ░ │  y = 0    ■ = Eckblock
    │░│║                   ║│░│ ░ │           ═/║ = Schlägerbahnen (je 9 px)
    │░│W     11 × 11       E│░│ ░ │           ░ = ungenutzt, schwach weiß (margin)
    │░│║                   ║│░│ ░ │
    │░│■ ═══ S ═══        ■│░│ ░ │  y = 10
    └─┴─────────────────────┴─┴───┘
       Feld: x = 1 … 11 (Versatz 1, konfigurierbar)
```

- **Zu zweit genau gegenüber** (N–S oder W–O, seit 2026-11-11): Das Feld nutzt die ganze Matrix (14 × 11). N–S: Bahnen 12 lang, W und O sind Wände; W–O: Bahnen 9 lang, der Ball läuft 14 Felder, N und S sind Wände. Das Spiel meldet sein Feld über `field_for()` im Modul, der Runner übernimmt es; ohne Rand.
- Spielfeld 11×11 mit Eckblöcken an den vier Ecken. **Alle Schlägerbahnen sind 9 px lang**, das Spiel ist für alle Seiten fair.
- N- und S-Schläger liegen direkt an den Tischkanten. Die Schläger von W und E liegen 1 bzw. 2 Spalten vor ihrer Kante.
- Die 3 freien Spalten (x=0, 12, 13) leuchten schwach weiß. Die Leben stehen nur noch auf der Statusanzeige (Zahl je Platz, angeordnet wie die Spielerfelder); wer noch dabei ist, zeigt sein Spielerfeld (3.1). Bis 2026-10-29 standen die Leben als Punkte in diesen Spalten (HUD) – das hat beim Spielen irritiert. Höchstens 5 Leben.
- Sitzbelegung: Der Tisch schlägt 2 Spieler N ↔ S, 3 Spieler N/W/E, 4 Spieler alle vor; in der Platzwahl (6.7) darf man tauschen (`seat_mode = "choose"`). Freie Seiten sind Wände.
- Eine ausgeschiedene Seite wird zur Wand (gedimmt in der Spielerfarbe).
- Die Ballposition ist ein Float für Bewegung mit Sub-Pixel-Genauigkeit, gezeichnet wird gerundet.
- **Treffer wie gezeichnet (B5, 2026-11-15):** Ein Treffer zählt, wenn der Schläger die Trefferstelle jetzt abdeckt **oder** wenn der Ball im zuletzt gezeigten Bild schon direkt vor dem Schläger lag (Ballpixel und Schlägerpixel aus diesem Bild). Vorher rückten Ball (bis 0,4 px schräg) oder Schläger (bis 0,47 px) im letzten Takt noch ein Pixel weiter, und es fiel ein Tor, obwohl der Ball sichtbar auf dem Schläger lag: In 300 simulierten Partien war das bei rund 4 % der Tore so, danach bei keinem mehr. Liegt der Ball nur schräg neben dem Schlägerende und fliegt daran vorbei, bleibt es ein Tor. **Kulanz an der Ecke (B18, 2026-11-29):** Lag der Ball im letzten Bild schräg neben dem Schlägerende und flog auf den Schläger zu, zählt das als Treffer (Abprall mit großem Winkel). In der Simulation waren das vorher 42 % aller Tore.

- **Pong-Steuerung am Handy:** Standard ist der Schieberegler. Als Option (Umschalter im Spiel, im Browser gespeichert, seit 2026-10-31) gibt es die Daumensteuerung wie bei Snake: Daumen irgendwo auflegen, nach links oder rechts schieben fährt den Schläger, solange der Daumen dort liegt (`{axis}`).

### 3.1b LEDtris (Arbeitstitel „Stapelduell“; geplant 2026-10-29, umgesetzt in Phase 7)

Eigenes Fallblock-Spiel für **1–2 Spieler** – kein Nachbau eines bestehenden Spiels: eigener Steinsatz, eigene Farben und Punkteregeln, Duell über den Tisch. Name „LEDtris“ auf Wunsch des Nutzers (2026-10-29), Spiel-ID `ledtris`.

```
 x: 0 1 2 3 4 5 6 7 8 9 10 11 12 13
    ┌────────────────────────────┐
    │▓▓ Stapel W     ← ← ← ← Start│  y = 0–4   Brett W: Steine fallen nach Westen
 W  │░░░░░░░░░░░░░░░░░░░░░░░░░░░░│  y = 5     freie Zeile, schwach weiß      E
    │Start → → → →     Stapel E ▓▓│  y = 6–10  Brett E: Steine fallen nach Osten
    └────────────────────────────┘
    Je 5 breit × 14 hoch. Allein: von W aus, 11 breit × 14 hoch.
```

| Punkt | Entscheidung |
|---|---|
| Sitzordnung | **Von den kurzen Seiten** (2026-10-30, um 90° gedreht, damit die Bretter schmaler und höher werden): W spielt die obere Hälfte (y 0–4), Steine fallen nach Westen; E spielt die untere Hälfte (y 6–10), Steine fallen nach Osten. Jeder stapelt an seiner eigenen Kante. Zeile y = 5 bleibt frei und leuchtet schwach weiß. Manifest: `seats = {1: ("W",), 2: ("W", "E")}`, **`seat_mode = "fixed"`**: Nach „Spiel starten“ zeigen Handy und Matrix jedem seine Seite, alle bestätigen „Ich stehe hier“ (6.7), dann läuft der normale Countdown. |
| Steine | **Gleiche Steinfolge** für beide (gemeinsamer Seed über `ctx.rng`). Eigener Steinsatz aus Formen mit 3 und 4 Quadraten (nicht die sieben klassischen Formen), eigene Farben. Vorschau des nächsten Steins auf dem Handy. |
| Allein | **Solo auf Punkte-Rekord**: ein Spieler auf S, Rekord wird dauerhaft gespeichert (Datei neben `settings_file`) und auf Statusanzeige und Handy gezeigt.  |
| Spielende | **3 Minuten** (einstellbar 2/3/5). Wer zu hoch stapelt (neuer Stein passt nicht mehr), beendet die Partie **sofort** – der andere gewinnt unabhängig von den Punkten. Sonst gewinnt nach Ablauf der Zeit die höhere Punktzahl; Gleichstand = Unentschieden. |
| Punkte | +1 je abgelegtem Stein; volle Reihen 1/2/3 auf einmal = 10/30/60 (mehr als 3 gehen mit diesen Steinen nicht); +5 je weiterer Abräum-Runde in Folge; +50, wenn das Brett danach ganz leer ist. Fallenlassen bringt keine Extrapunkte. |
| Steuerung (Handy) | **Wischen** links/rechts = verschieben, **Tippen** = drehen, **nach unten wischen** = fallen lassen – alles aus Sicht des eigenen Platzes. Am PC Pfeiltasten (↑ drehen, ↓ fallen). Eingaben als einmalige Ereignisse (`{"act": "left"|"right"|"rotate"|"drop"}`), nicht als Dauerzustand. Erst ausprobieren, dann ggf. anpassen. |
| Statusanzeige | Punkte von W (links) und E (rechts), je halbe Breite; unterste Zeile = Zeitbalken (Restzeit). Allein: Punkte links, Rekord („R…“) rechts. |
| Umsetzung | Steinsatz (eigene Farben): Stab (3 gerade), Winkel (3 über Eck), Block (2×2), Gabel, Haken, Stufe – kein 4er-Stab, nichts länger als 3. Gemischte Sätze aus allen 6 über `ctx.rng`, beide ziehen aus derselben Folge. Fallzeit pro Reihe zu Beginn 1,0/0,8/0,6 s (Einstellung „Tempo“ ruhig/normal/flott), alle 20 s × 0,88, mindestens 0,12 s. Aufliegender Stein kann noch 0,5 s geschoben/gedreht werden (höchstens 10 Mal). Drehen im Uhrzeigersinn um die Mitte, weicht an Rand und Stapel um bis zu 2 Felder seitlich oder 1 nach oben aus. Volle Reihen leuchten 0,3 s weiß, das Spielerfeld blinkt weiß. Schatten zeigt, wo der Stein landet. Leere Felder leicht in Spielerfarbe getönt. Ausgeschieden: Stapel gedimmt, Spielerfeld aus. Klänge: `lock`, `clear`, `topout`. Tick am Pi ≈ 2,4 ms (p95 2,7 ms). |
| Allein | **Von W aus auf der ganzen Matrix, 11 breit × 14 hoch** (2026-10-30). Früher 7 × 11 und 14 × 11. |
| Rekord | `GameResult.highscore` (nur allein), unter der Variante `"hoch"` (`highscore_variant`; ältere Rekorde ohne Variante und `"ganz"` stammen von anderen Feldgrößen und werden nicht mehr angezeigt). Der Core speichert ihn in `records.json` neben `settings_file` (`core/records.py`, Schlüssel `ledtris:hoch`, nur wenn höher; Varianten stehen anderen Spielen genauso offen) und gibt dem Spiel alle Rekorde seiner Varianten als `ctx.records`. |
| Verbindungsabbruch | `on_disconnect = "pause"`: Partie pausiert, bis der Spieler zurück ist; läuft die Schonfrist ab oder verlässt er den Tisch, übernimmt die KI (seit 2026-10-31, vorher gewann der andere). Allein zählt der Rekord dann nicht. |
| KI | Seit 2026-10-31 in der Lobby wählbar (`games/ledtris/ai.py`): bewertet je Stein alle Lagen nach vollen Reihen, Löchern, Höhe und Unebenheit und fährt die beste an. Schwierigkeit steuert Tempo (0,1–0,28 s je Zug) und Bewertungsrauschen. Tick mit 2 KIs p95 ≈ 3,2 ms. |

### 3.1c Snake (Phase 7, Entscheidungen vom 2026-10-29)

Mehrspieler-Schlangen für **2–4 Spieler** (Mensch oder KI) auf der ganzen Matrix – Name „Snake“ auf Wunsch des Nutzers, obwohl es ein Mehrspieler-Spiel mit Runden ist. Spiel-ID `snake`.

| Punkt | Entscheidung |
|---|---|
| Prinzip | **Schlangen mit Futter:** Jede Schlange startet mit Länge 3 eine Zelle vor ihrer Tischkante (etwas links der Mitte aus eigener Sicht) und fährt zur Mitte. Je Spieler liegt ein Futter aus, mindestens 2 (weiß, pulsierend). Fressen = **1 Punkt** und +1 Länge, Spielerfeld blitzt weiß. |
| Anstoßen | Gegen den **Rand (Wand)**, sich selbst oder eine andere Schlange (Kopf an Kopf und Durchtauschen: beide) = die **Hälfte der Punkte dieser Runde** ist weg (abgerundet behalten), die Schlange blinkt 0,8 s und startet **nach 3 s neu** an ihrer Kante mit Länge 3. **Sicherer Neustart (B4, 2026-11-15):** Startzelle ist die übliche oder die nächstgelegene Zelle derselben Kante mit mindestens 4 Feldern Abstand zu fremden Köpfen, 2 zu fremden Gliedern und 5 freien Feldern voraus; gibt es keine, wird später erneut versucht. Danach ist die Schlange **1,5 s geschützt**: Sie blinkt, stößt nirgends an und andere fahren durch sie hindurch (der Rand gilt weiter). Der Schutz endet erst, wenn sie niemanden mehr überdeckt. Niemand scheidet aus. In das Feld, das ein Schwanz im selben Schritt verlässt, darf man fahren. Entscheidung 2026-11-11 (T9), vorher schied man für die Runde aus und gewertet wurde nur die Platzierung. |
| Runden | **Mehrere Runden, Punkte addiert** (3/5/7, Standard 5), jede Runde dauert die **eingestellte Zeit (30/60/90 s, Standard 60)**. Nach allen Runden gewinnt die höchste Summe (Gleichstand = gemeinsame Sieger). 3 s Pause zwischen den Runden, die Matrix zeigt die Nummer der nächsten Runde, das Handy den Platz der Runde. |
| Tempo | 3/4/5 Felder pro Sekunde zu Rundenbeginn (ruhig/normal/flott), +0,06 je Sekunde, höchstens 9. |
| Steuerung | **Blind bedienbar** (nach dem Test 2026-10-29, am Handy abgenommen 2026-10-31): Die ganze Fläche ist die Steuerung. Daumen irgendwo auflegen, das ist die Mitte; ein Stück (22 px) nach oben/unten/links/rechts schieben biegt in diese Richtung ab, aus Sicht des eigenen Platzes, `{"dir": …}`; liegen lassen und weiterschieben für die nächste Kurve, weiter als 56 px zieht die Mitte nach. Jede erkannte Kurve vibriert kurz (nur Android). Umkehren wird ignoriert, bis zu 2 Kurven werden vorgemerkt. Am PC Pfeiltasten/WASD. Pfeil-Knöpfe und Links/Rechts-Hälften gab es kurz, sie sind wieder entfallen. Neigungssteuerung geht nicht: Lagesensoren gibt der Browser nur unter HTTPS frei. |
| KI | `on_disconnect = "ai"`. Wählt je Schritt die Richtung mit dem meisten erreichbaren Platz (Flutfüllung, begrenzt auf den Platz, den sie braucht) und Zug zum Futter. Schwierigkeit: leicht = nur „nicht sofort sterben“, mehr Zufallszüge und gelegentliche Fehler; schwer = meidet zusätzlich Felder neben fremden Köpfen. In KI-gegen-KI-Partien landet schwer klar vor leicht. Tick am Pi p95 ≈ 3 ms mit 4 KIs. |
| Anzeige | Statusanzeige: Punkte je Spielernummer (Summe inklusive laufender Runde) und Zeitbalken der Runde. Handy: Punkte, Restzeit, Runde, Tabelle; nach dem Anstoßen „Neustart in n s“. Klänge: `eat`, `crash`, `round` (auch beim Neustart). |

### 3.1d Reaktion (Phase 7, 2026-10-30)

Reaktionsspiel für **2–4 Spieler** (Mensch oder KI), Spiel-ID `reaction`, Platz egal (`seat_mode = "none"`).

| Punkt | Entscheidung |
|---|---|
| Ablauf | Die Matrix wartet ruhig (pulsierendes Viereck 4 × 3 in der Mitte) zufällig 2–6 s, dann leuchtet sie **weiß** auf. Wer als Erster drückt, bekommt +1: Das Viereck färbt sich in seiner Farbe, breitet sich in 0,5 s über den ganzen Tisch aus und klingt ab, nur sein Spielerfeld bleibt an. Runden: 5/10/15 (Standard 10). Am Ende gewinnen die meisten Punkte, bei Gleichstand gemeinsam (Tabelle: Bestzeit entscheidet die Reihenfolge). |
| Fehlstart | Drücken vor dem Aufleuchten = −1 und für diese Runde gesperrt: Spielerfeld kurz rot, dann aus. Sind alle gesperrt oder drückt 3 s lang niemand, zählt die Runde nicht. |
| Fairness | Es zählt nicht die Ankunftsreihenfolge. Reaktionszeit = Ankunft am Server − Aufleuchten − halbe Ping-Zeit. Die Ankunft ist genau (`ctx.input_age`, nicht auf den 33-ms-Takt gerundet), die Ping-Zeit schickt das Handy mit (`pb.rtt()`, höchstens 300 ms zählen). Nach dem ersten Druck wartet das Spiel 150 ms, ob ein Handy mit schlechterem WLAN noch eine bessere Zeit bringt. |
| Handy | Der ganze Bildschirm ist der Knopf (`{"press": 1, "rtt": ms}`), am PC Leertaste. Das Handy zeigt das Aufleuchten **absichtlich nicht** (`player_view` meldet „wait“ auch während „go“): Geschaut wird auf den Tisch. Nach der Runde: eigene Zeit, Sieger, Bestzeit, Tabelle. |
| KI | Drückt nach ≈ 380 ms (leicht) bis ≈ 250 ms (schwer) ± 40 ms, Fehlstart je Runde 12 % (leicht) bis 2 % (schwer). |
| Statusanzeige | Punkte je Platz, Balken = verbleibende Runden. Klänge: `point`, `early`. |
| Noch nicht gebaut | Varianten für mehr Abwechslung: Farb-Reaktion (nur bei eigener Farbe drücken), Täuschung (Rot = nicht drücken), Ort-Reaktion (nur wer an der leuchtenden Seite sitzt). |

### 3.1e Pixel-Leinwand (Phase 7, 2026-10-30)

Freies gemeinsames Malen für **1–4 Spieler** auf der ganzen Matrix, ohne Punkte und ohne Gewinner. Spiel-ID `pixel`, keine Einstellungen, keine KI. `seat_mode = "choose"`, weil Daumen-Steuerung und Raster sich nach der eigenen Seite richten.

| Punkt | Entscheidung |
|---|---|
| Malen | Zwei Arten, am Handy umschaltbar (gespeichert im Browser): **Daumen** (Standard, blind bedienbar wie bei Snake): Daumen auflegen und schieben bewegt den eigenen Leuchtpunkt, aus Sicht des Platzes, ein Feld sofort, dann alle 0,13 s, `{"move": dir\|null}`; der Punkt malt, solange der Stift unten ist; kurz tippen oder Knopf schaltet den Stift, `{"pen": 1}`. **Raster**: das Bild steht auf dem Handy aus Sicht des Platzes (N/S 14 × 11, W/E 11 × 14), der Finger malt direkt, `{"paint": [[c, r], …]}`; Lücken beim schnellen Ziehen füllt das Handy. |
| Farben | 8 Farben plus Radierer oben auf dem Handy, `{"color": i}` (−1 = Radierer). Jeder startet mit einer anderen Farbe. Das Spielerfeld zeigt die gewählte Farbe. |
| Leuchtpunkt | Nur bei der Daumen-Steuerung (`{"cursor": bool}` vom Handy), im Raster gibt es keinen. Stift unten: blinkt zwischen Farbe und Weiß; Stift oben: blinkt aus. |
| Löschen / Ende | „Alles löschen“ für alle Spieler (mit Rückfrage), `{"clear": 1}`. Es gibt kein Ende von selbst: Der Host beendet über „Abbrechen“; sind alle gegangen, endet das Spiel („Leinwand geschlossen“). |
| Verbindungsabbruch | `on_disconnect = "freeze"`: Das Spiel läuft ohne den Spieler weiter, sein Punkt bleibt stehen (seit 2026-10-30 im Runner umgesetzt, vorher wirkte der Wert wie „pause“). |
| Statusanzeige | „Malen“. |

### 3.1f Turmbau (Phase 7, 2026-10-31)

Eigenes Stapelspiel für **1–4 Spieler** (Mensch oder KI), Spiel-ID `turmbau`, Platz egal (`seat_mode = "none"`).

| Punkt | Entscheidung |
|---|---|
| Feld | 11 breit × 14 hoch wie LEDtris allein: Der Turm wächst von der Westkante nach Osten, der Stein schwingt an der Ostkante. Sockel und erster Stein sind 4 breit. Alle schauen von der Westseite (Manifest `facing = "W"`, der Countdown zeigt dorthin), eine Platzwahl gibt es nicht. |
| Ablauf | Der aktuelle Stein schwingt hin und her; ein Druck irgendwo aufs Handy lässt ihn fallen. **Überstehende Teile fallen ab**, der Turm wird schmaler und der nächste Stein ebenso. Breiter wird er nie. Liegt ein Stein ganz daneben, ist das ein Fehlwurf. |
| Mehrspieler | **Gemeinsamer Turm reihum:** Jeder setzt einen Stein, dann ist der Nächste dran. Wer danebensetzt, scheidet aus, der Turm beginnt neu mit Sockel und Starttempo. Der Letzte gewinnt die Runde, ein Turnier braucht es nicht. Allein ist nach dem Fehlwurf Schluss. |
| Runden (B7, 2026-11-15) | Mit mehreren Spielern **1, 3 oder 5 Runden** (Standard 3). Ist nur noch einer übrig, endet die Runde; 3 s lang steht die Nummer der nächsten Runde weiß zur Westseite, dann bauen alle wieder mit, und der Beginn wandert reihum. Bei 1 Runde gewinnt wie bisher, wer zuletzt übrig ist. Bei 3 oder 5 Runden werden die **Punkte addiert**, die höchste Summe gewinnt (Gleichstand: alle mit der Summe; in der Rangliste vorn, wer in der letzten Runde länger dabei war). Allein immer ein Durchgang. Handy: Kasten „Runde 2/3“, in der Pause „Runde 3 von 3“. |
| Punkte | 1 je Stein, +2 für einen exakten Treffer (nichts fällt ab). Allein: dauerhafter Rekord (`turmbau` in `records.json`); hat zwischendurch die KI übernommen, zählt er nicht. |
| Tempo | 3/4/5 Felder/s beim ersten Stein (ruhig/normal/flott), +0,35 je Stein, höchstens 12. Wer 15 s nicht drückt, dessen Stein fällt von selbst. |
| Hoher Turm | Ab der Feldmitte (7 Stockwerke) rutscht der Turm mit jedem Stein eine Zeile weg, der Turm kann also unbegrenzt wachsen. |
| Fairness | Der Stein landet dort, wo er beim Druck war: Position zurückgerechnet um `ctx.input_age` plus halbe Ping-Zeit, höchstens 200 ms. |
| Handy | Der ganze Bildschirm ist der Knopf (`{"press": 1, "rtt": ms}`), am PC Leertaste. Färbt sich und vibriert kurz, wenn man dran ist. |
| Tisch | Spielerfeld des aktiven Spielers blinkt, die anderen gedimmt, Ausgeschiedene aus. Statusanzeige: Punkte je Platz; allein Rekord („R…“) gegenüber. Klänge: `land`, `perfect`, `miss`. |
| KI | Zielt mit einem Fehler je Stein (0,3–1,9 Felder), mit steigendem Tempo ungenauer. Springt bei Verbindungsabbruch ein (`on_disconnect = "ai"`). |

### 3.1g Pixelangriff (Phase 7, 2026-11-15, Idee S2)

Eigenes Spiel aus dem Genre „feste Kanone gegen Gegnerwellen“ (kein Nachbau, keine Bunker) für **1–4 Spieler** (Mensch oder KI), Spiel-ID `pixelangriff`, Platz egal (`seat_mode = "none"`, `facing = "W"`). Spielregeln nach der Beschreibung des Nutzers vom 2026-11-15.

| Punkt | Entscheidung |
|---|---|
| Feld | 11 breit × 14 hoch wie Turmbau, gespielt von der Westkante. Schiff unten (Zeilen 12–13: 3 Pixel breit mit Spitze, Spielerfarbe). Es fährt bis ganz an den Rand, der äußere Flügel ragt dann hinaus; so trifft es auch Gegner in den Randspalten (nach dem Test am Tisch 2026-11-15, vorher endete es eine Spalte vor dem Rand). Gegner je 1 Pixel (violett), eigener Schuss weiß, gegnerische Schüsse orange. Leben als schwache Punkte in der hintersten Zeile. |
| Mehrspieler | **Nacheinander** (Nutzer-Entscheidung): Jeder spielt eine ganze Partie mit 3 Leben, dann ist der Nächste dran. Die meisten Punkte gewinnen, Gleichstand = gemeinsame Sieger. Allein: dauerhafter Rekord (`pixelangriff` in `records.json`); hat zwischendurch die KI übernommen, zählt er nicht. |
| Ablauf je Spieler | **Startbild** 2,5 s: Spielernummer in der eigenen Farbe, Schiff unten, Rand läuft ab wie beim Countdown, Spielerfeld blinkt, Handy vibriert. Dann Wellen. **Game Over** 3 s: Schiff blitzt, dann gedimmte Gegner, Rahmen in Spielerfarbe blinkt, Punkte in der Mitte. Nach dem Letzten folgt die übliche Ergebnisanzeige des Runners. |
| Steuerung | **Daumen schieben, Dauerfeuer** (Nutzer-Entscheidung): Daumen irgendwo auflegen, nach links/rechts schieben (ab 18 px) fährt das Schiff mit 9 Feldern/s, solange er dort bleibt; loslassen = stehen. `{"axis": -1 / 0 / 1}`. Geschossen wird von selbst, sobald kein eigener Schuss unterwegs ist (höchstens einer). **Dauerfeuer am Handy abschaltbar** (Schalter unter der Steuerfläche, das Handy merkt sich die Wahl, `{"autofire": false}`): Dann schießt jede neue Berührung `{"fire": 1}`, auch ein zweiter Finger, während der Daumen steuert. Die KI schießt immer. Am PC Pfeiltasten oder A/D, Leertaste schießt. |
| Gegner | Welle n hat 3 + n Gegner (höchstens 16), in Reihen zu 4 mit je einer Spalte Abstand. Sie ziehen gemeinsam seitlich, am Rand eine Zeile vor und kehren um. Schrittzeit 0,75/0,6/0,48 s (ruhig/normal/flott) × 0,88 je Welle, schneller, je weniger übrig sind (mindestens 0,12 s). Erreicht ein Gegner die Höhe des Schiffs, ist die Partie des Spielers sofort vorbei. |
| Gegnerische Schüsse | Der unterste Gegner einer zufälligen Spalte schießt; 0,5/0,7/0,9 je s in Welle 1, +20 % je Welle und mehr mit der Spielzeit (höchstens 3/s), gleichzeitig höchstens 1 + Welle/2 (bis 4). 7 Zeilen/s, der eigene Schuss 16. Treffen sich zwei Schüsse, verschwinden beide. |
| Treffer | Schiff getroffen: −1 Leben, Feld leuchtet kurz auf, Handy vibriert, 2 s unverwundbar (Schiff blinkt). |
| Punkte | 1 je Gegner, beim Leeren einer Welle zusätzlich die Nummer der Welle. Statusanzeige: Punkte je Spielernummer, allein Rekord („R…“) daneben. |
| Handy | Punkte, Leben (♥), Welle; „Du bist dran!“ / „Anna ist dran“ / „Fertig!“; Tabelle bei mehreren Spielern. Klänge: `boom`, `hit`, `wave`, `over`. |
| KI | Weicht Schüssen aus, die sie kommen sieht (2,5–7,5 Zeilen je nach Stufe), sonst fährt sie unter den untersten Gegner. Schwächere Stufen entscheiden seltener, zielen öfter daneben und fahren auch in Schüsse hinein. 8 Partien je Stufe: leicht ≈ 25, mittel ≈ 28, schwer ≈ 41 Punkte. Springt bei Verbindungsabbruch ein, läuft in der Demo mit. |

### 3.1h Pixelflug (Phase 7, 2026-11-15, Idee S1)

Eigenes Flugspiel nach der Spielbeschreibung des Nutzers in 8.6.1, kein Nachbau: eigener Name, eigene Gestaltung (Säulen statt Röhren, ein Pixel je Figur). Spiel-ID `pixelflug`, **1–4 Spieler**: allein, zu zweit, mit 3–4 als Turnier jeder gegen jeden wie LEDtris (`tournament = True`, Manifest `max_players = 2`). Die Lobby zeigt solche Spiele als „1 bis 4 Spieler · ab 3 als Turnier“ (vorher „1 bis 2“, auch bei LEDtris). Entscheidungen des Nutzers 2026-11-15: Name Pixelflug, ganze Matrix von Süden, beide Figuren in derselben Spalte, allein Rekord, KI in drei Stufen.

| Punkt | Entscheidung |
|---|---|
| Feld | Ganze Matrix, 14 breit × 11 hoch, gespielt von der **Südkante**. `seat_mode = "none"`, `facing = "S"`, `seats = {1: ("S",), 2: ("S", "S")}`: Beide stehen im Süden, auch im Turnier („Nächste Partie: Anna gegen Ben, beide an S“). |
| Figuren | Je ein Pixel in Spielerfarbe, **beide in Spalte 3** (von West): Sie erreichen jede Säule gleichzeitig. Auf demselben Pixel wechselt die Farbe sechsmal je Sekunde. Bis zum ersten eigenen Druck (höchstens 2 s) schwebt jede Figur. |
| Physik | In Pixeln und Sekunden, unabhängig von der Bildrate: Schwerkraft 20 px/s², ein Druck setzt die Geschwindigkeit auf −8,2 px/s (Sprung ≈ 1,7 px), höchstens 8 px/s Fallen. Weicher seit dem ersten Eindruck des Nutzers 2026-11-15 (vorher 34 px/s², −10,5 px/s, 13 px/s: „fällt sehr schlagartig“). Positionen als Kommazahl, gezeichnet abgerundet. Alle Stellschrauben oben in `games/pixelflug/game.py`. |
| Säulen | Kommen von Osten (aus Sicht der Spieler von rechts), je 1 Spalte breit, 7 Spalten Abstand. Lücke 5 Zeilen bei den ersten 3 Säulen, danach 4, nie direkt am Rand, wandert von Säule zu Säule höchstens 3 Zeilen. Tempo 3,0/3,8/4,6 px/s (ruhig/normal/flott), +0,03 je Sekunde, höchstens 7. Lückenkante etwas heller. |
| Kollision | Gegen das gezeichnete Bild: Säule in Spalte 3 und Figur nicht in der Lücke. Oberer und unterer Rand zählen ebenfalls als Absturz. Abgestürzte Figuren blinken 0,8 s und verschwinden, das Spielerfeld geht aus, das Handy vibriert. |
| Wertung | Jede Säule, die ganz hinter den Figuren liegt, gibt allen noch Fliegenden einen Punkt. Wer abstürzt, ist raus, der andere fliegt weiter; Ende, wenn alle abgestürzt sind. Die meisten Säulen gewinnen, Gleichstand = beide (Rangliste: wer länger flog). Allein: Rekord (`pixelflug` in `records.json`), nicht wenn zwischendurch die KI übernommen hat. |
| Handy | Ganzer Bildschirm ist der Knopf (`{"flap": 1}`), am PC Leertaste. Säulen, allein Rekord, Tabelle zu zweit. Klänge: `flap`, `point`, `crash`. |
| Verbindungsabbruch | `on_disconnect = "pause"` wie LEDtris: pausiert, nach der Schonfrist übernimmt die KI. |
| KI | Hält die Figur in der Mitte des sicheren Bereichs der nächsten Lücke (Drückhöhe so, dass der Sprung oben nicht anstößt und unten nichts durchfällt), schaut einen Takt voraus. Stufen über Zielfehler (0,3–1,2 Zeilen) und kurze Aussetzer (0,03–0,43 je s), beides wächst mit dem Tempo. 6 Flüge allein je Stufe mit der weichen Physik, Median: leicht 5, mittel 11,5, schwer 32 Säulen. Läuft in der Demo mit. |
| Offen am Tisch | Schwerkraft und Sprunghöhe, Lückenhöhe, Tempo; ob der `flap`-Klang bei zwei Spielern zu viel ist. |

### 3.1i Airhockey (Phase 7, 2026-11-17, Idee S6)

Neue Idee des Nutzers vom 2026-11-17. Spiel-ID `airhockey`, zu zweit (Mensch oder KI), mit 3–4 Spielern als Turnier jeder gegen jeden (`tournament = True`). Entscheidungen des Nutzers 2026-11-17: Touchfeld = eigene Hälfte, Ende bei 10 Toren oder nach 2 Minuten (seit 2026-11-17 in der Lobby einstellbar), erst einmal nur 1 gegen 1, die KI gehört schon in den Prototyp.

| Punkt | Entscheidung |
|---|---|
| Feld | Ganze Matrix, gespielt über die lange Seite: **W gegen O** (`seat_mode = "fixed"`, `seats = {2: ("W", "E")}`). Jede Hälfte leicht in Spielerfarbe. **Schmalseiten = sichtbare Bande** (Spalte 0 und 13, schwach weiß 60), mittig darin das Tor: 5 Zeilen (3–7) in der Farbe des Verteidigers (1/3 Helligkeit). Der Puck prallt an der Bandenspalte ab und kommt nur durchs Tor hinein. Die Längsseiten haben keine eigene Bandenspalte, dort ist der Matrixrand die Bande. **Mittellinie** schwach weiß (32), 2 Spalten breit (6 und 7), weil 14 Spalten keine Mittelspalte haben. Spielraum je Schläger damit 6 × 11. Beides Wunsch des Nutzers 2026-11-17 („Tor im Rand integriert“). Ecken abgerundet (Bogen 1,2 px für den Puck-Mittelpunkt), damit der Puck nicht festklemmt. |
| Darstellung | Puck weiß, Schläger in Spielerfarbe, je **ein volles Pixel**: das, in dem der Mittelpunkt liegt (gerechnet wird weiter mit Kommazahlen). Der erste Prototyp zeichnete weich (Helligkeit auf bis zu vier Nachbarpixel verteilt); das irritierte den Nutzer am Tisch 2026-11-17 bei dem groben Raster sehr, deshalb verworfen. |
| Physik | Kommazahlen in px und s, Teilschritte ≤ 0,25 px. Schläger folgt dem Ziel mit höchstens 24 px/s, sein Weg wird gleichmäßig auf die Teilschritte verteilt. Treffer bei 1,0 px Mittelpunktabstand (die Pixel berühren sich); der Puck prallt mit dem Schwung des Schlägers ab (Rückprall 0,9), höchstens 18 px/s. Bande 0,9, Reibung 0,25/s. Klemmt der Puck an der Bande, weicht der Schläger und verliert seinen Schwung. Liegt der Puck 3 s fast still, rollt er mit 2,5 px/s zur Mitte. Alle Stellschrauben oben in `games/airhockey/game.py`. |
| Ablauf | Anstoß aus der Mitte, langsam (3 px/s) zu einer zufälligen Seite. Tor, wenn der Puck-Mittelpunkt im Tor die Torlinie erreicht. Danach blinkt das Tor 1 s, das Feld leuchtet kurz in der Farbe des Schützen, und der Puck liegt still in der Mitte der Hälfte dessen, der das Tor bekam. |
| Wertung | Wer zuerst die eingestellten Tore hat, gewinnt; nach Ablauf der Zeit gewinnt, wer vorn liegt, Gleichstand = Unentschieden (im K.-o. entscheidet das Los). Einstellungen (`AirhockeySettings`): Tore zum Sieg 5/10/15 (Standard 10), Minuten 2/3/5 (Standard 2). Statusanzeige: Tore, darunter die Restzeit als Balken. |
| Handy | Das Touchfeld ist die eigene Hälfte: oben Mittellinie, unten das eigene Tor. Wo der Finger liegt, fährt der Schläger hin; loslassen = er bleibt stehen. Sendet `{"fwd": 0…1, "right": 0…1}` aus eigener Sicht, am PC Pfeiltasten oder WASD. Oben Spielstand und Restzeit, kein Puck auf dem Handy. Klänge: `hit`, `wall`, `goal`. |
| KI | Verteidigt vor dem Tor dort, wo der Puck die Abwehrlinie kreuzen wird (mit Bandenabprallern). Liegt der Puck gut in der eigenen Hälfte, holt sie hinter ihm aus und zieht durch, auf das Tor oder über die Bande; geht das wegen der Bande nicht, wählt sie eine andere Schussrichtung. Stufen über Tempo des „Fingers“ (9–26 px/s), Reaktionszeit und Zielfehler. KI gegen KI: etwa 2–4 Tore je Partie und Seite, die starke Stufe gewinnt klar gegen die leichte, kein Seitenvorteil. Läuft in der Demo mit. |
| Verbindungsabbruch | `on_disconnect = "pause"` wie LEDtris und Pixelflug. |
| Offen am Tisch | WLAN-Verzögerung beim direkten Führen ist i. O. (Nutzer 2026-11-17). Ob sich ein Treffer bei 1-Pixel-Puck und -Schläger fair anfühlt (sonst Trefferabstand größer), Schläger- und Pucktempo, Torbreite, ob das Touchfeld die Proportion der Hälfte haben sollte (jetzt füllt es den Bildschirm). |

### 3.2 Manifest

```python
@dataclass(frozen=True)
class GameManifest:
    id: str                         # "pong"
    name: str                       # "Pong" (auch für die Statusanzeige)
    min_players: int                # inkl. KI
    max_players: int
    seats: dict[int, tuple[Seat, ...]]   # Spielerzahl → Sitzbelegung, z. B. {2: (N, S), 3: (N, W, E), 4: (N, E, S, W)}
    field: tuple[int, int] | None = None  # gewünschte Spielfeldgröße, z. B. (11, 11); None = ganze Matrix
    supports_ai: bool
    on_disconnect: Literal["pause", "ai", "freeze"]   # Verhalten bei Verbindungsabbruch
    tick_hz: int = 30
    controller: str = "controller/index.js"           # relativ zum Spielpaket
    settings_schema: type[BaseModel] | None = None    # z. B. Leben, Ballgeschwindigkeit
```

### 3.3 Spielmodul

```python
class GameModule(ABC):
    """Wird nur vom GameRunner aufgerufen, immer im Event-Loop-Thread.
    Regeln: kein I/O, kein await, kein time.time() (nur ctx.now / dt), Zufall nur über ctx.rng.
    Budget pro Tick (update + render): < 5 ms auf dem Pi 3B."""

    def __init__(self, ctx: "GameContext", players: list["PlayerSlot"], settings: BaseModel): ...

    # Lebenszyklus
    def start(self) -> None: ...                       # nach dem Countdown
    def update(self, dt: float) -> None: ...           # fester Zeitschritt (1/tick_hz)
    def render(self, canvas: Canvas) -> None: ...      # zeichnet den kompletten Frame
    def result(self) -> "GameResult | None": ...       # ≠ None → Spiel beendet

    # Eingaben (werden gesammelt und vor update() in Ankunftsreihenfolge zugestellt)
    def on_input(self, pid: str, data: dict) -> None: ...

    # Spieler-Ereignisse
    def on_player_disconnected(self, pid: str) -> None: ...
    def on_player_reconnected(self, pid: str) -> None: ...
    def on_player_left(self, pid: str) -> None: ...      # nur ohne KI: Tisch verlassen / Schonfrist abgelaufen

    # Sichten (der Runner ruft sie gedrosselt auf und sendet nur bei Änderung)
    def player_view(self, pid: str) -> dict: ...       # → Handy, z. B. {"lives": 2, "alive": True}
    def status_view(self) -> "StatusContent | None": ...   # → Statusanzeige
    def spectator_view(self) -> dict: ...              # → Zuschauer-Handys, z. B. {"lives": {"N": 3, "S": 1}}
```

### 3.4 Kontext (vom Core für das Spiel bereitgestellt)

```python
class GameContext(Protocol):
    width: int; height: int                     # ganze Matrix (14 × 11)
    field: FieldRect                            # Spielfeld (w, h, x0, y0)
    rng: random.Random
    now: float                                  # Spielzeit in s, pausiert mit
    records: dict[str, int]                     # gespeicherte Rekorde je Variante ("" = Standard), siehe GameResult.highscore
    margin: int                                 # Helligkeit für ungenutzte Fläche (schwach weiß)
    def seat(self, pid: str) -> SeatGeometry: ...
    def sound(self, name: str, *, where: Literal["device", "phones", "both"] = "device") -> None: ...
    def vibrate(self, pid: str, pattern_ms: list[int]) -> None: ...
    def send(self, pid: str, event: str, data: dict | None = None) -> None: ...    # einmalige Events
    def broadcast(self, event: str, data: dict | None = None) -> None: ...
    def log(self) -> logging.Logger: ...
```

Alle Methoden des Kontexts **legen nur in Puffer ab**. Der Runner verteilt die Inhalte nach dem Tick.

### 3.5 Spieler und KI

```python
@dataclass
class PlayerSlot:
    pid: str
    name: str
    color: tuple[int, int, int]
    seat: Seat
    is_ai: bool

class AIController(ABC):
    """Je ein KI-Controller pro KI-Platz. Bekommt eine Leseansicht des Spiels
    und liefert Eingaben im selben Format wie der Handy-Controller."""
    def __init__(self, pid: str, seat: SeatGeometry, difficulty: float): ...
    def think(self, game: GameModule, dt: float) -> list[dict]: ...
```

Die KI läuft im Tick **vor** `update()`. Fällt ein Mensch aus und gilt `on_disconnect == "ai"`, kann der Runner einen KI-Controller übergangsweise auf dessen Platz setzen. **Spiele ohne KI** (`supports_ai = False`) pausieren beim Verbindungsabbruch; verlässt der Spieler den Tisch oder läuft die Schonfrist ab, ruft der Runner `on_player_left` – das Spiel entscheidet (LEDtris: der andere gewinnt). Vorher blieb die Partie in diesem Fall für immer pausiert.

### 3.6 Registrierung

`games/pong/__init__.py` exportiert `MANIFEST` sowie `create(ctx, players, settings) -> GameModule` und `create_ai(...) -> AIController`. `registry.py` importiert alle Unterpakete von `gametable.games` und stellt die Controller-Dateien unter `/games/<id>/…` bereit.

---

## 4. Schnittstellen der Anzeigen (Treiber ↔ Simulator austauschbar)

Für beide Anzeigen gibt es zwei Ebenen: **Backend** (dummes, blockierendes Schreiben auf ein Gerät) und **Service** (Thread, Mailbox, Logik). Ausgetauscht wird nur das Backend.

### 4.1 Matrix

```python
class MatrixBackend(ABC):
    """Blockierend; wird nur aus dem MatrixOutput-Thread aufgerufen."""
    width: int; height: int
    def open(self) -> None: ...
    def write(self, rgb: bytes) -> None: ...   # W*H*3 Bytes, logische Reihenfolge (zeilenweise, (0,0) zuerst),
                                               # danach 4 × 3 Bytes Spielerfelder in der Reihenfolge N, E, S, W
    def close(self) -> None: ...               # Hardware: alle LEDs aus

class MatrixOutput:
    """Für den Game-Loop. Nicht-blockierend."""
    def __init__(self, backends: list[MatrixBackend], brightness: float, gamma: float, power_budget_a: float): ...
    def show(self, frame: Frame) -> None: ...  # Mailbox mit einem Platz; ein älterer Frame wird verworfen
    def set_brightness(self, value: float) -> None: ...   # geklemmt auf ≤ config.max_brightness (0.8)
    def stats(self) -> OutputStats: ...        # fps, dropped, write_ms
```

- `Frame` ist ein unveränderlicher Snapshot (`bytes` + Größe + `lamps` = Spielerfelder N, E, S, W), erzeugt aus `Canvas.freeze()`. `Canvas.clear()` löscht auch die Felder.
- **Spielerfelder in der Kette:** Sie hängen hinter der letzten Matrix-LED (LED 154–161). Paar *i* der Kette liegt an Position `lamp_chain[i]` (0 = links), die Position gehört zum Platz `lamp_seats[pos]`; `lamp_leds` = LEDs je Feld (0 = keine verbaut). Bestimmen mit `tools/led_test.py lamps` (Paare ROT, GRÜN, BLAU, WEISS in Kettenreihenfolge). Helligkeit, Gamma und Strombegrenzung gelten für die Felder genauso.
- **Helligkeit, Gamma und Strombegrenzung** werden in `MatrixOutput` angewendet, nicht im Spiel. Der Strombegrenzer schätzt den Strom über die Summe der Kanalwerte (20 mA pro Kanal bei 255) und skaliert jeden Frame, der mehr als `power_budget_a` (7,5 A) ziehen würde, nach unten. **Das Strombudget ist die eigentliche Grenze.** `max_brightness` (80 %) ist eine harte Obergrenze aus der Konfiguration, kein Spiel kann sie überschreiten. Bunte Inhalte auf dunklem Grund dürfen damit hell sein, große weiße Flächen werden gedrosselt (volles Weiß auf allen LEDs ≈ 9,2 A → bei 7,5 A höchstens ≈ 80 %, also etwa die Grenze von `max_brightness`). Standardhelligkeit bleibt 30 %, bis die Stromversorgung geprüft ist (9.2).
- **Pixel-Mapping** (Serpentine, Startecke, Rotation) steckt in `mapping.py` und wird nur vom `ws281x`-Backend benutzt. Das Sim-Backend bekommt logische Pixel.
- **SPI-Codierung (in Phase 0b geprüft):** 1 Datenbit = 4 SPI-Bits bei 3,2 MHz (`1110` = 1, `1000` = 0). Der Pi teilt den Takt bei `core_freq=250` auf ≈ 3,1 MHz, das ergibt ≈ 320 ns High für eine 0 und ≈ 960 ns für eine 1. Vor **und** nach den Daten steht eine Low-Pause von 300 µs. Ohne die Pause davor zeigte die erste LED dauerhaft Grün, mit der älteren 3-Bit-Codierung (0-Bit ≈ 420 ns) ebenfalls. Nur LED 0 sieht das Timing des Pi, alle weiteren bekommen ein von der Vorgänger-LED neu erzeugtes Signal. Fehler, die nur die erste LED betreffen, deuten deshalb immer auf das Timing oder den Pegel am Pi-Ausgang hin.
- Mehrere Backends gleichzeitig sind möglich (z. B. `ws281x` + `sim` auf dem Pi zur Fehlersuche).
- Das Sim-Backend sendet den Frame binär (3 + 462 + 12 Bytes, Spielerfelder von links nach rechts) an alle `/sim/ws`-Clients. Der Simulator zeigt die Felder links und rechts neben der Statusanzeige. Das Senden wird per `loop.call_soon_threadsafe` in den Event-Loop übergeben.

### 4.2 Statusanzeige

```python
class StatusBackend(ABC):
    """Blockierend; nur aus dem StatusService-Thread."""
    width: int = 32; height: int = 8
    def open(self) -> None: ...
    def write(self, bitmap: bytes) -> None: ...   # 32×8 Bit, zeilenweise gepackt (32 Bytes)
    def set_contrast(self, level: int) -> None: ...
    def close(self) -> None: ...

class StatusService:
    """Für alle anderen Komponenten. Alle Methoden nicht-blockierend und thread-sicher."""
    def set_idle(self, content: StatusContent) -> None: ...       # Grundinhalt, z. B. Lauftext "gametable.local · 192.168.1.57"
    def set_game(self, content: StatusContent | None) -> None: ...   # Spielstand; None = Spiel vorbei
    def notify(self, content: StatusContent, seconds: float = 3.0) -> None: ...  # temporärer Hinweis, höchste Priorität
```

```python
@dataclass(frozen=True)
class StatusContent:
    kind: Literal["text", "scroll", "scores", "bitmap"]
    text: str | None = None
    scores: tuple[str, ...] | None = None       # je Spielernummer 1–4, z. B. ("3", "1", "", "2"); "" = nicht im Spiel,
                                                # angeordnet wie die Spielerfelder
    bitmap: bytes | None = None
    scroll_speed: float = 20.0                  # px/s
```

- Der Thread rendert mit eigenem Takt (~20 Hz für weiches Scrollen) und schreibt nur bei Änderung. Gerendert wird mit eigenen Bitmap-Fonts (`fonts.py`: 5×7 und 3×5 für zweistellige Spielstände) statt mit PIL. Das spart eine Abhängigkeit, und der Font ist derselbe, der mit `tools/status_test.py` geprüft wurde.
- `set_game` vergleicht mit dem letzten Inhalt, sodass ein unveränderter Spielstand keine Arbeit erzeugt.
- **Die Anzeige ist einfarbig.** Spielerfarben gehen dort nicht. Die Zuordnung läuft über die Position: Die Zahlen stehen in der Reihenfolge der Spielerfelder, die links und rechts neben der Anzeige in Spielerfarbe leuchten.
- Die Anzeige sitzt an der Nordkante. Sie ist so ausgerichtet, dass sie von S, also von der gegenüberliegenden Seite, lesbar ist (zu prüfen beim Einbau). Die Ausrichtung ist über `rotate` in der Konfiguration einstellbar.
- **Treiber `max7219`** (eigener Code statt luma, Entscheidung Phase 4): spricht die Module direkt über spidev an, genau wie `tools/status_test.py`. Ausrichtung über `rotate` (je Modul 0/90/180/270), `mirror`, `reverse` – Werte aus `status_test.py orient` übernehmen – und `flip` (ganze Anzeige 180°). Alle 60 s werden die Register neu gesetzt (Selbstheilung).

### 4.3 Audio (gleiche Struktur)

```python
class AudioBackend(ABC):
    def open(self) -> None: ...                      # Gerät öffnen; Fehler → Service läuft ohne dieses Backend weiter
    def load(self, name: str, path: Path) -> None: ...
    def play(self, name: str, volume: float) -> None: ...

class AudioService:
    def load_dir(self, area: str, directory: Path) -> None: ...   # alle *.wav als "<area>/<datei>"
    def play(self, name: str, volume: float = 1.0) -> None: ...   # Queue (32), nicht-blockierend; Überlauf → verwerfen
```

- **Klangnamen** haben die Form `<bereich>/<name>`: `core/countdown`, `core/go`, `core/win` liegen in `web/static/sounds/`, Spielklänge in `games/<id>/sounds/` (z. B. `pong/hit`). Daraus ergibt sich die URL für Simulator und Handys (`/static/sounds/…`, `/games/<id>/sounds/…`). Die WAV-Dateien erzeugt `tools/make_sounds.py` (synthetisch, zusammen 84 KB).
- **Backends:** `device` = pygame.mixer auf dem Klinkenausgang (Gerät über einen Teil des Namens, `alsa_device = "Headphones"`; Mixer bleibt dauerhaft offen), `sim` = `{"t": "sim.sound", "url", "volume"}` an die Simulator-Seite (Ton erst nach Klick auf „Ton an“, Browser-Regel), `null`. Mehrere gleichzeitig möglich.
- **Im Spiel:** `ctx.sound(name, where=…)`: `device` → Tisch, `phones` → `fx {sound}` an alle Handys (die Shell spielt die WAV-Datei des Spiels, sonst Piepton), `both`. Pong: Treffer und Wand nur am Tisch, Tor auch auf den Handys.

### 4.4 Auswahl über die Konfiguration

```toml
# config/pi.toml
[matrix]
backends = ["ws281x"]          # dev: ["sim"] oder ["ws281x", "sim"]
width = 14
height = 11
serpentine = "rows"            # Zeile 0 links→rechts, Zeile 1 rechts→links, … (in Phase 0b prüfen)
origin = "top_left"
max_brightness = 0.8            # harte Obergrenze; die eigentliche Grenze ist power_budget_a
power_budget_a = 7.5            # 10-A-Netzteil nur für die LEDs, siehe Strombudget in 9.2
spi_device = "/dev/spidev0.0"
color_order = "GRB"            # WS2812B
spi_bits = 4                   # SPI-Bits pro Datenbit: 4 → 3,2 MHz (0-Bit ≈ 320 ns). 3 → 2,4 MHz ist zu lang für neuere WS2812B
reset_us = 300                 # Low-Pegel VOR und NACH jedem Frame
# Feld 1–4 von links nach rechts gehört zur Spielernummer 1–4
lamp_chain = [0, 1, 2, 3]      # Paar i hinter der Matrix liegt an Position lamp_chain[i] (led_test.py lamps)
lamp_leds = 2                  # LEDs je Feld, 0 = keine Felder
lamp_columns = [[0, 1], [2, 3], [10, 11], [12, 13]]   # Matrixspalten unter den Feldern (Leerlauf)
margin = 60                    # ungenutzte Fläche neben dem Spielfeld schwach weiß (0 = aus)

[status]
backends = ["max7219"]         # dev: ["sim"], zusätzlich echte Anzeige: ["max7219", "sim"]
spi_port = 1
spi_device = 0
speed_hz = 1000000             # SPI1-Takt explizit (hängt sonst am core_freq)
cascaded = 4
rotate = 0                     # je Modul 0/90/180/270  ┐
mirror = false                 #                        │ aus tools/status_test.py orient
reverse = false                # Modulreihenfolge       ┘
flip = false                   # ganze Anzeige 180°, lesbar von der Gegenseite
contrast = 2
fps = 20

[audio]
backends = ["device"]          # dev: ["sim"], zum Mithören am Tisch ["sim", "device"]
alsa_device = "Headphones"     # Teil des Gerätenamens (bcm2835 Headphones)
buffer = 512                   # kleiner Puffer = geringe Latenz; bei Knacksern erhöhen
volume = 0.8

[netd]
socket = "/run/gametable/netd.sock"   # dev: Fake-netd im selben Prozess

[web]
port = 80                      # dev: 8000
```

---

## 5. WebSocket-Nachrichtenformat (Browser ↔ Server)

### 5.1 Grundlagen

- Endpunkt `/ws` für Spieler, `/sim/ws` für den Simulator.
- **JSON-Textnachrichten** mit Umschlag: `{"t": "<typ>", "d": {...}}`. Optional `"id"` bei Anfragen, deren Antwort zugeordnet werden muss (`"re": id`).
- Protokollversion beim Handshake. Bei falscher Version lädt der Client die Seite neu, dann ist der Cache veraltet.
- Bei < 10 Nachrichten/s pro Handy ist JSON völlig ausreichend. Binär wird nur für Simulator-Frames verwendet.

### 5.2 Verbindungsaufbau und Reconnect

**Startseite (Phase 7, 2026-10-29):** `http://gametable.local` meldet nicht mehr automatisch an. Zuerst kommt eine Startseite mit einem kurzen Überblick über den Tisch (`GET /api/table`: Spieler, KI, freie Plätze, Zuschauer, laufendes Spiel – ohne Namen), dem Namensfeld (vorbelegt aus `localStorage`) und dem Knopf **„Am Tisch anmelden“**. Erst dieser Knopf öffnet den WebSocket und schickt `hello`. Hat der Browser schon ein Token (`localStorage`, seit 2026-11-15; also nach Neuladen, Standby, neuem Tab oder erneutem Scannen), verbindet er direkt wieder, damit niemand mitten im Spiel seinen Platz verliert. Nach dem Abmelden (`bye left`), dem Entfernen (`bye kicked`) und bei vollem Tisch kommt man auf die Startseite zurück. Ein Hinweis oben sagt, was passiert ist.

```
Client                                   Server
  │ hello {proto:1, token?:"…", name?}   │
  │ ────────────────────────────────────►│  Token bekannt und in der Schonfrist → gleicher Spieler
  │ welcome {pid, token, role, seat?,    │  sonst neuer Spieler (wenn Platz frei, sonst Zuschauer)
  │          color, app_state, game?}    │
  │ ◄────────────────────────────────────│
  │ lobby.state {...} / game.load {...}  │  aktueller Zustand sofort hinterher
```

- Das Token (128 Bit, zufällig) liegt seit 2026-11-15 in `localStorage`: Alle Tabs desselben Browsers sind derselbe Spieler (vorher `sessionStorage` pro Tab; beim Beta-Test führte das zu doppelten Spielern, siehe 8.5 B1). Name und Wunschfarbe liegen als Vorschlag ebenfalls in `localStorage`. Meldet sich dasselbe Token ein zweites Mal an, wird die ältere Verbindung mit Code 4001 geschlossen („In einem anderen Tab geöffnet“).
- **Zwei Schonfristen** (`[lobby]`): Nach `grace_s` (60 s) gilt ein Getrennter als „weg“: Ein laufendes Spiel, Turnier, Platzwahl oder Spieleabend macht ohne ihn weiter (wie vorher bei Ablauf der Schonfrist), und die Spielleitung geht an den nächsten verbundenen Spieler. In der Lobby behält er Nummer und Farbe und steht als „getrennt“ da, bis `lobby_grace_s` (900 s) abläuft oder der Spielleiter ihn entfernt. Kommt er im laufenden Spiel zurück, übernimmt er seinen Platz wieder von der KI.
- **Rückfrage ohne Token:** Kommt ein Handy ohne gültiges Token und gibt es genau einen getrennten Spieler, der zuletzt von derselben IP kam, zeigt die Startseite „Weiter als Kai“ (`/api/table` → `resume`). Die IP ist nur Hinweis, nie automatische Zuordnung: Bei mehreren Kandidaten gibt es keine Rückfrage.
- Das Log schreibt je Verbindung Name, pid, IP und Gerät/Browser (grob aus dem User-Agent) beim Anmelden und beim Trennen mit Grund.
- **Zuschauer (E10):** Sind alle Plätze belegt (oder läuft gerade ein Spiel), wird ein neues Handy Zuschauer (`role: "spectator"`).
  - Zuschauer stehen in einer **Warteschlange** in Beitrittsreihenfolge. Wird in der Lobby ein Platz frei, rückt der Erste automatisch nach (`welcome` mit neuer Rolle).
  - Während eines Spiels erhalten Zuschauer `game.spectate` (aus `spectator_view()`) und zeigen eine Spielstand-Ansicht der Shell. Eingaben von Zuschauern verwirft der Server.
  - Zuschauer können sich nicht als Host melden. Sie können aber Name und Wunschfarbe schon vorab setzen. Obergrenze: 8 Zuschauer (konfigurierbar), danach `error {code: "full"}`.
  - KI-Plätze zählen als frei: Kommt ein Mensch in die Lobby, ersetzt er eine KI.
- Heartbeat: Der Client sendet alle 2 s `ping {c: clientTime}`, der Server antwortet mit `pong {c, s}`. Damit lässt sich die RTT messen und anzeigen. Ohne Nachricht für 6 s gilt der Client als getrennt.
- Kontinuierliche Eingaben werden bei Verbindungsverlust **auf neutral gesetzt** (Schläger bleibt stehen).

### 5.3 Client → Server

| `t` | `d` | Wann |
|---|---|---|
| `hello` | `{proto, token?, name?, color?, resume?}` | erste Nachricht. `resume` = pid aus `/api/table` („Weiter als Kai“), gilt nur ohne gültiges Token und nur von derselben Adresse |
| `ping` | `{c}` | alle 2 s |
| `lobby.set_name` | `{name}` | |
| `lobby.set_color` | `{color: "#rrggbb"}` | Server prüft, ob die Farbe frei ist |
| `lobby.set_number` | `{number}` | auf eine freie Spielernummer wechseln (eine KI wird dabei ersetzt) |
| `lobby.swap` | `{number}` | mit dem Menschen auf dieser Nummer tauschen: Spielleiter sofort, sonst bekommt der andere `swap.ask` (2026-11-15) |
| `lobby.swap_answer` | `{pid, accept}` | Antwort auf `swap.ask`; gilt nicht mehr, wenn sich eine der beiden Nummern inzwischen geändert hat |
| `lobby.select_game` | `{game, settings?}` | nur Host |
| `lobby.set_ai` | `{number, enabled, difficulty}` | nur Spielleiter |
| `lobby.set_host` | `{pid}` | nur Host, überträgt die Host-Rolle |
| `lobby.start` | `{}` | nur Host |
| `in` | spielspezifisch, z. B. `{axis: -1\|0\|1}` | **Eingaben**. Kontinuierliche Steuerung sendet den *Zustand* bei Änderung (+ alle 500 ms zur Auffrischung), keine Deltas |
| `game.pause` / `game.quit` | `{}` | Host/Admin; im Turnier bricht `game.quit` das ganze Turnier ab |
| `seat.pick` | `{seat}` | Platzwahl: auf eine freie Seite wechseln (oder mit einer KI tauschen), 6.7 |
| `seat.confirm` | `{}` | Platzwahl: „Ich stehe hier“ |
| `seat.cancel` | `{}` | Platzwahl abbrechen, zurück zur Spielauswahl (Spielleiter) |
| `tour.ready` | `{}` | Turnier: „ich stehe an meinem Platz“ – nur die beiden Spieler der nächsten Partie (6.6) |
| `admin.auth` | `{pin}` | |
| `admin.<aktion>` | je nach Aktion | z. B. `admin.kick {pid}`, `admin.brightness {value}`, `admin.wifi_menu {}` |

### 5.4 Server → Client

| `t` | `d` | Bemerkung |
|---|---|---|
| `welcome` | `{pid, token, role: "player"\|"spectator", color, number, host: bool, name, queue_pos, app_state, proto}` | erneut bei Rollenwechsel (Nachrücken, Host) |
| `pong` | `{c, s}` | |
| `lobby.state` | `{players:[{pid,name,color,number,connected,ai,difficulty}], queue:[{pid,name}], game, settings, games:[manifest-light], host, numbers, playing, tournament, seating}` | bei jeder Änderung vollständig (klein, einfach); `tournament` = Turnierstand oder `null` (6.6) |
| `game.spectate` | spielspezifisch (`spectator_view`) | nur an Zuschauer, gedrosselt (≤ 5 Hz) |
| `game.load` | `{game, controller_url, seat, number, players:[…]}` | Shell lädt das Controller-Modul per dynamischem Import |
| `game.countdown` | `{seconds}` | |
| `game.view` | spielspezifisch (`player_view`) | gedrosselt (≤ 10 Hz), nur bei Änderung |
| `game.event` | `{name, data}` | einmalige Events aus `ctx.send`/`ctx.broadcast` |
| `fx` | `{sound?: "name", vibrate?: [ms,…]}` | Sound/Vibration auf dem Handy |
| `game.paused` | `{paused: bool}` | Pause durch Host oder getrennten Spieler |
| `game.over` | `{result}` | `result: null` = abgebrochen; danach wieder `lobby.state` |
| `tour.over` | `{result, tournament}` | Turnier beendet: Endergebnis (`ranking` = Tabelle) und letzter Stand |
| `notice` | `{text, level}` | Toasts, z. B. „Anna hat die Verbindung verloren“ |
| `swap.ask` | `{pid, name, color, number, yours}` | jemand möchte die Nummer tauschen; das Handy zeigt eine Karte mit Ja/Nein (kein `confirm()`, das würde die Pings anhalten) |
| `error` | `{code, msg, re?}` | |

### 5.5 Client-Shell und Controller-Modul

Die Shell (`static/index.html` + `sdk/gametable.js`) besitzt **die eine** WebSocket-Verbindung. Ein Spiel-Controller ist ein ES-Modul:

```js
// games/pong/controller/index.js
export function mount(root, pb) {
  // pb.me → {pid, color, seat, name}
  // pb.send(data)                → schickt {"t":"in","d":data}
  // pb.on("view", fn) / pb.on("event", fn)
  // pb.sound.play("hit") / pb.vibrate([30])   (Feature-Erkennung, iOS ohne Vibration)
  // pb.layout.lockPortrait() / pb.wakeLock()  (Best Effort, siehe Risiken)
}
export function unmount() {}
```

So bleiben Reconnect, Ping, Admin und Lobby einheitlich, obwohl jedes Spiel eine eigene UI hat. Der Simulator nutzt dieselbe Shell und kann dazu Tastatur-Spieler simulieren.

### 5.6 Simulator (`/sim/ws`)

- Der Simulator läuft im core auf dem Pi und wird im Browser des PCs geöffnet (`http://gametable.local:8000/sim`).
- Server → Sim: binär `0x01 | W | H | rgb… | 4 × rgb` (Matrix, danach Spielerfelder von links nach rechts), `0x02 | 32 Bytes` (Status), JSON `{"t":"sim.sound", "url", "volume"}`, `{"t":"sim.net", state}` (Fake-netd).
- Sim → Server: `{"t":"sim.net_event", "event":"wifi_lost"}` usw. zum Durchspielen der Netzwerkzustände ohne echten WLAN-Wechsel, außerdem `{"t":"sim.player", …}` für Tastatur-Spieler.

---

## 6. Nebenläufigkeitsmodell

### 6.1 Überblick

```mermaid
flowchart TB
    subgraph P1["Prozess gametable-core"]
        subgraph EL["Haupt-Thread: asyncio Event-Loop (uvicorn)"]
            WS["WS-Handler<br/>(1 Task pro Client, empfängt)"]
            TX["Sender-Tasks<br/>(1 pro Client, Puffer mit Verwerfen)"]
            GR["GameRunner-Task<br/>30 Hz"]
            NC["NetdClient-Task"]
            ST["Lobby/Session/Admin<br/>(Callbacks)"]
        end
        T1["Thread: MatrixOutput<br/>Mailbox, 1 Platz → SPI0"]
        T2["Thread: StatusService<br/>Queue → Render 20 Hz → SPI1"]
        T3["Thread: AudioService<br/>Queue → ALSA"]
    end
    subgraph P2["Prozess gametable-netd (root)"]
        NL["asyncio Loop<br/>Zustandsautomat + nmcli-Subprozesse"]
    end

    WS -- "InputQueue (deque, ohne await)" --> GR
    GR -- "show(frame)" --> T1
    GR -- "set_game()/notify()" --> T2
    GR -- "play()" --> T3
    GR -- "view/fx in Puffer" --> TX
    NC <-- "Unix-Socket" --> NL
    NC -- "Netzwerkzustand" --> ST
    ST -- "set_idle(IP)" --> T2
    T1 -. "call_soon_threadsafe (nur Sim)" .-> TX
```

### 6.2 Regeln

1. **Ein Event-Loop-Thread** für alles, was Zustand verändert (Sessions, Lobby, Spiel). Dadurch braucht der Spielzustand keine Locks.
2. **Geräte-I/O nur in eigenen Threads.** SPI-`ioctl` gibt die GIL frei. Die Kommunikation läuft in Richtung Thread über `queue.SimpleQueue` oder die Mailbox mit einem Platz, nie über Locks, die der Loop halten müsste. Zurück in den Loop nur über `loop.call_soon_threadsafe`.
3. **Der Game-Loop wartet auf nichts außer seinem Taktschlaf.** `show()`, `set_game()`, `play()`, `ctx.send()` legen nur ab und kehren sofort zurück.
4. **Langsame Clients bremsen niemanden.** Jeder Client hat einen eigenen Sender-Task mit begrenztem Puffer. `game.view` und `lobby.state` überschreiben ihren Vorgänger (die neueste Nachricht gewinnt), Events werden bis zu einer Grenze gepuffert. Ist der Puffer voll, wird die Verbindung getrennt und der Client verbindet sich neu.
5. **Prozessgrenze zu netd.** Ein Absturz oder Hänger in nmcli betrifft den Spielbetrieb nicht, netd darf sich langsam verhalten.
6. **Keine blockierenden Aufrufe im Loop.** Dateizugriffe beim Start sind erlaubt, zur Laufzeit gehen sie über `asyncio.to_thread`. `subprocess` nur in netd.

### 6.3 GameRunner (Skizze)

```python
async def run(self) -> None:
    period = 1 / self.game.manifest.tick_hz
    next_t = time.monotonic()
    while self.active:
        next_t += period
        for pid, data in self.inputs.drain():          # Eingaben seit dem letzten Tick
            self.game.on_input(pid, data)
        for ai in self.ais: ...                         # KI erzeugt Eingaben
        if not self.paused:
            self.game.update(period)
        canvas.clear(); self.game.render(canvas)
        self.matrix.show(canvas.freeze())
        self._publish_views_if_changed()                # gedrosselt
        self._flush_ctx_buffers()                       # fx, events, sounds
        if (r := self.game.result()) is not None: ...
        delay = next_t - time.monotonic()
        if delay < -5 * period:                         # stark im Rückstand → neu synchronisieren statt aufholen
            self.stats.overruns += 1; next_t = time.monotonic()
        await asyncio.sleep(max(0.0, delay))
```

Weitere Maßnahmen: `gc.freeze()` nach dem Start und ein Tick-Zeit-Histogramm in `/admin/stats`. `uvloop` ist optional.

**Countdown auf der Matrix (2026-11-08, `display/countdown.py`):** Jeder Spieler bekommt seine eigene Zahl in seiner Farbe, an seiner Tischkante und zu ihm gedreht, leicht nach links aus seiner Sicht versetzt (so überlappen sich auch vier Zahlen nicht). Wer das Spiel nicht kennt, sieht sofort, wo er stehen muss. Der Rand leuchtet an jeder Seite in der Farbe des Spielers dort, freie Seiten weiß, und verschwindet im Lauf jeder Sekunde im Uhrzeigersinn (Bildrate im Countdown 30 FPS). Danach blitzt der Rand 0,2 s weiß als Startsignal. Spiele ohne Plätze (`seat_mode = "none"`) zeigen eine weiße Zahl zur Seite `facing` des Manifests: Turmbau zur Westseite, Reaktion nach Süden.

### 6.4 Latenzbudget (Ziel < 50 ms vom Fingertipp bis zur LED)

| Abschnitt | typisch | ungünstig |
|---|---|---|
| Touch-Event → `ws.send` (Browser) | 5 ms | 16 ms |
| WLAN Handy → Pi (Power-Save am Pi **aus**) | 3–8 ms | 30 ms+ |
| Warten auf den nächsten Tick (30 Hz) | ⌀ 17 ms | 33 ms |
| update + render | 1 ms | 5 ms |
| Mailbox → SPI-Ausgabe (154 LEDs ≈ 5 ms) | 5 ms | 10 ms |
| **Summe** | **≈ 30–35 ms** | **> 50 ms** |

Gegenmaßnahmen, falls nötig: `iw wlan0 set power_save off` (Pflicht), `TCP_NODELAY` (uvicorn/websockets setzt es) und notfalls 60 Hz Tick mit 30 Hz Rendering. Gemessen wird mit der Seite **`/latency`** (WebSocket-Echo, RTT) und `input_to_led_ms` in `/api/stats` (Server: Eingabe angekommen → LED geschrieben). **Messung 2026-10-28 auf der echten Matrix:** Server → LED Median 23 ms, 95 % 38 ms (Tick-Wartezeit ⌀ 17 ms + SPI 6 ms) → geschätzt ≈ 38 ms vom Fingertipp bis zur LED. Ziel erreicht; der Pi war dabei wegen Unterspannung gedrosselt.

### 6.5 App-Zustände (core)

```mermaid
stateDiagram-v2
    [*] --> Attract
    Attract --> Lobby: erster Spieler verbunden
    Lobby --> Attract: alle Spieler weg (Timeout)
    Lobby --> Countdown: Host startet
    Countdown --> Playing
    Playing --> Paused: Spieler weg (pause) / Host
    Paused --> Playing: Reconnect / Host
    Playing --> Results: result() ≠ None
    Playing --> Lobby: Host/Admin bricht ab
    Results --> Lobby: nach X s oder Host
```

### 6.9 Spieleabend (T11, 2026-11-11)

`core/evening.py`. Der Spielleiter wählt in der Lobby unter „Spieleabend“ mehrere Spiele aus (nur solche, die zur Spielerzahl passen und einen Gewinner haben, also ohne Pixel-Leinwand, Manifest `ranked`). Sie laufen in der Reihenfolge der Liste, jeweils mit ihren Standard-Einstellungen.

| Punkt | Entscheidung (Nutzer, 2026-11-11) |
|---|---|
| Wertung | Je Spiel **Platzpunkte 4/2/1/0** (3 Spieler 4/2/0, 2 Spieler 4/0); mehrere Sieger teilen sich die oberen Plätze (zwei Erste: je 3). Platzierung aus `GameResult.ranking`. Wer am Ende die meisten Punkte hat, gewinnt; Gleichstand = gemeinsame Sieger. |
| 2-Spieler-Spiele | Bei **4 Spielern K.-o. mit Spiel um Platz 3**: zwei **ausgeloste** Halbfinals, dann Finale der Sieger und Spiel um Platz 3 der Verlierer, 4 Partien, vollständige Rangfolge (`Tournament(mode="ko")`; Unentschieden entscheidet das Los). Bei **3 Spielern jeder gegen jeden**. Jede Partie wie im Turnier mit „Ich stehe hier“. |
| Zwischen den Spielen | Handys zeigen das Ergebnis des letzten Spiels mit den Platzpunkten, den Gesamtstand und das nächste Spiel; die Statusanzeige „Spieleabend - Anna führt mit 6 Punkten“. **Der Spielleiter startet das nächste Spiel** („Nächstes Spiel starten“), danach wie gewohnt Platzwahl, Turnier oder Countdown. |
| Ende | Nach dem letzten Spiel `evening.over` mit Endstand und Siegerklang, die Lobby ist wieder offen. Bricht der Spielleiter ein Spiel ab oder tippt „Spieleabend beenden“, endet der ganze Abend. Wer den Tisch verlässt, bekommt keine Punkte mehr; mit weniger als 2 Spielern endet der Abend. Rekorde werden im Abend nicht gespeichert. |

### 6.8 Spiele-Demo im Leerlauf (T6, 2026-10-31)

`core/demo.py`. Steht der Tisch leer, stellt er die Spiele vor.

| Punkt | Entscheidung |
|---|---|
| Start | Nach `wait_min` Minuten (Standard 15), in denen niemand angemeldet ist und nichts läuft. Sind Handys in der Lobby, gibt es keine Demo. |
| Ablauf | Alle Spiele mit KI nacheinander (Pong, LEDtris, Snake, Reaktion, Turmbau), je `duration_s` (45 s), mit der vollen Spielerzahl und KI „schwer“. Endet ein Spiel früher, geht es weiter. Dazwischen `gap_s` (60 s) die normalen Animationen. Die Pixel-Leinwand hat keine KI und damit keine Demo. |
| Anzeige | Statusanzeige: „Snake - jetzt mitspielen: gametable.local“. Matrix und Spielerfelder wie im echten Spiel. Kein Ton, keine Rekorde, keine Statistik. |
| Ende | Sobald sich jemand anmeldet, endet die Demo sofort (im nächsten Takt). |
| Admin | Karte „Spiele-Demo“: an/aus, Start nach 5–60 min, „Jetzt zeigen“ (auch bei abgeschalteter Demo einmal durch). Gespeichert in `settings_file`, Vorrang vor `[demo]` in der Konfiguration. |

### 6.7 Lobby und Platzwahl (T5, 2026-10-31)

Die Tischseite ist keine Eigenschaft eines Spielers mehr, sondern einer Partie.

| Punkt | Entscheidung (Nutzer, 2026-10-31) |
|---|---|
| Spielernummer | In der Lobby hat jeder eine **Nummer 1–4** (kleinste freie beim Beitritt, in der Lobby frei auf eine andere freie Nummer wechselbar, auch auf die einer KI). Sie bestimmt Spielerfeld und Position auf der Statusanzeige. Wer geht, gibt die Nummer frei; die anderen behalten ihre. |
| Rollen | Spiel, Einstellungen, Computergegner und Start bestimmt nur der **Spielleiter** (im Code weiter `host`), der Erste am Tisch; die Rolle lässt sich abgeben. Einen „Bereit“-Knopf gibt es nicht mehr. Wird ein Spiel ohne KI gewählt, verlassen Computer-Spieler automatisch den Tisch (mit Hinweis), und es lassen sich keine neuen hinzufügen. |
| Start | `seat_mode` im Manifest: `"none"` (Reaktion, Turmbau) startet sofort. `"choose"` (Pong, Snake, Pixel-Leinwand): Der Tisch schlägt jedem eine Seite vor, man kann auf eine freie Seite wechseln oder mit einer KI tauschen. `"fixed"` (LEDtris): Die Seiten stehen fest. Bei `choose` und `fixed` bestätigen alle Menschen **„Ich stehe hier“**, dann läuft der Countdown. Logik in `core/seating.py`, Zustand als `seating` in `lobby.state`. |
| Matrix | In der Lobby läuft die Animation voll hell weiter, nur die Spielerfelder zeigen die Spielerfarben. Abgedunkelt wird erst nach „Spiel starten“: Während der Platzwahl leuchtet jeder an seiner Kante und in seinem Spielerfeld, pulsierend bis zur Bestätigung. |
| Sonderfälle | Geht jemand während der Platzwahl, wird sein Platz frei; sind es zu wenige, geht es zurück zur Spielauswahl. Der Spielleiter kann abbrechen. Getrennte Spieler halten den Start auf, bis sie zurück sind oder die Schonfrist abläuft. Ein Turnier nutzt seinen eigenen Schritt je Partie (`tour.ready`) mit demselben Text. |

### 6.6 Turnier (jeder gegen jeden, Phase 7, 2026-10-29)

Ein Spiel für genau 2 Spieler kann im Manifest `tournament = True` setzen (zuerst LEDtris). Sitzen beim Start **3 oder 4** Spieler am Tisch, startet der Host statt einer Partie ein Turnier. Logik in `core/tournament.py` (ohne Netzwerk), Ablauf im `PlayerHub`.

| Punkt | Entscheidung (Nutzer, 2026-10-29) |
|---|---|
| Format | **Jeder gegen jeden**: 3 Spieler = 3 Partien, 4 Spieler = 6 Partien. Spielplan nach dem Kreisverfahren, Seiten ausgeglichen; niemand spielt dreimal hintereinander (zweimal ist bei 4 Spielern nicht ganz vermeidbar). |
| Plätze | Jede Partie spielt auf den Seiten des Manifests für 2 Spieler (LEDtris: W und E). Die Lobby-Plätze bleiben, für die Partie bekommen die Spieler eigene Plätze (`PlayerSlot.seat`) – Spielerfelder und Statusanzeige folgen den Partie-Plätzen. |
| Zwischen den Partien | Die **beiden Spieler der nächsten Partie tippen „Ich stehe hier“** (`tour.ready`), sobald sie an ihrer Seite stehen; erst dann startet der Countdown. Die Matrix zeigt die beiden an ihren Kanten und Spielerfeldern, pulsierend bis „bereit“. Statusanzeige: „Anna (W) gegen Ben (E) - bitte bereit“. KI-Spieler (falls das Spiel KI kann) sind sofort bereit. |
| Wertung | Zuerst Siege, bei Gleichstand die Summe der Punkte aus allen Partien (`GameResult.scores`). Unentschieden zählt nicht als Sieg. |
| Wer gerade nicht spielt | sieht auf dem Handy die **Turnieransicht**: laufende Partie mit Live-Punkten und Restzeit (aus `game.spectate`), Tabelle, Spielplan mit Ergebnissen und „Du bist in Partie X wieder dran“. Auch Zuschauer aus der Warteschlange sehen sie. |
| Aufgabe | Wer den Tisch verlässt (oder dessen Schonfrist abläuft), verliert alle noch nicht begonnenen Partien kampflos (0 Punkte); eine laufende Partie entscheidet das Spiel (`on_player_left`). Bleibt nur ein Spieler, endet das Turnier. |
| Abbruch | Host („Turnier abbrechen“ bzw. `game.quit`) oder Admin („Laufendes Spiel abbrechen“) beenden das ganze Turnier. |
| Ende | `tour.over` an alle: Endstand mit Tabelle, Siegerklang, Lauftext auf der Statusanzeige; die Lobby ist danach wieder offen. Rekorde (`highscore`) werden im Turnier nicht gespeichert. |

---

## 7. Netzwerkmodus (netd)

### 7.1 Zustandsdiagramm

```mermaid
stateDiagram-v2
    [*] --> ConnectingKnown: Boot

    ConnectingKnown --> Online: Verbindung + IP innerhalb 30 s
    ConnectingKnown --> Scanning: Timeout / kein bekanntes Netz

    Scanning --> HotspotSetup: Scan gespeichert,\nHotspot gestartet

    state "Hotspot" as HS {
        HotspotSetup --> HotspotOffline: "Offline spielen"
        HotspotOffline --> HotspotSetup: Admin: "WLAN einrichten"
    }

    HotspotSetup --> ConnectingNew: "Mit WLAN verbinden"\n(SSID + Passwort)
    ConnectingNew --> Online: Erfolg → Profil gespeichert
    ConnectingNew --> HotspotSetup: Fehler/Timeout → Hotspot neu,\nFehler im Portal anzeigen

    HotspotSetup --> Scanning: "Neu scannen"\n(Hotspot kurz unterbrochen)

    Online --> ConnectingKnown: Verbindung > 20 s verloren
    Online --> Scanning: Admin: "WLAN wechseln"
```

### 7.2 Verhalten pro Zustand

| Zustand | WLAN-Schnittstelle | DNS | HTTP-Connectivity-Checks (Android/iOS/Win/Firefox) | Statusanzeige |
|---|---|---|---|---|
| ConnectingKnown | Station, NM-Autoconnect | normal | – | „WLAN…“ |
| Scanning | Station, `nmcli dev wifi rescan` | – | – | „Suche Netze…“ |
| **HotspotSetup** | AP `GameTable` (**offen**, feste SSID passend zum gedruckten QR-Code), 10.42.0.1 | Wildcard → 10.42.0.1 | **302 → `http://10.42.0.1/portal`**, OS öffnet das Portal | Lauftext „WLAN GameTable · Setup“ |
| **HotspotOffline** | AP | Wildcard → 10.42.0.1 | **Erfolgsantwort** (`204`, Apple `Success`-HTML, `Microsoft Connect Test`, …), Handy bleibt verbunden | „Offline · gametable.local“ |
| ConnectingNew | Station, neues Profil | – | – (Handys verlieren den AP) | „Verbinde mit <SSID>…“ |
| **Online** | Station | Router | normal (Internet vorhanden) | Lauftext „gametable.local · 192.168.x.y“ |

Umsetzungsdetails:

- **Kein automatischer Rückversuch im Offline-Modus (E5).** Ein bekanntes WLAN wird nur nach einem Neustart versucht oder wenn im Hotspot ein WLAN eingerichtet wird (ConnectingNew). Ein laufendes Spiel wird also nie durch einen WLAN-Versuch unterbrochen.
- netd verwaltet **nur `wlan0`**. Ethernet (`eth0`) bleibt unangetastet. Dadurch bleibt eine SSH-Verbindung über Kabel auch im Hotspot-Modus bestehen, siehe 8.1.
- **Hotspot** über `nmcli` mit einem festen Verbindungsprofil `gametable-ap` (`802-11-wireless.mode ap`, `ipv4.method shared`). NetworkManager startet dabei selbst dnsmasq. Die DNS-Wildcard kommt über `/etc/NetworkManager/dnsmasq-shared.d/gametable.conf` (`address=/#/10.42.0.1`).
- **Captive-Logik lebt im core** (`web/captive.py`): Routen nach `Host`-Header und Pfad (`/generate_204`, `/gen_204`, `/hotspot-detect.html`, `/library/test/success.html`, `/connecttest.txt`, `/ncsi.txt`, `/canonical.html`, `/success.txt`). Das Verhalten hängt am Netzwerkzustand, den der core von netd abonniert.
- **Scan vor dem Hotspot:** Der Pi 3B hat nur ein Funkmodul. Im AP-Modus ist Scannen unzuverlässig, deshalb wird das Scan-Ergebnis vorher gespeichert. „Neu scannen“ unterbricht den Hotspot für einige Sekunden, das Portal zeigt das vorher an.
- **Wechsel ins WLAN:** Das Handy verliert den AP zwangsläufig und kann das Ergebnis im Portal nicht sehen. Das Portal zeigt deshalb vorab: *„Falls die GameTable nicht zurückkommt, ist sie verbunden. Die neue Adresse steht auf der Anzeige.“* Bei Fehlschlag wird das neue Profil gelöscht, der Hotspot startet neu und das Portal zeigt den Fehler.
- **Zugangsdaten** verwaltet ausschließlich NetworkManager (`/etc/NetworkManager/system-connections`), GameTable speichert keine Passwörter.
- **mDNS:** Avahi veröffentlicht `gametable.local` im WLAN. Im Hotspot beantwortet dnsmasq jeden Namen, damit funktioniert `gametable.local` dort auch auf Android.
- **netd-Protokoll** (JSON-Lines über `/run/gametable/netd.sock`, Gruppe `gametable`, Modus 0660):
  - Befehle: `get_state`, `get_scan`, `rescan`, `connect {ssid, psk}`, `go_offline`, `go_setup`, `forget {ssid}`
  - Events: `state {mode, ssid?, ip?, error?, ap_ssid?}`
  - Eingaben werden validiert (SSID ≤ 32 Bytes, PSK 8–63 Zeichen) und als Argumentliste an nmcli übergeben, nie über eine Shell.

### 7.3 Admin-Schutz

- **Host** = erster Spieler in der Lobby (übertragbar). Darf das Spiel wählen und starten, KI-Plätze setzen und pausieren.
- **Admin** = wer die **PIN** kennt. Sie ist 4-stellig, wird bei Bedarf **60 s auf der Statusanzeige** eingeblendet (Nachweis, dass man vor dem Gerät steht) oder optional fest in der Konfiguration hinterlegt. Admin darf: WLAN-Menü, Kick, Abbruch, Helligkeit, Neustart, Herunterfahren.
- **Im HotspotSetup ist das Portal ohne PIN erreichbar**, sonst kommt man nach einem Umzug nie wieder ins WLAN. Im Online-Modus gibt es WLAN-Änderungen nur mit PIN.
- Weil der Hotspot offen ist, gelangt jeder in Funkreichweite in die Lobby. Das ist für ein Partyspiel gewollt. Admin-Aktionen schützt weiterhin die PIN. Im **Offline-Modus** gibt es das WLAN-Menü ebenfalls nur mit PIN.

### 7.5 QR-Karte zum Ausdrucken (2026-11-08)

`/print` (`web/printcard.py`), verlinkt auf der Admin-Seite unter „WLAN“. Zwei gleiche Karten auf A4, schwarz auf weiß. Code 1 verbindet mit dem offenen Hotspot (`WIFI:T:nopass;S:<ap_ssid>;;`, nur nötig, wenn der Tisch kein Heim-WLAN hat), Code 2 öffnet `http://<hostname>.local`. Das Passwort des Heim-WLANs steht bewusst nicht auf der Karte. Die Codes erzeugt `segno` auf dem Pi, die Seite geht also auch im Hotspot ohne Internet.

### 7.4 systemd

**Start ohne Warten auf das WLAN (2026-10-31):** `gametable-core` hängt nicht mehr an `network-online.target`. Die Animation läuft, sobald der Dienst steht, gemessen wurden vorher 36,6 s nur bis zum Start des Dienstes. Ohne netd prüft der core alle 2 s seine eigene Adresse: Ohne Adresse gilt der Zustand `connecting_known` und die Statusanzeige zeigt „WLAN …“, mit Adresse `online` und „gametable.local · IP“; das gilt auch, wenn das WLAN später wegfällt. Die Dienstdatei wird nur von `install.sh` kopiert, nicht von `release.sh`.

- `gametable-netd.service` (Phase 5): `User=root`, `After=NetworkManager.service`, `Restart=always`, `RuntimeDirectory=gametable`.
- `gametable-core.service` (`deploy/systemd/`, Phase 4): `User=gametable`, `SupplementaryGroups=spi gpio audio`, `AmbientCapabilities=CAP_NET_BIND_SERVICE` (Port 80 ohne root), `Restart=always`, `RestartSec=2`, `KillSignal=SIGINT` (sauberes Beenden schaltet Matrix und Statusanzeige aus), `ProtectSystem=full`, `ProtectHome=yes`. Konfiguration über `GAMETABLE_CONFIG=/etc/gametable/config.toml`. Keine harte Abhängigkeit von netd (`Wants=`, nicht `Requires=`).
- **Einrichtung:** `sudo deploy/install.sh` einmalig (Pakete, Benutzer, `/etc/gametable/config.toml` aus `config/pi.toml`, fehlende Boot-Einstellungen mit Sicherungskopie ergänzen, WLAN-Stromsparen aus über `/etc/NetworkManager/conf.d/`, Dienst aktivieren). Danach jede neue Version mit `sudo deploy/release.sh` (rsync nach `/opt/gametable/app`, `pip install` in `/opt/gametable/venv`, Neustart). `tools/dev.sh` stoppt den Dienst für die Entwicklung und startet ihn nach Strg+C wieder.
- Logging über journald (`journalctl -u gametable-core -f`).

---

### 7.6 Bewertungsbogen für Testabende (2026-11-11)

Für den Beta-Testabend füllen die Gäste einen Bogen am eigenen Handy aus: Knopf „Tisch bewerten – Beta-Test“ in der Lobby (öffnet einen neuen Tab, das Spiel bleibt verbunden) oder direkt `/bewerten`.

| Punkt | Entscheidung (Nutzer, 2026-11-11) |
|---|---|
| Einstieg | Knopf in der Lobby |
| Ändern | Ein Bogen je Handy: zufällige ID im localStorage, später geöffnet zeigt die Seite die bisherigen Antworten, jedes Speichern überschreibt. Gespeichert wird automatisch (0,8 s nach der letzten Eingabe); ohne Verbindung bleibt eine Kopie auf dem Handy und wird beim nächsten Öffnen nachgeschickt. |
| Auswertung | Admin-Seite: Durchschnitt je Skalenfrage und Spiel, Verteilung der Auswahlfragen, alle Freitexte mit Namen, Fehlermeldungen nach Uhrzeit. CSV für Excel (Semikolon, UTF-8 mit BOM). „Alle Bewertungen löschen“ vor dem nächsten Abend. |

Die Fragen stehen als Daten in `core/feedback.py` (Seite, Auswertung und CSV bauen sich daraus); die Spieleliste kommt aus der Registry. Antworten werden gegen die Fragen geprüft (Skalen 1–5, Note 1–6, Texte höchstens 1000 Zeichen, höchstens 12 Fehlermeldungen je Bogen, 300 Bögen). Datei `feedback.json` neben `settings_file`.

## 8. Umsetzungsphasen

### 8.1 Entwicklungsablauf (VS Code Remote-SSH, Entscheidung E9)

Der Code liegt auf dem Pi, VS Code auf dem Windows-PC verbindet sich per Remote-SSH. Daraus folgt:

- **Arbeitskopie** in `~/gametable` (Git-Repo). **Produktivinstallation** in `/opt/gametable`, eingerichtet per `deploy/release.sh`. So stört das Editieren den laufenden Dienst nicht.
- **Entwickeln:** `tools/dev.sh` stoppt `gametable-core` (SPI-Geräte können nur von einem Prozess belegt werden) und startet die Arbeitskopie im Vordergrund mit `dev.toml` und Auto-Reload auf Port 8000. Der Simulator wird im Browser des PCs geöffnet. Mit `backends = ["ws281x", "sim"]` sieht man Hardware und Simulator gleichzeitig.
- **netd testen:** Wenn der Pi in den Hotspot wechselt, verliert der PC die SSH-Verbindung über WLAN. Deshalb **den Pi während der Netzwerk-Entwicklung per LAN-Kabel anbinden** (netd verwaltet nur `wlan0`). Für alle anderen Phasen läuft netd im Fake-Modus.
- **Sicherung:** Der Code liegt nur auf der SD-Karte, deshalb regelmäßig in ein Remote-Repo (z. B. GitHub, privat) pushen.
- **Ressourcen:** Der VS-Code-Server mit Pylance braucht auf dem Pi 3B (1 GB RAM) spürbar Speicher. Swap auf 1 GB erhöhen, nur die nötigen Extensions auf dem Remote-Host aktivieren, Tests mit `pytest` im Terminal ausführen.

### 8.2 Phasen

Jede Phase endet mit einem lauffähigen, sichtbaren Ergebnis. Alles läuft auf dem Pi. Die Phasen 0–3 kommen ohne LED-Hardware aus (Simulator im Browser).

| Phase | Inhalt | Ergebnis / Abnahme |
|---|---|---|
| **0 – Gerüst & Simulator** | `pyproject`, venv, Konfiguration, FastAPI-Lifespan, `Canvas`, `MatrixOutput` + Sim-Backend, `StatusService` + Sim-Backend, `/sim`-Seite, Attract-Animation, `tools/dev.sh` | `tools/dev.sh` startet. Im PC-Browser zeigt `/sim` eine Animation auf der 14×11-Matrix und einen Lauftext auf dem Status |
| **0b – Hardware-Spike** (parallel, kurz) | `tools/led_test.py` und `tools/status_test.py`: SPI-Konfiguration, Pixel-Mapping, Orientierung der Statusanzeige, Strom bei 50 % messen | Testbild korrekt, Mapping und Orientierung in die Konfiguration eingetragen. **Räumt die Hardware-Risiken früh aus** |
| **1 – Sessions & Lobby** | `/ws`, Protokoll, Token-Reconnect, Client-Shell, Lobby-UI (Name, Farbe, Sitz, Bereit), Host-Rolle, Zuschauer-Rolle mit Warteschlange, Statusanzeige zeigt Beitritte | 4 Browser-Tabs/Handys treten bei, Reload bleibt derselbe Spieler, Statusanzeige meldet „Anna +“ |
| **2 – Spiel-Framework + Pong 2P** | `games/api.py`, Registry, GameRunner, Spielfeld-Ausschnitt, Controller-Laden in der Shell, `seats.py`, Pong für 2 Spieler (N/S), KI, Tastatur-Spieler im Sim | Pong gegen KI im Browser spielbar, Tests der Spiellogik per Seed |
| **3 – Pong 4P komplett** | 4 Seiten auf 11×11, Eckblöcke, Leben + HUD-Spalten, ausgeschiedene Seite wird Wand, Disconnect-Verhalten, Sound-Events (pygame.mixer + Handy), Vibration, Ergebnis-Screen | Partie mit 2 Menschen + 2 KI |
| **4 – Echte Hardware & Autostart** | ws281x- und max7219-Backends, Audio-Backend, `install.sh`, `release.sh`, systemd-Units, Latenzmessung, Power-Save aus | Autostart nach Netzstecker, Pong auf der echten Matrix, gemessene Latenz < 50 ms |
| **5 – Netzwerk** (Pi per LAN-Kabel) | netd mit Fake-Backend (über Sim steuerbar) → nmcli-Backend, offenes Hotspot-Profil, dnsmasq-Wildcard, Captive-Portal, Offline-Modus, IP auf der Statusanzeige, Avahi | Alle Übergänge aus 7.1 mit Android **und** iPhone durchgespielt, gedruckter QR-Code getestet |
| **6 – Admin & Robustheit** | PIN-Flow, Admin-Seite, Kick, Helligkeit, Herunterfahren, Watchdog, Tick-Statistik, Lasttest (4 Handys, schlechtes WLAN) | Langzeittest 2 h ohne Neustart |
| **7+ – Weitere Spiele** | **Startseite mit expliziter Anmeldung** (5.2) → **Reaktion** (siehe 3.1d) und Simon Says (einfach, testen das Framework) → **Snake** (Tron-artig mit Futter, siehe 3.1c) → **LEDtris** (1–2 Spieler, siehe 3.1b) → **Pixel-Leinwand** (siehe 3.1e) → **Turmbau** (siehe 3.1f) | je Spiel ein Modul + Controller |

### 8.3 Umsetzungsstand

**Phase 0 – erledigt (2026-10-28).** `tools/dev.sh` startet den core mit `config/dev.toml` und Auto-Reload. `/sim` zeigt die Attract-Animation auf der 14×11-Matrix (30 FPS) und den Lauftext „<hostname>.local · IP“ auf der Statusanzeige (20 Hz). 23 Tests (`.venv/bin/pytest`). Last auf dem Pi 3B: ≈ 15 % eines Kerns, Attract-Frame ≈ 3,3 ms.

Umgesetzte Details und Abweichungen vom Entwurf:

- **Simulator bekommt den unveränderten Frame.** `MatrixBackend.physical = False` beim Sim-Backend: Helligkeit, Gamma und Strombegrenzung gelten nur für echte LEDs, sonst wäre der Simulator bei 30 % Helligkeit kaum zu erkennen.
- **Statusanzeige ohne PIL** (siehe 4.2).
- **Attract-Animation** ist eine einfache Klasse mit `update()`/`render()`, getaktet von einer Schleife in `app.py` (siehe Phase 2).
- **`/`** leitet bis zur Client-Shell (Phase 1) auf `/sim` um. **`/api/stats`** liefert die Statistik von `MatrixOutput` (später unter `/admin/stats`).
- `Canvas` hat Pixel, Rechteck, Linie und `sub()`. Mini-Font und Rotation für Text folgen in Phase 2.
- Konfiguration: unbekannte Schlüssel sind ein Fehler (Tippfehler fallen sofort auf). Neu sind `matrix.brightness`, `matrix.gamma`, `status.contrast` und `status.fps`.
- **Hostname (entschieden 2026-10-28):** Der Pi heißt `gametable`. Alle Adressen im Entwurf lauten `gametable.local`.

**Phase 1 – erledigt (2026-10-28).** `/` liefert die Client-Shell (`index.html`, `app.js`, `sdk/gametable.js`, `lobby/lobby.js`), `/ws` das Spieler-Protokoll. 46 Tests, dazu ein Ende-zu-Ende-Lauf gegen den echten Server (5 Clients, Reload, Schonfrist, Nachrücken, Host-Übergabe).

- **Lobby-Logik** (`core/lobby.py`) ist rein und synchron, die Zeit wird übergeben. `web/ws_player.py` (PlayerHub) verbindet sie mit den WebSockets und verteilt nach jeder Aktion Ereignisse und `lobby.state`.
- **Sitzvergabe** in der Reihenfolge S, N, W, E: Die ersten beiden sitzen sich an den langen Seiten gegenüber (passt zu Pong 2P). Ein Platzwechsel setzt „bereit“ zurück.
- **Farben** nur aus einer festen Palette mit 8 Farben, die auf den LEDs gut unterscheidbar sind. `lobby.state` enthält dafür `colors` und `seats`.
- **Matrix in der Lobby:** Attract gedimmt im Hintergrund, jeder besetzte Platz als Balken in Spielerfarbe an seiner Kante. Bereit = leuchtet, nicht bereit = pulsiert, getrennt = blinkt, KI = gedimmt.
- **Statusanzeige** meldet Beitritte und Abgänge 3 s lang („ANNA +“, „ANNA -“).
- `lobby.start` prüft nur Host und Spielauswahl; ohne Spiele (Phase 2) antwortet der Server mit `error {code: "no_game"}`. Nachrichten vom Typ `in` werden bis Phase 2 ignoriert.
- Noch nicht im Browser getestet: Auf dem Pi gibt es keinen Browser. Das JavaScript ist nur per V8-Syntaxprüfung geprüft.

**Phase 2 – erledigt (2026-10-28).** Pong für 2 Spieler (N/S) gegen Mensch oder KI, spielbar im Browser und auf dem Handy. 61 Tests, darunter KI-gegen-KI-Partien per Seed (gleicher Seed → gleiche Partie). Ende-zu-Ende gegen den echten Server: Partie Mensch gegen KI bis `game.over`, Matrix 30 FPS im Spiel, Server ≈ 23 % eines Kerns, ≈ 0,9 ms pro Tick.

- **Spielstart** (`lobby.start`, nur Host) prüft: Spiel gewählt, Spielerzahl (KI zählt mit) passt zu `min/max_players`, die besetzten Plätze entsprechen genau `manifest.seats[n]` (Pong 2P: N und S), alle Menschen verbunden und alle außer dem Host „bereit“. Sonst `error` mit verständlicher Meldung (`players`, `seats`, `offline`, `not_ready`).
- **Ablauf im GameRunner:** Countdown 3 s (Zahl auf der Matrix und der Statusanzeige, `game.countdown`), Spiel, Ergebnis 5 s (Rahmen in Siegerfarbe blinkt, Lauftext „Anna gewinnt“), danach `lobby.end_game()`: Lobby offen, „bereit“ zurückgesetzt, Zuschauer rücken nach. Während des Spiels zeichnet nur der Runner auf die Matrix.
- **Verbindungsabbruch:** `on_disconnect = "ai"` (Pong): Die KI übernimmt sofort und gibt beim Reconnect zurück (`game.load` erneut, Controller bleibt montiert). `"pause"`/`"freeze"`: Pause, bis der Spieler zurück ist; läuft die Schonfrist ab, übernimmt die KI dauerhaft.
- **Host-Steuerung im Spiel:** `game.pause` (Umschalten) und `game.quit`. `lobby.*`-Aktionen außer `set_name` sind während eines Spiels gesperrt.
- **`lobby.state`** enthält zusätzlich `app_state` und `playing` (Spiel-ID oder `null`); `games[]` enthält pro Spiel das JSON-Schema der Einstellungen. Der Host-Bereich baut daraus Auswahllisten (Pong: Leben 1–9, Tempo langsam/normal/schnell).
- **Controller** werden nur aus dem Ordner `controller/` eines Spiels ausgeliefert (`/games/<id>/controller/…`), nie der Python-Code. Die Shell lädt sie per `import()` und übergibt `pb` (`me`, `players`, `send`, `on("view"|"event"|"countdown"|"paused"|"over")`, `sound.play`, `vibrate`, `layout.lockPortrait`, `wakeLock`).
- **Pong-Steuerung am Handy: Schieberegler.** Der Griff ist so breit wie der Schläger im Verhältnis zur Bahn (3/9). Der Controller sendet `{pos: 0…1}` (links → rechts aus Sicht des Platzes); der Schläger fährt mit derselben Höchstgeschwindigkeit wie bei Tasten (14 px/s) zum Ziel, damit Regler, Tasten und KI fair bleiben. Tasten und KI senden weiter `{axis: -1|0|1}`.
- **Tastatur statt eigenem Sim-Spieler:** Der Pong-Controller lässt sich auch mit ← → bzw. A D bedienen. Damit spielt man im Browser-Tab über die echte Lobby; ein eigener `sim.player`-Kanal ist nicht nötig.
- **Töne am Handy** sind vorerst kurze WebAudio-Pieptöne (`hit`, `wall`, `goal`); Ton am Tisch (pygame.mixer) folgt mit Phase 3.
- **Pong 2P:** Schläger 3 px, Trefferzone pixelgenau wie gezeichnet, Abprallwinkel je nach Trefferstelle (bis 55°), Tempo steigt pro Treffer um 6 %. Leben im HUD: N in Spalte 12 von oben, S in Spalte 13 von unten. Die KI sagt den Auftreffpunkt inklusive Wandreflexionen voraus; Schwierigkeit 0–1 steuert Reaktionszeit und Zielfehler (0,5 gegen 0,5 ≈ ausgeglichen).
- **Attract** bleibt eine Bildschirm-Schleife in `app.py` und wird kein Spielmodul: Sie ist nicht spielbar und soll nicht in der Spielauswahl erscheinen.

**Phase 3 – erledigt (2026-10-28).** Pong für 2–4 Spieler in jeder Mischung aus Menschen und KI, Ton am Tisch. 78 Tests. Ende-zu-Ende gegen den echten Server: 2 Menschen + 2 KI bis `game.over`, Ton über pygame auf „bcm2835 Headphones“, Server ≈ 29 % eines Kerns.

- **Manifest:** `max_players = 4`, `any_seats = True`. (heute `seat_mode`, siehe 6.7.) Der Spielstart prüft dann nur die Anzahl; die Lobby zeigt „beliebige Plätze“.
- **HUD** siehe 3.1a (seit 2026-10-29 ersetzt durch Statusanzeige + Spielerfelder); **Leben** 1–5 (vorher 1–9).
- **Ausgeschiedene Seite** wird zur Wand, gedimmt in der Spielerfarbe. Der Ball prallt dort ab.
- **Ergebnis** mit `ranking` (Platz 1 = Sieger, dann in umgekehrter Reihenfolge des Ausscheidens). Das Handy zeigt „Gewonnen!“ oder „Platz 2/3/4“.
- **KI-Namen** nach Platz („KI W“, „KI E“), damit Rangfolge und Liste eindeutig sind.
- **Audio** siehe 4.3. pygame ist ein optionales Extra (`pip install -e '.[audio]'`); fehlt es oder lässt sich das Gerät nicht öffnen, läuft alles ohne Ton am Tisch weiter.
- Noch offen aus der Phase: Lautstärke-Regelung im Admin-Bereich (Phase 6), echtes Hören am Tisch (bisher nur geprüft, dass das Gerät geöffnet wird und Klänge geladen werden).

**Phase 4 – abgenommen (2026-10-28).** Autostart nach Netzstecker und Latenz < 50 ms mit Handy über WLAN am Tisch erfolgreich getestet. 114 Tests. Auf der echten Matrix: Attract und Pong mit 30 FPS (26 FPS bei Unterspannungs-Drosselung), SPI ≈ 6–7 ms pro Frame, Server → LED Median 23 ms.

- **Eigene Treiber statt Bibliotheken:** `ws281x` (SPI0) und `max7219` (SPI1) verwenden den Code der Testprogramme; Tests vergleichen Mapping, Codierung und alle 16 Ausrichtungen Byte für Byte mit `led_test.py` und `status_test.py`.
- Ein Backend, das sich nicht öffnen lässt (z. B. SPI fehlt), wird protokolliert und übersprungen; der Rest läuft weiter (gilt für Matrix, Status und Audio).
- **Konfiguration:** `status.backend` → `status.backends` (Liste wie bei Matrix und Audio); `block_orientation` (luma) entfällt, dafür `rotate`/`mirror`/`reverse`/`flip`/`speed_hz`.
- **Latenz-Messung** unter `/latency` (siehe 6.4); Frames tragen dafür den Zeitstempel der ältesten Eingabe.
- **Autostart** über `deploy/install.sh` und `deploy/release.sh` (siehe 7.4). Die Skripte brauchen root und sind nur syntaktisch geprüft (`bash -n`, `systemd-analyze verify`), noch nicht ausgeführt.
- **Offen für die Abnahme:** `install.sh` ausführen, Autostart nach Netzstecker prüfen, Statusanzeige (Ausrichtung mit `status_test.py orient` bestimmen und in `/etc/gametable/config.toml` eintragen), Latenz mit echtem Handy über WLAN messen. Voraussetzung: Unterspannung behoben.

**Phase 5 – umgesetzt (2026-10-29), Test mit echtem Hotspot offen.** 157 Tests. Alle Übergänge aus 7.1 sind gegen ein Fake-Backend getestet; das nmcli-Backend ist nur lesend am Pi geprüft (Status, Netzliste) und mit aufgezeichneten Argumentlisten.

- **Aufbau:** `netproto.py` (Zustände, Protokoll, Eingabeprüfung), `netd/` (`statemachine.py`, `nm.py` = nmcli ohne Shell, `fake.py`, `server.py` = JSON-Lines-Socket, `__main__.py`), `netclient.py` im core (`socket` = netd-Dienst, `fake` = Zustandsautomat im core mit Fake-Backend, `off` = immer online mit eigener IP).
- **Konfiguration `[netd]`:** `mode` (Standard `off` – sicher, falls der Eintrag fehlt; `dev.toml`: `fake`, `pi.toml`: `socket`), `ap_ssid = "GameTable"`, `connect_timeout_s = 30`, `lost_timeout_s = 20`. Ist netd nicht erreichbar, gilt der Tisch als online mit eigener IP.
- **Beim Start** fasst netd eine bestehende WLAN-Verbindung nicht an; nur ohne Verbindung stößt es NetworkManager an (`nmcli device connect wlan0`).
- **Captive-Portal** (`web/captive.py`, Middleware): Setup → Connectivity-Checks und fremde Hosts per 302 auf `http://10.42.0.1/portal`; Offline → Erfolgsantworten (Android 204, Apple „Success“, Windows, Firefox), fremde Hosts → Lobby. Die Lobby funktioniert auch im Setup.
- **Portal** `/portal` mit REST-API `/api/net`, `/api/net/connect|rescan|offline|setup`: WLAN-Liste mit Signal, Passwortfeld, „Anderes WLAN eingeben“, „Neu scannen“ (Warnung: Hotspot kurz weg), „Offline spielen“, Fehleranzeige nach fehlgeschlagenem Verbinden. Link „WLAN-Einstellungen“ in der Lobby.
- **Admin-PIN** (vorgezogen aus Phase 6, `core/admin.py`): „PIN auf der Anzeige zeigen“ zeigt eine zufällige 4-stellige PIN 60 s auf der Statusanzeige; sie gilt danach 10 min. Optional feste PIN `[admin] pin`. 5 Fehlversuche → 60 s Sperre. Nötig für WLAN-Änderungen außerhalb des Einrichtungs-Hotspots (Offline → Einrichtung, Online → WLAN wechseln).
- **Statusanzeige** zeigt je Zustand den Text aus 7.2 („WLAN …“, „Suche Netze …“, „WLAN GameTable · Setup“, „Offline · gametable.local“, „Verbinde mit … …“, „gametable.local · IP“).
- **Simulator:** Feld „Netzwerk“ mit Zustand und – bei `mode = "fake"` – Knöpfen „WLAN verloren“, „WLAN wieder da“, „Bekannte WLANs vergessen“, „Neustart“, „Portal öffnen“. Fake-Passwort „falsch123“ wird abgelehnt.
- **Installation getrennt:** `sudo deploy/install-netd.sh` (DNS-Wildcard `dnsmasq-shared.d/gametable.conf`, `[netd] mode = "socket"` in `/etc/gametable/config.toml` mit Sicherungskopie, Dienst `gametable-netd`). Warnt, wenn kein LAN-Kabel steckt.
- **Test am Tisch 2026-11-08 (Pi per LAN-Kabel, Android):** `install-netd.sh` lief durch, netd übernahm die bestehende Verbindung ohne Unterbrechung. „Einrichtung starten“ → Hotspot nach 2 s; Android im Hotspot → Einrichtungsseite → „Nimmerland“ gewählt → nach 3 s wieder online. netd legt dabei ein eigenes Profil `gametable-wifi-<SSID>` an; ein vorhandenes netplan-Profil desselben Netzes bleibt daneben bestehen (stört nicht).
- **Noch offen für die Abnahme:** iPhone im Hotspot, „Offline spielen“, Start ohne bekanntes WLAN (Router aus), gedruckte QR-Karte (Druckseite seit 2026-11-08, siehe 7.5).

**Phase 6 – umgesetzt (2026-10-29), Langzeittest am Tisch offen.** 172 Tests. Lasttest 4 min lokal bestanden (Tick p95 ≤ 1,6 ms, Eingabe → LED p95 ≈ 32 ms, Speicher +1,4 MB, keine Fehler bei 7 Verbindungsabbrüchen).

- **T2 – Tisch verlassen / Spieler entfernen:** `lobby.leave` (jeder, auch Zuschauer, auch im Spiel) und `lobby.kick {pid}` (Host); Admin über `/api/admin/kick`. Der Platz wird sofort frei, das Token ungültig, Zuschauer rücken nach. Die Verbindung wird nach `bye {reason: "left"|"kicked"}` mit Code **4003** geschlossen – der Client verbindet sich nicht neu und zeigt „Wieder beitreten“. Im Spiel übernimmt die KI den Platz (`GameRunner.player_left`). In der Lobby: Knopf „Tisch verlassen“, beim Host ✕ je Spieler.
- **Admin-Seite `/admin`:** Anmeldung mit PIN → Sitzungs-Token (Header `X-Admin-Token`, 30 min). Übersicht alle 3 s: Tisch und Spieler (entfernen, Spiel abbrechen), Regler für Matrix-Helligkeit (bis `max_brightness`), Statusanzeige (0–15) und Lautstärke (mit Hörprobe), Systemwerte (Temperatur, Unterspannung aus `hwmon/in0_lcrit_alarm`, Laufzeit, Last, Speicher, Dienst-RAM, Matrix-FPS, Eingabe → LED, Tick-Zeiten, Thread-Zustand), WLAN, Ein/Aus.
- **Gespeicherte Einstellungen:** Regler-Werte landen in `[admin] settings_file` (`/var/lib/gametable/settings.json`) und haben beim Start Vorrang vor der Konfiguration. Die TOML-Datei bleibt unverändert.
- **T1 – Herunterfahren / Neustart:** Admin → Hinweis an alle Handys, „AUS“/„NEUSTART“ auf der Statusanzeige, laufendes Spiel beenden, nach 3 s `systemctl poweroff|reboot`. Erlaubt durch die polkit-Regel `deploy/polkit/50-gametable-power.rules` nur für den Benutzer `gametable` – der core bleibt ohne Root-Rechte. Bewusste Ausnahme von Regel 6.2.6 (ein fester Befehl ohne Benutzereingaben). `[admin] power = "simulate"` in der Entwicklung, `"systemctl"` am Tisch.
- **Watchdog:** `Type=notify`, `WatchdogSec=30`. Der core meldet `READY=1` und danach alle 15 s `WATCHDOG=1` – nur solange Event-Loop sowie Matrix-, Status- und Ton-Thread leben (`core/watchdog.py`, ohne Zusatzpaket). Sonst startet systemd den Dienst neu.
- **Tick-Statistik:** `GameRunner.tick_stats()` (p50/p95/max der letzten Minute, Überläufe) in `/api/stats` und auf der Admin-Seite; nach dem Spiel bleibt die letzte Statistik sichtbar.
- **Lasttest `tools/soak.py`:** Bots wie Handys in schlechtem WLAN (Sendeverzögerung bis 80 ms, Regler 10×/s, zufällige Verbindungsabbrüche mit Rückkehr per Token), Pong mit 2 Bots + 2 KI in Dauerschleife, Messwerte alle 30 s, Bewertung am Ende (Tick-Budget, Speicherwachstum, Fehler). Abnahme: `--minutes 120` gegen den Tisch.
- `release.sh` meldet Einstellungen aus `config/pi.toml`, die in `/etc/gametable/config.toml` fehlen.

**Animationen (2026-10-29):** Der Leerlauf und der Hintergrund der Lobby wechseln zwischen sieben eigenen Animationen (`games/attract/animations.py`): Farbwellen, Feuer (Glut an der Südkante), Farbregen, Sternenhimmel (mit Sternschnuppen), Lebensspiel (Conway, neu gesät bei Stillstand), Radar und springende Bälle. Jede braucht ≤ 1,7 ms pro Frame, die 1-s-Überblendung beim Wechsel ≈ 3,4 ms. `AttractPlayer` (`games/attract/__init__.py`) wechselt in fester oder zufälliger Reihenfolge, nie zweimal dieselbe hintereinander, mindestens alle 5 s. Einstellbar unter `[attract]` (`enabled`, `interval_s`, `shuffle`) und auf der Admin-Seite (Karte „Animationen“: an/aus, „zeigen“ = sofort auf den Tisch, Wechselzeit 15 s – 30 min, Zufall); die Admin-Werte werden in `settings_file` gespeichert und haben Vorrang.

**Spielerfelder (2026-10-29):** Hardware-Erweiterung um 4 × 2 LEDs hinter der Matrix, siehe 3.1 und 4.1. Pong ohne HUD im Rand: der Rand leuchtet schwach weiß, Spielerfelder zeigen, wer dabei ist, und blinken bei einem Gegentor, das Spielfeld leuchtet kurz in der Farbe auf. Zahlen auf der Statusanzeige in der Reihenfolge der Felder. 196 Tests; Lasttest 1 min lokal: Tick p95 ≈ 2,3 ms (vorher 1,6 ms – der Rand wird jeden Frame gefüllt), Eingabe → LED p95 ≈ 32 ms. Am Tisch bestätigt: Kettenreihenfolge links → rechts = `lamp_chain = [0, 1, 2, 3]` (`led_test.py lamps`). Im Spiel am Tisch abgenommen (Zuordnung W, N, S, E und `margin = 60` passen).

**Phase 7 – LEDtris (2026-10-29), Test am Tisch offen.** Spiel nach 3.1b (`games/ledtris/`), Controller mit Wischfläche und Vorschau des nächsten Steins, Rekord dauerhaft (`records.json`). Neu im Core: `on_player_left` für Spiele ohne KI, `ctx.records`/`ctx.margin`, `GameResult.highscore`, Statusanzeige `scores` mit `""` für nicht beteiligte Plätze und `bar` (Balken in der untersten Zeile), Zuschauer sehen Punkte als Zahl. 214 Tests; Ende-zu-Ende mit Bot-Handys: Duell und Solo bis `game.over`, Rekord gespeichert und beim nächsten Spiel angezeigt. **Offen am Tisch:** Gesten am echten Handy (Wischweg 30 px pro Feld, Fallenlassen = 60 px in 0,35 s), Tempo, Spielbarkeit der 5 breiten Bretter, Punkteregeln.

**LEDtris allein auf ganzem Feld (2026-10-29):** 14 × 11, eigener Rekord (siehe 3.1b); am 2026-10-30 um 90° gedreht auf 11 × 14, das Duell auf 5 × 14 von W und E aus (3.1b).

**Phase 7 – Turnier (2026-10-29), Test am Tisch offen.** Siehe 6.6. LEDtris mit 3–4 Spielern als Turnier jeder gegen jeden. 220 Tests; Ende-zu-Ende mit 3 Bot-Handys: alle 3 Partien mit „bereit“, Tabelle und `tour.over`. Die Lobby zeigt beim Spiel „3–4 Spieler: Turnier jeder gegen jeden“.

**Phase 7 – Snake (2026-10-29), Test am Tisch offen.** Spiel nach 3.1c (`games/snake/`) mit KI und Steuerkreuz-Controller; dazu T3 (KI-Stufen in der Lobby). 233 Tests; Ende-zu-Ende: ein Bot-Handy gegen drei KIs (leicht/mittel/schwer über `lobby.set_ai`), 3 Runden bis `game.over`. Daumensteuerung am Handy abgenommen 2026-10-31 (fühlt sich besser an als die Pfeile). **Offen am Tisch:** Tempo, ob 2 Futterpunkte passen, Abstimmung der KI-Stufen (auch bei Pong).

**LEDtris um 90° gedreht (2026-10-30):** siehe 3.1b; neu `assign_seats` im Manifest, `countdown_s` im Runner. Spiele ohne KI lassen sich jetzt generell nicht mehr mit KI-Plätzen starten (vorher nur im Turnier geprüft, sonst Absturz). 235 Tests.

**Phase 7 – Reaktion (2026-10-30), Test am Tisch offen.** Spiel nach 3.1d (`games/reaction/`) mit KI. Neu: `ctx.input_age`, `pb.rtt()`. 244 Tests; Ende-zu-Ende: Bot-Handy gegen schwere KI über 5 Runden mit Fehlstarts. Am Handy abgenommen 2026-10-31, fühlt sich gut an.

**Phase 7 – Pixel-Leinwand (2026-10-30), Test am Tisch offen.** Spiel nach 3.1e (`games/pixel/`). Neu: `on_disconnect = "freeze"` im Runner wirksam, `local_to_world` in `core/seats.py` (gemeinsam mit Snake). **Offen am Tisch:** Tempo des Leuchtpunkts, Raster auf kleinen Handys, ob der blinkende Punkt gut zu erkennen ist.

**Phase 7 – Turmbau (2026-10-31), Test am Tisch offen.** Spiel nach 3.1f (`games/turmbau/`) mit KI. 269 Tests; Ende-zu-Ende: allein mit gespeichertem Rekord, Bot-Handy gegen KI bis `game.over`. **Offen am Tisch:** Tempo und Höchsttempo, Startbreite, ob die Rückrechnung sich richtig anfühlt.

**T4 und T5 (2026-10-31), Test am Handy offen.** Neues Design und Lobby-Konzept, siehe 8.4 und 6.7. Protokollversion 2: Handys mit einer alten Seite laden neu. Manifest `seat_mode` ersetzt `any_seats` und `assign_seats`; `lamp_seats` in einer alten `/etc/gametable/config.toml` wird ignoriert. 285 Tests; Lasttest 1 min über den neuen Start, Render-Funktionen mit Ersatz-DOM geprüft. Design am Handy abgenommen 2026-10-31.

**T6 und LEDtris-KI (2026-10-31), Test am Tisch offen.** Spiele-Demo nach 6.8, LEDtris-KI nach 3.1b. Live-Lauf: Demo startet nach der eingestellten Zeit von selbst, endet bei einer Anmeldung sofort. 300 Tests. Daneben: Snake nur noch mit Daumensteuerung, Pong mit Daumensteuerung als Option.

**Gestrichen (2026-10-31):** Quiz-Buzzer – die Spieler würden durchgängig aufs Handy schauen statt auf den Tisch. Das gilt allgemein als Leitlinie für neue Spiele: Der Blick gehört auf den Tisch.

### 8.4 Offene Punkte (aus dem Test am Tisch, 2026-10-28)

| # | Punkt | Idee | Phase |
|---|---|---|---|
| T1 | ~~**Pi ordnungsgemäß herunterfahren**~~ – umgesetzt in Phase 6 | Admin-Aktion `admin.shutdown` (PIN-geschützt) und ggf. Host-Knopf in der Lobby. Der core läuft ohne Root-Rechte, deshalb das Ausschalten an einen privilegierten Helfer geben: netd (läuft als root) oder eine polkit-Regel, die dem Benutzer `gametable` nur `systemctl poweroff`/`reboot` erlaubt. Vorher Matrix und Statusanzeige ausschalten und „AUS“ anzeigen. | 6 (vorziehbar) |
| T2 | ~~**Spieler entfernen / selbst abmelden**~~ – umgesetzt in Phase 6 | Neue Nachricht `lobby.leave` (Spieler verlässt die Lobby sofort, ohne Schonfrist; Token wird ungültig) und `lobby.kick {pid}` für den Host bzw. `admin.kick` mit PIN. In der Shell ein Knopf „Tisch verlassen“, beim Host je Spieler „entfernen“. Im Spiel: Platz geht an die KI oder wird zur Wand. | 6 (vorziehbar) |
| T3 | ~~**KI-Schwierigkeit in 3 Stufen**~~ – umgesetzt 2026-10-29: Lobby-Auswahl je Platz „keine KI / KI leicht / mittel / schwer“ (0,2 / 0,5 / 0,85), Anzeige „KI · mittel“ in der Spielerliste, `difficulty` in `lobby.state`; bei Spielen ohne KI steht „Dieses Spiel hat keine KI“ | Beim Einschalten eines KI-Platzes zwischen **leicht / mittel / schwer** wählen und später umstellen können – in jedem Spiel mit KI (`supports_ai`). Grundlage ist schon da: `lobby.set_ai {seat, enabled, difficulty}` (0–1), `Member.difficulty`, der Runner gibt sie an `create_ai(…, difficulty, …)`; die Lobby sendet bisher fest 0,5. Zu tun: Stufen auf Werte abbilden (z. B. 0,25 / 0,55 / 0,85, je Spiel prüfen, dass „schwer“ schlagbar und „leicht“ nicht langweilig ist), Auswahl in der Host-Ansicht der Lobby und Anzeige der Stufe in Spielerliste und auf der Matrix-Lobby, Stufe im Turnier übernehmen. | 7 |
| T4 | ~~**Design des Webportals**~~ – umgesetzt 2026-10-31, Stil „Leuchttisch“: immer dunkel, Fläche wie die unbeleuchtete Tischplatte mit feinem LED-Raster (`web/static/shell.css`), Logo und große Zahlen in der Punktschrift der Statusanzeige (`tools/make_dotfont.py` erzeugt `dotfont.js` und `logo.svg`), Fließtext in Lexend (lokal in `web/static/fonts/`, OFL, weil der Tisch im Hotspot kein Internet hat). Blickfang ist die Spielerplakette in der eigenen Farbe; die vier Spielerfelder stehen auf dem Handy so wie an der Nordkante. Texte ohne Fachbegriffe („Spielleiter“, „Computer“, „Tisch verwalten“). Am Handy abgenommen 2026-10-31. | | 7 |
| T5 | ~~**Spielernummer statt Sitzplatz**~~ – umgesetzt 2026-10-31, siehe 6.7 | | 7 |
| T6 | ~~**Spiele-Demo im Leerlauf**~~ – umgesetzt 2026-10-31, siehe 6.8 | | 7 |
| T7 | ~~**Spielidee „Stapelspiel“**~~ – umgesetzt 2026-10-31 als **Turmbau**, siehe 3.1f | | 7 |
| T8 | ~~**Bug: Lauftext springt im Countdown**~~ – behoben 2026-10-31: Der Runner setzt den Spielnamen nur einmal, die Zahl steht auf der Matrix und dem Handy; das Lauftempo wird so erhöht, dass ein langer Name innerhalb des Countdowns ganz durchläuft. | | 7 |
| T9 | ~~**Rundenzeit wählbar, Punkte zählen**~~ – Snake umgesetzt 2026-11-11 (siehe 3.1c); die anderen Spiele bleiben vorerst, wie sie sind (LEDtris hat schon eine wählbare Zeit) | | 7 |
| T10 | ~~**Pong zu zweit über die volle Breite**~~ – umgesetzt 2026-11-11, siehe 3.1a | | 7 |
| T11 | ~~**Spieleabend: mehrere Spiele als Turnier**~~ – umgesetzt 2026-11-11, siehe 6.9 | | 7 |
| T12 | ~~**Pause-Knopf für den Spielleiter**~~ – umgesetzt 2026-11-11: großer Knopf „⏸ Pause“ für den Spielleiter; Handys zeigen „Anna hat pausiert“ bzw. „Warte auf Ben“, der Spielleiter hat dort „Weiter spielen“. Matrix gedimmt mit zwei Pausen-Balken, Statusanzeige „PAUSE“. Weiter geht es mit 3-s-Countdown (Zahl je Platz, Rand). Tipps während Pause und Countdown werden verworfen (bei Reaktion wäre das sonst ein Fehlstart). | | 7 |
- ~~Unterspannung am Pi~~ **behoben 2026-10-29:** Der Pi hat jetzt eine eigene Stromversorgung, `throttled=0x0` seit dem Start.
- **Behoben 2026-10-29:** Ball in der Ecke zählte als Tor, obwohl der Schläger in der Ecke stand. Ursache: Die Ränder wurden in fester Reihenfolge (N, S, W, O) geprüft statt in der Reihenfolge, in der der Ball sie überquert hat. Jetzt zählt der zuerst überquerte Rand, und die Trefferstelle wird am Überquerungspunkt gemessen.

### 8.5 Offene Punkte aus dem Beta-Test (2026-11-14)

Erster Testabend mit Gästen, 3 Bewertungsbögen (Note 2, alle würden wieder mitmachen). Ankommen, Turnier und Spieleabend liefen ohne Probleme. Gleiche Rückmeldungen von mehreren Leuten haben Vorrang. Noch nichts umgesetzt.

| # | Punkt | Befund / Ursache | Lösung (abgestimmt) | Prio |
|---|---|---|---|---|
| B1 | **Sitzung geht verloren, Spieler doppelt oder neu** | Am Abend mehrfach, gemeldet 21:44 und 21:45. Drei Ursachen: (1) Das Token liegt im `sessionStorage`, gilt also pro Tab. Der Link „Tisch bewerten“ öffnet einen neuen Tab (`target="_blank"`), und „Zurück zum Tisch“ meldet dort einen neuen Spieler an, während der alte Tab noch verbunden ist. (2) Nach `grace_s = 60` wird der Spieler gelöscht, z. B. bei einer Toilettenpause. (3) Erneutes Scannen des QR-Codes öffnet einen neuen Tab ohne Token. | **Umgesetzt 2026-11-15, Test am Tisch offen.** (a)–(c) wie geplant. (d) geändert: Bewerten öffnet weiter einen neuen Tab, damit der Spiel-Tab verbunden bleibt; „Zurück zum Tisch“ findet dank `localStorage` denselben Spieler, der alte Tab zeigt „In einem anderen Tab geöffnet“. (a) Token im `localStorage` statt im `sessionStorage`; zwei Tabs gleichzeitig regelt die vorhandene Ablösung (`CLOSE_REPLACED`). (b) Schonfrist in der Lobby ca. 15 min; getrennte Spieler bleiben grau mit „getrennt“ stehen, der Spielleiter kann sie entfernen. Im Spiel bleibt das heutige Verhalten. (c) IP nur als Rückfallweg: Kommt ein Handy ohne Token und gibt es genau einen getrennten Spieler mit dieser IP, fragt es „Bist du Kai? [Weiter als Kai] [Neu anmelden]“. Die IP ist nicht das Hauptmerkmal: Sie ist mit privaten WLAN-Adressen nicht sicher stabil, und mehrere Geräte können dieselbe IP haben (Simulator, Bot-Tests, NAT). (d) Bewerten-Seite im selben Tab öffnen. | hoch |
| B2 | **Handy sperrt sich während des Spiels** | Auslöser für B1. `navigator.wakeLock` gibt es nur bei HTTPS, über `http://gametable.local` bleibt er wirkungslos. „Bildschirm blieb an“: einmal nur 3. | **Umgesetzt 2026-11-15 (`static/wake.js`, `keepawake.mp4`), am Gerät über HTTP ungetestet.** Ersatz ohne HTTPS: stummes, unsichtbares Video in Dauerschleife (NoSleep-Trick), gestartet bei der ersten Berührung | hoch |
| B3 | **Platztausch bei 4 Menschen nicht möglich** | `lobby.set_number` erlaubt nur freie Felder oder Felder mit KI; Felder anderer Menschen sind gesperrt. | **Umgesetzt 2026-11-15, Test am Tisch offen.** Tauschanfrage: Tipp auf ein belegtes Feld; der andere bekommt „Ben möchte mit dir tauschen [Ja] [Nein]“. Der Spielleiter darf direkt tauschen, ohne Rückfrage. | hoch |
| B4 | **Snake: Neustart direkt in den Gegner** | Alle 3 Bögen | **Umgesetzt 2026-11-15, Test am Tisch offen** (3.1c). Neustart nur auf freiem Feld mit Abstand zu allen Schlangen, dazu 1–2 s blinkend und unverwundbar | hoch |
| B5 | **Pong: Ball geht durch, obwohl er sichtbar auf dem Schläger lag** | Alle 3 Bögen; Spaß einmal nur 2 | **Umgesetzt 2026-11-15, Test am Tisch offen** (3.1a): Ursache war das Weiterrücken von Ball oder Schläger im letzten Takt, in der Simulation nachgestellt. Treffer-Abfrage gegen die gezeichnete Schlägerposition prüfen (Takt, Versatz um ein Feld, Ecken). Mit Aufzeichnung nachstellen. | hoch |
| B6 | **Vibration kam nicht an** (Android) | Ein Tester: Vibration 1 | **Teilweise 2026-11-15:** Knopf „Vibration testen“ in der Lobby (zeigt, ob der Browser ablehnt oder die Handy-Einstellungen schuld sind). Ursache bei Kai noch offen. Prüfen, wann `navigator.vibrate` aufgerufen wird. Braucht wie Ton eine vorherige Berührung; zusammen mit der neuen Tonfreigabe in `game.js` testen. | hoch |
| B7 | **Rundenzahl einstellbar, Turmbau im Turnier mit mehreren Runden** | Tester | **Umgesetzt 2026-11-15, Test am Tisch offen:** Turmbau 1/3/5 Runden, Punkte addiert (3.1f). Snake und Reaktion hatten schon Runden, LEDtris hat Minuten; Pong und Pixelangriff bleiben ohne (Entscheidung Nutzer). | mittel |
| B8 | **Helligkeit zu gering** | Rollo 2, sonst 5. Steht auf 0,4. | Am nächsten Abend 0,55 einstellen (Admin-Seite), kein Code nötig | niedrig |
| B9 | **Musste oft aufs Handy schauen** | Bewertungen 2 und 3. Widerspricht dem Leitgedanken. | Erst nachfragen: bei welchem Spiel, wofür? | nachfragen |
| B10 | **Steuerfeld teils zu klein** (iPhone) | Rollo, Daumensteuerung 3 | Erst nachfragen: welches Spiel? | nachfragen |
| B11 | Platzpunkte 4/2/1/0 | Einmal 3, sonst 4–5 | Beobachten | – |
| B12 | Spielwünsche aus dem Beta-Test | Freitext | Aufgenommen als S1–S3 in 8.6 | – |
| B13 | **Samsung-Handy erreicht den Tisch nicht** (aktuelles Modell, Chrome) | Laut Anzeige mit dem WLAN verbunden, trotzdem kein Aufruf möglich, weder über `gametable.local` noch über die IP. Chrome meldet `ERR_TOO_MANY_RETRIES`, das heißt: Die Verbindung kam zustande, wurde aber mehrfach abgebrochen. Die anderen Handys liefen zur selben Zeit, alle im Heim-WLAN; der Hotspot war nicht beteiligt. Die Logs vom Abend fehlen (siehe B14). Vermutungen, wahrscheinlichste zuerst: (1) VPN, Werbeblocker oder „Secure Wi-Fi“ auf dem Handy fängt die Verbindungen ins lokale Netz ab. (2) Ein Proxy in den WLAN-Einstellungen. (3) Der Server bricht die Verbindung ab, etwa wegen zu großer Header. | Am Gerät nachstellen: VPN, Werbeblocker, Private-DNS und Proxy prüfen; Mobilfunkdaten aus; Inkognito und Samsung Internet testen; `chrome://net-export` mitschneiden. Gleichzeitig am Pi `journalctl -fu gametable-core` und `tcpdump` auf Port 80 laufen lassen. | hoch |
| B14 | **Logs gehen beim Neustart verloren** | Das Journal liegt nur im RAM (`/run/log/journal`). Raspberry Pi OS stellt das mit Absicht so ein, um die SD-Karte zu schonen (`/usr/lib/systemd/journald.conf.d/40-rpi-volatile-storage.conf`: `Storage=volatile`). Nach dem Neustart um 00:04 war vom Testabend nichts mehr da. Einzelne Seitenaufrufe stehen ohnehin nicht im Log. | **Erledigt 2026-11-15:** `deploy/journald/50-gametable.conf` ist eingespielt, das Journal liegt in `/var/log/journal` (höchstens 50 MB). Der Flush direkt nach dem Neustart von journald griff in `install.sh` zuerst nicht; das Skript wartet jetzt kurz und warnt, falls das Journal noch im RAM liegt. Verbindungen werden mit IP und Gerät geloggt. Eigene Drop-in-Datei `/etc/systemd/journald.conf.d/50-gametable.conf` mit `Storage=persistent` und `SystemMaxUse=50M` (überschreibt die Vorgabe von Raspberry Pi OS); als Schritt in `deploy/install.sh`; beim Testabend Anmeldungen und Verbindungsabbrüche mit IP und User-Agent loggen | hoch |

Weiter offen: Die KI-Gegner hat am Abend niemand ausprobiert. Die Abstimmung der KI-Stufen braucht also einen eigenen Test.

### 8.6 Spielideen (Ideen-Speicher)

Noch nicht entworfen, nur gesammelt. Es gelten die Leitlinien aus 8.3: Der Blick gehört auf den Tisch, das Spiel muss blind am Handy bedienbar sein, und es entsteht ein eigenes Spiel, kein Nachbau. Matrix 14 × 11, Spielerfelder an der Nordkante.

| # | Idee | Herkunft | Erste Gedanken | Offene Fragen |
|---|---|---|---|---|
| S1 | ~~**Flug durch Lücken**~~ – umgesetzt 2026-11-15 als **Pixelflug**, siehe 3.1h, Test am Tisch offen | Beta-Test 14.11. (Tester: „Flieger, Röhren springen“) | Ein Leuchtpunkt je Spieler steigt mit einem Tipp hoch und sinkt sonst ab. Von der Seite laufen Wände mit Lücken heran. Wer anstößt, ist raus oder verliert Punkte. Ein Knopf, ganz blind spielbar. Zu viert: jeder in seinem eigenen Streifen, oder alle in einem gemeinsamen Feld, in dem man sich auch gegenseitig im Weg ist. | Reicht die Höhe (11 Zeilen) für spürbares Steigen und Fallen? Eigene Streifen oder ein gemeinsames Feld? Gibt es eine KI? |
| S2 | ~~**Abwehr von Angreifern aus dem All**~~ – umgesetzt 2026-11-15 als **Pixelangriff** (nacheinander, nicht gemeinsam), siehe 3.1g, Test am Tisch offen | Beta-Test 14.11. (Rollo) | Gemeinsam statt gegeneinander: Angreifer kommen von der Mitte oder von oben auf die Spieler zu, jeder verteidigt seine Seite mit einer Kanone (Daumen bewegt, Tipp schießt). Wellen werden schneller. Punkte je Treffer, verloren ist die Runde, wenn Angreifer eine Seite erreichen. Mögliche Variante: Treffer schicken Angreifer zum Nachbarn. | Mitspielen oder gegeneinander? Wie viele Schüsse gleichzeitig sind auf 14 × 11 noch lesbar? |
| S3 | **Wettrennen auf einer Strecke** | Beta-Test 14.11. (Rollo: „Spiele, wo eine Wegstrecke gewinnt“) | Variante A: Rundkurs am Rand der Matrix, jeder Spieler ein Punkt, Tempo durch schnelles Tippen oder durch Tippen im richtigen Takt. Variante B: Ausweichen auf einer nach unten laufenden Straße, gewonnen hat, wer am weitesten kommt. | Takt oder Tempo als Kern? Überholen und Rempeln erlaubt? |
| S4 | **Simon Says** | Plan Phase 7 (8.2) | Farbfolge nachspielen | Nur sinnvoll, wenn die Eingabe blind geht, z. B. über vier große Farbflächen am Handy, die so liegen wie am Tisch |
| S5 | **Reaktion: Varianten** | 3.1d | Farb-Reaktion, Täuschung, Ort-Reaktion | Als Einstellung im bestehenden Spiel |
| S6 | ~~**Airhockey**~~ – umgesetzt 2026-11-17, siehe 3.1i, Test am Tisch offen | Nutzer, 2026-11-17 | Puck und Schläger je ein Pixel; Handy als Touchfeld der eigenen Hälfte | 2 gegen 2 später? |

#### 8.6.1 S1 „Flug durch Lücken“: Spielbeschreibung (Nutzer, 2026-11-15)

Vorgabe des Nutzers, inhaltlich unverändert übernommen. **Umgesetzt 2026-11-15 als Pixelflug (3.1h).** Bei der Umsetzung entsteht wie bei LEDtris und Pixelangriff ein eigenes Spiel mit dieser Mechanik, kein Nachbau (eigener Name, eigene Gestaltung).

**1. Grundlegendes Spielprinzip.** Die Mechanik folgt dem bekannten Prinzip „Flappy Bird“:
- Spielfiguren bewegen sich durch eine zweidimensionale Spielwelt.
- Ein Tastendruck gibt der jeweiligen Spielfigur einen Aufwärtsimpuls.
- Ohne Eingabe wirkt eine simulierte Schwerkraft und zieht die Spielfigur nach unten.
- Hindernisse bewegen sich von rechts nach links und müssen überwunden werden.
- Zwischen oberen und unteren Hindernissen liegt eine Durchflugöffnung.
- Jede durchquerte Hindernisgruppe erhöht den Punktestand.

**2. Zwei Spieler in einer gemeinsamen Spielwelt.** Zwei Spieler spielen gleichzeitig in derselben Spielwelt, jeder steuert einen eigenen Vogel. Jeder Spieler hat eine eigene Spielfigur, steuert sie mit seinem Handy und hat eine eigene Flugphysik und Position. Beide Spieler bestimmen ihre Flughöhe unabhängig voneinander, die Schwerkraft wirkt auf jede Figur getrennt.

**3. Hindernisse und Spielwelt.**
- Das Spiel muss auf den Bildschirm passen.
- Die Hindernisse bewegen sich ohne Unterbrechung von rechts nach links.
- Sie bestehen aus oberen und unteren Blöcken mit einer wechselnden Durchflugöffnung.
- Beide Spieler müssen dieselben Hindernisse überwinden.
- Die Öffnung muss groß genug sein, damit das Spiel trotz der geringen Auflösung spielbar bleibt.
- Die Hindernisse werden zufällig erzeugt, aber innerhalb sinnvoller Grenzen.

**4. Physik und Bewegung.**
- Die Flugbewegung beruht auf Schwerkraft und Aufwärtsimpuls.
- Jeder Tastendruck löst einen festgelegten Aufwärtsimpuls aus.
- Die Bewegung soll trotz der geringen Auflösung möglichst flüssig wirken.
- Positionen werden intern genauer berechnet und erst für die Anzeige auf Pixel gerundet.
- Die Geschwindigkeit der Hindernisse ist einstellbar.

**5. Kollisionen.** Eine Kollision liegt vor, wenn ein Vogel ein oberes oder unteres Hindernis berührt oder den oberen oder unteren Spielfeldrand erreicht. Die Kollision eines Spielers wirkt sich nicht auf die Figur des anderen aus.

**6. Spielmodus und Gewinner.** Wettkampf zu zweit. Sind mehr als 2 Spieler angemeldet, gibt es ein Turnier wie bei LEDtris.
- Beide Spieler starten gleichzeitig.
- Jeder durchflogene Hindernisabschnitt erhöht den eigenen Punktestand.
- Wer abstürzt, scheidet aus, der andere spielt weiter.
- Das Spiel endet, wenn beide ausgeschieden sind.
- Der Spieler mit dem höheren Punktestand gewinnt.

**7. Spielablauf.**
1. Startbildschirm mit Auswahl zwischen einem und zwei Spielern
2. Startsignal und Aufstellen der Spielfiguren
3. Beide beginnen gleichzeitig
4. Die Hindernisse laufen durch
5. Jeder steuert seinen Vogel
6. Kollisionen werden geprüft, einzelne Spieler scheiden aus
7. Anzeige des Gewinners und der Punktestände

**8. Technische Anforderungen.**
- Die Darstellung ist durchgehend auf die geringe Auflösung ausgelegt.
- Die beiden Figuren sind klar unterscheidbar, am besten durch ihre Farbe. Auf einfarbigen Anzeigen helfen unterschiedliche Blink- oder Pixelmuster.
- Die Spielmechanik hängt nicht von der Bildwiederholrate ab.
- Schwerkraft, Sprungimpuls, Hindernistempo und Hindernisabstand lassen sich an einer Stelle einstellen.
- Der Code ist modular und übersichtlich aufgebaut.

**9. Gestaltung.** Minimalistischer Retro-Arcade-Stil. Zu sehen sind nur die wesentlichen Elemente: zwei Vögel, Hindernisse und die Spielfeldgrenzen.

**Vor der Umsetzung klären** (Anmerkungen, keine Entscheidungen):
- Die Auswahl „ein oder zwei Spieler“ ergibt sich am Tisch aus der Lobby. Bei 3–4 Spielern startet ein Turnier (Manifest `tournament=True`). Ein eigener Auswahlbildschirm wäre dann nicht nötig.
- Auf welchem Feld und in welche Richtung? 14 breit × 11 hoch von Süden aus hat mehr Vorlauf für die Hindernisse. Zu zweit ginge auch je eine eigene Hälfte.
- Die Matrix ist farbig, Blinkmuster für einfarbige Anzeigen braucht es nur, wenn beide Spieler ähnliche Farben haben.
- Allein: Rekord wie bei Turmbau? Gibt es eine KI als Gegner?

### 8.7 Offene Punkte vom zweiten Spieleabend (ausgewertet 2026-11-29)

Kurzer Abend am **Freitag, 27.11.2026, ab ca. 21 Uhr** im **Offline-Modus** mit 6 Leuten (4 Android mit Chrome, 2 iPhones). Gespielt wurden Pixelangriff, Pixelflug, Pixel-Leinwand, Reaktion, Turmbau, Snake, Pong zu viert und ein Airhockey-Turnier zu dritt. Es kam nur ein Bewertungsbogen dazu (ohne Namen, vom iPhone; Latenz 3, Vibration 3, sonst 4–5). Rückmeldungen 1–3 kommen vom Nutzer, die übrigen Punkte aus dem Log (Boot -2 im Journal). Im Log gibt es keine Fehler, keine Ausnahmen, keinen Watchdog-Neustart und keine Unterspannung. B1 (Sitzung) greift: Wer kurz weg war, kam jedes Mal als derselbe Spieler zurück („Wieder da“). Noch nichts umgesetzt.

| # | Punkt | Befund / Ursache | Lösungsidee (noch nicht abgestimmt) | Prio |
|---|---|---|---|---|
| B15 | ~~**Kein Anmeldefenster im Offline-Modus**~~ (Nutzer) – **gestrichen 2026-11-29:** bleibt wie gebaut (7.2), der Einstieg über QR-Code bzw. `gametable.local` hat am Abend funktioniert. Die Risiken unten sind der Grund. | Gewollt so gebaut (7.2): Im HotspotOffline beantwortet `web/captive.py` die Connectivity-Checks mit der Erfolgsantwort (`204`, Apple-`Success`). Das Handy meint, es hätte Internet, und öffnet deshalb kein Fenster. Im Log: Alle Android-Handys bekamen `204`, die iPhones `Success`. Grund für die Entscheidung damals: Erkennt das Handy ein Captive-Portal, gilt das WLAN als „ohne Internet“. Android schickt Anfragen dann oft über Mobilfunk (und `gametable.local` geht ins Leere) oder trennt das WLAN. Außerdem spielt man dann im Anmeldefenster: Unter Android gibt es dort keine Vibration und Wischen lädt die Seite neu (26.11.), auf dem iPhone hat das Fenster einen eigenen Speicher, das Token aus B1 wäre dort ein anderes als in Safari. | **(A) Empfehlung: einmal pro Handy begrüßen.** Fragt eine IP im Offline-Modus zum ersten Mal, bekommt sie wie im Setup ein `302` auf eine kurze Begrüßungsseite: „Willkommen am GameTable – im Browser öffnen“ (Android: `intent://`-Knopf aus `webview.js`; iPhone: „Fertig“ tippen, dann Safari mit `gametable.local`). Danach bekommt diese IP die Erfolgsantwort, das Handy bleibt im WLAN. Am Handy zu prüfen: Schließt Android das Fenster von selbst, wenn die zweite Prüfung klappt? Bleibt das iPhone verbunden? **Risiken (29.11.):** Gibt der Tisch die IP zu früh frei, schließt Android das Fenster womöglich von selbst, bevor jemand tippt. Gibt er sie zu spät frei, gilt das WLAN länger als „ohne Internet“: Android schickt Anfragen dann über Mobilfunk, und Chrome erreicht `gametable.local` nicht. Die Freigabe muss für den ganzen Offline-Betrieb gelten, sonst erscheint das Fenster mitten im Spiel, etwa wenn ein Handy das WLAN neu aufbaut (B20). Ein Handy, das „Abbrechen“ tippt, hängt womöglich minutenlang als „Anmeldung erforderlich“ fest, bis Android neu prüft. Vor dem Einbau also erst einen Versuch mit einstellbarer Freigabezeit an Android und iPhone machen. (B) Wie im Setup immer umleiten – nicht empfohlen (Mobilfunk-Problem, man bleibt im Anmeldefenster). (C) Beibehalten und auf den zweiten QR-Code der Karte (7.5) setzen. | hoch |
| B16 | **Hotspot geht beim Start 30 s zu früh an und startet dann neu** (Log) | `nm.py` `reconnect_known()` ruft `nmcli device connect wlan0` auf. Ist kein bekanntes WLAN in Reichweite, wählt NetworkManager dabei das Profil `gametable-ap`, obwohl `autoconnect=no` gesetzt ist. Das Log zeigt es so: Bei 34,5 s nach dem Start läuft der Hotspot schon. netd meldet aber bis 66 s `connecting_known`, der core macht in der Zeit keine Captive-Logik, und das Handy bekam auf `/generate_204` ein `404` (bei beiden Starts am 26.11.). Bei 67 s startet netd den Hotspot neu („new-activation“), alle Handys fliegen kurz raus. Folge: Wer sich in den ersten ca. 60 s verbindet, bekommt kein Anmeldefenster und verliert gleich wieder die Verbindung. Das kann B15 verstärken. Unabhängig von B15 zu beheben. | `reconnect_known` nur die Station-Profile versuchen lassen (z. B. `gametable-ap` vorher ausschließen oder bekannte Profile gezielt mit `connection up` starten). Oder `wait_connected` erkennt den laufenden Hotspot und geht direkt in HotspotSetup über, ohne Neustart. | hoch |
| B17 | **Platzwechsel bei 4 Spielern geht nicht** (Nutzer) | Es gibt zwei Stellen. (1) **Platzwahl nach „Spiel starten“** (`core/seating.py`, `pick`): Getauscht werden kann nur mit einer freien Seite oder mit einer KI. Bei 4 Menschen ist keine Seite frei, alle Knöpfe sind gesperrt. Der Hinweis lautet trotzdem „Lieber eine andere Seite? Tippe auf eine freie Seite“. (2) **Nummerntausch in der Lobby** (B3) geht, aber man sieht nicht, dass die Nummer die Seite bestimmt: Bei 4 Spielern gilt Nummer 1 → N, 2 → O, 3 → S, 4 → W (Manifest `seats`, Reihenfolge der Slots). Im Log stehen Snake und Pong zu viert genau so. Ob in der Lobby getauscht wurde, zeigt das Log nicht (siehe B21). | In der Platzwahl auf die Seite eines anderen Menschen tippen = Tauschanfrage wie in B3 („Kai möchte mit dir die Seite tauschen [Ja] [Nein]“), der Spielleiter tauscht direkt. Hinweistext je nach Lage („Alle Seiten sind besetzt – tippe auf einen Spieler, um zu tauschen“). Prüfen, ob auf der Matrix während der Platzwahl jede Seite in der Spielerfarbe leuchtet, damit man sieht, wo man stehen soll. | hoch |
| B18 | **Pong: Ball geht gefühlt durch den Schläger** (Nutzer, Fortsetzung B5) | B5 deckt nur den Fall ab, dass der Ball im letzten Bild **direkt vor** dem Schläger lag. Simulation am 29.11. (40 Partien zu viert, KI gegen KI, 416 Tore): Bei **42 %** der Tore lag der Ball im letzten Bild **schräg neben dem Schlägerende** und flog **auf den Schläger zu**. Den Rand überquert er aber noch neben dem Schläger, also Tor. Bei weiteren 46 % lag er schräg daneben und flog vom Schläger weg. Nur 12 % gingen deutlich daneben. Am Tisch sieht das aus wie „Ball trifft die Schlägerecke und ist trotzdem durch“. Dazu kommt: Bei einem Tor springt der Ball sofort in die Mitte, man sieht ihn nie durch die Bahn ins Aus laufen. Weitere Ursachen, die mitspielen können: Wer an der falschen Seite steht (B17), steuert einen anderen Schläger oder hat die Richtung vertauscht. Im Bogen bekam die Latenz eine 3, und bei einem Handy brach die Verbindung öfter ab (B20). | **(a) umgesetzt 2026-11-29, Test am Tisch offen** (3.1a); in der Simulation sind diese Tore danach weg, Partien enden weiter normal. (a) Kulanz an den Schlägerenden: Fliegt der Ball schräg auf die Ecke zu, zählt das als Treffer (Abprall mit größtem Winkel). (b) Das Tor sichtbar machen: Ball 0,3 s in der Bahn bzw. dahinter zeigen, dann erst Aufblitzen und Neustart. (c) Simulation mit menschenähnlicher Steuerung (Verzögerung, Schieberegler) wiederholen, bevor die Kulanz festgelegt wird. Zuerst klären: Spielten alle mit Schieberegler oder mit Daumen? | hoch |
| B19 | **Uhrzeit im Offline-Modus falsch** (Log) | Der Pi hat keine Echtzeituhr und offline kein NTP. Beim Start setzt er die Uhr auf den Stand beim letzten Herunterfahren. Belegt: Der aktuelle Start lief unter „26.11. 21:06“, tatsächlich war es der 29.11. Deshalb stehen der Abend und der neue Bogen in `feedback.json` mit „26.11. ab 17:35“, tatsächlich war es der 27.11. gegen 21 Uhr (die Uhr lag rund 27 Stunden zurück). Das betrifft Logs, Bewertungen (Auswertung nach Uhrzeit) und Rekorde. | Uhr vom Handy übernehmen: Beim Anmelden schickt der Browser seine Zeit mit. Ist die Uhr des Pi nicht synchronisiert (`timedatectl`), stellt netd sie einmal (läuft als root). Alternative: RTC-Modul nachrüsten. | mittel |
| B20 | **Wiederholte Abbrüche bei einem Android-Handy** (Log) | Ein Spieler (Android, Chrome 158): 7-mal „Getrennt … Code 1005“, jedes Mal nach 3–30 s „Wieder da“. Davor steht jeweils ein neuer `/generate_204` vom Handy, das heißt: Das Handy hat das WLAN neu aufgebaut (Bildschirm aus oder WLAN-Wechsel). Er war zweimal länger als 60 s weg, unter anderem als Zuschauer im Airhockey-Turnier. Bei den anderen Handys traten Abbrüche nur am Ende des Abends auf (`TimeoutError`, vermutlich Bildschirm gesperrt). | Beobachten. Beim nächsten Abend fragen, ob der Bildschirm ausging (B2, `wake.js`) oder das Handy ins Heim-WLAN bzw. auf Mobilfunk gewechselt hat („WLAN ohne Internet“ in den Android-Einstellungen). | mittel |
| B21 | **Lobby-Aktionen fehlen im Log** (Log) | Auf demselben iPhone (gleiche IP, Chrome iOS) war zuerst Spieler A (p3) angemeldet, später Spieler B (p6), ohne dass dazwischen „Getrennt“ im Log steht. Vermutlich hat Spieler A „Tisch verlassen“ benutzt oder den Namen gewechselt. Tisch verlassen, Entfernen durch den Spielleiter, Namenswechsel, Nummerntausch und Platzwahl tauchen im Log nicht auf. Für B17 hätte das gefehlt. | Diese Aktionen mit einer Zeile ins Log schreiben (Name, pid, alt → neu). | niedrig |
| B22 | **Vibration auf dem iPhone** (Bogen: 3) | Der Bogen kam von einem iPhone. Safari und Chrome unter iOS können grundsätzlich nicht vibrieren (`navigator.vibrate` fehlt). Der Knopf „Vibration testen“ bleibt dort versteckt, das Handy erklärt das aber nirgends. | In der Lobby auf dem iPhone einmal „Auf dem iPhone gibt es keine Vibration – achte auf den Ton am Tisch“ zeigen. | niedrig |
| B23 | **Kleinkram im Log** | (1) Hintergrund-Apps (Google Messages `POST /chat` alle 30 s, Chrome `/uma/v2`, `/service/update2`) bekommen ein `302` auf die Lobby, das füllt das Log. (2) Das offene Portal auf dem Einrichtungshandy fragte `/api/net` zweimal etwa 30-mal in 0,3 s ab (Timer nach der Rückkehr aus dem Hintergrund). (3) `favicon.ico` fehlt (404). Alles harmlos. | (1) Fremde Nicht-GET-Anfragen im Hotspot mit `204` beantworten statt umzuleiten. (2) Abfrage pausieren, solange die Seite verborgen ist (`visibilitychange`). (3) Favicon aus `logo.svg` ausliefern. | niedrig |

---

## 9. Risiken und offene Entscheidungen

### 9.1 Entscheidungen

**Getroffen (2026-10-28):**

| # | Thema | Entscheidung | Folgen in der Architektur |
|---|---|---|---|
| E1 | Matrix-Maße | **14 breit × 11 hoch**, Pixel 0 oben links. Richtung der Serpentine wird in Phase 0b geprüft | `width=14, height=11`. N/S sind die langen Kanten |
| E2 | Pong-Fairness | **Quadratisches Feld 11×11** | Spielfeld als Ausschnitt (3.1/3.1a). Alle Bahnen 9 px, die 3 übrigen Spalten schwach weiß |
| E3 | Beitritt | **Gedruckter QR-Code** | Statische Inhalte: WLAN-QR `WIFI:T:nopass;S:GameTable;;` und URL-QR `http://gametable.local/`. Feste Hotspot-SSID |
| E4 | Hotspot | **offen** | Kein Passwort. Admin-Aktionen weiter nur mit PIN (7.3) |
| E5 | WLAN-Rückversuch | **Nur nach Neustart** oder wenn im Hotspot ein WLAN eingerichtet wird | Kein Timer im Offline-Modus (7.2) |
| E6 | Statusanzeige | **Nordkante** | N ist der Hauptsitz und wird zuerst vergeben. Rotation in der Konfiguration |
| E8 | Sound-Bibliothek | **pygame.mixer** | `audio/device.py` auf Basis von SDL. apt-Paket `python3-pygame` oder Wheel |
| E9 | Entwicklung | Windows-PC, **VS Code Remote-SSH direkt auf dem Pi** | Kein Deploy vom PC. `tools/dev.sh` + `deploy/release.sh`. Simulator läuft auf dem Pi (8.1) |
| E7 | Audio-Hardware | **Analoger Klinkenausgang** des Pi | `dtparam=audio=on`, ALSA-Gerät „Headphones“. Kein Konflikt mit der LED-Matrix, weil diese über SPI und nicht über PWM läuft. Rauschen siehe 9.2 |
| E10 | Mehr als 4 Handys | **Zuschauer-Rolle** mit Warteschlange | `role: "spectator"`, `spectator_view()`, `game.spectate`, Nachrücken in der Lobby (5.2) |

Alle Entscheidungen aus der ersten Runde sind damit getroffen.

### 9.2 Technische Risiken

| Risiko | Auswirkung | Gegenmaßnahme |
|---|---|---|
| **WS2812B über SPI auf dem Pi 3B**: Der SPI-Takt hängt am Core-Takt | Flackern, falsche Farben | `core_freq=250` in `config.txt`. 4-Bit-Codierung bei 3,2 MHz und je 300 µs Reset vor und nach dem Frame (siehe 4.1). Ein Frame ist codiert ≈ 2,1 KB (2 × 120 Byte Reset + 154 × 24 × 4 Bit), passt also auch in den Standardpuffer (4096 Byte). `spidev.bufsiz=32768` schadet nicht. `tools/led_test.py` codiert selbst über `spidev` (ohne Root-Rechte, ohne Kompilieren) und läuft damit fehlerfrei auf der Matrix (Stand 2026-10-28). **Entschieden (Phase 4):** Die eigene Codierung ersetzt `rpi_ws281x` im `ws281x`-Backend (Mapping und Codierung per Test identisch mit `led_test.py`; SPI-Schreiben ≈ 6–7 ms pro Frame). |
| Änderung von `core_freq` beeinflusst auch SPI1 (Aux-SPI) | Statusanzeige mit falschem Takt | SPI1-Takt explizit gesetzt (`status.speed_hz = 1 MHz`), in 0b gemeinsam testen |
| MAX7219 bei 5 V mit 3,3-V-Logik | gelegentlich Pixelmüll | Meist unkritisch. Sonst freie Kanäle des Pegelwandlers für DIN/CLK/CS nutzen. Regelmäßige Re-Initialisierung (alle 60 s) als Selbstheilung. |
| GPIO18 ist CS der Statusanzeige und zugleich PCM_CLK/PWM0 | Konflikt mit I2S-Audio oder PWM-Audio auf dem Header | Kein I2S. Die Klinke nutzt intern PWM auf GPIO40/41, nicht GPIO18. In Phase 0b mit aktivem Ton und Statusanzeige gemeinsam testen |
| **Analoger Klinkenausgang (PWM)** | Grundrauschen, Brummen durch die LED-Stromversorgung (gemeinsame Masse), Knacken beim Start/Stopp von Sounds | Aktivlautsprecher mit eigener Lautstärkeregelung. Mixer-Pegel in ALSA moderat (`amixer`). pygame.mixer dauerhaft offen halten statt pro Sound öffnen. Bei Brummen: Masseschleifen-Entstörer (Ground Loop Isolator) in die Audioleitung. Fallback ohne Architekturänderung: USB-Soundkarte (nur `alsa_device` ändern) |
| WS2812-Elektrik | zerstörte erste LED, Flackern | gemeinsame Masse Pi ↔ LED-Netzteil, 330 Ω in DIN, ≥ 1000 µF am Einspeisepunkt, Einspeisung an mehreren Stellen. Software-Strombegrenzer (`power_budget_a`) als zweite Sicherung neben der Sicherung im Netzteil. |
| **Strombudget: 10-A-Netzteil (5 V) nur für die LEDs** (seit 2026-11-15; Pi und Statusanzeige haben eigene Netzteile, vorher hing alles an einem Netzteil mit 5 A für die LEDs) | Überlast des Netzteils, Spannungseinbruch an der Matrix | Netzteil dauerhaft nur bis ≈ 80 % belasten = **8 A**. Davon ab: Ruhestrom der 162 LEDs ≈ 0,15 A (zählt im Begrenzer nicht mit) → ≈ 7,8 A, **angesetzt 7,5 A** (`power_budget_a = 7.5`) als Reserve, weil der Strom je Kanal nur geschätzt ist. Masse von Pi und LED-Netzteil muss weiter verbunden sein (Datenleitung). Die 20 mA pro Kanal sind geschätzt und in Phase 0b zu messen (Weiß bei 50 % mit `tools/led_test.py colors`). |
| **Unterspannung am Pi** (gemessen 2026-10-28: `throttled=0x50005`, schon 20 s nach dem Start) | Drosselung, Abstürze, SD-Karten-Fehler, Ausfall der Statusanzeige | Ursache ist eher der Spannungsabfall auf dem Weg zum Pi als das Netzteil: Netzteil auf 5,1–5,2 V trimmen, eigene dicke Zuleitung zum Pi (keine Dupont-Kabel, kein dünnes Micro-USB), sternförmig getrennt von der Matrix-Zuleitung. Prüfen: Spannung an den 5-V-Pins des Pi bei dunkler und heller Matrix, `vcgencmd get_throttled` muss `0x0` zeigen. |
| **WLAN-Latenz auf dem Pi 3B** (Power-Save, 2,4 GHz, nur ein Funkmodul) | Eingaben > 50 ms, ruckelnde Schläger | Power-Save aus. Im Hotspot einen freien Kanal wählen (1/6/11 nach Scan). Eingaben als Zustand senden, damit verlorene Updates harmlos sind. Messwerkzeug ab Phase 4. |
| **Captive Portal auf iOS:** Der Portal-Mini-Browser (CNA) hat eigenen Speicher und schließt sich bei Erfolg | Spieler landet nach „Offline spielen“ nicht im Spiel, Token geht verloren | Nach „Offline spielen“ deutlicher Hinweis „In Safari `gametable.local` öffnen“ + Link. Spielen im CNA nicht vorsehen. Mit echtem iPhone in Phase 5 testen. |
| **Android bei „kein Internet“**: HTTPS-Probes schlagen fehl, mobile Daten werden eventuell bevorzugt, Verbindung wird eventuell getrennt | Handy springt aus dem Hotspot | HTTP-Probes positiv beantworten. Verkehr in das lokale Subnetz bleibt in der Regel auf WLAN. Mit mehreren Android-Versionen testen. Notfalls Hinweis „Mobile Daten aus“. |
| **`.local`-Auflösung im Heim-WLAN** (Android/Chrome uneinheitlich, ältere Windows-Versionen). Betrifft den gedruckten URL-QR-Code | Im Heim-WLAN öffnet der QR-Code auf manchen Handys nichts. Im Hotspot ist das kein Problem (dnsmasq) | IP immer auf der Statusanzeige zeigen (manuelle Eingabe). Optional eine DHCP-Reservierung im Heimrouter. Optional später ein „Einladen“-QR auf bereits verbundenen Handys |
| Offener Hotspot | Fremde in Funkreichweite können in die Lobby | Gewollt. Admin-Aktionen nur mit PIN, das Portal nur im Setup-Zustand ohne PIN |
| **SSH-Verlust beim Hotspot-Wechsel** während der Entwicklung | Remote-SSH-Sitzung bricht ab, der Pi ist nicht mehr erreichbar | LAN-Kabel für die Netzwerk-Phase. netd fasst `eth0` nicht an (8.1) |
| VS-Code-Server auf dem Pi 3B (1 GB RAM) | Speicherknappheit, langsames Editieren, Ruckler im laufenden Spiel | Swap vergrößern, wenige Remote-Extensions. Latenzmessungen ohne aktive VS-Code-Sitzung durchführen |
| Code nur auf der SD-Karte | Datenverlust | Regelmäßig in ein Remote-Git-Repo pushen |
| **Nur HTTP, kein HTTPS** | Screen Wake Lock, Gyro-Steuerung (iOS) und einige APIs sind nicht verfügbar | Wake-Lock-Ersatz (stumm geloopte Mini-Videodatei, wie NoSleep.js). Kein Spiel auf Gyro-Steuerung auslegen. |
| Handy-Audio braucht eine Nutzergeste, iOS kennt keine Vibration API | Sound/Vibration fehlt | Audio beim „Bereit“-Tippen entsperren. Vibration nur über Feature-Erkennung. Sound primär am Gerät. |
| Python-GC und andere Pausen auf dem Pi 3B | gelegentliche Ruckler | `gc.freeze()`, keine Allokationen im heißen Pfad (Canvas wiederverwenden), Tick-Histogramm |
| Abhängigkeiten auf ARM64 (pygame; rpi_ws281x, luma und Pillow entfallen) | Build-Probleme | venv mit `--system-site-packages` für apt-Pakete (`python3-pil`, `python3-pygame`) und früher Test in 0b |
| SD-Karte, abruptes Ausschalten | Dateisystemschaden | Wenig Schreibzugriffe (Logs nach journald, `Storage=volatile` erwägen), Admin-Aktion „Herunterfahren“. Optional später das Overlay-Dateisystem (read-only). |
| Spiele mit eigenem Controller-Code driften auseinander | uneinheitliche UX | SDK + gemeinsame CSS-Bausteine (Buttons, Farben, Sitzpfeil) anbieten, die Controller nutzen sollen |

### 9.3 Bewusst nicht vorgesehen (vorerst)

- Hardware-Taster: Der Erweiterungspunkt existiert im `AdminService` (gleiche Aktionen), eine GPIO-Implementierung kann später dazukommen.
- Gleichzeitiger AP- und Station-Betrieb (virtuelles Interface): auf dem Pi 3B instabil.
- Externe Spiel-Plugins, Online-Highscores, Updates über das Netz.
