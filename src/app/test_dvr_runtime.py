"""DvrRuntime logic with a fake encoder; the real encoders are in test_dvr_recording_qt."""

import contextlib
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QByteArray, QObject, QSettings, Signal

import camera_only
import dvr
import dvr_join
import dvr_runtime
from dvr_runtime import FOLDER_KEY, DvrRuntime


class FakePipeline:
    instances = []

    def __init__(self, path, on_finished):
        self.path = path
        self.on_finished = on_finished
        self.frames = []
        self.started = False
        self.stopped = False
        self.accept = True
        FakePipeline.instances.append(self)

    def start(self):
        self.started = True
        self.path.write_bytes(b"")

    def send(self, frame):
        if self.accept:
            self.frames.append(frame.startTime())
            with self.path.open("ab") as out:
                out.write(b"frame")
        return self.accept

    def stop(self):
        self.stopped = True

    def finish(self, failed=False):
        self.on_finished(failed)


class FakeFrame:
    def __init__(self, valid=True):
        self.valid = valid
        self.start = None

    def isValid(self):
        return self.valid

    def setStartTime(self, value):
        self.start = value

    def setEndTime(self, value):
        pass

    def startTime(self):
        return self.start


class FakeSink(QObject):
    videoFrameChanged = Signal(object)


class Clock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value


@pytest.fixture
def make(tmp_path):
    FakePipeline.instances = []

    def build(**kwargs):
        settings = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
        clock = kwargs.pop("clock", Clock())
        opened = []
        runtime = DvrRuntime(
            settings=settings,
            own_factory=kwargs.pop("own_factory", FakePipeline),
            clock=clock,
            now=lambda: datetime(2026, 11, 27, 12, 0, 0),
            default_folder=str(tmp_path / "Videos" / "FPV Uhyliant"),
            open_url=lambda url: opened.append(str(Path(url.toLocalFile()))) or True,
            disk=kwargs.pop("disk", lambda job: job()),  # the disk worker's jobs run at once here
            **kwargs,
        )
        runtime.opened = opened
        runtime.clock = clock
        runtime.settings_store = settings
        built.append(runtime)
        return runtime

    built = []
    yield build
    # A test may end with its recording still on: its one-second timer must not tick into the tests after it (its
    # disk look runs on the spot here, which another test's guard takes for a disk call on the screen's thread).
    for runtime in built:
        runtime._timer.stop()
        runtime._closed = True


def test_default_folder_is_used_until_changed(make, tmp_path):
    runtime = make()
    assert runtime.folder == str(tmp_path / "Videos" / "FPV Uhyliant")
    assert runtime.folderIsDefault


def test_folder_setting_is_persisted_and_accepts_file_urls(make, tmp_path):
    runtime = make()
    target = tmp_path / "Записи"
    assert runtime.setFolder("file://" + str(target))
    assert runtime.folder == str(target)
    assert not runtime.folderIsDefault
    assert runtime.settings_store.value(FOLDER_KEY) == str(target)
    assert make().folder == str(target), "a new runtime reads the saved folder"
    runtime.resetFolder()
    assert runtime.folderIsDefault
    assert make().folderIsDefault


def test_unusable_folder_is_rejected_with_a_safe_message(make, tmp_path):
    runtime = make()
    blocker = tmp_path / "file.txt"
    blocker.write_text("x")
    assert not runtime.setFolder(str(blocker))
    assert runtime.folderIsDefault
    assert runtime.status == dvr.problem_text("folder-unavailable")
    assert runtime.statusLevel == "error"


def test_cannot_start_without_video(make):
    runtime = make()
    assert not runtime.canStart
    assert not runtime.start()
    assert not runtime.recording
    assert runtime.status == dvr.problem_text("no-video")
    assert FakePipeline.instances == []


def test_record_frames_from_the_sink_and_save(make, tmp_path):
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    runtime.setCameraName("Квадрик")
    events = []
    runtime.recordingChanged.connect(lambda: events.append(runtime.recording))
    assert runtime.canStart
    assert runtime.start()
    assert runtime.recording and not runtime.canStart
    pipeline = FakePipeline.instances[0]
    assert pipeline.path == tmp_path / "Videos" / "FPV Uhyliant" / "FPV_Квадрик_2026-11-27_12-00-00.mp4"
    assert pipeline.started

    runtime.clock.value = 100.5
    sink.videoFrameChanged.emit(FakeFrame())
    runtime.clock.value = 100.54
    sink.videoFrameChanged.emit(FakeFrame())
    sink.videoFrameChanged.emit(FakeFrame(valid=False))
    assert pipeline.frames == [0, 40000], "timestamps start at zero with the first frame"

    runtime.clock.value = 165.0
    runtime._tick()
    assert runtime.elapsedText == "01:05"

    runtime.toggle()
    assert pipeline.stopped
    assert not runtime.recording
    assert not runtime.canStart, "a new recording waits until the file is finalized"
    pipeline.finish()
    assert runtime.canStart
    assert runtime.status == "Запис збережено: " + pipeline.path.name
    assert runtime.statusLevel == "info"
    assert runtime.lastFileName == pipeline.path.name
    assert events == [True, False]


def test_frames_are_ignored_when_not_recording(make):
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    sink.videoFrameChanged.emit(FakeFrame())
    assert FakePipeline.instances == []


def test_switching_sink_stops_frames_from_the_old_one(make):
    runtime = make()
    old, new = FakeSink(), FakeSink()
    runtime.setVideoSink(old)
    runtime.setVideoSink(new)
    runtime.setVideoAvailable(True)
    runtime.start()
    old.videoFrameChanged.emit(FakeFrame())
    new.videoFrameChanged.emit(FakeFrame())
    assert len(FakePipeline.instances[0].frames) == 1


def test_recording_without_frames_leaves_no_file(make):
    runtime = make()
    runtime.setVideoAvailable(True)
    runtime.start()
    pipeline = FakePipeline.instances[0]
    runtime.stop()
    pipeline.finish()
    assert not pipeline.path.exists()
    assert runtime.status == dvr.problem_text("no-video")
    assert runtime.lastFileName == ""


def test_dropped_frames_are_not_counted(make):
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    runtime.start()
    pipeline = FakePipeline.instances[0]
    pipeline.accept = False
    sink.videoFrameChanged.emit(FakeFrame())
    runtime.stop()
    pipeline.finish()
    assert runtime.status == dvr.problem_text("no-video")


def test_encoder_failure_mid_flight_keeps_what_was_written(make):
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    runtime.start()
    pipeline = FakePipeline.instances[0]
    sink.videoFrameChanged.emit(FakeFrame())
    runtime.stop()
    pipeline.finish(failed=True)
    assert runtime.statusLevel == "error"
    assert runtime.status == "Запис перервано. Збережено: " + pipeline.path.name


def test_encoder_that_stops_by_itself_does_not_leave_rec_stuck(make):
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    assert runtime.start()
    pipeline = FakePipeline.instances[0]
    sink.videoFrameChanged.emit(FakeFrame())
    pipeline.finish(failed=True)  # the recorder's own error: it finishes once, nobody asked it to stop
    assert not runtime.recording
    assert runtime.status == "Запис перервано. Збережено: " + pipeline.path.name
    runtime.stop()  # no effect, nothing to wait for
    assert runtime.canStart
    assert runtime.start()


def test_stop_of_an_encoder_that_already_finished_does_not_wait(make):
    runtime = make()
    runtime.setVideoAvailable(True)
    assert runtime.start()
    pipeline = FakePipeline.instances[0]
    pipeline.done = True  # finished, but its word was lost: no further call will come
    runtime.stop()
    assert not runtime.recording and runtime.canStart


def test_rec_says_its_trouble_until_a_record_goes_well(make):
    """The yellow REC on the flight bar (owner 2026-12-25)."""
    runtime = make()
    assert runtime.trouble == dvr.problem_text("no-video")
    runtime.start()  # pressed all the same: the reason goes with the video's coming
    runtime.setVideoAvailable(True)
    assert runtime.trouble == ""
    good = runtime._own_factory

    def broken(path, on_finished):
        raise RuntimeError("codec")

    runtime._own_factory = broken
    assert not runtime.start() and runtime.trouble == dvr.problem_text("recorder-failed")
    runtime._own_factory = good
    assert runtime.start() and runtime.trouble == ""
    runtime._set_status(dvr.moved_text("disk-full", "D:/запас"), "error")
    assert "запасній папці" in runtime.trouble, "it goes on, but not where the pilot chose"


def test_encoder_that_cannot_start_reports_failure(make):
    def broken(path, on_finished):
        raise RuntimeError("codec")

    runtime = make()
    runtime._own_factory = broken
    runtime.setVideoAvailable(True)
    assert not runtime.start()
    assert not runtime.recording
    assert runtime.status == dvr.problem_text("recorder-failed")


def test_low_space_blocks_start(make, monkeypatch):
    runtime = make()
    runtime.setVideoAvailable(True)
    monkeypatch.setattr(dvr, "free_bytes", lambda path: dvr.MIN_FREE_BYTES - 1)
    assert not runtime.start()
    assert runtime.status == dvr.problem_text("low-space")


def test_recording_stops_when_disk_fills(make, monkeypatch):
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    runtime.start()
    pipeline = FakePipeline.instances[0]
    sink.videoFrameChanged.emit(FakeFrame())
    monkeypatch.setattr(dvr, "free_bytes", lambda path: dvr.STOP_FREE_BYTES - 1)
    for _ in range(10):
        runtime._tick()
    assert not runtime.recording
    assert pipeline.stopped
    pipeline.finish()
    assert runtime.status == dvr.problem_text("disk-full")
    assert pipeline.path.exists()


def test_second_recording_gets_a_new_file(make):
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    for _ in range(2):
        runtime.start()
        sink.videoFrameChanged.emit(FakeFrame())
        runtime.stop()
        FakePipeline.instances[-1].finish()
    first, second = (p.path.name for p in FakePipeline.instances)
    assert first == "FPV_2026-11-27_12-00-00.mp4"
    assert second == "FPV_2026-11-27_12-00-00_2.mp4"


def test_folder_checks_run_in_the_disk_worker_not_on_the_screen_thread(make, tmp_path):
    # Audit 2.1.37 (A3): start / setFolder / openFolder wait for the disk worker; nothing touches the disk before.
    jobs = []
    runtime = make(disk=jobs.append)
    runtime.setVideoAvailable(True)
    target = tmp_path / "Нова"
    assert runtime.setFolder(str(target))
    assert not target.exists() and runtime.folderIsDefault, "not yet: the worker has not run"
    assert runtime.openFolder() and runtime.opened == []
    assert runtime.start() and not runtime.recording and not runtime.canStart
    assert not runtime.start(), "a second press while the folder is checked does nothing"
    assert not (tmp_path / "Videos").exists()
    while jobs:
        jobs.pop(0)()
    assert runtime.folder == str(target) and target.exists()
    assert runtime.recording and runtime.opened == [str(tmp_path / "Videos" / "FPV Uhyliant")]


def test_a_failed_folder_check_in_the_worker_frees_the_button(make, tmp_path):
    jobs = []
    runtime = make(disk=jobs.append)
    runtime.setVideoAvailable(True)
    blocker = tmp_path / "file.txt"
    blocker.write_text("x")
    runtime.setFolder(str(blocker))
    jobs.pop(0)()
    assert runtime.status == dvr.problem_text("folder-unavailable") and runtime.folderIsDefault
    runtime._folder = str(blocker)
    runtime._fallbacks = []  # no spare folder either
    assert runtime.start()
    jobs.pop(0)()
    assert not runtime.recording and runtime.canStart, "the button is free again"
    assert runtime.status == dvr.problem_text("folder-unavailable")


def test_a_start_is_dropped_when_the_video_left_while_the_folder_was_checked(make):
    jobs = []
    runtime = make(disk=jobs.append)
    runtime.setVideoAvailable(True)
    assert runtime.start()
    runtime.setVideoAvailable(False)
    jobs.pop(0)()
    assert not runtime.recording and FakePipeline.instances == []


def test_sound_is_placed_by_the_time_it_came_not_the_time_the_screen_got_it(make):
    # Audit 2.1.37 (A2): after a screen stall the queued pieces arrive together; each keeps its own moment.
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    sent = []
    FakePipeline.send_audio = lambda self, pcm, start_us: sent.append(start_us) or True
    try:
        base = runtime.clock.value
        runtime.clock.value = base + 2.0  # the screen was stuck for 2 s, then four pieces came at once
        for i in range(4):
            runtime.pushAudio(bytes(1920), base + 0.5 + 0.02 * i)
        # the first piece was heard at +0.5 s: its sound starts 20 ms before that, silence fills up to it
        starts = [s for s in sent if s > 0]
        assert starts and 450_000 <= starts[0] <= 500_000, sent
        assert runtime._audio_samples * 1_000_000 // 48000 < 700_000, "not squeezed to the delivery time"
    finally:
        del FakePipeline.send_audio


def test_open_folder_creates_and_opens_it(make, tmp_path):
    runtime = make()
    assert runtime.openFolder()
    assert runtime.opened == [str(tmp_path / "Videos" / "FPV Uhyliant")]


def test_shutdown_stops_an_active_recording(make):
    runtime = make()
    runtime.setVideoAvailable(True)
    runtime.start()
    runtime.shutdown(timeout_ms=50)
    assert FakePipeline.instances[0].stopped
    assert not runtime.recording


def test_active_recording_blocks_app_update(tmp_path):
    from backend import Station

    station = Station(QSettings(str(tmp_path / "station.ini"), QSettings.IniFormat))
    assert station.canInstallUpdate()[0]
    station.setRecordingActive(True)
    allowed, reason = station.canInstallUpdate()
    assert not allowed and "активний запис" in reason
    station.setRecordingActive(False)
    assert station.canInstallUpdate()[0]


def test_free_space_is_shown_for_a_missing_folder(make, monkeypatch):
    runtime = make()
    monkeypatch.setattr(dvr, "free_bytes", lambda path: 120 * 1024**3)
    assert runtime.freeSpaceText == "вільно 120 ГБ"
    assert not runtime.lowSpace
    monkeypatch.setattr(dvr, "free_bytes", lambda path: 3 * 1024**3)
    runtime._look_free()  # read again (the recording's ticks, a new folder, a start)
    assert runtime.lowSpace, "less than about half an hour of recording left"


def test_shutdown_wait_is_bounded_with_a_running_qt_app(make):
    # With a Qt application present shutdown really waits for the encoder; it must
    # still return on time when the encoder never reports that the file is finished.
    import time

    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])
    assert app is not None
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    started = time.monotonic()
    runtime.shutdown(timeout_ms=300)
    assert time.monotonic() - started < 3
    assert FakePipeline.instances[0].stopped
    assert not runtime.recording


def test_shutdown_returns_as_soon_as_the_file_is_finished(make):
    import time

    from PySide6.QtCore import QCoreApplication, QTimer

    app = QCoreApplication.instance() or QCoreApplication([])
    assert app is not None
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    pipeline = FakePipeline.instances[0]
    QTimer.singleShot(50, pipeline.finish)
    started = time.monotonic()
    runtime.shutdown(timeout_ms=5000)
    assert time.monotonic() - started < 2
    assert runtime.status == "Запис збережено: " + pipeline.path.name


def test_link_loss_leaves_a_gap_but_never_stops_the_recording(make):
    """The pilot's wish: record everything, the outage too; the file just has a gap."""
    runtime = make()
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    assert runtime.start()
    pipeline = FakePipeline.instances[0]
    sink.videoFrameChanged.emit(FakeFrame())
    runtime.clock.value += 1
    # Link lost: the player is re-opened again and again, video looks unavailable.
    runtime.setVideoAvailable(False)
    sink.videoFrameChanged.emit(FakeFrame(valid=False))
    runtime.clock.value += 20
    runtime._tick()
    assert runtime.recording and not pipeline.stopped
    runtime.setVideoAvailable(True)
    sink.videoFrameChanged.emit(FakeFrame())
    assert runtime.recording
    assert pipeline.frames == [0, 21_000_000], "the outage stays in the file as a gap in time"


def test_recording_options_are_kept_and_reach_the_encoder(make, tmp_path):
    runtime = make()
    assert runtime.options == {
        'format': 'mp4',
        'size': 'screen',
        'fps': 'source',
        'quality': 'high',
        'content': 'clean',
        'osd': '1',
        'overlays': '1',
        'second': '0',  # owner decision C: the USB camera's own file only when chosen
        'sound': '1',  # the camera's sound in the file (owner 2026-12-16): on unless turned off
    }
    assert runtime.setOption('fps', '30') and runtime.setOption('quality', 'low')
    assert not runtime.setOption('format', 'mkv') and not runtime.setOption('colour', 'red'), 'always MP4'
    runtime._settings.setValue('dvr/format', 'mkv')
    assert make().options['format'] == 'mp4', 'a stored «mkv» of an older version is MP4 now'
    assert make().options['fps'] == '30', 'the rest is kept in the settings'
    configured = []
    FakePipeline.configure = lambda self, options: configured.append(dict(options))
    try:
        runtime.setVideoAvailable(True)
        assert runtime.start()
        assert configured[0].pop('rate') == 30.0, 'pictures a second, told to the encoder'
        assert configured == [
            {
                'format': 'mp4',
                'size': 'screen',
                'fps': '30',
                'quality': 'low',
                'content': 'clean',
                'osd': '1',
                'overlays': '1',
                'second': '0',
                'sound': '1',
            }
        ]
        assert str(FakePipeline.instances[-1].path).endswith('.mp4')
        assert not runtime.setOption('size', '720'), 'not changed while recording'
    finally:
        del FakePipeline.configure


def test_recordings_in_the_folder_are_listed_played_and_deleted(make, tmp_path):
    runtime = make()
    folder = tmp_path / 'Videos' / 'FPV Uhyliant'
    folder.mkdir(parents=True)
    (folder / 'FPV_a.mp4').write_bytes(b'x' * 2_000_000)
    (folder / 'notes.txt').write_text('x')
    runtime.refreshRecordings()
    assert [(r['name'], r['size'], r['format'], r['day']) for r in runtime.recordings] == [
        ('FPV_a.mp4', '2.0 МБ', 'MP4', 'Сьогодні')
    ]
    path = runtime.recordings[0]['path']
    assert runtime.playRecording(path) and runtime.opened[-1] == path
    assert not runtime.playRecording(str(tmp_path / 'elsewhere.mp4')), 'only files of the recordings folder'
    assert runtime.deleteRecording(path) and runtime.recordings == []


def test_composed_recording_takes_the_flight_screen_pictures_not_the_raw_stream(make):
    from PySide6.QtGui import QImage

    runtime = make()
    assert not runtime.composed, 'clean video by default'
    assert runtime.setOption('content', 'screen') and runtime.composed and runtime.recordOsd and runtime.recordWindows
    assert runtime.recordAsSeen
    assert runtime.setOption('content', 'custom') and runtime.setOption('overlays', '0')
    assert runtime.recordOsd and not runtime.recordWindows and not runtime.recordAsSeen
    assert runtime.setOption('osd', '0') and not runtime.composed, 'custom with nothing chosen is the clean video'
    assert runtime.setOption('osd', '1') and runtime.composed and runtime.composeFps == 30
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    assert runtime.start()
    pipeline = FakePipeline.instances[-1]
    sink.videoFrameChanged.emit(FakeFrame())
    assert pipeline.frames == [], 'the raw stream is not recorded while composing'
    image = QImage(64, 36, QImage.Format.Format_ARGB32)
    image.fill(0xFF336699)
    runtime.clock.value += 0.1
    runtime.pushImage(image)
    assert len(pipeline.frames) == 1, 'the composed picture is recorded'


def test_a_minimised_window_leaves_no_hole_in_the_recording(make, monkeypatch):
    """Bench 2.1.52: 15 s minimised during REC = 15 s without one picture in the file, the sound went on."""
    from PySide6.QtGui import QImage

    # A text needs a GUI application: the mark is looked at in test_camera_only.
    monkeypatch.setattr('camera_only.draw_mark', lambda *a: None)
    monkeypatch.setattr('camera_only.MAKER', camera_only.Maker(submit=lambda job, gave_up: job()))  # at once, no thread

    class Camera(FakeFrame):
        def toImage(self):
            image = QImage(192, 108, QImage.Format.Format_RGB32)
            image.fill(0xFF00FF00)
            return image

    runtime = make()
    assert runtime.setOption('content', 'screen')
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    assert runtime.start()
    frames = FakePipeline.instances[-1].frames
    pictures, record = [], runtime._record_image
    monkeypatch.setattr(runtime, '_record_image', lambda image: (pictures.append(image), record(image)))
    screen = QImage(640, 400, QImage.Format.Format_ARGB32)  # another shape than the camera's
    screen.fill(0xFF336699)

    def second(shown):
        for _ in range(30):
            runtime.clock.value += 1 / 30
            if shown:
                runtime.pushImage(screen)
            sink.videoFrameChanged.emit(Camera())

    second(shown=True)
    assert len(frames) == 30, 'the screen is drawn: only its own pictures'
    runtime.setScreenHidden(True)
    for _ in range(15):
        before = len(frames)
        second(shown=False)
        assert 10 <= len(frames) - before <= 16, 'every second has its pictures'
    picture = pictures[-1]
    assert (picture.width(), picture.height()) == (640, 400), 'the size of the file never changes'
    assert picture.pixelColor(320, 200).green() > 200 and picture.pixelColor(320, 5).green() < 30, 'whole, black bars'
    runtime.setScreenHidden(False)
    count = len(frames)
    second(shown=True)
    assert len(frames) == count + 30, 'back: the screen again, nothing of the camera beside it'
    count = len(frames)
    for _ in range(4):  # not minimised, but the screen gives nothing
        second(shown=False)
    assert len(frames) - count >= 20


def test_without_sound_the_recording_gets_no_sound_and_a_change_counts_from_the_next_file(make, tmp_path):
    """Owner 2026-12-16: «галочки записувати звук чи ні». Off: not a sample of sound goes to the encoder (the real Qt
    recorder then writes no sound track: test_dvr_recording_qt)."""
    sent = []
    FakePipeline.send_audio = lambda self, pcm, start_us: sent.append((self, len(pcm))) or True
    try:
        runtime = make()
        sink = FakeSink()
        runtime.setVideoSink(sink)
        runtime.setVideoAvailable(True)
        assert runtime.setOption('sound', '0')
        assert make().options['sound'] == '0', 'kept'
        assert runtime.start()
        for _ in range(20):
            sink.videoFrameChanged.emit(FakeFrame())
            runtime.clock.value += 0.05
            runtime.pushAudio(bytes(1920), 0.0)
        assert sent == [], 'no sound and no silence: no sound track'
        assert not runtime.setOption('sound', '1'), 'not while recording: the next file'
        runtime.stop()
        FakePipeline.instances[-1].finish()
        assert runtime.setOption('sound', '1')
        assert runtime.start()
        for _ in range(20):
            sink.videoFrameChanged.emit(FakeFrame())
            runtime.clock.value += 0.05
            runtime.pushAudio(bytes(1920), 0.0)
        assert sent and all(pipeline is FakePipeline.instances[-1] for pipeline, _ in sent)
    finally:
        del FakePipeline.send_audio


def test_update_is_blocked_by_armed_broadcast_and_flight(tmp_path):
    """Audit 2.1: «Перезапустити й оновити» is refused on an armed drone, during a broadcast and in flight."""
    from backend import Station

    station = Station(QSettings(str(tmp_path / "station.ini"), QSettings.IniFormat))
    state = {"armed": False, "broadcast": False, "flight": False}
    station.addUpdateBlocker("автопілот озброєний", lambda: state["armed"])
    station.addUpdateBlocker("активна трансляція", lambda: state["broadcast"])
    station.addUpdateBlocker("триває політ", lambda: state["flight"])
    assert station.canInstallUpdate()[0]
    for key, text in (("armed", "озброєний"), ("broadcast", "трансляція"), ("flight", "політ")):
        state[key] = True
        allowed, reason = station.canInstallUpdate()
        assert not allowed and text in reason
        state[key] = False
    station.addUpdateBlocker("помилка", lambda: 1 / 0)
    assert not station.canInstallUpdate()[0], "in doubt the update waits"


# --- audit 2.1.48 (V5, V6, S17): a full or vanished disk, a file that does not grow, a power cut ----------------
def recording(make, tmp_path, **kwargs):
    runtime = make(**kwargs)
    sink = FakeSink()
    runtime.setVideoSink(sink)
    runtime.setVideoAvailable(True)
    return runtime, sink


def test_a_folder_that_is_gone_at_the_start_records_into_the_spare_one_and_says_so(make, tmp_path):
    runtime, sink = recording(make, tmp_path)
    blocker = tmp_path / "usb-disk-that-is-gone"
    blocker.write_text("x")
    runtime._folder = str(blocker)
    assert runtime.start() and runtime.recording
    spare = tmp_path / "Videos" / "FPV Uhyliant"
    assert FakePipeline.instances[0].path.parent == spare
    assert runtime.status == dvr.moved_text("folder-unavailable", spare) and runtime.statusLevel == "error"
    assert str(spare) in runtime.status and runtime.status.endswith(".")


def test_a_disk_that_fills_up_moves_the_recording_to_the_spare_folder(make, tmp_path, monkeypatch):
    runtime, sink = recording(make, tmp_path)
    chosen = tmp_path / "Мої записи"
    chosen.mkdir()
    runtime._folder = str(chosen)
    assert runtime.start()
    first = FakePipeline.instances[0]
    sink.videoFrameChanged.emit(FakeFrame())
    monkeypatch.setattr(
        dvr, "free_bytes", lambda path: dvr.STOP_FREE_BYTES - 1 if Path(path) == chosen else 50 * 1024**3
    )
    for _ in range(10):
        runtime._tick()
    assert runtime.recording, "REC goes on"
    second = FakePipeline.instances[1]
    assert second.started and second.path.parent == tmp_path / "Videos" / "FPV Uhyliant"
    assert first.stopped, "the first file is finished, not thrown away"
    assert runtime.status == dvr.moved_text("disk-full", second.path.parent)
    sink.videoFrameChanged.emit(FakeFrame())
    assert len(second.frames) == 1 and len(first.frames) == 1, "frames go to the new file"
    first.finish()
    assert runtime.recording and first.path.exists(), "the old file's end is not the recording's end"
    runtime.stop()
    second.finish()
    assert not runtime.recording and "Запис збережено" in runtime.status


def test_rec_is_not_shown_over_a_file_that_does_not_grow(make, tmp_path):
    """V6: the drive was pulled out or stopped answering; the encoder takes frames and nothing reaches the disk."""
    runtime, sink = recording(make, tmp_path)
    chosen = tmp_path / "usb"
    chosen.mkdir()
    runtime._folder = str(chosen)
    assert runtime.start()
    first = FakePipeline.instances[0]
    for _ in range(3):
        sink.videoFrameChanged.emit(FakeFrame())
    for _ in range(5):
        runtime._tick()
    assert runtime.recording and len(FakePipeline.instances) == 1, "it grows: nothing happens"
    first.send = lambda frame: True  # taken by the encoder, never written
    for second in range(40):
        runtime.clock.value += 1.0
        for _ in range(5):
            sink.videoFrameChanged.emit(FakeFrame())
        runtime._tick()
    assert len(FakePipeline.instances) == 2 and runtime.recording
    assert FakePipeline.instances[1].path.parent == tmp_path / "Videos" / "FPV Uhyliant"
    assert runtime.status == dvr.moved_text("not-growing", tmp_path / "Videos" / "FPV Uhyliant")


def test_a_quiet_picture_is_not_taken_for_a_dead_disk(make, tmp_path):
    runtime, sink = recording(make, tmp_path)
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    for _ in range(120):  # two minutes without a frame (the link is down): the file may stand still
        runtime.clock.value += 1.0
        runtime._tick()
    assert runtime.recording and len(FakePipeline.instances) == 1


def test_without_a_spare_folder_the_recording_stops_and_says_why(make, tmp_path):
    runtime, sink = recording(make, tmp_path)
    assert runtime.start()  # the default folder itself: there is no other
    first = FakePipeline.instances[0]
    sink.videoFrameChanged.emit(FakeFrame())
    first.send = lambda frame: True
    for _ in range(40):
        runtime.clock.value += 1.0
        for _ in range(5):
            sink.videoFrameChanged.emit(FakeFrame())
        runtime._tick()
    assert not runtime.recording and first.stopped
    first.finish()
    assert runtime.status == dvr.problem_text("not-growing")


def on_a_usb_disk(make, tmp_path, **kwargs):
    runtime, sink = recording(make, tmp_path, **kwargs)
    runtime._folder = str(tmp_path / "usb")
    return runtime, sink, tmp_path / "Videos" / "FPV Uhyliant"


@pytest.fixture
def disks(monkeypatch):
    """Disks by the folder's name: ``state["usb"] = "hangs"`` and every question of the system about a folder «usb»
    waits; "gone" = an error; "full" = no room. ``standing``: the threads that wait now. The screen's thread may ask none
    of them, whatever their state: checked at the end of every test."""
    import builtins
    import os
    import sys

    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])
    state, asked = {}, []
    this = SimpleNamespace(state=state, standing=0, most=0, app=app, asleep=False)
    lock = threading.Lock()
    here = os.path.dirname(os.path.abspath(dvr_runtime.__file__))

    def asks(real, answer=None):
        def ask(path=".", *args, **kwargs):
            try:
                parts = Path(os.fspath(path)).parts
            except TypeError:
                return real(path, *args, **kwargs)
            kind = next((state[part] for part in parts if part in state), None)
            if kind is None or this.asleep:
                return real(path, *args, **kwargs)
            if threading.current_thread() is threading.main_thread():
                frame, names = sys._getframe(1), []
                while frame is not None:
                    if os.path.dirname(os.path.abspath(frame.f_code.co_filename)) == here:
                        names.append(f"{os.path.basename(frame.f_code.co_filename)}:{frame.f_lineno}")
                    frame = frame.f_back
                if names and not names[0].startswith("test_"):
                    asked.append((real.__name__, names[0]))
                return real(path, *args, **kwargs)  # the test itself looks, or it is noted: no need to hang here
            if kind == "hangs":
                with lock:
                    this.standing += 1
                    this.most = max(this.most, this.standing)
                end = time.monotonic() + 30
                while next((state[part] for part in parts if part in state), None) == "hangs":
                    if time.monotonic() > end:
                        break
                    time.sleep(0.005)
                with lock:
                    this.standing -= 1
            elif kind == "gone":
                if answer is not None:
                    return answer
                raise OSError(5, "the disk is not there")
            return real(path, *args, **kwargs)

        return ask

    for name in ("stat", "lstat", "scandir", "listdir", "mkdir", "remove", "unlink", "open"):
        monkeypatch.setattr(os, name, asks(getattr(os, name)))
    for name in ("exists", "isfile", "isdir"):
        monkeypatch.setattr(os.path, name, asks(getattr(os.path, name), answer=False))
    usage = shutil.disk_usage

    def disk_usage(path):
        full = any(state.get(part) == "full" for part in Path(path).parts)
        return SimpleNamespace(total=10**12, used=10**12, free=0) if full else usage(path)

    monkeypatch.setattr(shutil, "disk_usage", asks(disk_usage))
    assert builtins.open is not os.open  # the recorder's own writing is not a question of these

    def until(true, seconds=5.0):
        end = time.monotonic() + seconds
        while not true() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        return true()

    def ticks(runtime, sink, seconds):
        for _ in range(seconds):
            runtime.clock.value += 1.0
            for _ in range(5):
                sink.videoFrameChanged.emit(FakeFrame())
            slow = time.monotonic()
            runtime._tick()
            assert time.monotonic() - slow < 1.0, "the screen's thread never waits for the disk"
            until(lambda: False, 0.02)

    this.until, this.ticks = until, ticks
    for module, name, value in (
        (dvr_runtime, "START_WAIT_MS", 1000),
        (dvr_runtime, "SPARE_NEXT_S", 0.15),
        (dvr_runtime, "SPARE_WAIT_S", 1.0),
        (dvr_runtime, "END_WAIT_S", 1.0),
    ):
        monkeypatch.setattr(module, name, value, raising=False)
    yield this
    for name in state:
        state[name] = "well"
    until(lambda: this.standing == 0)
    assert not asked, f"the screen's thread asks the disk: {asked[:5]}"


@pytest.fixture
def usb(disks):
    """One disk that answers nothing once ``hangs`` is set."""
    disks.hangs = SimpleNamespace(set=lambda: disks.state.update(usb="hangs"))
    disks.state["usb"] = "well"
    return disks


def test_a_disk_that_hangs_does_not_hold_back_the_way_to_the_spare_folder(make, tmp_path, usb):
    """Audit 2026-12-31, finding 15: the look at the spare folder waited behind the hanging one, for up to 180 s."""
    runtime, sink, spare = on_a_usb_disk(make, tmp_path, disk=None)
    runtime.start()
    assert usb.until(lambda: runtime.recording and runtime._free_looking is None)
    usb.hangs.set()
    runtime._look_free()
    usb.ticks(runtime, sink, 30)  # its size is asked behind the look that hangs
    assert usb.until(lambda: len(FakePipeline.instances) == 2), "moved while the old disk still hangs"
    assert runtime.recording and runtime.current_path().parent == spare
    assert runtime.status == dvr.moved_text("not-growing", spare)
    runtime._free_done(object(), 0)  # the old disk's late answer
    assert runtime.recording and len(FakePipeline.instances) == 2


@pytest.mark.parametrize("behind", ("the old file's end", "the list of records"))
def test_a_record_that_left_a_hanging_disk_goes_on_undisturbed(make, tmp_path, usb, behind):
    """Review of PR 1086: the old file's clean-up hung the new disk thread, and «no answer» was taken for a fault of the
    healthy disk: the record moved again or stopped."""
    runtime, sink, spare = on_a_usb_disk(make, tmp_path, disk=None)
    runtime.start()
    assert usb.until(lambda: runtime.recording and runtime._free_looking is None)
    usb.hangs.set()
    runtime._look_free()
    usb.ticks(runtime, sink, 30)
    assert usb.until(lambda: len(FakePipeline.instances) == 2)
    if behind == "the old file's end":
        FakePipeline.instances[0].finish(True)
    else:
        runtime.refreshRecordings()
    usb.ticks(runtime, sink, 40)
    assert not runtime._moving, "nothing is wrong with the new disk"
    seen = runtime._seen_size
    usb.ticks(runtime, sink, 20)
    assert runtime.recording and len(FakePipeline.instances) == 2
    assert runtime.current_path().parent == spare and runtime.status == dvr.moved_text("not-growing", spare)
    assert runtime._seen_size > seen > 0, "the new file is watched meanwhile"


@pytest.mark.parametrize("before", (False, True), ids=("hangs now", "its thread stood already"))
def test_rec_pressed_while_the_chosen_disk_hangs_records_into_the_spare_folder(
    make, tmp_path, usb, monkeypatch, before
):
    """Review of PR 1086: REC waited for the disk's answer up to 180 s."""
    monkeypatch.setattr(dvr_runtime, "START_WAIT_MS", 100, raising=False)
    runtime, sink, spare = on_a_usb_disk(make, tmp_path, disk=None)
    usb.hangs.set()
    if before:
        runtime.refreshRecordings()
    runtime.start()
    assert not runtime.canStart and not runtime.start(), "one check at a time"
    assert usb.until(lambda: runtime.recording)
    assert runtime.current_path().parent == spare
    assert runtime.status == dvr.moved_text("folder-unavailable", spare) and runtime.trouble
    usb.ticks(runtime, sink, 40)
    assert runtime.recording and len(FakePipeline.instances) == 1 and runtime._seen_size > 0


def test_rec_with_no_disk_that_answers_says_so_and_can_be_pressed_again(make, tmp_path, usb, monkeypatch):
    monkeypatch.setattr(dvr_runtime, "START_WAIT_MS", 100, raising=False)
    runtime, sink, _ = on_a_usb_disk(make, tmp_path, disk=None)
    runtime._fallbacks = [str(tmp_path / "usb" / "spare")]
    usb.hangs.set()
    runtime.start()
    assert usb.until(lambda: runtime.status != "")
    assert runtime.status == dvr.problem_text("folder-unavailable") and runtime.canStart and not runtime.recording


def test_a_way_to_a_spare_folder_that_never_answers_ends(make, tmp_path, usb):
    runtime, sink, _ = on_a_usb_disk(make, tmp_path, disk=None)
    runtime._fallbacks = [str(tmp_path / "usb" / "spare")]
    runtime.start()
    assert usb.until(lambda: runtime.recording and runtime._free_looking is None)
    usb.hangs.set()
    usb.ticks(runtime, sink, 70)
    assert not runtime.recording and FakePipeline.instances[0].stopped


class DiskPipeline(FakePipeline):
    """A recorder whose disk takes the pictures only while it is well; like the real ones it knows how many it gave."""

    disks = None

    def __init__(self, path, on_finished):
        super().__init__(path, on_finished)
        self.packets = 0
        self.over = False

    def bad(self):
        return any(self.disks.state.get(part) in ("hangs", "gone") for part in self.path.parts)

    def send(self, frame):
        self.packets += 1
        return True if self.bad() else super().send(frame)

    @classmethod
    def finish_all(cls):
        for pipeline in cls.instances:
            if pipeline.stopped and not pipeline.over:
                pipeline.over = True
                pipeline.finish()


def on_three_disks(make, tmp_path, disks):
    """The chosen folder «usb», the spare ones «second» and «third»."""
    DiskPipeline.disks = disks
    disks.state.update(usb="well", second="well", third="well")
    runtime, sink = recording(make, tmp_path, disk=None)
    runtime._own_factory = DiskPipeline
    runtime._folder = str(tmp_path / "usb")
    runtime._fallbacks = [str(tmp_path / "second"), str(tmp_path / "third")]
    return runtime, sink


def rec_off(runtime, disks):
    began = time.monotonic()
    runtime.stop()
    DiskPipeline.finish_all()
    assert time.monotonic() - began < 1
    assert disks.until(lambda: runtime.canStart), "REC can be pressed again soon"


class NoPreviews(QObject):
    done = Signal(str, str, float)

    def ask(self, items):
        pass


def videos_window(runtime, tmp_path, monkeypatch):
    import video_library

    monkeypatch.setattr(video_library, "FOLDER_S", 1.0, raising=False)
    (tmp_path / "box").mkdir(exist_ok=True)
    box = SimpleNamespace(folder=str(tmp_path / "box"))
    return video_library.VideoLibrary(runtime, box, cache=tmp_path / "cache", previewer=NoPreviews())


def test_the_recordings_do_not_wait_for_the_list_of_flights(make, tmp_path, disks, monkeypatch):
    """Review of PR 1074: thousands of flights, or their disk that hangs, held «Відео» for 5 s."""
    import video_library

    runtime, _ = on_three_disks(make, tmp_path, disks)
    (tmp_path / "usb").mkdir(exist_ok=True)
    (tmp_path / "usb" / "FPV_K_2026-12-16_10-46-00.mp4").write_bytes(b"v")
    library = videos_window(runtime, tmp_path, monkeypatch)
    monkeypatch.setattr(video_library, "FOLDER_S", 20.0)
    read = threading.Event()
    span = {"path": "flight", "start": datetime(2000, 1, 1), "end": datetime(2100, 1, 1), "breaks": 2, "camera": "К"}
    monkeypatch.setattr(video_library, "flight_spans", lambda box: read.wait(20) and [span])
    try:
        library.reload()
        assert disks.until(lambda: library.items) and library.items[0]["flight"] == ""
    finally:
        read.set()
    assert disks.until(lambda: library.items[0]["flight"] == "flight") and library.items[0]["breaks"] == 2
    read.clear()
    seen = []
    library.changed.connect(lambda: seen.append(library.items[0]["flight"]))
    try:
        library.reload()
        assert disks.until(lambda: seen) and seen == ["flight"], "what is known of them stays meanwhile"
    finally:
        read.set()


def test_a_flight_read_while_it_ran_names_no_recording_of_the_next_one(make, tmp_path, disks, monkeypatch):
    """Second check of PR 1074: without its summary it ends «3 hours later», over the flights after it."""
    import video_library

    runtime, _ = on_three_disks(make, tmp_path, disks)
    (tmp_path / "usb").mkdir(exist_ok=True)
    (tmp_path / "usb" / "FPV_K_2026-12-16_10-46-00.mp4").write_bytes(b"v")
    library = videos_window(runtime, tmp_path, monkeypatch)
    monkeypatch.setattr(video_library, "FOLDER_S", 20.0)
    read, wide = threading.Event(), {"start": datetime(2000, 1, 1), "end": datetime(2100, 1, 1), "camera": "К"}
    read.set()
    spans = [{"path": "ran", "breaks": -1, **wide}]
    monkeypatch.setattr(video_library, "flight_spans", lambda box: read.wait(20) and list(spans))
    library.reload()
    assert disks.until(lambda: library.items and library.items[0]["flight"] == "ran"), "read anew: it is used"
    spans[:] = [{"path": "the next", "breaks": 0, **wide}]
    read.clear()
    seen = []
    library.changed.connect(lambda: seen.append(library.items[0]["flight"]))
    try:
        library.reload()
        assert disks.until(lambda: seen) and seen == [""]
    finally:
        read.set()
    assert disks.until(lambda: library.items[0]["flight"] == "the next")


@pytest.mark.parametrize("when", ("before REC", "in flight"))
@pytest.mark.parametrize("second", ("well", "hangs"))
@pytest.mark.parametrize("chosen", ("well", "hangs", "gone", "full"))
def test_whatever_the_disks_do_the_record_goes_on(make, tmp_path, disks, monkeypatch, chosen, second, when):
    """Second review of PR 1086: the states of the disks against everything the pilot does with records."""
    runtime, sink = on_three_disks(make, tmp_path, disks)
    good = tmp_path / ("usb" if chosen == "well" else "second" if second == "well" else "third")
    hanging = [chosen, second].count("hangs")

    def turn():
        disks.state.update(usb=chosen, second=second)

    # REC on
    if when == "before REC":
        turn()
        assert runtime.start()
        assert disks.until(lambda: runtime.recording), "a folder that is well is found"
    else:
        assert runtime.start()
        assert disks.until(lambda: runtime.recording)
        disks.ticks(runtime, sink, 8)
        turn()
        disks.ticks(runtime, sink, 45)
    assert disks.until(lambda: runtime.recording and runtime.current_path().parent == good)
    disks.ticks(runtime, sink, 30)
    assert runtime.recording and runtime.current_path().parent == good, "nothing is wrong with this one"
    assert runtime._seen_size > 0, "it is watched"
    if chosen == "well":
        assert runtime.status == "" and runtime.trouble == ""
    else:
        assert str(good) in runtime.status and runtime.trouble == runtime.status, "the pilot is told"
        if when == "in flight":  # what camera_thermal asks for camera 2's file
            assert runtime.left_behind(FakePipeline.instances[0].path) == (chosen != "full")
            assert not runtime.left_behind(runtime.current_path())

    # REC off, and several records one after another
    began, now = FakePipeline.instances[0].path, runtime.current_path()
    rec_off(runtime, disks)
    said, level = "Запис збережено: " + now.name, "info"
    if when == "in flight" and chosen == "full":
        said = f"Запис збережено частинами (2): {began.name} у папці {began.parent}; {now.name} у папці {good}"
    elif when == "in flight" and chosen != "well":
        said += f" у папці {good}. Ще частина запису на диску, який не відповідає: {began.parent}."
        level = "error"
    assert (runtime.status, runtime.statusLevel) == (said, level), "where the pictures are"
    for _ in range(7):
        assert runtime.start() and disks.until(lambda: runtime.recording)
        assert runtime.current_path().parent == good
        disks.ticks(runtime, sink, 2)
        now = runtime.current_path()
        rec_off(runtime, disks)
        assert (runtime.status, runtime.statusLevel) == ("Запис збережено: " + now.name, "info")

    # «Відео», opened again and again
    library = videos_window(runtime, tmp_path, monkeypatch)
    for _ in range(4):
        library.reload()
    expected = {str(p.path) for p in FakePipeline.instances if p.path.parent == good}
    assert disks.until(lambda: expected <= {item["path"] for item in library.items})
    assert (str(tmp_path / "usb") in library.disk["text"]) == (chosen == "hangs"), "the one that is silent is named"

    # another folder
    assert runtime.setFolder(str(tmp_path / "fourth"))
    assert disks.until(lambda: runtime.folder == str(tmp_path / "fourth"))
    assert runtime.start() and disks.until(lambda: runtime.recording)
    assert runtime.current_path().parent == tmp_path / "fourth" and runtime.status == ""
    disks.ticks(runtime, sink, 2)
    rec_off(runtime, disks)
    assert disks.most <= 2 * hanging, "one thread and one for the lists on each disk that hangs, no more"

    # the disk is back
    disks.state.update(usb="well", second="well")
    assert disks.until(lambda: disks.standing == 0)
    disks.until(lambda: False, 0.1)  # its late answers arrive
    runtime._folder = str(tmp_path / "usb")
    library.reload()
    assert runtime.start() and disks.until(lambda: runtime.recording)
    assert runtime.current_path().parent == tmp_path / "usb"
    disks.ticks(runtime, sink, 2)
    rec_off(runtime, disks)
    written = [p for p in FakePipeline.instances if p.frames]
    assert written and all(p.path.exists() and p.path.stat().st_size for p in written), "no picture is lost"
    shown = {str(p.path) for p in written if p.path.parent.name != "fourth" or p.path in runtime.moved_recordings()}
    assert disks.until(lambda: shown <= {item["path"] for item in library.items})
    assert "не відповідає" not in library.disk["text"]


@pytest.mark.parametrize("pressed", (True, False), ids=("REC pressed", "by itself"))
def test_rec_goes_off_while_every_disk_hangs(make, tmp_path, disks, pressed):
    """The file's size was asked on the screen's thread, and a file that did not answer was «empty»."""
    runtime, sink = on_three_disks(make, tmp_path, disks)
    assert runtime.start() and disks.until(lambda: runtime.recording)
    disks.ticks(runtime, sink, 6)
    disks.state.update(usb="hangs", second="hangs", third="hangs")
    if not pressed:
        disks.ticks(runtime, sink, 60)
        assert not runtime.recording
    rec_off(runtime, disks)
    assert runtime.status == dvr.problem_text("disk-silent") == runtime.trouble
    path = FakePipeline.instances[0].path
    assert str(path) in runtime._unjoined() or path.exists()
    for name in ("usb", "second", "third"):
        disks.state[name] = "well"
    assert disks.until(lambda: disks.standing == 0)
    disks.until(lambda: False, 0.1)
    assert path.stat().st_size


@pytest.mark.parametrize("which", ("the last file", "the file before the move"))
def test_a_file_whose_disk_gives_an_error_once_is_not_removed(make, tmp_path, monkeypatch, which):
    runtime, sink = recording(make, tmp_path)
    runtime._folder = str(tmp_path / "usb")
    assert runtime.start()
    for _ in range(50):
        sink.videoFrameChanged.emit(FakeFrame())
    first = FakePipeline.instances[0]
    if which != "the last file":
        runtime._move("disk-full")
        sink.videoFrameChanged.emit(FakeFrame())
    real, failed = Path.stat, []

    def stat(self, **kwargs):
        if self == first.path and not failed:
            failed.append(1)
            raise OSError(1117, "the device gave an input/output error")
        return real(self, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    if which == "the last file":
        runtime.stop()
    first.finish()
    assert failed
    monkeypatch.undo()
    assert first.path.stat().st_size == 50 * len(b"frame")
    if which == "the last file":
        assert runtime.status == dvr.problem_text("disk-silent") and runtime.canStart


def test_an_empty_file_stays_when_the_recorder_gave_pictures_to_it(make, tmp_path, disks):
    """A disk may say «0» before what it was given is there."""
    runtime, sink = on_three_disks(make, tmp_path, disks)
    assert runtime.start() and disks.until(lambda: runtime.recording)
    pipeline = FakePipeline.instances[0]
    pipeline.packets = 3
    rec_off(runtime, disks)
    assert pipeline.path.exists()


def test_another_folder_can_be_chosen_while_the_old_disk_hangs(make, tmp_path, disks):
    """It waited behind the old disk's question for up to 180 s without a word, and REC blamed the new folder."""
    runtime, sink = on_three_disks(make, tmp_path, disks)
    disks.state["usb"] = "hangs"
    runtime._look_free()
    runtime.refreshRecordings()
    runtime.openFolder()
    disks.until(lambda: False, 0.05)
    runtime.setFolder(str(tmp_path / "third"))
    assert disks.until(lambda: runtime.folder == str(tmp_path / "third"), 0.9), "at once"
    assert runtime.statusLevel == "info"
    assert runtime.start() and disks.until(lambda: runtime.recording, 0.9)
    assert runtime.current_path().parent == tmp_path / "third" and runtime.status == ""


@pytest.mark.parametrize("then", ("nothing", "another folder", "the usual one"))
def test_a_choice_of_a_folder_that_hangs_is_refused_and_never_comes_late(make, tmp_path, disks, then):
    runtime, sink = on_three_disks(make, tmp_path, disks)
    disks.state["second"] = "hangs"
    runtime.setFolder(str(tmp_path / "second"))
    expected = str(tmp_path / "usb")
    if then == "another folder":
        expected = str(tmp_path / "third")
        runtime.setFolder(expected)
    elif then == "the usual one":
        runtime.resetFolder()
        expected = runtime._default_folder
    else:
        assert disks.until(lambda: runtime.status == dvr.problem_text("folder-unavailable")), "told soon"
    disks.until(lambda: False, 0.1)
    disks.state["second"] = "well"
    disks.until(lambda: disks.standing == 0)
    disks.until(lambda: False, 0.1)
    assert runtime.folder == expected


def test_a_video_on_a_disk_that_hangs_is_not_opened_or_deleted_by_the_screens_thread(
    make, tmp_path, disks, monkeypatch
):
    import folder_asks

    monkeypatch.setattr(folder_asks, "ASK_S", 1.0)
    runtime, sink = on_three_disks(make, tmp_path, disks)
    (tmp_path / "usb").mkdir()
    video = tmp_path / "usb" / "a.mp4"
    video.write_bytes(b"v")
    assert runtime.playRecording(str(video)) and disks.until(lambda: runtime.opened == [str(video)])
    disks.state["usb"] = "hangs"
    runtime.playRecording(str(video))
    runtime.deleteRecording(str(video))
    assert disks.until(lambda: runtime.status == dvr.SILENT_DISK_TEXT)
    assert len(runtime.opened) == 1
    lanes = runtime.asks._lanes.values()
    assert disks.until(lambda: all(lane.silent for lane in lanes if lane.running)), "both were given up"
    disks.state["usb"] = "well"
    assert disks.until(lambda: disks.standing == 0)
    disks.until(lambda: False, 0.1)
    assert video.exists(), "not deleted behind the pilot's back after «does not answer»"


def test_a_delete_that_takes_long_does_not_move_the_recording(make, tmp_path, disks, monkeypatch):
    """Third review of PR 1086: the size of the recording's file waited behind the recycle bin."""
    runtime, sink = on_three_disks(make, tmp_path, disks)
    (tmp_path / "usb").mkdir()
    old = tmp_path / "usb" / "old.mp4"
    old.write_bytes(b"v")
    assert runtime.start() and disks.until(lambda: runtime.recording)
    disks.ticks(runtime, sink, 6)
    over = threading.Event()
    monkeypatch.setattr(dvr_runtime, "_to_bin", lambda *_: over.wait(20))
    runtime.deleteRecording(str(old))
    disks.ticks(runtime, sink, 35)
    over.set()
    assert runtime.current_path().parent == tmp_path / "usb" and len(FakePipeline.instances) == 1


def test_a_record_whose_last_file_hangs_names_the_one_before_it(make, tmp_path, disks):
    runtime, sink = on_three_disks(make, tmp_path, disks)
    assert runtime.start() and disks.until(lambda: runtime.recording)
    disks.ticks(runtime, sink, 8)
    disks.state["usb"] = "full"
    disks.ticks(runtime, sink, 12)
    assert runtime.current_path().parent == tmp_path / "second"
    disks.state["second"] = "hangs"
    rec_off(runtime, disks)
    name = FakePipeline.instances[0].path.name
    assert runtime.status == (
        f"Запис збережено: {name} у папці {tmp_path / 'usb'}. "
        f"Ще частина запису на диску, який не відповідає: {tmp_path / 'second'}."
    )
    assert runtime.statusLevel == "error"


@pytest.mark.parametrize("too_late", (True, False))
def test_a_bin_that_refuses_after_the_pilot_was_told_deletes_nothing_for_good(tmp_path, monkeypatch, too_late):
    from PySide6.QtCore import QFile

    given_up = threading.Event()

    def no_bin(_path):
        if too_late:
            given_up.set()  # the limit passes while the bin thinks
        return False

    monkeypatch.setattr(QFile, "moveToTrash", no_bin)
    video = tmp_path / "flight.mp4"
    video.write_bytes(b"video")
    assert dvr_runtime._to_bin(video, given_up) is not too_late
    assert video.exists() is too_late


def test_the_start_finds_cut_records_on_the_disks_that_answer(make, tmp_path, disks, monkeypatch):
    """One list over all the folders stood at the first one that hung."""
    # On a busy PC a thread of Windows' background priority starts only after 5-6 s, longer than `until` waits.
    monkeypatch.setattr(dvr_join, "Background", contextlib.nullcontext)
    seen = []

    def joiner(path, cancel):
        seen.append(Path(path))
        return dvr_join.Result("whole")

    runtime, sink = on_three_disks(make, tmp_path, disks)
    runtime._joiner = joiner
    parts = tmp_path / "third" / ("FPV_2026-11-26_09-00-00" + dvr_join.PARTS_SUFFIX)
    parts.mkdir(parents=True)
    known = tmp_path / "usb" / "FPV_2026-11-26_08-00-00.mp4"
    runtime._settings.setValue(dvr_runtime.UNJOINED_KEY, [str(known)])
    disks.state["usb"] = "hangs"
    runtime.joinLeftovers()
    assert disks.until(lambda: seen == [parts])
    assert disks.until(
        lambda: runtime._unjoined() == [str(known)]
    ), "not forgotten: its disk has not said that it is gone"


@pytest.mark.parametrize("away", ("no folder", "an error"))
def test_a_cut_record_on_a_disk_that_is_not_there_waits_for_it(make, tmp_path, disks, monkeypatch, away):
    """Audit 2026-12-31: a stick that was out at the start took its unfinished record out of the list for good."""
    monkeypatch.setattr(dvr_join, "Background", contextlib.nullcontext)
    monkeypatch.setattr(dvr_runtime, "AWAY_LOOK_S", 0.05)
    seen = []

    def joiner(path, cancel):
        seen.append(Path(path))
        return dvr_join.Result("whole")

    runtime, sink = on_three_disks(make, tmp_path, disks)
    runtime._joiner = joiner
    runtime._folder = str(tmp_path / "second")
    runtime._fallbacks = []
    stick = tmp_path / "usb"
    parts = stick / ("FPV_2026-11-26_09-00-00" + dvr_join.PARTS_SUFFIX)
    runtime._settings.setValue(dvr_runtime.UNJOINED_KEY, [str(parts)])
    if away == "an error":
        parts.mkdir(parents=True)
        disks.state["usb"] = "gone"
    runtime.joinLeftovers()
    disks.until(lambda: False, 0.3)
    assert runtime._unjoined() == [str(parts)] and not seen
    assert runtime.start() and disks.until(lambda: runtime.recording)
    disks.state["usb"] = "well"
    parts.mkdir(parents=True, exist_ok=True)
    disks.until(lambda: False, 0.3)
    assert not seen, "nothing is mended while a record runs"
    disks.ticks(runtime, sink, 2)
    rec_off(runtime, disks)
    assert disks.until(lambda: seen == [parts] and str(parts) not in runtime._unjoined()), "found by itself"
    assert disks.until(lambda: not runtime._away_timer.isActive())


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    """A real record of the own recorder that a power cut ended in the middle of its third half a second."""
    from PySide6.QtCore import QCoreApplication

    import test_dvr_own as own

    app = QCoreApplication.instance() or QCoreApplication([])  # without one no timer starts
    data, fragments = own.on_its_own_thread(lambda: own.unfinished_record(tmp_path_factory.mktemp("cut")))
    yield data[: fragments[2][0]]
    del app


def really_joining(make, **kwargs):
    kwargs.setdefault("join_worker", lambda job: job())
    return make(joiner=dvr_join.join, **kwargs)


def test_a_stick_pulled_out_in_flight_has_its_record_mended_when_it_is_back(make, tmp_path, cut):
    """Review of PR 1095: the record went on in the spare folder, REC off «mended» a path that was not there, and the
    cut file was forgotten for good."""

    class Cut(FakePipeline):
        whole, packets = False, 5

        def start(self):
            self.path.write_bytes(cut)

        def send(self, frame):
            return True

    runtime, sink, spare = on_a_usb_disk(
        make, tmp_path, joiner=dvr_join.join, join_worker=lambda job: job(), own_factory=Cut
    )
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    first = runtime.current_path()
    (tmp_path / "usb").rename(tmp_path / "pocket")
    runtime._move("not-growing")
    sink.videoFrameChanged.emit(FakeFrame())
    FakePipeline.instances[0].finish(failed=True)
    second = FakePipeline.instances[1]
    second.whole = True
    runtime.stop()
    second.finish()
    assert runtime._unjoined() == [str(first)] and runtime._away_timer.isActive()
    (tmp_path / "pocket").rename(tmp_path / "usb")
    runtime.resetFolder()
    after = really_joining(make)  # the next start, and the chosen folder is another one
    after.joinLeftovers()
    assert dvr_join.join(first).status == "whole" and first.stat().st_size > 1000 and after._unjoined() == []


@pytest.mark.parametrize("kind", ("a cut file", "parts"))
def test_a_stick_pulled_out_before_its_record_is_mended_is_waited_for(make, tmp_path, cut, kind, volumes):
    """Review of PR 1095: «nothing to do» was said of a path that was not there."""
    stick, jobs = tmp_path / "usb", []
    stick.mkdir()
    volumes[stick] = "1"
    if kind == "parts":
        record = left_in_parts(stick)
        for part in record.glob("0*.mp4"):
            shutil.copy(clip_of(tmp_path), part)
        made = record.with_suffix(".mp4")
    else:
        record = made = stick / "FPV_2026-11-26_09-00-00.mp4"
        record.write_bytes(cut)
    runtime = really_joining(make, join_worker=jobs.append)
    runtime._settings.setValue(dvr_runtime.UNJOINED_KEY, [str(record)])
    runtime.joinLeftovers()
    stick.rename(tmp_path / "pocket")
    del volumes[stick]
    jobs.pop()()
    assert runtime._unjoined() == [str(record)] and runtime._away_timer.isActive() and runtime.status == ""
    runtime._look_away()
    assert runtime._unjoined() == [str(record)] and runtime._away_timer.isActive() and not jobs
    (tmp_path / "pocket").rename(stick)
    volumes[stick] = "1"
    runtime._look_away()  # a minute later
    jobs.pop()()
    assert runtime._unjoined() == [] and not runtime._away_timer.isActive()
    assert dvr_join.join(made).status == "whole"


def test_a_record_deleted_before_it_is_mended_is_not_waited_for(make, tmp_path, cut):
    record, jobs = videos(tmp_path) / "FPV_2026-11-26_09-00-00.mp4", []
    record.parent.mkdir(parents=True)
    record.write_bytes(cut)
    runtime = really_joining(make, join_worker=jobs.append)
    runtime.joinLeftovers()
    record.unlink()
    jobs.pop()()
    assert runtime._unjoined() == [] and not runtime._away_timer.isActive()


@pytest.fixture
def volumes(monkeypatch):
    """{root folder: the number of the stick there}; the later fits first."""
    there = {}

    def serial(folder):
        return next((number for root, number in reversed(there.items()) if str(folder).startswith(str(root))), "")

    monkeypatch.setattr(dvr_runtime.disk_kind, "serial", serial)
    monkeypatch.setattr(dvr_runtime.disk_kind, "own_letters", lambda: [str(root) for root in there])
    return there


def waiting_on_a_stick(make, tmp_path, cut, volumes):
    """A cut record on the stick number 1, known to the station, which is closed then."""
    stick = tmp_path / "usb"
    record = stick / "FPV" / "FPV_2026-11-26_09-00-00.mp4"
    record.parent.mkdir(parents=True)
    record.write_bytes(cut)
    volumes[stick] = "1"
    before = really_joining(make, join_worker=lambda job: None)
    before._settings.setValue(dvr_runtime.UNJOINED_KEY, [str(record)])
    before._settings.setValue(dvr_runtime.MOVED_KEY, [str(record)])
    before.joinLeftovers()
    return stick, record


def test_another_stick_under_the_same_letter_does_not_forget_the_record(make, tmp_path, cut, volumes):
    """Review of PR 1095: the letter was the same, the file was not there, so it was «no more»."""
    stick, record = waiting_on_a_stick(make, tmp_path, cut, volumes)
    stick.rename(tmp_path / "pocket")
    record.parent.mkdir(parents=True)  # another stick with a folder of the same name
    volumes[stick] = "2"
    runtime = really_joining(make)
    runtime.joinLeftovers()
    assert runtime._unjoined() == [str(record)] and runtime._away_timer.isActive() and runtime.status == ""
    runtime._join_done(record, dvr_join.Result("away"))  # its number stays, whatever is under the letter now
    assert runtime._volumes() == {str(record): "1"}
    shutil.rmtree(stick)
    (tmp_path / "pocket").rename(stick)
    volumes[stick] = "1"
    runtime._look_away()
    assert dvr_join.join(record).status == "whole" and runtime._unjoined() == []


def test_the_same_stick_under_another_letter_has_its_record_mended(make, tmp_path, cut, volumes):
    stick, record = waiting_on_a_stick(make, tmp_path, cut, volumes)
    other = tmp_path / "F"
    now = Path(str(other) + str(record)[len(record.drive) :])
    now.parent.parent.parent.mkdir(parents=True)
    stick.rename(now.parent.parent)
    del volumes[stick]
    volumes[other] = "1"
    runtime = really_joining(make)
    runtime.joinLeftovers()
    assert dvr_join.join(now).status == "whole" and runtime._unjoined() == []
    assert runtime.moved_recordings() == [str(now)], "«Відео» shows it where it is now"


@pytest.mark.parametrize("serial", ["1", ""])
def test_a_folder_that_is_gone_from_its_disk_is_said_once_and_not_asked_each_minute(
    make, tmp_path, cut, volumes, serial
):
    stick, record = waiting_on_a_stick(make, tmp_path, cut, volumes)
    shutil.rmtree(record.parent)
    volumes[stick] = serial
    runtime = really_joining(make)
    runtime.joinLeftovers()
    if serial:
        assert runtime._unjoined() == [] and not runtime._away_timer.isActive()
        assert str(record.parent) in runtime.status and runtime.statusLevel == "info"
    else:  # the disk says nothing
        assert runtime._unjoined() == [str(record)] and runtime._away_timer.isActive() and runtime.status == ""


def test_a_record_of_an_older_version_has_no_number_and_waits_as_before(make, tmp_path, cut, volumes):
    stick, record = waiting_on_a_stick(make, tmp_path, cut, volumes)
    runtime = really_joining(make)
    runtime._settings.remove(dvr_runtime.VOLUMES_KEY)
    shutil.rmtree(stick)
    runtime.joinLeftovers()
    assert runtime._unjoined() == [str(record)] and runtime._away_timer.isActive()


def clip_of(tmp_path):
    from test_video_library import clip

    path = tmp_path / "clip.mp4"
    return path if path.exists() else clip(path)


def test_a_found_record_is_kept_in_the_list_and_a_deleted_one_leaves_it(make, tmp_path, monkeypatch):
    """Camera 2's file is found only by its folder; the next start may have another one."""
    parts = left_in_parts(videos(tmp_path))
    runtime, _ = joining(make, tmp_path)
    runtime.join.answer = "failed"
    runtime.joinLeftovers()
    assert runtime._unjoined() == [str(parts)]
    monkeypatch.setattr(dvr_runtime, "_to_bin", lambda path, given_up: False)
    runtime.deleteRecording(str(parts))
    assert runtime._unjoined() == [str(parts)]
    monkeypatch.setattr(dvr_runtime, "_to_bin", lambda path, given_up: True)
    runtime._with_file = lambda path, work, done, **kwargs: done(work())
    runtime.deleteRecording(str(parts))
    assert runtime._unjoined() == []


GB = 1024**3


def on_a_pc(make, tmp_path, monkeypatch, room, **kwargs):
    """The chosen folder and the usual spare one on «C», the PC's other disks by their letters; ``room``: {letter: free}."""
    for letter in room:
        (tmp_path / letter).mkdir()
    others = [str(tmp_path / letter / "FPV Uhyliant") for letter in room if letter != "C"]
    asked = []

    def other_disks(folders):
        asked.append(list(folders))
        return others

    runtime, sink = recording(make, tmp_path, other_disks=other_disks, **kwargs)
    runtime._folder = str(tmp_path / "C" / "chosen")
    runtime._fallbacks = [str(tmp_path / "C" / "spare")]
    monkeypatch.setattr(dvr, "free_bytes", lambda p: next(f for letter, f in room.items() if letter in Path(p).parts))
    runtime.asked = asked
    return runtime, sink


def test_all_usual_places_on_one_full_disk_leave_the_other_disks(make, tmp_path, monkeypatch):
    """Audit 2026-12-31, finding 15: the chosen folder and every spare one are on C: on most PCs."""
    runtime, sink = on_a_pc(make, tmp_path, monkeypatch, {"C": 0, "D": 50 * GB})
    other = tmp_path / "D" / "FPV Uhyliant"
    assert runtime.start() and runtime.current_path().parent == other
    assert runtime.asked == [[str(tmp_path / "C" / "chosen"), str(tmp_path / "C" / "spare")]]
    assert str(other) in runtime.status and runtime.moved_recordings() == [str(runtime.current_path())]


def test_the_other_disks_are_not_asked_while_a_usual_place_takes_the_record(make, tmp_path, monkeypatch):
    runtime, sink = on_a_pc(make, tmp_path, monkeypatch, {"C": GB, "D": 50 * GB})
    (tmp_path / "C" / "chosen").write_bytes(b"not a folder")
    assert runtime.start() and runtime.current_path().parent == tmp_path / "C" / "spare"
    assert runtime.asked == [] and not list((tmp_path / "D").iterdir())


def test_a_slow_usual_place_wins_over_the_other_disks(make, tmp_path, disks, monkeypatch):
    """Review of PR 1095: after 1.5 s of a sleeping Videos folder the record went to D:."""
    runtime, sink = on_a_pc(make, tmp_path, monkeypatch, {"C": GB, "D": 50 * GB}, disk=None)
    (tmp_path / "C" / "chosen").write_bytes(b"not a folder")
    disks.state["spare"] = "hangs"
    runtime.start()
    disks.until(lambda: False, 0.6)
    assert not runtime.recording and runtime.asked == []
    disks.state["spare"] = "well"
    assert disks.until(lambda: runtime.recording) and runtime.current_path().parent == tmp_path / "C" / "spare"
    assert runtime.asked == [] and not list((tmp_path / "D").iterdir())


def test_the_question_about_the_other_disks_is_not_asked_on_the_screens_thread(make, tmp_path, disks, monkeypatch):
    monkeypatch.setattr(dvr_runtime, "OTHER_WAIT_S", 0.2, raising=False)
    runtime, sink = on_a_pc(make, tmp_path, monkeypatch, {"C": 0, "D": 50 * GB}, disk=None)
    stands, threads = threading.Event(), []
    runtime._other_disks = lambda folders: threads.append(threading.current_thread()) or stands.wait(20) and []
    began = time.monotonic()
    runtime.start()
    assert time.monotonic() - began < 0.2
    assert disks.until(lambda: runtime.canStart) and not runtime.recording
    assert runtime.status == dvr.problem_text("low-space")
    assert threads and threading.main_thread() not in threads
    stands.set()


def test_nothing_is_made_on_another_disk_that_is_refused(make, tmp_path, monkeypatch):
    """Review of PR 1095: an empty «FPV Uhyliant» was left on a full D:, and a record began with 501 MB there."""
    rooms = {"C": 0, "D": 19 * GB, "F": None, "G": 21 * GB}
    runtime, sink = on_a_pc(make, tmp_path, monkeypatch, rooms)
    assert runtime.start() and runtime.current_path().parent == tmp_path / "G" / "FPV Uhyliant"
    assert not list((tmp_path / "D").iterdir()) and not list((tmp_path / "F").iterdir())


@pytest.mark.parametrize("there", ("nothing", "the person's folder"))
def test_a_folder_made_for_the_probe_goes_when_the_probe_fails(tmp_path, monkeypatch, there):
    folder = tmp_path / "D" / "a" / "FPV Uhyliant"
    (tmp_path / "D").mkdir()
    if there != "nothing":
        folder.mkdir(parents=True)

    def refuses(**_):
        raise PermissionError(13, "read only")

    monkeypatch.setattr(dvr.tempfile, "mkstemp", refuses)
    assert dvr.check_folder(folder) == "folder-unavailable"
    assert folder.exists() is (there != "nothing") and (there != "nothing" or not list((tmp_path / "D").iterdir()))


def test_an_answer_of_another_disk_that_comes_too_late_leaves_no_folder(make, tmp_path, disks, monkeypatch):
    monkeypatch.setattr(dvr_runtime, "OTHER_WAIT_S", 0.2, raising=False)
    runtime, sink = on_a_pc(make, tmp_path, monkeypatch, {"C": 0, "D": 50 * GB, "F": 50 * GB}, disk=None)
    disks.state["D"] = "hangs"
    runtime.start()
    assert disks.until(lambda: runtime.recording)
    assert runtime.current_path().parent == tmp_path / "F" / "FPV Uhyliant"
    disks.state["D"] = "well"
    assert disks.until(lambda: disks.standing == 0 and not runtime.asks.silent(tmp_path / "D" / "FPV Uhyliant"))
    assert not list((tmp_path / "D").iterdir())


def test_a_record_leaves_10_gb_on_another_disk_and_goes_to_no_second_one(make, tmp_path, monkeypatch):
    room = {"C": 0, "D": 21 * GB, "F": 500 * GB}
    runtime, sink = on_a_pc(make, tmp_path, monkeypatch, room)
    assert runtime.start() and runtime.current_path().parts[-3] == "D"
    sink.videoFrameChanged.emit(FakeFrame())
    room["D"] = 11 * GB
    runtime._look_free()
    assert runtime.recording
    room["D"] = 10 * GB - 1
    runtime._look_free()
    FakePipeline.instances[0].finish()
    assert not runtime.recording and runtime.status == dvr.problem_text("disk-full")
    assert not list((tmp_path / "F").iterdir()) and len(FakePipeline.instances) == 1


def test_the_persons_own_folder_keeps_its_small_limits_also_on_another_disk(make, tmp_path, monkeypatch):
    room = {"C": 0, "D": 21 * GB}
    runtime, sink = on_a_pc(make, tmp_path, monkeypatch, room)
    assert runtime.start() and runtime.current_path().parts[-3] == "D"
    runtime.stop()
    FakePipeline.instances[0].finish()
    runtime._folder = str(tmp_path / "D" / "FPV Uhyliant")
    room["D"] = GB
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    runtime._look_free()
    assert runtime.recording


def test_the_other_disks_are_those_no_folder_is_on(monkeypatch):
    asked = []
    monkeypatch.setattr(dvr.disk_kind, "inner_letters", lambda but: asked.append(but) or ["D:"])
    if dvr_runtime.os.name == "nt":
        assert dvr.other_disks(["c:\\Users\\x\\Videos", "F:\\rec"]) == ["D:\\FPV Uhyliant"]
        assert asked == [{"c:", "F:"}]


@pytest.mark.parametrize("stopped", ("by REC", "by an error"))
def test_every_file_of_the_record_is_named_with_its_folder(make, tmp_path, stopped):
    """NEW 8 of 2.1.54: «частинами (2)» named one file and no folder."""
    runtime, sink, spare = on_a_usb_disk(make, tmp_path)
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    runtime._move("disk-full")
    sink.videoFrameChanged.emit(FakeFrame())
    first, second = FakePipeline.instances
    first.finish()
    if stopped == "by REC":
        runtime.stop()
    second.finish(failed=stopped != "by REC")
    assert second.path.parent == spare
    for path in (first.path, second.path):
        assert f"{path.name} у папці {path.parent}" in runtime.status


@pytest.mark.parametrize("which", ("the first", "the last", "the only one"))
@pytest.mark.parametrize("closing", (False, True))
def test_a_file_that_got_pictures_and_is_empty_is_said(make, tmp_path, which, closing):
    """NEW 9 of 2.1.54: its part of the flight was gone and the line said only «збережено»."""
    runtime, sink, spare = on_a_usb_disk(make, tmp_path)
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    if which != "the only one":
        runtime._move("disk-full")
        sink.videoFrameChanged.emit(FakeFrame())
    for pipeline in FakePipeline.instances:
        pipeline.packets = 1
    empty = FakePipeline.instances[0 if which == "the first" else -1]
    empty.path.write_bytes(b"")
    runtime.stop()
    if not closing:
        FakePipeline.instances[0].finish()
    if which != "the only one":
        FakePipeline.instances[-1].finish()
    elif closing:
        FakePipeline.instances[0].finish()
    assert runtime.statusLevel == "error" and empty.path.exists(), runtime.status
    if which == "the only one":
        assert runtime.status == dvr.problem_text("recorder-failed")
    elif which == "the first" and closing:
        assert f"не відповідає: {empty.path.parent}" in runtime.status, "its end may still come"
    else:
        assert f"її файл порожній: {empty.path.name} у папці {empty.path.parent}." in runtime.status


def test_a_disk_that_takes_no_file_over_4_gb_gets_the_next_one(make, tmp_path, monkeypatch):
    """Audit 2026-12-31, finding 15: FAT32, about 45 min of a record; it read «диск зник?» and went to another folder."""
    monkeypatch.setattr(dvr_runtime, "FILE_LIMIT", 20)
    monkeypatch.setattr(dvr_runtime, "_on_fat", lambda folder: True)
    runtime, sink, _ = on_a_usb_disk(make, tmp_path)
    assert runtime.start()
    first = FakePipeline.instances[0]
    for number in range(10):
        sink.videoFrameChanged.emit(FakeFrame())
        runtime._tick()
    second = FakePipeline.instances[1]
    assert runtime.recording and first.stopped and second.path.parent == first.path.parent
    assert runtime.status == dvr.FILE_LIMIT_TEXT and runtime.statusLevel == "info" and runtime.trouble == ""
    assert len(first.frames) + len(second.frames) == 10, "no picture is lost between them"
    assert runtime.moved_recordings() == []


@pytest.mark.parametrize("spare_has_room", (True, False))
def test_the_split_at_4_gb_with_little_room_names_the_room(make, tmp_path, monkeypatch, spare_has_room):
    """Review of PR 1086: it read «Папка для записів недоступна»."""
    monkeypatch.setattr(dvr_runtime, "FILE_LIMIT", 20)
    monkeypatch.setattr(dvr_runtime, "_on_fat", lambda folder: Path(folder).name == "usb")
    runtime, sink, spare = on_a_usb_disk(make, tmp_path)
    assert runtime.start()
    little = dvr.MIN_FREE_BYTES - 1
    monkeypatch.setattr(
        dvr, "free_bytes", lambda path: 10 * little if spare_has_room and Path(path) == spare else little
    )
    for _ in range(9):
        sink.videoFrameChanged.emit(FakeFrame())
        runtime._tick()
    assert runtime.recording and len(FakePipeline.instances) == 2
    if spare_has_room:
        assert runtime.current_path().parent == spare and runtime.status == dvr.moved_text("low-space", spare)
    else:
        assert runtime.current_path().parent == tmp_path / "usb" and runtime.status == dvr.FILE_LIMIT_TEXT


@pytest.mark.parametrize("second_first", (True, False))
def test_a_record_that_moved_and_camera_twos_broken_file_are_both_said(make, tmp_path, monkeypatch, second_first):
    """Review of PR 1086: a disk that goes away breaks both, and the later line hid the earlier one."""
    runtime, sink, spare = on_a_usb_disk(make, tmp_path)
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    if second_first:
        runtime.second_failed()
    runtime._move("not-growing")
    if not second_first:
        runtime.second_failed()
    assert dvr.moved_text("not-growing", spare) in runtime.status and "Камера 2" in runtime.status
    assert runtime.trouble == runtime.status
    monkeypatch.setattr(dvr, "free_bytes", lambda path: 0)
    runtime._free_done(runtime._free_looking, 0)
    FakePipeline.instances[1].finish()
    assert dvr.problem_text("disk-full") in runtime.status and "камери 2" in runtime.status
    assert runtime.trouble, "the last record broke"


def test_a_big_file_on_an_ordinary_disk_stays_one(make, tmp_path, monkeypatch):
    monkeypatch.setattr(dvr_runtime, "FILE_LIMIT", 20)
    monkeypatch.setattr(dvr_runtime, "_on_fat", lambda folder: False)
    runtime, sink, _ = on_a_usb_disk(make, tmp_path)
    assert runtime.start()
    for _ in range(20):
        sink.videoFrameChanged.emit(FakeFrame())
        runtime._tick()
    assert len(FakePipeline.instances) == 1


def test_which_disks_have_the_limit(monkeypatch, tmp_path):
    assert dvr_runtime._on_fat(tmp_path) is False, "the real question to the system works"
    for name, limited in ((b"FAT32", True), (b"vfat", True), (b"exFAT", False), (b"NTFS", False), (b"", False)):
        monkeypatch.setattr(
            dvr_runtime,
            "QStorageInfo",
            lambda folder, name=name: SimpleNamespace(fileSystemType=lambda: QByteArray(name)),
        )
        assert dvr_runtime._on_fat(tmp_path) is limited, name


def test_a_video_in_a_spare_folder_is_remembered_and_can_be_played(make, tmp_path):
    runtime, sink, spare = on_a_usb_disk(make, tmp_path)
    (tmp_path / "usb").write_text("x")  # no folder can be there
    assert runtime.start()
    path = runtime.current_path()
    sink.videoFrameChanged.emit(FakeFrame())
    runtime.stop()
    FakePipeline.instances[0].finish()
    assert path.parent == spare and runtime.moved_recordings() == [str(path)]
    other = spare / "holiday.mp4"
    other.write_bytes(b"v")
    again = make()
    again._folder = str(tmp_path / "usb")
    assert again.moved_recordings() == [str(path)], "after the next start too"
    assert again.playRecording(str(path)) and not again.playRecording(str(other))
    assert not again.deleteRecording(str(other)) and other.exists()


def test_camera_twos_broken_file_is_said_in_flight_and_after_it(make, tmp_path):
    runtime, sink = recording(make, tmp_path)
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    runtime.second_failed()
    assert runtime.recording and runtime.trouble == runtime.status and "Камера 2" in runtime.status
    runtime.stop()
    FakePipeline.instances[0].finish()
    assert runtime.status.startswith("Запис збережено: ") and "камери 2" in runtime.status
    assert runtime.start()  # the next record is a new one
    sink.videoFrameChanged.emit(FakeFrame())
    runtime.stop()
    FakePipeline.instances[1].finish()
    assert "камери 2" not in runtime.status
    runtime.second_failed()  # it broke while its file was being closed
    assert runtime.status.startswith("Запис збережено: ") and "камери 2" in runtime.status


# --- parts an older version left become one file by themselves ----------------------------------------------------------


class FakeJoin:
    """dvr_join.join for files that are not videos: the parts the journal names, one after another, as one file."""

    def __init__(self):
        self.calls = []
        self.answer = ""  # a word of dvr_join.Result to answer with instead of joining
        self.left_out = 0

    def __call__(self, directory, cancel=lambda: False, **_):
        directory = Path(directory)
        self.calls.append(directory)
        parts = [p for _, p, _ in dvr_join.read_journal(directory) if p.exists() and p.stat().st_size]
        if cancel():
            return dvr_join.Result("cancelled", parts=len(parts))
        if self.answer:
            return dvr_join.Result(self.answer, parts=len(parts))
        final = dvr_join.final_path(directory)
        final.write_bytes(b"".join(p.read_bytes() for p in parts))
        dvr_join.clear(directory, parts)
        return dvr_join.Result("done", path=final, parts=len(parts), left_out=self.left_out)


def joining(make, tmp_path, **kwargs):
    """A runtime with the fake join; it runs at once unless a worker is given."""
    join = FakeJoin()
    kwargs.setdefault("join_worker", lambda job: job())
    runtime, sink = recording(make, tmp_path, joiner=join, **kwargs)
    runtime.join = join
    return runtime, sink


def left_in_parts(folder, name="FPV_cam_2026-11-26_09-00-00"):
    """A record of two parts, as an older version left it."""
    directory = folder / (name + ".parts")
    directory.mkdir(parents=True)
    for number in (1, 2):
        dvr_join.part_file(directory, number).write_bytes(b"frame")
        dvr_join.note_part(directory, number, (number - 1) * 60_000_000)
    return directory


def videos(tmp_path):
    return tmp_path / "Videos" / "FPV Uhyliant"


def test_a_join_that_fails_leaves_the_record_in_parts_and_the_next_start_joins_it(make, tmp_path):
    directory = left_in_parts(videos(tmp_path))
    runtime, _ = joining(make, tmp_path)
    runtime.join.answer = "failed"
    assert runtime.joinLeftovers() == 1
    assert directory.is_dir() and len(list(directory.glob("0*.mp4"))) == 2, "nothing is lost"
    assert (
        runtime.status
        == "Запис у 2 частинах: зібрати в один файл не вдалося, частини збережено в папці " + directory.name + "."
    )
    assert runtime.statusLevel == "error" and runtime.parts_states() == {} and runtime.canStart
    assert runtime.playRecording(str(directory)) and runtime.opened == [str(directory)], "a click opens the folder"
    # The next starts: what is known is not said again (NEW 7 of 2.1.54), something new is.
    third, _ = joining(make, tmp_path)
    third.join.answer = "failed"
    assert third.joinLeftovers() == 1 and third.join.calls == [directory] and third.status == ""
    with dvr_join.part_file(directory, 2).open("ab") as part:
        part.write(b"more")
    fourth, _ = joining(make, tmp_path)
    fourth.join.answer = "failed"
    assert fourth.joinLeftovers() == 1 and fourth.status == runtime.status
    fourth.join.answer = "no-space"
    fourth.joinLeftovers()
    assert "замало місця" in fourth.status, "that one waits for the pilot"
    # The next start of the station: joined by itself.
    again, _ = joining(make, tmp_path)
    assert again.joinLeftovers() == 1
    final = dvr_join.final_path(directory)
    assert final.read_bytes() == b"frameframemore" and not directory.exists()
    assert again.status == "Запис зібрано в один файл: " + final.name and again.statusLevel == "info"


def test_without_room_for_a_second_copy_it_says_so_plainly(make, tmp_path):
    directory = left_in_parts(videos(tmp_path))
    runtime, _ = joining(make, tmp_path)
    runtime.join.answer = "no-space"
    runtime.joinLeftovers()
    assert runtime.status == (
        "Запис у 2 частинах: на диску замало місця, щоб зібрати його в один файл. "
        "Звільніть місце — станція збере його сама."
    )
    assert directory.is_dir()


def test_a_new_recording_during_a_join_goes_first_and_the_join_goes_on_after_it(make, tmp_path):
    jobs = []
    directory = left_in_parts(videos(tmp_path))
    runtime, sink = joining(make, tmp_path, join_worker=jobs.append)
    runtime.joinLeftovers()
    assert len(jobs) == 1, "the join waits in its own thread"
    assert list(runtime.parts_states().values()) == ["joining"]
    assert runtime.canStart, "a join never keeps the pilot from recording"
    assert runtime.start() and runtime.recording
    sink.videoFrameChanged.emit(FakeFrame())
    jobs.pop(0)()  # the join notices the new recording and gives way
    assert runtime.join.calls == [directory] and len(list(directory.glob("0*.mp4"))) == 2
    assert jobs == [], "never joined while a flight is recorded"
    runtime.stop()
    FakePipeline.instances[0].finish()
    jobs.pop(0)()
    assert runtime.join.calls == [directory, directory] and not directory.exists()
    assert runtime.parts_states() == {}


def test_after_a_crash_in_flight_the_next_start_joins_what_is_whole(make, tmp_path):
    folder = videos(tmp_path)
    left_in_parts(folder)
    elsewhere = left_in_parts(tmp_path / "old folder", "FPV_cam_2026-11-25_09-00-00")
    runtime, _ = joining(make, tmp_path)
    runtime.settings_store.setValue("dvr/unjoined", [str(elsewhere), str(tmp_path / "gone.parts")])
    runtime.join.left_out = 1
    assert runtime.joinLeftovers() == 2
    assert (folder / "FPV_cam_2026-11-26_09-00-00.mp4").read_bytes() == b"frameframe"
    assert (tmp_path / "old folder" / "FPV_cam_2026-11-25_09-00-00.mp4").exists(), "found by the settings' list"
    assert runtime.status == (
        "Запис відновлено: FPV_cam_2026-11-25_09-00-00.mp4. Не прочитано частин: 1, вони лишилися в папці "
        + str(elsewhere)
        + "."
    )
    assert not runtime.settings_store.value("dvr/unjoined")


def test_leftovers_found_while_a_flight_is_recorded_wait_for_its_end(make, tmp_path):
    old = left_in_parts(videos(tmp_path))
    runtime, sink = joining(make, tmp_path)
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    assert runtime.joinLeftovers() == 1
    assert runtime.join.calls == [] and old.is_dir()
    runtime.stop()
    FakePipeline.instances[0].finish()
    assert runtime.join.calls == [old] and not old.exists()


def test_closing_the_station_joins_what_waits_when_that_takes_a_moment(make, tmp_path):
    from PySide6.QtCore import QCoreApplication

    assert QCoreApplication.instance() or QCoreApplication([])

    class Closing(FakePipeline):
        def stop(self):
            super().stop()
            self.finish()

    old = left_in_parts(videos(tmp_path))
    runtime, sink = joining(make, tmp_path)
    runtime._own_factory = Closing
    assert runtime.start()
    sink.videoFrameChanged.emit(FakeFrame())
    runtime.joinLeftovers()
    runtime.shutdown()
    assert not old.exists() and len(list(old.parent.glob("*.mp4"))) == 2


def test_closing_the_station_does_not_wait_for_a_long_join_the_next_start_does_it(make, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from PySide6.QtCore import QCoreApplication

    assert QCoreApplication.instance() or QCoreApplication([])
    import dvr_runtime

    # The station's own waiting is counted, not the machine's time: only its sleeps move this clock (a CI machine that
    # stood still for a second failed the real clock's limit: 4.0 s, run 52310451147). A wait of another kind is seen by
    # the real clock: next to nothing without the sleeps, in the best of three.
    took = []
    while not took or (took[-1] >= 1.0 and len(took) < 3):
        shutil.rmtree(videos(tmp_path), ignore_errors=True)
        jobs, slept = [], []
        directory = left_in_parts(videos(tmp_path))
        runtime, _ = joining(make, tmp_path, join_worker=jobs.append)
        runtime.joinLeftovers()
        with monkeypatch.context() as patch:
            clock = SimpleNamespace(monotonic=lambda slept=slept: sum(slept), sleep=slept.append)
            patch.setattr(dvr_runtime, "time", clock)
            began = time.monotonic()
            runtime.shutdown(join_s=0.2)
            took.append(time.monotonic() - began)
        assert 0.2 <= sum(slept) <= 0.2 + 2.0 + 0.05, "the join's time, then 2 s at most for it to let go"
    assert min(took) < 1.0, f"it waited for something else too: {took}"
    jobs.pop(0)()  # the worker sees the station closing: the parts stay as they were
    assert runtime.join.calls == [directory] and len(list(directory.glob("0*.mp4"))) == 2
    assert jobs == [], "nothing more is started while closing"
