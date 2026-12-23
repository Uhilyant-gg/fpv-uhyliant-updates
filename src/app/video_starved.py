"""The main video comes at full frames but almost empty: the camera's encoder fell far below its set bitrate (bench 2.1.48,
bug 1: 15-50 kbit/s of 1029 for minutes, the picture in blocks, 0 % loss, and everything said «добре»).

The station cannot tell a collapsed encoder from a black scene (the lens covered, night), so its words fit both. Any
camera and preset: only the share of the set bitrate counts."""

from __future__ import annotations

LOW_SHARE = 0.2  # under this share of the set bitrate …
LOW_S = 5.0  # … this long = said
BACK_SHARE = 0.4  # over this share …
BACK_S = 2.0  # … this long = over
MIN_TARGET_KBPS = 200  # a lower set bitrate leaves little to tell apart
MIN_FPS = 5  # frames really come: without them it is an outage or a pause, told by others
TEXT = "Камера шле замало даних: картинка груба (або в кадрі темно)"


class StarvedWatch:
    def __init__(self):
        self.reset()

    def reset(self):
        self.starved = False
        self._since = None  # when the opposite of the present state began

    def look(self, now: float, kbps, target, fps) -> bool:
        """Once a second. kbps: what came in; target: the set bitrate (None: not known); fps: frames shown."""
        if not target or target < MIN_TARGET_KBPS or not fps or fps < MIN_FPS or not kbps:
            self.reset()
            return False
        share = kbps / target
        turning = share >= BACK_SHARE if self.starved else share < LOW_SHARE
        if not turning:
            self._since = None
        elif self._since is None:
            self._since = now
        elif now - self._since >= (BACK_S if self.starved else LOW_S):
            self.starved, self._since = not self.starved, None
        return self.starved


def set_kbps(presets) -> float | None:
    """What the camera is set to now (kbit/s): the lower of the preset and what the camera says it holds (its heat and
    «Авто» hold less than the preset). None: not known."""
    found = []
    for ask in ("wantFor", "nowFor"):
        try:
            value = float((getattr(presets, ask)(0) or {}).get("bitrateKbps") or 0)
        except (AttributeError, TypeError, ValueError):
            value = 0.0
        if value > 0:
            found.append(value)
    return min(found) if found else None
