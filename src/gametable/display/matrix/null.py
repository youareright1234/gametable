from __future__ import annotations

from gametable.display.matrix.api import MatrixBackend


class NullMatrixBackend(MatrixBackend):
    """Verwirft alles. Für Tests und für Betrieb ohne Anzeige."""

    def write(self, rgb: bytes) -> None:
        pass
