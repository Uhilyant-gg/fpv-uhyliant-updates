"""A log line that cannot flood the log (code audit 2.1.37, topic «Керування»).

The control loop runs ~50 times a second; a failure there (a bad tick, a socket error) used to be swallowed without a
trace. ``RateLog.warn(key, text)`` writes the first failure of each ``key`` at once, then at most one line per
``every_s`` seconds for that key, telling how many were left out meanwhile. It never raises and never changes what the
caller does: it only makes the failure visible. Thread-safe (the control thread and the GUI thread both call it).
"""

from __future__ import annotations

import logging
import threading
import time


class RateLog:
    def __init__(self, logger: logging.Logger, every_s: float = 10.0, clock=time.monotonic):
        self._logger, self._every_s, self._clock = logger, every_s, clock
        self._lock = threading.Lock()
        self._state: dict[str, list] = {}  # key -> [last written at, left out since then]

    def warn(self, key: str, text: str, error: BaseException | None = None) -> bool:
        """True when a line was written, False when it was left out (written too recently)."""
        try:
            now = self._clock()
            with self._lock:
                state = self._state.get(key)
                if state is not None and now - state[0] < self._every_s:
                    state[1] += 1
                    return False
                skipped = state[1] if state is not None else 0
                self._state[key] = [now, 0]
            extra = f" (+{skipped} more since the last line)" if skipped else ""
            if error is not None:
                self._logger.warning("%s: %s: %s%s", text, type(error).__name__, error, extra, exc_info=error)
            else:
                self._logger.warning("%s%s", text, extra)
            return True
        except Exception:  # noqa: BLE001 - the log must never break the controls
            return False
