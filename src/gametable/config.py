"""Konfiguration: TOML laden (tomllib) und mit pydantic prüfen.

Unbekannte Schlüssel sind ein Fehler, damit Tippfehler in der Konfiguration sofort auffallen.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ENV_VAR = "GAMETABLE_CONFIG"
DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "dev.toml"


class ConfigError(Exception):
    pass


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MatrixConfig(_Section):
    backends: list[Literal["sim", "null", "ws281x"]] = ["sim"]
    width: int = Field(14, ge=1, le=64)
    height: int = Field(11, ge=1, le=64)
    serpentine: Literal["rows", "cols", "none"] = "rows"
    origin: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_left"
    brightness: float = Field(0.3, ge=0.0, le=1.0)
    max_brightness: float = Field(0.8, ge=0.0, le=1.0)
    gamma: float = Field(2.2, ge=1.0, le=3.0)
    power_budget_a: float = Field(5.0, gt=0)
    spi_device: str = "/dev/spidev0.0"
    color_order: str = "GRB"
    spi_bits: Literal[3, 4] = 4
    reset_us: int = Field(300, ge=50)
    # Spielerfelder an der Nordkante: hängen als LED-Paare hinter der letzten Matrix-LED in der Kette.
    # Feld 1–4 von links nach rechts (so wie man die Statusanzeige liest) gehört zur Spielernummer 1–4.
    lamp_seats: list[str] | None = None   # veraltet, wird ignoriert: alte /etc/gametable/config.toml startet weiter
    lamp_chain: list[int] = [0, 1, 2, 3]   # Paar i der Kette liegt an Position lamp_chain[i] (0 = links)
    lamp_leds: int = Field(2, ge=0, le=8)   # LEDs je Feld, 0 = keine Felder verbaut
    # Matrixspalten an der Nordkante, über denen die Felder liegen (je Position von links) – für den Leerlauf
    lamp_columns: list[list[int]] = [[0, 1], [2, 3], [10, 11], [12, 13]]
    margin: int = Field(60, ge=0, le=255)   # Helligkeit der ungenutzten Matrixfläche neben dem Spielfeld

    @model_validator(mode="after")
    def _check(self) -> MatrixConfig:
        if sorted(self.color_order.upper()) != ["B", "G", "R"]:
            raise ValueError("color_order muss aus R, G und B bestehen, z. B. GRB")
        if sorted(self.lamp_chain) != [0, 1, 2, 3]:
            raise ValueError("lamp_chain muss 0, 1, 2 und 3 je einmal enthalten")
        if len(self.lamp_columns) != 4 or not all(cols and all(0 <= c < self.width for c in cols)
                                                  for cols in self.lamp_columns):
            raise ValueError("lamp_columns braucht 4 nicht leere Spaltenlisten innerhalb der Matrixbreite")
        if self.brightness > self.max_brightness:
            raise ValueError("brightness darf nicht größer als max_brightness sein")
        return self


class StatusConfig(_Section):
    backends: list[Literal["sim", "null", "max7219"]] = ["sim"]
    spi_port: int = 1
    spi_device: int = 0
    speed_hz: int = Field(1_000_000, ge=100_000, le=10_000_000)
    cascaded: int = Field(4, ge=1)
    # Ausrichtung wie tools/status_test.py (--rotate/--mirror/--reverse), mit "orient" bestimmen
    rotate: Literal[0, 90, 180, 270] = 0
    mirror: bool = False
    reverse: bool = False
    flip: bool = False                     # ganze Anzeige 180° (lesbar von der Gegenseite)
    contrast: int = Field(2, ge=0, le=15)
    fps: int = Field(20, ge=1, le=60)


class AudioConfig(_Section):
    backends: list[Literal["null", "sim", "device"]] = ["null"]
    alsa_device: str = "Headphones"                 # Teil des SDL-Gerätenamens (bcm2835 Headphones)
    buffer: int = Field(512, ge=128, le=8192)       # kleiner Puffer = geringe Latenz
    volume: float = Field(0.8, ge=0.0, le=1.0)


class NetdConfig(_Section):
    # socket = netd-Dienst, fake = Simulation im core, off = keine Netzwerk-Verwaltung (Standard, sicher)
    mode: Literal["socket", "fake", "off"] = "off"
    socket: str = "/run/gametable/netd.sock"
    ap_ssid: str = Field("GameTable", min_length=1, max_length=32)   # muss zum gedruckten QR-Code passen
    connect_timeout_s: float = Field(30.0, gt=0)
    lost_timeout_s: float = Field(20.0, gt=0)


class AdminConfig(_Section):
    pin: str | None = Field(None, pattern=r"^[0-9]{4}$")   # feste PIN; leer = wird bei Bedarf angezeigt
    pin_show_s: float = Field(60.0, gt=0)                  # so lange steht die PIN auf der Statusanzeige
    session_min: float = Field(30.0, gt=0)                 # Admin-Anmeldung gilt so lange
    power: Literal["systemctl", "simulate"] = "simulate"   # simulate: Ausschalten nur protokollieren
    settings_file: str | None = None                       # Helligkeit/Lautstärke dauerhaft speichern


class LobbyConfig(_Section):
    grace_s: float = Field(60.0, ge=0)            # so lange wartet ein laufendes Spiel auf einen Getrennten
    lobby_grace_s: float = Field(900.0, ge=0)     # so lange bleibt ein Getrennter in der Lobby (Nummer, Farbe)
    heartbeat_timeout_s: float = Field(6.0, gt=0)  # ohne Nachricht so lange → Verbindung gilt als getrennt
    max_spectators: int = Field(8, ge=0)


class AttractConfig(_Section):
    # Animationen im Leerlauf und hinter der Lobby; Admin-Seite überschreibt (gespeichert in settings_file)
    enabled: list[str] = ["plasma", "fire", "rain", "stars", "life", "radar", "balls"]
    interval_s: float = Field(60.0, ge=5)
    shuffle: bool = False


class DemoConfig(_Section):
    # Spiele-Demo, wenn niemand am Tisch ist; Admin-Seite überschreibt (gespeichert in settings_file)
    enabled: bool = True
    wait_min: float = Field(15.0, ge=1, le=240)   # so lange muss der Tisch leer stehen
    duration_s: float = Field(45.0, ge=5)         # Dauer je Spiel
    gap_s: float = Field(60.0, ge=0)              # Animationen zwischen zwei Spielen


class WebConfig(_Section):
    host: str = "0.0.0.0"
    port: int = Field(8000, ge=1, le=65535)


class Config(_Section):
    matrix: MatrixConfig = MatrixConfig()
    status: StatusConfig = StatusConfig()
    audio: AudioConfig = AudioConfig()
    netd: NetdConfig = NetdConfig()
    lobby: LobbyConfig = LobbyConfig()
    admin: AdminConfig = AdminConfig()
    attract: AttractConfig = AttractConfig()
    demo: DemoConfig = DemoConfig()
    web: WebConfig = WebConfig()


def config_path() -> Path:
    """Pfad aus der Umgebungsvariable GAMETABLE_CONFIG, sonst config/dev.toml."""
    return Path(os.environ.get(ENV_VAR, DEFAULT_PATH))


def load_config(path: str | Path | None = None) -> Config:
    path = Path(path) if path is not None else config_path()
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise ConfigError(f"Konfigurationsdatei {path} fehlt") from None
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None
    try:
        return Config.model_validate(data)
    except ValidationError as e:
        raise ConfigError(f"{path}:\n{e}") from None
