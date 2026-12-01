from __future__ import annotations

from gametable.display.status.api import StatusBackend


class NullStatusBackend(StatusBackend):
    """Verwirft alles. Für Tests und für Betrieb ohne Anzeige."""

    def write(self, bitmap: bytes) -> None:
        pass
