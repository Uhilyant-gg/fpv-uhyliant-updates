"""The recording and the broadcast while the station's window is minimised: Windows draws nothing of it then, so no
picture of the flight screen can be made (bench 2.1.52: 15 s minimised = a hole of 15 s in the file, only the sound went
on). The camera's own frames still come: they take the screen picture's place, in its size, with a mark that says why
the OSD and the windows are gone."""

import threading
import time

from PySide6.QtCore import QObject, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat

import gui_offload

FPS = 15
HUNG_S = 3.0  # a picture takes milliseconds: one not ready by then never comes, its thread is given up (gui_offload)
SILENT_S = 2.0  # not minimised, but no screen picture for this long: the same
MARK = "вікно згорнуто · лише камера 1"
MARK_SILENT = "лише камера 1"


class CameraOnly(QObject):
    """One taker of such pictures (the recording, the broadcast). ``take(picture)`` is called on the screen's thread."""

    _made = Signal(object, int)

    def __init__(self, clock, take, parent=None):
        super().__init__(parent)
        self._clock = clock
        self._take = take
        self._hidden = False
        self._round = 0
        self._made.connect(self._arrived)
        self.begin()

    def begin(self):
        """A new recording or broadcast: its screen pictures are not known yet."""
        self._round += 1  # a picture still being made is not for it
        self._size = None
        self._screen_at = None
        self._last = float("-inf")

    def set_hidden(self, hidden):
        self._hidden = bool(hidden)

    def screen(self, image):
        """A picture of the flight screen came."""
        self._screen_at = self._clock()
        self._size = (image.width(), image.height())

    def _needed(self):
        return self._hidden or (self._screen_at is not None and self._clock() - self._screen_at >= SILENT_S)

    def offer(self, frame):
        """A frame of the camera: its picture is made for `take`, unless the screen's own come or it is too early."""
        now = self._clock()
        if not self._needed() or now - self._last < 0.9 / FPS:
            return
        mark, mine = MARK if self._hidden else MARK_SILENT, self._round
        if MAKER.ask(frame, self._size, mark, lambda picture: self._made.emit(picture, mine)):
            self._last = now

    def _arrived(self, picture, mine):
        if mine == self._round and self._needed():  # the screen's own came back meanwhile: this one is late
            self._take(picture)


class Maker:
    """Makes the pictures in a thread of its own: on the screen's thread one took 14 ms on average, up to 41 ms, the first 252 ms
    (1920x1080, measured on Windows 2026-12-25). One picture serves everybody who asks for the same; while one is being
    made the next is left out: never a queue."""

    def __init__(self, submit=None, limit_s=HUNG_S):
        self.submit = submit or gui_offload.Worker("camera-only", limit_s=limit_s).submit
        self._lock = threading.Lock()
        self._job = None  # the newest: {key, at, picture, takers}; picture None = being made

    def ask(self, frame, size, mark, taker):
        """False: busy with another one, ask with the next frame."""
        with self._lock:
            job = self._job
            if job and job["key"] == (size, mark) and time.monotonic() - job["at"] < 0.8 / FPS:
                picture = job["picture"]
                if picture is None:
                    job["takers"].append(taker)
                    return True
            else:
                picture = None
                if job and job["picture"] is None:
                    return False
                job = self._job = {"key": (size, mark), "at": time.monotonic(), "picture": None, "takers": [taker]}
        if picture is not None:
            taker(picture)
        else:
            self.submit(lambda: self._make(job, frame, size, mark), lambda: self._give_up(job))
        return True

    def _give_up(self, job):
        """Hung in the graphics driver: the next frame's picture is made by a new thread, this one is not waited for."""
        with self._lock:
            if self._job is job:
                self._job = None

    def warm(self):
        """At the station's start: the first picture of a thread prepares the graphics card for it, and everything in Python
        stands meanwhile (about 90 ms, measured 2026-12-25). Not in flight, at the moment the window is minimised."""

        def job():
            blank = QVideoFrame(QVideoFrameFormat(QSize(64, 64), QVideoFrameFormat.PixelFormat.Format_NV12))
            fitted(blank.toImage(), (640, 360), MARK)

        self.submit(job)

    def _make(self, job, frame, size, mark):
        picture = None
        try:
            image = frame.toImage()
            if image is not None and not image.isNull():
                picture = fitted(image, size, mark)
        finally:
            with self._lock:
                mine = self._job is job  # False: given up meanwhile, newer pictures went already
                job["picture"], takers = picture, job["takers"]
                if mine and picture is None:
                    self._job = None
        if mine and picture is not None:
            for taker in takers:
                taker(picture)


MAKER = Maker()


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
    return out.convertToFormat(
        QImage.Format.Format_RGBA8888
    )  # what the recorder wants: not converted on the screen's thread


def draw_mark(painter, height, mark):
    font = QFont("Segoe UI")
    font.setPixelSize(max(12, height // 36))
    painter.setFont(font)
    box = painter.fontMetrics().boundingRect(mark).adjusted(-10, -5, 10, 5)
    box.moveBottomLeft(QRect(12, 0, 1, height - 12).bottomLeft())
    painter.fillRect(box, QColor(0, 0, 0, 170))
    painter.setPen(QColor("white"))
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, mark)
