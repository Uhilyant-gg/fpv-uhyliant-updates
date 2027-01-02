"""One odd reading of the battery voltage is not shown before the controller says it a second time (O30).

Seen on a 12S drone with the motors off: single readings of 44,8 to 59 V beside a steady 48 V, in MSP_ANALOG and
MSP_BATTERY_STATE alike, sinking back within about a second (the controller's own filter). Each voltage question comes once
in 3.5 s, so one such moment stood on the screen for up to 3 s. An odd reading is asked again at once instead.

A fall is shown immediately unless the motors are known to be off: a sagging battery is never hidden in flight."""

from __future__ import annotations

ODD_PART = 0.015  # of the voltage: a resting pack does not change so much between two readings
HOLD_S = 1.5  # the voltage shown waits at most this long for the next readings
SINKS_BACK = 0.8  # the next one is this much nearer to the old voltage: a spike that ends, not a new voltage


class VoltageCheck:
    def __init__(self):
        self._shown = self._before = None  # the voltage shown, and the one before its last jump
        self._odd = None  # (when it began, the last odd reading)
        self.ask_again = False

    def good(self, volts: float, disarmed: bool, now: float, shown_fresh: bool) -> bool:
        """This reading may be shown. ``shown_fresh``: the last one shown is still on the screen."""
        shown = self._shown if shown_fresh else None
        if shown is None or self._near(volts, shown) or (self._before is not None and self._near(volts, self._before)):
            return self._show(volts, None)
        if volts < shown and not disarmed:
            self._show(volts, shown)
            self.ask_again = True
            return True
        if self._odd is not None:
            since, last = self._odd
            same_side = (last > shown) == (volts > shown)
            if now - since >= HOLD_S or (same_side and abs(volts - shown) >= SINKS_BACK * abs(last - shown)):
                return self._show(volts, None)
        else:
            since = now
        self._odd = since, volts
        self.ask_again = True
        return False

    def _show(self, volts, before) -> bool:
        self._shown, self._before, self._odd, self.ask_again = volts, before, None, False
        return True

    @staticmethod
    def _near(a: float, b: float) -> bool:
        return abs(a - b) <= ODD_PART * max(a, b)
