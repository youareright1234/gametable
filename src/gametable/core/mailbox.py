"""Thread-sichere Mailbox mit einem Platz: Die neueste Nachricht gewinnt."""

from __future__ import annotations

import threading
from typing import Generic, TypeVar

T = TypeVar("T")


class Mailbox(Generic[T]):
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._item: T | None = None
        self._full = False
        self._closed = False

    def put(self, item: T) -> bool:
        """Legt ab, ohne zu warten. Gibt True zurück, wenn dabei eine ungelesene Nachricht verworfen wurde."""
        with self._cond:
            dropped = self._full
            self._item = item
            self._full = True
            self._cond.notify()
            return dropped

    def get(self, timeout: float | None = None) -> T | None:
        """Wartet auf eine Nachricht. None bei Timeout oder nach close()."""
        with self._cond:
            if not self._cond.wait_for(lambda: self._full or self._closed, timeout):
                return None
            if not self._full:
                return None
            item, self._item, self._full = self._item, None, False
            return item

    def close(self) -> None:
        """Weckt einen wartenden Leser auf; danach liefert get() nur noch Restnachrichten."""
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    @property
    def closed(self) -> bool:
        return self._closed
