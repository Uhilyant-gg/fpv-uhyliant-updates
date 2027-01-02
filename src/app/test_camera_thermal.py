import random
import socket
import struct
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Signal

import camera_thermal as ct
import frame_flush
import extra_windows
import rtp_relay
from camera_thermal import Depacketizer, ThermalRecorder, ThermalRuntime


def rtp(seq, ts, payload, pt=99, marker=False, ssrc=0x7E57):
    return struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | pt, seq & 0xFFFF, ts & 0xFFFFFFFF, ssrc) + payload


def nal(kind, body=b"\x01\x02\x03"):
    return bytes([kind << 1, 1]) + body


VPS, SPS, PPS, IDR, TRAIL = nal(32), nal(33), nal(34), nal(19, b"\xaa" * 10), nal(1, b"\xbb" * 10)


def fu(unit, parts=3):
    """A NAL unit cut into fragmentation units (RFC 7798 type 49)."""
    kind = (unit[0] >> 1) & 0x3F
    head = bytes([(unit[0] & 0x81) | (49 << 1), unit[1]])
    body = unit[2:]
    step = max(1, len(body) // parts)
    pieces = [body[i : i + step] for i in range(0, len(body), step)]
    out = []
    for i, piece in enumerate(pieces):
        flags = (0x80 if i == 0 else 0) | (0x40 if i == len(pieces) - 1 else 0)
        out.append(head + bytes([flags | kind]) + piece)
    return out


def ap(*units):
    return bytes([48 << 1, 1]) + b"".join(struct.pack("!H", len(u)) + u for u in units)


def test_the_window_gets_the_packets_with_the_type_its_sdp_names():
    packet = rtp(5, 900, TRAIL, marker=True)
    out = ct.for_player(packet)
    assert out[1] == 0x80 | ct.PLAYER_PT and out[2:] == packet[2:] and out[0] == packet[0]
    assert ct.for_player(rtp(5, 900, TRAIL))[1] == ct.PLAYER_PT


def test_the_relay_keeps_the_thermal_stream_apart_from_the_main_video():
    assert rtp_relay.THERMAL_PT == ct.THERMAL_PT == 99
    assert rtp_relay.is_thermal(rtp(1, 1, TRAIL)) and not rtp_relay.is_thermal(rtp(1, 1, TRAIL, pt=97))
    assert rtp_relay.is_side(rtp(1, 1, TRAIL)) and rtp_relay.is_side(rtp(1, 1, b"opus", pt=98))
    assert extra_windows.THERMAL_ID == ct.THERMAL_ID
    relay = rtp_relay.RtpRelay(0, 0)
    seen = []
    relay.on_thermal = lambda data, now: seen.append(data)
    packet = rtp(1, 1, TRAIL, marker=True)
    relay._take(packet, 1.0, relay._fec, None, None, 0.0)
    assert seen == []  # on the video's own port: dropped (an older station's broken picture, 2026-12-16)
    assert relay._stats._ssrc is None  # never in the main video's figures


def _free_pair():
    """A free even port whose next one is free too (the video's and the second stream's), below the system's own
    random ports (as the station's 5600+: a random port taken by another socket would get the packets)."""
    import random

    for _ in range(100):
        port = random.randrange(30000, 40000, 2)
        socks = []
        try:
            for p in (port, port + 1):
                try:  # as the relay binds: IPv4 and IPv6 on one socket
                    sock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                    host = "::"
                except OSError:
                    sock, host = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), "0.0.0.0"
                socks.append(sock)
                sock.bind((host, p))
            return port
        except OSError:
            continue
        finally:
            for sock in socks:
                sock.close()
    raise RuntimeError("no free port pair")


def _wait(cond, s=2.0):
    end = time.monotonic() + s
    while time.monotonic() < end and not cond():
        time.sleep(0.01)
    return cond()


def test_the_second_stream_comes_on_the_next_port_from_the_camera_only():
    port = _free_pair()
    relay = rtp_relay.RtpRelay(port, 0)
    seen = []
    relay.on_thermal = lambda data, now: seen.append(data)
    assert relay.start()
    try:
        assert relay.side_port == port + 1
        cam = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        packet = rtp(1, 1, TRAIL, marker=True)
        cam.sendto(packet, ("127.0.0.1", port + 1))
        assert _wait(lambda: relay.side_refused == 1)  # the camera's video not seen yet: whose is it?
        relay.senders.ip = "127.0.0.1"
        cam.sendto(rtp(1, 1, TRAIL, pt=97), ("127.0.0.1", port + 1))  # main video on the side port: never
        cam.sendto(packet, ("127.0.0.1", port + 1))
        assert _wait(lambda: seen == [packet]) and relay.side_refused == 2
        newer = rtp(2, 1, TRAIL, marker=True)
        for data in (packet, newer):  # the first one again, to the last byte: an old copy on the way (rtp_relay.Copies)
            cam.sendto(data, ("127.0.0.1", port + 1))
        assert _wait(lambda: seen[1:] == [newer])
        cam.close()
    finally:
        relay.stop()
    assert relay.side_port is None


def test_a_thermal_packet_never_takes_the_sender_lock():
    lock = rtp_relay.SenderLock()
    assert lock.accept("10.0.0.5", rtp(1, 1, TRAIL, pt=97, ssrc=1), 0.0)
    assert not lock.accept("10.0.0.9", rtp(1, 1, TRAIL, ssrc=1), 0.1)
    assert lock.ip == "10.0.0.5"


def test_the_player_never_learns_the_thermal_type_as_the_video_type():
    import push_video

    assert push_video.rtp_payload_type(rtp(1, 1, TRAIL)) is None
    assert push_video.rtp_payload_type(rtp(1, 1, TRAIL, pt=97)) == 97


def test_access_units_from_single_fragmented_and_aggregated_packets():
    d = Depacketizer()
    out = []
    out += d.feed(rtp(1, 3600, ap(VPS, SPS, PPS)))
    frags = fu(IDR)
    for i, f in enumerate(frags):
        out += d.feed(rtp(2 + i, 3600, f, marker=i == len(frags) - 1))
    out += d.feed(rtp(2 + len(frags), 7200, TRAIL, marker=True))
    assert [(ts, key) for ts, _, key in out] == [(3600, True), (7200, False)]
    assert out[0][1] == [VPS, SPS, PPS, IDR]
    assert out[1][1] == [TRAIL]


def test_a_lost_packet_drops_everything_up_to_the_next_key_frame():
    d = Depacketizer()
    assert d.feed(rtp(1, 100, TRAIL, marker=True)) == []  # no key frame yet
    assert [k for _, _, k in d.feed(rtp(2, 200, IDR, marker=True))] == [True]
    assert len(d.feed(rtp(3, 300, TRAIL, marker=True))) == 1
    assert d.feed(rtp(5, 400, TRAIL, marker=True)) == []  # 4 lost
    assert d.feed(rtp(6, 500, TRAIL, marker=True)) == []
    assert [k for _, _, k in d.feed(rtp(7, 600, IDR, marker=True))] == [True]


def test_the_thermal_file_lies_beside_the_main_recording():
    assert ct.recording_path(Path("C:/rec/2026-12-16 15-00 Кам.mp4")) == Path("C:/rec/2026-12-16 15-00 Кам_thermal.mp4")
    assert ct.recording_path("x/a.mkv").name == "a_thermal.mp4"
    assert ct.recording_path("x/a.mp4", "Тепловізор USB (InfiRay)").name == "a — Тепловізор USB (InfiRay).mp4"
    assert ct.recording_path("x/a.mp4", 'Ніч: "ліва"/ права').name == "a — Ніч ліва права.mp4"


class FakeAv:
    """PyAV as the recorder uses it: a template opened from the first key frame, packets muxed into MP4."""

    def __init__(self):
        self.muxed = []
        self.closed = False
        self.opened = []

    def open(self, target, mode="r", format=None, **options):  # noqa: A002 - PyAV's own name
        av = self
        if mode == "w":  # the crash-safe writer (crash_mp4): a file of its own, FFmpeg's hybrid MP4
            assert "hybrid_fragmented" in options["container_options"]["movflags"]
            target = str(target.path)

        class Container:
            streams = type("S", (), {"video": ["tmpl"]})()

            def add_stream_from_template(self, template):
                return type("Stream", (), {})()

            def mux(self, packet):
                av.muxed.append(packet)

            def close(self):
                if mode == "w":
                    av.closed = True

        self.opened.append((mode, format, target if isinstance(target, str) else "bytes"))
        return Container()

    class Packet:
        def __init__(self, data):
            self.data = data


def test_the_recorder_starts_at_a_full_frame_and_keeps_the_cameras_frame_times(tmp_path):
    av = FakeAv()
    rec = ThermalRecorder(tmp_path / "a_thermal.mp4", av_module=av)
    rec.feed(rtp(1, 0xFFFFF000, TRAIL, marker=True), 9.99)  # before the first key frame: not written
    rec.feed(rtp(2, 0xFFFFF100, ap(VPS, SPS, PPS)), 10.0)
    rec.feed(rtp(3, 0xFFFFF100, IDR, marker=True), 10.0)
    rec.feed(rtp(4, 0x00000100, TRAIL, marker=True), 10.0 + 0x1000 / 90000)  # the RTP clock wrapped
    rec.stop(wait_s=2)
    assert av.closed and rec.error == ""
    assert [p.pts for p in av.muxed] == [0, 0x1000]
    assert [p.is_keyframe for p in av.muxed] == [True, False]
    assert av.muxed[0].data.startswith(b"\x00\x00\x00\x01" + VPS)
    assert ("w", "mp4", str(tmp_path / "a_thermal.mp4")) in av.opened


def _file_times(tmp_path, pictures, zero=None):
    """The seconds at which the pictures (came at, the camera's own clock in s; it may start anew) stand in the file."""
    av = FakeAv()
    rec = ThermalRecorder(tmp_path / "t.mp4", av_module=av, zero=zero)
    for seq, (at, own) in enumerate(pictures):
        rec.feed(rtp(seq, round(own * 90000), ap(VPS, SPS, PPS, IDR), marker=True), at)
        if seq % 500 == 499:
            while rec._thread.is_alive() and not rec._queue.empty():
                time.sleep(0.001)
    rec.stop(wait_s=10)
    assert rec.error == "" and rec.dropped == 0
    pts = [p.pts for p in av.muxed]
    assert all(b > a for a, b in zip(pts, pts[1:]))
    return [p / 90000 for p in pts]


@pytest.mark.parametrize("uptime", (40.0, 3000.0, 30000.0, 47000.0))
def test_the_second_file_keeps_in_step_over_a_restart_of_the_camera(tmp_path, uptime):
    """Trial 2.1.54-rc1: 126 s without the camera were missing from its file. Its clock starts anew with it, which reads
    as a step back or, after hours, as a step of hours ahead."""
    before = [(100 + n / 25, uptime + n / 25) for n in range(250)]
    after = [(236 + n / 25, 20 + n / 25) for n in range(250)]
    times = _file_times(tmp_path, before + after, zero=lambda: 100.0)
    for (at, _), seconds in zip(before + after, times):
        assert abs(seconds - (at - 100)) < 0.02, (at, seconds)


def test_only_the_usb_camera_was_away(tmp_path):
    pictures = [(100 + n / 25, 5 + n / 25) for n in (*range(100), *range(3000, 3100))]
    times = _file_times(tmp_path, pictures, zero=lambda: 100.0)
    assert abs(times[100] - 120) < 0.02 and abs(times[-1] - 3099 / 25) < 0.02


def test_the_second_file_begins_with_the_main_one(tmp_path):
    """Its first picture stands from the main file's zero until its second one, wherever that is."""
    pictures = [(107 + n / 25, 5 + n / 25) for n in range(50)]
    times = _file_times(tmp_path, pictures, zero=lambda: 100.0)
    assert times[0] == 0 and abs(times[1] - 7.04) < 0.001 and abs(times[-1] - (7 + 49 / 25)) < 0.001


def test_the_main_files_zero_may_be_known_later_or_never(tmp_path):
    pictures = [(100 + n / 25, 5 + n / 25) for n in range(500)]
    answers = iter([None] * 30)
    times = _file_times(tmp_path, pictures, zero=lambda: next(answers, 100.6))
    assert len(times) == 500 and abs(times[-1] - (499 / 25 - 0.6)) < 0.001
    times = _file_times(tmp_path, pictures, zero=lambda: None)
    assert len(times) == 500 and abs(times[-1] - 499 / 25) < 0.001


def test_uneven_arrival_keeps_even_times_and_clocks_apart_do_not_drift(tmp_path):
    """80 min on a link with 0–60 ms of delay, the camera's clock 100 ppm slow (0.5 s by the end)."""
    late = random.Random(1)
    pictures = [(100 + n / 5 + late.uniform(0, 0.06), 5 + n / 5 * 0.9999) for n in range(24000)]
    times = _file_times(tmp_path, pictures, zero=lambda: 100.0)
    assert max(abs(t - n / 5) for n, t in enumerate(times)) < 0.07
    steps = [b - a for a, b in zip(times[100:], times[101:])]
    assert sum(abs(s - 0.2) < 0.003 for s in steps) > len(steps) * 0.95


def test_no_thermal_frames_no_file(tmp_path):
    av = FakeAv()
    rec = ThermalRecorder(tmp_path / "b_thermal.mp4", av_module=av)
    rec.feed(rtp(1, 100, TRAIL, marker=True), 1.0)
    rec.stop(wait_s=2)
    assert av.muxed == [] and not av.closed and not any(m == "w" for m, _, _ in av.opened)


class Devices:
    activeId = "cam"


class Relay:
    on_thermal = None


class Connections:
    def __init__(self):
        self.relay = Relay()

    def relay_for(self, device):
        return self.relay if device == "cam" else None


class Dvr(QObject):
    recordingChanged = Signal()

    def __init__(self):
        super().__init__()
        self.recording = False
        self.path = None

    def current_path(self):
        return self.path if self.recording else None

    def first_picture_at(self):
        return 99.5


class Recorder:
    made = []
    error, frames, working = "", 0, False

    def __init__(self, path, zero):
        self.path, self.packets, self.stopped, self.zero = path, [], False, zero
        Recorder.made.append(self)

    def feed(self, packet, at):
        self.packets.append((packet, at))

    def stop(self, wait_s=None):
        self.stopped = True


def test_the_runtime_forwards_to_the_window_and_records_beside_the_main_file(tmp_path):
    clock = [100.0]
    conn = Connections()
    rt = ThermalRuntime(Devices(), conn, tmp_path, clock=lambda: clock[0], look_ms=0, recorder=Recorder)
    listen = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listen.bind(("127.0.0.1", 0))
    listen.settimeout(2)
    import push_video

    port = listen.getsockname()[1]
    original = push_video.free_loopback_port
    push_video.free_loopback_port = lambda: port
    try:
        rt._look()
    finally:
        push_video.free_loopback_port = original
    assert conn.relay.on_thermal == rt._see
    assert rt.url.endswith(f"push-cam-thermal-{port}.sdp")
    assert f"m=video {port} RTP/AVP 97" in (tmp_path / f"push-cam-thermal-{port}.sdp").read_text(encoding="ascii")
    assert not rt.live and rt.silent_for() == 0.0
    dvr = Dvr()
    rt.attach_dvr(dvr)
    dvr.recording, dvr.path = True, tmp_path / "f.mp4"
    dvr.recordingChanged.emit()
    packet = rtp(9, 9, TRAIL, marker=True)
    rt._see(packet, 0.0)
    data, _ = listen.recvfrom(2048)
    assert data == ct.for_player(packet)
    aud, _ = listen.recvfrom(2048)  # the picture is whole: to the window's decoder at once (frame_flush)
    assert aud[12:] == frame_flush.AUD["h265"] and aud[1] & 0x7F == ct.PLAYER_PT
    assert frame_flush.for_port(port) is rt._flush
    rt._look()
    assert rt.live
    rec = Recorder.made[-1]
    assert rec.path == tmp_path / "f_thermal.mp4" and rec.packets == [(packet, 100.0)]
    assert rec.zero() == 99.5, "timed from the main file's first picture"
    dvr.recording = False
    dvr.recordingChanged.emit()
    assert rec.stopped
    clock[0] += ct.LIVE_S + 1
    rt._look()
    assert not rt.live and rt.silent_for() > ct.LIVE_S
    listen.close()


class Window:
    """Stands for the socket to the window's player: what goes out, without the delimiters (frame_flush)."""

    def __init__(self):
        self.got = []

    def sendto(self, data, dest):
        if data[12:] != frame_flush.AUD["h265"]:
            self.got.append(data)


def _ordering(tmp_path):
    """A runtime with a real recorder over a stand-in PyAV: (runtime, the window, the recorder, PyAV)."""
    rt = ThermalRuntime(Devices(), Connections(), None, clock=lambda: 100.0, look_ms=0)
    rt._look()
    rt._sock, rt._dest = Window(), ("127.0.0.1", 9)
    av = FakeAv()
    rt._rec = ThermalRecorder(tmp_path / "o_thermal.mp4", av_module=av)
    return rt, rt._sock, rt._rec, av


def _pictures(count, first=1, key_every=1000):
    """Pictures of three packets each: (number, packet)."""
    out, seq = [], first
    for n in range(count):
        unit = ap(VPS, SPS, PPS) if n % key_every == 0 else nal(39)
        parts = [unit, *fu(IDR if n % key_every == 0 else TRAIL, 2)]
        for i, part in enumerate(parts):
            out.append(rtp(seq, (n + 1) * 3600, part, marker=i == len(parts) - 1))
            seq += 1
    return out


@pytest.mark.parametrize("first", [4, 5])
def test_packets_out_of_order_lose_no_picture_in_the_file_or_the_window(tmp_path, first):
    """Virtual camera, 2026-12-28: one swapped packet threw away everything up to the next key frame (2 pictures in 30 s)."""
    rt, window, rec, av = _ordering(tmp_path)
    packets = _pictures(100)
    swapped = packets[:]
    for at in range(
        first, 290, 3
    ):  # a picture's last packet overtakes the one before it, or the next picture's first it
        swapped[at], swapped[at + 1] = swapped[at + 1], swapped[at]
    for n, packet in enumerate(swapped):
        rt._see(packet, n * 0.002)
    rec.stop(wait_s=5)
    assert len(av.muxed) == 100 and rec.error == ""
    numbers = [struct.unpack_from("!HI", p, 2) for p in window.got]
    assert [ts for _, ts in numbers] == [struct.unpack_from("!I", p, 4)[0] for p in packets], "the window: in order too"
    assert [p[12:] for p in window.got] == [p[12:] for p in packets]


def test_a_doubled_packet_is_no_break(tmp_path):
    rt, _window, rec, av = _ordering(tmp_path)
    packets = _pictures(20)
    for n, packet in enumerate(packets):
        rt._see(packet, n * 0.002)
        if n == 25:
            rt._see(packet, n * 0.002)
    rec.stop(wait_s=5)
    assert len(av.muxed) == 20


def test_a_really_lost_packet_still_leaves_no_broken_picture(tmp_path):
    rt, _window, rec, av = _ordering(tmp_path)
    packets = _pictures(60, key_every=20)
    gone = 3 * 25 + 1  # inside picture 25: it and all up to the key frame 40 go
    for n, packet in enumerate(packets):
        if n != gone:
            rt._see(packet, n * 0.002)
    rt._see(packets[gone], 1.0)  # far too late: never put back
    rec.stop(wait_s=5)
    assert len(av.muxed) == 25 + 20
    assert [p.is_keyframe for p in av.muxed].index(True, 21) == 25


@pytest.mark.parametrize("silence", [0.05, 3.0])
@pytest.mark.parametrize("old", [3, 13, 30])
def test_the_camera_begun_again_soon_after_its_start_is_not_taken_for_late_packets(tmp_path, silence, old):
    rt, window, rec, av = _ordering(tmp_path)
    for n, packet in enumerate(_pictures(old, key_every=10)):
        rt._see(packet, n * 0.002)
    window.got.clear()
    again = [p[:-1] + b"\x07" for p in _pictures(40, key_every=10)]  # the same numbers and times, another picture
    for n, packet in enumerate(again):
        rt._see(packet, old * 3 * 0.002 + silence + n * 0.002)
    rec.stop(wait_s=5)
    assert len(window.got) == len(again)
    assert len(av.muxed) == old + 30, "from its second full frame on: the first one stands at the break itself"
    assert av.muxed[old].is_keyframe


def test_the_camera_begun_again_at_numbers_never_received_is_seen_at_once(tmp_path):
    """The station joined in the middle: the new stream's first numbers are late and it has never had them."""
    rt, window, rec, av = _ordering(tmp_path)
    packets = _pictures(200, key_every=10)
    for n, packet in enumerate(packets[360:420]):
        rt._see(packet, n * 0.002)
    window.got.clear()
    for n, packet in enumerate(p[:-1] + b"\x07" for p in packets):
        rt._see(packet, 0.2 + n * 0.002)
    rec.stop(wait_s=5)
    assert len(window.got) == len(packets)
    assert len(av.muxed) == 20 + 190, "from its second full frame on"


def test_the_old_streams_packets_are_forgotten_when_the_numbers_start_anew(tmp_path):
    rt, _window, rec, av = _ordering(tmp_path)
    old = _pictures(200, key_every=10)  # more than FecReceiver's JUMP_BACK: it starts anew by itself
    new = [p[:-1] + b"\x07" for p in _pictures(200, key_every=10)]
    new[301], new[302] = new[302], new[301]  # an ordinary swapped pair, under numbers the old stream had too
    for n, packet in enumerate(old + new):
        rt._see(packet, n * 0.002)
    rec.stop(wait_s=5)
    assert len(av.muxed) == 200 + 190


def test_a_doubled_packet_after_a_silence_is_no_new_stream(tmp_path):
    rt, _window, rec, av = _ordering(tmp_path)
    packets = _pictures(40, key_every=20)
    for n, packet in enumerate(packets):
        if n == 31:
            rt._see(packets[29], 0.7)  # a second copy of an older one, first after the stop
        rt._see(packet, n * 0.002 + (0.7 if n >= 31 else 0.0))
    rec.stop(wait_s=5)
    assert len(av.muxed) == 40


def test_another_drone_with_the_same_numbers_is_not_taken_for_late_packets(tmp_path):
    """Two cameras of one firmware begin with the same SSRC and numbers; the flight goes over to the other one."""
    rt, window, rec, _av = _ordering(tmp_path)
    packets = _pictures(5)
    for n, packet in enumerate(packets):
        rt._see(packet, n * 0.002)
    rt._relay = object()  # what _look sees when another relay stands in the old one's place
    rt._look()
    rt._sock, rt._dest = window, ("127.0.0.1", 9)
    window.got.clear()
    for n, packet in enumerate(packets):
        rt._see(packet, 0.05 + n * 0.002)
    rec.stop(wait_s=5)
    assert len(window.got) == len(packets)


def test_the_file_gets_the_time_a_kept_packet_came_at(tmp_path):
    rt, _window, rec, _av = _ordering(tmp_path)
    rec.stop(wait_s=5)
    fed = []
    rt._rec = type("Rec", (), {"feed": lambda self, packet, came: fed.append(round(came, 3))})()
    first, second, third = _pictures(1)
    for packet, now in ((first, 0.0), (third, 0.010), (second, 0.014)):
        rt._see(packet, now)
    assert fed == [100.0, 100.0, 99.996], "the clock stands at 100: the third packet had waited 4 ms"


def test_the_relay_gives_its_word_when_a_kept_packet_has_waited_enough():
    """The last packet before a silence, behind a lost one, goes on by itself, also while strangers' packets come."""
    port = _free_pair()
    relay = rtp_relay.RtpRelay(port, 0)
    relay.senders.ip = "127.0.0.1"
    rt = ThermalRuntime(Devices(), Connections(), None, look_ms=0)
    rt._look()
    rt._sock, rt._dest = Window(), ("127.0.0.1", 9)
    relay.on_thermal = rt._see
    assert relay.start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as cam:
            cam.sendto(rtp(1, 1, TRAIL), ("127.0.0.1", port + 1))
            cam.sendto(rtp(3, 2, TRAIL), ("127.0.0.1", port + 1))

            def both():
                cam.sendto(b"junk", ("127.0.0.1", port + 1))
                return len(rt._sock.got) == 2

            assert _wait(both)
    finally:
        relay.stop()
    assert relay.side_refused > 0 and relay.on_thermal == rt._see


def test_it_tells_how_many_packets_its_loss_is_of():
    """For the camera's «Авто»: its loss weighs by its packets (video_presets.link_loss)."""
    clock = [100.0]
    rt = ThermalRuntime(Devices(), Connections(), None, clock=lambda: clock[0], look_ms=0)
    assert rt.packets_sent == 0
    rt._look()
    for seq in (1, 2, 3, 6, 7, 8, 9, 10):
        rt._see(rtp(seq, 9, TRAIL, marker=True), 0.0)
    clock[0] += 1
    rt._look()
    assert (rt.packets_sent, rt.lossPct) == (10, 20.0)
    clock[0] += ct.LIVE_S + 1
    rt._look()
    assert rt.packets_sent == 0, "it does not come: nothing to weigh"


def _second_of(rt, clock, numbers, ssrc=0x7E57):
    """One second of these packet numbers: (packets its loss is of, loss %)."""
    for seq in numbers:
        rt._see(rtp(seq, seq // 10 * 3600, TRAIL, ssrc=ssrc), 0.0)
    clock[0] += 1
    rt._look()
    return rt.packets_sent, rt.lossPct


def test_the_hole_of_an_outage_is_not_its_loss():
    """By the main video's rule (rtp_relay.Outages)."""
    rt, clock = _counting()

    def come(numbers):
        for n in numbers:
            clock[0] = 100.0 + n * 0.066
            rt._see(rtp(n, n * 3600, TRAIL), 0.0)

    come(range(20))
    come(range(60, 70))  # 2.6 s of nothing, 40 packets cut off
    clock[0] += 0.01
    rt._look()
    assert (rt.packets_sent, rt.lossPct) == (30, 0.0)
    come(range(71, 90, 2))  # and ordinary loss right after it
    clock[0] += 0.01
    rt._look()
    assert 44 <= rt.lossPct <= 50.0  # the first moment of the return is still the outage's (OUTAGE_EDGE_S)


def test_a_link_that_keeps_breaking_is_its_loss():
    rt, clock = _counting()
    seen = []
    for n in range(15 * 20):
        if n % 25 < 16:  # 1.1 s come, 0.6 s do not
            clock[0] = 100.0 + n * 0.066
            rt._see(rtp(n, n * 3600, TRAIL), 0.0)
        if n % 15 == 14:
            clock[0] = 100.0 + (n + 0.5) * 0.066
            rt._look()
            seen.append(rt.lossPct)
    assert sum(seen[4:]) / len(seen[4:]) > 25


def _counting(connections=None, devices=None):
    clock = [100.0]
    rt = ThermalRuntime(devices or Devices(), connections or Connections(), None, clock=lambda: clock[0], look_ms=0)
    rt._look()
    return rt, clock


def test_a_late_packet_is_no_loss():
    """Fourth review of PR 965: each packet that came late counted about two lost ones, and this figure steers «Авто»."""
    numbers = list(range(1, 301))
    swapped = numbers[:]
    for at in range(10, 290, 20):
        swapped[at], swapped[at + 1] = swapped[at + 1], swapped[at]
    late = numbers[:]
    late.insert(105, late.pop(100))
    twice = numbers[:]
    twice.insert(105, twice[100])
    for order in (numbers, swapped, late, twice):
        rt, clock = _counting()
        assert _second_of(rt, clock, order) == (300, 0.0)
    rt, clock = _counting()  # the numbers go round (65535, then 0): late there too
    round_ = [n & 0xFFFF for n in (*range(65500, 65535), 65536, 65535, *range(65537, 65600))]
    assert _second_of(rt, clock, round_) == (100, 0.0)


def test_a_real_loss_still_counts_also_where_the_numbers_go_round():
    rt, clock = _counting()
    assert _second_of(rt, clock, [n for n in range(1, 101) if n not in (40, 41, 70)]) == (100, 3.0)
    rt, clock = _counting()
    gone = (65534, 65535, 65536, 65537, 65560)
    numbers = [n & 0xFFFF for n in range(65500, 65600) if n not in gone]
    assert _second_of(rt, clock, numbers) == (100, 5.0)
    assert _second_of(rt, clock, [n & 0xFFFF for n in range(65600, 65700) if n % 10]) == (100, 10.0)


def test_a_new_stream_starts_the_count_afresh():
    """The camera's stream started again (another SSRC, or its numbers from far back), another way or another drone: the
    step between the numbers is no loss, and what is lost after it counts."""
    rt, clock = _counting()
    assert _second_of(rt, clock, range(1, 151)) == (150, 0.0)
    assert _second_of(rt, clock, range(700, 850), ssrc=5) == (150, 0.0)
    assert _second_of(rt, clock, [n for n in range(100, 200) if n != 150], ssrc=5) == (100, 1.0), "from far back"
    conn, devices = Connections(), Devices()
    rt, clock = _counting(conn, devices)
    assert _second_of(rt, clock, range(1, 151)) == (150, 0.0)
    conn.relay = Relay()
    rt._look()
    assert _second_of(rt, clock, range(700, 850)) == (150, 0.0), "another relay"
    devices.activeId = "another"
    rt._look()
    assert _second_of(rt, clock, range(1400, 1550)) == (150, 0.0), "another drone"


def test_a_new_relay_gives_the_window_a_new_address(tmp_path):
    """Bench 2.1.33: the relay changed (a camera restart) and the pictures went to a new loopback port while the window
    kept the same SDP name, so its player never looked again. Now the port is in the name: a new address, a changed()
    signal, and the old file goes."""
    import push_video

    conn = Connections()
    rt = ThermalRuntime(Devices(), conn, tmp_path, look_ms=0)
    ports = iter([40001, 40002])
    original = push_video.free_loopback_port
    push_video.free_loopback_port = lambda: next(ports)
    seen = []
    rt.changed.connect(lambda: seen.append(rt.url))
    try:
        rt._look()
        first = rt.url
        conn.relay = type(conn.relay)()  # the camera restarted: a new relay
        rt._look()
    finally:
        push_video.free_loopback_port = original
    assert first.endswith("push-cam-thermal-40001.sdp") and rt.url.endswith("push-cam-thermal-40002.sdp")
    assert rt.url in seen
    assert not (tmp_path / "push-cam-thermal-40001.sdp").exists()
    assert "m=video 40002 " in (tmp_path / "push-cam-thermal-40002.sdp").read_text(encoding="ascii")


def test_no_relay_no_thermal_window():
    rt = ThermalRuntime(Devices(), type("C", (), {"relay_for": lambda self, d: None})(), None, look_ms=0)
    rt._look()
    assert rt.url == "" and not rt.can_receive("cam") and not rt.available


def test_runtime_time_source_is_monotonic_by_default():
    rt = ThermalRuntime(Devices(), Connections(), None, look_ms=0)
    assert rt._clock is time.monotonic


class StreamPip:
    def __init__(self, stream):
        self.stream = stream
        self.streamOn = True
        self.deviceName = "Тепловізор USB (P2 Pro)"

    def _stream(self):
        return self.stream


def test_the_rate_is_an_average_over_four_seconds(tmp_path):
    """Bench 2026-12-25: 64 kbit/s asked, a whole picture every 2 s fell into one second: the bar jumped 46-160."""
    clock = [100.0]
    rt = ThermalRuntime(Devices(), Connections(), tmp_path, clock=lambda: clock[0], look_ms=0, recorder=Recorder)
    rt.pip = StreamPip({"on": True, "paused": False})
    rt._look()
    shown, seq = [], 0

    def second(packets):
        nonlocal seq
        for _ in range(packets):
            rt._see(rtp(seq, seq, b"\0" * 988, marker=True), 0.0)
            seq += 1
        clock[0] += 1.0
        rt._look()
        shown.append(rt.kbps)

    one = (1000 + 28) * 8 / 1000
    for i in range(12):
        second(16 if i % 2 else 4)
    assert all(abs(k - 10 * one) <= 1 for k in shown[3:]), shown
    for _ in range(4):
        second(30)
    assert shown[-1] == round(30 * one)  # a real change is there after 4 s
    clock[0] += ct.LIVE_S + 1
    rt._look()
    assert rt.kbps == 0
    second(5)
    assert shown[-1] <= round(5 * one)  # nothing of before the break


def test_the_station_counts_what_really_arrives_and_its_breaks(tmp_path):
    clock = [100.0]
    rt = ThermalRuntime(Devices(), Connections(), tmp_path, clock=lambda: clock[0], look_ms=0, recorder=Recorder)
    rt.pip = StreamPip({"on": True, "paused": False})
    rt._look()  # hooked, counting from now
    for i in range(25):  # one second: 25 pictures of 2 packets of 1000 bytes
        rt._see(rtp(2 * i, i, b"\0" * 988), 0.0)
        rt._see(rtp(2 * i + 1, i, b"\0" * 988, marker=True), 0.0)
    clock[0] += 1.0
    rt._look()
    assert rt.live and rt.fps == 25.0 and rt.kbps == round(50 * (1000 + 28) * 8 / 1000)
    assert rt.state() == "live" and rt.breaks == 0
    clock[0] += ct.LIVE_S + 1
    rt._look()
    assert not rt.live and rt.kbps == 0 and rt.breaks == 1 and rt.state() == "lost"
    rt.pip.stream = {"on": True, "paused": True}
    assert rt.state() == "paused"
    rt.pip._state = {"level": 3, "mjpg": {"fps": 0, "why": "cpu"}}
    assert rt.state() == "paused-camera", "an MJPG camera 2 gives way to the main video"
    rt.pip._state = {"level": 0, "mjpg": {"fps": 0, "why": "cpu"}}
    assert rt.state() == "paused"
    rt.pip._state = {"level": 0, "slow": "heat"}
    assert rt.state() == "overheated", "the only stop of a firmware that slows it instead"
    rt.pip.streamOn = False
    assert rt.state() == ""
    dvr = Dvr()
    rt.attach_dvr(dvr)
    dvr.recording, dvr.path = True, tmp_path / "g.mp4"
    dvr.recordingChanged.emit()
    assert Recorder.made[-1].path == tmp_path / "g — Тепловізор USB (P2 Pro).mp4"


def test_the_black_box_tells_the_second_streams_breaks_apart():
    import flight_log

    tell = flight_log.WATCHED["thermal"]
    assert tell("", "live") == "Друге відео (USB) іде"
    assert tell("live", "lost") == "Друге відео (USB) зникло"
    assert tell("live", "paused").startswith("Друге відео (USB) на паузі")
    assert "процесор" in tell("live", "paused-camera")
    assert "перегрілась" in tell("live", "overheated") and "пауз" not in tell("live", "overheated")
    assert tell("live", "") == "Друге відео (USB) вимкнено" and tell("", "") == ""


def test_the_second_file_only_when_the_pilot_chose_it(tmp_path):
    rt = ThermalRuntime(Devices(), Connections(), tmp_path, look_ms=0, recorder=Recorder)
    dvr = Dvr()
    dvr.options = {"second": "0"}  # the default: «лише основне»
    rt.attach_dvr(dvr)
    made = len(Recorder.made)
    dvr.recording, dvr.path = True, tmp_path / "h.mp4"
    dvr.recordingChanged.emit()
    assert len(Recorder.made) == made
    dvr.recording = False
    dvr.recordingChanged.emit()
    dvr.options = {"second": "1"}
    dvr.recording = True
    dvr.recordingChanged.emit()
    assert len(Recorder.made) == made + 1


def test_capture_is_only_on_the_main_video():
    """Owner decision B: a right click in the USB camera's window never captures a target."""
    from pathlib import Path as P

    here = P(__file__).parent
    window = (here / "ExtraVideoWindow.qml").read_text(encoding="utf-8")
    assert "pickEnabled: true" not in window and "cameraZone" not in window
    assert "property bool pickEnabled: false" in (here / "VideoZoom.qml").read_text(encoding="utf-8")


def test_shift_u_swaps_camera_2_and_the_capture_follows_the_big_view():
    """Owner 2026-12-16: Shift+U is the generic swap of «Камера 2 · USB» with the main video (the main video in the small
    window, never gone); «основна камера — це та, яка розгорнута на весь екран»: the right click captures on the camera
    that is big, its player feeds the station's tracker, the target's frame and zoom draw over it, a held target is let go
    on the swap with a line. The recording and the broadcast follow the swap: test_record_composite_qml.py."""
    here = Path(__file__).parent
    main = (here / "Main.qml").read_text(encoding="utf-8")
    window = (here / "ExtraVideoWindow.qml").read_text(encoding="utf-8")
    notes = (here / "FlightMessages.qml").read_text(encoding="utf-8")
    assert 'sequence: "Shift+U"' in main and "onActivated: w.swapThermal()" in main
    assert 'win.streamKind === "thermal"' in main and "swapWithWindow(i);" in main
    # the camera is told which one is big: swapped in, or its window opened whole (owner 2026-12-24)
    assert "win.channel === 1 && (i === mainSource || win.fullscreen === true)" in main
    assert "secondPresets.setBig(cameraTwoBig);" in main
    assert "readonly property Item bigWindow:" in main and "cameraZone.setOnSecond(bigWindow !== null)" in main
    assert "tracked: w.bigWindow === null" in main and "tracked: root.shownAsMain" in window
    assert "video: w.setupMode ? setupPicture : (w.bigWindow ? w.bigWindow.videoItem : videoOut)" in main
    assert "pickEnabled: root.pickAllowed && root.shownAsMain && !root.fullscreen" in window
    assert "onPicked: function(fx, fy) { root.picked(fx, fy) }" in window and "cameraZone.click(fx, fy);" in main
    assert "function showCaptureHint(text)" in notes and "Ціль відпущено" in main
    assert "лише на основному відео" not in notes + main


def test_the_second_stream_counts_its_own_losses_and_unevenness(tmp_path):
    """Owner 2026-12-16: each stream's own row and chart lines — the second stream's losses (gaps in its RTP numbers)
    and jitter, apart from the main video's."""
    clock = [100.0]
    rt = ThermalRuntime(Devices(), Connections(), tmp_path, clock=lambda: clock[0], look_ms=0, recorder=Recorder)
    rt.pip = StreamPip({"on": True, "paused": False})
    rt._look()
    for i in range(100):  # 100 packets numbered, every tenth lost, evenly 10 ms apart at 90 kHz
        clock[0] += 0.01
        if i % 10 != 3:
            rt._see(rtp(i, i * 900, b"\0" * 100, marker=True), 0.0)
    rt._look()
    assert rt.lossPct == 10.0 and rt.jitterMs < 1.0
    for i in range(100, 200):  # none lost; every other packet 40 ms late
        clock[0] += 0.01 + (0.04 if i % 2 else -0.04)
        rt._see(rtp(i, i * 900, b"\0" * 100, marker=True), 0.0)
    clock[0] += 0.01
    rt._look()
    assert rt.lossPct == 0.0 and rt.jitterMs > 20.0
    clock[0] += 0.01
    rt._see(rtp(40000, 0, b"\0" * 100), 0.0)  # the camera's stream restarted: not a loss of 40000 packets
    rt._see(rtp(40001, 900, b"\0" * 100), 0.0)
    rt._look()
    assert rt.lossPct == 0.0


def _in_step(pictures, times, since=0, worst=0.05):
    """Each picture stands where the camera took it (its clock: 5 s at the file's start)."""
    for (_, own), seconds in list(zip(pictures, times))[since:]:
        assert abs(seconds - (own - 5)) < worst, (own - 5, seconds)


@pytest.mark.parametrize("stop_s", (4.2, 7.7, 30.0))
@pytest.mark.parametrize("quicker", (12, 3), ids=("in a flash", "three times as fast"))
@pytest.mark.parametrize("before", (9.96, 10.0, 14.0))
def test_pictures_the_link_held_stand_where_they_were_taken(tmp_path, stop_s, quicker, before):
    """Virtual camera, 2026-12-28: after 7.7 s about 175 pictures were squeezed into 0.6 s of the file."""
    pictures, now = [], 0.0
    for n in range(round((before + stop_s * 2 + 30) * 25)):
        taken = n / 25
        stands = before < taken <= before + stop_s
        now = max(taken, before + stop_s if stands else 0.0, now + 1 / 25 / quicker if now > taken else 0.0)
        pictures.append((100 + now, 5 + taken))
    _in_step(pictures, _file_times(tmp_path, pictures, zero=lambda: 100.0))


def test_held_pictures_with_a_part_lost_and_a_second_stop_stay_in_step(tmp_path):
    pictures = [(100 + n / 25, 5 + n / 25) for n in range(250)]
    pictures += [(122 + (n - 400) / 300, 5 + n / 25) for n in range(400, 450)]  # the oldest 6 s are lost
    pictures += [(125 + (n - 450) / 300, 5 + n / 25) for n in range(450, 625)]  # it stood again for 3 s
    pictures += [(100 + n / 25, 5 + n / 25) for n in range(640, 1400)]
    _in_step(pictures, _file_times(tmp_path, pictures, zero=lambda: 100.0))


def test_a_restart_whose_clock_lands_ahead_is_not_taken_for_held_pictures(tmp_path):
    """Away for 40 s, and its new clock is 5 s past the old one: late by 35 s, but it comes no faster than it is taken."""
    before = [(100 + n / 25, 5 + n / 25) for n in range(250)]
    after = [(150 + n / 25 + n % 3 * 0.02, 20 + n / 25) for n in range(500)]
    times = _file_times(tmp_path, before + after, zero=lambda: 100.0)
    assert all(abs(t - (at - 100)) < 0.07 for (at, _), t in zip(before + after, times))


def test_a_record_stopped_right_after_a_long_stop_of_the_link_keeps_its_last_pictures(tmp_path):
    pictures = [(100 + n / 25, 5 + n / 25) for n in range(250)] + [(118 + n / 999, 15 + n / 25) for n in range(5)]
    assert len(_file_times(tmp_path, pictures, zero=lambda: 100.0)) == 255


@pytest.mark.parametrize("when", ("recording", "closing"))
def test_the_pilot_is_told_once_that_camera_twos_file_broke(tmp_path, when):
    """Audit 2026-12-31, finding 15: the error was kept in the recorder and shown nowhere."""
    rt = ThermalRuntime(Devices(), Connections(), tmp_path, look_ms=0, recorder=Recorder)
    dvr, told = Dvr(), []
    dvr.second_failed = lambda: told.append(1)
    rt.attach_dvr(dvr)
    dvr.recording, dvr.path = True, tmp_path / "f.mp4"
    dvr.recordingChanged.emit()
    rec = Recorder.made[-1]
    rec.working = True
    rt._look()
    assert not told
    if when == "closing":
        dvr.recording = False
        dvr.recordingChanged.emit()
        rt._look()
    rec.error, rec.working = "disk", False
    rt._look()
    rt._look()
    dvr.recording = False
    dvr.recordingChanged.emit()
    rt._look()
    assert told == [1]


@pytest.mark.parametrize("when", ("recording", "closing"))
def test_camera_twos_file_on_the_disk_the_main_record_has_left_is_named_at_once(tmp_path, when):
    """Second review of PR 1086: it was said only when the disk let its recorder go."""
    rt = ThermalRuntime(Devices(), Connections(), tmp_path, look_ms=0, recorder=Recorder)
    dvr, told, left = Dvr(), [], []
    dvr.second_failed = lambda: told.append(1)
    dvr.left_behind = lambda path: Path(path).parent in left
    rt.attach_dvr(dvr)
    dvr.recording, dvr.path = True, tmp_path / "usb" / "f.mp4"
    dvr.recordingChanged.emit()
    Recorder.made[-1].working = True
    left.append(tmp_path / "another")
    rt._look()
    assert not told
    if when == "closing":
        dvr.recording = False
        dvr.recordingChanged.emit()
    left.append(tmp_path / "usb")
    rt._look()
    rt._look()
    assert told == [1]


def test_a_disk_that_takes_no_more_is_the_recorders_error(tmp_path):
    rec = ThermalRecorder(tmp_path / "no such folder" / "t.mp4")
    import test_dvr_own

    test_dvr_own.feed_thermal(rec, lambda n: (50 + n * 0.04, n * 0.04))
    rec.stop(wait_s=5)
    assert rec.error and not rec.working


def test_a_disk_that_hangs_at_the_end_is_the_recorders_error(tmp_path, monkeypatch):
    """Review of PR 1086: the file's end was waited for, and nobody looked whether it came."""
    import threading

    import camera_thermal
    import crash_mp4
    import test_dvr_own

    goes_on, real = threading.Event(), crash_mp4.DiskFile
    monkeypatch.setattr(camera_thermal, "DISK_WAIT_S", 0.2, raising=False)
    monkeypatch.setattr(crash_mp4, "DiskFile", lambda path: real(path, sync=lambda fd: goes_on.wait(20)))
    try:
        rec = ThermalRecorder(tmp_path / "t.mp4")
        test_dvr_own.feed_thermal(rec, lambda n: (50 + n * 0.04, n * 0.04))
        rec.stop(wait_s=5)
        assert rec.frames and rec.error and not rec.working
    finally:
        goes_on.set()


def test_stopping_a_recorder_that_died_does_not_hold_the_screen(tmp_path):
    """Review of PR 1086: its full queue was waited for half a second on the screen's thread."""
    import types

    def refuse(*_args, **_kwargs):
        raise OSError("no")

    rec = ThermalRecorder(tmp_path / "t.mp4", av_module=types.SimpleNamespace(open=refuse))
    import test_dvr_own

    test_dvr_own.feed_thermal(rec, lambda n: (50 + n * 0.04, n * 0.04))
    rec._thread.join(5)
    assert rec.error and not rec.working
    for n in range(3000):
        rec.feed(b"x" * 20, 60.0)
    assert rec.dropped > 0, "its queue has an end"
    began = time.monotonic()
    rec.stop()
    assert time.monotonic() - began < 0.2
