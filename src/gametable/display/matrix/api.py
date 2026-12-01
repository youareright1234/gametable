"""MatrixBackend (blockierendes Schreiben auf ein Gerät) und MatrixOutput (Thread mit Mailbox)."""

from __future__ import annotations

import logging
import statistics
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass

from gametable.core.mailbox import Mailbox
from gametable.display.canvas import Frame

log = logging.getLogger(__name__)

MA_PER_CHANNEL = 20.0   # grobe Schätzung: mA pro Farbkanal bei Wert 255 (wie tools/led_test.py)


class MatrixBackend(ABC):
    """Blockierend; wird nur aus dem MatrixOutput-Thread aufgerufen."""

    #: True: bekommt Helligkeit, Gamma und Strombegrenzung angewendet (echte LEDs).
    #: False: bekommt den unveränderten Frame (Simulator, damit er nicht abgedunkelt erscheint).
    physical: bool = True

    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height

    def open(self) -> None:
        pass

    @abstractmethod
    def write(self, rgb: bytes) -> None:
        """W*H*3 Bytes, logische Reihenfolge (zeilenweise, (0,0) zuerst), danach LAMP_BYTES
        für die Spielerfelder 1–4."""

    def close(self) -> None:
        """Hardware: alle LEDs aus."""


@dataclass(frozen=True)
class OutputStats:
    fps: float
    frames: int
    dropped: int
    write_ms: float
    limited: int   # Frames, die der Strombegrenzer heruntergeregelt hat
    input_to_led_ms: dict[str, float] | None = None   # Eingabe am Server → LED geschrieben (p50/p95/max)


def _lut(brightness: float, gamma: float) -> bytes:
    return bytes(round((v / 255) ** gamma * 255 * brightness) for v in range(256))


class MatrixOutput:
    """Für den Game-Loop. show() ist nicht-blockierend; geschrieben wird im eigenen Thread."""

    def __init__(self, backends: list[MatrixBackend], brightness: float, max_brightness: float,
                 gamma: float, power_budget_a: float) -> None:
        self.backends = backends
        self.max_brightness = max_brightness
        self.gamma = gamma
        self.power_budget_ma = power_budget_a * 1000
        self._mailbox: Mailbox[Frame] = Mailbox()
        self._thread: threading.Thread | None = None
        self._frames = self._dropped = self._limited = 0
        self._write_ms = 0.0
        self._fps = 0.0
        self._latency: deque[float] = deque(maxlen=300)
        self.set_brightness(brightness)

    # --- API für den Event-Loop ---------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="MatrixOutput", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._mailbox.close()
        if self._thread:
            self._thread.join(timeout=2)

    def show(self, frame: Frame) -> None:
        """Mailbox mit einem Platz; ein älterer, noch nicht geschriebener Frame wird verworfen."""
        if self._mailbox.put(frame):
            self._dropped += 1

    def set_brightness(self, value: float) -> None:
        """Geklemmt auf 0 … max_brightness. Kein Spiel kann die Obergrenze überschreiten."""
        self.brightness = max(0.0, min(self.max_brightness, value))
        self._lut = _lut(self.brightness, self.gamma)   # Zuweisung ist atomar, kein Lock nötig

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def stats(self) -> OutputStats:
        lat = None
        if len(self._latency) >= 2:
            ordered = sorted(self._latency)
            lat = {"p50": round(statistics.median(ordered), 1),
                   "p95": round(ordered[int(len(ordered) * 0.95) - 1], 1),
                   "max": round(ordered[-1], 1), "n": len(ordered)}
        return OutputStats(round(self._fps, 1), self._frames, self._dropped,
                           round(self._write_ms, 2), self._limited, lat)

    # --- Thread -----------------------------------------------------------------
    def physical_bytes(self, frame: Frame) -> bytes:
        """Helligkeit + Gamma über eine Tabelle, danach Strombegrenzung (Matrix und Felder zusammen)."""
        data = (frame.data + frame.lamps).translate(self._lut)
        ma = sum(data) / 255 * MA_PER_CHANNEL
        if ma > self.power_budget_ma:
            scale = self.power_budget_ma / ma
            data = data.translate(bytes(int(v * scale) for v in range(256)))
            self._limited += 1
        return data

    def _run(self) -> None:
        for b in list(self.backends):
            try:
                b.open()
            except Exception:
                log.exception("Matrix-Backend %s lässt sich nicht öffnen – läuft ohne weiter", type(b).__name__)
                self.backends.remove(b)
        window_start, window_frames = time.monotonic(), 0
        try:
            while not self._mailbox.closed:
                frame = self._mailbox.get(timeout=0.5)
                if frame is None:
                    continue
                t0 = time.perf_counter()
                physical = None
                for b in self.backends:
                    try:
                        if b.physical:
                            physical = physical or self.physical_bytes(frame)
                            b.write(physical)
                        else:
                            b.write(frame.data + frame.lamps)
                    except Exception:
                        log.exception("Matrix-Backend %s: Schreiben fehlgeschlagen", type(b).__name__)
                self._write_ms = (time.perf_counter() - t0) * 1000
                if frame.stamp:
                    self._latency.append((time.monotonic() - frame.stamp) * 1000)
                self._frames += 1
                window_frames += 1
                now = time.monotonic()
                if now - window_start >= 1.0:
                    self._fps = window_frames / (now - window_start)
                    window_start, window_frames = now, 0
        finally:
            for b in self.backends:
                try:
                    b.close()
                except Exception:
                    log.exception("Matrix-Backend %s: Schließen fehlgeschlagen", type(b).__name__)
