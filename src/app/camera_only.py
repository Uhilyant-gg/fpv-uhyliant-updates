"""The recording and the broadcast while the station's window is minimised: Windows draws nothing of it then, so no
picture of the flight screen can be made (bench 2.1.52: 15 s minimised = a hole of 15 s in the file, only the sound went
on). The camera's own frames still come: they take the screen picture's place, in its size, with a mark that says why
the OSD and the windows are gone. Fewer a second than usual: they are made on the screen's thread."""

import time

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter

FPS = 15
SILENT_S = 2.0  # not minimised, but no screen picture for this long: the same
MARK = "вікно згорнуто · лише камера 1"
MARK_SILENT = "лише камера 1"


class CameraOnly:
    def __init__(self, clock):
        self._clock = clock
        self._hidden = False
        self.begin()

    def begin(self):
        """A new recording or broadcast: its screen pictures are not known yet."""
        self._size = None
        self._screen_at = None
        self._last = float("-inf")

    def set_hidden(self, hidden):
        self._hidden = bool(hidden)
        _made.clear()

    def screen(self, image):
        """A picture of the flight screen came."""
        self._screen_at = self._clock()
        self._size = (image.width(), image.height())

    def picture(self, frame):
        """The camera's frame as a picture for the file, or None: the screen's own pictures come, or it is too early."""
        now = self._clock()
        silent = self._screen_at is not None and now - self._screen_at >= SILENT_S
        if not (self._hidden or silent) or now - self._last < 0.9 / FPS:
            return None
        image = shared(frame, self._size, MARK if self._hidden else MARK_SILENT)
        if image is not None:
            self._last = now
        return image


_made = {}  # {(size, mark): (time.monotonic(), picture)}, the newest only


def shared(frame, size, mark):
    """The recording and the broadcast together get one picture: it is made once for both, on the screen's thread."""
    at, picture = _made.get((size, mark), (float("-inf"), None))
    if picture is not None and time.monotonic() - at < 0.8 / FPS:
        return picture
    image = frame.toImage()
    if image is None or image.isNull():
        return None
    picture = fitted(image, size, mark)
    _made.clear()
    _made[(size, mark)] = (time.monotonic(), picture)
    return picture


def fitted(image, size, mark):
    """The whole picture inside `size` (the file's pictures never change their size), black bars, the mark below."""
    width, height = size or (image.width(), image.height())
    out = QImage(width, height, QImage.Format.Format_RGB32)
    out.fill(QColor("black"))
    fit = image.size().scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(QRect((width - fit.width()) // 2, (height - fit.height()) // 2, fit.width(), fit.height()), image)
    draw_mark(painter, height, mark)
    painter.end()
    return out


def draw_mark(painter, height, mark):
    font = QFont("Segoe UI")
    font.setPixelSize(max(12, height // 36))
    painter.setFont(font)
    box = painter.fontMetrics().boundingRect(mark).adjusted(-10, -5, 10, 5)
    box.moveBottomLeft(QRect(12, 0, 1, height - 12).bottomLeft())
    painter.fillRect(box, QColor(0, 0, 0, 170))
    painter.setPen(QColor("white"))
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, mark)
