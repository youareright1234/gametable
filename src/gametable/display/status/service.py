"""StatusService: eigener Thread, Prioritäten (Hinweis > Spiel > Leerlauf), Lauftext.

Alle öffentlichen Methoden legen nur in eine Queue und kehren sofort zurück.
Geschrieben wird nur, wenn sich die Bitmap ändert.
"""

from __future__ import annotations

import logging
import queue
import threading
import time

from gametable.display.status.api import StatusBackend, StatusContent
from gametable.display.status.render import render

log = logging.getLogger(__name__)


class StatusService:
    def __init__(self, backends: list[StatusBackend], fps: int = 20, contrast: int = 2) -> None:
        self.backends = backends
        self.period = 1 / fps
        self.contrast = contrast
        self._cmds: queue.SimpleQueue[tuple[str, StatusContent | None, float]] = queue.SimpleQueue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # Nur im Thread benutzt
        self._idle: StatusContent | None = None
        self._game: StatusContent | None = None
        self._notice: StatusContent | None = None
        self._notice_until = 0.0
        self._shown: StatusContent | None = None
        self._shown_since = 0.0
        self._last_bitmap: bytes | None = None

    # --- API (thread-sicher, nicht-blockierend) --------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="StatusService", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def set_idle(self, content: StatusContent) -> None:
        """Grundinhalt, z. B. Lauftext mit Adresse."""
        self._cmds.put(("idle", content, 0.0))

    def set_game(self, content: StatusContent | None) -> None:
        """Spielstand; None = Spiel vorbei."""
        self._cmds.put(("game", content, 0.0))

    def set_contrast(self, level: int) -> None:
        """Helligkeit der Statusanzeige 0…15 (im Betrieb änderbar)."""
        self.contrast = max(0, min(15, int(level)))
        self._cmds.put(("contrast", None, float(self.contrast)))

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def notify(self, content: StatusContent, seconds: float = 3.0) -> None:
        """Temporärer Hinweis mit höchster Priorität."""
        self._cmds.put(("notice", content, seconds))

    # --- Thread -----------------------------------------------------------------
    def _apply(self, now: float) -> None:
        while True:
            try:
                kind, content, seconds = self._cmds.get_nowait()
            except queue.Empty:
                return
            if kind == "contrast":
                for b in self.backends:
                    b.set_contrast(int(seconds))
            elif kind == "idle":
                self._idle = content
            elif kind == "game":
                self._game = content
            else:
                self._notice, self._notice_until = content, now + seconds

    def _current(self, now: float) -> StatusContent | None:
        if self._notice is not None and now >= self._notice_until:
            self._notice = None
        return self._notice or self._game or self._idle

    def tick(self, now: float) -> bytes | None:
        """Ein Render-Schritt. Gibt die Bitmap zurück, wenn sie sich geändert hat."""
        self._apply(now)
        content = self._current(now)
        if content != self._shown:   # unveränderter Inhalt → Lauftext läuft weiter
            self._shown, self._shown_since = content, now
        bitmap = render(content, now - self._shown_since)
        if bitmap == self._last_bitmap:
            return None
        self._last_bitmap = bitmap
        return bitmap

    def _run(self) -> None:
        for b in list(self.backends):
            try:
                b.open()
                b.set_contrast(self.contrast)
            except Exception:
                log.exception("Status-Backend %s lässt sich nicht öffnen – läuft ohne weiter", type(b).__name__)
                self.backends.remove(b)
        next_t = time.monotonic()
        try:
            while not self._stop.is_set():
                bitmap = self.tick(time.monotonic())
                if bitmap is not None:
                    for b in self.backends:
                        try:
                            b.write(bitmap)
                        except Exception:
                            log.exception("Status-Backend %s: Schreiben fehlgeschlagen", type(b).__name__)
                next_t += self.period
                delay = next_t - time.monotonic()
                if delay < -1.0:          # stark im Rückstand → neu synchronisieren
                    next_t = time.monotonic()
                self._stop.wait(max(0.0, delay))
        finally:
            for b in self.backends:
                try:
                    b.close()
                except Exception:
                    log.exception("Status-Backend %s: Schließen fehlgeschlagen", type(b).__name__)
