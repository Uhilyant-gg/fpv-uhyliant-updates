"""Record real frames through a QVideoSink into a video file with Qt Multimedia."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

# Both recorders of the station: its own (dvr_own) and Qt's, which the record in parts and the fallback use.
BOTH = pytest.mark.parametrize("own", (True, False), ids=("own", "qt"))


def recorder(own):
    return f"import dvr_runtime\ndvr_runtime.OWN_RECORDER = {own}\n"


SCRIPT = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame, QVideoSink
from dvr_runtime import DvrRuntime

app = QGuiApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
runtime = DvrRuntime(settings=QSettings(str(tmp / "s.ini"), QSettings.IniFormat), default_folder=str(tmp / "rec"), disk=lambda job: job())
sink = QVideoSink()
runtime.setVideoSink(sink)
runtime.setVideoAvailable(True)
assert runtime.start(), runtime.status
sent = [0]

def push():
    image = QImage(320, 180, QImage.Format_RGB32)
    image.fill(QColor((sent[0] * 8) % 255, 90, 160))
    sink.setVideoFrame(QVideoFrame(image))
    sent[0] += 1
    # Frames the encoder took, not frames offered: Qt's input refuses them until the encoder runs, and Media
    # Foundation on a busy Windows runner took longer than 45 frames (0.9 s) to start: nothing was recorded.
    if runtime._frames >= 45:
        timer.stop()
        runtime.shutdown()
        assert not runtime.recording and runtime.canStart, "shutdown waits for the file"
        app.quit()

timer = QTimer(); timer.timeout.connect(push); timer.start(20)
QTimer.singleShot(30000, lambda: (print("timeout"), app.exit(2)))
code = app.exec()
assert code == 0, "recording did not finish"
files = list((tmp / "rec").glob("*.mkv")) + list((tmp / "rec").glob("*.mp4"))
assert len(files) == 1, files
data = files[0].read_bytes()
assert data[4:8] == b"ftyp", data[:16]  # MP4 (the one format)
assert len(data) > 1000, len(data)
assert runtime.statusLevel == "info", runtime.status
assert runtime.lastFileName == files[0].name
print("ok", len(data))
"""


# The OS's own encoder (Media Foundation on Windows) on a shared runner: one rerun, said in the job summary.
@pytest.mark.flaky(reruns=1)
@BOTH
def test_frames_from_a_video_sink_are_saved_to_a_file(tmp_path, own):
    # Qt Multimedia may start an audio daemon (PulseAudio autospawn) that outlives the
    # child and keeps inherited pipes open, so output goes to files and autospawn is off.
    client_conf = tmp_path / "pulse-client.conf"
    client_conf.write_text("autospawn = no\n")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PULSE_CLIENTCONFIG=str(client_conf), LOCALAPPDATA=str(tmp_path))
    out_path, err_path = tmp_path / "out.txt", tmp_path / "err.txt"
    with out_path.open("w") as out, err_path.open("w") as err:
        process = subprocess.Popen(
            [sys.executable, "-c", recorder(own) + SCRIPT],
            cwd=Path(__file__).resolve().parent,
            env=env,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        try:
            code = process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            code = "timeout"
    output = out_path.read_text() + err_path.read_text()
    assert code == 0, output
    assert "ok" in output


SOUND_SCRIPT = r"""
import math, sys, tempfile
from pathlib import Path
import numpy as np
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame, QVideoSink
import dvr_runtime
from dvr_runtime import DvrRuntime

app = QGuiApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
runtime = DvrRuntime(settings=QSettings(str(tmp / "s.ini"), QSettings.IniFormat), default_folder=str(tmp / "rec"), disk=lambda job: job())
sink = QVideoSink()
runtime.setVideoSink(sink)
runtime.setVideoAvailable(True)
assert runtime.start(), runtime.status
sent = [0]
fed = [0]

def push():
    image = QImage(320, 180, QImage.Format_RGB32)
    image.fill(QColor(30, 90, 160))
    sink.setVideoFrame(QVideoFrame(image))
    sent[0] += 1
    # the camera's sound from frame 25 (0.5 s in): a 440 Hz tone in 20 ms pieces, as camera_audio hands them
    if sent[0] >= 25:
        t = (fed[0] + np.arange(960)) / 48000
        runtime.pushAudio((9000 * np.sin(2 * math.pi * 440 * t)).astype("<i2").tobytes(), 0.0)
        fed[0] += 960
    if sent[0] == 100:
        timer.stop()
        runtime.shutdown()
        app.quit()

timer = QTimer(); timer.timeout.connect(push); timer.start(20)
QTimer.singleShot(30000, lambda: (print("timeout"), app.exit(2)))
assert app.exec() == 0, "recording did not finish"
import av
path = next((tmp / "rec").glob("*.mp4"))
with av.open(str(path)) as c:
    kinds = sorted(s.type for s in c.streams)
    assert kinds == ["audio", "video"], kinds
    sound = np.concatenate([f.to_ndarray().reshape(-1) for f in c.decode(audio=0)])
rate = len(sound) / 2.0  # ≈ 2 s recorded
quiet = float(np.abs(sound[: int(len(sound) * 0.15)]).max())
loud = float(np.abs(sound[int(len(sound) * 0.6) : int(len(sound) * 0.9)]).max())
assert quiet < 0.05 and loud > 0.1, (quiet, loud)
print("ok", kinds, round(quiet, 3), round(loud, 3))
"""


@BOTH
def test_the_cameras_sound_goes_into_the_recording(tmp_path, own):
    client_conf = tmp_path / "pulse-client.conf"
    client_conf.write_text("autospawn = no\n")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PULSE_CLIENTCONFIG=str(client_conf), LOCALAPPDATA=str(tmp_path))
    out_path, err_path = tmp_path / "out.txt", tmp_path / "err.txt"
    with out_path.open("w") as out, err_path.open("w") as err:
        process = subprocess.Popen(
            [sys.executable, "-c", recorder(own) + SOUND_SCRIPT],
            cwd=Path(__file__).resolve().parent,
            env=env,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        try:
            code = process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            code = "timeout"
    output = out_path.read_text() + err_path.read_text()
    assert code == 0, output
    assert "ok" in output


NO_SOUND_SCRIPT = (
    SOUND_SCRIPT.replace(
        "assert runtime.start(), runtime.status",
        "assert runtime.setOption('sound', '0')\nassert runtime.start(), runtime.status",
    )
    .replace(
        """    assert kinds == ["audio", "video"], kinds
    sound = np.concatenate([f.to_ndarray().reshape(-1) for f in c.decode(audio=0)])""",
        """    assert kinds == ["video"], kinds
    assert c.streams.video[0].frames > 50 or c.duration""",
    )
    .split("rate = len(sound)")[0]
    + 'print("ok", kinds)\n'
)


@BOTH
def test_without_sound_the_file_has_no_sound_track(tmp_path, own):
    """Owner 2026-12-16: «Записувати звук» off = a video file without a sound track at all."""
    assert "setOption('sound', '0')" in NO_SOUND_SCRIPT and '["video"]' in NO_SOUND_SCRIPT
    client_conf = tmp_path / "pulse-client.conf"
    client_conf.write_text("autospawn = no\n")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PULSE_CLIENTCONFIG=str(client_conf), LOCALAPPDATA=str(tmp_path))
    out_path, err_path = tmp_path / "out.txt", tmp_path / "err.txt"
    with out_path.open("w") as out, err_path.open("w") as err:
        process = subprocess.Popen(
            [sys.executable, "-c", recorder(own) + NO_SOUND_SCRIPT],
            cwd=Path(__file__).resolve().parent,
            env=env,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        try:
            code = process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            code = "timeout"
    output = out_path.read_text() + err_path.read_text()
    assert code == 0, output
    assert "ok" in output


PARTS_SCRIPT = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame, QVideoSink
from dvr_runtime import DvrRuntime

app = QGuiApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
runtime = DvrRuntime(settings=QSettings(str(tmp / "s.ini"), QSettings.IniFormat), default_folder=str(tmp / "rec"), disk=lambda job: job(), part_s=1.5)
sink = QVideoSink()
runtime.setVideoSink(sink)
runtime.setVideoAvailable(True)
assert runtime.start(), runtime.status
sent, took, tail, held = [0], [], [0], [0]

def push():
    image = QImage(320, 180, QImage.Format_RGB32)
    image.fill(QColor((sent[0] * 8) % 255, 90, 160))
    before = runtime._frames
    sink.setVideoFrame(QVideoFrame(image))
    sent[0] += 1
    if runtime._frames > before:
        took.append(runtime._last_sent_us)  # the frame's time on the record's clock
    if runtime._next is not None:
        held[0] = max(held[0], len(runtime._next[5]))
    if runtime._parts >= 3:
        tail[0] += 1
    if tail[0] >= 25:  # the third part holds half a second too
        timer.stop()
        assert len(list((tmp / "rec").glob("*.mp4"))) == 0, "while recording there is no file of the record, only parts"
        runtime.shutdown()
        assert not runtime.recording and runtime.canStart, "shutdown waits for the files"
        app.quit()

timer = QTimer(); timer.timeout.connect(push); timer.start(20)
QTimer.singleShot(60000, lambda: (print("timeout"), app.exit(2)))
code = app.exec()
assert code == 0, "recording did not finish"
left = sorted(p.name for p in (tmp / "rec").iterdir())
assert len(left) == 1 and left[0].endswith(".mp4"), (left, runtime.status)
assert runtime.status == "Запис збережено: " + left[0], runtime.status
import av
with av.open(str(tmp / "rec" / left[0])) as c:
    v = c.streams.video[0]
    packets = [p for p in c.demux(v) if p.pts is not None]
    times = [int(round(p.pts * v.time_base * 1_000_000)) for p in packets]
    keys = sum(1 for p in packets if p.is_keyframe)
    c.seek(0)
    shown = sum(1 for _ in c.decode(video=0))
    length = c.duration / 1_000_000
print("frames", len(times), "taken", len(took), "keys", keys, "held at most", held[0])
# The proof of the seams, by the frames' times: the file holds every frame the record took, once, at its own time.
first = took[0]
want = [t - first for t in took]
assert len(times) == len(want), ("a frame is twice in the file or lost at a seam", len(times), len(want))
assert all(a < b for a, b in zip(times, times[1:])), "the times only go forward"
worst = max(abs(a - b) for a, b in zip(times, want))
assert worst <= 1000, ("a frame is not at its time", worst)
assert shown == len(times), "every frame decodes: the seams are at key frames"
assert abs(length - want[-1] / 1_000_000) < 0.5, (length, want[-1])
print("ok")
"""


def _run(script, tmp_path):
    client_conf = tmp_path / "pulse-client.conf"
    client_conf.write_text("autospawn = no\n")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PULSE_CLIENTCONFIG=str(client_conf), LOCALAPPDATA=str(tmp_path))
    out_path, err_path = tmp_path / "out.txt", tmp_path / "err.txt"
    with out_path.open("w") as out, err_path.open("w") as err:
        process = subprocess.Popen(
            [sys.executable, "-c", script],
            cwd=Path(__file__).resolve().parent,
            env=env,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        try:
            code = process.wait(timeout=120)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            code = "timeout"
    return code, out_path.read_text() + err_path.read_text()


@pytest.mark.flaky(reruns=1)
def test_real_parts_joined_are_one_file_with_every_frame_once_at_its_time(tmp_path):
    # The real encoder and the real join (owner 2026-12-23): three parts while recording, ONE file after; the file's
    # frame times are the times of the frames the record took, none twice, none lost.
    code, output = _run(PARTS_SCRIPT, tmp_path)
    assert code == 0, output
    assert "ok" in output
