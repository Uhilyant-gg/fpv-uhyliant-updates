"""The flight controller's own OSD screen, as it sends it over MSP DisplayPort (command 182).

Betaflight and INAV (and ArduPilot with an MSP DisplayPort OSD) draw their OSD into a grid of
characters and send it to the "goggles" a few times a second: clear, write strings at row/column,
then draw. The station keeps the same grid and shows it over the video. Characters are the
controller's font codes; letters and digits are plain ASCII, the few symbols the station knows are
turned into readable signs and the rest are left out rather than guessed.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import Property, QCoreApplication, QObject, Qt, QTimer, Signal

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
    """Feed MSP payloads of command 182; `lines` is the last drawn screen.

    ``handle`` may be called from any thread (the flight-controller reader). The screen hears of a new OSD at most
    15 times a second and only when the text changed; QML shows it as one picture (``frame``, image provider
    «fcosd») drawn in Qt's image-loading thread, never on the GUI thread (owner, 2026-12-07, «А»).
    """

    changed = Signal()
    _wake = Signal()
    PUBLISH_MS = 66

    def __init__(self, clock=time.monotonic):
        super().__init__()
        self._clock = clock
        self._lock = threading.RLock()
        # The thread that made this object (the GUI's); never QThread.currentThread() from a reader thread: PySide
        # wrappers of adopted threads crashed on Linux.
        self._gui_thread = threading.get_ident()
        self._cols, self._rows = RESOLUTIONS[0]
        self._back = self._blank()
        self._front: list[str] = []
        self._drawn_at = None
        self._frame = 0  # the published picture's number
        self._dirty = False
        self._wake_pending = False
        self.published = 0  # how many times the screen was told (tests bound it)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._expire)
        self._publish_timer = QTimer(self)
        self._publish_timer.setSingleShot(True)
        self._publish_timer.setInterval(self.PUBLISH_MS)
        self._publish_timer.timeout.connect(self._publish)
        self._wake.connect(self._on_wake, Qt.QueuedConnection)

    def _blank(self):
        return [[" "] * self._cols for _ in range(self._rows)]

    def _fresh(self):
        return self._drawn_at is not None and self._clock() - self._drawn_at <= STALE_S

    def handle(self, payload: bytes):
        if not payload:
            return
        tell = False
        with self._lock:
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
                front = ["".join(r).rstrip() for r in self._back]
                tell = front != self._front or not self._fresh()
                self._front = front
                self._drawn_at = self._clock()
            elif sub == OPTIONS and len(payload) >= 3:
                size = RESOLUTIONS.get(payload[2])
                if size and size != (self._cols, self._rows):
                    self._cols, self._rows = size
                    self._back = self._blank()
            elif sub == RELEASE:
                tell = bool(self._front) or self._drawn_at is not None
                self._front, self._drawn_at = [], None
            if tell:
                self._dirty = True
        if tell:
            self._tell()

    def _tell(self):
        if QCoreApplication.instance() is None:
            self._publish()
        elif threading.get_ident() == self._gui_thread:
            self._on_wake()
        else:
            with self._lock:
                if self._wake_pending:
                    return
                self._wake_pending = True
            self._wake.emit()

    def _on_wake(self):
        with self._lock:
            self._wake_pending = False
        if not self._timer.isActive():
            self._timer.start()
        if not self._publish_timer.isActive():
            self._publish_timer.start()

    def _publish(self):
        with self._lock:
            if not self._dirty:
                return
            self._dirty = False
            self._frame += 1
        self.published += 1
        self.changed.emit()

    def _expire(self):
        if not self.active:
            self._timer.stop()
            with self._lock:
                self._frame += 1
            self.changed.emit()

    @Property(bool, notify=changed)
    def active(self):
        """The controller has drawn its OSD within the last few seconds."""
        with self._lock:
            return self._fresh()

    @Property("QVariantList", notify=changed)
    def lines(self):
        with self._lock:
            return list(self._front) if self._fresh() else []

    @Property(int, notify=changed)
    def frame(self):
        return self._frame

    @Property(int, notify=changed)
    def columns(self):
        return self._cols

    @Property(int, notify=changed)
    def rows(self):
        return self._rows

    def picture(self):
        """(columns, rows, lines) of the screen as it is now, for the picture."""
        with self._lock:
            return self._cols, self._rows, (list(self._front) if self._fresh() else [])


# One character cell of the picture, in pixels: 0.6 of the row's height wide, like the controller's own font.
CELL_H = 36
CELL_W = round(CELL_H * 0.6)


def render(columns, rows, lines, color="#ffffff", outline=True):
    """The controller's OSD as a picture with a transparent background (called in Qt's image-loading thread)."""
    from PySide6.QtGui import QColor, QFont, QImage, QPainter

    image = QImage(max(1, columns) * CELL_W, max(1, rows) * CELL_H, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    if not lines:
        return image
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        font = QFont("Consolas")
        font.setBold(True)
        font.setPixelSize(round(CELL_H * 0.9))
        painter.setFont(font)
        shadow, ink = QColor(0, 0, 0, 230), QColor(color)
        offsets = ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)) if outline else ()
        for row, line in enumerate(lines[:rows]):
            for col, ch in enumerate(line[:columns]):
                if ch == " ":
                    continue
                x, y = col * CELL_W, row * CELL_H
                if offsets:
                    painter.setPen(shadow)
                    for dx, dy in offsets:
                        painter.drawText(x + dx, y + dy, CELL_W, CELL_H, Qt.AlignCenter, ch)
                painter.setPen(ink)
                painter.drawText(x, y, CELL_W, CELL_H, Qt.AlignCenter, ch)
    finally:
        painter.end()
    return image


def image_provider(screen):
    """QML's «image://fcosd/<frame>/<rrggbb>/<outline>»: the screen drawn off the GUI thread (Image.asynchronous)."""
    from PySide6.QtQuick import QQuickImageProvider

    class FcOsdImages(QQuickImageProvider):
        def __init__(self):
            super().__init__(QQuickImageProvider.ImageType.Image)
            self._cache = (None, None)

        def requestImage(self, image_id, size, requested_size):
            parts = str(image_id).split("/")
            color = "#" + parts[1] if len(parts) > 1 and parts[1] else "#ffffff"  # no «#» in the address
            outline = len(parts) < 3 or parts[2] != "0"
            columns, rows, lines = screen.picture()
            key = (columns, rows, tuple(lines), color, outline)
            if self._cache[0] != key:
                self._cache = (key, render(columns, rows, lines, color, outline))
            image = self._cache[1]
            if size is not None:
                try:
                    size.setWidth(image.width())
                    size.setHeight(image.height())
                except Exception:
                    pass
            return image

    return FcOsdImages()
