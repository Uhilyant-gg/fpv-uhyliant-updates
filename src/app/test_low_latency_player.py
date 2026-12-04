"""The flight video's own player (low_latency_player.py): opens the stream without buffering, shows only the
newest frame, behaves like Qt's MediaPlayer for Main.qml."""

import sys
import threading

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtMultimedia import QVideoFrame, QVideoSink

import low_latency_player as llp

av = pytest.importorskip("av")


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QCoreApplication.instance() or QCoreApplication(sys.argv)


def pump(until, timeout=5.0):
    import time

    end = time.monotonic() + timeout
    while not until() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return until()


def test_pushed_video_is_opened_as_sdp_and_a_network_address_as_is():
    # The path comes back in the system's own form (backslashes on Windows).
    from urllib.request import url2pathname

    assert llp.media_target("file:///tmp/video/cam1.sdp") == (url2pathname("/tmp/video/cam1.sdp"), "sdp")
    assert llp.media_target("file:///C:/Users/x/cam.sdp")[0] in ("C:/Users/x/cam.sdp", "C:\\Users\\x\\cam.sdp")
    assert llp.media_target("file:///tmp/flight.mp4") == (url2pathname("/tmp/flight.mp4"), None)
    assert llp.media_target("rtsp://192.168.1.10:554/stream=0") == ("rtsp://192.168.1.10:554/stream=0", None)


@pytest.mark.parametrize("width,height", [(64, 48), (65, 37)])
def test_a_decoded_frame_becomes_a_qt_frame_with_the_same_picture(width, height):
    frame = av.VideoFrame(width, height, "yuv420p")
    for index, plane in enumerate(frame.planes):
        plane.update(bytes([(index * 60 + 20) % 256]) * plane.buffer_size)
    out = llp.frame_to_qt(frame)
    assert out is not None and out.width() == width and out.height() == height
    assert out.map(QVideoFrame.MapMode.ReadOnly)
    try:
        assert out.bits(0)[0] == 20 and out.bits(1)[0] == 80 and out.bits(2)[0] == 140
    finally:
        out.unmap()


class FakeContainer:
    def __init__(self, frames, gate=None):
        self.frames, self.gate, self.closed = frames, gate, False

    def demux(self, _stream):
        for frame in self.frames:
            if self.gate is not None:
                self.gate.wait(2)
            yield FakePacket(frame)

    def close(self):
        self.closed = True


class FakePacket:
    def __init__(self, frame):
        self.frame = frame

    def decode(self):
        return [self.frame]


def make_frame(t):
    frame = av.VideoFrame(32, 24, "yuv420p")
    frame.pts, frame.time_base = int(t * 90000), __import__("fractions").Fraction(1, 90000)
    return frame


def test_frames_go_into_the_sink_and_the_end_is_reported_like_a_player_error():
    container = FakeContainer([make_frame(0.0), make_frame(1 / 30)])
    player = llp.LowLatencyPlayer(opener=lambda source: (container, None))
    sink = QVideoSink()
    shown, errors = [], []
    sink.videoFrameChanged.connect(lambda f: shown.append(f.startTime()))
    player.errorOccurred.connect(lambda code, text: errors.append(text))
    player.videoSink = sink
    player.source = "rtsp://camera/stream"
    player.play()
    assert player.playbackState == llp.PLAYING
    assert pump(lambda: errors)
    assert shown and shown[-1] == 33333  # the newest frame, with its own time
    assert errors == ["Відеопотік закінчився."] and container.closed
    assert player.playbackState == llp.STOPPED and not player.playing


def test_stop_ends_the_decoder_without_an_error_and_drops_its_frames():
    gate = threading.Event()
    container = FakeContainer([make_frame(0.0), make_frame(0.1)], gate=gate)
    player = llp.LowLatencyPlayer(opener=lambda source: (container, None))
    sink = QVideoSink()
    shown, errors = [], []
    sink.videoFrameChanged.connect(lambda f: shown.append(1))
    player.errorOccurred.connect(lambda code, text: errors.append(text))
    player.videoSink = sink
    player.source = "rtsp://camera/stream"
    player.play()
    player.stop()
    gate.set()
    assert pump(lambda: container.closed)
    pump(lambda: False, timeout=0.2)
    assert shown == [] and errors == [] and player.playbackState == llp.STOPPED


def test_an_open_failure_is_reported():
    def fail(_source):
        raise OSError("Connection refused")

    player = llp.LowLatencyPlayer(opener=fail)
    errors = []
    player.errorOccurred.connect(lambda code, text: errors.append(text))
    player.source = "rtsp://camera/stream"
    player.play()
    assert pump(lambda: errors) and errors == ["Connection refused"]


def test_without_a_source_nothing_starts():
    player = llp.LowLatencyPlayer(opener=lambda s: pytest.fail("must not open"))
    player.play()
    assert player.playbackState == llp.STOPPED
