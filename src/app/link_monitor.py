"""Watches the live link in flight by the video frames that actually arrive.

The player's own state is not enough: with video pushed over UDP the player keeps
"playing" when packets stop. So the monitor counts frames from the video sink and
declares the link lost when none arrived for a moment, tells for how long, and
says when the link is back. Recovery itself is automatic and unlimited.
"""

from __future__ import annotations

import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtMultimedia import QVideoSink
from frame_tap import LatestFrame
import camera_journal
import thread_start

LOST_AFTER_S = 1.0
# The first frame after entering the flight screen may take a few seconds.
STARTUP_GRACE_S = 8.0
RESTORED_SHOWN_S = 3.0
# A photo from the camera itself replaces the last video frame (owner, 2026-12-09; camera_photo): asked at the loss
# and again this often while the video stays lost (the camera may answer over SSH while the video does not come).
PHOTO_EVERY_S = 10.0
# With UDP push the player reports no error when packets stop, so while the link
# is lost the monitor itself re-opens the video: at once, then as a safety net this
# often. A re-opened player waits for the camera by itself and opening takes ~1.5 s,
# so re-opening more often would only interrupt it and slow the recovery down.
RETRY_EVERY_S = 10.0
# The link graph on the flight bar: frames received in each of the last seconds.
HISTORY_SECONDS = 60
REBOOT_EXPECTED_S = 60  # the station's own camera reboot: the video is back in about this long
# When the link is lost the picture stays under the OSD (owner, 2026-12-03), marked as the last frame, instead
# of going black. Owner, 2026-12-05: the very last frame the camera sent, full size and not darkened — the newest
# frame is only kept (a reference, no copy) and turned into a picture once, at the moment of the loss.


# Owner, 2026-12-05 («А + Г»): after an unrecoverable loss the relay holds the last clean frame until a key
# frame (rtp_relay.FrameGate). Packets still come then: that pause is not a lost link (no re-opening), and
# the picture says «⏸ втрати» while it lasts and a moment after.


class LinkMonitor(QObject):
    changed = Signal()
    retryNeeded = Signal()
    _frameSaved = Signal(int, str)  # (loss episode, file) of the last video frame, saved in a thread
    _photoDone = Signal(int, str)  # (loss episode, file) from the photo thread to the GUI thread

    def __init__(self, clock=time.monotonic, tick_ms=500, snapshot_dir=None, run_async=True):
        super().__init__()
        self._clock = clock
        self._sink = None
        self._frame_tap = LatestFrame(self._frame, self)
        self._active = False
        self._last_frame = None
        self._lost_since = None
        self._restored_at = None
        self._seen_frame = False
        self._last_retry = None
        self._history = []
        self._count = 0
        self._frames_total = 0  # frames of this video since it was opened («Зв’язок» → «Кадрів отримано»)
        self._bucket_start = None
        self._size = ""
        self._snapshot = None  # QImage of a recent frame
        self._snapshot_at = None
        self._snapshot_url = ""
        self._snapshot_dir = Path(snapshot_dir) if snapshot_dir else Path(tempfile.gettempdir())
        self._snapshot_n = 0
        # () -> JPEG bytes or None, from the camera itself (startup: camera_photo over the station's login); slow,
        # called only in its own thread. None = no camera photos (the last video frame stays).
        self.photo = None
        self._episode = 0  # counts losses: a photo that arrives after the video came back is dropped
        self._photo_busy = False
        self._photo_asked = None
        self._photo_at = None  # when the shown camera photo was taken (None: the video frame is shown)
        self._photo_n = 0
        self._photoDone.connect(self._photo_arrived)
        self._frameSaved.connect(self._frame_saved)
        self._run_async = run_async
        # () -> (held now, held now or a moment ago): the main video's relay (main.py); never raises.
        self.paused = lambda: (False, False)
        # () -> how many times the main video's camera started its stream again (rtp_relay.stream_restarts): a new
        # stream while the link is lost (the camera restarted in flight) re-opens the player at once, not in 10 s.
        self.restarts = lambda: 0
        self._restarts_seen = 0
        # () -> seconds since the station began restarting a camera, None when it does not (camera_journal): the lost
        # video is then «Камера перезавантажується», not a lost link with its causes (bench 2.1.36 row 16).
        self.station_restart = camera_journal.station_restart
        self._held = False
        # () -> may the camera's video come to this station at all (not camera_agent.video_elsewhere): another station of the
        # group flies the camera and gets its video, so no frames here is no loss (two PCs, 2026-12-31).
        self.expected = lambda: True
        self._elsewhere = False
        self._first_awaited = False  # this station became the pilot; no frame came to it yet
        self._timer = QTimer(self)
        self._timer.setInterval(tick_ms)
        self._timer.timeout.connect(self.evaluate)

    @Property(bool, notify=changed)
    def lost(self):
        return self._lost_since is not None

    @Property(int, notify=changed)
    def lostSeconds(self):
        return int(self._clock() - self._lost_since) if self._lost_since is not None else 0

    @Property(int, notify=changed)
    def framesReceived(self):
        """Frames shown since this video was opened (counted per frame, told once a second with the fps)."""
        return self._frames_total

    def frame_age(self):
        """(seconds since the newest frame, whether any frame came at all); (None, False) off the flight screen or
        before the first one (link_panel)."""
        if not self._active or not self._seen_frame or self._elsewhere:
            return None, False
        return max(0.0, self._clock() - self._last_frame), True

    def video_expected(self) -> bool:
        """Is the camera's video meant for this station now; what is not known counts as meant (an alarm stays)."""
        try:
            return self.expected() is not False
        except Exception:  # noqa: BLE001 - the monitor never stops on a question about the pilot
            return True

    @Property(bool, notify=changed)
    def videoElsewhere(self):
        """No picture here by design: the video goes to the station that flies the camera. False while frames come."""
        return self._elsewhere

    def video_wait(self) -> str:
        """Why there is no picture although nothing is lost (arm_block): "elsewhere", "arriving" (a new pilot before the
        first frame), "" = neither."""
        if not self._active:
            return ""
        return "elsewhere" if self._elsewhere else "arriving" if self._first_awaited else ""

    def _look_where(self, now) -> bool:
        """The video stopped or started being meant for this station (a handover, a takeover): right at once."""
        fresh = self._seen_frame and now - self._last_frame <= LOST_AFTER_S
        elsewhere = not fresh and not self.video_expected()
        if elsewhere == self._elsewhere:
            return False
        self._elsewhere = elsewhere
        self._first_awaited = not elsewhere and not fresh
        if elsewhere:
            # No loss, no last frame, no photo from the pilot's camera; one already asked is dropped.
            self._lost_since = self._restored_at = None
            self._snapshot, self._snapshot_url = None, ""
            self._photo_at, self._photo_asked = None, None
            self._episode += 1
        elif not fresh:
            # The new pilot: the first frame is waited for as after «▶», and the video is opened at once.
            self._last_frame, self._seen_frame = now, False
            self._last_retry = now
            self.retryNeeded.emit()
        return True

    @Slot()
    def pilotChanged(self):
        """Who flies the camera may have changed: looked at now, told only when it did."""
        if self._active and self._look_where(self._clock()):
            self.changed.emit()

    def _restart_s(self):
        try:
            return self.station_restart()
        except Exception:  # noqa: BLE001 - the monitor never stops on a journal question
            return None

    @Property(bool, notify=changed)
    def rebooting(self):
        """The video is gone because the station itself restarts the camera (an update, «Перезапустити камеру»)."""
        return self.lost and self._restart_s() is not None

    @Property(bool, notify=changed)
    def cameraRestarting(self):
        """The station itself restarts the flown camera now (from the command until a moment after it is back): what
        comes through the camera — its agent, the flight controller's data — is silent on purpose."""
        return self._restart_s() is not None

    @Property(bool, notify=changed)
    def justRestored(self):
        return self._restored_at is not None and self._clock() - self._restored_at < RESTORED_SHOWN_S

    @Property("QVariantList", notify=changed)
    def history(self):
        return list(self._history)

    @Property(str, notify=changed)
    def frameSize(self):
        """Width × height of the frames actually shown."""
        return self._size

    @Property(int, notify=changed)
    def fps(self):
        return self._history[-1] if self._history else 0

    @Property(str, notify=changed)
    def lastFrameUrl(self):
        """The last frame before the link was lost (a file), shown under the OSD; "" while the video plays."""
        return self._snapshot_url if self._lost_since is not None else ""

    @Property(bool, notify=changed)
    def lastFramePhoto(self):
        """What stays on the screen is a photo the camera made after the loss, not the last video frame."""
        return self.lastFrameUrl != "" and self._photo_at is not None

    @Property(int, notify=changed)
    def photoSeconds(self):
        """How long ago the camera made the photo on the screen."""
        return int(self._clock() - self._photo_at) if self._photo_at is not None and self.lost else 0

    @Property(bool, notify=changed)
    def lastFrameShown(self):
        """The last frame before the loss is on the screen (the banner says so)."""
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
        n, episode = self._snapshot_n, self._episode
        path = self._snapshot_dir / f"fpv-last-frame-{n % 2}.jpg"

        def save():  # the JPEG (30–150 ms at 1080p) in a thread: the loss is exactly when the screen must not stand
            url = ""
            try:
                if image.save(str(path), "JPG", 92):
                    url = QUrl.fromLocalFile(str(path)).toString() + f"?n={n}"
            except (OSError, RuntimeError):
                pass
            self._frameSaved.emit(episode, url)

        if self._run_async:
            thread_start.start(threading.Thread(target=save, name="last-frame", daemon=True))
        else:
            save()

    def _frame_saved(self, episode, url):
        if url and episode == self._episode and self._lost_since is not None and not self._snapshot_url:
            self._snapshot_url = url  # a camera photo that came first stays
            self.changed.emit()

    @Property(bool, notify=changed)
    def held(self):
        """The screen keeps the last clean frame after lost packets (or did a moment ago): «⏸ втрати»."""
        return self._held and not self.lost

    def _new_stream(self):
        """(the camera started a new stream since the last look, the count now)."""
        try:
            count = int(self.restarts() or 0)
        except Exception:  # noqa: BLE001 - the monitor never stops on a relay question
            return False, self._restarts_seen
        return count != self._restarts_seen, count

    def _pause(self):
        try:
            now_held, recent = self.paused()
            return bool(now_held), bool(recent)
        except Exception:  # noqa: BLE001 - the monitor never stops on a relay question
            return False, False

    @Property(str, notify=changed)
    def text(self):
        if self.lost and (since := self._restart_s()) is not None:
            left = round(REBOOT_EXPECTED_S - since)
            return "Камера перезапускається · " + (f"~{left} с" if left > 0 else "ще кілька секунд")
        if self.lost:
            return f"Зв’язок із камерою втрачено · {self.lostSeconds} с · відновлюю автоматично"
        if self.justRestored:
            return "Зв’язок відновлено"
        return ""

    @Slot(QVideoSink)
    def setVideoSink(self, sink):
        self._sink = sink
        self._frame_tap.watch(sink)  # only the newest frame waits (frame_tap)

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
        self._frames_total = 0
        self._bucket_start = self._clock() if active else None
        self._snapshot, self._snapshot_at, self._snapshot_url = None, None, ""
        self._photo_at, self._photo_asked = None, None
        self._episode += 1
        self._restarts_seen = self._new_stream()[1]
        self._elsewhere = active and not self.video_expected()
        self._first_awaited = False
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
        self._first_awaited = False
        if self._elsewhere:  # frames do come: they are shown
            self._elsewhere = False
            self.changed.emit()
        self._count += 1
        self._frames_total += 1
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
            self._photo_at, self._photo_asked = None, None
            self._episode += 1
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
        self._look_where(now)
        limit = LOST_AFTER_S if self._seen_frame else STARTUP_GRACE_S
        holding, self._held = self._pause()
        new_stream, self._restarts_seen = self._new_stream()
        if self._elsewhere:
            pass  # the pilot's station has the video: nothing is lost here, nothing to re-open or to photograph
        elif holding and self._lost_since is None:
            pass  # packets come, the picture waits for a key frame: not a lost link
        elif self._lost_since is None and now - self._last_frame > limit:
            self._lost_since = self._last_frame
            self._write_snapshot()
            self._last_retry = now
            self.retryNeeded.emit()
            self._ask_photo(now)
        elif self._lost_since is not None and (new_stream or now - self._last_retry >= RETRY_EVERY_S):
            self._last_retry = now
            self.retryNeeded.emit()
        if self._lost_since is not None and self._photo_asked is not None and now - self._photo_asked >= PHOTO_EVERY_S:
            self._ask_photo(now)
        if self._restored_at is not None and now - self._restored_at >= RESTORED_SHOWN_S:
            self._restored_at = None
        self.changed.emit()

    def _ask_photo(self, now):
        """The camera's own photo, in a thread (an SSH login may take seconds); one request at a time."""
        self._photo_asked = now
        if self.photo is None or self._photo_busy:
            return
        self._photo_busy = True
        episode = self._episode
        thread_start.start(
            threading.Thread(target=self._take_photo, args=(episode,), name="camera-photo", daemon=True),
            self._photo_refused,
        )

    def _photo_refused(self):
        """No memory for its thread: the next one is asked in PHOTO_EVERY_S, of the camera of then."""
        self._photo_busy = False

    def _take_photo(self, episode):
        path = ""
        try:
            data = self.photo()
            if data:
                self._photo_n += 1
                target = self._snapshot_dir / f"fpv-camera-photo-{self._photo_n % 2}.jpg"
                target.write_bytes(data)
                path = str(target)
        except Exception:  # noqa: BLE001 - no photo: the last video frame stays
            path = ""
        self._photoDone.emit(episode, path)

    @Slot(int, str)
    def _photo_arrived(self, episode, path):
        self._photo_busy = False
        if not path or episode != self._episode or self._lost_since is None:
            return
        self._photo_at = self._clock()
        self._snapshot_url = QUrl.fromLocalFile(path).toString() + f"?p={self._photo_n}"
        self.changed.emit()
