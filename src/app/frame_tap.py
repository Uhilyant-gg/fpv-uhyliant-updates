"""The main video's frames to a handler on the screen's thread: only the newest one waits, never a queue.

The player puts frames into the video output from its pacing thread. A plain connection to
``QVideoSink.videoFrameChanged`` from an object on the screen's thread is a queued one: every frame becomes an
event that holds the whole decoded picture until the screen's thread gets to it. While that thread was busy
(2.0.62: the flight controller's MSP stream re-evaluated the whole screen) the events piled up by the thousand —
the station grew by gigabytes within minutes (owner, 2026-12-07). Here the frame is taken in the thread that
shows it (a direct connection, only a reference kept) and one wake-up is sent; a newer frame replaces the waiting
one. So at most one frame per watcher waits, however long the screen's thread is busy.
"""

import threading

from PySide6.QtCore import QObject, Qt, Signal


class LatestFrame(QObject):
    _wake = Signal()

    def __init__(self, handler, parent=None):
        super().__init__(parent)
        self._handler = handler
        # Made on the screen's thread. A plain Python check: QThread.currentThread() in the pacing thread would
        # make Qt wrap a foreign thread for every watcher (a CI test hung on such a wrapper).
        self._owner = threading.get_ident()
        self._lock = threading.Lock()
        self._frame = None
        self._waiting = False
        self._sink = None
        self.replaced = 0  # frames that a newer one replaced before the screen's thread took them
        self._wake.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    @property
    def sink(self):
        return self._sink

    def watch(self, sink):
        """Watch this sink's frames (None: none). The same sink again changes nothing."""
        if sink is self._sink:
            return
        if self._sink is not None:
            try:
                self._sink.videoFrameChanged.disconnect(self._take)
            except (RuntimeError, TypeError):
                pass
        self._sink = sink
        with self._lock:
            self._frame, self._waiting = None, False
        if sink is not None:
            sink.videoFrameChanged.connect(self._take, Qt.ConnectionType.DirectConnection)

    def _take(self, frame):
        """In the thread that put the frame into the sink."""
        if threading.get_ident() == self._owner:
            self._handler(frame)  # already on the screen's thread: at once, as before
            return
        with self._lock:
            if self._waiting:
                self.replaced += 1
            first = not self._waiting
            self._frame, self._waiting = frame, True
        if first:
            self._wake.emit()

    def _deliver(self):
        with self._lock:
            frame, self._frame, self._waiting = self._frame, None, False
        if frame is not None:
            self._handler(frame)
