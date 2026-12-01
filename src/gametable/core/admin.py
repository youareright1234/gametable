"""Admin-PIN (ARCHITECTURE.md 7.3): wer die PIN kennt, steht nachweislich vor dem Gerät.

Ohne feste PIN in der Konfiguration erzeugt request() eine neue 4-stellige PIN und zeigt sie
pin_show_s Sekunden auf der Statusanzeige. Sie bleibt danach noch VALID_S gültig.
Nach MAX_FAILS Fehlversuchen ist die Prüfung LOCK_S lang gesperrt.
"""

from __future__ import annotations

import hmac
import secrets
import time
from typing import Callable

VALID_S = 600.0
MAX_FAILS = 5
LOCK_S = 60.0
REQUEST_COOLDOWN_S = 10.0


class AdminPin:
    def __init__(self, fixed: str | None = None, show_s: float = 60.0,
                 show: Callable[[str, float], None] | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.fixed = fixed
        self.show_s = show_s
        self._show = show
        self._clock = clock
        self._pin: str | None = None
        self._valid_until = 0.0
        self._fails = 0
        self._locked_until = 0.0
        self._last_request = -1e9

    def request(self) -> bool:
        """PIN auf der Statusanzeige zeigen (bei fester PIN dieselbe). False bei zu häufigen Anfragen."""
        now = self._clock()
        if now - self._last_request < REQUEST_COOLDOWN_S:
            return False
        self._last_request = now
        if self.fixed is None and (self._pin is None or now > self._valid_until):
            self._pin = f"{secrets.randbelow(10000):04d}"
        self._valid_until = now + self.show_s + VALID_S
        if self._show is not None:
            self._show(self.fixed or self._pin or "", self.show_s)
        return True

    def check(self, pin: object) -> bool:
        now = self._clock()
        if now < self._locked_until or not isinstance(pin, str):
            return False
        expected = self.fixed or (self._pin if now <= self._valid_until else None)
        if expected is not None and hmac.compare_digest(pin.encode(), expected.encode()):
            self._fails = 0
            return True
        self._fails += 1
        if self._fails >= MAX_FAILS:
            self._fails = 0
            self._locked_until = now + LOCK_S
        return False
