"""Bewertungsbogen: Prüfung der Antworten, Speicherung je Handy, CSV."""

import csv
import io
import json

from gametable.core import feedback
from gametable.core.feedback import FeedbackStore, clean, form, to_csv

GAMES = [("ledtris", "LEDtris"), ("snake", "Snake")]
FID = "A" * 22


def test_question_ids_are_unique():
    ids = [it["id"] for it in feedback.items(form(GAMES))]
    assert len(ids) == len(set(ids))


def test_clean_keeps_valid_and_drops_the_rest():
    s = form(GAMES)
    raw = {
        "name": "  Anna  ", "typ": 1, "handy": 9, "note": 7, "oft": True,
        "schritte": {"qr": 5, "wlan": 0, "erfunden": 3},
        "spiele": {"snake": {"spass": 4, "regeln": "5"}, "tetris": {"spass": 5}, "ledtris": {}},
        "bugs": [{"what": "Pause getippt", "happened": "", "game": "Snake", "time": "20:15", "x": "y"}, {"time": "20:16"}, "kaputt"],
        "zauber": "x" * 5000, "unbekannt": "weg",
    }
    a = clean(s, raw)
    assert a["name"] == "Anna" and a["typ"] == 1
    assert "handy" not in a and "note" not in a and "oft" not in a and "unbekannt" not in a
    assert a["schritte"] == {"qr": 5}
    assert a["spiele"] == {"snake": {"spass": 4}}
    assert a["bugs"] == [{"what": "Pause getippt", "game": "Snake", "time": "20:15"}]   # leere Meldung fällt weg
    assert len(a["zauber"]) == feedback.MAX_TEXT
    assert clean(s, "kein dict") == {}


def test_store_overwrites_per_phone_and_persists(tmp_path):
    t = [1000]
    path = tmp_path / "feedback.json"
    st = FeedbackStore(path, clock=lambda: t[0])
    assert st.put(FID, {"typ": 0}) and st.get(FID) == {"typ": 0}
    t[0] = 2000
    assert st.put(FID, {"typ": 2})
    assert st.entries[FID] == {"created": 1000, "updated": 2000, "answers": {"typ": 2}}
    assert not st.put("zu-kurz", {})
    again = FeedbackStore(path)
    assert again.get(FID) == {"typ": 2}
    assert again.clear() == 1 and FeedbackStore(path).entries == {}


def test_store_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(feedback, "MAX_ENTRIES", 2)
    st = FeedbackStore(None)
    assert st.put("a" * 16, {}) and st.put("b" * 16, {})
    assert not st.put("c" * 16, {})
    assert st.put("a" * 16, {"typ": 1})              # vorhandener Bogen darf weiter geändert werden


def test_broken_file_is_ignored(tmp_path):
    p = tmp_path / "feedback.json"
    p.write_text("{kaputt")
    assert FeedbackStore(p).entries == {}


def test_csv_has_one_row_per_sheet_and_readable_answers():
    s = form(GAMES)
    entries = [{"id": FID, "created": 0, "updated": 0, "answers": clean(s, {
        "typ": 0, "note": 2, "schritte": {"qr": 4}, "spiele": {"snake": {"spass": 5}},
        "bugs": [{"what": "Tippen", "happened": "Hänger", "game": "Snake", "time": "21:00"}], "bestes": "Die Lichter"})}]
    text = to_csv(s, entries)
    assert text.startswith("﻿")
    rows = list(csv.reader(io.StringIO(text[1:]), delimiter=";"))
    assert len(rows) == 2
    row = dict(zip(rows[0], rows[1]))
    assert row["Was für ein Spielertyp bist du?"].startswith("Ehrgeizig")
    assert row["QR-Code scannen und Seite öffnen"] == "4"
    assert row["Snake: Spaß"] == "5" and row["LEDtris: Spaß"] == ""
    assert row["Deine Schulnote für den GameTable heute"] == "2"
    assert row["Fehler"] == "21:00 – Snake – Tippen – Hänger"
    json.dumps(s)                                      # Fragen lassen sich als JSON ausliefern
