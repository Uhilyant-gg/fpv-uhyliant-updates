"""Every change of «the motors are on» as the flight controller said it, kept for the flight journal.

The journal looks once a second and the screen hears of telemetry at most 20 times a second: an ARM of half a second fell
between two looks (trial 2.1.54-rc4, fault I). The thread that reads the controller notes each change here, with its time.
Only read: nothing here takes part in arming or in the controls."""

from __future__ import annotations

import threading
from collections import deque
from typing import NamedTuple

FRESH_S = 3.0  # an older answer says nothing about now (the same as msp_runtime.STALE_SECONDS)
KEPT = 500  # changes kept while nobody takes them


class ArmedChange(NamedTuple):
    at: float  # time.monotonic of the answer that brought it
    armed: bool | None  # None: another controller from here on, nothing is known of it yet
    before: float | None  # when the state before it was last confirmed; None = this is the controller's first word
    again: bool = False  # «on» as before, said after a silence: no new ARM


class ArmedChanges:
    def __init__(self):
        self._lock = threading.Lock()
        self._changes: deque[ArmedChange] = deque(maxlen=KEPT)
        self.last: bool | None = None
        self._seen: float | None = None

    def note(self, armed: bool, at: float):
        """What the controller said (any thread). The same again is no change, except after a silence: what happened
        in it nobody knows, and the length of that ARM is not exact any more."""
        with self._lock:
            if armed != self.last or (armed and at - self._seen > FRESH_S):
                self._changes.append(ArmedChange(at, armed, self._seen, armed == self.last))
                self.last = armed
            self._seen = at

    def forget(self):
        """Another drone's controller answers from now on."""
        with self._lock:
            if self.last is not None:
                self._changes.append(ArmedChange(self._seen, None, None))
            self.last = self._seen = None

    def take(self) -> tuple[list[ArmedChange], bool | None, float | None]:
        """The changes since the last take, the newest state and when it was last confirmed."""
        with self._lock:
            changes = list(self._changes)
            self._changes.clear()
            return changes, self.last, self._seen
