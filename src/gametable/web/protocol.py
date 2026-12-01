"""Pydantic-Modelle der WebSocket-Nachrichten (Client → Server), siehe ARCHITECTURE.md 5.3."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

PROTO = 2

__all__ = ["PROTO", "Envelope", "MODELS", "ValidationError"]


class _Msg(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Envelope(_Msg):
    t: str
    d: dict[str, Any] = Field(default_factory=dict)
    id: int | str | None = None


class Hello(_Msg):
    proto: int
    token: str | None = None
    name: str | None = None
    color: str | None = None
    resume: str | None = None       # ohne Token: „Weiter als …“ auf der Startseite (pid aus /api/table)


class SwapAnswer(_Msg):
    pid: str                        # wer gefragt hat
    accept: bool


class Ping(_Msg):
    c: float


class SetName(_Msg):
    name: str = Field(max_length=100)


class SetColor(_Msg):
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class SetNumber(_Msg):
    number: int


class EveningStart(_Msg):
    games: list[str] = Field(min_length=1, max_length=10)


class PickSeat(_Msg):
    seat: str


class SelectGame(_Msg):
    game: str
    settings: dict[str, Any] | None = None


class SetAI(_Msg):
    number: int
    enabled: bool
    difficulty: float = 0.5


class SetHost(_Msg):
    pid: str


class Empty(_Msg):
    pass


MODELS: dict[str, type[_Msg]] = {
    "hello": Hello,
    "ping": Ping,
    "lobby.set_name": SetName,
    "lobby.set_color": SetColor,
    "lobby.set_number": SetNumber,
    "lobby.swap": SetNumber,        # mit dem Menschen auf dieser Nummer tauschen (Spielleiter: sofort, sonst Anfrage)
    "lobby.swap_answer": SwapAnswer,
    "lobby.select_game": SelectGame,
    "lobby.set_ai": SetAI,
    "lobby.set_host": SetHost,
    "lobby.leave": Empty,
    "lobby.kick": SetHost,          # {pid}
    "lobby.start": Empty,
    "game.pause": Empty,
    "game.quit": Empty,
    "evening.start": EveningStart,   # Spieleabend: diese Spiele nacheinander (Spielleiter)
    "evening.next": Empty,           # nächstes Spiel des Abends starten
    "evening.end": Empty,            # Abend beenden
    "seat.pick": PickSeat,          # Platzwahl: auf diese Tischseite wechseln
    "seat.confirm": Empty,          # Platzwahl: „Ich stehe hier“
    "seat.cancel": Empty,           # Platzwahl abbrechen, zurück in die Lobby (Spielleiter)
    "tour.ready": Empty,            # Turnier: ich stehe an meinem Platz für die nächste Partie
}
