"""«Збільшення: Авто» of the camera's zone window (owner 2026-12-10).

The station picks the zone's zoom so the target takes about a third of the window. The ONE rule is `wanted_zoom`:
  zoom = TARGET_SHARE / size        (size = the target's width, a fraction of the frame; the tracker measures it at the
                                     click; not known → DEFAULT_SIZE, the tracked patch's own width)
  zoom ≤ 1 / (speed · SPEED_S)      (a target crossing the frame fast needs a wider window: the camera follows it
                                     with the video's delay)
  ×2…×6, in half steps.
`AutoZoom` moves the window there slowly so it never pumps: right after a new target in one jump, later only when the
wanted zoom stayed at least DEADBAND away for HOLD_S, then half a step every STEP_S until it is there.
"""

from __future__ import annotations

TARGET_SHARE = 1.0 / 3.0  # the target takes this part of the window's width
DEFAULT_SIZE = 40.0 / 320.0  # zone_tracker.PATCH / WORK_WIDTH: the tracked patch, when the target's size is unknown
SIZE_MIN, SIZE_MAX = 0.01, 0.6
SPEED_S = 1.0  # the window is at most as narrow as the ground the target crosses in this many seconds
ZOOM_MIN, ZOOM_MAX, STEP = 2.0, 6.0, 0.5
DEADBAND = 1.0  # a wanted zoom closer than this to the shown one is no reason to move (no pumping)
HOLD_S = 1.5  # the wanted zoom must stay away this long before the window moves
STEP_S = 0.6  # half a step at most this often
FRESH_S = 0.6  # a new target: the first zoom goes at once, as soon as its size is measured (or after this)


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def wanted_zoom(size: float, speed: float = 0.0) -> float:
    """The zoom for a target `size` wide (fraction of the frame's width, ≤0 = unknown) moving at `speed` (frame
    widths a second): the target takes about a third of the window, a fast one is kept in view. ×2…×6, half steps."""
    size = DEFAULT_SIZE if not size or size <= 0 else _clamp(float(size), SIZE_MIN, SIZE_MAX)
    zoom = TARGET_SHARE / size
    if speed and speed > 0:
        zoom = min(zoom, 1.0 / (float(speed) * SPEED_S))
    zoom = _clamp(zoom, ZOOM_MIN, ZOOM_MAX)
    return _clamp(round(zoom / STEP) * STEP, ZOOM_MIN, ZOOM_MAX)


class AutoZoom:
    """When the window's zoom should change, slowly (no pumping)."""

    def __init__(self, clock):
        self._clock = clock
        self.reset()

    def reset(self):
        """A new target: its first zoom goes at once."""
        self._fresh_at = self._clock()
        self._fresh = True
        self._away_since: float | None = None
        self._moving_to: float | None = None
        self._stepped_at = -1e9

    def step(self, size: float, speed: float, current: float) -> float | None:
        """The zoom to set now, or None to keep `current`."""
        now = self._clock()
        want = wanted_zoom(size, speed)
        if self._fresh:
            if size <= 0 and now - self._fresh_at < FRESH_S:
                return None  # the tracker measures the target in its first frame: wait a moment for it
            self._fresh = False
            self._stepped_at = now
            return want if abs(want - current) >= STEP / 2 else None
        if self._moving_to is None:
            if abs(want - current) < DEADBAND:
                self._away_since = None
                return None
            if self._away_since is None:
                self._away_since = now
                return None
            if now - self._away_since < HOLD_S:
                return None
            self._moving_to = want
        else:
            self._moving_to = want  # on the way: follows the wanted zoom, half a step at a time
        if abs(self._moving_to - current) < STEP / 2:
            self._moving_to = None
            self._away_since = None
            return None
        if now - self._stepped_at < STEP_S:
            return None
        self._stepped_at = now
        return current + (STEP if self._moving_to > current else -STEP)
