"""The whole video delay, from the camera's lens to the pilot's screen (owner, 2026-12-03).

No extra device: the station flashes a square on its own screen, the pilot points the camera at it, and
the station times how long each flash takes to come back in the received video (the frames' brightness in
the middle of the picture). Ten flashes, the median is the answer. It includes the screen's own delay,
as a pilot's eye would.
"""

from __future__ import annotations

import random
import statistics
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtMultimedia import QVideoSink

FLASHES = 10
MIN_MS, MAX_MS = 15, 2000
TIMEOUT_S = 40.0
GRID = (32, 18)  # the frame shrunk to this for its brightness


def brightness(image) -> float | None:
    """Average brightness 0…255 of the middle third of a QImage (None for a bad frame)."""
    if image is None or image.isNull():
        return None
    w, h = GRID
    small = image.scaled(w, h)
    total, n = 0, 0
    for y in range(h // 3, 2 * h // 3):
        for x in range(w // 3, 2 * w // 3):
            c = small.pixelColor(x, y)
            total += c.red() * 0.299 + c.green() * 0.587 + c.blue() * 0.114
            n += 1
    return total / n if n else None


class FlashTimer:
    """Pairs each flash with the first bright frame after it; pure, for the tests."""

    def __init__(self):
        self.low = None
        self.high = None
        self.flash_at = None
        self.seen_bright = False
        self.samples: list[float] = []

    def flash(self, now: float):
        self.flash_at = now
        self.seen_bright = False

    def frame(self, now: float, level: float):
        self.low = level if self.low is None else min(self.low, level)
        self.high = level if self.high is None else max(self.high, level)
        if self.flash_at is None or self.seen_bright or self.high - self.low < 40:
            return
        if level >= (self.low + self.high) / 2:
            self.seen_bright = True
            ms = (now - self.flash_at) * 1000
            if MIN_MS <= ms <= MAX_MS:
                self.samples.append(ms)


class VideoDelayMeter(QObject):
    changed = Signal()

    def __init__(self, clock=time.monotonic, wall=None):
        super().__init__()
        self._clock = clock
        self._wall = wall or (lambda: time.strftime("%H:%M"))
        self._sink = None
        self._running = False
        self._bright = False
        self._timer_state = FlashTimer()
        self._started = 0.0
        self._result_ms = 0
        self._result_at = ""
        self._message = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._step)

    @Property(bool, notify=changed)
    def running(self):
        return self._running

    @Property(bool, notify=changed)
    def bright(self):
        """The square on the screen: white now (QML draws it)."""
        return self._bright

    @Property(int, notify=changed)
    def count(self):
        return len(self._timer_state.samples)

    @Property(int, notify=changed)
    def needed(self):
        return FLASHES

    @Property(int, notify=changed)
    def resultMs(self):
        return self._result_ms

    @Property(str, notify=changed)
    def resultAt(self):
        return self._result_at

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Slot(QVideoSink)
    def setVideoSink(self, sink):
        if sink is self._sink:
            return
        if self._sink is not None:
            try:
                self._sink.videoFrameChanged.disconnect(self._frame)
            except (RuntimeError, TypeError):
                pass
        self._sink = sink
        if sink is not None and self._running:
            sink.videoFrameChanged.connect(self._frame)

    @Slot()
    def start(self):
        if self._sink is None:
            self._message = "Немає відео: спершу почніть політ (камера має показувати картинку)."
            self.changed.emit()
            return
        self._running, self._bright = True, False
        self._timer_state = FlashTimer()
        self._started = self._clock()
        self._message = "Наведіть камеру на білий квадрат, щоб він був посередині картинки"
        try:
            self._sink.videoFrameChanged.connect(self._frame)
        except (RuntimeError, TypeError):
            pass
        self._timer.start(1200)
        self.changed.emit()

    @Slot()
    def stop(self):
        self._finish("")

    def _finish(self, message):
        if not self._running:
            return
        self._running, self._bright = False, False
        self._timer.stop()
        try:
            self._sink.videoFrameChanged.disconnect(self._frame)
        except (RuntimeError, TypeError, AttributeError):
            pass
        samples = self._timer_state.samples
        if message == "" and len(samples) >= 5:
            self._result_ms = round(statistics.median(samples))
            self._result_at = self._wall()
            message = f"Затримка відео {self._result_ms} мс (за {len(samples)} блиманнями)"
        self._message = message
        self.changed.emit()

    def _step(self):
        if not self._running:
            return
        if len(self._timer_state.samples) >= FLASHES:
            self._finish("")
            return
        if self._clock() - self._started > TIMEOUT_S:
            enough = len(self._timer_state.samples) >= 5
            self._finish(
                "" if enough else "Блимання не видно у відео: наведіть камеру ближче до квадрата й спробуйте ще раз."
            )
            return
        self._bright = not self._bright
        if self._bright:
            self._timer_state.flash(self._clock())
        self.changed.emit()
        # Uneven pauses, so a flash is never mistaken for the one before.
        self._timer.start(int((700 if self._bright else 500) + random.random() * 400))

    def _frame(self, frame=None):
        if not self._running or frame is None:
            return
        try:
            if not frame.isValid():
                return
            level = brightness(frame.toImage())
        except (AttributeError, RuntimeError):
            return
        if level is not None:
            before = len(self._timer_state.samples)
            self._timer_state.frame(self._clock(), level)
            if len(self._timer_state.samples) != before:
                self.changed.emit()
