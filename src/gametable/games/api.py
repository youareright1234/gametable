"""Schnittstelle für Spielmodule (ARCHITECTURE.md 3.2–3.5)."""

from __future__ import annotations

import logging
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal, NamedTuple, Protocol

from pydantic import BaseModel

from gametable.core.lobby import Seat
from gametable.core.seats import SeatGeometry
from gametable.display.canvas import Canvas
from gametable.display.status import StatusContent

__all__ = ["AIController", "FieldRect", "GameContext", "GameManifest", "GameModule", "GameResult",
           "PlayerSlot", "Seat", "SeatGeometry", "StatusContent", "solo_scores", "status_scores"]


class FieldRect(NamedTuple):
    w: int
    h: int
    x0: int
    y0: int


@dataclass(frozen=True)
class GameManifest:
    id: str                                          # "pong"
    name: str                                        # "Pong" (auch für die Statusanzeige)
    min_players: int                                 # inkl. KI
    max_players: int
    seats: dict[int, tuple[Seat, ...]]               # Spielerzahl → empfohlene Sitzbelegung
    supports_ai: bool
    on_disconnect: Literal["pause", "ai", "freeze"]  # Verbindungsabbruch: pausieren, KI übernimmt, weiterlaufen
    # Tischseiten: "none" = egal, Start ohne Platzwahl (seats nur intern); "choose" = der Tisch schlägt
    # seats vor, man kann tauschen; "fixed" = seats steht fest. Bei beiden bestätigen alle „Ich stehe hier“.
    seat_mode: Literal["none", "choose", "fixed"] = "choose"
    facing: Seat = "S"                               # seat_mode "none": zu dieser Seite zeigt der Countdown
    tournament: bool = False                         # 2-Spieler-Spiel: bei 3–4 Spielern Turnier jeder gegen jeden
    ranked: bool = True                              # hat Sieger und Plätze (sonst nicht im Spieleabend)
    field: tuple[int, int] | None = None             # gewünschte Spielfeldgröße; None = ganze Matrix
    field_offset: tuple[int, int] = (0, 0)           # Lage des Spielfelds in der Matrix
    tick_hz: int = 30
    controller: str = "controller/index.js"          # relativ zum Spielpaket
    settings_schema: type[BaseModel] | None = None
    description: str = ""

    def light(self) -> dict:
        """Kurzform für lobby.state."""
        return {"id": self.id, "name": self.name, "min_players": self.min_players,
                "max_players": self.max_players, "supports_ai": self.supports_ai,
                "seat_mode": self.seat_mode, "tournament": self.tournament, "ranked": self.ranked,
                "description": self.description,
                "settings": self.settings_schema.model_json_schema() if self.settings_schema else None}


@dataclass
class PlayerSlot:
    pid: str
    name: str
    color: tuple[int, int, int]
    seat: Seat
    is_ai: bool
    number: int = 1                    # Spielernummer 1–4: Spielerfeld und Position auf der Statusanzeige


@dataclass
class GameResult:
    winners: list[str]                 # pids
    text: str                          # z. B. "Anna gewinnt"
    scores: dict[str, int] = field(default_factory=dict)
    ranking: list[str] = field(default_factory=list)   # pids, bester zuerst (Platz 1, 2, …)
    highscore: int | None = None       # Punktzahl für den dauerhaften Rekord des Spiels (der Core speichert sie)
    highscore_variant: str = ""        # eigener Rekord je Variante, z. B. "ganz" (LEDtris allein auf ganzem Feld)


def status_scores(values: dict[int, object]) -> tuple[str, ...]:
    """Spielstand für StatusContent.scores: Spielernummer → Wert, nicht beteiligte Nummern bleiben leer."""
    return tuple(str(values[n]) if n in values else "" for n in (1, 2, 3, 4))


def solo_scores(number: int, score: int, best: int | None) -> tuple[str, ...]:
    """Allein: eigene Punkte, daneben der Rekord („R…“), falls es einen gibt."""
    values: dict[int, object] = {number: score}
    if best:
        rec = f"R{best}"
        values[number + 1 if number < 4 else number - 1] = rec if len(rec) <= 4 else best
    return status_scores(values)


class GameContext(Protocol):
    """Vom Core bereitgestellt. Alle Methoden legen nur in Puffer ab."""

    width: int
    height: int
    field: FieldRect
    rng: random.Random
    now: float                          # Spielzeit in s, steht während einer Pause
    records: dict[str, int]             # gespeicherte Rekorde dieses Spiels je Variante ("" = Standard)
    margin: int                         # Helligkeit für ungenutzte Matrixfläche (schwach weiß, 0 = aus)
    input_age: float                    # in on_input: so viele s ist die Eingabe schon am Server (Ticks sind 33 ms lang)

    def seat(self, pid: str) -> SeatGeometry: ...
    def sound(self, name: str, *, where: Literal["device", "phones", "both"] = "device") -> None: ...
    def vibrate(self, pid: str, pattern_ms: list[int]) -> None: ...
    def send(self, pid: str, event: str, data: dict | None = None) -> None: ...
    def broadcast(self, event: str, data: dict | None = None) -> None: ...
    def log(self) -> logging.Logger: ...


class GameModule(ABC):
    """Wird nur vom GameRunner aufgerufen, immer im Event-Loop-Thread.
    Regeln: kein I/O, kein await, kein time.time() (nur ctx.now / dt), Zufall nur über ctx.rng.
    Budget pro Tick (update + render): < 5 ms auf dem Pi 3B."""

    def __init__(self, ctx: GameContext, players: list[PlayerSlot], settings: BaseModel | None) -> None:
        self.ctx = ctx
        self.players = players
        self.settings = settings

    def start(self) -> None:
        """Nach dem Countdown."""

    @abstractmethod
    def update(self, dt: float) -> None: ...

    @abstractmethod
    def render(self, canvas: Canvas) -> None: ...

    @abstractmethod
    def result(self) -> GameResult | None: ...

    def on_input(self, pid: str, data: dict) -> None:
        pass

    def on_player_disconnected(self, pid: str) -> None:
        pass

    def on_player_reconnected(self, pid: str) -> None:
        pass

    def on_player_left(self, pid: str) -> None:
        """Nur bei Spielen ohne KI: Spieler hat den Tisch verlassen oder die Schonfrist ist abgelaufen.
        Das Spiel entscheidet, was passiert (z. B. der andere gewinnt)."""

    def player_view(self, pid: str) -> dict:
        return {}

    def status_view(self) -> StatusContent | None:
        return None

    def spectator_view(self) -> dict:
        return {}


class AIController(ABC):
    """Je ein KI-Controller pro KI-Platz. Liefert Eingaben im selben Format wie der Handy-Controller."""

    def __init__(self, pid: str, seat: SeatGeometry, difficulty: float, rng: random.Random) -> None:
        self.pid, self.seat, self.difficulty, self.rng = pid, seat, difficulty, rng

    @abstractmethod
    def think(self, game: GameModule, dt: float) -> list[dict]: ...
