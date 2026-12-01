# Änderungen

Was sich am Tisch geändert hat, von neu nach alt. Technische Details stehen in [ARCHITECTURE.md](ARCHITECTURE.md).

## 0.3.0 – 2026-11-01

Neue Spiele, neues Aussehen und eine neue Lobby.

**Neue Spiele**
- LEDtris: Steine stapeln, allein auf Rekord oder im Duell, mit 3–4 Spielern als Turnier jeder gegen jeden
- Snake für 2–4 Spieler mit Futter und mehreren Runden
- Reaktion: Wer drückt zuerst, wenn der Tisch aufleuchtet?
- Turmbau: reihum einen Turm bauen, Überstehendes fällt ab
- Pixel-Leinwand: gemeinsam frei auf den Tisch malen

**Lobby und Bedienung**
- Startseite: Man meldet sich bewusst am Tisch an und sieht nach dem Abmelden einen Hinweis
- Spielernummer 1–4 statt fester Sitzplätze, selbst wählbar; sie bestimmt Spielerfeld und Position der Punkte
- Platzwahl erst nach „Spiel starten“ und nur, wenn das Spiel sie braucht, mit „Ich stehe hier“
- Kein „Bereit“-Knopf mehr, der Spielleiter startet
- Computer-Spieler in drei Stufen, auch für LEDtris
- Daumensteuerung ohne Hinschauen für Snake und Pixel-Leinwand, bei Pong als Option

**Tisch**
- Neues Design „Leuchttisch“ für alle Handy-Seiten
- Spiele-Demo, wenn der Tisch leer steht; im Admin-Menü ein- und ausschaltbar
- Der Tisch leuchtet beim Start früher, das WLAN kommt nach
- Die Animation bleibt in der Lobby hell

**Behoben**
- Lauftext sprang während des Countdowns jede Sekunde an den Anfang
- Spiele ohne KI ließen sich mit Computer-Spielern nicht starten
- Der Leuchtpunkt der Pixel-Leinwand erschien auch beim Malen im Raster

## 0.2.0 – 2026-10-29

WLAN, Verwaltung und Spielerfelder.

- WLAN-Verwaltung mit Hotspot und Einrichtungsseite (Test am echten Hotspot steht noch aus)
- Admin-Seite mit PIN: Helligkeit, Lautstärke, Spieler entfernen, Tisch herunterfahren
- Tisch verlassen und Spieler entfernen
- Dienst startet nach einem Hänger selbst neu
- Sieben Animationen im Leerlauf, im Admin-Menü wählbar
- Vier Spielerfelder an der Nordkante
- Pong: Leben auf der Statusanzeige statt im Spielfeldrand, Gegentor blinkt

## 0.1.0 – 2026-10-29

Der Tisch läuft: Pong auf echter Hardware.

- Pong für 2–4 Spieler, Menschen und Computer gemischt, mit Ton am Tisch
- LED-Matrix und Statusanzeige mit eigener Ansteuerung
- Lobby im Handy-Browser, Simulator für die Entwicklung
- Autostart nach dem Einstecken, Strombegrenzung für die LEDs

**Behoben**
- Ball in der Ecke zählte als Tor, obwohl der Schläger dort stand
