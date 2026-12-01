"""Lowering the broadcast bitrate when the uplink cannot keep up, and raising it back later.

The encoder is fed a steady number of frames a second. When the internet (or the PC) cannot carry
the chosen bitrate, ffmpeg stops taking frames on time and fewer frames per second get through.
That is the signal used here: it needs no help from the server and no guess about the network.

- Slow for 5 s in a row (under 80% of the frame rate): the bitrate drops to 60% of what it was,
  never below 0.6 Mbit/s. The broadcast restarts at the new rate (a few seconds for viewers).
- Steady for 10 seconds (95% or more): the bitrate goes one step back up, never above the pilot's
  choice. If that step is too much again within a minute, the station stays lower for 30 seconds
  instead of going up and down.
"""

from __future__ import annotations

STEP = 0.6
MIN_BPS = 600_000
SLOW_RATIO = 0.8
STEADY_RATIO = 0.95
SLOW_SECONDS = 5
GRACE_SECONDS = 5
UP_AFTER_SECONDS = 10  # owner decision, 2026-12-01
UP_FAILED_WITHIN = 60
UP_BLOCK_SECONDS = 30  # owner decision, 2026-12-01


def mbit_text(bps: int) -> str:
    """'2,5 Мбіт/с' — as the settings tab writes it."""
    value = f'{bps / 1_000_000:.1f}'.rstrip('0').rstrip('.')
    return value.replace('.', ',') + ' Мбіт/с'


class BitrateGovernor:
    def __init__(self, chosen_bps: int, fps: int):
        self.chosen = int(chosen_bps)
        self.current = int(chosen_bps)
        self.fps = max(1, int(fps))
        self._last = None  # (sent, time)
        self._grace_until = 0.0
        self._slow_since = None
        self._steady_since = None
        self._last_up = None
        self._up_blocked_until = 0.0

    @property
    def lowered(self) -> bool:
        return self.current < self.chosen

    def restarted(self, now: float):
        """A new encoder started: its first seconds say nothing about the uplink."""
        self._last = None
        self._grace_until = now + GRACE_SECONDS
        self._slow_since = None
        self._steady_since = None

    def observe(self, sent: int, now: float):
        """Frames written so far by the live encoder; returns 'down', 'up' or None."""
        if now < self._grace_until or self._last is None:
            self._last = (sent, now)
            return None
        last_sent, last_time = self._last
        self._last = (sent, now)
        if now <= last_time:
            return None
        rate = (sent - last_sent) / (now - last_time)
        if rate < SLOW_RATIO * self.fps:
            self._steady_since = None
            if self._slow_since is None:
                self._slow_since = now
            if now - self._slow_since >= SLOW_SECONDS - 1 and self.current > MIN_BPS:
                if self._last_up is not None and now - self._last_up <= UP_FAILED_WITHIN + GRACE_SECONDS:
                    self._up_blocked_until = now + UP_BLOCK_SECONDS
                self.current = max(MIN_BPS, int(self.current * STEP))
                self.restarted(now)  # the encoder restarts at the new rate: measure afresh
                return 'down'
            return None
        self._slow_since = None
        if rate >= STEADY_RATIO * self.fps:
            if self._steady_since is None:
                self._steady_since = now
            if self.lowered and now - self._steady_since >= UP_AFTER_SECONDS and now >= self._up_blocked_until:
                self.current = min(self.chosen, round(self.current / STEP))
                self._last_up = now
                self.restarted(now)
                return 'up'
        else:
            self._steady_since = None
        return None
