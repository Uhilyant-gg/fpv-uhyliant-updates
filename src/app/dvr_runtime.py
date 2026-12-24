"""Flight video recording (DVR) started and stopped by the pilot.

Frames come from the video sink of the primary player, so the recording is
exactly the picture shown on screen, encoded into an MP4 file through Qt
Multimedia (H.264 where the platform has an encoder, as on Windows).
The recordings folder is a station setting, not part of a vehicle preset.

Sound (owner, 2026-12-09): the camera's microphone (camera_audio, 48 kHz mono) goes into the same file as AAC, each
piece at the moment it came, on the video frames' own clock. Qt's recorder waits for every input before it writes
anything, so the sound track never stops: silence stands in wherever the camera sends none (a recording from a camera
without sound simply has a silent track).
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
    QStandardPaths,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtMultimedia import (
    QAudioBuffer,
    QAudioBufferInput,
    QAudioFormat,
    QMediaCaptureSession,
    QMediaFormat,
    QMediaRecorder,
    QVideoFrame,
    QVideoFrameInput,
    QVideoSink,
)

import crash_mp4
import dvr
import dvr_join
import dvr_own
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
# A flight is recorded in parts of a minute and is ONE file after it (owner, 2026-12-23; docs/notes/video.md, «Record
# in parts»). An MP4's index is written last, and Qt's recorder cannot write one that survives a cut: a power cut or a
# station crash during a one-file record loses it whole, with parts it loses the last part only. The parts live in
# ``<name>.parts`` beside where the record will be and are joined when the record ends (dvr_join: packets copied,
# nothing encoded again), or at the next start after a crash. PART_S = 0 is the one-file record of 2.1.48.
# The seam: Qt's input takes an encoder's first frame and then refuses frames until the encoder runs (8 frames on the
# CI's Linux, up to a second with Media Foundation). So the next part's encoder is started ahead and gets the SAME
# frames as the part before; the ones it refuses are KEPT and sent in order once it takes frames again (they carry
# their own times), so a part holds every frame from its first one on. When it took NEXT_STEADY in a row and nothing
# waits, the part before is closed. The join cuts the tail of the part before at the next part's first frame.
# Qt counts a file's time from its first frame (measured: a first frame at 60 s gives a 3 s file from 150 frames);
# the moment of each part's first frame on the record's clock goes to the parts' journal.
# Why a minute: a cut loses a minute at most, and every seam costs a second encoder for under a second; shorter
# parts mean more seams for little more safety.
PART_S_BUILT = 60.0
PART_S = PART_S_BUILT
NEXT_STEADY = 5
NEXT_WAIT_S = 15.0  # an encoder that is not steady after this long is given up; the part before goes on
# Frames kept for a starting encoder: at most this many and this much memory (1080p YUV = 3.1 MB a frame, so about
# 30 frames: half a second at 60 fps, a second at 30); more = the encoder is given up, the part before goes on and the
# next part is tried a part later. Measured 2026-12-24 (owner's PC, 1080p60): 90 frames = 280 MB, and sending or
# freeing them in one go held the screen's thread 24–36 ms; so they go to the encoder NEXT_SEND_MAX at a time and are
# freed in the disk worker.
NEXT_HELD_MAX = 90
NEXT_HELD_BYTES = 96 * 1024 * 1024
NEXT_SEND_MAX = 3
# The station's own recorder (dvr_own.py, owner 2026-12-24): one file that opens after a crash, nothing to join. The
# record in parts above stays for the PC where no encoder passes its trial, and takes a record over when the own encoder
# fails in flight. False = always in parts (2.1.50).
OWN_RECORDER = True
RESUME_WAIT_S = 15.0  # the Qt encoder that takes over did not start within this: the record stops and says so
JOIN_EXIT_S = 20.0  # closing the station waits this long for the record to become one file; else the next start joins
JOINING_TEXT = "Запис збирається в один файл…"
UNJOINED_KEY = "dvr/unjoined"
AUDIO_RATE = 48000  # camera_audio.RATE
AUDIO_PIECE_US = 20_000  # one Opus frame: it came this long after its first sample
AUDIO_LATE_US = 150_000  # the camera's sound is waited for this long, then silence stands in
AUDIO_OVERLAP_US = 60_000  # sound this far behind what is already written: its start is dropped (no echo, no drift)
SILENCE_MAX_SAMPLES = AUDIO_RATE // 2  # silence goes in pieces of at most 0.5 s


def _local_path(value) -> str:
    return local_path(value)


def system_default_folder() -> str:
    movies = QStandardPaths.writableLocation(QStandardPaths.MoviesLocation)
    return str(Path(movies) / "FPV Uhyliant") if movies else dvr.default_recordings_folder()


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


def _media_format(file_format):
    media_format = QMediaFormat(file_format)
    if QMediaFormat.VideoCodec.H264 in media_format.supportedVideoCodecs(QMediaFormat.ConversionMode.Encode):
        media_format.setVideoCodec(QMediaFormat.VideoCodec.H264)
    if QMediaFormat.AudioCodec.AAC in media_format.supportedAudioCodecs(QMediaFormat.ConversionMode.Encode):
        media_format.setAudioCodec(QMediaFormat.AudioCodec.AAC)
    return media_format


class QtRecorderPipeline:
    """Qt Multimedia encoder fed with QVideoFrames."""

    def __init__(self, path: Path, on_finished):
        self._on_finished = on_finished
        self._failed = False
        self._done = False
        self.input = QVideoFrameInput()
        self.session = QMediaCaptureSession()
        self.session.setVideoFrameInput(self.input)
        self.audio = QAudioBufferInput()
        self.session.setAudioBufferInput(self.audio)
        self._audio_format = QAudioFormat()
        self._audio_format.setSampleRate(AUDIO_RATE)
        self._audio_format.setChannelCount(1)
        self._audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self.recorder = QMediaRecorder()
        self.session.setRecorder(self.recorder)
        self.recorder.setMediaFormat(_media_format(QMediaFormat.FileFormat.MPEG4))
        self.recorder.setQuality(QMediaRecorder.Quality.HighQuality)
        self.recorder.setOutputLocation(QUrl.fromLocalFile(str(path)))
        self.recorder.errorOccurred.connect(self._error)
        self.recorder.recorderStateChanged.connect(self._state)

    def configure(self, options):
        """Format, size, frame rate and quality chosen by the pilot."""
        self.recorder.setMediaFormat(_media_format(QMediaFormat.FileFormat.MPEG4))
        quality = options.get('quality', 'high')
        self.recorder.setQuality(
            {
                'high': QMediaRecorder.Quality.HighQuality,
                'normal': QMediaRecorder.Quality.NormalQuality,
                'low': QMediaRecorder.Quality.LowQuality,
            }[quality]
        )
        self.recorder.setVideoBitRate(BITRATES[quality])
        if options.get('sound') == '0':  # no sound track at all (the pilot's choice): the input is taken away
            self.session.setAudioBufferInput(None)
            self.audio = None
        # A later part of a record keeps the picture size of the first one (frame_size): the parts are joined.
        size = SIZES.get(options.get('size')) or options.get('frame_size')
        if size:
            from PySide6.QtCore import QSize

            self.recorder.setVideoResolution(QSize(*size))
        if options.get('fps') in ('30', '60'):
            self.recorder.setVideoFrameRate(float(options['fps']))

    def start(self):
        self.recorder.record()

    def send(self, frame) -> bool:
        return bool(self.input.sendVideoFrame(frame))

    def send_audio(self, pcm: bytes, start_us: int) -> bool:
        """48 kHz mono 16-bit sound that starts start_us after the first video frame."""
        if self.audio is None:
            return False
        return bool(self.audio.sendAudioBuffer(QAudioBuffer(pcm, self._audio_format, int(start_us))))

    @property
    def done(self):
        return self._done

    def stop(self):
        self.recorder.stop()
        # Already stopped (by its own error): Qt sends no state change, so finish here.
        if self.recorder.recorderState() == self.recorder.RecorderState.StoppedState:
            self._finish()

    def _error(self, *_):
        self._failed = True
        if self.recorder.recorderState() == self.recorder.RecorderState.StoppedState:
            self._finish()

    def _state(self, state):
        if state == self.recorder.RecorderState.StoppedState:
            self._finish()

    def _finish(self):
        if not self._done:
            self._done = True
            self._on_finished(self._failed)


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


class ResumedPipeline:
    """The record goes on in ``factory``'s encoder after the station's own one failed: the pictures and the sound that did
    not get into its file wait here and go first, in order and with their own times, a few at a time."""

    def __init__(self, frames, sounds, clock):
        self._frames = deque(frames)
        self._sounds = deque(sounds)
        self._clock = clock
        self._since = clock()
        self._inner = None
        self._went = False
        self._heard = False
        self.first_us = self._frames[0][1] if self._frames else None
        self.done = False
        self.lost = 0

    def begin(self, pipeline):
        self._inner = pipeline
        self._since = self._clock()

    @property
    def trouble(self):
        return "" if self._went or self._clock() - self._since < RESUME_WAIT_S else "never-started"

    def send(self, frame) -> bool:
        at = frame.startTime()
        if self.first_us is None:
            self.first_us = at
        self._frames.append((frame, at))
        if len(self._frames) > dvr_own.WAIT_FRAMES * 2:  # bounded: the oldest go
            self._frames.popleft()
            self.lost += 1
        for _ in range(NEXT_SEND_MAX):
            if self._inner is None or not self._frames:
                break
            waiting, at = self._frames[0]
            waiting.setStartTime(at)
            if not self._inner.send(waiting):
                break
            self._frames.popleft()
            if not self._went:
                self._went, self.first_us = True, at
        self._send_sounds()
        return True

    absolute_sound = True

    def send_audio(self, pcm, start_us) -> bool:
        self._sounds.append((pcm, start_us))
        self._send_sounds()
        return True

    def _send_sounds(self):
        """What the encoder refuses (it is busy with the piece before) waits its turn: a piece lost here would shift the
        sound after it."""
        if not self._went or not hasattr(self._inner, "send_audio"):
            return
        while self._sounds:
            pcm, start_us = self._sounds[0]
            if start_us < self.first_us:
                self._sounds.popleft()
                continue
            if not self._heard and start_us > self.first_us:
                # Qt puts the first piece it gets at the file's beginning: silence up to it keeps the sound in step.
                self._heard = True
                gap = (start_us - self.first_us) * AUDIO_RATE // 1_000_000
                self._sounds.appendleft((bytes(2 * gap), self.first_us))
                continue
            self._heard = True
            if not self._inner.send_audio(pcm, start_us - self.first_us):
                break
            self._sounds.popleft()

    def stop(self):
        if self._inner is None:
            self.done = True
            return
        self._inner.stop()
        self.done = bool(getattr(self._inner, "done", False))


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
    _freeLooked = Signal(object)  # free bytes (or None), from the disk worker
    _sizeLooked = Signal(object, object)  # (the file, its size or None), from the disk worker
    _diskDone = Signal(object, object)  # (what to do with the answer, the answer), from the disk worker
    _joinDone = Signal(object, object)  # (the parts folder, dvr_join.Result), from the join worker

    def __init__(
        self,
        settings=None,
        pipeline_factory=QtRecorderPipeline,
        clock=None,
        now=datetime.now,
        default_folder=None,
        open_url=QDesktopServices.openUrl,
        disk=None,
        fallbacks=None,
        part_s=PART_S,
        joiner=dvr_join.join,
        join_worker=None,
        own_factory=None,
    ):
        super().__init__()
        self._settings = settings or app_paths.settings()
        self._pipeline_factory = pipeline_factory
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
        self._part_s = float(part_s or 0)
        # The own recorder is the station's; a caller that names the encoder or the part length gets the parts.
        if own_factory is None and OWN_RECORDER and pipeline_factory is QtRecorderPipeline and part_s == PART_S_BUILT:
            own_factory = dvr_own.OwnRecorderPipeline
        self._own_factory = own_factory
        self._own = False  # this record is written by the own recorder
        self._before = ""  # the file the own recorder left when the record in parts took over
        self._warm_at = -1e18
        self._warmed = set()
        self._warming = None  # the thread the encoders are tried in
        self._rate = 0.0  # pictures a second that come (smoothed)
        self._rate_at = None
        self._joiner = joiner
        self._join_submit = join_worker  # its own thread (made at the first join): a join never holds the disk checks
        self._in_parts = False  # this record is written in parts
        self._final = None  # the file the record will be
        self._dir = None  # the parts folder being written
        self._groups = []  # the record's earlier parts folders (it moved to a spare folder)
        self._unnoted = False  # the current part's first frame is not in the journal yet
        self._frame_size = None  # the picture size of the record's first frame; () when the frame does not say
        self._join_queue = []  # parts folders waiting to become one file
        self._joining = None
        self._join_cancel = None
        self._join_notes = {}  # parts folder -> what is known of its record, for the line said when it is joined
        self._held = {}  # parts folders that could not be joined (tried again by itself): folder -> why
        self._closed = False
        self._joinDone.connect(self._join_done)
        self._closing = []  # earlier parts whose files are still being finished: (pipeline, path)
        self._frame_at = -1e18  # when the last frame came
        self._unused = set()  # files of encoders started ahead and never used: removed when they close
        self._parts = 0
        self._first_path = None
        self._part_started = 0.0
        self._options = None
        self._moving = False
        # The next part's encoder, started ahead: [pipeline, path, since, taken in a row, its first frame's time,
        # the frames it has not taken yet, their bytes].
        self._next = None
        self._sound_from_us = 0  # where the current part's sound track begins on the record's own time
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
        self._status = ""
        self._status_level = ""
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
        self._disk = disk or gui_offload.Worker('dvr-disk').submit
        self._free_bytes = None
        self._free_asked = False
        self._free_looking = False
        self._free_again = False
        self._freeLooked.connect(self._free_done)
        self._sizeLooked.connect(self._size_done)
        self._diskDone.connect(self._disk_answered)
        self._starting = False  # the folder is being checked in the disk worker (start)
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

    def _inside(self, path):
        try:
            return Path(path).resolve().parent == Path(self.folder).resolve() and Path(path).is_file()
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
        """{parts folder: 'recording' | 'joining'} for the folders the station is busy with; any other parts folder
        is a record that waits in parts (video_library shows each with its own line)."""
        states = {}
        for directory in self._join_queue + ([self._joining] if self._joining is not None else []):
            states[os.path.normcase(str(directory))] = 'joining'
        if self._recording or self._finishing:
            for directory in self._groups + [self._dir]:
                if directory is not None:
                    states[os.path.normcase(str(directory))] = 'recording'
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
        """The file being recorded now (camera_thermal puts its own beside it); None when nothing is. A record in
        parts answers with the file it will be."""
        if not self._recording:
            return None
        return self._final if self._in_parts else self._path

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

        self._disk(job)
        return box[0] if box else True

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
        if self._free_looking:
            self._free_again = True  # the folder may have changed meanwhile: read again after this answer
            return
        self._free_looking = True
        target = str(self._path.parent) if self._path is not None else self.folder

        def job():
            free = None
            try:
                folder = Path(target)
                while not folder.exists() and folder.parent != folder:
                    folder = folder.parent
                free = dvr.free_bytes(folder)
            finally:
                self._freeLooked.emit(free)

        self._disk(job)

    def _free_done(self, free):
        self._free_looking = False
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
        return self._status

    @Property(str, notify=changed)
    def statusLevel(self):
        return self._status_level

    @Property(str, notify=changed)
    def trouble(self):
        """Why REC is yellow (owner 2026-12-25): nothing to record, the record goes on somewhere else, or the last one
        broke and none has been started since; "" = all is well."""
        if not self._recording and not self._video_available:
            return dvr.problem_text("no-video")
        if self._status_level == "error" and (self._recording or dvr.is_failure(self._status)):
            return self._status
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
        if self._own_factory is not None:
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

        fallbacks = list(self._fallbacks)
        place = self._place
        self._own = self._own_factory is not None

        def work():
            # The chosen folder, else the first spare one that can take a recording (audit 2.1.48, V6).
            usable, problem = dvr.first_usable([folder] + fallbacks)
            return problem, (place(usable, name) if usable else None)

        def done(answer):
            self._starting = False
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
                self._set_status(dvr.moved_text(problem, path.parent), "error")
            return began

        # Audit 2.1.37 (A3): the folder is checked off the screen's thread; the button waits (canStart) meanwhile.
        self._starting = True
        self.changed.emit()
        return self._off_gui(work, done)

    def _place(self, folder, name):
        """The record's file in ``folder`` (touches the disk); a record in parts gets its parts folder made."""
        if self._own:
            return dvr_join.unique_final(folder, name)
        if not self._part_s:
            return dvr.unique_path(folder, name)
        path = dvr_join.unique_final(folder, name)
        dvr_join.parts_dir(path).mkdir(parents=True, exist_ok=True)
        return path

    def _open(self, path, options):
        """A started encoder writing ``path`` (raises when it cannot be made). Each knows itself when it finishes:
        an earlier part closing must not be taken for the end of the recording."""
        holder = []
        factory = self._pipeline_factory
        if self._own:
            factory = self._own_factory
            options = dict(options, rate=self._record_rate(options))
        pipeline = factory(path, lambda failed: self._pipeline_finished(holder, failed))
        holder.append(pipeline)
        if hasattr(pipeline, 'configure'):
            pipeline.configure(options)
        pipeline.start()
        return pipeline

    def _pipeline_finished(self, holder, failed):
        pipeline = holder[0] if holder else None
        if self._next is not None and self._next[0] is pipeline:
            # The encoder started ahead ended by itself before it took a frame: the part before goes on.
            path = self._next[1]
            self._next = None
            self._part_started = self._clock()
            self._disk(lambda: _remove_quietly(path))
            return
        for item in list(self._closing):
            if item[0] is pipeline:
                self._closing.remove(item)
                # Its file goes when it holds no picture; looked at and removed off the screen's thread.
                unused, gone = item[1] in self._unused, item[1]
                self._unused.discard(gone)
                self._disk(lambda: _remove_quietly(gone) if unused or not _non_empty(gone) else None)
                self._settle(pipeline, gone)
                self._kick_join()  # the record's last earlier part is a finished file now
                return
        self._finished(failed)

    def _begin(self, path, options):
        parts = bool(self._part_s) and not self._own
        self._before = ""
        final, directory = path, (dvr_join.parts_dir(path) if parts else None)
        if parts:
            path = dvr_join.part_file(directory, 1)
        try:
            pipeline = self._open(path, options)
        except Exception:
            if parts:
                self._disk(lambda: dvr_join.clear(directory))
            self._set_status(dvr.problem_text("recorder-failed"), "error")
            return False
        if self._join_cancel is not None:
            self._join_cancel.set()  # a record being joined waits: it goes on after this recording
        self._in_parts, self._final, self._dir, self._groups = parts, final, directory, []
        self._unnoted, self._frame_size = parts, None
        if parts:
            self._remember(directory)
        elif self._own:
            self._remember(path)
        self._pipeline = pipeline
        self._path = path
        self._first_path = path
        self._parts = 1
        self._options = options
        self._moving = False
        self._watch_growth()
        self._min_frame_us = 1_000_000 // int(options['fps']) - 2000 if options['fps'] != 'source' else 0
        self._composing = any(layers(options))
        self._camera_only.begin()
        self._last_sent_us = None
        self._audio_samples = 0
        self._sound_from_us = 0
        self._sound = options['sound'] == '1'  # a change while recording counts from the next file
        self._recording = True
        self._started = self._clock()
        self._first_frame_us = None
        self._frames = 0
        self._elapsed = 0.0
        self._ticks = 0
        self._status = ""
        self._status_level = ""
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
        """Stop and wait until the file is finalized, so closing the app keeps the video playable. A record in parts
        becomes one file here when that takes a moment (join_s at most); else the next start joins it."""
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
        self._part_started = self._clock()
        self._seen_size = 0
        self._grew_at = self._clock()
        self._grew_frames = self._frames

    def _switch(self, path):
        """Go on recording into ``path`` at once (the disk of the file before is gone or full, so there is nothing to
        wait for). False when the new encoder cannot be made (the old file goes on)."""
        final, directory = path, None
        if self._in_parts:
            directory = dvr_join.parts_dir(path)
            path = dvr_join.part_file(directory, 1)
        try:
            pipeline = self._open(path, self._options)
        except Exception:  # noqa: BLE001 - the recording goes on in the file it has
            return False
        self._drop_next()
        if self._in_parts:
            # The record goes on as a record of its own in the spare folder; what the folder before holds is joined
            # there, each to one file.
            self._groups.append(self._dir)
            self._final, self._dir, self._parts, self._unnoted = final, directory, 0, True
            self._remember(directory)
        elif self._own:
            self._remember(path)
        self._take(pipeline, path)
        self._sound_from_us = self._audio_samples * 1_000_000 // AUDIO_RATE
        return True

    def _take(self, pipeline, path):
        """The recording goes on in ``pipeline``; the file before is finished in the background."""
        old, old_path = self._pipeline, self._path
        self._pipeline, self._path = pipeline, path
        self._parts += 1
        self._watch_growth()
        self._close_later(old, old_path)
        self._look_free()
        self.changed.emit()

    def _close_later(self, pipeline, path):
        self._closing.append((pipeline, path))
        try:
            pipeline.stop()
        except Exception:  # noqa: BLE001 - a dead encoder (its disk is gone): nothing more to finish
            self._closing = [item for item in self._closing if item[0] is not pipeline]
        if getattr(pipeline, 'done', False):
            self._closing = [item for item in self._closing if item[0] is not pipeline]

    def _drop_next(self):
        """The encoder started ahead is not needed (the record ended or moved, or it never took a frame): its file,
        which holds no picture, goes."""
        if self._next is None:
            return
        pipeline, path = self._next[0], self._next[1]
        held = self._next[5]
        self._next = None
        if held:
            self._disk(held.clear)  # the kept pictures are freed off the screen's thread (tens of MB)
        self._unused.add(path)
        self._close_later(pipeline, path)
        if not any(item[0] is pipeline for item in self._closing):
            self._unused.discard(path)
            self._disk(lambda: _remove_quietly(path))

    def _offer_next(self, frame, start_us):
        """The frame the current part took goes to the next part's encoder too. A frame it refuses (it is starting)
        waits and is sent before any later one, so the part holds every frame from its first on. Once it took
        NEXT_STEADY frames in a row and none waits, the record goes on there and the part before is closed."""
        entry = self._next
        held = entry[5]
        held.append((frame, start_us))
        entry[6] += _picture_bytes(frame)
        sent = 0
        while held and sent < NEXT_SEND_MAX:  # a few at a time: catching up never holds the screen's thread
            sent += 1
            try:
                took = bool(entry[0].send(held[0][0]))
            except Exception:  # noqa: BLE001 - a broken encoder: the part before goes on
                self._drop_next()
                self._part_started = self._clock()
                return
            if not took:
                entry[3] = 0
                break
            gone, at = held.popleft()
            entry[6] -= _picture_bytes(gone)
            if entry[4] is None:
                entry[4] = at  # the part and its sound track begin with this picture
                self._note(self._dir, self._parts + 1, at)
            entry[3] += 1
        if not held and entry[3] >= NEXT_STEADY:
            self._next = None
            self._sound_from_us = entry[4]
            self._take(entry[0], entry[1])
        elif len(held) > NEXT_HELD_MAX or entry[6] > NEXT_HELD_BYTES or self._clock() - entry[2] >= NEXT_WAIT_S:
            self._drop_next()
            self._part_started = self._clock()  # tried again a part later

    def _next_part(self):
        """Start the next part's encoder ahead (see PART_S); the record moves to it in _offer_next."""
        if self._moving or self._next is not None or self._path is None or self._dir is None:
            return
        path = dvr_join.part_file(self._dir, self._parts + 1)
        if any(item[1] == path for item in self._closing):
            return  # an encoder given up on this very file is still closing: tried at the next tick
        options = dict(self._options, frame_size=self._frame_size) if self._frame_size else self._options
        try:
            self._next = [self._open(path, options), path, self._clock(), 0, None, deque(), 0]
        except Exception:  # noqa: BLE001 - the recording goes on in the file it has
            self._part_started = self._clock()

    def _note(self, directory, number, start_us):
        """The part's first frame goes to the parts' journal (the join puts the part at this moment of the record)."""

        def job():
            try:
                dvr_join.note_part(directory, number, start_us)
            except OSError:
                pass  # the disk is gone: the record moves or stops by the disk checks

        self._disk(job)

    def _move(self, reason):
        """The disk filled up or the file stopped growing: the recording goes on in a spare folder and says so once;
        only when there is none it stops (audit 2.1.48, V6)."""
        if not self._recording:
            return
        if self._moving:
            return
        now = self._final if self._in_parts else self._path
        here = str(now.parent) if now is not None else ''
        name = now.name if now is not None else 'FPV.mp4'
        spare = [f for f in self._fallbacks if os.path.normcase(f) != os.path.normcase(here)]
        self._moving = True
        place = self._place

        def work():
            usable, _ = dvr.first_usable(spare)
            return place(usable, name) if usable else None

        def done(path):
            self._moving = False
            if not self._recording:
                return
            if path is not None and self._switch(path):
                self._set_status(dvr.moved_text(reason, path.parent), "error")
            else:
                self._stop(reason)

        self._off_gui(work, done)

    def _settle(self, pipeline, path):
        """A file of the own recorder is closed: an ordinary MP4, or (its encoder or disk hung) one to be mended."""
        whole = getattr(pipeline, "whole", None)
        if whole is None:
            return
        if whole or not pipeline.packets:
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
        if isinstance(pipeline, ResumedPipeline):
            self._stop("recorder-failed")
        elif why in ("disk", "disk-full"):
            self._move("disk-full" if why == "disk-full" else "not-growing")
        elif not self._moving:
            self._fall_back(why)

    def _fall_back(self, why):
        """The own encoder failed: the record goes on in parts (Qt's encoder) from the first picture that is not in the
        file, in a file of its own beside it."""
        old, old_path = self._pipeline, self._path
        frames, sounds = old.take_back()
        flight_recorder.event(
            "record-fallback",
            "запис: власний кодувальник не впорався, запис іде частинами",
            why=why,
            encoder=getattr(old, "encoder", ""),
            kept=len(frames),
        )
        waiting = ResumedPipeline(frames, sounds, self._clock)
        started = bool(getattr(old, "packets", 0))
        self._own = False
        self._pipeline = waiting
        self._before = old_path.name if started else ""
        self._close_later(old, old_path)
        if getattr(old, "done", False):
            self._settle(old, old_path)
        folder, name, place = str(old_path.parent), old_path.name, self._place

        def done(path):
            if not self._recording or self._pipeline is not waiting:
                if path is not None:
                    self._disk(lambda: dvr_join.clear(dvr_join.parts_dir(path)))
                return
            if path is None:
                self._stop("recorder-failed")
                return
            directory = dvr_join.parts_dir(path)
            part = dvr_join.part_file(directory, 1)
            holder = [waiting]
            try:
                pipeline = self._pipeline_factory(part, lambda failed: self._pipeline_finished(holder, failed))
                if hasattr(pipeline, "configure"):
                    size = dvr_own.output_size(self._options, *self._frame_size) if self._frame_size else None
                    pipeline.configure(dict(self._options, frame_size=size) if size else self._options)
                pipeline.start()
            except Exception:  # noqa: BLE001 - neither encoder works here
                self._disk(lambda: dvr_join.clear(directory))
                self._stop("recorder-failed")
                return
            self._in_parts, self._final, self._dir, self._groups = True, path, directory, []
            self._path, self._parts, self._first_path = part, 1, part
            self._remember(directory)
            self._note(directory, 1, waiting.first_us or 0)
            waiting.begin(pipeline)
            self._watch_growth()
            self.changed.emit()

        self._off_gui(lambda: place(folder, name) if self._part_s else None, done)

    def _look_size(self):
        path = self._path

        def job():
            size = None
            try:
                size = path.stat().st_size
            except OSError:
                pass
            finally:
                self._sizeLooked.emit(path, size)

        self._disk(job)

    def _size_done(self, path, size):
        if not self._recording or path != self._path:
            return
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
        self._drop_next()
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
        self._frame_at = self._clock()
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
            took = self._pipeline.send(frame)
            if not took and self._own:
                self._look_trouble()  # its encoder failed: this picture goes the new way too
                took = self._recording and not self._own and self._pipeline.send(frame)
            if took:
                self._frames += 1
                if self._unnoted:
                    self._unnoted = False
                    self._note(self._dir, self._parts, start_us)
                if self._frame_size is None:
                    self._frame_size = _picture_size(frame)
        except Exception:
            self._stop("recorder-failed")
            return
        self._look_trouble()
        if not self._recording:
            return
        if self._next is not None:
            self._offer_next(frame, start_us)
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
        while self._audio_samples < samples:
            n = min(samples - self._audio_samples, SILENCE_MAX_SAMPLES)
            self._audio_send(bytes(2 * n))

    def _audio_send(self, pcm):
        if not pcm:
            return
        start_us = self._audio_samples * 1_000_000 // AUDIO_RATE
        self._audio_samples += len(pcm) // 2
        try:
            absolute = getattr(self._pipeline, "absolute_sound", False)
            self._pipeline.send_audio(pcm, start_us if absolute else max(0, start_us - self._sound_from_us))
        except Exception:  # noqa: BLE001 - the sound never stops the video's recording
            pass
        entry = self._next
        if entry is not None and entry[4] is not None and start_us >= entry[4]:
            try:  # the next part hears what it already sees
                entry[0].send_audio(pcm, start_us - entry[4])
            except Exception:  # noqa: BLE001
                pass

    def _tick(self):
        if not self._recording:
            return
        self._elapsed = max(0.0, self._clock() - self._started)
        self._ticks += 1
        if self._ticks % DISK_CHECK_EVERY_TICKS == 0 and self._path is not None:
            self._look_free()  # a full disk moves or stops the recording when the answer comes (_free_done)
        if self._ticks % SIZE_CHECK_EVERY_TICKS == 0 and self._path is not None:
            self._look_size()
        self._look_trouble()  # an encoder that hangs is seen also when no picture comes
        if not self._recording:
            return
        # Only while the picture comes: an encoder started ahead waits for its first frame.
        due = self._part_s and self._in_parts and self._clock() - self._part_started >= self._part_s
        if due and self._clock() - self._frame_at < 2.0:
            self._next_part()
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
        if self._in_parts:
            self._finish_parts(failed, reason)
            return
        if path is not None:
            self._settle(pipeline, path)
        first, parts = self._first_path or path, self._parts
        saved = path is not None and self._frames > 0 and _non_empty(path)
        if not saved and path is not None:
            _remove_quietly(path)
        if not saved and parts > 1 and first is not None and first != path and _non_empty(first):
            saved, path = True, first  # the last part held nothing yet: the parts before it are the recording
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
        elif parts > 1:
            self._set_status(f"Запис збережено частинами ({parts}): {first.name}", "info")
        else:
            self._set_status("Запис збережено: " + path.name, "info")
        self.refreshRecordings()
        self._kick_join()

    # --- the parts become one file -------------------------------------------------------------------
    def _finish_parts(self, failed, reason):
        """The record ended: its parts folder (and the ones it left when it moved) wait to be joined."""
        groups = [d for d in self._groups + [self._dir] if d is not None]
        self._groups = []
        saved = self._frames > 0
        if saved:
            self._last_file = self._final.name
        note = {
            "failed": bool(failed),
            "reason": reason,
            "saved": saved,
            "folders": len(groups),
            "before": self._before,
        }
        self._join_notes[str(groups[-1])] = note
        # The folder the record ended in first: its line is the record's. The ones before it say a word only when
        # they could not be joined.
        for directory in [groups[-1]] + groups[:-1]:
            self._wait_join(directory, {"earlier": True})
        for key, why in list(self._held.items()):
            if why == "no-space":  # there may be room now
                self._wait_join(Path(key), {"recovered": True})
        if saved and (self._parts > 1 or self._closing):
            self._set_status(JOINING_TEXT, "info")
        self._kick_join()
        if self._joining is None and not self._join_queue:
            self.refreshRecordings()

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
        self._held.pop(str(directory), None)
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
                self._held[key] = result.status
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
            return
        if note.get("earlier"):
            return  # the record's line is its last folder's
        failed, reason = note.get("failed"), note.get("reason", "")
        if result.ok:
            self._last_file = name
        if not result.ok or not note.get("saved"):
            self._set_status(dvr.problem_text("recorder-failed" if failed else "no-video"), "error")
        elif reason in ("disk-full", "not-growing"):
            self._set_status(dvr.problem_text(reason), "error")
        elif failed or reason:
            self._set_status("Запис перервано. Збережено: " + name, "error")
        elif note.get("before"):
            self._set_status(f"Запис збережено у двох файлах: {note['before']} і {name}", "info")
        elif note.get("folders", 1) > 1:
            self._set_status(
                f"Запис збережено у {note['folders']} папках (диск змінився під час запису): {name}", "info"
            )
        else:
            self._set_status("Запис збережено: " + name, "info")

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
        """The parts folder is kept in the settings, so the next start finds it even when the recordings folder was
        changed meanwhile."""
        known = self._unjoined()
        if str(directory) not in known:
            self._settings.setValue(UNJOINED_KEY, known + [str(directory)])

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
            here = (
                {str(directory) for directory in found}
                | {str(path) for path in writing}
                | {str(d) for d in self._groups + [self._dir] if d}
            )
            gone = [item for item in known if item not in here]
            if gone:
                self._settings.setValue(UNJOINED_KEY, [item for item in self._unjoined() if item not in gone])
            self._kick_join()
            return len(found)

        return self._off_gui(work, done)

    def _set_status(self, text, level):
        self._status = text
        self._status_level = level
        self.changed.emit()


def _picture_size(frame):
    """(width, height) of a frame; () when it does not say."""
    try:
        size = frame.size()
        width, height = int(size.width()), int(size.height())
    except (AttributeError, TypeError, ValueError):
        return ()
    return (width, height) if width > 0 and height > 0 else ()


def _picture_bytes(frame) -> int:
    """About how much memory the frame's picture takes (YUV 4:2:0 = 1.5 bytes a pixel, anything else counted as 4)."""
    size = _picture_size(frame)
    if not size:
        return 0
    try:
        name = frame.pixelFormat().name
    except AttributeError:
        name = ""
    light = any(word in name for word in ("YUV420", "NV12", "NV21", "YV12", "IMC"))
    return size[0] * size[1] * 3 // 2 if light else size[0] * size[1] * 4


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
