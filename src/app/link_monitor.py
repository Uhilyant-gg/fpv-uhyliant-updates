"""Watches the live link in flight by the video frames that actually arrive.

The player's own state is not enough: with video pushed over UDP the player keeps
"playing" when packets stop. So the monitor counts frames from the video sink and
declares the link lost when none arrived for a moment, tells for how long, and
says when the link is back. Recovery itself is automatic and unlimited.
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtMultimedia import QVideoSink
from simulation import NOT_SIMULATED, Simulated

LOST_AFTER_S = 1.0
# The first frame after entering the flight screen may take a few seconds.
STARTUP_GRACE_S = 8.0
RESTORED_SHOWN_S = 3.0
# With UDP push the player reports no error when packets stop, so while the link
# is lost the monitor itself re-opens the video: at once, then as a safety net this
# often. A re-opened player waits for the camera by itself and opening takes ~1.5 s,
# so re-opening more often would only interrupt it and slow the recovery down.
RETRY_EVERY_S = 10.0
# The link graph on the flight bar: frames received in each of the last seconds.
HISTORY_SECONDS = 60
# When the link is lost the picture stays under the OSD (owner, 2026-12-03), marked as the last frame, instead
# of going black. Owner, 2026-12-05: the very last frame the camera sent, full size and not darkened — the newest
# frame is only kept (a reference, no copy) and turned into a picture once, at the moment of the loss.


# Owner, 2026-12-05 («А + Г»): after an unrecoverable loss the relay holds the last clean frame until a key
# frame (rtp_relay.FrameGate). Packets still come then: that pause is not a lost link (no re-opening), and
# the picture says «⏸ втрати» while it lasts and a moment after.


class LinkMonitor(Simulated, QObject):
    changed = Signal()
    retryNeeded = Signal()

    def __init__(self, clock=time.monotonic, tick_ms=500, snapshot_dir=None):
        super().__init__()
        self._clock = clock
        self._sink = None
        self._active = False
        self._last_frame = None
        self._lost_since = None
        self._restored_at = None
        self._seen_frame = False
        self._last_retry = None
        self._history = []
        self._count = 0
        self._bucket_start = None
        self._size = ""
        self._snapshot = None  # QImage of a recent frame
        self._snapshot_at = None
        self._snapshot_url = ""
        self._snapshot_dir = Path(snapshot_dir) if snapshot_dir else Path(tempfile.gettempdir())
        self._snapshot_n = 0
        # () -> (held now, held now or a moment ago): the main video's relay (main.py); never raises.
        self.paused = lambda: (False, False)
        self._held = False
        self._timer = QTimer(self)
        self._timer.setInterval(tick_ms)
        self._timer.timeout.connect(self.evaluate)

    @Property(bool, notify=changed)
    def lost(self):
        if (v := self.simulated('lost')) is not NOT_SIMULATED:
            return v
        return self._lost_since is not None

    @Property(int, notify=changed)
    def lostSeconds(self):
        if (v := self.simulated('lostSeconds')) is not NOT_SIMULATED:
            return v
        return int(self._clock() - self._lost_since) if self._lost_since is not None else 0

    @Property(bool, notify=changed)
    def justRestored(self):
        if (v := self.simulated('justRestored')) is not NOT_SIMULATED:
            return v
        return self._restored_at is not None and self._clock() - self._restored_at < RESTORED_SHOWN_S

    @Property("QVariantList", notify=changed)
    def history(self):
        if (v := self.simulated('history')) is not NOT_SIMULATED:
            return v
        return list(self._history)

    @Property(str, notify=changed)
    def frameSize(self):
        """Width × height of the frames actually shown."""
        if (v := self.simulated('frameSize')) is not NOT_SIMULATED:
            return v
        return self._size

    @Property(int, notify=changed)
    def fps(self):
        if (v := self.simulated('fps')) is not NOT_SIMULATED:
            return v
        return self._history[-1] if self._history else 0

    @Property(str, notify=changed)
    def lastFrameUrl(self):
        """The last frame before the link was lost (a file), shown under the OSD; "" while the video plays."""
        if (v := self.simulated('lastFrameUrl')) is not NOT_SIMULATED:
            return v
        return self._snapshot_url if self._lost_since is not None else ""

    @Property(bool, notify=changed)
    def lastFrameShown(self):
        """The last frame before the loss is on the screen (the banner says so)."""
        if (v := self.simulated('lastFrameShown')) is not NOT_SIMULATED:
            return v
        return self.lastFrameUrl != ""

    def _keep_snapshot(self, frame):
        self._snapshot = frame  # the newest frame; made into a picture only when the link is lost

    def _write_snapshot(self):
        """At the moment of the loss: the very last frame, full size, into a file for QML (a new name each time)."""
        self._snapshot_url = ""
        if self._snapshot is None:
            return
        try:
            image = self._snapshot.toImage()
        except (AttributeError, RuntimeError):
            return
        if image is None or image.isNull():
            return
        self._snapshot_n += 1
        path = self._snapshot_dir / f"fpv-last-frame-{self._snapshot_n % 2}.jpg"
        try:
            if image.save(str(path), "JPG", 92):
                self._snapshot_url = QUrl.fromLocalFile(str(path)).toString() + f"?n={self._snapshot_n}"
        except (OSError, RuntimeError):
            pass

    @Property(bool, notify=changed)
    def held(self):
        """The screen keeps the last clean frame after lost packets (or did a moment ago): «⏸ втрати»."""
        if (v := self.simulated('held')) is not NOT_SIMULATED:
            return v
        return self._held and not self.lost

    def _pause(self):
        try:
            now_held, recent = self.paused()
            return bool(now_held), bool(recent)
        except Exception:  # noqa: BLE001 - the monitor never stops on a relay question
            return False, False

    @Property(str, notify=changed)
    def text(self):
        if (v := self.simulated('text')) is not NOT_SIMULATED:
            return v
        if self.lost:
            return f"Зв’язок із камерою втрачено · {self.lostSeconds} с · відновлюю автоматично"
        if self.justRestored:
            return "Зв’язок відновлено"
        return ""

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
        if sink is not None:
            sink.videoFrameChanged.connect(self._frame)

    @property
    def watching(self):
        """True while the flight screen watches the video."""
        return self._active

    @Slot(bool)
    def setActive(self, active):
        """In flight the link is watched; on the home screen it is not."""
        active = bool(active)
        if active == self._active:
            return
        self._active = active
        self._last_frame = self._clock() if active else None
        self._seen_frame = False
        self._lost_since = None
        self._restored_at = None
        self._last_retry = None
        self._history = []
        self._count = 0
        self._bucket_start = self._clock() if active else None
        self._snapshot, self._snapshot_at, self._snapshot_url = None, None, ""
        if active:
            self._timer.start()
        else:
            self._timer.stop()
        self.changed.emit()

    def _frame(self, frame=None):
        # Stopping or re-opening the player sends an empty frame: that is not video.
        try:
            if frame is not None and not frame.isValid():
                return
        except AttributeError:
            pass
        self._last_frame = self._clock()
        self._seen_frame = True
        self._count += 1
        if frame is not None:
            self._keep_snapshot(frame)
        try:
            size = f"{frame.width()}×{frame.height()}"
        except AttributeError:
            size = self._size
        if size != self._size:
            self._size = size
            self.changed.emit()
        if self._lost_since is not None:
            self._lost_since = None
            self._restored_at = self._clock()
            self.changed.emit()

    @Slot()
    def evaluate(self):
        if not self._active:
            return
        now = self._clock()
        while now - self._bucket_start >= 1.0:
            self._history.append(self._count)
            self._count = 0
            self._bucket_start += 1.0
        del self._history[:-HISTORY_SECONDS]
        limit = LOST_AFTER_S if self._seen_frame else STARTUP_GRACE_S
        holding, self._held = self._pause()
        if holding and self._lost_since is None:
            pass  # packets come, the picture waits for a key frame: not a lost link
        elif self._lost_since is None and now - self._last_frame > limit:
            self._lost_since = self._last_frame
            self._write_snapshot()
            self._last_retry = now
            self.retryNeeded.emit()
        elif self._lost_since is not None and now - self._last_retry >= RETRY_EVERY_S:
            self._last_retry = now
            self.retryNeeded.emit()
        if self._restored_at is not None and now - self._restored_at >= RESTORED_SHOWN_S:
            self._restored_at = None
        self.changed.emit()
