"""Leerlauf-Animationen und ihr Wechsler (Attract-Modus und Hintergrund der Lobby).

Welche Animationen laufen, wie lange jede bleibt und ob die Reihenfolge zufällig ist, stellt der
Admin ein (Admin-Seite → „Animationen“). Beim Wechsel wird 1 s weich übergeblendet.
"""

from __future__ import annotations

import random

from gametable.display.canvas import Canvas
from gametable.games.attract.animations import Balls, Fire, Life, Plasma, Radar, Rain, Stars

# id → (Anzeigename, Klasse). Die Reihenfolge hier ist die feste Abspielreihenfolge.
ANIMATIONS: dict[str, tuple[str, type]] = {
    "plasma": ("Farbwellen", Plasma),
    "fire": ("Feuer", Fire),
    "rain": ("Farbregen", Rain),
    "stars": ("Sternenhimmel", Stars),
    "life": ("Lebensspiel", Life),
    "radar": ("Radar", Radar),
    "balls": ("Springende Bälle", Balls),
}
CROSSFADE_S = 1.0
MIN_INTERVAL_S = 5.0


def catalog() -> list[dict]:
    return [{"id": aid, "name": name} for aid, (name, _) in ANIMATIONS.items()]


class AttractPlayer:
    def __init__(self, width: int, height: int, rng: random.Random, enabled: list[str] | None = None,
                 interval_s: float = 60.0, shuffle: bool = False,
                 lamp_columns: list[list[int]] | None = None) -> None:
        self.width, self.height, self.rng = width, height, rng
        self.lamp_columns = lamp_columns or DEFAULT_LAMP_COLUMNS
        self.enabled: list[str] = []
        self.interval_s = interval_s
        self.shuffle = shuffle
        self.configure(enabled=enabled or list(ANIMATIONS), interval_s=interval_s, shuffle=shuffle)
        self.current_id = self.enabled[0]
        self.current = self._make(self.current_id)
        self.previous = None                 # während der Überblendung
        self.fade = 1.0                      # 0 → 1: Anteil der neuen Animation
        self.elapsed = 0.0
        self._a = Canvas(width, height)
        self._b = Canvas(width, height)

    def _make(self, aid: str):
        return ANIMATIONS[aid][1](self.width, self.height, self.rng)

    def configure(self, enabled: list[str] | None = None, interval_s: float | None = None,
                  shuffle: bool | None = None) -> None:
        if enabled is not None:
            valid = [a for a in ANIMATIONS if a in enabled]   # feste Reihenfolge, Unbekanntes ignorieren
            self.enabled = valid or ["plasma"]                # nie ganz ohne Animation
        if interval_s is not None:
            self.interval_s = max(MIN_INTERVAL_S, float(interval_s))
        if shuffle is not None:
            self.shuffle = bool(shuffle)
        if getattr(self, "current_id", None) is not None and self.current_id not in self.enabled:
            self.show(self.enabled[0])

    def show(self, aid: str) -> None:
        """Sofort (mit Überblendung) zu einer Animation wechseln; die Wechselzeit beginnt neu."""
        if aid not in ANIMATIONS:
            raise ValueError(aid)
        self.previous, self.fade = self.current, 0.0
        self.current_id, self.current = aid, self._make(aid)
        self.elapsed = 0.0

    def _next_id(self) -> str:
        if self.shuffle and len(self.enabled) > 1:
            return self.rng.choice([a for a in self.enabled if a != self.current_id])
        if self.current_id in self.enabled:
            return self.enabled[(self.enabled.index(self.current_id) + 1) % len(self.enabled)]
        return self.enabled[0]

    def update(self, dt: float) -> None:
        self.elapsed += dt
        if self.elapsed >= self.interval_s and len(self.enabled) > 1:
            self.show(self._next_id())
        self.current.update(dt)
        if self.previous is not None:
            self.previous.update(dt)
            self.fade = min(1.0, self.fade + dt / CROSSFADE_S)
            if self.fade >= 1.0:
                self.previous = None

    def render(self, canvas: Canvas) -> None:
        if self.previous is None:
            self.current.render(canvas)
        else:
            self._a.clear()
            self.previous.render(self._a)
            self._b.clear()
            self.current.render(self._b)
            t = self.fade
            old, new = self._a.freeze().data, self._b.freeze().data
            canvas.load(bytes(int(o + (n - o) * t) for o, n in zip(old, new)))
        north_lamps(canvas, self.lamp_columns)

    def state(self) -> dict:
        return {"available": catalog(), "enabled": list(self.enabled), "interval_s": self.interval_s,
                "shuffle": self.shuffle, "current": self.current_id,
                "next_in_s": round(max(0.0, self.interval_s - self.elapsed)) if len(self.enabled) > 1 else None}


def north_lamps(canvas: Canvas, columns: list[list[int]]) -> None:
    """Spielerfelder setzen das Bild fort: Feld i liegt an der Nordkante über den Spalten columns[i]
    und zeigt den Mittelwert der obersten Matrixzeile darunter."""
    for number, cols in enumerate(columns, 1):
        px = [canvas.get(x, 0) for x in cols]
        canvas.lamp(number, tuple(sum(p[i] for p in px) // len(px) for i in range(3)))


# Lage der Felder 1–4 wie in config/pi.toml (lamp_columns), falls nichts übergeben wird
DEFAULT_LAMP_COLUMNS = [[0, 1], [2, 3], [10, 11], [12, 13]]

# Rückwärtskompatibel: frühere Importe von Attract bekommen die Farbwellen
Attract = Plasma
