"""Leerlauf-Animationen für die 14×11-Matrix. Jede hat update(dt) und render(canvas).

Budget: ≤ 5 ms pro Frame auf dem Pi 3B (30 FPS). Farben aus Tabellen statt colorsys pro Pixel.
"""

from __future__ import annotations

import colorsys
import math
import random

from gametable.display.canvas import Canvas


class Plasma:
    """Farbwellen: Plasma-Verlauf mit Wellen aus der Tischmitte und Funkeln."""

    SPARKLE_RATE = 2.5      # neue Funken pro Sekunde
    SPARKLE_LIFE = 0.6      # Sekunden
    HUES = 256              # Auflösung der Farbtabelle (colorsys pro Pixel wäre zu langsam für den Pi)

    def __init__(self, width: int, height: int, rng: random.Random) -> None:
        self.width, self.height = width, height
        self.rng = rng
        self.t = 0.0
        self.sparkles: list[list[float]] = []   # [x, y, Restlebensdauer]
        cx, cy = (width - 1) / 2, (height - 1) / 2
        self._dist = [[math.hypot(x - cx, y - cy) for x in range(width)] for y in range(height)]
        self._palette = [colorsys.hsv_to_rgb(i / self.HUES, 1.0, 1.0) for i in range(self.HUES)]

    def update(self, dt: float) -> None:
        self.t += dt
        for s in self.sparkles:
            s[2] -= dt
        self.sparkles = [s for s in self.sparkles if s[2] > 0]
        if self.rng.random() < self.SPARKLE_RATE * dt:
            self.sparkles.append([self.rng.randrange(self.width), self.rng.randrange(self.height),
                                  self.SPARKLE_LIFE])

    def render(self, canvas: Canvas) -> None:
        t = self.t
        palette, n = self._palette, self.HUES
        sin = math.sin
        for y in range(self.height):
            row = self._dist[y]
            for x in range(self.width):
                d = row[x]
                hue = x * 0.04 + y * 0.03 + t * 0.06 + 0.08 * sin(t * 0.7 + d * 0.5)
                r, g, b = palette[int(hue * n) % n]
                v = 255 * (0.35 + 0.65 * (0.5 + 0.5 * sin(d * 0.9 - t * 2.0)) ** 2)
                canvas.set(x, y, (int(r * v), int(g * v), int(b * v)))
        for x, y, life in self.sparkles:
            a = life / self.SPARKLE_LIFE
            r, g, b = canvas.get(int(x), int(y))
            canvas.set(int(x), int(y), (int(r + (255 - r) * a), int(g + (255 - g) * a), int(b + (255 - b) * a)))


def _hue_table(n: int = 256) -> list[tuple[float, float, float]]:
    return [colorsys.hsv_to_rgb(i / n, 1.0, 1.0) for i in range(n)]


def _scale(rgb: tuple[float, float, float], v: float) -> tuple[int, int, int]:
    return int(rgb[0] * v), int(rgb[1] * v), int(rgb[2] * v)


class Fire:
    """Feuer: Glut an der Südkante, Hitze steigt nach Norden auf und kühlt ab."""

    COOLING = 0.055

    def __init__(self, width: int, height: int, rng: random.Random) -> None:
        self.width, self.height, self.rng = width, height, rng
        self.heat = [[0.0] * width for _ in range(height + 2)]   # 2 unsichtbare Glut-Zeilen unten
        # Farbverlauf schwarz → rot → orange → gelb → weißlich
        self.palette = []
        for i in range(64):
            t = i / 63
            self.palette.append((int(255 * min(1, t * 2.2)), int(255 * max(0, min(1, (t - 0.35) * 1.9))),
                                 int(200 * max(0, t - 0.8) * 5)))
        self._acc = 0.0

    def update(self, dt: float) -> None:
        self._acc += dt
        while self._acc >= 1 / 20:                 # 20 Simulationsschritte pro Sekunde
            self._acc -= 1 / 20
            w, h, heat, rnd = self.width, self.height, self.heat, self.rng.random
            for row in (h, h + 1):
                for x in range(w):
                    heat[row][x] = 0.6 + 0.4 * rnd() if rnd() < 0.7 else heat[row][x] * 0.5
            for y in range(h):
                below, below2 = heat[y + 1], heat[y + 2]
                for x in range(w):
                    s = below[x - 1 if x else x] + below[x] + below[x + 1 if x < w - 1 else x] + below2[x]
                    heat[y][x] = max(0.0, s / 4.0 - self.COOLING * (1 + rnd()))

    def render(self, canvas: Canvas) -> None:
        pal = self.palette
        for y in range(self.height):
            row = self.heat[y]
            for x in range(self.width):
                canvas.set(x, y, pal[min(63, int(row[x] * 63))])


class Rain:
    """Farbregen: Tropfen in wechselnden Farben fallen von Nord nach Süd und ziehen eine Spur."""

    def __init__(self, width: int, height: int, rng: random.Random) -> None:
        self.width, self.height, self.rng = width, height, rng
        self.drops: list[list[float]] = []          # [x, y, Geschwindigkeit, Farbton]
        self.hues = _hue_table()
        self.t = 0.0

    def update(self, dt: float) -> None:
        self.t += dt
        for d in self.drops:
            d[1] += d[2] * dt
        self.drops = [d for d in self.drops if d[1] - 4 < self.height]
        while len(self.drops) < 9 and self.rng.random() < 0.5:
            self.drops.append([self.rng.randrange(self.width), -1.0, self.rng.uniform(4, 9),
                               (self.t * 0.05 + self.rng.uniform(0, 0.25)) % 1.0])

    def render(self, canvas: Canvas) -> None:
        for x, y, _, hue in self.drops:
            base = self.hues[int(hue * 255)]
            head = int(y)
            for i, v in enumerate((1.0, 0.45, 0.2, 0.08)):
                canvas.set(int(x), head - i, _scale(base, 255 * v) if i else (230, 230, 255))


class Stars:
    """Sternenhimmel: funkelnde Sterne auf dunklem Blau, ab und zu eine Sternschnuppe."""

    def __init__(self, width: int, height: int, rng: random.Random) -> None:
        self.width, self.height, self.rng = width, height, rng
        cells = [(x, y) for y in range(height) for x in range(width)]
        rng.shuffle(cells)
        self.stars = [(x, y, rng.uniform(0, math.tau), rng.uniform(0.6, 2.2)) for x, y in cells[:28]]
        self.t = 0.0
        self.comet: list[float] | None = None        # [x, y, vx, vy]

    def update(self, dt: float) -> None:
        self.t += dt
        if self.comet is None and self.rng.random() < 0.25 * dt:
            from_left = self.rng.random() < 0.5
            self.comet = [-1.0 if from_left else self.width, self.rng.uniform(0, 4),
                          12.0 if from_left else -12.0, 5.0]
        if self.comet is not None:
            self.comet[0] += self.comet[2] * dt
            self.comet[1] += self.comet[3] * dt
            if not (-4 <= self.comet[0] <= self.width + 4 and self.comet[1] <= self.height + 2):
                self.comet = None

    def render(self, canvas: Canvas) -> None:
        canvas.clear((0, 0, 8))
        for x, y, phase, speed in self.stars:
            v = 0.15 + 0.85 * (0.5 + 0.5 * math.sin(self.t * speed + phase)) ** 3
            canvas.set(x, y, (int(200 * v), int(200 * v), int(255 * v)))
        if self.comet is not None:
            x, y, vx, vy = self.comet
            n = math.hypot(vx, vy)
            for i, v in enumerate((1.0, 0.5, 0.25, 0.1)):
                canvas.set(round(x - vx / n * i), round(y - vy / n * i), (int(255 * v), int(220 * v), int(150 * v)))


class Life:
    """Lebensspiel (Conway) auf dem Torus: Farbe zeigt das Alter der Zellen; stirbt es aus, neu gesät."""

    STEP_S = 0.3

    def __init__(self, width: int, height: int, rng: random.Random) -> None:
        self.width, self.height, self.rng = width, height, rng
        self.age = [[0] * width for _ in range(height)]
        self.fade = [[0.0] * width for _ in range(height)]
        self.hues = _hue_table()
        self.history: list[int] = []
        self._acc = 0.0
        self._seed()

    def _seed(self) -> None:
        for y in range(self.height):
            for x in range(self.width):
                self.age[y][x] = 1 if self.rng.random() < 0.33 else 0
        self.history.clear()

    def update(self, dt: float) -> None:
        for row in self.fade:
            for x in range(self.width):
                row[x] = max(0.0, row[x] - dt * 2)
        self._acc += dt
        if self._acc < self.STEP_S:
            return
        self._acc = 0.0
        w, h, age = self.width, self.height, self.age
        new = [[0] * w for _ in range(h)]
        alive = 0
        for y in range(h):
            for x in range(w):
                n = sum(1 for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                        if (dx or dy) and age[(y + dy) % h][(x + dx) % w])
                if age[y][x] and n in (2, 3):
                    new[y][x] = age[y][x] + 1
                elif not age[y][x] and n == 3:
                    new[y][x] = 1
                elif age[y][x]:
                    self.fade[y][x] = 1.0          # gestorbene Zelle glimmt nach
                alive += new[y][x] > 0
        self.age = new
        key = hash(tuple(tuple(v > 0 for v in row) for row in new))
        self.history.append(key)
        self.history = self.history[-8:]
        if alive < 5 or self.history.count(key) > 2:     # ausgestorben oder im Kreis
            self._seed()

    def render(self, canvas: Canvas) -> None:
        for y in range(self.height):
            for x in range(self.width):
                a = self.age[y][x]
                if a:
                    canvas.set(x, y, _scale(self.hues[min(200, (a - 1) * 18)], 255))
                elif self.fade[y][x] > 0:
                    v = int(60 * self.fade[y][x])
                    canvas.set(x, y, (v, 0, v))


class Radar:
    """Radar: ein Strahl kreist um die Tischmitte, getroffene Punkte leuchten kurz auf."""

    SPEED = 1.6      # rad/s

    def __init__(self, width: int, height: int, rng: random.Random) -> None:
        self.width, self.height, self.rng = width, height, rng
        self.cx, self.cy = (width - 1) / 2, (height - 1) / 2
        self.cells = [(x, y, math.atan2(y - self.cy, x - self.cx), math.hypot(x - self.cx, y - self.cy))
                      for y in range(height) for x in range(width)]
        self.angle = 0.0
        self.blips: dict[tuple[int, int], float] = {}
        self.targets = [(rng.randrange(width), rng.randrange(height)) for _ in range(4)]

    def update(self, dt: float) -> None:
        prev = self.angle
        self.angle = (self.angle + self.SPEED * dt) % math.tau
        for k in list(self.blips):
            self.blips[k] -= dt * 0.7
            if self.blips[k] <= 0:
                del self.blips[k]
        for i, (x, y) in enumerate(self.targets):
            a = math.atan2(y - self.cy, x - self.cx) % math.tau
            if (prev <= a < self.angle) or (self.angle < prev and (a >= prev or a < self.angle)):
                self.blips[(x, y)] = 1.0
                if self.rng.random() < 0.3:          # Ziele wandern langsam
                    self.targets[i] = (self.rng.randrange(self.width), self.rng.randrange(self.height))

    def render(self, canvas: Canvas) -> None:
        for x, y, a, d in self.cells:
            behind = (self.angle - a) % math.tau      # wie weit der Strahl schon vorbei ist
            v = max(0.0, 1 - behind / 1.6) ** 2
            ring = 0.12 if abs(d - 3) < 0.5 or abs(d - 6) < 0.5 else 0.0
            canvas.set(x, y, (0, int(255 * v * 0.9 + 255 * ring * 0.4), int(80 * v + 40 * ring)))
        for (x, y), v in self.blips.items():
            canvas.set(x, y, (int(255 * v), int(200 * v), 0))


class Balls:
    """Springende Bälle: bunte Kugeln prallen an den Kanten ab und ziehen leuchtende Spuren."""

    def __init__(self, width: int, height: int, rng: random.Random) -> None:
        self.width, self.height, self.rng = width, height, rng
        hues = _hue_table()
        self.balls = []
        for i in range(4):
            speed, ang = rng.uniform(4, 7), rng.uniform(0, math.tau)
            self.balls.append([rng.uniform(1, width - 1), rng.uniform(1, height - 1),
                               speed * math.cos(ang), speed * math.sin(ang), hues[(i * 64 + 20) % 256]])
        self.trail = [[[0.0, 0.0, 0.0] for _ in range(width)] for _ in range(height)]

    def update(self, dt: float) -> None:
        decay = max(0.0, 1 - dt * 4)
        for row in self.trail:
            for px in row:
                px[0] *= decay
                px[1] *= decay
                px[2] *= decay
        for b in self.balls:
            b[0] += b[2] * dt
            b[1] += b[3] * dt
            if not 0 <= b[0] < self.width:
                b[2] = -b[2]
                b[0] = min(max(b[0], 0), self.width - 0.01)
            if not 0 <= b[1] < self.height:
                b[3] = -b[3]
                b[1] = min(max(b[1], 0), self.height - 0.01)
            px = self.trail[int(b[1])][int(b[0])]
            r, g, bl = b[4]
            px[0], px[1], px[2] = max(px[0], r * 140), max(px[1], g * 140), max(px[2], bl * 140)

    def render(self, canvas: Canvas) -> None:
        for y, row in enumerate(self.trail):
            for x, (r, g, b) in enumerate(row):
                if r or g or b:
                    canvas.set(x, y, (int(r), int(g), int(b)))
        for x, y, _, _, rgb in self.balls:
            canvas.set(int(x), int(y), _scale(rgb, 255))
