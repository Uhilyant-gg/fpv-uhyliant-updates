"""The flight controller's own OSD screen, as it sends it over MSP DisplayPort (command 182).

Betaflight and INAV (and ArduPilot with an MSP DisplayPort OSD) draw their OSD into a grid of
characters and send it to the "goggles" a few times a second: clear, write strings at row/column,
then draw. The station keeps the same grid and shows it over the video. Characters are the
controller's font codes; letters and digits are plain ASCII, the few symbols the station knows are
turned into readable signs and the rest are left out rather than guessed.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal

MSP_DISPLAYPORT = 182
HEARTBEAT, RELEASE, CLEAR, WRITE, DRAW, OPTIONS = range(6)
# Resolutions announced with OPTIONS: (columns, rows).
RESOLUTIONS = {0: (30, 16), 1: (50, 18), 2: (30, 16), 3: (53, 20), 4: (60, 22)}
STALE_S = 3.0

# Betaflight font codes that have a readable meaning; anything else outside ASCII is dropped.
SYMBOLS = {
    0x01: "▂",  # RSSI
    0x04: "T",  # throttle
    0x06: "V",
    0x07: "mAh",
    0x08: "°",
    0x0C: "m",
    0x11: "⌂",  # home
    0x18: "↑",
    0x1E: "◇",  # satellites (left half)
    0x1F: "",
    0x7B: "LQ",
    0x7F: "↥",  # altitude
    0x9A: "A",
    0x9B: "⏻",  # on time
    0x9C: "✈",  # fly time
    0x9E: "km/h",
    0xA1: "°",
}
for _code in range(0x60, 0x70):  # direction arrows, 16 steps clockwise from north
    SYMBOLS[_code] = "↑↗↗→→↘↘↓↓↙↙←←↖↖↑"[_code - 0x60]
for _code in range(0x90, 0x97):  # battery level icons
    SYMBOLS[_code] = "▮"


def char(code: int) -> str:
    if 0x20 <= code < 0x7F and code not in SYMBOLS:
        return chr(code)
    return SYMBOLS.get(code, " ")


class DisplayPortScreen(QObject):
    """Feed MSP payloads of command 182; `lines` is the last drawn screen."""

    changed = Signal()

    def __init__(self, clock=time.monotonic):
        super().__init__()
        self._clock = clock
        self._cols, self._rows = RESOLUTIONS[0]
        self._back = self._blank()
        self._front: list[str] = []
        self._drawn_at = None
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._expire)

    def _blank(self):
        return [[" "] * self._cols for _ in range(self._rows)]

    def handle(self, payload: bytes):
        if not payload:
            return
        sub = payload[0]
        if sub == CLEAR:
            self._back = self._blank()
        elif sub == WRITE and len(payload) >= 4:
            row, col = payload[1], payload[2]
            if row < self._rows:
                text = "".join(char(c) for c in payload[4:])
                for i, ch in enumerate(text):
                    if col + i >= self._cols:
                        break
                    self._back[row][col + i] = ch
        elif sub == DRAW:
            self._front = ["".join(r).rstrip() for r in self._back]
            self._drawn_at = self._clock()
            if not self._timer.isActive():
                self._timer.start()
            self.changed.emit()
        elif sub == OPTIONS and len(payload) >= 3:
            size = RESOLUTIONS.get(payload[2])
            if size and size != (self._cols, self._rows):
                self._cols, self._rows = size
                self._back = self._blank()
        elif sub == RELEASE:
            self._front, self._drawn_at = [], None
            self.changed.emit()

    def _expire(self):
        if not self.active:
            self._timer.stop()
            self.changed.emit()

    @Property(bool, notify=changed)
    def active(self):
        """The controller has drawn its OSD within the last few seconds."""
        return self._drawn_at is not None and self._clock() - self._drawn_at <= STALE_S

    @Property("QVariantList", notify=changed)
    def lines(self):
        return list(self._front) if self.active else []

    @Property(int, notify=changed)
    def columns(self):
        return self._cols

    @Property(int, notify=changed)
    def rows(self):
        return self._rows
