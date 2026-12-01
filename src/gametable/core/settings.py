"""Im Betrieb geänderte Einstellungen (Helligkeit, Lautstärke), die einen Neustart überleben.

Liegen als kleine JSON-Datei außerhalb der Konfiguration (z. B. /var/lib/gametable/settings.json),
damit /etc/gametable/config.toml unverändert bleibt. Ohne Pfad wird nichts gespeichert.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

KEYS = {"brightness": float, "status_contrast": int, "volume": float,
        "attract_enabled": lambda v: [str(x) for x in v], "attract_interval_s": float, "attract_shuffle": bool,
        "demo_enabled": bool, "demo_wait_min": float}


class RuntimeSettings:
    def __init__(self, path: str | None) -> None:
        self.path = Path(path) if path else None
        self.values: dict[str, float | int] = {}
        self.load()

    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
            self.values = {k: KEYS[k](v) for k, v in data.items() if k in KEYS}
        except (OSError, ValueError, TypeError) as e:
            log.warning("Einstellungen %s nicht lesbar: %s", self.path, e)

    def get(self, key: str, default):
        return self.values.get(key, default)

    def set(self, key: str, value) -> None:
        self.values[key] = KEYS[key](value)
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.values, indent=2))
            os.replace(tmp, self.path)          # nie eine halb geschriebene Datei
        except OSError as e:
            log.warning("Einstellungen %s nicht speicherbar: %s", self.path, e)
