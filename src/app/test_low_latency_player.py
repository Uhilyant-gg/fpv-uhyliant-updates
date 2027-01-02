"""The flight video's own player (low_latency_player.py): opens the stream without buffering, shows only the
newest frame, behaves like Qt's MediaPlayer for Main.qml."""

import struct
import sys
import threading
from fractions import Fraction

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
    player = llp.LowLatencyPlayer(opener=lambda source, transport: (container, None))
    sink = QVideoSink()
    shown, errors = [], []
    sink.videoFrameChanged.connect(lambda f: shown.append(f.startTime()))
    player.errorOccurred.connect(lambda code, text: errors.append(text))
    player.videoSink = sink
    player.source = "rtsp://camera/stream"
    player.play()
    assert player.playbackState == llp.PLAYING
    assert pump(lambda: errors)
    # The newest frame, with its own time (paced: it may come a few ms after the end is known).
    assert pump(lambda: shown and shown[-1] == 33333)
    assert errors == ["Відеопотік закінчився."] and container.closed
    assert player.playbackState == llp.STOPPED and not player.playing


def test_stop_ends_the_decoder_without_an_error_and_drops_its_frames():
    gate = threading.Event()
    container = FakeContainer([make_frame(0.0), make_frame(0.1)], gate=gate)
    player = llp.LowLatencyPlayer(opener=lambda source, transport: (container, None))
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
    def fail(_source, _transport):
        raise OSError("Connection refused")

    player = llp.LowLatencyPlayer(opener=fail)
    errors = []
    player.errorOccurred.connect(lambda code, text: errors.append(text))
    player.source = "rtsp://camera/stream"
    player.play()
    assert pump(lambda: errors) and errors == ["Connection refused"]


def test_without_a_source_nothing_starts():
    player = llp.LowLatencyPlayer(opener=lambda s, t: pytest.fail("must not open"))
    player.play()
    assert player.playbackState == llp.STOPPED


def test_a_camera_goes_over_udp_first():
    tried = []
    container = FakeContainer([make_frame(0.0)])

    def opener(source, transport):
        tried.append(transport)
        return container, None

    player = llp.LowLatencyPlayer(opener=opener)
    seen = []
    player.transportChanged.connect(lambda: seen.append(player.transport))
    errors = []
    player.errorOccurred.connect(lambda code, text: errors.append(text))
    player.videoSink = QVideoSink()
    player.source = "rtsp://camera/stream"
    player.play()
    assert pump(lambda: errors)
    # A picture came over UDP: TCP is never tried; the end is the station's recovery's business.
    assert tried == ["udp"] and seen[0] == "udp" and player.transport == ""


def test_tcp_is_the_spare_way_when_udp_brings_nothing():
    tried = []
    good = FakeContainer([make_frame(0.0), make_frame(0.1)])

    def opener(source, transport):
        tried.append(transport)
        if transport == "udp":
            raise OSError("timed out")  # a router drops UDP: no packet in time
        return good, None

    player = llp.LowLatencyPlayer(opener=opener)
    seen = []
    player.transportChanged.connect(lambda: seen.append(player.transport))
    errors = []
    player.errorOccurred.connect(lambda code, text: errors.append(text))
    player.videoSink = QVideoSink()
    player.source = "rtsp://camera/stream"
    player.play()
    assert pump(lambda: errors)
    assert tried == ["udp", "tcp"] and "tcp" in seen
    assert errors == ["Відеопотік закінчився."]


def test_files_and_pushed_video_are_opened_as_they_are():
    assert llp.transports_for("rtsp://192.168.1.10/stream=0") == ["udp", "tcp"]
    assert llp.transports_for("file:///tmp/push.sdp") == [""]
    assert llp.transports_for("/tmp/video.mp4") == [""]


class Stream:
    """A live stream: a frame every 10 ms until closed or `count` frames."""

    def __init__(self, count=400):
        self.count, self.closed = count, False

    def demux(self, _stream):
        import time

        for i in range(self.count):
            if self.closed:
                return
            time.sleep(0.01)
            yield FakePacket(make_frame(i / 100))

    def close(self):
        self.closed = True


def run_player(opener, retry_s=None):
    player = llp.LowLatencyPlayer(opener=opener)
    if retry_s is not None:
        player.udp_retry_s = retry_s
    seen, errors = [], []
    player.transportChanged.connect(lambda: seen.append(player.transport))
    player.errorOccurred.connect(lambda code, text: errors.append(text))
    player.videoSink = QVideoSink()
    player.source = "rtsp://camera/stream"
    return player, seen, errors


def test_after_the_video_stopped_in_flight_udp_and_tcp_race_and_udp_wins_when_both_come():
    tried = []

    def opener(source, transport):
        tried.append(transport)
        return (FakeContainer([make_frame(0.0)]) if len(tried) == 1 else Stream(30)), None

    player, seen, errors = run_player(opener)
    player.play()
    assert pump(lambda: errors)  # the picture came and stopped by itself: next time both at once
    player.stop()
    player.play()
    assert pump(lambda: len(errors) == 2)
    assert sorted(tried[1:]) == ["tcp", "udp"]
    assert seen[-2] == "udp", seen  # both come at once: UDP is taken


def test_in_the_race_tcp_wins_when_udp_brings_nothing():
    calls = []

    def opener(source, transport):
        calls.append(transport)
        if len(calls) == 1:
            return FakeContainer([make_frame(0.0)]), None
        if transport == "udp":
            import time

            time.sleep(0.2)
            raise OSError("timed out")
        return Stream(30), None

    player, seen, errors = run_player(opener)
    player.play()
    assert pump(lambda: errors)
    player.stop()
    player.play()
    assert pump(lambda: "tcp" in seen)


def test_on_tcp_the_picture_moves_back_to_udp_when_it_gets_through():
    opened = []

    def opener(source, transport):
        stream = Stream()
        opened.append((transport, stream))
        if transport == "udp" and len([t for t, _ in opened if t == "udp"]) == 1:
            raise OSError("timed out")  # blocked at first
        return stream, None

    player, seen, errors = run_player(opener, retry_s=0.1)
    player.play()
    assert pump(lambda: "tcp" in seen)
    assert pump(lambda: seen[-1] == "udp" and player.playing), seen
    tcp_stream = [s for t, s in opened if t == "tcp"][0]
    assert tcp_stream.closed, "the TCP session is closed once UDP plays"
    assert errors == []
    player.stop()


@pytest.mark.parametrize("width,height", [(64, 48), (66, 38)])
def test_a_hardware_decoded_nv12_frame_is_handed_on_as_nv12(width, height):
    frame = av.VideoFrame(width, height, "nv12")
    frame.planes[0].update(bytes([30]) * frame.planes[0].buffer_size)
    frame.planes[1].update(bytes([90, 150]) * (frame.planes[1].buffer_size // 2))
    out = llp.frame_to_qt(frame)
    assert out is not None and out.pixelFormat() == llp.QT_FORMATS["nv12"]
    assert out.map(QVideoFrame.MapMode.ReadOnly)
    try:
        assert out.bits(0)[0] == 30 and out.bits(1)[0] == 90 and out.bits(1)[1] == 150
    finally:
        out.unmap()


def test_a_decoding_error_turns_hardware_decoding_off_for_the_run(monkeypatch):
    monkeypatch.setitem(llp.HW_DECODE, "on", True)
    monkeypatch.setitem(llp.HW_DECODE, "failed", False)

    class Broken:
        def decode(self):
            raise ValueError("bad data")

    with pytest.raises(ValueError):
        llp._decode(Broken())
    assert llp.HW_DECODE["failed"] and llp.hwaccel() is None


def test_live_video_is_paced_and_a_recorded_file_is_not():
    player = llp.LowLatencyPlayer(opener=lambda source, transport: (FakeContainer([]), None))
    for source, paced in (("rtsp://camera/stream", True), ("file:///tmp/cam.sdp", True), ("file:///tmp/f.mp4", False)):
        player.source = source
        player.play()
        assert (player._presenter is not None) == paced
        player.stop()
        assert player._presenter is None


def test_the_player_says_who_decodes_the_video():
    # «Обладнання» → the video line: «відеокарта» / «процесор» (owner, 2026-12-06).
    player = llp.LowLatencyPlayer()
    changes = []
    player.decoderChanged.connect(lambda: changes.append(player.decoder))
    assert player.decoder == ""
    player._put(player._generation, av.VideoFrame(64, 48, "nv12"))
    player._put(player._generation, av.VideoFrame(64, 48, "nv12"))
    assert player.decoder == "gpu"
    player._put(player._generation, av.VideoFrame(64, 48, "yuv420p"))
    assert player.decoder == "cpu" and changes == ["gpu", "cpu"], "told only when it changes"


def test_a_video_card_that_cannot_start_falls_back_to_software_at_once(monkeypatch):
    """A PC whose video card cannot decode (GitHub's Windows machines, a remote desktop, an old driver): the video
    still opens, in software (2.0.54's release run found it never opened)."""
    import av

    monkeypatch.setitem(llp.HW_DECODE, "on", True)
    monkeypatch.setitem(llp.HW_DECODE, "failed", False)
    monkeypatch.setattr(llp, "hwaccel", lambda: None if llp.HW_DECODE["failed"] else object())
    calls = []

    def fake_open(target, **kwargs):
        calls.append("hwaccel" in kwargs)
        if "hwaccel" in kwargs:
            code = compile("raise OSError('no device')", "av/codec/hwaccel.py", "exec")
            exec(code)
        return "container"

    monkeypatch.setattr(av, "open", fake_open)
    assert llp.av_open("rtsp://camera") == "container"
    assert calls == [True, False] and llp.HW_DECODE["failed"]
    assert llp.av_open("rtsp://camera") == "container" and calls[-1] is False, "software for the rest of the run"


def test_a_network_failure_is_not_blamed_on_the_video_card(monkeypatch):
    import av

    monkeypatch.setitem(llp.HW_DECODE, "on", True)
    monkeypatch.setitem(llp.HW_DECODE, "failed", False)
    monkeypatch.setattr(llp, "hwaccel", lambda: object())

    def fake_open(target, **kwargs):
        raise OSError("camera does not answer")

    monkeypatch.setattr(av, "open", fake_open)
    with pytest.raises(OSError):
        llp.av_open("rtsp://camera")
    assert not llp.HW_DECODE["failed"]


def test_the_big_view_feeds_the_station_tracker(app):
    """Owner 2026-12-16: the capture follows the camera that is big. `tracked` follows `primary` until QML sets it; the
    main player swapped into a window stops feeding zone_tracker and the window's player swapped in starts."""
    player = llp.LowLatencyPlayer()
    assert player.tracked is False
    player.primary = True
    assert player.tracked is True, "the main video by default"
    player.tracked = False
    assert player.tracked is False and player.primary is True
    other = llp.LowLatencyPlayer()
    other.tracked = True
    assert other.tracked is True and other.primary is False


def test_the_frame_going_on_the_screen_tells_the_tracker_which_it_is(app, monkeypatch):
    """Owner 2026-12-17 «картинка в області зуму ривчата»: the zoom window takes the target's place of the very frame
    going on the screen (zone_tracker.displayed), told just before the frame goes into the video output; a player
    that is not the big view tells nothing."""
    from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat
    from PySide6.QtCore import QSize

    told, put = [], []
    monkeypatch.setattr(llp.zone_tracker, "displayed", lambda when, frame=None: told.append(when))
    sink = type("S", (), {"setVideoFrame": lambda self, f: put.append(told[:])})()
    player = llp.LowLatencyPlayer()
    player.primary = True
    player._direct_sink = sink
    frame = QVideoFrame(QVideoFrameFormat(QSize(16, 16), QVideoFrameFormat.PixelFormat.Format_BGRA8888))
    frame.setStartTime(123_456)
    player._present_paced((player._generation, frame))
    assert told == [123_456] and put == [[123_456]], "told before the frame goes on the screen"
    player.tracked = False
    player._present_paced((player._generation, frame))
    assert told == [123_456], "not the big view: nothing told"


def test_a_flushed_stream_is_paced_by_the_camera_s_real_frame_times_and_kept_in_step(monkeypatch):
    """FFmpeg calls each frame by the delimiter before it (frame_flush); the pacing and the two streams' sync get the
    camera's own time of the frame back."""
    import frame_flush
    import stream_sync

    flush = frame_flush.FrameFlush("h265", "second")
    for seq, ts in ((0, 9000), (1, 12600)):
        flush.out(struct.pack("!BBHII", 0x80, 0x80 | 97, seq, ts, 1) + b"\x02\x01")
    frame_flush.register(54321, flush)
    asked = []
    monkeypatch.setattr(stream_sync.SYNC, "delay", lambda role, real, due: asked.append((role, real)) or 0.004)
    try:
        player = llp.LowLatencyPlayer()
        player._flush_port = 54321
        seen, shown = [], []
        player._pacer.due = lambda media: seen.append(media) or 10.0
        player._presenter = type("P", (), {"push": lambda self, due, item: shown.append(due)})()
        frame = av.VideoFrame(64, 48, "yuv420p")
        frame.pts, frame.time_base = 1, Fraction(1, 90000)  # FFmpeg: 9000 + 1 = the delimiter after 9000 = 12600
        player._put(player._generation, frame)
        assert asked == [("second", 12600)]
        assert abs(seen[0] - 3600 / 90000) < 1e-9  # the real frame's time, not the delimiter's
        assert shown == [10.004]
    finally:
        frame_flush.register(54321, None)


def test_the_sdp_file_is_read_in_the_decoders_thread_never_on_the_screens(monkeypatch, tmp_path):
    """Stall report 2.1.39: play() read the SDP file on the screen's thread and a cold disk held it 5 s."""
    import frame_flush

    sdp = tmp_path / "v.sdp"
    sdp.write_text("v=0\nm=video 50123 RTP/AVP 96\n")
    threads = []
    real = frame_flush.sdp_port
    monkeypatch.setattr(
        frame_flush, "sdp_port", lambda target: threads.append(threading.current_thread()) or real(target)
    )
    gate = threading.Event()

    def opener(source, transport):
        gate.wait(5)
        raise OSError("closed")

    player = llp.LowLatencyPlayer(opener=opener)
    player.source = sdp.as_uri()
    player.play()
    try:
        assert pump(lambda: threads)
        assert threads[0] is not threading.main_thread()
        assert pump(lambda: player._flush_port == 50123)
    finally:
        gate.set()
        player.stop()


# --- audit 2.1.48, V1/V2/V8: the picture back as soon as the link is ----------------------------------------------------


def sdp(tmp_path, port=45678):
    path = tmp_path / "cam.sdp"
    path.write_text(f"v=0\nm=video {port} RTP/AVP 97\na=rtpmap:97 H265/90000\n")
    return str(path)


class Relay:
    """What the player asks of the main video's relay."""

    refresh_frames = None

    def __init__(self):
        self.age, self.flow, self.decoding = 5.0, 0.0, 0

    def last_packet_age(self):
        return self.age

    def flowing_s(self):
        return self.flow

    def player_decodes(self):
        self.decoding += 1


def test_a_new_decoder_waits_until_the_old_one_let_the_port_go(tmp_path):
    gate, opened, containers = threading.Event(), [], []

    def opener(_source, _transport):
        opened.append([c.closed for c in containers])  # what of the earlier ones was closed when this one opened
        containers.append(FakeContainer([make_frame(0.0), make_frame(0.1)], gate=gate if not containers else None))
        return containers[-1], None

    player = llp.LowLatencyPlayer(opener=opener)
    player.source = sdp(tmp_path)
    player.play()
    assert pump(lambda: opened)
    player.stop()
    player.play()
    pump(lambda: False, timeout=0.2)
    assert len(opened) == 1, "the old decoder still holds the port: opening now would only fail"
    gate.set()
    assert pump(lambda: len(opened) == 2) and opened[1] == [True]


def test_a_decoder_that_never_lets_go_does_not_block_the_next_for_ever(tmp_path, monkeypatch):
    monkeypatch.setattr(llp, "PORT_WAIT_S", 0.2)
    gate, opened = threading.Event(), []

    def opener(_source, _transport):
        opened.append(1)
        return FakeContainer([make_frame(0.0)], gate=gate), None

    player = llp.LowLatencyPlayer(opener=opener)
    player.source = sdp(tmp_path)
    player.play()
    assert pump(lambda: opened)
    player.stop()
    player.play()
    assert pump(lambda: len(opened) == 2)
    gate.set()


def test_the_flight_video_is_not_opened_again_while_its_decoder_waits_for_the_link(tmp_path, monkeypatch):
    relay, gate = Relay(), threading.Event()
    monkeypatch.setitem(llp.HOLD, "relay", lambda: relay)
    player = llp.LowLatencyPlayer(opener=lambda s, t: (FakeContainer([make_frame(0.0)], gate=gate), None))
    player.primary = True
    assert not player.keepsWaiting(), "nothing plays"
    player.source = sdp(tmp_path)
    player.play()
    assert pump(lambda: player.keepsWaiting()), "nothing comes from the camera: a new decoder would wait for the same"
    relay.age, relay.flow = 0.01, 0.5
    assert player.keepsWaiting(), "the packets are back: the full frame is on its way"
    relay.flow = llp.STUCK_S + 0.1
    assert not player.keepsWaiting(), "packets and no picture: this decoder is stuck, a new one"
    gate.set()
    assert pump(lambda: player.playbackState == llp.STOPPED)
    relay.age = 5.0
    assert not player.keepsWaiting(), "the decoder ended: opened again"


def test_a_pulled_stream_is_opened_again_as_before():
    gate = threading.Event()
    player = llp.LowLatencyPlayer(opener=lambda s, t: (FakeContainer([make_frame(0.0)], gate=gate), None))
    player.source = "rtsp://camera/stream"
    player.play()
    assert not player.keepsWaiting()
    player.stop()
    gate.set()


def test_the_relay_hears_that_the_player_really_decodes(tmp_path, monkeypatch):
    relay = Relay()
    monkeypatch.setitem(llp.HOLD, "relay", lambda: relay)
    player = llp.LowLatencyPlayer(opener=lambda s, t: (FakeContainer([make_frame(0.0)]), None))
    player.primary = True
    player.source = sdp(tmp_path)
    player.play()
    assert pump(lambda: relay.decoding == 1)


def test_a_video_card_that_fails_on_the_very_first_frame_is_given_up_too(monkeypatch):
    monkeypatch.setitem(llp.HW_DECODE, "on", True)
    monkeypatch.setitem(llp.HW_DECODE, "failed", False)

    class Broken:
        def demux(self, _stream):
            class Packet:
                def decode(self):
                    raise ValueError("the card said no")

            yield Packet()

        def close(self):
            pass

    player = llp.LowLatencyPlayer(opener=lambda s, t: (Broken(), None))
    errors = []
    player.errorOccurred.connect(lambda code, text: errors.append(text))
    player.source = "file:///flight.mp4"
    player.play()
    assert pump(lambda: errors)
    assert llp.HW_DECODE["failed"]


def _painted(fmt, y, u, v, width=130, height=74):
    frame = av.VideoFrame(width, height, fmt)
    for plane, value in zip(frame.planes, ((y,), (u, v)) if fmt == "nv12" else ((y,), (u,), (v,))):
        plane.update(bytes(value) * (plane.buffer_size // len(value)))
    return frame


@pytest.mark.parametrize("fmt", ["nv12", "yuv420p"])
def test_the_recording_says_which_colours_the_decoder_gave_at_the_start_and_once_more(monkeypatch, fmt):
    """A lilac and green picture was seen once (O25) and nothing told whether the decoder or the screen made it."""
    noted, clock = [], [100.0]
    monkeypatch.setattr(llp.flight_recorder, "event", lambda kind, text="", ago=0.0, **data: noted.append((kind, data)))
    monkeypatch.setattr(llp.time, "monotonic", lambda: clock[0])
    player = llp.LowLatencyPlayer()
    for _ in range(3):
        player._note_colours(1, _painted(fmt, 81, 90, 240))
    assert [kind for kind, _ in noted] == ["video-colours"]
    assert {k: noted[0][1][k] for k in ("format", "size", "y", "u", "v")} == {
        "format": fmt,
        "size": "130x74",
        "y": 81,
        "u": 90,
        "v": 240,
    }
    clock[0] += llp.COLOURS_AGAIN_S
    for _ in range(3):
        player._note_colours(1, _painted(fmt, 120, 128, 128))
    assert len(noted) == 2 and (noted[1][1]["u"], noted[1][1]["v"]) == (128, 128)
    player._note_colours(1, _painted(fmt, 120, 128, 128, 64, 48))  # another size: looked at anew
    assert len(noted) == 3


def test_a_note_about_the_colours_never_stops_the_video(monkeypatch):
    def broken(*_args, **_kw):
        raise RuntimeError("no recording")

    monkeypatch.setattr(llp.flight_recorder, "event", broken)
    player = llp.LowLatencyPlayer()
    player._note_colours(1, _painted("nv12", 1, 2, 3))
    player._note_colours(1, object())  # a frame that does not even say its size
