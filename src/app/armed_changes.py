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


CHANNELS_GAP_S = (
    2.5  # the read-back came later than this after the one before: what the switches did in between is not known
)


class SinceArmed:
    """Where every channel of the read-back stood from the last «disarmed» through the whole ARM, seen by this station
    itself. An ArduPilot armed by the yaw stick has its ARM switch low all that time; one armed by the switch whose
    receiver now gives low channels has not, and only this tells the two apart (arm_block.handover_why).
    None = not known: joined with the motors on, a gap in the channels, or none newer than the ARM yet."""

    def __init__(self):
        self._armed: bool | None = None
        self._armed_at = 0.0  # the first «armed» after the last «disarmed»
        self._channels: list[int] = []
        self._at: float | None = None
        self._span: tuple[list[int], list[int]] | None = None

    def note_armed(self, armed: bool, at: float):
        if not armed:
            fresh = bool(self._channels) and at - self._at <= CHANNELS_GAP_S
            self._span = (self._channels, self._channels) if fresh else None
        elif not self._armed:
            self._armed_at = at
        self._armed = armed

    def note_channels(self, channels, at: float):
        channels = list(channels)
        if not channels or (self._at is not None and at - self._at > CHANNELS_GAP_S):
            self._span = None
        if self._span is not None:
            low, high = self._span
            self._span = [min(p) for p in zip(low, channels)], [max(p) for p in zip(high, channels)]
        self._channels, self._at = channels, at

    def get(self, now: float) -> dict | None:
        """{low, high}: the lowest and the highest value of each channel."""
        if not self._armed or self._span is None or self._at <= self._armed_at or now - self._at > CHANNELS_GAP_S:
            return None
        return {"low": list(self._span[0]), "high": list(self._span[1])}
