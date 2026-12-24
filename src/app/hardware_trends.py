"""Trends in «Обладнання» (owner 2026-12-10, point 6): the camera's chip temperature and the battery's cell voltage as
small sparklines, and an early warning by the trend: «камера гріється: за ~3 хв буде перегріта (90 °C)».

A spike is never an alarm: the samples (1 per second) are folded into BUCKET_S medians, a straight line is fitted
through the last WINDOW_S of medians, and only a steady climb (or fall) that reaches the limit within WARN_AFTER_S warns.
The warning leaves only when the limit is CLEAR_AFTER_S away (no flapping). The screen is told at most once a second.
"""

from __future__ import annotations

import statistics
import time
from collections import deque

from PySide6.QtCore import Property, QObject, QTimer, Signal
from number_utils import number_or_none as _number

SAMPLE_MS = 1000
KEEP = 120  # points in a sparkline (2 min at 1/s)
BUCKET_S = 5.0
WINDOW_S = 120.0
MIN_SPAN_S = 60.0  # a trend needs this much history
WARN_AFTER_S = 300.0  # warn when the limit is this close (5 min)
CLEAR_AFTER_S = 420.0
TEMP_HOT_C = 90.0  # HardwareCheck: from 90 °C the camera may slow down or restart
TEMP_MIN_RISE = 0.5  # °C a minute: slower is no trend
CELL_LOW_V = 3.5  # the default of the warning threshold (flight_alerts); the station gives the one in force
CELL_MIN_FALL = 0.02  # V a minute
HISTORY_S = 900  # the charts of the window: the last 15 minutes
HISTORY_STEP_S = 5  # a chart point = this many seconds (180 points)


def bucketed(samples, step=HISTORY_STEP_S, total=None, digits=2):
    """Once-a-second samples (None = not known) folded into points of `step` seconds, the newest last (it may be
    partial); `total` = how many samples were ever taken, so a point always covers the same seconds (no shimmer)."""
    samples = list(samples)
    n = len(samples)
    total = n if total is None else total
    out, a = [], 0
    while a < n:
        b = min(n, a + step - (total - n + a) % step)
        part = [v for v in samples[a:b] if v is not None]
        out.append(round(sum(part) / len(part), digits) if part else None)
        a = b
    return out


class Trend:
    """One value's history and its slope, spikes folded away."""

    def __init__(self, keep=KEEP):
        self.samples: deque = deque()  # (t, value) for WINDOW_S
        self.points: deque = deque(maxlen=keep)
        self.warning = False

    def add(self, t, value):
        value = _number(value)
        if value is None:
            return
        self.samples.append((float(t), value))
        self.points.append(round(value, 3))
        while self.samples and self.samples[0][0] < t - WINDOW_S:
            self.samples.popleft()

    def clear(self):
        self.samples.clear()
        self.points.clear()
        self.warning = False

    def buckets(self):
        """[(t, median)] per BUCKET_S."""
        out, group, start = [], [], None
        for t, v in self.samples:
            if start is None or t - start >= BUCKET_S:
                if group:
                    out.append((start + BUCKET_S / 2, statistics.median(group)))
                group, start = [], t
            group.append(v)
        if group:
            out.append((start + BUCKET_S / 2, statistics.median(group)))
        return out

    def slope(self):
        """(now's smoothed value, change per minute) or None while the history is short."""
        if not self.samples or self.samples[-1][0] - self.samples[0][0] < MIN_SPAN_S:
            return None
        pts = self.buckets()
        if len(pts) < 6:
            return None
        n = len(pts)
        mt = sum(t for t, _ in pts) / n
        mv = sum(v for _, v in pts) / n
        den = sum((t - mt) ** 2 for t, _ in pts)
        if den <= 0:
            return None
        per_s = sum((t - mt) * (v - mv) for t, v in pts) / den
        # The value «now» by the line (not the last raw sample, which may be a spike).
        now = mv + per_s * (pts[-1][0] - mt)
        return now, per_s * 60.0

    def eta(self, limit, rising, min_rate):
        """Seconds until the fitted line reaches ``limit``; None when it does not head there steadily."""
        fit = self.slope()
        if fit is None:
            return None
        now, per_min = fit
        rate = per_min if rising else -per_min
        if rate < min_rate:
            return None
        left = (limit - now) if rising else (now - limit)
        if left <= 0:
            return None  # already there: HardwareCheck's own amber/red says it
        return left / rate * 60.0

    def judge(self, limit, rising, min_rate):
        """The warning with hysteresis: on at ≤ WARN_AFTER_S, off only past CLEAR_AFTER_S (or no trend)."""
        eta = self.eta(limit, rising, min_rate)
        if eta is None:
            self.warning = False
        elif eta <= WARN_AFTER_S:
            self.warning = True
        elif eta > CLEAR_AFTER_S:
            self.warning = False
        return eta if self.warning else None


def minutes_text(seconds) -> str:
    minutes = round(seconds / 60.0)
    return "менш ніж за хвилину" if minutes < 1 else f"за ~{minutes} хв"


def temp_warning(trend: Trend) -> str:
    eta = trend.judge(TEMP_HOT_C, True, TEMP_MIN_RISE)
    return "" if eta is None else f"камера гріється: {minutes_text(eta)} буде перегріта ({round(TEMP_HOT_C)} °C)"


def cell_warning(trend: Trend, low: float = CELL_LOW_V) -> str:
    if low <= 0:  # the pilot switched the battery warning off
        trend.warning = False
        return ""
    eta = trend.judge(low, False, CELL_MIN_FALL)
    limit = f"{low:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return "" if eta is None else f"батарея сідає: {minutes_text(eta)} буде {limit} В на банку"


def cell_of(telemetry) -> float | None:
    t = dict(telemetry or {})
    if t.get("connected") is not True or t.get("health") == "stale":
        return None
    cell = _number(t.get("cellVoltage"))
    if cell is not None and cell > 0:
        return cell
    volts, cells = _number(t.get("batteryVoltage")), _number(t.get("cellCount"))
    if volts is not None and cells and cells > 0 and volts > 0:
        return volts / cells
    return None


class HardwareTrends(QObject):
    """1 sample a second of the camera's temperature and the cell voltage; ``changed`` at most once a second."""

    changed = Signal()
    historyChanged = Signal()

    def __init__(
        self,
        camera_temp=lambda: None,
        telemetry=lambda: {},
        clock=time.monotonic,
        timer=True,
        cell_low=lambda: CELL_LOW_V,
    ):
        super().__init__()
        self._cell_low = cell_low  # () -> the battery message's own threshold (V a cell, 0 = off)
        self._camera_temp, self._telemetry, self._clock = camera_temp, telemetry, clock
        self.temp, self.cell = Trend(), Trend()
        self._warnings = {"temp": "", "cell": ""}
        # The charts: every second's reading (None = unknown) of the last 15 minutes; folded into 5-s points in Python,
        # never hundreds of numbers pushed to QML each second (historyChanged: when a point is complete).
        self._hist = {
            "temp": deque(maxlen=HISTORY_S),
            "cell": deque(maxlen=HISTORY_S),
            "volts": deque(maxlen=HISTORY_S),
        }
        self._hist_total = 0
        self._hist_cache = None
        self._timer = QTimer(self)
        self._timer.setInterval(SAMPLE_MS)
        self._timer.timeout.connect(self.sample)
        if timer:
            self._timer.start()

    def sample(self):
        now = self._clock()
        try:
            temp, cell = _number(self._camera_temp()), cell_of(self._telemetry())
        except Exception:  # noqa: BLE001 - nothing known this second
            temp = cell = None
        if temp is None:
            self.temp.clear()
        else:
            self.temp.add(now, temp)
        if cell is None:
            self.cell.clear()
        else:
            self.cell.add(now, cell)
        self._warnings = {"temp": temp_warning(self.temp), "cell": cell_warning(self.cell, self._cell_low())}
        self._hist["temp"].append(temp)
        self._hist["cell"].append(cell)
        self._hist["volts"].append(self._pack_volts())
        self._hist_total += 1
        self._hist_cache = None
        self.changed.emit()
        if self._hist_total % HISTORY_STEP_S == 0:
            self.historyChanged.emit()

    def _pack_volts(self):
        t = dict(self._telemetry() or {})
        if t.get("connected") is not True or t.get("health") == "stale":
            return None
        volts = _number(t.get("batteryVoltage"))
        return volts if volts is not None and volts > 0 else None

    @Property("QVariantList", notify=changed)
    def tempPoints(self):
        return list(self.temp.points)

    @Property("QVariantList", notify=changed)
    def cellPoints(self):
        return list(self.cell.points)

    @Property(str, notify=changed)
    def tempWarning(self):
        return self._warnings["temp"]

    @Property(str, notify=changed)
    def cellWarning(self):
        return self._warnings["cell"]

    @Property(str, notify=changed)
    def warning(self):
        """The first early warning (the battery first: it decides the flight)."""
        return self._warnings["cell"] or self._warnings["temp"]

    @Property("QVariantMap", notify=historyChanged)
    def history(self):
        """{temp: [°C|None], cell: [V|None], step, span} of the last 15 minutes, a point per 5 s (the chart's data)."""
        if self._hist_cache is None:
            self._hist_cache = {
                "temp": bucketed(self._hist["temp"], HISTORY_STEP_S, self._hist_total, 1),
                "cell": bucketed(self._hist["cell"], HISTORY_STEP_S, self._hist_total, 3),
                "step": HISTORY_STEP_S,
                "span": HISTORY_S,
            }
        return self._hist_cache

    def _arrow(self, trend, min_rate):
        fit = trend.slope()
        if fit is None:
            return ""
        per_min = fit[1]
        if abs(per_min) < min_rate:
            return ""
        return "↑" if per_min > 0 else "↓"

    @Property(str, notify=changed)
    def tempArrow(self):
        """«↑» while the chip heats up steadily, «↓» while it cools, '' otherwise."""
        return self._arrow(self.temp, TEMP_MIN_RISE)

    @Property(str, notify=changed)
    def cellArrow(self):
        """«↓» while the cell voltage falls steadily (the battery empties), «↑» while it rises, '' otherwise."""
        return self._arrow(self.cell, CELL_MIN_FALL)

    @Property(float, notify=changed)
    def cellNow(self):
        """The cell voltage now (V), 0 when unknown."""
        points = self.cell.points
        return float(points[-1]) if points else 0.0
