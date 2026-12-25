"""DvrRuntime logic with a fake encoder; the real Qt encoder is in test_dvr_recording_qt."""

import inspect
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, QSettings, Signal

import camera_only
import dvr
import dvr_join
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
            pipeline_factory=FakePipeline,
            clock=clock,
            now=lambda: datetime(2026, 11, 27, 12, 0, 0),
            default_folder=str(tmp_path / "Videos" / "FPV Uhyliant"),
            open_url=lambda url: opened.append(str(Path(url.toLocalFile()))) or True,
            disk=kwargs.pop("disk", lambda job: job()),  # the disk worker's jobs run at once here
            # One file, as written by the encoder (2.1.48): what these tests look at. The record in parts joined to
            # one file has its own tests at the end (the helper ``parts``).
            part_s=kwargs.pop("part_s", 0),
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
    good = runtime._pipeline_factory

    def broken(path, on_finished):
        raise RuntimeError("codec")

    runtime._pipeline_factory = broken
    assert not runtime.start() and runtime.trouble == dvr.problem_text("recorder-failed")
    runtime._pipeline_factory = good
    assert runtime.start() and runtime.trouble == ""
    runtime._set_status(dvr.moved_text("disk-full", "D:/запас"), "error")
    assert "запасній папці" in runtime.trouble, "it goes on, but not where the pilot chose"


def test_encoder_that_cannot_start_reports_failure(make):
    def broken(path, on_finished):
        raise RuntimeError("codec")

    runtime = make()
    runtime._pipeline_factory = broken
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


# --- the record in parts, one file after the flight (owner, 2026-12-23) ---------------------------------------------


class FakeJoin:
    """dvr_join.join for the fake encoder's files: the parts the journal names, one after another, as one file."""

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
        if not parts:
            dvr_join.clear(directory)
            return dvr_join.Result("empty", left_out=self.left_out)
        final = dvr_join.final_path(directory)
        final.write_bytes(b"".join(p.read_bytes() for p in parts))
        dvr_join.clear(directory)
        return dvr_join.Result("done", path=final, parts=len(parts), left_out=self.left_out)


def parts(make, tmp_path, **kwargs):
    """A runtime that records in parts of a minute; the join runs at once unless a worker is given."""
    join = kwargs.pop("joiner", None) or FakeJoin()
    kwargs.setdefault("join_worker", lambda job: job())
    runtime, sink = recording(make, tmp_path, part_s=kwargs.pop("part_s", 60.0), joiner=join, **kwargs)
    runtime.join = join
    runtime.said = []
    runtime.changed.connect(
        lambda: runtime.said.append(runtime.status) if runtime.status not in runtime.said[-1:] else None
    )
    return runtime, sink


def fly(runtime, sink, seconds, finish=True):
    """A frame and a tick every second; a part that was closed becomes a finished file as it would."""
    for _ in range(seconds):
        runtime.clock.value += 1.0
        sink.videoFrameChanged.emit(FakeFrame())
        runtime._tick()
        if finish:
            for pipeline in FakePipeline.instances:
                if pipeline.stopped and not getattr(pipeline, "finished", False) and pipeline is not runtime._pipeline:
                    pipeline.finished = True
                    pipeline.finish()


def land(runtime):
    runtime.stop()
    for pipeline in FakePipeline.instances:
        if pipeline.stopped and not getattr(pipeline, "finished", False):
            pipeline.finished = True
            pipeline.finish()


def test_parts_are_on_and_a_flight_of_twenty_minutes_is_one_file(make, tmp_path):
    """Owner 2026-12-23: parts while flying (a power cut loses a minute at most), ONE file after the flight."""
    import dvr_runtime

    assert dvr_runtime.PART_S == dvr_runtime.PART_S_BUILT == 60.0
    assert (
        inspect.signature(DvrRuntime).parameters["part_s"].default == dvr_runtime.PART_S
    ), "the station records in parts"
    runtime, sink = parts(make, tmp_path)
    assert runtime.start()
    final = tmp_path / "Videos" / "FPV Uhyliant" / "FPV_2026-11-27_12-00-00.mp4"
    assert runtime.current_path() == final, "the thermal file goes beside the file the record will be"
    fly(runtime, sink, 1300)
    made = len(FakePipeline.instances)
    assert made >= 20 and runtime.recording
    folder = final.parent
    assert [p.name for p in folder.iterdir()] == ["FPV_2026-11-27_12-00-00.parts"], "no file of the record yet"
    assert runtime.parts_states() == {str(folder / "FPV_2026-11-27_12-00-00.parts").lower(): "recording"} or list(
        runtime.parts_states().values()
    ) == ["recording"]
    assert runtime.join.calls == [], "never joined while the flight is recorded"
    land(runtime)
    assert [p.name for p in folder.iterdir()] == [final.name], "one file, the parts are gone"
    assert final.stat().st_size > 0
    assert runtime.status == "Запис збережено: " + final.name and runtime.statusLevel == "info"
    assert runtime.lastFileName == final.name and runtime.canStart
    assert dvr_runtime.JOINING_TEXT in runtime.said
    assert runtime.parts_states() == {}


def test_each_part_is_a_file_of_its_own_and_the_journal_says_where_it_begins(make, tmp_path):
    import dvr_runtime

    runtime, sink = parts(make, tmp_path)
    assert runtime.start()
    first = FakePipeline.instances[0]
    directory = first.path.parent
    assert first.path.name == "0001.mp4" and directory.name.endswith(".parts")
    fly(runtime, sink, 60, finish=False)
    # The next part's encoder is started ahead and gets the same frames until it runs steadily.
    assert len(FakePipeline.instances) == 2 and runtime.recording and not first.stopped
    second = FakePipeline.instances[1]
    assert second.path == directory / "0002.mp4" and second.started and second.frames == []
    for _ in range(dvr_runtime.NEXT_STEADY - 1):
        runtime.clock.value += 1.0
        sink.videoFrameChanged.emit(FakeFrame())
    assert not first.stopped and second.frames == first.frames[-(dvr_runtime.NEXT_STEADY - 1) :]
    runtime.clock.value += 1.0
    sink.videoFrameChanged.emit(FakeFrame())
    assert first.stopped and len(second.frames) == dvr_runtime.NEXT_STEADY
    first.finish()  # the first part is a finished file now, whatever happens later
    assert runtime.recording and first.path.stat().st_size > 0
    assert [(n, p.name, at) for n, p, at in dvr_join.read_journal(directory)] == [
        (1, "0001.mp4", first.frames[0]),
        (2, "0002.mp4", second.frames[0]),
    ], "the join cuts the tail of part 1 at the first frame of part 2"
    seen = len(first.frames)
    runtime.clock.value += 1.0
    sink.videoFrameChanged.emit(FakeFrame())
    assert len(first.frames) == seen and second.frames[-1] == first.frames[-1] + 1_000_000, "one time for all parts"
    runtime._tick()
    assert runtime.elapsedText == dvr.format_duration(66), "the pilot sees one recording"


def test_a_part_holds_every_frame_from_its_first_one_even_while_its_encoder_starts(make, tmp_path):
    """Qt's input takes an encoder's first frame and then refuses frames until the encoder runs (8 frames on the CI's
    Linux). The refused frames wait and go in, in order, with their own times: the part has no hole after its first
    frame, so the join can go from the part before to this one at that frame."""
    import dvr_runtime

    runtime, sink = parts(make, tmp_path)
    assert runtime.start()
    first = FakePipeline.instances[0]
    times = []

    def frame():
        runtime.clock.value += 0.2
        sink.videoFrameChanged.emit(FakeFrame())
        times.append(first.frames[-1] if not first.stopped else FakePipeline.instances[1].frames[-1])

    for second in range(60):
        runtime.clock.value += 0.8
        frame()
        runtime._tick()
    second = FakePipeline.instances[1]
    frame()  # the next encoder takes its first frame...
    assert len(second.frames) == 1
    second.accept = False
    for _ in range(8):  # ...and refuses the next ones while it starts
        frame()
    assert not first.stopped and len(second.frames) == 1 and len(runtime._next[5]) == 8
    second.accept = True
    frame()
    assert (
        len(second.frames) == 1 + dvr_runtime.NEXT_SEND_MAX and not first.stopped
    ), "a few at a time, never all at once"
    for _ in range(6):
        frame()
    assert not runtime._next and first.stopped, "the frames that waited went in, then it took over"
    for _ in range(3):
        frame()
    begins = times.index(second.frames[0])
    assert second.frames == times[begins:], "every frame from the part's first one, once, in order"
    assert (
        first.frames == times[: len(first.frames)] and first.frames[-1] >= second.frames[0]
    ), "the part before reaches it"
    assert dvr_runtime.NEXT_STEADY <= 9


def test_an_encoder_that_never_starts_is_given_up_and_the_part_before_goes_on(make, tmp_path):
    import dvr_runtime

    runtime, sink = parts(make, tmp_path)
    assert runtime.start()
    first = FakePipeline.instances[0]
    real = runtime._pipeline_factory

    def dead(path, on_finished):
        pipeline = real(path, on_finished)
        pipeline.accept = False
        return pipeline

    runtime._pipeline_factory = dead
    fly(runtime, sink, 60 + int(dvr_runtime.NEXT_WAIT_S) + 2, finish=False)
    second = FakePipeline.instances[1]
    assert second.stopped and not first.stopped and runtime.recording
    assert len(first.frames) == 60 + int(dvr_runtime.NEXT_WAIT_S) + 2, "nothing was lost meanwhile"
    second.finished = True
    second.finish()
    assert runtime.recording and not second.path.exists(), "its empty file is not left as a «part»"
    assert len(dvr_join.read_journal(first.path.parent)) == 1
    # A part later it is tried again under the same number, and the journal's last word counts.
    runtime._pipeline_factory = real
    fly(runtime, sink, 70)
    third = FakePipeline.instances[2]
    assert third.path == second.path and first.stopped and runtime._pipeline is third
    assert dvr_join.read_journal(first.path.parent)[1][2] == third.frames[0]
    land(runtime)
    assert runtime.status == "Запис збережено: FPV_2026-11-27_12-00-00.mp4"


def test_an_encoder_that_stays_stuck_after_its_first_frame_is_given_up_before_memory_fills(make, tmp_path):
    import dvr_runtime

    runtime, sink = parts(make, tmp_path)
    assert runtime.start()
    first = FakePipeline.instances[0]
    fly(runtime, sink, 61, finish=False)
    second = FakePipeline.instances[1]
    assert len(second.frames) == 1
    second.accept = False
    for _ in range(dvr_runtime.NEXT_HELD_MAX + 2):
        runtime.clock.value += 0.01
        sink.videoFrameChanged.emit(FakeFrame())
    assert second.stopped and runtime._next is None and not first.stopped and runtime.recording
    assert len(first.frames) == 61 + dvr_runtime.NEXT_HELD_MAX + 2


def test_the_kept_frames_are_bounded_by_their_memory_too(make, tmp_path):
    """1080p frames are 3 MB each: a starting encoder is given up at about 96 MB, long before 90 frames."""
    import dvr_runtime

    class Big(FakeFrame):
        def size(self):
            from PySide6.QtCore import QSize

            return QSize(1920, 1080)

        def pixelFormat(self):
            from PySide6.QtMultimedia import QVideoFrameFormat

            return QVideoFrameFormat.PixelFormat.Format_YUV420P

    assert dvr_runtime._picture_bytes(Big()) == 1920 * 1080 * 3 // 2
    runtime, sink = parts(make, tmp_path)
    assert runtime.start()
    first = FakePipeline.instances[0]
    fly(runtime, sink, 61, finish=False)
    second = FakePipeline.instances[1]
    second.accept = False
    most = dvr_runtime.NEXT_HELD_BYTES // (1920 * 1080 * 3 // 2)
    assert most < 40
    for index in range(most + 2):
        runtime.clock.value += 0.01
        sink.videoFrameChanged.emit(Big())
        assert (runtime._next is None) == (index >= most), index
    assert second.stopped and not first.stopped and runtime.recording
    assert len(first.frames) == 61 + most + 2, "the part before took every frame meanwhile"


def test_stopping_while_the_next_part_starts_leaves_no_half_part(make, tmp_path):
    runtime, sink = parts(make, tmp_path)
    assert runtime.start()
    first = FakePipeline.instances[0]
    fly(runtime, sink, 62, finish=False)  # the next part already holds two frames the part before holds too
    second = FakePipeline.instances[1]
    assert len(second.frames) == 2 and not first.stopped
    runtime.stop()
    assert second.stopped and first.stopped
    assert runtime.join.calls == [], "not joined before every file of the record is closed"
    second.finish()
    first.finish()
    final = tmp_path / "Videos" / "FPV Uhyliant" / "FPV_2026-11-27_12-00-00.mp4"
    assert final.read_bytes() == b"frame" * 62 and not first.path.parent.exists()
    assert runtime.status == "Запис збережено: " + final.name and not runtime.recording
    import dvr_runtime

    assert dvr_runtime.JOINING_TEXT not in runtime.said, "a record of one part only moves to its name"


def test_a_part_that_cannot_be_opened_keeps_the_recording_in_the_file_it_has(make, tmp_path):
    runtime, sink = parts(make, tmp_path, part_s=300.0)
    assert runtime.start()
    first = FakePipeline.instances[0]

    def broken(path, on_finished):
        raise RuntimeError("no encoder")

    runtime._pipeline_factory = broken
    fly(runtime, sink, 301)
    assert runtime.recording and not first.stopped


def test_later_parts_keep_the_picture_size_of_the_first_frame(make, tmp_path):
    """The camera's picture or the window may change size in flight; parts of different sizes could not be joined."""
    seen = []

    class Sized(FakePipeline):
        def configure(self, options):
            seen.append(options.get("frame_size"))

    class Frame(FakeFrame):
        def __init__(self, width):
            super().__init__()
            self.width = width

        def size(self):
            from PySide6.QtCore import QSize

            return QSize(self.width, 720)

    runtime, sink = parts(make, tmp_path)
    runtime._pipeline_factory = Sized
    assert runtime.start()
    sink.videoFrameChanged.emit(Frame(1280))
    for _ in range(61):
        runtime.clock.value += 1.0
        sink.videoFrameChanged.emit(Frame(1920))
        runtime._tick()
    assert seen == [None, (1280, 720)]


def test_a_join_that_fails_leaves_the_record_in_parts_and_the_next_start_joins_it(make, tmp_path):
    runtime, sink = parts(make, tmp_path)
    runtime.join.answer = "failed"
    assert runtime.start()
    fly(runtime, sink, 70)
    directory = FakePipeline.instances[0].path.parent
    land(runtime)
    assert directory.is_dir() and len(list(directory.glob("0*.mp4"))) == 2, "nothing is lost"
    assert (
        runtime.status
        == "Запис у 2 частинах: зібрати в один файл не вдалося, частини збережено в папці " + directory.name + "."
    )
    assert runtime.statusLevel == "error" and runtime.parts_states() == {} and runtime.canStart
    assert runtime.playRecording(str(directory)) and runtime.opened == [str(directory)], "a click opens the folder"
    assert runtime.settings_store.value("dvr/unjoined") in (str(directory), [str(directory)])
    # The next start of the station: joined by itself.
    again, _ = parts(make, tmp_path)
    assert again.joinLeftovers() == 1
    final = dvr_join.final_path(directory)
    assert final.exists() and not directory.exists()
    assert again.status == "Запис зібрано в один файл: " + final.name and again.statusLevel == "info"
    assert not again.settings_store.value("dvr/unjoined")


def test_without_room_for_a_second_copy_it_says_so_plainly_and_joins_when_there_is_room(make, tmp_path):
    runtime, sink = parts(make, tmp_path)
    runtime.join.answer = "no-space"
    assert runtime.start()
    fly(runtime, sink, 70)
    directory = FakePipeline.instances[0].path.parent
    land(runtime)
    assert runtime.status == (
        "Запис у 2 частинах: на диску замало місця, щоб зібрати його в один файл. "
        "Звільніть місце — станція збере його сама."
    )
    assert directory.is_dir()
    runtime.join.answer = ""
    runtime.clock.value += 5.0
    assert runtime.start()  # the next record, a short one
    fly(runtime, sink, 5)
    land(runtime)
    names = sorted(p.name for p in directory.parent.iterdir())
    assert names == ["FPV_2026-11-27_12-00-00.mp4", "FPV_2026-11-27_12-00-00_2.mp4"], "both are one file each now"


def test_a_new_recording_during_a_join_goes_first_and_the_join_goes_on_after_it(make, tmp_path):
    jobs = []
    runtime, sink = parts(make, tmp_path, join_worker=jobs.append)
    assert runtime.start()
    fly(runtime, sink, 70)
    first_dir = FakePipeline.instances[0].path.parent
    land(runtime)
    import dvr_runtime

    assert len(jobs) == 1 and runtime.status == dvr_runtime.JOINING_TEXT, "the join waits in its own thread"
    assert list(runtime.parts_states().values()) == ["joining"]
    assert runtime.canStart, "a join never keeps the pilot from recording"
    runtime.clock.value += 5.0
    assert runtime.start() and runtime.recording
    jobs.pop(0)()  # the join notices the new recording and gives way
    assert runtime.join.calls == [first_dir] and first_dir.is_dir() and len(list(first_dir.glob("0*.mp4"))) == 2
    assert jobs == [], "never joined while a flight is recorded"
    fly(runtime, sink, 5)
    second_dir = runtime._dir
    land(runtime)
    while jobs:
        jobs.pop(0)()
    assert runtime.join.calls == [first_dir, first_dir, second_dir], "the older record first"
    assert sorted(p.name for p in first_dir.parent.iterdir()) == [
        "FPV_2026-11-27_12-00-00.mp4",
        "FPV_2026-11-27_12-00-00_2.mp4",
    ]
    assert runtime.parts_states() == {}


def test_after_a_crash_in_flight_the_next_start_joins_what_is_whole(make, tmp_path):
    folder = tmp_path / "Videos" / "FPV Uhyliant"
    crashed = folder / "FPV_cam_2026-11-26_09-00-00.parts"
    elsewhere = tmp_path / "old folder" / "FPV_cam_2026-11-25_09-00-00.parts"
    for directory in (crashed, elsewhere):
        directory.mkdir(parents=True)
        for number in (1, 2):
            dvr_join.part_file(directory, number).write_bytes(b"frame")
            dvr_join.note_part(directory, number, (number - 1) * 60_000_000)
    runtime, sink = parts(make, tmp_path)
    runtime.settings_store.setValue("dvr/unjoined", [str(elsewhere), str(tmp_path / "gone.parts")])
    runtime.join.left_out = 1
    assert runtime.joinLeftovers() == 2
    assert (folder / "FPV_cam_2026-11-26_09-00-00.mp4").read_bytes() == b"frameframe"
    assert (tmp_path / "old folder" / "FPV_cam_2026-11-25_09-00-00.mp4").exists(), "found by the settings' list"
    assert runtime.status.startswith("Запис відновлено: FPV_cam_2026-11-25_09-00-00.mp4. Остання хвилина не збереглася")
    assert not runtime.settings_store.value("dvr/unjoined")


def test_leftovers_found_while_a_flight_is_recorded_wait_for_its_end(make, tmp_path):
    folder = tmp_path / "Videos" / "FPV Uhyliant"
    old = folder / "FPV_cam_2026-11-26_09-00-00.parts"
    old.mkdir(parents=True)
    dvr_join.part_file(old, 1).write_bytes(b"frame")
    dvr_join.note_part(old, 1, 0)
    runtime, sink = parts(make, tmp_path)
    assert runtime.start()
    fly(runtime, sink, 3)
    assert runtime.joinLeftovers() == 2  # the old record and the one being written (that one is not touched)
    assert runtime.join.calls == [] and old.is_dir()
    land(runtime)
    assert runtime.join.calls == [old, runtime._dir] and not old.exists()
    assert runtime.status == "Запис збережено: FPV_2026-11-27_12-00-00.mp4", "the flight's own line is the last word"


def test_a_record_that_moved_to_the_spare_folder_is_one_file_in_each(make, tmp_path):
    spare = tmp_path / "spare"
    runtime, sink = parts(make, tmp_path, fallbacks=[str(spare)])
    assert runtime.start()
    fly(runtime, sink, 3)
    first_dir = runtime._dir
    runtime._move("disk-full")
    assert runtime.recording and runtime._dir == spare / "FPV_2026-11-27_12-00-00.parts"
    assert runtime.current_path() == spare / "FPV_2026-11-27_12-00-00.mp4"
    fly(runtime, sink, 3)
    land(runtime)
    assert (first_dir.parent / "FPV_2026-11-27_12-00-00.mp4").read_bytes() == b"frame" * 3
    assert (spare / "FPV_2026-11-27_12-00-00.mp4").read_bytes() == b"frame" * 3
    assert runtime.status.startswith("Запис збережено у 2 папках")
    assert [(n, at) for n, _, at in dvr_join.read_journal(first_dir)] == []  # joined and gone


def test_a_record_with_no_picture_leaves_no_parts_folder(make, tmp_path):
    runtime, sink = parts(make, tmp_path)
    assert runtime.start()
    directory = runtime._dir
    runtime.stop()
    FakePipeline.instances[0].finish()
    assert not directory.exists() and runtime.status == dvr.problem_text("no-video")


def test_closing_the_station_joins_the_record_when_that_takes_a_moment(make, tmp_path):
    from PySide6.QtCore import QCoreApplication

    assert QCoreApplication.instance() or QCoreApplication([])
    runtime, sink = parts(make, tmp_path)

    class Closing(FakePipeline):
        def stop(self):
            super().stop()
            self.finish()

    runtime._pipeline_factory = Closing
    assert runtime.start()
    fly(runtime, sink, 70)
    runtime.shutdown()
    folder = tmp_path / "Videos" / "FPV Uhyliant"
    assert [p.name for p in folder.iterdir()] == ["FPV_2026-11-27_12-00-00.mp4"]


def test_closing_the_station_does_not_wait_for_a_long_join_the_next_start_does_it(make, tmp_path):
    from PySide6.QtCore import QCoreApplication

    assert QCoreApplication.instance() or QCoreApplication([])
    import time

    jobs = []
    runtime, sink = parts(make, tmp_path, join_worker=jobs.append)
    assert runtime.start()
    fly(runtime, sink, 70)
    directory = runtime._dir
    land(runtime)
    began = time.monotonic()
    runtime.shutdown(join_s=0.2)
    assert time.monotonic() - began < 3.5
    jobs.pop(0)()  # the worker sees the station closing: the parts stay as they were
    assert runtime.join.calls == [directory] and len(list(directory.glob("0*.mp4"))) == 2
    assert jobs == [], "nothing more is started while closing"
