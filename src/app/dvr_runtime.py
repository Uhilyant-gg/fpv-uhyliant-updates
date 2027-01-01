"""Flight video recording (DVR) started and stopped by the pilot.

Frames come from the video sink of the primary player, so the recording is
exactly the picture shown on screen, encoded into an MP4 file by the station's
own recorder (dvr_own) or, when that one fails, by the spare one in a process of
its own (dvr_spare). Qt's recorder is not used: it crashed its process (docs/notes/video.md).
The recordings folder is a station setting, not part of a vehicle preset.

Sound (owner, 2026-12-09): the camera's microphone (camera_audio, 48 kHz mono) goes into the same file as AAC, each
piece at the moment it came, on the video frames' own clock. The sound track never stops: silence stands in wherever the
camera sends none (a recording from a camera without sound simply has a silent track).
"""

from __future__ import annotations

import app_paths
import gui_offload

import os
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    Property,
    QCoreApplication,
    QEventLoop,
    QObject,
    QStorageInfo,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtMultimedia import (
    QVideoFrame,
    QVideoSink,
)

import crash_mp4
import dvr
import dvr_join
import dvr_own
import dvr_spare
import flight_recorder
from camera_only import CameraOnly
from local_path import local_path
from frame_tap import LatestFrame

FOLDER_KEY = "recording/folder"
DISK_CHECK_EVERY_TICKS = 10
# REC is never shown without a growing file (audit 2.1.48, V6): the file's size is looked at this often, and frames
# that went to the encoder for GROW_S without one more byte on the disk mean the disk is gone or stuck.
SIZE_CHECK_EVERY_TICKS = 5
GROW_S = 20.0
GROW_FRAMES = 60
START_WAIT_MS = 6000  # REC: the chosen folder gives no answer this long (a sleeping disk wakes in less): a spare one
MOVE_WAIT_S = 20.0  # no spare folder answers this long: there is none
DISKS_MAX = 6  # disk threads at most: each one left behind stands on a disk that does not answer
# The station's own recorder (dvr_own.py, owner 2026-12-24): one file that opens after a crash, nothing to join. When its
# encoder fails, or none works here, the record goes on in the spare one (dvr_spare.py), whose encoder runs in another
# process: its crash is not the station's. False = every record in the spare one. Records left in parts by older versions
# are still joined to one file (dvr_join).
OWN_RECORDER = True
RESUME_WAIT_S = 15.0  # no place for the next file within this: the record stops and says so
SPARES_MAX = 4  # spare recorders one after another in one record; then it stops and says so
JOIN_EXIT_S = 20.0  # closing the station waits this long for the record to become one file; else the next start joins
UNJOINED_KEY = "dvr/unjoined"
MOVED_KEY = "dvr/moved"  # the videos that went to a spare folder: «Відео» shows them and finds their flights
MOVED_MAX = 200
NOTES = ("main", "place", "part", "second")  # the status line's sentences, in this order
# FAT32 (most USB sticks) takes no file over 4 GB: the record goes on in a new file a little before that.
FILE_LIMIT = 4 * 1024**3 - 128 * 1024**2
FAT_NAMES = ("fat", "fat16", "fat32", "vfat", "msdos")
AUDIO_RATE = 48000  # camera_audio.RATE
AUDIO_PIECE_US = 20_000  # one Opus frame: it came this long after its first sample
AUDIO_LATE_US = 150_000  # the camera's sound is waited for this long, then silence stands in
AUDIO_OVERLAP_US = 60_000  # sound this far behind what is already written: its start is dropped (no echo, no drift)
SILENCE_MAX_SAMPLES = AUDIO_RATE // 2  # silence goes in pieces of at most 0.5 s
SILENCE_LONG_SAMPLES = AUDIO_RATE * 2  # a longer hole (the video was away, the PC slept) is only named: the recorder
# fills it little by little (record_writer). An hour of silence in the line held the pictures up.


def _local_path(value) -> str:
    return local_path(value)


def system_default_folder() -> str:
    movies = app_paths.user_folder("Videos")
    return str(movies / "FPV Uhyliant") if movies else dvr.default_recordings_folder()


# About 30 minutes of high-bitrate FPV video.
LOW_SPACE_BYTES = 5 * 1024**3


# Recording options the pilot chooses in the Відео tab (kept in the account's settings).
OPTIONS = {
    'format': ('mp4',),  # no choice (owner 2026-12-23): a stored «mkv» falls back to MP4
    'size': ('screen', '1080', '720', '480'),
    'fps': ('source', '60', '30'),
    'quality': ('high', 'normal', 'low'),
    # What goes into the video: the clean main stream, the flight screen as the pilot sees it (also after a swap,
    # owner 2026-12-24: RecordComposite.qml), or a choice of the station's OSD and the additional windows.
    'content': ('clean', 'screen', 'custom'),
    'osd': ('0', '1'),
    'overlays': ('0', '1'),
    # The USB camera's second stream (owner decision C, 2026-12-16): «лише основне» / «основне + тепловізор» = its
    # own file beside the main one (camera_thermal.ThermalRecorder, the camera's H.265 as it came).
    'second': ('0', '1'),
    # The camera's sound in the file (owner 2026-12-16: «галочки записувати звук чи ні»): '0' = no sound track at all.
    'sound': ('1', '0'),
}
DEFAULTS = {
    'format': 'mp4',
    'size': 'screen',
    'fps': 'source',
    'quality': 'high',
    'content': 'clean',
    'osd': '1',
    'overlays': '1',
    'second': '0',
    'sound': '1',
}


def layers(options):
    """(station OSD, additional windows) that go into the video for these options."""
    content = options.get('content', 'clean')
    if content == 'screen':
        return True, True
    if content == 'custom':
        return options.get('osd') == '1', options.get('overlays') == '1'
    return False, False


SIZES = {'1080': (1920, 1080), '720': (1280, 720), '480': (854, 480)}
BITRATES = {'high': 12_000_000, 'normal': 6_000_000, 'low': 2_500_000}


def recording_options(read):
    """Valid options from settings (read(key) -> value); anything unknown falls back to the default."""
    out = {}
    for key, allowed in OPTIONS.items():
        value = str(read('dvr/' + key) or '')
        out[key] = value if value in allowed else DEFAULTS[key]
    return out


class FineClock:
    """time.monotonic() with fine steps: on Windows with Python 3.11 it moves 15.6 ms at a time, and the pictures' times
    in the file were rounded to that. The same clock otherwise (the camera's sound is timed by it); never goes back."""

    def __init__(self, coarse=time.monotonic, fine=time.perf_counter):
        self._coarse, self._fine = coarse, fine
        self._apart = None

    def __call__(self):
        fine = self._fine()
        apart = self._coarse() - fine
        if self._apart is None or apart > self._apart:  # just after a step the coarse clock is right
            self._apart = apart
        return fine + self._apart


class WaitingPipeline:
    """Between two recorders: what the failed one gave back and what comes meanwhile waits here for the next file."""

    done = True  # nothing to finish

    def __init__(self, frames, sounds, clock):
        self.frames = deque(frames)
        self.sounds = deque(sounds)
        self._bytes = sum(dvr_own.frame_bytes(frame) for frame, _ in self.frames)
        self._room = dvr_spare.room()
        self._clock = clock
        self._since = clock()

    @property
    def trouble(self):
        return "" if self._clock() - self._since < RESUME_WAIT_S else "never-started"

    def send(self, frame) -> bool:
        size = dvr_own.frame_bytes(frame)
        if len(self.frames) >= dvr_spare.WAIT_FRAMES or self._bytes + size > self._room:
            return False
        self._bytes += size
        self.frames.append((frame, frame.startTime()))
        return True

    def send_audio(self, pcm, start_us) -> bool:
        self.sounds.append((pcm, start_us))
        return True

    def stop(self):
        pass


def list_recordings(folder) -> list:
    """The video files of ``folder``, newest first, by day (touches the disk: never on the screen's thread)."""
    from datetime import date

    items = []
    try:
        files = [p for p in Path(folder).iterdir() if p.suffix.lower() in ('.mp4', '.mkv') and p.is_file()]
    except OSError:
        files = []
    today = date.today()
    stats = []
    for path in files:
        try:
            stats.append((path, path.stat()))
        except OSError:
            continue  # deleted meanwhile (code audit 2.1.26, C7): the list shows the rest
    for path, stat in sorted(stats, key=lambda item: item[1].st_mtime, reverse=True)[:500]:
        when = datetime.fromtimestamp(stat.st_mtime)
        days = (today - when.date()).days
        day = 'Сьогодні' if days == 0 else ('Вчора' if days == 1 else when.strftime('%d.%m.%Y'))
        mb = stat.st_size / 1_000_000
        items.append(
            {
                'path': str(path),
                'name': path.name,
                'day': day,
                'time': when.strftime('%H:%M'),
                'size': f'{mb:.0f} МБ' if mb >= 10 else f'{mb:.1f} МБ',
                'format': path.suffix[1:].upper(),
            }
        )
    return items


class DiskThreads:
    """One thread for the jobs on the disks. A disk that is gone may hold it for minutes (gui_offload.LIMIT_S): ``leave``
    goes on with another thread, and the old one may be used again when its disk has answered."""

    def __init__(self, submit=None):
        self._given = submit  # a test's own: there is no other
        self._lock = threading.Lock()
        self._waiting = {}  # worker -> jobs it has not finished
        self._now = self._ready = None
        if submit is None:
            self._now = self._new()

    def _new(self):
        worker = gui_offload.Worker(f'dvr-disk-{len(self._waiting) + 1}')
        self._waiting[worker] = 0
        return worker

    def submit(self, job):
        if self._given is not None:
            self._given(job)
            return
        worker = self._now
        with self._lock:
            self._waiting[worker] += 1

        def counted():
            try:
                job()
            finally:
                with self._lock:
                    self._waiting[worker] -= 1

        worker.submit(counted)

    def prepare(self):
        """The next thread is there before it is needed in flight: starting one may take long on a busy PC."""
        if self._given is None and self._ready is None and len(self._waiting) < DISKS_MAX:
            ready = self._ready = self._new()
            gui_offload.spawn(lambda: ready.submit(lambda: None))

    def leave(self):
        """Go on with a free thread. True: the jobs given from now on wait for none of those given before."""
        if self._given is not None:
            return False
        with self._lock:
            free = [w for w, jobs in self._waiting.items() if not jobs]
        if self._now in free:
            return True
        if not free and len(self._waiting) >= DISKS_MAX:
            return False
        self._now = self._ready if self._ready in free else free[0] if free else self._new()
        self._ready = None
        self.prepare()
        return True


class _Look:
    """One question to the disk of a record; ``began``: its thread has come to it (else it stands on something else)."""

    def __init__(self, path):
        self.path = path
        self.began = False


class DvrRuntime(QObject):
    changed = Signal()
    recordingChanged = Signal()
    recordingsChanged = Signal()
    _freeLooked = Signal(object, object)  # (which look, free bytes or None), from the disk worker
    _sizeLooked = Signal(object, object, bool)  # (which look, the size or None, it cannot grow much more), too
    _diskDone = Signal(object, object)  # (what to do with the answer, the answer), from the disk worker
    _joinDone = Signal(object, object)  # (the parts folder, dvr_join.Result), from the join worker

    def __init__(
        self,
        settings=None,
        clock=None,
        now=datetime.now,
        default_folder=None,
        open_url=QDesktopServices.openUrl,
        disk=None,
        fallbacks=None,
        joiner=dvr_join.join,
        join_worker=None,
        own_factory=None,
        spare_factory=dvr_spare.SpareRecorderPipeline,
    ):
        super().__init__()
        self._settings = settings or app_paths.settings()
        self._clock = clock or FineClock()
        self._now = now
        self._default_folder = default_folder or system_default_folder()
        # Where a recording goes when the chosen folder cannot take it (full, unplugged, no access): the system's
        # video folder, then the station's own data folder. A caller that names the default folder itself (a test)
        # gets no folder it did not name.
        if fallbacks is None:
            fallbacks = [self._default_folder]
            if default_folder is None:
                fallbacks.append(str(app_paths.BASE / "recordings"))
        self._fallbacks = [str(f) for f in fallbacks]
        self._own_factory = own_factory or (dvr_own.OwnRecorderPipeline if OWN_RECORDER else spare_factory)
        self._spare_factory = spare_factory
        self._spares = 0  # spare recorders this record has used
        self._unfit = set()  # encoders that failed in it
        self._before = []  # the files of this record the failed recorders left
        self._warm_at = -1e18
        self._warmed = set()
        self._warming = None  # the thread the encoders are tried in
        self._rate = 0.0  # pictures a second that come (smoothed)
        self._rate_at = None
        self._joiner = joiner
        self._join_submit = join_worker  # its own thread (made at the first join): a join never holds the disk checks
        self._join_queue = []  # parts folders waiting to become one file
        self._joining = None
        self._join_cancel = None
        self._join_notes = {}  # parts folder -> what is known of its record, for the line said when it is joined
        self._closed = False
        self._joinDone.connect(self._join_done)
        self._closing = []  # earlier files of the record that are still being finished: (pipeline, path)
        self._parts = 0
        self._first_path = None
        self._options = None
        self._moving = None  # the way to a spare folder is being looked for: what takes its answer
        self._move_at = 0.0
        self._seen_size = 0
        self._grew_at = 0.0
        self._grew_frames = 0
        self._open_url = open_url
        self._folder = str(self._settings.value(FOLDER_KEY, "") or "").strip()
        self._sink = None
        self._frame_tap = LatestFrame(self._sink_frame, self)
        self._video_available = False
        self._camera_name = ""
        self._pipeline = None
        self._recording = False
        self._finishing = False
        self._stop_reason = ""
        self._path = None
        self._started = 0.0
        self._first_frame_us = None
        self._frames = 0
        self._elapsed = 0.0
        self._ticks = 0
        self._notes = {}  # what the status line says: kind -> (text, level), see NOTES
        self._last_file = ""
        self._recordings = []
        self._min_frame_us = 0
        self._last_sent_us = None
        self._audio_samples = 0  # sound written so far (samples from the first video frame)
        self._sound = True  # this file carries the camera's sound (options['sound'] when it started)
        self._composing = False
        self._camera_only = CameraOnly(self._clock, self._camera_picture, self)
        # Code audit 2.1.26 (C7): the free space is read off the screen's thread (a sleeping USB disk or a network folder
        # may answer in seconds) and kept; the bindings read the kept value (before: two disk reads every second).
        self._disks = DiskThreads(disk)
        self._aside = disk or gui_offload.spawn  # a job on a disk that may be gone, in a thread of its own
        self._size_looking = None  # the look at the file's size that has no answer yet
        self._second_failed = False  # camera 2's own file broke
        self._free_bytes = None
        self._free_asked = False
        self._free_looking = None  # the look that has no answer yet
        self._free_again = False
        self._freeLooked.connect(self._free_done)
        self._sizeLooked.connect(self._size_done)
        self._diskDone.connect(self._disk_answered)
        self._starting = False  # the folder is being checked in the disk worker (start): which check
        self._start_late = None  # what is done when it gives no answer
        self._start_timer = QTimer(self)
        self._start_timer.setSingleShot(True)
        self._start_timer.setInterval(START_WAIT_MS)
        self._start_timer.timeout.connect(self._start_waited)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    # --- recording options and the recordings in the folder ---------------------
    @Property('QVariantMap', notify=changed)
    def options(self):
        return recording_options(lambda key: self._settings.value(key, ''))

    @Slot(str, str, result=bool)
    def setOption(self, key, value):
        if key not in OPTIONS or value not in OPTIONS[key] or self._recording:
            return False
        self._settings.setValue('dvr/' + key, value)
        self.changed.emit()
        return True

    @Property('QVariantList', notify=recordingsChanged)
    def recordings(self):
        return list(self._recordings)

    @Slot()
    def refreshRecordings(self):
        """The video files in the recordings folder, newest first, by day. The folder is read in the disk worker
        (a long list, a sleeping USB disk or a network folder never stop the screen); ``recordingsChanged`` follows."""
        folder = self.folder

        def done(items):
            if items is not None:
                self._recordings = items
                self.recordingsChanged.emit()

        self._off_gui(lambda: list_recordings(folder), done)

    def moved_recordings(self):
        """The videos that went to a spare folder, as their paths (some may be gone by now)."""
        value = self._settings.value(MOVED_KEY, [])
        return [str(item) for item in ([value] if isinstance(value, str) else value or []) if item]

    def _inside(self, path):
        try:
            ours = Path(path).resolve().parent == Path(self.folder).resolve()
            return (ours or dvr.belongs_to(path, self.moved_recordings())) and Path(path).is_file()
        except OSError:
            return False

    @Slot(str, result=bool)
    def playRecording(self, path):
        """Open the video; a record still in parts opens its folder."""
        if dvr_join.is_parts_dir(path):
            try:
                ours = Path(path).resolve().parent == Path(self.folder).resolve()
            except OSError:
                ours = False
            return ours and bool(self._open_url(QUrl.fromLocalFile(str(path))))
        return self._inside(path) and bool(self._open_url(QUrl.fromLocalFile(str(path))))

    def parts_states(self):
        """{parts folder: 'joining'} for the folders the station is busy with; any other parts folder
        is a record that waits in parts (video_library shows each with its own line)."""
        states = {}
        for directory in self._join_queue + ([self._joining] if self._joining is not None else []):
            states[os.path.normcase(str(directory))] = 'joining'
        return states

    @Slot(str, result=bool)
    def deleteRecording(self, path):
        """To the recycle bin where there is one, so a mistake can be undone."""
        if not self._inside(path) or (self._path is not None and Path(path) == Path(self._path)):
            return False
        from PySide6.QtCore import QFile

        result = QFile.moveToTrash(str(path)) if hasattr(QFile, 'moveToTrash') else False
        ok = bool(result[0] if isinstance(result, tuple) else result)
        if not ok:
            try:
                Path(path).unlink()
                ok = True
            except OSError:
                ok = False
        self.refreshRecordings()
        return ok

    # --- properties -----------------------------------------------------
    @Property(bool, notify=changed)
    def recording(self):
        return self._recording

    def current_path(self):
        """The file being recorded now (camera_thermal puts its own beside it); None when nothing is."""
        return self._path if self._recording else None

    def first_picture_at(self):
        """When this recording's first picture came (time.monotonic): the zero of its times; None before it."""
        first = self._first_frame_us
        return None if first is None else first / 1_000_000

    @Property(bool, notify=changed)
    def canStart(self):
        return self._video_available and not self._recording and not self._finishing and not self._starting

    @Property(str, notify=changed)
    def folder(self):
        return self._folder or self._default_folder

    @Property(QUrl, notify=changed)
    def folderUrl(self):
        return QUrl.fromLocalFile(self.folder)

    @Property(bool, notify=changed)
    def folderIsDefault(self):
        return not self._folder

    @Property(str, notify=changed)
    def elapsedText(self):
        return dvr.format_duration(self._elapsed)

    def _off_gui(self, work, done):
        """Run ``work`` in the disk worker and give its answer to ``done`` on the screen's thread (audit 2.1.37, A3:
        the folder check creates the folder and writes a probe file; a sleeping USB disk, a vanished network folder or
        a slow antivirus froze the whole screen). Returns what ``done`` returned when the worker answered at once
        (tests), else True: the answer comes later, by the status line."""
        box = []

        def finish(value):
            box.append(done(value))

        def job():
            try:
                value = work()
            except Exception:  # noqa: BLE001 - a disk error is «папка недоступна», never a stuck button
                value = None
            self._diskDone.emit(finish, value)

        self._disks.submit(job)
        return box[0] if box else True

    def _leave_busy_disk(self):
        """The next jobs must not wait for a disk that may be gone. False: there is no other thread."""
        if not self._disks.leave():
            return False
        self._size_looking = self._free_looking = None  # their late answers are of the disk that was left
        return True

    def _disk_answered(self, done, value):
        done(value)

    def _free(self):
        """The kept free space (None until read): the first ask reads it in the background."""
        if not self._free_asked:
            self._look_free()
        return self._free_bytes

    def _look_free(self):
        """Read the free space of the folder (the recording's while recording) in the disk worker."""
        self._free_asked = True
        if self._free_looking is not None:
            self._free_again = True  # the folder may have changed meanwhile: read again after this answer
            return
        look = self._free_looking = object()
        target = str(self._path.parent) if self._path is not None else self.folder

        def job():
            free = None
            try:
                folder = Path(target)
                while not folder.exists() and folder.parent != folder:
                    folder = folder.parent
                free = dvr.free_bytes(folder)
            finally:
                self._freeLooked.emit(look, free)

        self._disks.submit(job)

    def _free_done(self, look, free):
        if look is not self._free_looking:
            return  # of a disk the recording has left
        self._free_looking = None
        if self._recording and free is not None and free < dvr.STOP_FREE_BYTES:
            self._free_bytes = free
            self._move("disk-full")
        elif free != self._free_bytes:
            self._free_bytes = free
            self.changed.emit()
        if self._free_again:
            self._free_again = False
            self._look_free()

    @Property(str, notify=changed)
    def freeSpaceText(self):
        return dvr.format_free_space(self._free())

    @Property(bool, notify=changed)
    def lowSpace(self):
        """Less than about half an hour of recording left: shown on the flight bar only then."""
        free = self._free()
        return free is not None and free < LOW_SPACE_BYTES

    @Property(str, notify=changed)
    def status(self):
        line = ""
        for text, _ in (self._notes[kind] for kind in NOTES if kind in self._notes):
            line += (" " if not line or line.endswith(".") else ". ") + text
        return line.strip()

    @Property(str, notify=changed)
    def statusLevel(self):
        levels = [level for _, level in self._notes.values()]
        return "error" if "error" in levels else levels[0] if levels else ""

    @Property(str, notify=changed)
    def trouble(self):
        """Why REC is yellow (owner 2026-12-25): nothing to record, the record goes on somewhere else, or the last one
        broke and none has been started since; "" = all is well."""
        if not self._recording and not self._video_available:
            return dvr.problem_text("no-video")
        if self.statusLevel == "error" and (self._recording or dvr.is_failure(self._notes.get("main", ("",))[0])):
            return self.status
        return ""

    @Property(str, notify=changed)
    def lastFileName(self):
        return self._last_file

    # --- wiring from QML -------------------------------------------------
    @Slot(QVideoSink)
    def setVideoSink(self, sink):
        self._sink = sink
        self._frame_tap.watch(sink)  # only the newest frame waits (frame_tap)

    @Property(bool, notify=changed)
    def composed(self):
        """True when the recording is the composed flight screen (OSD and/or windows over the video)."""
        return any(layers(self.options))

    @Property(bool, notify=changed)
    def recordOsd(self):
        return layers(self.options)[0]

    @Property(bool, notify=changed)
    def recordAsSeen(self):
        """«Як на екрані»: the wheel zoom, the held target's frame and its zoom window too."""
        return self.options['content'] == 'screen'

    @Property(bool, notify=changed)
    def recordWindows(self):
        return layers(self.options)[1]

    @Property(int, notify=changed)
    def composeFps(self):
        fps = self.options['fps']
        return int(fps) if fps != 'source' else 30

    def _sink_frame(self, frame):
        self._measure(frame)
        if not self._composing:
            self._frame(frame)
        elif self._recording:  # the window is minimised: the camera's picture instead of a hole
            self._camera_only.offer(frame)

    def _camera_picture(self, image):
        if self._recording and self._composing:
            self._record_image(image)

    @Slot(bool)
    def setScreenHidden(self, hidden):
        """The station's window is minimised: Windows draws nothing of it, no screen picture comes (camera_only)."""
        self._camera_only.set_hidden(hidden)

    def _measure(self, frame):
        """How many pictures a second come (the encoder is told), and once their size is known the encoder that works on
        this PC is found in the background, before the pilot presses REC."""
        now = self._clock()
        if self._rate_at is not None and 0.001 < now - self._rate_at < 0.5:
            seen = 1.0 / (now - self._rate_at)
            self._rate = seen if not self._rate else self._rate + (seen - self._rate) * 0.05
        self._rate_at = now
        if self._recording or now - self._warm_at < 1.0:
            return
        self._warm_at = now
        size = _picture_size(frame)
        if not size or self._rate <= 0 or self._own_factory is not dvr_own.OwnRecorderPipeline:
            return
        options = self.options
        size = dvr_own.output_size(options, *size)
        rate = self._record_rate(options)
        key = (size, round(rate / 30))
        if key in self._warmed:
            return
        self._warmed.add(key)
        encoders, bitrate, source = dvr_own.picker(), BITRATES[options['quality']], dvr_own.source_name(frame)
        if self._warming is None:
            self._warming = gui_offload.Worker('dvr-encoder').submit
        self._warming(lambda: encoders.warm(*size, rate, bitrate, source))

    def _record_rate(self, options):
        """Pictures a second the file will get."""
        if any(layers(options)):
            return float(self.composeFps)
        coming = self._rate or 60.0
        return min(coming, float(options['fps'])) if options['fps'] != 'source' else coming

    @Slot(QImage)
    def pushImage(self, image):
        """A picture of the composed flight screen (the flight screen grabs it at the chosen rate)."""
        if not self._recording or not self._composing or image is None or image.isNull():
            return
        self._camera_only.screen(image)
        self._record_image(image)

    def _record_image(self, image):
        self._frame(QVideoFrame(image.convertToFormat(QImage.Format.Format_RGBA8888)))

    @Slot(bool)
    def setVideoAvailable(self, available):
        available = bool(available)
        if available != self._video_available:
            self._video_available = available
            self.changed.emit()

    @Slot(str)
    def setCameraName(self, name):
        self._camera_name = str(name or "")

    # --- folder setting -------------------------------------------------
    @Slot(str, result=bool)
    def setFolder(self, value):
        path = _local_path(value)

        def done(problem):
            if problem is None or problem:
                self._set_status(dvr.problem_text(problem or "folder-unavailable"), "error")
                return False
            self._folder = str(Path(path))
            self._settings.setValue(FOLDER_KEY, self._folder)
            self._settings.sync()
            self._set_status("Нові записи зберігатимуться в цю папку.", "info")
            self._look_free()
            self.refreshRecordings()
            return True

        return self._off_gui(lambda: dvr.check_folder(path, min_free=0), done)

    @Slot()
    def resetFolder(self):
        self._folder = ""
        self._settings.remove(FOLDER_KEY)
        self._settings.sync()
        self._set_status("Повернуто типову папку для записів.", "info")
        self._look_free()

    @Slot(result=bool)
    def openFolder(self):
        folder = self.folder

        def done(problem):
            if problem is None or problem:
                self._set_status(dvr.problem_text("folder-unavailable"), "error")
                return False
            return bool(self._open_url(QUrl.fromLocalFile(folder)))

        return self._off_gui(lambda: dvr.check_folder(folder, min_free=0), done)

    # --- recording ------------------------------------------------------
    @Slot()
    def toggle(self):
        if self._recording:
            self.stop()
        else:
            self.start()

    @Slot(result=bool)
    def start(self):
        if self._recording or self._finishing:
            return False
        if not self._video_available:
            self._set_status(dvr.problem_text("no-video"), "error")
            return False
        if self._starting:
            return False
        folder = self.folder
        options = self.options
        name = dvr.recording_file_name(self._now(), self._camera_name)

        def done(answer):
            self._starting, self._start_late = False, None
            self._start_timer.stop()
            problem, path = answer if answer else ("folder-unavailable", None)
            if path is None:
                self._set_status(dvr.problem_text(problem or "folder-unavailable"), "error")
                self.changed.emit()
                return False
            if self._recording or self._finishing or not self._video_available:
                self.changed.emit()  # the video went away (or a recording began) while the folder was checked
                return False
            began = self._begin(path, options)
            if began and problem:
                self._say("place", dvr.moved_text(problem, path.parent), "error")
            return began

        def look(folders, late, known=""):
            def work():
                usable, problem = dvr.first_usable(folders)
                return known or problem, (dvr_join.unique_final(usable, name) if usable else None)

            # Audit 2.1.37 (A3): the folder is checked off the screen's thread; the button waits (canStart) meanwhile.
            check = self._starting = object()
            self._start_late = late
            self._start_timer.start()
            self.changed.emit()
            return self._off_gui(work, lambda answer: done(answer) if self._starting is check else False)

        def no_answer():
            """The chosen folder's disk hangs: the record begins in a spare one, looked for by another thread."""
            others = self._spare_folders(folder)
            if others and self._leave_busy_disk():
                look(others, lambda: done(None), "folder-unavailable")
            else:
                done(None)

        # The chosen folder, else the first spare one that can take a recording (audit 2.1.48, V6).
        return look([folder] + list(self._fallbacks), no_answer)

    def _start_waited(self):
        if self._starting and self._start_late is not None:
            self._start_late()

    def _spare_folders(self, left):
        """The spare folders but ``left``; one on the same disk, which may not answer, is the last one asked."""
        folders = [f for f in self._fallbacks if os.path.normcase(f) != os.path.normcase(left)]
        return sorted(folders, key=lambda f: os.path.normcase(Path(f).anchor) == os.path.normcase(Path(left).anchor))

    def _open(self, path, options):
        """A started encoder writing ``path`` (raises when it cannot be made). Each knows itself when it finishes:
        an earlier file closing must not be taken for the end of the recording."""
        holder = []
        factory = self._spare if self._spares else self._own_factory
        options = dict(options, rate=self._record_rate(options))
        pipeline = factory(path, lambda failed: self._pipeline_finished(holder, failed))
        holder.append(pipeline)
        if hasattr(pipeline, 'configure'):
            pipeline.configure(options)
        pipeline.start()
        return pipeline

    def _spare(self, path, on_finished):
        return self._spare_factory(path, on_finished, bad=self._unfit | dvr_own.picker().unfit())

    def _pipeline_finished(self, holder, failed):
        pipeline = holder[0] if holder else None
        for item in list(self._closing):
            if item[0] is pipeline:
                self._closing.remove(item)
                # Its file goes when it holds no picture; looked at and removed off the screen's thread, and not by the
                # disk thread: this may be the disk that is gone, and the looks at the new file would wait behind it.
                gone = item[1]
                if gone != self._path:  # the spare recorder may write under the same name when this one had nothing
                    self._aside(lambda: None if _non_empty(gone) else _remove_quietly(gone))
                self._settle(pipeline, gone)
                self._kick_join()  # the record's last earlier file is finished now
                return
        self._finished(failed)

    def _begin(self, path, options):
        self._before, self._spares, self._unfit = [], 0, set()
        self._second_failed = False
        self._disks.prepare()
        try:
            pipeline = self._open(path, options)
        except Exception:
            self._set_status(dvr.problem_text("recorder-failed"), "error")
            return False
        if self._join_cancel is not None:
            self._join_cancel.set()  # a record being joined waits: it goes on after this recording
        self._remember(path)
        self._pipeline = pipeline
        self._path = path
        self._first_path = path
        self._parts = 1
        self._options = options
        self._moving = None
        self._watch_growth()
        self._min_frame_us = 1_000_000 // int(options['fps']) - 2000 if options['fps'] != 'source' else 0
        self._composing = any(layers(options))
        self._camera_only.begin()
        self._last_sent_us = None
        self._audio_samples = 0
        self._sound = options['sound'] == '1'  # a change while recording counts from the next file
        self._recording = True
        self._started = self._clock()
        self._first_frame_us = None
        self._frames = 0
        self._elapsed = 0.0
        self._ticks = 0
        self._notes = {}
        self._timer.start()
        self._look_free()
        self.changed.emit()
        self.recordingChanged.emit()
        return True

    @Slot()
    def stop(self):
        self._stop("")

    @Slot()
    def shutdown(self, timeout_ms=5000, join_s=JOIN_EXIT_S):
        """Stop and wait until the file is finalized, so closing the app keeps the video playable. A cut file
        is mended here when that takes a moment (join_s at most); else the next start does it."""
        self._stop("")
        app = QCoreApplication.instance()

        def wait(busy, seconds):
            # Poll instead of a nested event loop: bounded by the real clock whatever
            # the state of Qt timers and signals during application shutdown.
            deadline = time.monotonic() + seconds
            while app is not None and busy() and time.monotonic() < deadline:
                app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
                time.sleep(0.01)

        wait(lambda: self._finishing or self._closing, timeout_ms / 1000)
        if not self._finishing and not self._closing:
            self._kick_join()
            wait(lambda: self._joining is not None or self._join_queue, join_s)
        self._closed = True
        if self._join_cancel is not None:
            self._join_cancel.set()  # the half-made file is removed, the parts stay for the next start
            wait(lambda: self._joining is not None, 2.0)

    def _watch_growth(self):
        self._seen_size = 0
        self._grew_at = self._clock()
        self._grew_frames = self._frames

    def _switch(self, path):
        """Go on recording into ``path`` at once (the disk of the file before is gone or full, so there is nothing to
        wait for). False when the new encoder cannot be made (the old file goes on)."""
        try:
            pipeline = self._open(path, self._options)
        except Exception:  # noqa: BLE001 - the recording goes on in the file it has
            return False
        self._remember(path)
        old, old_path = self._pipeline, self._path
        self._pipeline, self._path = pipeline, path
        self._parts += 1
        self._watch_growth()
        self._close_later(old, old_path)  # the file before is finished in the background
        self._look_free()
        self.changed.emit()
        return True

    def _close_later(self, pipeline, path):
        self._closing.append((pipeline, path))
        try:
            pipeline.stop()
        except Exception:  # noqa: BLE001 - a dead encoder (its disk is gone): nothing more to finish
            self._closing = [item for item in self._closing if item[0] is not pipeline]
        if getattr(pipeline, 'done', False):
            self._closing = [item for item in self._closing if item[0] is not pipeline]

    def _move(self, reason):
        """The disk filled up or the file stopped growing: the recording goes on in a spare folder and says so once;
        only when there is none it stops (audit 2.1.48, V6)."""
        if not self._recording:
            return
        if self._moving is not None:
            return
        now = self._path
        here = str(now.parent) if now is not None else ''
        name = now.name if now is not None else 'FPV.mp4'
        folders = self._spare_folders(here)
        if reason == "file-limit":
            folders.insert(0, here)  # the disk is well, only the file is too big for it
        self._leave_busy_disk()  # its thread may stand on the disk that is gone

        def work():
            usable, problem = dvr.first_usable(folders)
            if not usable and reason == "file-limit" and not dvr.check_folder(here, dvr.STOP_FREE_BYTES):
                usable = here  # little room, but nowhere else: as long as the file before would have gone on
            return problem, (dvr_join.unique_final(usable, name) if usable else None)

        def done(answer):
            if self._moving is not done:
                return  # not waited for any more
            self._moving = None
            if not self._recording:
                return
            problem, path = answer or ("", None)
            if path is not None and self._switch(path):
                if str(path.parent) == here:
                    self._say("part", dvr.FILE_LIMIT_TEXT, "info")
                else:
                    why = problem if reason == "file-limit" else reason  # why not in the same folder
                    self._say("place", dvr.moved_text(why, path.parent), "error")
            elif reason != "file-limit":  # else it goes on while the file takes it
                self._stop(reason)

        self._moving, self._move_at = done, self._clock()
        self._off_gui(work, done)

    def _settle(self, pipeline, path):
        """A file of the own recorder is closed: an ordinary MP4, or (its encoder or disk hung) one to be mended."""
        whole = getattr(pipeline, "whole", None)
        if whole is None:
            return
        if whole or not pipeline.packets:
            if path != self._path:
                self._forget(path)
        else:
            self._wait_join(path, {"quiet": True})

    def _look_trouble(self):
        """The encoder of this record failed, hangs or does not keep up, or its disk is gone: the record goes on another
        way, by itself."""
        pipeline = self._pipeline
        why = getattr(pipeline, "trouble", "") if self._recording else ""
        if not why:
            return
        if isinstance(pipeline, WaitingPipeline):
            self._stop("recorder-failed")
        elif why in ("disk", "disk-full"):
            self._move("disk-full" if why == "disk-full" else "not-growing")
        elif self._moving is None:
            self._fall_back(why)

    def _fall_back(self, why):
        """The recorder failed (its encoder broke, hangs or is too slow; the spare one's process is gone): the record goes
        on in a spare recorder with another encoder, in a file of its own, from the first picture not in this one."""
        old, old_path = self._pipeline, self._path
        frames, sounds = old.take_back()
        encoder, packets = getattr(old, "encoder", ""), getattr(old, "packets", 0)
        if encoder:
            self._unfit.add(encoder)
        # A spare one that did not get as far as an encoder never will: its program does not run here, or none is left.
        hopeless = self._spares >= SPARES_MAX or (self._spares and not encoder)
        flight_recorder.event(
            "record-fallback",
            "запис: кодувальник не впорався, " + ("запис зупинено" if hopeless else "запис іде далі запасним"),
            why=why,
            encoder=encoder,
            error=getattr(old, "error", ""),
            exitCode=getattr(old, "exit_code", None),
            kept=len(frames),
            spare=self._spares,
        )
        if packets:
            self._before.append(old_path)
        waiting = WaitingPipeline(frames, sounds, self._clock)
        self._pipeline = waiting
        self._spares += 1
        self._close_later(old, old_path)
        if getattr(old, "done", False):
            self._settle(old, old_path)
        if packets:
            self._path = None  # that file is finished; the next one has no place yet
        if hopeless:
            self._stop("recorder-failed")
            return
        folder, name = str(old_path.parent), self._first_path.name

        def done(path):
            if not self._recording or self._pipeline is not waiting:
                return
            try:
                if path is None:
                    raise OSError("no place for the file")
                pipeline = self._open(path, self._options)
            except Exception:  # noqa: BLE001 - what is written stays; the pilot is told
                self._stop("recorder-failed")
                return
            pipeline.resume(waiting.frames, waiting.sounds)
            self._pipeline, self._path = pipeline, path
            self._remember(path)
            self._watch_growth()
            if self._before:
                self._say("part", "Запис продовжується в новому файлі.", "info")
            self.changed.emit()

        self._leave_busy_disk()
        self._off_gui(lambda: dvr_join.unique_final(folder, name), done)

    def _look_size(self):
        path = self._path
        look = self._size_looking
        if look is not None and look.path == path:
            if look.began:
                self._judge_size(None)  # no answer since the last look: the disk may hang
                return
            if not self._leave_busy_disk():  # the thread stands on another disk: that says nothing of this one
                return
        look = self._size_looking = _Look(path)

        def job():
            look.began = True
            size, limit = None, False
            try:
                size = _size_of(path)
                limit = size > FILE_LIMIT and _on_fat(path.parent)
            except OSError:
                pass
            finally:
                self._sizeLooked.emit(look, size, limit)

        self._disks.submit(job)

    def _size_done(self, look, size, limit):
        if look is self._size_looking:
            self._size_looking = None
        if not self._recording or look.path != self._path:
            return
        if limit:
            self._move("file-limit")
        else:
            self._judge_size(size)

    def _judge_size(self, size):
        now = self._clock()
        if size is not None and size > self._seen_size:
            self._seen_size, self._grew_at, self._grew_frames = size, now, self._frames
        elif now - self._grew_at >= GROW_S and self._frames - self._grew_frames >= GROW_FRAMES:
            self._move("not-growing")

    def _stop(self, reason):
        if not self._recording:
            return
        self._recording = False
        self._finishing = True
        self._stop_reason = reason
        self._timer.stop()
        self._elapsed = max(0.0, self._clock() - self._started)
        self.changed.emit()
        self.recordingChanged.emit()
        pipeline = self._pipeline
        try:
            pipeline.stop()
        except Exception:
            self._finished(True)
            return
        if self._finishing and getattr(pipeline, 'done', False):
            self._finished(True)  # it had already finished: no word will come from it any more

    def _frame(self, frame):
        if not self._recording or self._pipeline is None:
            return
        try:
            if not frame.isValid():
                return
        except AttributeError:
            return
        now_us = int(self._clock() * 1_000_000)
        if self._first_frame_us is None:
            self._first_frame_us = now_us
        start_us = now_us - self._first_frame_us
        # A lower frame rate than the camera's: drop the frames in between.
        if self._min_frame_us and self._last_sent_us is not None and start_us - self._last_sent_us < self._min_frame_us:
            return
        self._last_sent_us = start_us
        try:
            frame.setStartTime(start_us)
            frame.setEndTime(-1)
        except AttributeError:
            pass
        try:
            asked = self._pipeline
            took = asked.send(frame)
            if not took:
                self._look_trouble()  # its encoder failed: this picture goes the new way too
                took = self._recording and self._pipeline is not asked and self._pipeline.send(frame)
            if took:
                self._frames += 1
        except Exception:
            self._stop("recorder-failed")
            return
        self._look_trouble()
        if not self._recording:
            return
        # The sound track never waits: silence where the camera's sound is late or missing.
        self._audio_silence_until((start_us - AUDIO_LATE_US) * AUDIO_RATE // 1_000_000)

    @Slot(bytes, float)
    def pushAudio(self, pcm, came_at=0.0):
        """A piece of the camera's sound (camera_audio.pcm): into the recording at the moment it CAME (came_at, the
        same monotonic clock), not when the screen's thread got round to it (audit 2.1.37, A2: after a screen stall the
        queued pieces all arrived «now» and the sound was squeezed/cut instead of kept in step with the picture)."""
        if not self._recording or not self._sound or self._pipeline is None or self._first_frame_us is None or not pcm:
            return
        if not hasattr(self._pipeline, "send_audio"):
            return
        now = self._clock()
        heard = now if came_at <= 0 else min(now, came_at)  # 0 = not told; never from the future
        start_us = int(heard * 1_000_000) - self._first_frame_us - AUDIO_PIECE_US
        if start_us < 0:
            return
        at = start_us * AUDIO_RATE // 1_000_000
        if self._audio_samples < at:
            self._audio_silence_until(at)
        behind = self._audio_samples - at
        if behind > AUDIO_OVERLAP_US * AUDIO_RATE // 1_000_000:
            pcm = bytes(pcm)[behind * 2 :]
        self._audio_send(bytes(pcm))

    def _audio_silence_until(self, samples):
        if not self._sound or self._pipeline is None or not hasattr(self._pipeline, "send_audio"):
            return
        if samples - self._audio_samples > SILENCE_LONG_SAMPLES:
            self._audio_samples = samples
            self._audio_send(b"", ends=True)
        while self._audio_samples < samples:
            n = min(samples - self._audio_samples, SILENCE_MAX_SAMPLES)
            self._audio_send(bytes(2 * n))

    def _audio_send(self, pcm, ends=False):
        """``ends``: silence up to here (no bytes)."""
        if not pcm and not ends:
            return
        start_us = self._audio_samples * 1_000_000 // AUDIO_RATE
        self._audio_samples += len(pcm) // 2
        try:
            self._pipeline.send_audio(pcm, start_us)
        except Exception:  # noqa: BLE001 - the sound never stops the video's recording
            pass

    def _tick(self):
        if not self._recording:
            return
        self._elapsed = max(0.0, self._clock() - self._started)
        self._ticks += 1
        if self._moving is not None and self._clock() - self._move_at >= MOVE_WAIT_S:
            self._moving(None)
            if not self._recording:
                return
        # Not at a disk that is being left: it would hang this thread too.
        looks = self._path is not None and self._moving is None
        if looks and self._ticks % DISK_CHECK_EVERY_TICKS == 0:
            self._look_free()  # a full disk moves or stops the recording when the answer comes (_free_done)
        if looks and self._ticks % SIZE_CHECK_EVERY_TICKS == 0:
            self._look_size()
        self._look_trouble()  # an encoder that hangs is seen also when no picture comes
        if not self._recording:
            return
        self.changed.emit()

    def _finished(self, failed):
        if self._recording and not self._finishing:
            # The encoder stopped by itself (its own error) while recording: a failed stop, finished now —
            # else REC stays on and a later stop() waits for a word that never comes.
            self._recording = False
            self._finishing = True
            self._stop_reason = "recorder-failed"
            self._timer.stop()
            self._elapsed = max(0.0, self._clock() - self._started)
            self.changed.emit()
            self.recordingChanged.emit()
            failed = True
        if not self._finishing:
            return
        self._finishing = False
        pipeline, self._pipeline = self._pipeline, None
        path, self._path = self._path, None
        reason = self._stop_reason
        if path is not None:
            self._settle(pipeline, path)
        first, parts = self._first_path or path, self._parts
        saved = path is not None and self._frames > 0 and _non_empty(path)
        if not saved and path is not None:
            _remove_quietly(path)
        if not saved and parts > 1 and first is not None and first != path and _non_empty(first):
            saved, path = True, first  # the last file held nothing yet: the one before it is the recording
        files = self._before + ([path] if saved else [])
        if not saved and self._before:
            saved, path = (
                True,
                self._before[-1],
            )  # the spare recorder wrote nothing: the file before it is the recording
        if saved:
            self._last_file = path.name
        if failed and not saved:
            self._set_status(dvr.problem_text("recorder-failed"), "error")
        elif not saved:
            self._set_status(dvr.problem_text("no-video"), "error")
        elif reason in ("disk-full", "not-growing"):
            self._set_status(dvr.problem_text(reason), "error")
        elif failed or reason:
            self._set_status("Запис перервано. Збережено: " + path.name, "error")
        elif len(files) == 2:
            self._set_status(f"Запис збережено у двох файлах: {files[0].name} і {files[1].name}", "info")
        elif len(files) > 2:
            names = ", ".join(file.name for file in files)
            self._set_status(f"Запис збережено у файлах ({len(files)}): {names}", "info")
        elif parts > 1:
            self._set_status(f"Запис збережено частинами ({parts}): {first.name}", "info")
        else:
            self._set_status("Запис збережено: " + path.name, "info")
        self._say_second()
        self.refreshRecordings()
        self._kick_join()

    def second_failed(self):
        """camera_thermal: camera 2's own file broke; the main one goes on."""
        self._second_failed = True
        if self._recording:
            self._say("second", "Камера 2 більше не записується. Основне відео записується далі.", "error")
        elif not self._finishing:  # else with the line of the whole record
            self._say_second()

    def _say_second(self):
        """After what is said of the main record."""
        if self._second_failed:
            self._say("second", "Відео камери 2 записано не повністю.", "error")

    # --- cut files are mended, parts of older versions become one file ---------------
    def _wait_join(self, directory, note):
        """Put the parts folder in the line to be joined (once); ``note`` is what is known of it unless more is."""
        key = os.path.normcase(str(directory))
        self._join_notes.setdefault(str(directory), note)
        waiting = self._join_queue + ([self._joining] if self._joining is not None else [])
        if not any(os.path.normcase(str(d)) == key for d in waiting):
            self._join_queue.append(directory)

    def _kick_join(self):
        """Join the next waiting record, one at a time, never while a recording runs or its files are closing."""
        if self._closed or self._joining is not None or not self._join_queue:
            return
        if self._recording or self._finishing or self._closing:
            return
        directory = self._join_queue.pop(0)
        cancel = threading.Event()
        self._joining, self._join_cancel = directory, cancel
        joiner = self._joiner

        def job():
            try:
                with dvr_join.Background():
                    result = joiner(directory, cancel=cancel.is_set)
            except Exception as error:  # noqa: BLE001 - the parts are as they were
                result = dvr_join.Result("failed", reason=str(error) or type(error).__name__)
            self._joinDone.emit(directory, result)

        if self._join_submit is None:
            self._join_submit = gui_offload.Worker('dvr-join', limit_s=None).submit  # an hour's record may take minutes
        self._join_submit(job)
        if self._joining is directory:
            self.refreshRecordings()  # the list says «запис збирається…»

    def _join_done(self, directory, result):
        if self._joining is directory:
            self._joining = self._join_cancel = None
        key = str(directory)
        if result.status == "cancelled":
            self._wait_join(directory, {})  # after the recording that interrupted it
        else:
            note = self._join_notes.pop(key, {})
            if result.status in ("done", "empty", "whole"):
                self._forget(directory)
                self._say_joined(result, note)
            else:
                self._say_unjoined(directory, result)
        self.refreshRecordings()
        self._kick_join()

    def _say_joined(self, result, note):
        name = result.path.name if result.path is not None else ""
        if not note or note.get("quiet") or result.status == "whole":
            return
        if note.get("cut"):
            if result.ok:
                self._set_status(f"Запис, що обірвався, збережено: {name} (без останніх 1–2 секунд).", "info")
            return
        if note.get("recovered"):
            # A record the station could not finish last time (it was closed by a crash or the power went).
            if result.ok and result.left_out:
                self._set_status(f"Запис відновлено: {name}. Остання хвилина не збереглася: запис обірвався.", "error")
            elif result.ok:
                self._set_status("Запис зібрано в один файл: " + name, "info")
            elif result.left_out:
                self._set_status("Запис, що обірвався в першу хвилину, не зберігся.", "error")

    def _say_unjoined(self, directory, result):
        if Path(directory).suffix.lower() == ".mp4":
            return  # a cut file of the own recorder: it plays as it is, there is nothing to say
        parts = dvr_join.parts_text(result.parts).capitalize()
        if result.status == "no-space":
            why = "на диску замало місця, щоб зібрати його в один файл. Звільніть місце — станція збере його сама."
        else:
            why = "зібрати в один файл не вдалося, частини збережено в папці " + Path(directory).name + "."
        self._set_status(f"{parts}: {why}", "error")

    def _unjoined(self):
        value = self._settings.value(UNJOINED_KEY, [])
        if isinstance(value, str):
            value = [value] if value else []
        return [str(item) for item in (value or []) if item]

    def _remember(self, directory):
        """The file being written (or a parts folder) is kept in the settings, so the next start finds it even when the recordings folder was
        changed meanwhile."""
        known = self._unjoined()
        if str(directory) not in known:
            self._settings.setValue(UNJOINED_KEY, known + [str(directory)])
        if os.path.normcase(str(Path(directory).parent)) != os.path.normcase(str(Path(self.folder))):
            moved = [item for item in self.moved_recordings() if item != str(directory)]
            self._settings.setValue(MOVED_KEY, (moved + [str(directory)])[-MOVED_MAX:])

    def _forget(self, directory):
        known = self._unjoined()
        if str(directory) in known:
            self._settings.setValue(UNJOINED_KEY, [item for item in known if item != str(directory)])

    @Slot()
    def joinLeftovers(self):
        """The station started: records left in parts (a crash or a power cut in flight, a join that was interrupted or
        had no room) become one file by themselves."""
        folders = [self.folder] + list(self._fallbacks)
        known = self._unjoined()

        def work():
            found = dvr_join.leftovers(folders) + crash_mp4.unfinished(folders)
            seen = {os.path.normcase(str(path)) for path in found}
            for item in known:
                if os.path.normcase(item) not in seen and (
                    dvr_join.is_parts_dir(item) or crash_mp4.is_unfinished(item)
                ):
                    found.append(Path(item))
            return found

        def done(found):
            found = found or []
            busy = self.parts_states()
            writing = [p for p in [self._path] + [item[1] for item in self._closing] if p is not None]
            for directory in found:
                if os.path.normcase(str(directory)) in busy or directory in writing:
                    continue
                file = directory.suffix.lower() == ".mp4"
                self._wait_join(directory, {"cut": True} if file else {"recovered": True})
            here = {str(directory) for directory in found} | {str(path) for path in writing}
            gone = [item for item in known if item not in here]
            if gone:
                self._settings.setValue(UNJOINED_KEY, [item for item in self._unjoined() if item not in gone])
            self._kick_join()
            return len(found)

        return self._off_gui(work, done)

    def _set_status(self, text, level):
        """The line anew; what is known of the record that runs stays beside it."""
        if not self._recording:
            self._notes = {}
        self._say("main", text, level)

    def _say(self, kind, text, level):
        """Beside what the line says already: a record that moved and camera 2's broken file are both news."""
        self._notes[kind] = (text, level)
        self.changed.emit()


def _picture_size(frame):
    """(width, height) of a frame; () when it does not say."""
    try:
        size = frame.size()
        width, height = int(size.width()), int(size.height())
    except (AttributeError, TypeError, ValueError):
        return ()
    return (width, height) if width > 0 and height > 0 else ()


def _on_fat(folder) -> bool:
    return bytes(QStorageInfo(str(folder)).fileSystemType().data()).decode("ascii", "ignore").lower() in FAT_NAMES


def _size_of(path: Path) -> int:
    return path.stat().st_size


def _non_empty(path: Path) -> bool:
    try:
        return path.stat().st_size > 0
    except OSError:
        return False


def _remove_quietly(path: Path):
    try:
        os.remove(path)
    except OSError:
        pass
