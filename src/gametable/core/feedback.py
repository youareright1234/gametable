"""Bewertungsbogen für Testabende (ARCHITECTURE.md 7.6): Fragen, Prüfung der Antworten, Speicherung.

Jedes Handy hat einen Bogen. Die Seite /bewerten erzeugt beim ersten Öffnen eine zufällige ID und merkt sie sich;
später geöffnet zeigt sie die bisherigen Antworten, Speichern überschreibt. Antworten liegen als kleine JSON-Datei
neben settings_file (feedback.json). Ohne Pfad (Tests, Entwicklung) bleiben sie nur im Speicher.

Die Fragen stehen hier als Daten; Seite, Admin-Auswertung und CSV bauen sich daraus. Antworten werden gegen die
Fragen geprüft: Unbekanntes fällt weg, Texte werden gekürzt.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import time
from pathlib import Path

log = logging.getLogger(__name__)

MAX_TEXT = 1000          # Zeichen je Freitext
MAX_BUGS = 12            # Fehlermeldungen je Bogen
MAX_ENTRIES = 300        # Bögen insgesamt
ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def form(games: list[tuple[str, str]]) -> list[dict]:
    """Der Fragebogen. `games` = (ID, Name) der Spiele, die bewertet werden können."""
    return [
        {"id": "du", "title": "Über dich", "items": [
            {"id": "name", "type": "text", "q": "Name", "hint": "Freiwillig, aber praktisch für Rückfragen.", "short": True},
            {"id": "typ", "type": "single", "q": "Was für ein Spielertyp bist du?", "options": [
                "Ehrgeizig – ich will gewinnen, und zwar jetzt",
                "Gesellig – Hauptsache, alle haben Spaß",
                "Taktisch – ich lese erst mal die Regeln",
                "Zuschauer – ich bin wegen der Snacks hier"]},
            {"id": "handy", "type": "single", "q": "Dein Handy heute", "options": ["Android", "iPhone", "Geliehen (zählt auch)"]},
            {"id": "oft", "type": "single", "q": "Wie oft spielst du sonst Spiele?", "hint": "Brett, Konsole, Handy – alles zählt.",
             "options": ["Fast täglich", "Ab und zu", "Selten – heute ist eine Ausnahme"]},
        ]},
        {"id": "ankommen", "title": "Ankommen und Mitmachen", "intro": "Der erste Eindruck zählt – auch bei einem Tisch.", "items": [
            {"id": "schritte", "type": "scale", "low": "Frust", "high": "läuft von selbst", "rows": [
                ["qr", "QR-Code scannen und Seite öffnen"],
                ["wlan", "Ins WLAN bzw. den Tisch-Hotspot kommen"],
                ["lobby", "Namen eingeben und in die Lobby kommen"],
                ["leiter", "Verstehen, wer Spielleiter ist und was er darf"],
                ["platz", "Den eigenen Platz finden („Ich stehe hier“)"]]},
            {"id": "dauer", "type": "single", "q": "Wie lange hat es gedauert, bis du mitspielen konntest?", "options": [
                "Unter einer Minute", "Ein paar Minuten", "Ich spiele noch immer nicht (bitte sofort melden)"]},
            {"id": "zoegern", "type": "text", "q": "Wo hast du gezögert oder jemanden gefragt?"},
        ]},
        {"id": "tisch", "title": "Der Tisch selbst", "intro": "Die Idee: Man schaut auf den Tisch, nicht aufs Handy. Hat das geklappt?", "items": [
            {"id": "sicht", "type": "scale", "low": "gar nicht", "high": "voll und ganz", "rows": [
                ["feld", "Auf dem LED-Feld war gut zu erkennen, was passiert"],
                ["hell", "Die Helligkeit war angenehm (nicht Leuchtturm, nicht Kerzenschein)"],
                ["anzeige", "Die Laufschrift-Anzeige war lesbar und hilfreich"],
                ["lampen", "An den Spielerlampen wusste ich, welche Farbe ich bin"],
                ["countdown", "Countdown und Pause waren klar zu erkennen"],
                ["blick", "Ich musste selten aufs Handy schauen"]]},
            {"id": "verwechselt", "type": "single", "q": "Gab es einen Moment, in dem du nicht wusstest, welcher Punkt du bist?", "options": [
                "Nie", "Kurz, dann ging es", "Ich habe eine Weile den Punkt meines Nachbarn gesteuert"]},
            {"id": "unklar", "type": "text", "q": "Was war auf dem Tisch schlecht zu sehen oder zu verstehen?"},
        ]},
        {"id": "spiele", "title": "Die Spiele", "intro": "Nur die Spiele bewerten, die du gespielt hast.", "items": [
            {"id": "spiele", "type": "games", "rows": [list(g) for g in games],
             "cols": [["spass", "Spaß", "Pflichtprogramm", "noch eine Runde!"],
                      ["regeln", "Regeln klar", "Rätsel", "sofort verstanden"]]},
            {"id": "liebling", "type": "text", "q": "Dein Lieblingsspiel heute und warum?"},
            {"id": "aendern", "type": "text", "q": "Welches Spiel würdest du ändern – und wie?",
             "hint": "Zu schnell, zu langsam, zu unfair, zu kurz, zu lang?"},
            {"id": "trick", "type": "text", "q": "Hast du einen Trick gefunden, mit dem man immer gewinnt?",
             "hint": "Bitte verraten – wir sagen es niemandem weiter, außer dem Code."},
        ]},
        {"id": "steuerung", "title": "Steuerung am Handy", "intro": "Ein guter Controller fällt nicht auf – ein schlechter schon.", "items": [
            {"id": "controller", "type": "scale", "low": "gar nicht", "high": "voll und ganz", "rows": [
                ["daumen", "Die Daumensteuerung hat sich natürlich angefühlt"],
                ["latenz", "Der Tisch hat ohne spürbare Verzögerung reagiert"],
                ["oben", "„Oben“ hieß für mich auch wirklich oben (von meinem Platz weg)"],
                ["vibra", "Das Vibrieren hat geholfen (nur Android)"],
                ["anzeigen", "Die Anzeigen auf dem Handy waren verständlich"],
                ["bildschirm", "Der Bildschirm blieb an und hat sich nicht gedreht"]]},
            {"id": "daneben", "type": "text", "q": "Hat das Handy mal nicht gemacht, was dein Daumen wollte?",
             "hint": "In welchem Spiel, und was ist passiert?"},
        ]},
        {"id": "abend", "title": "Mehr als ein Spiel", "intro": "Turnier, Spieleabend und KI-Gegner. Nicht erlebt? Einfach leer lassen.", "items": [
            {"id": "ablauf", "type": "scale", "low": "gar nicht", "high": "voll und ganz", "rows": [
                ["dran", "Beim Turnier wusste ich immer, wer als Nächstes dran ist"],
                ["warten", "Die Wartezeit zwischen den Partien war okay"],
                ["stand", "Der Zwischenstand beim Spieleabend war spannend und klar"],
                ["punkte", "Die Punkte für die Plätze (4/2/1/0) fand ich fair"],
                ["pause", "Die Pause-Taste hat funktioniert, wenn sie gebraucht wurde"]]},
            {"id": "ki", "type": "single", "q": "Die Computer-Gegner waren …", "options": [
                "zu leicht – ich habe mich gelangweilt", "genau richtig – knapp gewonnen, knapp verloren",
                "zu schwer – ich vermute Betrug", "nicht ausprobiert"]},
            {"id": "warten", "type": "single", "q": "Was hast du gemacht, während du nicht dran warst?", "options": [
                "Zugeschaut und mitgefiebert", "Ins Handy geschaut", "Snacks optimiert", "Mich gelangweilt – da fehlt etwas"]},
        ]},
        {"id": "fehler", "title": "Fehler und Hänger",
         "intro": "Der wertvollste Teil. Jeder Fehler, den du heute findest, passiert später nicht vor Publikum.", "items": [
            {"id": "bugs", "type": "bugs", "games": [g[1] for g in games]},
            {"id": "raus", "type": "single", "q": "Bist du mal aus dem Spiel geflogen (Verbindung weg, Seite neu geladen)?", "options": [
                "Nein", "Ja, und ich kam problemlos wieder rein", "Ja, und danach war es kompliziert"]},
        ]},
        {"id": "fazit", "title": "Gesamturteil und Wünsche", "items": [
            {"id": "note", "type": "grade", "q": "Deine Schulnote für den GameTable heute"},
            {"id": "wieder", "type": "single", "q": "Würdest du einen zweiten Abend mitmachen?", "options": [
                "Ja, sag mir den Termin", "Ja, wenn …", "Eher nicht – und das ist auch eine wertvolle Antwort"]},
            {"id": "wenn", "type": "text", "q": "„Ja, wenn …“ – wenn was?", "short": True, "when": ["wieder", 1]},
            {"id": "bestes", "type": "text", "q": "Das Beste am Tisch in einem Satz"},
            {"id": "nervig", "type": "text", "q": "Das Nervigste am Tisch in einem Satz"},
            {"id": "wunsch", "type": "text", "q": "Welches Spiel fehlt?",
             "hint": "Gern auch eine wilde Idee – aus wilden Ideen wurden hier schon LEDtris und Turmbau."},
            {"id": "zauber", "type": "text", "q": "Die Zauberstab-Frage: Du darfst genau eine Sache am Tisch ändern. Welche?"},
        ]},
    ]


def items(sections: list[dict]) -> list[dict]:
    return [it for s in sections for it in s["items"]]


def _text(v) -> str | None:
    if not isinstance(v, str):
        return None
    v = v.strip()[:MAX_TEXT]
    return v or None


def _num(v, lo: int, hi: int) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else None


def clean(sections: list[dict], answers) -> dict:
    """Nur gültige Antworten bleiben. Single-Choice als Index, Skalen 1–5, Note 1–6."""
    out: dict = {}
    if not isinstance(answers, dict):
        return out
    for it in items(sections):
        v, t = answers.get(it["id"]), it["type"]
        if t == "text":
            v = _text(v)
        elif t == "single":
            v = _num(v, 0, len(it["options"]) - 1)
        elif t == "grade":
            v = _num(v, 1, 6)
        elif t == "scale":
            rows = {r[0] for r in it["rows"]}
            v = {k: n for k, n in v.items() if k in rows and _num(n, 1, 5)} if isinstance(v, dict) else None
        elif t == "games":
            rows, cols = {r[0] for r in it["rows"]}, {c[0] for c in it["cols"]}
            v = ({g: {c: n for c, n in row.items() if c in cols and _num(n, 1, 5)}
                  for g, row in v.items() if g in rows and isinstance(row, dict)} if isinstance(v, dict) else None)
            v = {g: row for g, row in (v or {}).items() if row}
        elif t == "bugs":
            bugs = []
            for b in v if isinstance(v, list) else []:
                if not isinstance(b, dict):
                    continue
                bug = {k: _text(b.get(k)) for k in ("what", "happened", "game", "time")}
                bug = {k: x for k, x in bug.items() if x}
                if bug.get("what") or bug.get("happened"):
                    bugs.append(bug)
            v = bugs[:MAX_BUGS]
        if v not in (None, {}, []):
            out[it["id"]] = v
    return out


class FeedbackStore:
    def __init__(self, path: str | Path | None, clock=time.time) -> None:
        self.path = Path(path) if path else None
        self._clock = clock
        self.entries: dict[str, dict] = {}     # Bogen-ID → {"created", "updated", "answers"}
        if self.path is not None and self.path.exists():
            try:
                data = json.loads(self.path.read_text())
                self.entries = {k: v for k, v in data.items() if ID_RE.match(k) and isinstance(v, dict)}
            except (OSError, ValueError) as e:
                log.warning("Bewertungen %s nicht lesbar: %s", self.path, e)

    def get(self, fid: str) -> dict | None:
        e = self.entries.get(fid)
        return e["answers"] if e else None

    def put(self, fid: str, answers: dict) -> bool:
        """False, wenn die ID ungültig ist oder schon zu viele Bögen da sind."""
        if not ID_RE.match(fid) or (fid not in self.entries and len(self.entries) >= MAX_ENTRIES):
            return False
        now = int(self._clock())
        old = self.entries.get(fid)
        self.entries[fid] = {"created": old["created"] if old else now, "updated": now, "answers": answers}
        self._save()
        return True

    def clear(self) -> int:
        n = len(self.entries)
        self.entries = {}
        self._save()
        return n

    def listing(self) -> list[dict]:
        """Alle Bögen, zuletzt geändert zuerst."""
        return sorted(({"id": k, **v} for k, v in self.entries.items()), key=lambda e: -e["updated"])

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.entries, ensure_ascii=False, indent=1))
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("Bewertungen %s nicht speicherbar: %s", self.path, e)


def to_csv(sections: list[dict], entries: list[dict]) -> str:
    """Eine Zeile je Bogen, eine Spalte je Frage bzw. Skalenzeile; Fehlermeldungen in einer Spalte.
    Semikolon als Trenner, damit ein deutsches Excel die Datei direkt richtig öffnet."""
    cols: list[tuple[str, callable]] = [
        ("Geändert", lambda e: time.strftime("%d.%m.%Y %H:%M", time.localtime(e["updated"])))]
    for it in items(sections):
        iid, t = it["id"], it["type"]
        if t in ("text", "grade"):
            cols.append((it["q"], lambda e, i=iid: e["answers"].get(i, "")))
        elif t == "single":
            cols.append((it["q"], lambda e, i=iid, o=it["options"]:
                         o[e["answers"][i]] if i in e["answers"] else ""))
        elif t == "scale":
            for rid, text in it["rows"]:
                cols.append((text, lambda e, i=iid, r=rid: e["answers"].get(i, {}).get(r, "")))
        elif t == "games":
            for gid, name in it["rows"]:
                for cid, label, *_ in it["cols"]:
                    cols.append((f"{name}: {label}", lambda e, i=iid, g=gid, c=cid:
                                 e["answers"].get(i, {}).get(g, {}).get(c, "")))
        elif t == "bugs":
            cols.append(("Fehler", lambda e, i=iid: " | ".join(
                " – ".join(b.get(k, "") for k in ("time", "game", "what", "happened") if b.get(k))
                for b in e["answers"].get(i, []))))
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([c[0] for c in cols])
    for e in entries:
        w.writerow([c[1](e) for c in cols])
    return "﻿" + buf.getvalue()           # BOM: Excel erkennt UTF-8 (Umlaute)
