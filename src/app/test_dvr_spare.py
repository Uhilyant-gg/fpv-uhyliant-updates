"""The spare recorder's process really crashes, hangs or is killed during a record: the station and the record go on."""

import gc
import os
import subprocess
import sys
import threading
import time
from functools import partial
from pathlib import Path

import av
import psutil
import pytest
from PySide6.QtCore import Qt

import crash_mp4
import dvr_own
import dvr_runtime
import dvr_spare
import own_encoder
from test_dvr_own import app, caught_up, fly, make, numbers, picture, until  # noqa: F401 - make: the fixture

HERE = Path(__file__).resolve().parent
FIRST = "FPV_2026-12-24_12-00-00.mp4"

# A helper whose encoder breaks after so many pictures, for the encoders named in argv[2].
SICK = r"""
import ctypes, sys, time
import record_writer, recorder_helper
real, count = record_writer.Writer.picture, [0]
# A real read of a forbidden address, on Windows too (faulthandler's own _read_null is gone in Python 3.15; string_at
# would not do: ctypes turns a crash inside a CALL into an OSError on Windows).
crash = lambda: ctypes.c_int.from_address(0).value
def picture(self, out, at):
    count[0] += 1
    if count[0] > int(sys.argv[1]) and self._owner.encoder in sys.argv[3:]:
        {"crash": crash, "hang": lambda: time.sleep(60)}[sys.argv[2]]()
    real(self, out, at)
record_writer.Writer.picture = picture
recorder_helper.main()
"""


def sick(after, how, *encoders):
    argv = [sys.executable, "-c", SICK, str(after), how, *encoders]
    return partial(dvr_spare.SpareRecorderPipeline, argv=argv)


@pytest.fixture
def spare_only(make, monkeypatch):  # noqa: F811 - the fixture
    """Every record begins in the spare recorder, as after the own one failed."""
    monkeypatch.setattr(dvr_own, "_picker", own_encoder.Picker(None, names=["no-such-encoder"]))
    return make


def wait_started(runtime):
    fly(runtime, 0, 20)
    assert until(lambda: isinstance(runtime._pipeline, dvr_spare.SpareRecorderPipeline))
    assert until(lambda: caught_up(runtime._pipeline)), runtime._pipeline.error
    return runtime._pipeline


@pytest.mark.parametrize("encoder", own_encoder.spares())
def test_each_spare_encoder_that_is_here_writes_a_whole_file_and_a_cut_one_is_mended(tmp_path, encoder):
    """Also the last one, MPEG-4, whose clock and packets differ from H.264's."""
    if encoder in ("h264_nvenc", "h264_amf", "h264_qsv") and own_encoder.trial(encoder, 320, 180, 30, 1_000_000):
        return  # not on this PC
    app()
    over = []
    bad = [name for name in own_encoder.spares() if name != encoder]
    spare = dvr_spare.SpareRecorderPipeline(tmp_path / "a.mp4", over.append, bad=bad)
    spare.configure({"rate": 40, "quality": "high", "sound": "1"})
    spare.start()
    for number in range(80):
        frame = picture(number)
        frame.setStartTime(number * 25_000 + 7)
        assert spare.send(frame)
        spare.send_audio(bytes(2 * 1200), number * 25_000)
    assert until(lambda: caught_up(spare)), spare.error
    assert spare.encoder == encoder
    spare.stop()
    assert until(lambda: over) and over == [False] and spare.whole and spare.exit_code == 0
    found, times = numbers(tmp_path / "a.mp4")
    assert found == list(range(80)) and max(abs(t - n * 25_000) for n, t in enumerate(times)) <= 100
    with av.open(str(tmp_path / "a.mp4")) as file:
        assert file.streams.audio and abs(file.duration / 1e6 - 2.0) < 0.2


@pytest.mark.parametrize("encoder", own_encoder.spares())
def test_a_spare_encoder_takes_a_break_of_an_hour(tmp_path, encoder):
    """MPEG-4 refuses a picture over an hour after the one before: there the record's clock steps."""
    if encoder in ("h264_nvenc", "h264_amf", "h264_qsv") and own_encoder.trial(encoder, 320, 180, 30, 1_000_000):
        return  # not on this PC
    app()
    over, away = [], 3700
    bad = [name for name in own_encoder.spares() if name != encoder]
    spare = dvr_spare.SpareRecorderPipeline(tmp_path / "a.mp4", over.append, bad=bad)
    spare.configure({"rate": 40, "quality": "high", "sound": "1"})
    spare.start()
    for number in range(80):
        frame = picture(number)
        at = number * 25_000 + (away * 1_000_000 if number >= 40 else 0)
        frame.setStartTime(at)
        assert spare.send(frame)
        spare.send_audio(b"", at)
    assert until(lambda: caught_up(spare)), spare.error
    spare.stop()
    assert until(lambda: over) and over == [False] and spare.whole, spare.error
    found, times = numbers(tmp_path / "a.mp4")
    kept = min(away, own_encoder.GAP_S.get(encoder, away)) * 1_000_000
    assert found == list(range(80))
    assert all(abs(t - n * 25_000 - (kept if n >= 40 else 0)) <= 26_000 for n, t in enumerate(times))
    with av.open(str(tmp_path / "a.mp4")) as file:
        sound = file.streams.audio[0]
        assert abs(float(sound.duration * sound.time_base) - times[-1] / 1e6) < 0.2


def test_a_helper_that_crashes_leaves_the_station_the_video_and_the_controls_alone(spare_only, tmp_path):
    """The real thing: the helper reads a forbidden address in the middle of a record. Up to 2.1.53 the spare
    recorder ran in the station's process, and the same crash there was the end of the controls."""
    first, *rest = own_encoder.spares()
    runtime = spare_only(spare_factory=sick(60, "crash", first))
    beats, over = [], threading.Event()

    def controls():
        while not over.is_set():
            beats.append(time.perf_counter())
            time.sleep(0.01)

    threading.Thread(target=controls, daemon=True).start()
    assert runtime.start()
    broken = wait_started(runtime)
    shown = fly(runtime, 20, 180, step=0.02)
    over.set()
    assert len(shown) >= 175, "the video went on, every picture was looked at"
    assert until(lambda: broken.done) and broken.exit_code == (0xC0000005 if sys.platform == "win32" else -11)
    assert max(b - a for a, b in zip(beats, beats[1:])) < 0.25, "the controls never waited"
    assert runtime.recording and runtime._pipeline is not broken
    assert runtime.status == "Запис продовжується в новому файлі."
    second = runtime.current_path()
    assert until(lambda: caught_up(runtime._pipeline))
    assert (
        runtime._pipeline.encoder in rest
    )  # its helper says so once it runs: on a busy PC later than the last picture
    runtime.stop()
    assert until(lambda: runtime.canStart)
    assert "у двох файлах" in runtime.status
    path = tmp_path / "rec" / FIRST
    assert not crash_mp4.is_unfinished(path), "the cut file is mended after the record"
    before, after = numbers(path)[0], numbers(second)[0]
    assert before == list(range(len(before))) and len(before) >= 20, "what was recorded is readable"
    assert after == list(range(after[0], 200)), "and the record goes on to its end"
    lost = shown[after[0]] - shown[before[-1]]
    print("hole at the crash", lost / 1000, "ms")
    assert after[0] > before[-1] and lost < 1_500_000


def test_a_helper_killed_from_outside_or_hanging_is_replaced(spare_only, tmp_path, monkeypatch):
    monkeypatch.setattr(dvr_spare, "STUCK_S", 1.0)
    first, *rest = own_encoder.spares()
    runtime = spare_only(spare_factory=sick(40, "hang", first))
    assert runtime.start()
    stuck = wait_started(runtime)
    fly(runtime, 20, 150, step=0.02)
    assert until(lambda: stuck.done) and stuck._problem == "stuck" and runtime._pipeline is not stuck
    assert until(lambda: caught_up(runtime._pipeline))
    if len(rest) > 1:
        return  # which encoder is next depends on the PC
    runtime._pipeline._process.kill()  # the last one goes too: nothing is left, and the pilot is told
    fly(runtime, 170, 30, step=0.02)
    assert until(lambda: runtime.canStart) and not runtime.recording
    assert "перервано" in runtime.status and runtime.statusLevel == "error"


def test_a_helper_that_does_not_start_stops_the_record_and_says_so(spare_only, tmp_path):
    runtime = spare_only(
        spare_factory=partial(dvr_spare.SpareRecorderPipeline, argv=[str(tmp_path / "no-such-program")])
    )
    assert runtime.start()
    fly(runtime, 0, 40)
    assert until(lambda: runtime.canStart) and not runtime.recording
    assert runtime.statusLevel == "error" and "Не вдалося записати" in runtime.status and runtime.trouble
    assert list((tmp_path / "rec").iterdir()) == []


def test_a_slow_helper_gets_fewer_pictures_and_the_screen_never_waits(tmp_path, monkeypatch):
    app()
    monkeypatch.setattr(dvr_spare, "WAIT_FRAMES", 20)
    spare = dvr_spare.SpareRecorderPipeline(
        tmp_path / "a.mp4", lambda failed: None, argv=[sys.executable, "-c", "import time; time.sleep(30)"]
    )
    spare.start()
    frame, took, slowest = picture(1, 1920, 1080), 0, 0.0
    for _ in range(100):
        began = time.perf_counter()
        took += spare.send(frame)
        slowest = max(slowest, time.perf_counter() - began)
        time.sleep(0.001)
    assert took <= 23 and spare.dropped == 100 - took and slowest < 0.1
    began = time.perf_counter()
    spare.take_back(), spare.kill(), spare.stop()
    assert time.perf_counter() - began < 0.1
    assert until(lambda: spare.done, 5)


def test_what_waits_is_bounded_by_the_pcs_free_memory_and_shrinks_for_a_helper_that_stays_behind(monkeypatch):
    from types import SimpleNamespace

    from dvr_runtime import WaitingPipeline

    app()
    mb = 1024 * 1024
    for free, most in ((16_000, 512), (1_200, 300), (100, 64)):
        monkeypatch.setattr(dvr_spare.psutil, "virtual_memory", lambda free=free: SimpleNamespace(available=free * mb))
        assert dvr_spare.room() == most * mb
    picture_mb = dvr_own.frame_bytes(frame := picture(1, 1920, 1080)) / mb
    waiting = WaitingPipeline([], [], time.monotonic)
    assert sum(waiting.send(frame) for _ in range(100)) == int(64 // picture_mb), "also between two recorders"
    monkeypatch.setattr(dvr_spare, "room", lambda: 512 * mb)
    spare = dvr_spare.SpareRecorderPipeline("never-started", lambda failed: None)  # nobody takes them
    assert sum(spare.send(frame) for _ in range(300)) == int(512 // picture_mb)
    spare = dvr_spare.SpareRecorderPipeline("never-started", lambda failed: None)
    spare._since -= dvr_spare.CATCH_UP_S + 1
    assert sum(spare.send(frame) for _ in range(300)) == dvr_spare.STEADY_FRAMES


STATION = r"""
import sys, time
from PySide6.QtCore import QCoreApplication
import dvr_spare
from test_dvr_own import picture
app = QCoreApplication([])
spare = dvr_spare.SpareRecorderPipeline(sys.argv[1], print)
spare.configure({"rate": 40, "sound": "0"})
spare.start()
for number in range(1000):
    frame = picture(number); frame.setStartTime(number * 25_000); spare.send(frame)
    if spare._process and number % 20 == 0: print(spare._process.pid, spare._seen, flush=True)
    time.sleep(0.025)
"""


def test_the_helper_does_not_outlive_a_station_that_was_killed_and_the_file_gets_its_end(tmp_path):
    path, log = tmp_path / "a.mp4", tmp_path / "log.txt"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LOCALAPPDATA=str(tmp_path))
    with log.open("w") as out:
        station = subprocess.Popen([sys.executable, "-c", STATION, str(path)], cwd=HERE, env=env, stdout=out)
        try:
            rows = lambda: [line.split() for line in log.read_text().splitlines()]  # noqa: E731
            assert until(lambda: rows() and int(rows()[-1][-1]) > 60, 40), rows()
            helpers = psutil.Process(station.pid).children(recursive=True)
            assert int(rows()[-1][0]) in [p.pid for p in helpers]
        finally:
            for process in [station] if sys.platform != "win32" else [psutil.Process(station.pid)]:
                process.kill()
            station.wait()
    _, alive = psutil.wait_procs(helpers, timeout=10)
    assert not alive, "no orphan"
    assert not crash_mp4.is_unfinished(path)
    found = numbers(path)[0]
    assert found == list(range(len(found))) and len(found) >= 60, "also what the station had just sent"


def test_a_helper_that_hangs_ends_itself(tmp_path):
    """Its guard does not need Python: nobody has to kill it."""
    code = (
        "import recorder_helper, time; recorder_helper.HANG_S = recorder_helper.START_S = 1.0\n"
        "recorder_helper.Helper.run = lambda self: time.sleep(60)\nrecorder_helper.main()"
    )
    began = time.monotonic()
    done = subprocess.run([sys.executable, "-c", code], cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert done.returncode != 0 and time.monotonic() - began < 30


def test_the_station_has_no_qt_recorder_and_the_helper_no_qt():
    for path in HERE.glob("*.py"):
        if not path.name.startswith("test_"):
            assert "QMediaRecorder" not in path.read_text(encoding="utf-8"), path.name
    code = (
        "import sys, recorder_helper, record_writer, own_encoder, av; sys.exit(any('PySide' in m for m in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", code], cwd=HERE, timeout=60).returncode == 0
    assert dvr_runtime.OWN_RECORDER


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' priority classes")
def test_the_helper_stays_below_the_flying_station(tmp_path):
    import pc_priority

    flight = pc_priority.FlightPriority()
    flight.take()
    try:
        spare = dvr_spare.SpareRecorderPipeline(tmp_path / "a.mp4", lambda failed: None)
        spare.start()
        assert until(lambda: spare._ready)
        assert psutil.Process(spare._process.pid).nice() == psutil.NORMAL_PRIORITY_CLASS
        spare.stop()
        assert until(lambda: spare.done)
    finally:
        flight.give_back()


def test_the_picker_says_which_encoders_the_spare_recorder_must_not_try():
    tester = lambda name, *_: {"a": "slow", "b": "times", "c": ""}[name]  # noqa: E731
    picker = own_encoder.Picker(None, names=["a", "b", "c"], tester=tester)
    assert picker.warm(320, 180, 30, 1) == "c"
    picker.bad("d")
    assert picker.unfit() == {"b", "d"}
    assert own_encoder.spares(platform="win32") == ["h264_mf", "h264_nvenc", "h264_amf", "h264_qsv", "mpeg4"]
    assert own_encoder.spares({"h264_mf", "h264_nvenc"}, "win32") == ["h264_amf", "h264_qsv", "mpeg4"]


@pytest.mark.parametrize("kind", [dvr_own.OwnRecorderPipeline, dvr_spare.SpareRecorderPipeline])
def test_a_recorder_is_destroyed_on_the_screens_thread_only(tmp_path, monkeypatch, kind):
    """Destroyed on its own thread, as most were up to 2.1.53, it could take the station down with it (record_threads)."""
    monkeypatch.setattr(dvr_own, "_picker", own_encoder.Picker(None, names=["mpeg4"]))
    app()
    where = []
    was = gc.isenabled()  # conftest keeps it off for the suite: put back as it was, never simply on
    gc.disable()  # a ring of references would be freed by any thread: none may be left
    try:
        for turn in range(12 if kind is dvr_own.OwnRecorderPipeline else 3):
            over = []
            recorder = kind(tmp_path / f"{turn}.mp4", over.append)
            recorder.configure({"rate": 40, "sound": "0"})
            recorder.destroyed.connect(
                lambda *_: where.append(threading.get_ident()), Qt.ConnectionType.DirectConnection
            )
            recorder.start()
            for number in range(8):
                frame = picture(number)
                frame.setStartTime(number * 25_000)
                recorder.send(frame)
            recorder.stop()
            assert until(lambda: over)  # noqa: B023 - awaited at once
            assert (
                getattr(recorder, "_writer", None) is None
            ), "the encoder would be freed on the screen's thread: 40-60 ms"
            del recorder
            assert until(lambda: len(where) == turn + 1), "never destroyed"  # noqa: B023
    finally:
        if was:
            gc.enable()
    assert set(where) == {threading.get_ident()}
