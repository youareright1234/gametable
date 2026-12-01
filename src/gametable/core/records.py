"""Dauerhafte Rekorde je Spiel (z. B. LEDtris allein), als kleine JSON-Datei neben settings_file.

Spiele schreiben nie selbst: Sie melden GameResult.highscore, der PlayerHub ruft offer() auf.
Ohne Pfad (Tests, Entwicklung ohne settings_file) bleiben die Rekorde nur im Speicher.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


class Records:
    def __init__(self, path: str | Path | None) -> None:
        self.path = Path(path) if path else None
        self.best: dict[str, dict] = {}       # Spiel-ID → {"score": int, "name": str}
        if self.path is not None and self.path.exists():
            try:
                data = json.loads(self.path.read_text())
                self.best = {k: {"score": int(v["score"]), "name": str(v.get("name", ""))}
                             for k, v in data.items()}
            except (OSError, ValueError, TypeError, KeyError) as e:
                log.warning("Rekorde %s nicht lesbar: %s", self.path, e)

    def variants(self, game: str) -> dict[str, int]:
        """Alle Rekorde eines Spiels: Schlüssel "spiel" → Variante "", "spiel:ganz" → "ganz"."""
        out = {}
        for key, r in self.best.items():
            base, _, variant = key.partition(":")
            if base == game:
                out[variant] = r["score"]
        return out

    def get(self, game: str) -> int | None:
        r = self.best.get(game)
        return r["score"] if r else None

    def offer(self, game: str, score: int, name: str) -> bool:
        """Speichert den Wert, wenn er den Rekord schlägt. True = neuer Rekord.
        `game` darf eine Variante tragen ("ledtris:ganz")."""
        if score <= 0 or score <= (self.get(game) or 0):
            return False
        self.best[game] = {"score": score, "name": name}
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.best, indent=2))
                os.replace(tmp, self.path)
            except OSError as e:
                log.warning("Rekorde %s nicht speicherbar: %s", self.path, e)
        return True
