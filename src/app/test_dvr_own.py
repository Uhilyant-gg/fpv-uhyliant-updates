"""The station's own recorder with real encoders: one file that opens after a crash (owner, 2026-12-24)."""

import errno
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import av
import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication, QSettings, QSize
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat

import crash_mp4
import dvr_join
import dvr_own
import own_encoder
from dvr_runtime import DvrRuntime, FineClock
from test_dvr_runtime import FakeSink

PF = QVideoFrameFormat.PixelFormat


def app():
    return QCoreApplication.instance() or QCoreApplication([])


def until(condition, seconds=20.0):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        app().processEvents()
        time.sleep(0.005)
    return condition()


def picture(number, width=320, height=180, kind=PF.Format_YUV420P):
    """A picture that carries its number: ten wide bars, dark or bright, and a slow gradient under them."""
    frame = QVideoFrame(QVideoFrameFormat(QSize(width, height), kind))
    assert frame.map(QVideoFrame.MapMode.WriteOnly)
    for plane in range(frame.planeCount()):
        np.frombuffer(frame.bits(plane), np.uint8)[:] = 128
    line = frame.bytesPerLine(0)
    luma = np.frombuffer(frame.bits(0), np.uint8)[: line * height].reshape(height, line)
    for bit in range(10):
        luma[: height // 2, bit * width // 10 : (bit + 1) * width // 10] = 220 if number >> bit & 1 else 30
    frame.unmap()
    return frame


def numbers(path):
    """(the numbers of the pictures, their times in µs) of a file, decoded."""
    found, times = [], []
    with av.open(str(path)) as file:
        for packet in file.demux(video=0):
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                continue  # the last picture of a cut file
            for frame in frames:
                row = frame.to_ndarray(format="gray")[frame.height // 4]
                found.append(sum(int(row[(2 * b + 1) * frame.width // 20] > 125) << b for b in range(10)))
                times.append(round(float(frame.pts * frame.time_base) * 1_000_000))
    return found, times


@pytest.fixture
def make(tmp_path, monkeypatch):
    """A runtime with the real own recorder and the real spare one (its helper is a process of its own)."""
    app()
    monkeypatch.setattr(dvr_own, "_picker", own_encoder.Picker(tmp_path / "encoders.json"))
    monkeypatch.setattr(dvr_own, "STOP_S", 1.0)
    built = []

    def build(**kwargs):
        runtime = DvrRuntime(
            settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat),
            own_factory=dvr_own.OwnRecorderPipeline,
            now=lambda: datetime(2026, 12, 24, 12, 0, 0),
            default_folder=str(tmp_path / "rec"),
            disk=lambda job: job(),
            join_worker=lambda job: job(),
            **kwargs,
        )
        runtime.sink = FakeSink()
        runtime.setVideoSink(runtime.sink)
        runtime.setVideoAvailable(True)
        built.append(runtime)
        return runtime

    yield build
    for runtime in built:
        runtime._timer.stop()
        runtime._closed = True


def fly(runtime, first, count, step=0.01, **kwargs):
    """Show pictures; returns {number: its time on the record's clock}."""
    shown = {}
    for number in range(first, first + count):
        before = runtime._frames
        runtime.sink.videoFrameChanged.emit(picture(number, **kwargs))
        if runtime._frames > before:
            shown[number] = runtime._last_sent_us
        app().processEvents()
        time.sleep(step)
    return shown


def caught_up(spare):
    """The spare recorder's helper has every picture it was given (its encoder may still hold the newest)."""
    return spare._ready and not spare._line and spare._sent == spare._seen


def test_every_picture_is_in_the_one_file_once_at_its_time_also_when_the_size_changes(make, tmp_path):
    runtime = make()
    assert runtime.start()
    final = tmp_path / "rec" / "FPV_2026-12-24_12-00-00.mp4"
    assert runtime.current_path() == final
    shown = fly(runtime, 0, 60)
    shown.update(fly(runtime, 60, 40, width=640, height=360))
    shown.update(fly(runtime, 100, 30, kind=PF.Format_NV12))
    runtime.shutdown()
    assert [p.name for p in final.parent.iterdir()] == [final.name], "one file, no parts folder"
    found, times = numbers(final)
    assert found == list(shown) == list(range(130))
    assert max(abs(a - b) for a, b in zip(times, shown.values())) <= 100
    assert not crash_mp4.is_unfinished(final), "an ordinary MP4"
    assert runtime.status == "Запис збережено: " + final.name and runtime._unjoined() == []
    with av.open(str(final)) as file:
        assert (file.streams.video[0].width, file.streams.video[0].height) == (320, 180)
        assert abs(file.duration / 1e6 - times[-1] / 1e6) < 0.2


CHILD = r"""
import sys, time
from pathlib import Path
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtMultimedia import QVideoSink
import dvr_own, own_encoder
from dvr_runtime import DvrRuntime
from test_dvr_own import picture
app = QGuiApplication(sys.argv)
tmp = Path(sys.argv[1])
dvr_own._picker = own_encoder.Picker(None)
runtime = DvrRuntime(settings=QSettings(str(tmp / "s.ini"), QSettings.IniFormat), default_folder=str(tmp / "rec"))
sink = QVideoSink(); runtime.setVideoSink(sink); runtime.setVideoAvailable(True)
n = [0]
def push():
    before = runtime._frames
    sink.setVideoFrame(picture(n[0] % 1024))
    if n[0] == 40:
        runtime.start()
    if runtime._frames > before:
        print(n[0], runtime._last_sent_us, flush=True)
    n[0] += 1
timer = QTimer(); timer.timeout.connect(push); timer.start(25)
app.exec()
"""


@pytest.mark.flaky(reruns=1)
@pytest.mark.parametrize("seconds", (2.6, 5.2))
def test_a_hard_kill_loses_two_seconds_at_most_and_the_next_start_finishes_the_file(make, tmp_path, seconds):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LOCALAPPDATA=str(tmp_path), PYTHONIOENCODING="utf-8")
    log, errors = tmp_path / "taken.txt", tmp_path / "errors.txt"
    with log.open("w") as out, errors.open("w") as err:
        child = subprocess.Popen(
            [sys.executable, "-c", CHILD, str(tmp_path)],
            cwd=Path(__file__).resolve().parent,
            env=env,
            stdout=out,
            stderr=err,
        )
        try:
            begun = until(lambda: log.stat().st_size > 0 or child.poll() is not None, 40)
            assert begun and child.poll() is None, errors.read_text(errors="replace")
            time.sleep(seconds)
        finally:
            child.kill()  # TerminateProcess / SIGKILL: nothing is closed
            child.wait()
    rows = [line.split() for line in log.read_text().splitlines() if len(line.split()) == 2]
    taken = [(int(n) % 1024, int(at)) for n, at in rows]
    files = list((tmp_path / "rec").iterdir())
    assert len(files) == 1 and files[0].suffix == ".mp4", files
    assert crash_mp4.is_unfinished(files[0])
    found, times = numbers(files[0])
    assert found == [n for n, _ in taken][: len(found)], "every picture up to the cut, once"
    lost = (taken[-1][1] - times[-1]) / 1_000_000
    print("lost", round(lost, 2), "s of", round(taken[-1][1] / 1e6, 2))
    assert lost <= 2.0
    runtime = make()  # the next start
    runtime.joinLeftovers()
    assert not crash_mp4.is_unfinished(files[0])
    assert numbers(files[0])[0] == found, "nothing lost by finishing it"
    assert "що обірвався, збережено" in runtime.status and list((tmp_path / "rec").iterdir()) == files


def on_its_own_thread(job):
    """Encoders run on threads of their own, as in the station. The tests' main thread will not do on Windows: once a test
    before made a QGuiApplication there, Windows' encoder refuses it («COM must not be in STA mode», run 52389773927)."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(job).result()


@pytest.fixture(scope="module")
def cut_record(tmp_path_factory):
    """The bytes of a record that was never closed: 100 pictures, 25 ms apart, a fragment every half a second."""
    return on_its_own_thread(lambda: unfinished_record(tmp_path_factory.mktemp("record")))


def unfinished_record(folder, away_us=0, away_from=95):
    disk = crash_mp4.DiskFile(folder / "a.mp4")
    out = crash_mp4.open_output(av, disk)
    name = next(iter(own_encoder.Picker(None).names(320, 180, 30, 1_000_000)))
    video = out.add_stream(name, rate=40)
    context = own_encoder.prepare(video.codec_context, name, 320, 180, 40, 1_000_000)
    video.time_base = own_encoder.US
    context.open()
    packets = []
    for number in range(100):
        frame = dvr_own.to_av(av, np, picture(number))
        frame.pts, frame.time_base = number * 25_000 + (away_us if number >= away_from else 0), own_encoder.US
        packets += context.encode(frame)
    for packet in packets + context.encode(None):
        packet.stream = video
        out.mux(packet)
    assert disk.finish(10)
    data = (folder / "a.mp4").read_bytes()
    boxes, at = [], 0
    while at < len(data):
        size = int.from_bytes(data[at : at + 4], "big")
        boxes.append((data[at + 4 : at + 8], at, size))
        at += size
    return data, [(at, size) for kind, at, size in boxes if kind == b"moof"]


@pytest.mark.parametrize("zeroes", (0, 70_000))
@pytest.mark.parametrize(
    "place", ("in the index's head", "in the index", "after the index", "in the pictures", "between")
)
def test_a_file_cut_anywhere_or_ending_in_zeroes_is_mended(cut_record, tmp_path, place, zeroes):
    """A power cut: the file ends in the middle of a picture or of an index, or its last blocks were never written."""
    data, fragments = cut_record
    assert len(fragments) >= 4
    path = tmp_path / "FPV_a.mp4"
    for whole in (1, 2, 3):  # fragments before the cut one
        at, size = fragments[whole]
        pictures = int.from_bytes(data[at + size : at + size + 4], "big")
        end = {
            "in the index's head": at + 5,
            "in the index": at + size // 2,
            "after the index": at + size,
            "in the pictures": at + size + pictures // 2,
            "between": at,
        }[place]
        path.write_bytes(data[:end] + bytes(zeroes))
        os.utime(path, (1_700_000_000, 1_700_000_000))
        result = dvr_join.join(path)
        assert result.ok, (whole, result)
        found, times = numbers(path)
        assert found == list(range(len(found))) and len(found) >= whole * 19, (whole, len(found))
        assert times == [n * 25_000 for n in found]
        assert path.stat().st_mtime == 1_700_000_000, "the time of the flight, not of the mending"
        assert dvr_join.join(path).status == "whole" and list(tmp_path.iterdir()) == [path]


def test_without_room_the_cut_file_stays_as_it_was(tmp_path):
    path = tmp_path / "a.mp4"
    path.write_bytes(b"\0\0\0\x1cftyp" + bytes(20) + b"\0\0\0\x08free\0\0\0\x08free\0\0\0\x10moov" + bytes(500))
    before = path.read_bytes()
    assert crash_mp4.is_unfinished(path)
    assert dvr_join.join(path, free=lambda _: 100).status == "no-space"
    assert dvr_join.join(path, free=lambda _: None).status in ("failed", "empty")
    assert path.read_bytes() == before and list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(
    "away_from, reached", ((95, 95), (75, 95)), ids=("nothing after it on the disk", "half a second after it")
)
def test_a_cut_soon_after_a_long_break_is_mended_too(tmp_path, away_from, reached):
    """The picture before the break is as long as the break: that was taken for a damaged copy. The last pictures, under
    half a second, were still waiting for their fragment and are not in the file, as in every cut."""
    away = 600_000_000
    data, _ = on_its_own_thread(lambda: unfinished_record(tmp_path, away_us=away, away_from=away_from))
    path = tmp_path / "a.mp4"
    path.write_bytes(data)
    before, _ = numbers(path)
    assert before == list(range(len(before))) and len(before) >= reached
    assert dvr_join.join(path).status == "done"
    found, times = numbers(path)
    assert found == before and times == [n * 25_000 + (away if n >= away_from else 0) for n in found]


@pytest.mark.parametrize("ends", (True, False), ids=("finished meanwhile", "grows"))
def test_a_file_another_station_writes_is_left_alone(tmp_path, monkeypatch, ends):
    """The installed and the trial station share the Videos folder. A record finished between the copy and the replace
    became the short copy: 600 pictures -> 255 (audit 2026-12-31)."""
    path = tmp_path / "FPV_a.mp4"
    data, _ = on_its_own_thread(lambda: unfinished_record(tmp_path))
    path.write_bytes(data)
    later = (b"\0\0\0\x1cftyp" + bytes(500)) if ends else data + bytes(9)
    real = crash_mp4._copy_whole

    def copy(*args):
        result = real(*args)
        path.write_bytes(later)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(crash_mp4, "_copy_whole", copy)
        assert dvr_join.join(path).status == "busy"
    assert path.read_bytes() == later and not list(tmp_path.glob("*.tmp"))


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows tells that a file is open")
def test_a_file_that_is_open_elsewhere_is_not_even_copied(tmp_path, monkeypatch):
    data, _ = on_its_own_thread(lambda: unfinished_record(tmp_path))
    path = tmp_path / "FPV_a.mp4"
    with open(path, "wb") as other:
        other.write(data)
        other.flush()
        with monkeypatch.context() as patch:
            patch.setattr(crash_mp4, "_copy_whole", lambda *_: pytest.fail("copied"))
            assert dvr_join.join(path).status == "busy"
    assert dvr_join.join(path).ok, "the other station is gone: its cut file is mended"


def loud_at(path, after_s):
    """When the sound after ``after_s`` is first loud (seconds), and the longest step between two sound packets."""
    with av.open(str(path)) as file:
        track = file.streams.audio[0]
        packets = [p for p in file.demux(track) if p.pts is not None]
        steps = [float((b.pts - a.pts) * track.time_base) for a, b in zip(packets, packets[1:])]
        assert min(steps) > 0
        for packet in packets:
            if packet.pts * track.time_base < after_s:
                continue
            for frame in packet.decode():
                wave = np.abs(frame.to_ndarray().reshape(-1))
                if wave.max() > 0.1:
                    return float(frame.pts * frame.time_base) + int(np.argmax(wave > 0.1)) / 48000, max(steps)
    return None, max(steps)


TONE = (np.sin(np.arange(960) * 2 * np.pi * 1000 / 48000) * 20000).astype("<i2").tobytes()


@pytest.mark.parametrize("away", (45, 180, 300, 900, 3600, 7 * 3600))
def test_a_long_break_in_the_video_stays_in_one_file_with_the_sound_in_step(make, tmp_path, away):
    """Audit 2026-12-31: the silence of the whole break went into the line at once, the pictures waited behind it, and a
    healthy encoder was given up as too slow: a second file, lost pictures."""
    clock, shift = FineClock(), [0.0]
    runtime = make(clock=lambda: clock() + shift[0])
    assert on_its_own_thread(lambda: dvr_own.picker().warm(320, 180, 60, 12_000_000))
    assert runtime.start()
    shown = fly(runtime, 0, 40)
    shift[0] += away
    began = time.perf_counter()
    shown.update(fly(runtime, 40, 1))
    assert time.perf_counter() - began < 0.2, "the screen's thread does not make the silence"
    shown.update(fly(runtime, 41, 60))
    heard = runtime._last_sent_us / 1e6
    base = runtime._first_frame_us / 1e6
    for piece in range(15):
        runtime.pushAudio(TONE, base + heard + 0.02 * (piece + 1) - 0.3 + 0.001)
    shown.update(fly(runtime, 101, 60))
    runtime.shutdown()
    files = list((tmp_path / "rec").iterdir())
    assert len(files) == 1 and runtime._spares == 0 and runtime.status == "Запис збережено: " + files[0].name
    assert not crash_mp4.is_unfinished(files[0])
    found, times = numbers(files[0])
    assert found == list(range(161)) == list(shown)
    kept = min(away, crash_mp4.GAP_MAX_S)  # longer than the file can say: the clock steps, pictures and sound together
    cut = shown[40] - shown[39] - kept * 1e6 if kept < away else 0
    for number, at in enumerate(times):
        # FFmpeg may close its fragment before the last picture of the break came: that one stands a frame's length off.
        assert abs(at - (shown[number] - (cut if number >= 40 else 0))) <= (17_000 if number == 39 else 100), number
    tone, step = loud_at(files[0], times[40] / 1e6 + 0.1)
    assert tone is not None and abs(tone - (heard - 0.3 - cut / 1e6)) < 0.2, (tone, heard)
    if away <= 60:
        assert step < 0.03, "the sound's track has no holes"


class Owner:
    """What a Writer asks of its recorder."""

    came_out = staticmethod(lambda at: True)

    def __init__(self, path, name=None):
        self._options, self._disk = {"rate": 50}, crash_mp4.DiskFile(path)
        self._picker = (
            own_encoder.Picker(None, names=[name], tester=lambda *a: "") if name else own_encoder.Picker(None)
        )


@pytest.mark.parametrize("away", (900, 7200))
def test_a_crash_soon_after_a_long_break_keeps_the_pictures(tmp_path, away):
    """FFmpeg holds the pictures until the sound has caught up: with hours of silence to write, seconds of flight were
    only in memory (review of PR 1073: 9 s lost after an hour's break)."""
    import record_writer

    owner = Owner(tmp_path / "a.mp4")

    def job():
        writer = record_writer.Writer(owner, av, np, dvr_own.to_av(av, np, picture(0)), 0)
        for number in range(300):  # 2 s, the break, 4 s; one turn of silence with each picture and each piece of sound
            at = number * 20_000 + (away * 1_000_000 if number >= 100 else 0)
            writer.picture(dvr_own.to_av(av, np, picture(number)), at)
            writer.sound(TONE, at)
        assert not writer.behind
        for _ in range(100):
            if not owner._disk._waiting:
                break
            time.sleep(0.02)
        data = (tmp_path / "a.mp4").read_bytes()
        writer.close()
        return data

    data = on_its_own_thread(job)
    assert owner._disk.finish(10)
    cut = tmp_path / "cut.mp4"
    cut.write_bytes(data)
    assert dvr_join.join(cut).ok
    found, times = numbers(cut)
    assert found == list(range(len(found))) and len(found) >= 240, len(found)
    assert abs(times[-1] - ((len(found) - 1) * 20_000 + away * 1_000_000)) < 100


@pytest.mark.parametrize("name, away", (("mpeg4", 3600), (None, 7 * 3600)))
def test_sound_that_returns_before_the_picture_after_a_very_long_break_goes_on(tmp_path, name, away):
    """The sound counted the whole break, the picture then stepped the clock back: no sound for the difference (review of
    PR 1073: 10 min to an hour)."""
    import record_writer

    owner = Owner(tmp_path / "a.mp4", name)

    def job():
        writer = record_writer.Writer(owner, av, np, dvr_own.to_av(av, np, picture(0)), 0)
        for number in range(50):
            writer.picture(dvr_own.to_av(av, np, picture(number)), number * 20_000)
            writer.sound(TONE if number < 40 else bytes(1920), number * 20_000)
        for number in range(50, 200):  # the sound is back 1 s before the picture; loud from picture 150 on
            at = number * 20_000 + away * 1_000_000
            writer.sound(TONE if number >= 150 else bytes(1920), at)
            if number >= 100:
                writer.picture(dvr_own.to_av(av, np, picture(number)), at)
        return writer.close()

    assert on_its_own_thread(job) and owner._disk.finish(10)
    found, times = numbers(tmp_path / "a.mp4")
    assert found == [*range(50), *range(100, 200)]
    tone, _ = loud_at(tmp_path / "a.mp4", times[50] / 1e6 - 0.5)
    assert tone is not None and abs(tone - times[100] / 1e6) < 0.1, (tone, times[100])


@pytest.mark.parametrize("step", (8_300, 33_300))
def test_an_encoder_that_holds_pictures_keeps_their_times_before_a_break(tmp_path, monkeypatch, step):
    """Main red 2026-12-31: Windows' own encoder gives a picture out some pictures later. The silence of a break closed the
    fragments meanwhile, and FFmpeg guessed the length of each one's last picture: up to 25 ms off."""
    from types import SimpleNamespace

    import record_writer

    real, held, holds = record_writer.Writer._put, [], [10]

    def put(writer, packets):
        held.extend(packets)
        ready = max(0, len(held) - holds[0])
        out, held[:] = held[:ready], held[ready:]
        real(writer, out)

    monkeypatch.setattr(record_writer.Writer, "_put", put)
    disk = crash_mp4.DiskFile(tmp_path / "a.mp4")
    owner = SimpleNamespace(
        _options={"rate": 60}, _disk=disk, _picker=own_encoder.Picker(None), came_out=lambda at: True
    )

    def job():
        writer, at, given = record_writer.Writer(owner, av, np, dvr_own.to_av(av, np, picture(0)), 0), 0, []
        for number in range(160):
            if (
                number
            ):  # the first picture is the record's zero, as in the station (PyAV 18 rounds another start to 1 ms)
                at += 180_000_000 if number == 90 else step
            writer.picture(dvr_own.to_av(av, np, picture(number)), at)
            if number != 90:
                writer.sound(bytes(2 * (step * 48 // 1000)), at)
            given.append(at)
        holds[0] = 0
        return writer.close() and given

    given = on_its_own_thread(job)
    assert given and disk.finish(10)
    found, times = numbers(tmp_path / "a.mp4")
    assert found == list(range(160))
    assert {n: a - b for n, (a, b) in enumerate(zip(times, given)) if abs(a - b) > 100} == {}


def test_the_rescuer_and_the_recorder_never_meet_in_the_sounds_encoder(tmp_path):
    """The stop came while an hour of silence was still being written: a second thread in the same encoder took the whole
    program down (found while this was repaired)."""
    from types import SimpleNamespace

    import record_writer

    disk = crash_mp4.DiskFile(tmp_path / "a.mp4")
    names = own_encoder.Picker(None)
    owner = SimpleNamespace(_options={"rate": 60}, _disk=disk, _picker=names, came_out=lambda at: True)

    def job():
        writer = record_writer.Writer(owner, av, np, dvr_own.to_av(av, np, picture(0)), 0)
        for number in range(40):
            writer.picture(dvr_own.to_av(av, np, picture(number)), number * 20_000)
        encodes, real = [], writer._piece

        def piece(pcm):
            encodes.append(1)
            assert len(encodes) == 1, "two at once"
            real(pcm)
            encodes.pop()

        writer._piece = piece
        writer.sound(b"", 3_600_000_000)
        with writer._ears, ThreadPoolExecutor(1) as rescuer:  # the recorder's thread is inside
            assert rescuer.submit(writer.close, False).result(10)
        writer.catch_up()  # and goes on: the file takes no more
        writer._copy_silence(1)  # each way into the file, whichever the clock let catch_up() take
        real(bytes(2 * record_writer.SOUND_PIECE))
        writer.picture(dvr_own.to_av(av, np, picture(40)), 800_000)
        writer.sound(b"\1\0" * 4800, 3_601_000_000)
        writer._put(writer._context.encode(None))
        assert not writer.close(False), "the rescuer did it"
        return writer._shut

    assert on_its_own_thread(job) and disk.finish(10)
    found = numbers(tmp_path / "a.mp4")[0]
    assert found == list(range(len(found))) and len(found) >= 30, "all but those still inside the picture encoder"
    assert not crash_mp4.is_unfinished(tmp_path / "a.mp4")


def broken(monkeypatch, after, how):
    real, count = dvr_own._Writer.picture, [0]

    def picture_(self, frame, at):
        count[0] += 1
        if count[0] > after:
            how()
        real(self, frame, at)

    monkeypatch.setattr(dvr_own._Writer, "picture", picture_)


def dies():
    raise RuntimeError("the driver is gone")


@pytest.mark.parametrize("why", ("dies", "slow", "hangs"))
def test_an_encoder_that_fails_in_flight_hands_the_record_to_the_spare_one_without_a_lost_picture(
    make, tmp_path, monkeypatch, why
):
    found = on_its_own_thread(lambda: dvr_own.picker().warm(320, 180, 120, 12_000_000))
    assert found, "found before REC, as the station does"
    monkeypatch.setattr(dvr_own, "WAIT_FRAMES", 30)
    monkeypatch.setattr(dvr_own, "STUCK_S", 0.4)
    how = {"dies": dies, "slow": lambda: time.sleep(0.12), "hangs": lambda: time.sleep(6)}[why]
    broken(monkeypatch, 40, how)
    runtime = make()
    assert runtime.start()
    shown = fly(runtime, 0, 130)
    assert runtime.recording and runtime.status == "Запис продовжується в новому файлі.", "REC never went off"
    assert len(shown) == 130, "every picture was taken"
    until(lambda: not runtime._closing)
    first = tmp_path / "rec" / "FPV_2026-12-24_12-00-00.mp4"
    found, times = numbers(first)
    assert found == list(range(len(found))) and len(found) >= 20
    assert not crash_mp4.is_unfinished(first), "also with an encoder that hangs the file gets its end"
    second = runtime.current_path()
    assert until(lambda: caught_up(runtime._pipeline))
    runtime.stop()
    until(lambda: runtime.canStart)
    rest, later = numbers(second)
    assert rest == list(range(len(found), 130)), "from the first picture not in the file: none lost, none twice"
    want = [shown[n] - shown[rest[0]] for n in rest]
    assert max(abs(a - b) for a, b in zip(later, want)) <= 100, "each at its time"
    assert runtime.status == f"Запис збережено у двох файлах: {first.name} і {second.name}"


def test_an_encoder_that_hangs_at_the_stop_does_not_hold_the_station(make, tmp_path, monkeypatch):
    runtime = make()
    assert runtime.start()
    broken(monkeypatch, 60, lambda: time.sleep(8))
    fly(runtime, 0, 65)
    began = time.monotonic()
    runtime.shutdown()
    assert time.monotonic() - began < 5 and not runtime._finishing
    path = next((tmp_path / "rec").glob("*.mp4"))
    assert numbers(path)[0] == list(range(len(numbers(path)[0]))) and len(numbers(path)[0]) > 40
    assert not crash_mp4.is_unfinished(path)


def test_when_no_encoder_opens_the_whole_record_is_the_spare_ones(make, tmp_path, monkeypatch):
    monkeypatch.setattr(dvr_own, "_picker", own_encoder.Picker(None, names=["no-such-encoder"]))
    runtime = make()
    assert runtime.start()
    fly(runtime, 0, 60)
    assert runtime.current_path().name == "FPV_2026-12-24_12-00-00.mp4" and runtime.status == ""
    assert until(lambda: caught_up(runtime._pipeline))
    runtime.stop()
    until(lambda: runtime.canStart)
    assert numbers(tmp_path / "rec" / "FPV_2026-12-24_12-00-00.mp4")[0] == list(range(60)), "from the first picture"
    assert runtime.status == "Запис збережено: FPV_2026-12-24_12-00-00.mp4"


def test_a_disk_that_fills_up_moves_the_record_to_the_spare_folder(make, tmp_path, monkeypatch):
    class Full:
        def __init__(self, file):
            self.file, self.left = file, 1

        def write(self, data):
            if not self.left:
                raise OSError(errno.ENOSPC, "full")
            self.left -= 1
            return self.file.write(data)

        def __getattr__(self, name):
            return getattr(self.file, name)

    spare = tmp_path / "spare"

    def disk(path):
        full = spare not in Path(path).parents
        return crash_mp4.DiskFile(path, opener=lambda p: Full(open(p, "wb", buffering=0)) if full else open(p, "wb"))

    runtime = make(fallbacks=[str(tmp_path / "rec"), str(spare)])
    runtime._own_factory = lambda path, done: dvr_own.OwnRecorderPipeline(path, done, disk_factory=disk)
    assert runtime.start()
    fly(runtime, 0, 200)
    assert runtime.recording and runtime.current_path().parent == spare, runtime.status
    assert "запасній папці" in runtime.status
    runtime.shutdown()
    assert len(numbers(next(spare.glob("*.mp4")))[0]) > 30


@pytest.mark.parametrize("recorder", ("own", "spare"))
def test_a_recording_is_never_written_over_whatever_the_disk_said_of_its_name(make, tmp_path, monkeypatch, recorder):
    """Third review of PR 1086: one wrong «no such file» at the split of 4 GB, and the new file began over the one being
    recorded."""
    import dvr_runtime
    import dvr_spare

    runtime = make()
    if recorder == "spare":
        runtime._own_factory = dvr_spare.SpareRecorderPipeline
    assert runtime.start()
    fly(runtime, 0, 60)
    first, live = runtime._pipeline, runtime.current_path()
    assert until(lambda: live.exists() and live.stat().st_size)
    real = Path.exists
    monkeypatch.setattr(Path, "exists", lambda self, **kwargs: self != live and real(self, **kwargs))
    monkeypatch.setattr(dvr_runtime, "FILE_LIMIT", 1)
    monkeypatch.setattr(dvr_runtime, "_on_fat", lambda folder: runtime._parts == 1)
    runtime._look_size()
    assert until(lambda: runtime._parts == 2)
    fly(runtime, 60, 100)
    second = live.with_name(live.stem + "_2.mp4")
    assert until(lambda: second.exists() and second.stat().st_size)
    runtime._tick()
    assert runtime.current_path() == second, "the station knows the name it got"
    runtime.stop()
    assert until(lambda: runtime.canStart)
    assert until(lambda: first.done)
    found = numbers(live)[0]
    assert found == list(range(60)), "the file before is whole"
    assert numbers(second)[0][-1] == 159
    assert runtime.status == "Запис збережено частинами (2): " + f"{live.name}, {second.name}"


def test_camera_twos_file_is_not_written_over_either(tmp_path):
    import dvr

    there = tmp_path / "f_thermal.mp4"
    there.write_bytes(b"another flight")
    disk = crash_mp4.DiskFile(there)
    disk.write(b"pictures")
    assert disk.finish(5) and not disk.problem
    assert there.read_bytes() == b"another flight"
    assert disk.path.name == "f_thermal_2.mp4" and disk.path.read_bytes() == b"pictures"
    assert dvr.belongs_to(disk.path, [tmp_path / "f.mp4"]), "still beside its main record in the list"


@pytest.mark.parametrize("kind", list(dvr_own.LAYOUTS), ids=lambda k: k.name)
def test_every_picture_format_becomes_the_same_picture(kind):
    frame = QVideoFrame(QVideoFrameFormat(QSize(322, 182), kind))
    assert frame.map(QVideoFrame.MapMode.WriteOnly)
    grey = {PF.Format_UYVY: (128, 200), PF.Format_YUYV: (200, 128)}.get(kind, (200,))
    for plane in range(frame.planeCount()):
        data = np.frombuffer(frame.bits(plane), np.uint8)
        data[:] = np.resize(np.array(grey if plane == 0 else (128,), np.uint8), len(data))
    frame.unmap()
    made = dvr_own.to_av(av, np, frame).reformat(320, 180, format="gray").to_ndarray()
    assert made.shape == (180, 320) and made.min() >= 170 and made.max() <= 235


def test_the_composed_flight_screen_is_recorded_too(make, tmp_path):
    from PySide6.QtGui import QColor, QImage

    runtime = make()
    assert runtime.setOption("content", "screen") and runtime.setOption("sound", "0")
    assert runtime.start()
    image = QImage(321, 181, QImage.Format_RGB32)  # a window's odd size
    image.fill(QColor(200, 40, 40))
    for _ in range(40):
        runtime.pushImage(image)
        time.sleep(0.01)
    runtime.shutdown()
    with av.open(str(next((tmp_path / "rec").glob("*.mp4")))) as file:
        frames = list(file.decode(video=0))
        assert len(frames) == 40 and not file.streams.audio
        made = frames[20].reformat(format="rgb24", src_colorspace="ITU709").to_ndarray()[90, 160]
    assert np.abs(made.astype(int) - (200, 40, 40)).max() <= 12, made


def feed_thermal(recorder, clock):
    """75 pictures of a real H.265 stream; ``clock(number)``: (came at, the camera's own time), seconds."""
    encoder = av.CodecContext.create("libx265", "w")
    encoder.width, encoder.height, encoder.pix_fmt = 256, 192, "yuv420p"
    encoder.time_base, encoder.framerate = own_encoder.US, 25
    encoder.options = {"preset": "ultrafast", "x265-params": "bframes=0:keyint=25:repeat-headers=1:log-level=none"}
    packets, seq = [], 0
    for number in range(75):
        frame = av.VideoFrame.from_ndarray(np.full((288, 256), 60 + number, np.uint8), format="yuv420p")
        frame.pts = number * 40_000
        packets += encoder.encode(frame)
    packets += encoder.encode(None)
    for number, packet in enumerate(packets):
        at, own = clock(number)
        nals = [n.strip(b"\0") for n in bytes(packet).replace(b"\0\0\0\1", b"\0\0\1").split(b"\0\0\1") if n]
        for index, nal in enumerate(nals):
            marker = 0x80 if index == len(nals) - 1 else 0
            head = (
                bytes([0x80, marker | 99]) + seq.to_bytes(2, "big") + round(own * 90000).to_bytes(4, "big") + bytes(4)
            )
            recorder.feed(head + nal, at)
            seq += 1


@pytest.mark.parametrize("away_min", (45, 9 * 60))
@pytest.mark.parametrize("first", (1, 25), ids=("came late", "was away"))
def test_a_very_long_gap_does_not_ruin_the_rest_of_the_thermal_file(tmp_path, first, away_min):
    """Review of PR 1020: a picture's length must fit in 31 bits of the track's clock. Longer, and every later picture
    stood one tick after the one before: the rest of the file was a flash."""
    from camera_thermal import GAP_MAX_S, ThermalRecorder

    recorder = ThermalRecorder(tmp_path / "c_thermal.mp4", zero=lambda: 50.0)
    away = away_min * 60
    feed_thermal(recorder, lambda n: (50 + n * 0.04 + (away if n >= first else 0), 20 + n * 0.04))
    assert until(lambda: recorder.frames == 75)
    time.sleep(0.3)
    cut = tmp_path / "cut.mp4"
    cut.write_bytes((tmp_path / "c_thermal.mp4").read_bytes())
    recorder.stop(wait_s=5)
    shown = min(away, GAP_MAX_S)  # longer than the file can say: the gap is shorter, the pictures go on evenly
    assert dvr_join.join(cut).ok
    for path, least in ((tmp_path / "c_thermal.mp4", 75), (cut, 55)):
        _, times = numbers(path)
        assert recorder.error == "" and len(times) >= least
        for number, us in enumerate(times):
            assert abs(us / 1e6 - number * 0.04 - (shown if number >= first else 0)) < 0.05, (path.name, number, us)


def test_the_thermal_file_keeps_the_time_the_camera_was_away(tmp_path):
    """Trial 2.1.54-rc1: 126 s without the camera were missing from its file. Through the real writer."""
    from camera_thermal import ThermalRecorder

    recorder = ThermalRecorder(tmp_path / "b_thermal.mp4", zero=lambda: 49.0)
    away = 126  # after 25 pictures the camera starts again, its clock with it
    feed_thermal(
        recorder, lambda n: (50 + n * 0.04, 900 + n * 0.04) if n < 25 else (50 + away + n * 0.04, 20 + n * 0.04)
    )
    recorder.stop(wait_s=5)
    _, times = numbers(tmp_path / "b_thermal.mp4")
    assert recorder.error == "" and len(times) == 75
    for number, us in enumerate(times[1:], 1):
        assert abs(us / 1e6 - (1 + number * 0.04 + (away if number >= 25 else 0))) < 0.01, (number, us)


def test_the_thermal_file_is_whole_after_a_crash_too(tmp_path):
    """The camera's own H.265 as it came, through the real writer: the file is read while it is still being written."""
    from camera_thermal import ThermalRecorder

    recorder = ThermalRecorder(tmp_path / "a_thermal.mp4")
    feed_thermal(recorder, lambda n: (50 + n * 0.04, n * 0.04))
    path = tmp_path / "a_thermal.mp4"
    assert until(lambda: path.exists() and path.stat().st_size > 0 and recorder.frames == 75)
    time.sleep(0.3)
    cut = tmp_path / "cut.mp4"
    cut.write_bytes(path.read_bytes())
    recorder.stop(wait_s=5)
    assert recorder.error == "" and not crash_mp4.is_unfinished(path) and len(numbers(path)[0]) == 75
    assert crash_mp4.is_unfinished(cut) and len(numbers(cut)[0]) >= 55
    assert dvr_join.join(cut).ok and len(numbers(cut)[0]) >= 55


def test_the_first_encoder_that_really_works_is_taken_and_each_is_tried_once():
    tried = []

    def tester(name, *_):
        tried.append(name)
        return {"a": "slow", "b": ""}.get(name, "RuntimeError")

    picker = own_encoder.Picker(None, names=["a", "b", "c"], tester=tester)
    assert picker.warm(1920, 1080, 58.7, 1) == "b" and tried == ["a", "b"]
    assert picker.warm(1920, 1080, 60.2, 1) == "b" and picker.warm(1280, 720, 30, 1) == "b" and tried.count("b") == 1
    picker.bad("b")  # it failed in a flight
    assert picker.warm(1920, 1080, 60, 1) == ""


def test_a_trial_refuses_what_does_not_work():
    works = on_its_own_thread(lambda: own_encoder.Picker(None).warm(320, 180, 30, 1_000_000))
    assert works, "an encoder works on every machine the tests run on"
    assert on_its_own_thread(lambda: own_encoder.trial("no-such-encoder", 320, 180, 30, 1_000_000))
    too_fast = on_its_own_thread(lambda: own_encoder.trial(works, 320, 180, 100_000, 1_000_000))
    assert too_fast, "too slow for it, or it says no by itself"


def test_an_encoder_that_took_the_station_down_is_not_tried_again(tmp_path):
    own_encoder.Marker(tmp_path / "m.json").trying("a")  # …and the station died here
    tried = []
    picker = own_encoder.Picker(tmp_path / "m.json", names=["a", "b"], tester=lambda name, *_: tried.append(name) or "")
    assert picker.warm(320, 180, 30, 1) == "b" and tried == ["b"]
    again = own_encoder.Picker(tmp_path / "m.json", names=["a", "b"], tester=lambda name, *_: tried.append(name) or "")
    assert again.warm(320, 180, 30, 1) == "b", "remembered"


def test_the_frame_clock_has_fine_steps_and_stays_on_the_sounds_clock():
    now = [100.0]
    clock = FineClock(coarse=lambda: now[0] // 0.0156 * 0.0156, fine=lambda: now[0] - 60)
    seen = []
    for _ in range(300):
        now[0] += 0.003
        seen.append((clock(), now[0]))
    assert all(a[0] < b[0] for a, b in zip(seen, seen[1:])), "never two pictures at one time, never back"
    assert all(abs(at - true) < 0.004 for at, true in seen[20:])


def test_the_disk_never_holds_the_encoder_and_a_stuck_one_is_told(tmp_path):
    import threading

    gate = threading.Event()
    disk = crash_mp4.DiskFile(tmp_path / "a", opener=lambda p: gate.wait(20) and open(p, "wb"), waiting_max=1000)
    began = time.monotonic()
    disk.write(b"x" * 900)
    assert time.monotonic() - began < 0.5 and disk.problem == ""
    with pytest.raises(OSError):
        disk.write(b"x" * 900)
    assert disk.problem == "disk"
    gate.set()
    disk.finish(5)
