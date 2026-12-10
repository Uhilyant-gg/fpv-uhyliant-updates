"""How long each step of a camera's network flash usually takes, and how much of the current one is left (owner,
2026-12-10, option «А» for the «Оновлення прошивки камери» window: «смужка з часом до кінця»).

The station measures every finished step itself (send the firmware, write it, the camera's reboot, its preparation,
the video check) and keeps the newest few in a small JSON (DATA/camera-update-times.json). The estimate of a step is
the median of what was measured (one slow update does not spoil it); with nothing measured yet, the code's known
timings (DEFAULT_S: the owner's SSC30KQ, 2026-12-10: ≈4 min from the hand-off to the camera answering, ≈5 min in all).

The bar never shows a step as finished before it really is (MAX_FRACTION), and past its estimate it says «ще трохи…»
instead of a negative time.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

# The usual seconds of each step before anything was measured on this PC.
DEFAULT_S = {
    "send": 20.0,  # the firmware (~7 MB) to the camera's memory over the LAN
    "write": 150.0,  # sysupgrade: check, stop the services, erase, write, verify
    "reboot": 90.0,  # the camera boots the new firmware and answers again
    "prepare": 40.0,  # key, agent, guard, id checked or put on the camera
    "video": 15.0,  # the camera's video looked at
}
KEEP = 7  # measurements kept per step (the newest)
MIN_S, MAX_S = 1.0, 1800.0  # a measurement outside this is no measurement (a hang, a clock jump)
MAX_FRACTION = 0.95  # the bar of a step still running never goes past this
NEARLY = "ще трохи…"


class StepTimes:
    """The measured seconds of each step (newest last), kept in a JSON file when a path is given."""

    def __init__(self, path=None):
        self._path = Path(path) if path else None
        self._data = {}
        if self._path is not None:
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
            if isinstance(raw, dict):
                for key, values in raw.items():
                    if key in DEFAULT_S and isinstance(values, list):
                        good = [float(v) for v in values if isinstance(v, (int, float)) and MIN_S <= v <= MAX_S]
                        self._data[key] = good[-KEEP:]

    def estimate(self, key) -> float:
        """The usual seconds of a step: the median of what was measured, else the default."""
        values = sorted(self._data.get(key) or [])
        if not values:
            return DEFAULT_S.get(key, 30.0)
        middle = len(values) // 2
        return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2

    def record(self, key, seconds) -> None:
        if key not in DEFAULT_S:
            return
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            return
        if not MIN_S <= seconds <= MAX_S:
            return
        self._data[key] = (self._data.get(key, []) + [round(seconds, 1)])[-KEEP:]
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass  # only an estimate: the next update starts from the defaults again


def progress(elapsed, estimate, percent=-1) -> dict:
    """{"fraction": 0…MAX_FRACTION, "left": «~1 хв 20 с» / «ще трохи…»} of a step running for ``elapsed`` seconds.

    ``percent`` is the camera's own figure where it has one (sending the file): the bar follows it and the time
    left comes from its speed so far; otherwise both come from the estimate."""
    elapsed = max(0.0, float(elapsed))
    estimate = max(1.0, float(estimate))
    if 0 <= percent < 100 and percent >= 3:
        fraction = percent / 100.0
        left = elapsed * (100 - percent) / percent
    elif percent >= 100:
        return {"fraction": MAX_FRACTION, "left": NEARLY}
    else:
        fraction = elapsed / estimate
        left = estimate - elapsed
    return {"fraction": round(min(MAX_FRACTION, max(0.0, fraction)), 3), "left": left_text(left)}


def left_text(seconds) -> str:
    """«~40 с», «~1 хв 20 с», «~3 хв»; nothing left (or past the estimate) = «ще трохи…»."""
    if seconds < 3:
        return NEARLY
    if seconds < 57:
        return f"~{max(5, int(math.ceil(seconds / 5.0)) * 5)} с"
    rounded = int(math.ceil(seconds / 10.0)) * 10
    minutes, rest = divmod(rounded, 60)
    return f"~{minutes} хв {rest} с" if rest else f"~{minutes} хв"


def took_text(seconds) -> str:
    """How long a finished step took: «12 с», «1 хв 40 с», «3 хв»."""
    seconds = max(0, int(round(float(seconds))))
    if seconds < 60:
        return f"{seconds} с"
    minutes, rest = divmod(seconds, 60)
    return f"{minutes} хв {rest} с" if rest else f"{minutes} хв"
