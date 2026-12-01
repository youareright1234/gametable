"""AudioBackend (blockierend) und AudioService (eigener Thread, nicht-blockierend), ARCHITECTURE.md 4.3.

Klangnamen haben die Form "<bereich>/<name>": "core/countdown" liegt in web/static/sounds,
"pong/hit" in games/pong/sounds. Daraus ergibt sich auch die URL für Simulator und Handys.
"""

from __future__ import annotations

import logging
import queue
import threading
from abc import ABC, abstractmethod
from pathlib import Path

log = logging.getLogger(__name__)

QUEUE_SIZE = 32


def sound_url(name: str) -> str:
    area, _, sound = name.partition("/")
    return f"/static/sounds/{sound}.wav" if area == "core" else f"/games/{area}/sounds/{sound}.wav"


class AudioBackend(ABC):
    """Blockierend; nur aus dem AudioService-Thread."""

    def open(self) -> None:
        pass

    @abstractmethod
    def load(self, name: str, path: Path) -> None: ...

    @abstractmethod
    def play(self, name: str, volume: float) -> None: ...

    def close(self) -> None:
        pass


class AudioService:
    """play() legt nur in eine Queue; bei Überlauf wird der Klang verworfen statt zu warten."""

    def __init__(self, backends: list[AudioBackend], volume: float = 1.0) -> None:
        self.backends = backends
        self.volume = volume
        self._queue: queue.Queue[tuple[str, str, object] | None] = queue.Queue(QUEUE_SIZE)
        self._thread: threading.Thread | None = None
        self.dropped = 0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="AudioService", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        try:
            self._queue.put(None, timeout=1)
        except queue.Full:
            pass
        if self._thread:
            self._thread.join(timeout=2)

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def load(self, name: str, path: Path) -> None:
        self._put(("load", name, path), block=True)   # nur beim Start / Spielbeginn

    def load_dir(self, area: str, directory: Path) -> None:
        """Alle *.wav eines Ordners als "<area>/<dateiname>" laden."""
        if directory.is_dir():
            for path in sorted(directory.glob("*.wav")):
                self.load(f"{area}/{path.stem}", path)

    def play(self, name: str, volume: float = 1.0) -> None:
        self._put(("play", name, volume), block=False)

    def _put(self, item: tuple[str, str, object], block: bool) -> None:
        try:
            self._queue.put(item, block=block, timeout=1 if block else None)
        except queue.Full:
            self.dropped += 1

    def _run(self) -> None:
        for b in list(self.backends):
            try:
                b.open()
            except Exception:
                log.exception("Audio-Backend %s lässt sich nicht öffnen – ohne Ton weiter", type(b).__name__)
                self.backends.remove(b)
        try:
            while (item := self._queue.get()) is not None:
                cmd, name, arg = item
                for b in self.backends:
                    try:
                        if cmd == "load":
                            b.load(name, arg)          # type: ignore[arg-type]
                        else:
                            b.play(name, self.volume * float(arg))   # type: ignore[arg-type]
                    except Exception:
                        log.exception("Audio-Backend %s: %s %s fehlgeschlagen", type(b).__name__, cmd, name)
        finally:
            for b in self.backends:
                try:
                    b.close()
                except Exception:
                    log.exception("Audio-Backend %s: Schließen fehlgeschlagen", type(b).__name__)
