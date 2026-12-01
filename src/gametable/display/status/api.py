"""StatusBackend (blockierendes Schreiben) und StatusContent (was angezeigt werden soll)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

WIDTH, HEIGHT = 32, 8
BITMAP_BYTES = WIDTH * HEIGHT // 8


class StatusBackend(ABC):
    """Blockierend; nur aus dem StatusService-Thread."""

    width: int = WIDTH
    height: int = HEIGHT

    def open(self) -> None:
        pass

    @abstractmethod
    def write(self, bitmap: bytes) -> None:
        """32×8 Bit, zeilenweise gepackt (32 Bytes), MSB = linkes Pixel."""

    def set_contrast(self, level: int) -> None:
        pass

    def close(self) -> None:
        pass


@dataclass(frozen=True)
class StatusContent:
    kind: Literal["text", "scroll", "scores", "bitmap"]
    text: str | None = None
    scores: tuple[str, ...] | None = None       # je Spielernummer 1–4, angeordnet wie die Spielerfelder;
    #                                             "" = Nummer nicht im Spiel → die übrigen teilen sich die Breite
    bar: float | None = None                    # 0…1: Balken in der untersten Zeile (z. B. Restzeit)
    bitmap: bytes | None = None
    scroll_speed: float = 20.0                  # px/s
