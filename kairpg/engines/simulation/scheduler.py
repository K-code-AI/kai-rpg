"""TurnSlot: the politeness primitive between story turns and background ticks.

Many endpoints serve one request at a time. Interactive turns must never
queue behind a background tick *started by us*: the scheduler may only fire
while the slot is free (`try_acquire`), and story turns take it (blocking)
for the duration of generation. A tick already in flight is short (small
max_tokens) and the endpoint's own serialization bounds any overlap; the
slot keeps that case rare rather than impossible.
"""
from __future__ import annotations

import threading


class TurnSlot:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._busy = False

    def try_acquire(self) -> bool:
        """Non-blocking grab for background work; False if anyone is active."""
        with self._cond:
            if self._busy:
                return False
            self._busy = True
            return True

    def acquire(self) -> None:
        """Blocking grab for interactive turns — the user always gets through."""
        with self._cond:
            while self._busy:
                self._cond.wait(1.0)
            self._busy = True

    def release(self) -> None:
        with self._cond:
            self._busy = False
            self._cond.notify_all()

    @property
    def busy(self) -> bool:
        with self._cond:
            return self._busy
