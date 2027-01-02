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

import json
import os
import threading
import time
from collections import deque
from datetime import datetime
from functools import partial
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
import disk_kind
import dvr
import dvr_join
import dvr_own
import dvr_spare
import flight_recorder
from camera_only import CameraOnly
from folder_asks import NO_ANSWER, FolderAsks, folder_key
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
SPARE_WAIT_S = 10.0  # a spare folder has this long, and after SPARE_NEXT_S without its word the next one is asked too:
OTHER_WAIT_S = 5.0  # one of the PC's other disks, and the question which they are; one disk after another
SPARE_NEXT_S = 1.5  # a disk that hangs never hides the healthy one after it
RESUME_LOOK_S = 4.0  # a broken recorder's own folder, before the spare ones (all within RESUME_WAIT_S)
END_WAIT_S = 3.0  # REC off: the file's size is waited for this long
LET_GO_TRIES = 3  # a second each (crash_mp4.is_held): a video to be deleted is open somewhere
LEFTOVERS_S = 30.0  # the start: a long list of records is read through for those cut short
MOVE_WAIT_S = 30.0  # no spare folder answers this long: there is none
# The station's own recorder (dvr_own.py, owner 2026-12-24): one file that opens after a crash, nothing to join. When its
# encoder fails, or none works here, the record goes on in the spare one (dvr_spare.py), whose encoder runs in another
# process: its crash is not the station's. False = every record in the spare one. Records left in parts by older versions
# are still joined to one file (dvr_join).
OWN_RECORDER = True
RESUME_WAIT_S = 15.0  # no place for the next file within this: the record stops and says so
SPARES_MAX = 4  # spare recorders one after another in one record; then it stops and says so
JOIN_EXIT_S = 20.0  # closing the station waits this long for the record to become one file; else the next start joins
UNJOINED_KEY = "dvr/unjoined"
TOLD_KEY = "dvr/told-parts"  # {parts folder: its parts when the pilot was told that they cannot be joined}
VOLUMES_KEY = "dvr/volumes"  # {a record of UNJOINED_KEY: the number of its disk}: a letter may be another stick's later
MOVED_KEY = "dvr/moved"  # the videos that went to a spare folder: «Відео» shows them and finds their flights
MOVED_MAX = 200  # of each list kept in the settings
AWAY_LOOK_S = 60.0  # a disk with a record to be mended was not there at the start: looked for this often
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
    packets = 0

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


class DvrRuntime(QObject):
    changed = Signal()
    recordingChanged = Signal()
    recordingsChanged = Signal()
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
        other_disks=None,
    ):
        super().__init__()
        self._settings = settings or app_paths.settings()
        self._clock = clock or FineClock()
        self._now = now
        self._default_folder = default_folder or system_default_folder()
        # Where a recording goes when the chosen folder cannot take it (full, unplugged, no access): the system's
        # video folder, then the station's own data folder. A caller that names the default folder itself (a test)
        # gets no folder it did not name.
        system_places = fallbacks is None and default_folder is None
        if fallbacks is None:
            fallbacks = [self._default_folder]
            if default_folder is None:
                fallbacks.append(str(app_paths.BASE / "recordings"))
        self._fallbacks = [str(f) for f in fallbacks]
        self._other_disks = other_disks or (dvr.other_disks if system_places else None)  # None: no other disks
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
        self.asks = FolderAsks(disk, QTimer(self))  # every question to a disk (video_library's too)
        self._serials = {}  # folder_key -> the number of its disk, as read last (disk_kind.serial)
        self._others = set()  # the folders found on the PC's other disks (folder_key)
        self._other_used = False  # this record has been on one of them: one is enough
        self._left = set()  # the folders this record has left because its file there did not grow
        self._size_looking = None  # the file whose size was asked and is not known yet
        self._folder_wish = None  # the newest choice of a folder
        self._ending = False  # REC is off, the size of its file is being asked
        self._second_failed = False  # camera 2's own file broke
        self._free_bytes = None
        self._free_asked = False
        self._free_looking = None  # the look that has no answer yet
        self._free_again = False
        self._starting = False  # the folder is being checked (start)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._away = {}  # folder_key -> a folder that is not there now and has a record to be mended
        self._away_timer = QTimer(self)
        self._away_timer.setInterval(int(AWAY_LOOK_S * 1000))
        self._away_timer.timeout.connect(self._look_away)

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
        """The video files in the recordings folder, newest first, by day. The folder is read off the screen's thread
        (a long list, a sleeping USB disk or a network folder never stop the screen); ``recordingsChanged`` follows."""
        folder = self.folder

        def done(items):
            if folder != self.folder:
                return
            if items is not NO_ANSWER and items is not None:
                self._recordings = items
            self.recordingsChanged.emit()  # also without its answer: «Відео» shows the other folders

        self.asks.ask(folder, lambda: list_recordings(folder), done, slow=True, late=done, name="records")

    def moved_recordings(self):
        """The videos that went to a spare folder, as their paths (some may be gone by now)."""
        value = self._settings.value(MOVED_KEY, [])
        return [str(item) for item in ([value] if isinstance(value, str) else value or []) if item]

    def _ours(self, path):
        """By the names alone: the chosen folder may be on another disk than the file, and hang."""
        return folder_key(Path(path).parent) == folder_key(self.folder) or dvr.belongs_to(path, self.moved_recordings())

    def _with_file(self, path, work, done, slow=False, given_up=None):
        """``done(work())`` for a video of the list; the pilot is told when its disk gives no answer."""

        def told(answer):
            if answer is NO_ANSWER:
                if given_up is not None:
                    given_up.set()
                self._set_status(dvr.SILENT_DISK_TEXT, "error")
                return False
            return done(answer)

        return self.asks.ask(Path(path).parent, work, told, slow=slow)

    @Slot(str, result=bool)
    def playRecording(self, path):
        """Open the video; a record still in parts opens its folder."""
        if not self._ours(path):
            return False
        return self._with_file(
            path,
            lambda: Path(path).is_file() or dvr_join.is_parts_dir(path),
            lambda there: bool(there) and bool(self._open_url(QUrl.fromLocalFile(str(path)))),
        )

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
        if not self._ours(path) or (self._path is not None and Path(path) == Path(self._path)):
            return False

        given_up = threading.Event()

        def done(ok):
            if ok:
                self._forget(path)
            self.refreshRecordings()
            return bool(ok)

        # Apart from the questions of a recording: the bin may take its time.
        return self._with_file(path, lambda: _to_bin(path, given_up), done, slow=True, given_up=given_up)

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

    def _free(self):
        """The kept free space (None until read): the first ask reads it in the background."""
        if not self._free_asked:
            self._look_free()
        return self._free_bytes

    def _look_free(self):
        """Read the free space of the folder (the recording's while recording) off the screen's thread."""
        self._free_asked = True
        target = str(self._path.parent) if self._path is not None else self.folder
        if self._free_looking is not None and self._free_looking[0] == target:
            self._free_again = True  # read again after this answer
            return
        look = self._free_looking = [target]  # a look at a folder left meanwhile is not waited for

        def late(free):
            if self._free_looking is None and not self._recording and target == self.folder:
                self._free_bytes = free
                self.changed.emit()

        self.asks.ask(
            target, lambda: dvr.free_bytes(target), lambda free: self._free_done(look, free), late=late, name="free"
        )

    def _free_done(self, look, free):
        if look is not self._free_looking:
            return  # of a disk the recording has left
        self._free_looking = None
        if free is NO_ANSWER:
            free = None
        if (
            self._recording
            and free is not None
            and free < self._floor(self._path.parent if self._path else self.folder)
        ):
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
        wish = self._folder_wish = object()

        def done(problem):
            if wish is not self._folder_wish:
                return False  # another one was chosen meanwhile
            if problem is None or problem:  # NO_ANSWER too: it is not taken later either, behind the pilot's back
                self._set_status(dvr.problem_text(_problem(problem)), "error")
                return False
            self._folder = str(Path(path))
            self._settings.setValue(FOLDER_KEY, self._folder)
            self._settings.sync()
            self._set_status("Нові записи зберігатимуться в цю папку.", "info")
            self._look_free()
            self.refreshRecordings()
            return True

        return self.asks.ask(path, lambda: dvr.check_folder(path, min_free=0), done, START_WAIT_MS / 1000)

    @Slot()
    def resetFolder(self):
        self._folder_wish = None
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

        return self.asks.ask(folder, lambda: dvr.check_folder(folder, min_free=0), done)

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

        def done(problem, path):
            self._starting = False
            if path is None:
                self._set_status(dvr.problem_text(problem), "error")
                self.changed.emit()
                return False
            if self._recording or self._finishing or not self._video_available:
                self.changed.emit()  # the video went away (or a recording began) while the folder was checked
                return False
            began = self._begin(path, options)
            if began and problem:
                self._say("place", dvr.moved_text(problem, path.parent), "error")
            return began

        # The chosen folder, else the first spare one that can take a recording (audit 2.1.48, V6). Audit 2.1.37 (A3):
        # they are checked off the screen's thread; the button waits (canStart) meanwhile.
        self._starting = True
        self.changed.emit()
        spares = self._spare_folders(folder)
        return self._find_place(folder, spares, name, done, wait_s=START_WAIT_MS / 1000, known=[folder, *spares])

    def _find_place(self, first, spares, name, done, wait_s=None, least=dvr.MIN_FREE_BYTES, known=None):
        """``done(problem, path)``: a free path called ``name`` in the folder ``first`` (None: not asked), else in a
        spare one, else on another disk of the PC than those of the folders ``known`` (None: on none), else None;
        ``problem`` is why not in ``first``. Every folder has a limit of its own."""

        serials = self._serials

        def look(folder, check, limit_s, take):
            def work():
                problem = check(folder)
                serials[folder_key(folder)] = disk_kind.serial(folder)
                return problem, None if problem else dvr_join.unique_final(folder, name)

            def answered(answer):
                return take(*(answer if isinstance(answer, tuple) else ("folder-unavailable", None)))

            return self.asks.ask(folder, work, answered, limit_s)

        def first_good(folders, ask, then, together):
            """``then(path)`` of the first folder that can take the record, or None when none can. ``together``: the next
            one is asked also while the one before is silent."""
            if not folders:
                return then(None)
            waiting, asked, over = deque(folders), [], []

            def ask_next():
                if over or not waiting:
                    return
                asked.append(waiting.popleft())
                ask(asked[-1], take)
                if together and waiting and not over:
                    QTimer.singleShot(int(SPARE_NEXT_S * 1000), self, ask_next)

            def take(_problem, path):
                asked.pop()
                if over:
                    return
                if path is not None or (not asked and not waiting):
                    over.append(True)
                    over.append(then(path))
                else:
                    ask_next()

            ask_next()
            return over[1] if len(over) > 1 else True

        def spare(folder, take):
            return look(folder, lambda f: dvr.check_folder(f, dvr.MIN_FREE_BYTES), SPARE_WAIT_S, take)

        def other(folder, take):
            waits = threading.Event()
            waits.set()

            def check(folder):
                return dvr.check_folder(folder, dvr.OTHER_MIN_FREE_BYTES, sure=True, wanted=waits.is_set)

            def taken(problem, path):
                waits.clear()  # an answer that comes too late leaves no folder there
                return take(problem, path)

            return look(folder, check, OTHER_WAIT_S, taken)

        def to_spares(problem, path=None):
            if path is not None:
                return done(problem, path)

            def then(path):
                return (
                    done(problem, path)
                    if path is not None or not known or not self._other_disks
                    else to_others(problem)
                )

            return first_good(spares, spare, then, together=True)

        def to_others(problem):
            """Only when every usual place has refused or used up its time: a slow one that is well comes first."""

            def found(folders):
                folders = folders if isinstance(folders, list) else []
                self._others.update(folder_key(folder) for folder in folders)
                return first_good(folders, other, lambda path: done(problem, path), together=False)

            which = partial(self._other_disks, known)  # its thread must not hold the runtime (folder_asks)
            return self.asks.ask("other disks", which, found, OTHER_WAIT_S)

        if first is None:
            return to_spares("")
        return look(first, lambda f: dvr.check_folder(f, least), wait_s, to_spares)

    def _floor(self, folder) -> int:
        """Less room than this on the disk of ``folder`` ends the record there."""
        return dvr.OTHER_STOP_FREE_BYTES if self._is_other(folder) else dvr.STOP_FREE_BYTES

    def _is_other(self, folder) -> bool:
        """On a disk of this PC that the person did not choose."""
        key = folder_key(folder)
        return key in self._others and key != folder_key(self.folder)

    def _spare_folders(self, left):
        """The spare folders but ``left``; one on the same disk, which may not answer, is the last one asked."""
        folders = [f for f in self._fallbacks if os.path.normcase(f) != os.path.normcase(left)]
        folders.sort(key=lambda f: os.path.normcase(Path(f).anchor) == os.path.normcase(Path(left).anchor))
        return folders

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
                gone = Path(getattr(pipeline, "path", None) or item[1])
                # Its file goes when it holds no picture; only its own disk says so, and no answer is not «empty».
                if gone != self._path and not getattr(pipeline, 'packets', 0):  # the spare recorder may write under the
                    self.asks.ask(gone.parent, lambda: _weigh(gone, True), lambda _: None)  # same name
                self._settle(pipeline, gone)
                self._kick_join()  # the record's last earlier file is finished now
                return
        self._finished(failed)

    def _begin(self, path, options):
        self._before, self._spares, self._unfit = [], 0, set()
        self._earlier = []
        self._second_failed = False
        self._other_used = False
        self._left = set()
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
        self._away_timer.stop()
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
        self._follow()
        old, old_path = self._pipeline, self._path
        if old_path is not None:
            self._earlier.append((old, old_path))
        self._pipeline, self._path = pipeline, path
        self._parts += 1
        self._watch_growth()
        self._close_later(old, old_path)  # the file before is finished in the background
        self._look_free()
        self.changed.emit()
        return True

    def _follow(self):
        """Its name was there already after all, so the recorder took the next one (crash_mp4.DiskFile)."""
        path = getattr(self._pipeline, "path", None)
        if path is None or self._path is None or Path(path) == Path(self._path):
            return
        if self._parts == 1 and not self._before:
            self._first_path = Path(path)
        self._path = Path(path)
        self._remember(path)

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
        now = self._path
        here = str(now.parent) if now is not None else ''
        if reason == "not-growing" and here:
            self._left.add(folder_key(here))
        if self._moving is not None:
            return
        name = now.name if now is not None else 'FPV.mp4'

        def done(problem, path):
            if self._moving is not done:
                return  # not waited for any more
            self._moving = None
            if not self._recording:
                return
            if path is not None and self._switch(path):
                if str(path.parent) == here:
                    self._say("part", dvr.FILE_LIMIT_TEXT, "info")
                else:
                    why = problem if reason == "file-limit" else reason  # why not in the same folder
                    self._say("place", dvr.moved_text(why, path.parent), "error")
            elif reason != "file-limit":  # else it goes on while the file takes it
                self._stop(reason)

        def here_again(problem, path):
            if path is not None:
                return done(problem, path)
            # Little room, but nowhere else: as long as the file before would have gone on.
            return self._find_place(here, [], name, done, least=self._floor(here))

        self._moving, self._move_at = done, self._clock()
        spares = self._spare_folders(here)
        known = None if self._other_used else [here, *spares]  # one long record does not go round all the disks
        if reason == "file-limit":  # the disk is well, only the file is too big for it
            least = max(dvr.MIN_FREE_BYTES, self._floor(here))
            self._find_place(here, spares, name, here_again, least=least, known=known)
        else:
            self._find_place(None, spares, name, done, known=known)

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
        self._follow()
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

        def done(problem, path):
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
            if problem:
                self._say("place", dvr.moved_text(problem, path.parent), "error")
            self.changed.emit()

        spares = self._spare_folders(folder)
        known = None if self._other_used else [folder, *spares]
        self._find_place(folder, spares, name, done, wait_s=RESUME_LOOK_S, least=0, known=known)

    def _look_size(self):
        path = self._path
        if self._size_looking is path:
            self._judge_size(None)  # no answer since the last look: the disk may hang
            return
        self._size_looking = path

        def work():
            size = _size_of(path)
            return size, size > FILE_LIMIT and _on_fat(path.parent)

        def done(answer):
            if self._size_looking is path:
                self._size_looking = None
            if not self._recording or path is not self._path:
                return
            size, limit = answer if isinstance(answer, tuple) else (None, False)
            if limit:
                self._move("file-limit")
            else:
                self._judge_size(size)

        self.asks.ask(path.parent, work, done)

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
            self._moving("", None)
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
        if not self._finishing or self._ending:
            return
        self._ending = True
        self._follow()
        pipeline, self._pipeline = self._pipeline, None
        path, self._path = self._path, None
        reason = self._stop_reason
        if path is not None:
            self._settle(pipeline, path)
        wrote = bool(getattr(pipeline, "packets", self._frames))
        gave = bool(getattr(pipeline, "packets", 0))  # to this very file
        # The files before this one that hold pictures (one without is removed by _pipeline_finished).
        earlier = [
            Path(getattr(old, "path", None) or file) for old, file in self._earlier if getattr(old, "packets", 1)
        ]
        self._earlier = []
        sizes = {file: None for file in (path, *self._before, *earlier) if file is not None}
        waited = set(sizes)

        def take(file, size):
            sizes[file] = None if size is NO_ANSWER else size
            waited.discard(file)
            if not waited:
                self._ended(failed, reason, path, earlier, wrote, gave, sizes)

        for file in list(sizes):
            # An empty file goes at once. Nothing else is ever removed: no answer and an error are not «empty».
            goes = file is path and not wrote
            self.asks.ask(file.parent, partial(_weigh, file, goes), partial(take, file), END_WAIT_S)
        if not sizes:
            self._ended(failed, reason, path, earlier, wrote, gave, sizes)

    def left_behind(self, path):
        """``path`` is in a folder this record has left because its file there did not grow (camera_thermal)."""
        return folder_key(Path(path).parent) in self._left

    def _ended(self, failed, reason, path, earlier, wrote, gave, sizes):
        """The record is over and its files were asked for their sizes: say what there is, and where."""
        self._finishing = self._ending = False
        before = self._before + earlier
        closing = {Path(getattr(old, "path", None) or file) for old, file in self._closing}
        for file in before:
            if sizes[file] == 0 and file in closing:
                sizes[file] = None  # its disk has not taken the end yet: nobody knows
        whole = [file for file in before if sizes[file]]
        empty = [file for file in before if sizes[file] == 0]  # pictures went there and are not there
        lost = [file for file in before if sizes[file] is None]  # their pictures went there; nobody knows
        saved = self._frames > 0 and path is not None and bool(sizes[path])
        if not saved and wrote and path is not None and sizes[path] is None:
            lost.append(path)
        if not saved and gave and path is not None and sizes[path] == 0:
            empty.append(path)
        if saved:
            whole.append(path)
        elif whole:
            saved, path = True, whole[-1]  # the last file held nothing yet: the one before it is the recording
        if saved:
            self._last_file = path.name
        if lost and not saved:
            self._set_status(dvr.problem_text("disk-silent"), "error")
        elif (failed or empty) and not saved:
            self._set_status(dvr.problem_text("recorder-failed"), "error")
        elif not saved:
            self._set_status(dvr.problem_text("no-video"), "error")
        elif lost or empty:
            text = "Запис перервано. Збережено: " if failed or reason else "Запис збережено: "
            text += _with_folders(whole) + "."
            if lost:
                silent = ", ".join(dict.fromkeys(str(file.parent) for file in lost))
                text += f" Ще частина запису на диску, який не відповідає: {silent}."
            if empty:
                text += f" Ще частина запису не збереглася, її файл порожній: {_with_folders(empty)}."
            self._set_status(text, "error")
        elif reason in ("disk-full", "not-growing"):
            self._set_status(dvr.problem_text(reason), "error")
        elif failed or reason:
            self._set_status("Запис перервано. Збережено: " + _names(whole), "error")
        elif self._before and len(whole) == 2 and whole[0].parent == whole[1].parent:
            self._set_status(f"Запис збережено у двох файлах: {whole[0].name} і {whole[1].name}", "info")
        elif self._before and len(whole) > 2:
            self._set_status(f"Запис збережено у файлах ({len(whole)}): {_names(whole)}", "info")
        elif len(whole) > 1:
            self._set_status(f"Запис збережено частинами ({len(whole)}): {_names(whole)}", "info")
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
        joiner, serial = self._joiner, self._volumes().get(str(directory), "")

        def job():
            try:
                with dvr_join.Background():
                    result = joiner(directory, cancel=cancel.is_set)
            except Exception as error:  # noqa: BLE001 - the parts are as they were
                result = dvr_join.Result("failed", reason=str(error) or type(error).__name__)
            missing = _missing(directory, serial) if result.status not in ("done", "cancelled") else ""
            if missing:  # whatever the joiner made of a path that is not there
                result = dvr_join.Result(missing)
            elif result.left_out or result.status not in ("done", "empty", "whole", "cancelled"):
                result.left = dvr_join.parts_mark(directory)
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
        elif result.status == "away":
            self._join_notes.pop(key, None)
            self._keep(directory)
            self._look_later(Path(directory).parent)
        else:
            note = self._join_notes.pop(key, {})
            if result.status in ("done", "empty", "whole", "gone"):
                self._forget(directory)
                self._say_joined(directory, result, note)
            else:
                self._say_unjoined(directory, result)
        self.refreshRecordings()
        self._kick_join()

    def _say_joined(self, directory, result, note):
        name = result.path.name if result.path is not None else ""
        if result.ok and result.left_out:
            self._told(directory, result)  # not again at every start
            left = f"Не прочитано частин: {result.left_out}, вони лишилися в папці {directory}."
            self._set_status(f"Запис відновлено: {name}. {left}", "error")
            return
        if not note or note.get("quiet") or result.status == "whole":
            return
        if note.get("cut"):
            if result.ok:
                self._set_status(f"Запис, що обірвався, збережено: {name} (без останніх 1–2 секунд).", "info")
            return
        if note.get("recovered"):
            # A record the station could not finish last time (it was closed by a crash or the power went).
            if result.ok:
                self._set_status("Запис зібрано в один файл: " + name, "info")

    def _say_unjoined(self, directory, result):
        if Path(directory).suffix.lower() == ".mp4":
            return  # a cut file of the own recorder: it plays as it is, there is nothing to say
        parts = dvr_join.parts_text(result.parts).capitalize()
        if result.status == "no-space":
            why = "на диску замало місця, щоб зібрати його в один файл. Звільніть місце — станція збере його сама."
        else:
            if self._told(directory, result):
                return  # the same parts as at an earlier start: it goes on trying, «Відео» shows them
            why = "зібрати в один файл не вдалося, частини збережено в папці " + Path(directory).name + "."
        self._set_status(f"{parts}: {why}", "error")

    def _told(self, directory, result) -> bool:
        """The pilot knows already that exactly these parts cannot be joined; from now on he does."""
        try:
            known = json.loads(str(self._settings.value(TOLD_KEY, "") or "{}"))
        except ValueError:
            known = {}
        known = known if isinstance(known, dict) else {}
        key = folder_key(directory)
        if not result.left or known.get(key) == result.left:
            return bool(result.left)
        known.pop(key, None)
        known = dict([*known.items(), (key, result.left)][-MOVED_MAX:])
        self._settings.setValue(TOLD_KEY, json.dumps(known, ensure_ascii=False))
        return False

    def _unjoined(self):
        value = self._settings.value(UNJOINED_KEY, [])
        if isinstance(value, str):
            value = [value] if value else []
        return [str(item) for item in (value or []) if item]

    def _remember(self, directory):
        """The file being written (or a parts folder) is kept in the settings, so the next start finds it even when the recordings folder was
        changed meanwhile."""
        self._keep(directory)
        self._other_used = self._other_used or self._is_other(Path(directory).parent)
        if os.path.normcase(str(Path(directory).parent)) != os.path.normcase(str(Path(self.folder))):
            moved = [item for item in self.moved_recordings() if item != str(directory)]
            self._settings.setValue(MOVED_KEY, (moved + [str(directory)])[-MOVED_MAX:])

    def _keep(self, directory):
        known = self._unjoined()
        if str(directory) not in known:
            self._settings.setValue(UNJOINED_KEY, (known + [str(directory)])[-MOVED_MAX:])
        elif self._volumes().get(str(directory)):
            return  # the folder may be on another stick by now, the record is not
        volumes = self._volumes()
        serial = self._serials.get(folder_key(Path(directory).parent))
        if serial:
            there = set(self._unjoined())
            volumes = {path: number for path, number in volumes.items() if path in there}
            self._settings.setValue(VOLUMES_KEY, json.dumps({**volumes, str(directory): serial}, ensure_ascii=False))

    def _volumes(self):
        try:
            known = json.loads(str(self._settings.value(VOLUMES_KEY, "") or "{}"))
        except ValueError:
            known = {}
        return known if isinstance(known, dict) else {}

    def _forget(self, directory):
        known = self._unjoined()
        if str(directory) in known:
            self._settings.setValue(UNJOINED_KEY, [item for item in known if item != str(directory)])

    @Slot()
    def joinLeftovers(self):
        """The station started: records left in parts (a crash or a power cut in flight, a join that was interrupted or
        had no room) become one file by themselves."""
        known = {}
        for folder in [self.folder] + list(self._fallbacks):
            known.setdefault(folder_key(folder), (folder, []))
        for item in self._unjoined():
            parent = Path(item).parent
            known.setdefault(folder_key(parent), (parent, []))[1].append(item)
        # Each folder by itself: one that hangs holds back none, and what is known of it is not forgotten.
        return sum(self._ask_leftovers(folder, items) for folder, items in known.values())

    def _ask_leftovers(self, folder, known):
        volumes = self._volumes()
        kept = {item: volumes.get(item, "") for item in known}

        def work():
            serial = disk_kind.serial(folder)
            # The letter is another stick's now: what is there says nothing of the record.
            strange = [item for item in known if serial and kept[item] and kept[item] != serial]
            mine = [item for item in known if item not in strange]
            found = dvr_join.leftovers([folder]) + crash_mp4.unfinished([folder])
            seen = {os.path.normcase(str(path)) for path in found}
            for item in mine:
                if os.path.normcase(item) not in seen and (
                    dvr_join.is_parts_dir(item) or crash_mp4.is_unfinished(item)
                ):
                    found.append(Path(item))
            try:
                with os.scandir(folder):
                    return serial, found, [item for item in mine if _is_over(item)], strange, []
            except FileNotFoundError:
                same = serial and disk_kind.serial(folder) == serial
            except OSError:
                same = False
            # Its disk is not there now: that says nothing of the records on it. It is there: they are not.
            gone = [item for item in mine if same and kept[item] == serial]
            return serial, found, [], [item for item in known if item not in gone], gone

        def done(answer):
            if answer is NO_ANSWER or answer is None:
                return 0
            self._serials[folder_key(folder)], found, over, away, gone = answer
            if away:
                self._look_later(folder)
                self._seek({item: kept[item] for item in away if kept[item]})
            busy = self.parts_states()
            writing = [p for p in [self._path] + [item[1] for item in self._closing] if p is not None]
            writes = {str(path) for path in writing}
            self._say_gone([item for item in gone if item not in writes])
            for directory in found:
                if os.path.normcase(str(directory)) in busy or directory in writing:
                    continue
                file = directory.suffix.lower() == ".mp4"
                self._wait_join(directory, {"cut": True} if file else {"recovered": True})
                self._keep(
                    directory
                )  # camera 2's file too: the folder or its disk may be another one at the next start
            over = [item for item in over if item not in writes]
            if over:
                self._settings.setValue(UNJOINED_KEY, [item for item in self._unjoined() if item not in over])
            self._kick_join()
            return len(found)

        name = "leftovers"
        return int(self.asks.ask(folder, work, done, LEFTOVERS_S, slow=True, late=done, name=name))

    def _seek(self, records):
        """{record: the number of its disk}: is that disk here under another letter?"""

        def work():
            found = {}
            for letter in disk_kind.own_letters():
                serial = disk_kind.serial(letter + "\\")
                for item, number in records.items():
                    path = letter + item[len(Path(item).drive) :]
                    if not serial or number != serial or os.path.normcase(path) == os.path.normcase(item):
                        continue
                    gone = not os.path.exists(path)
                    if not gone or disk_kind.serial(letter + "\\") == serial:
                        found[item] = (path, serial, gone)
            return found

        def done(found):
            if not isinstance(found, dict) or self._closed:
                return
            here = {}
            for old, (path, serial, gone) in found.items():
                if old not in self._unjoined():
                    continue
                if gone:
                    self._say_gone([old])
                    continue
                folder = Path(path).parent
                self._serials[folder_key(folder)] = serial
                self._forget(old)
                moved = [item for item in self.moved_recordings() if item != old]
                self._settings.setValue(MOVED_KEY, moved)
                self._remember(path)
                here.setdefault(folder_key(folder), (folder, []))[1].append(path)
            for folder, items in here.values():
                self._ask_leftovers(folder, items)

        if records:
            self.asks.ask("other letters", work, done, LEFTOVERS_S)

    def _say_gone(self, records):
        """Their disk is here and they are not: nobody looks for them any more, and it is said once."""
        for item in records:
            self._forget(item)
        if records:
            folder = Path(records[-1]).parent
            self._set_status(f"Запис, що обірвався, не відновлено: його вже немає в папці {folder}.", "info")

    def _look_later(self, folder):
        """The disk of ``folder`` is not there and has a record to be mended."""
        if self._closed:
            return
        self._away[folder_key(folder)] = folder
        if not self._away_timer.isActive():
            self._away_timer.start()

    def _look_away(self):
        """Is a disk back that had a record to be mended? (Never while a record runs: nothing is mended then.)"""
        if self._recording or self._finishing:
            return
        away, self._away = self._away, {}
        self._away_timer.stop()
        for key, folder in away.items():
            items = [item for item in self._unjoined() if folder_key(Path(item).parent) == key]
            if items:
                self._ask_leftovers(folder, items)  # one that is still not there comes back into the list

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


def _names(files) -> str:
    """Their names; with the folders when they lie in more than one (the names may be the same there)."""
    if len({folder_key(file.parent) for file in files}) > 1:
        return _with_folders(files)
    return ", ".join(file.name for file in files)


def _with_folders(files) -> str:
    return "; ".join(f"{file.name} у папці {file.parent}" for file in files)


def _missing(path, serial="") -> str:
    """ "" = ``path`` is there; "gone" = its folder is there without it; "away" = its disk does not show even the folder, or
    it is another disk than that of the number ``serial``."""
    for _ in range(2):  # a disk that comes back just between the two looks has not lost it
        try:
            os.stat(path)
            return ""
        except FileNotFoundError:
            pass
        except OSError:
            return "away"
        try:
            with os.scandir(Path(path).parent):
                pass
        except OSError:
            return "away"
    now = disk_kind.serial(Path(path).parent) if serial else ""
    return "away" if now and now != serial else "gone"


def _is_over(item) -> bool:
    """Nothing is left to do with this record: it is whole or no more. One the disk does not read is not over."""
    try:
        path = Path(item)
        if path.stat().st_size and path.is_file():
            with open(path, "rb") as file:
                file.read(1)
        return not (dvr_join.is_parts_dir(path) or crash_mp4.is_unfinished(path))
    except FileNotFoundError:
        return True
    except OSError:
        return False


def _problem(answer) -> str:
    """The word of dvr.check_folder; no answer and an error in asking are «unavailable» too."""
    return answer if isinstance(answer, str) and answer else "folder-unavailable"


def _weigh(path: Path, empty_goes: bool) -> int | None:
    """The size of a record's file; None when it is not there. An empty one is removed when ``empty_goes``."""
    try:
        size = _size_of(path)
    except OSError:
        return None  # the disk did not say that it is empty
    if not size and empty_goes:
        _remove_quietly(path)
    return size


def _to_bin(path, given_up) -> bool:
    from PySide6.QtCore import QFile

    if not Path(path).is_file():
        return False
    for _ in range(LET_GO_TRIES):  # the preview of this video may still read it: it lets go within a picture
        if given_up.is_set() or not crash_mp4.is_held(path):
            break
    if given_up.is_set():
        return False  # given up: the pilot was told that the disk does not answer, so it is not deleted later
    result = QFile.moveToTrash(str(path)) if hasattr(QFile, 'moveToTrash') else False
    if result[0] if isinstance(result, tuple) else result:
        return True
    if given_up.is_set():
        return False  # the bin itself took that long: for good is asked for anew
    try:
        Path(path).unlink()
        return True
    except OSError:
        return False


def _remove_quietly(path: Path):
    try:
        os.remove(path)
    except OSError:
        pass
