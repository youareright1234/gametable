"""Findet alle Spiele unter gametable.games.* (Unterpakete mit MANIFEST und create)."""

from __future__ import annotations

import importlib
import logging
import pkgutil
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import gametable.games as games_pkg
from gametable.games.api import GameManifest

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class GameEntry:
    manifest: GameManifest
    module: ModuleType

    @property
    def path(self) -> Path:
        return Path(self.module.__file__).parent

    @property
    def controller_dir(self) -> Path:
        return self.path / Path(self.manifest.controller).parent

    @property
    def controller_url(self) -> str:
        return f"/games/{self.manifest.id}/{self.manifest.controller}"


def discover() -> dict[str, GameEntry]:
    found: dict[str, GameEntry] = {}
    for info in pkgutil.iter_modules(games_pkg.__path__):
        if not info.ispkg:
            continue
        module = importlib.import_module(f"{games_pkg.__name__}.{info.name}")
        manifest = getattr(module, "MANIFEST", None)
        if not isinstance(manifest, GameManifest) or not hasattr(module, "create"):
            continue   # z. B. attract: kein spielbares Spiel
        if manifest.id in found:
            log.warning("Spiel-ID %s doppelt, ignoriere %s", manifest.id, module.__name__)
            continue
        found[manifest.id] = GameEntry(manifest, module)
    log.info("Spiele gefunden: %s", ", ".join(found) or "keine")
    return found
