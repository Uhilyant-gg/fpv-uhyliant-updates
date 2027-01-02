"""The recorder of a real link (link_recorder): off as a rule, never in the way of the video, nothing private in its file."""

from __future__ import annotations

import gzip
import json
import socket
import struct
import threading
import time
from datetime import datetime

import flight_log as fl
import link_recorder as lr
import pytest
from PySide6.QtCore import QSettings
from rtp_relay import RtpRelay
from test_control_handover import pilot_and_reader
from test_rtp_relay import packet as video

ROOM = lambda _folder: 1 << 40  # noqa: E731


def rtp(seq, ts=0, kind=97, body=100):
    return struct.pack("!BBHII", 0x80, kind, seq & 0xFFFF, ts, 7) + bytes(body)


def lines(path):
    with gzip.open(path, "rt", encoding="ascii") as file:
        return [json.loads(text) for text in file]


def of(rows, kind):
    return [r for r in rows if r.get("k") == kind]


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def quiet(folder, clock=None, **more):
    return lr.LinkRecorder(folder, clock=clock or Clock(), threaded=False, free=ROOM, **more)


def test_off_unless_asked_for():
    assert not lr.wanted({}) and not lr.wanted({lr.ENV: "0"}) and lr.wanted({lr.ENV: "1"})
    assert RtpRelay(1, 2).tape is None


def test_packets_of_every_kind_keep_their_arrival_size_and_number(tmp_path):
    clock = Clock()
    rec = quiet(tmp_path, clock)
    start = clock.t
    for at, data in (
        (0.001, rtp(65535, 3000)),
        (0.0015, rtp(2, 3000)),  # 0 and 1 lost; the number went round
        (0.0016, rtp(1, 3000)),  # late
        (0.002, rtp(9, 900, kind=99, body=500)),
        (0.003, rtp(4, 5, kind=98)),
        (0.004, b"UF" + bytes([2, 0]) + struct.pack("!HBBI", 65535, 10, 2, 7) + bytes(90)),
        (0.005, b"UHUDP1"),
        (0.006, b""),
    ):
        rec.packet(data, start + at)
    rec.control(41)
    rec.control(44)
    rec.close()
    rows = lines(tmp_path / lr.FILE)
    assert rows[0]["format"] == "uh-link" and rows[-1] == {"k": "end", "why": "closed", "dropped": 0}
    (video,) = of(rows, "v")
    assert (video["t"], video["dt"], video["n"], video["dn"]) == (1000, [0, 500, 100], 65535, [0, 3, -1])
    assert video["b"] == [112] * 3 and video["ts"] == 3000
    assert of(rows, "w")[0]["b"] == [512] and of(rows, "a")[0]["n"] == 4
    assert of(rows, "s")[0]["n"] == [65535]
    assert of(rows, "c")[0]["dn"] == [0, 3]


def test_a_standing_disk_never_holds_the_video(tmp_path, monkeypatch):
    """The writer hangs in the disk; the relay's thread goes on, past the queue's end the packets are only counted."""
    monkeypatch.setattr(lr, "QUEUE_MAX", 500)
    monkeypatch.setattr(lr, "WRITE_S", 0.01)
    rec = lr.LinkRecorder(tmp_path, free=ROOM)
    file, stuck, go = rec._file, threading.Event(), threading.Event()

    class Hanging:
        def write(self, _text):
            stuck.set()
            go.wait(20)

    rec._file = Hanging()
    rec.packet(rtp(0), time.perf_counter())
    assert stuck.wait(5)
    longest = 0.0
    for seq in range(2000):
        began = time.perf_counter()
        rec.packet(rtp(seq), began)
        longest = max(longest, time.perf_counter() - began)
    assert rec.dropped >= 1500 and len(rec._in) <= 500
    assert longest < 0.2, "never the disk's wait"
    began = time.perf_counter()
    assert rec.close()["ended"] == "stuck"
    assert time.perf_counter() - began < lr.CLOSE_S + 0.4, "the sticks do not wait for the disk"
    rec._file = file
    go.set()
    for thread in rec._threads:
        thread.join(5)
    file.close()


def unit(kind, *body):
    return bytes([kind << 1, 1, *body])


def test_whole_pictures_and_parameter_sets_are_told_without_the_picture(tmp_path):
    clock = Clock()
    rec = quiet(tmp_path, clock)
    sps, pps = unit(33, 7, 8), unit(34, 9)
    joined = unit(48) + b"".join(len(n).to_bytes(2, "big") + n for n in (sps, pps, unit(1, 200, 201)))

    def came(seq, payload, kind=97):
        rec.packet(rtp(seq, kind=kind, body=0) + payload, clock.t + seq / 1000, "h265")

    came(1, sps)
    came(2, unit(1, 222, 223, 224))  # an ordinary picture
    came(3, joined)
    came(4, unit(49, 0x80 | 20, 222, 223, 224), kind=99)  # a whole picture's first piece, then the next one
    came(5, unit(49, 20, 222, 223, 224), kind=99)
    came(6, unit(48) + b"\0\4" + unit(1, 222, 223))
    came(7, unit(19, 222, 223, 224))
    came(8, sps, kind=98)  # the sound
    came(9, unit(48) + b"\xff")  # cut short
    rec.close()
    (line,) = of(lines(tmp_path / lr.FILE), "h")
    assert line["rows"] == [
        [1000, 0, 1, [33], [sps.hex()]],
        [3000, 0, 3, [33, 34, 1], [sps.hex(), pps.hex()]],
        [4000, 1, 4, [20], []],
        [7000, 0, 7, [19], []],
    ]


def heads_of(folder):
    return [row for line in of(lines(folder / lr.FILE), "h") for row in line["rows"]]


PICTURE = b"\xde\xad\xbe\xef" * 20


@pytest.mark.parametrize("codec", ["h264", "", "vp9"])
@pytest.mark.parametrize("kind", [96, 97, 127])
def test_h264_and_an_unknown_codec_never_leave_a_picture_in_the_file(tmp_path, codec, kind):
    rec = quiet(tmp_path)
    relay = RtpRelay(1, 2, codec=codec)
    rec.follow(relay, "")
    for seq, head in enumerate(
        (b"\x41\x9a", b"\x61\x9a", b"\x65\x88", b"\x40\x01", b"\x42\x01", b"\x60\x01\0\x54\x42\x01")
    ):
        relay._tape(rtp(seq, kind=kind, body=0) + head + PICTURE, 100.1)
    rec.close()
    with gzip.open(tmp_path / lr.FILE, "rt", encoding="ascii") as file:
        assert "deadbeef" not in file.read()
    assert heads_of(tmp_path) == []


def test_the_codec_follows_the_stream_when_it_changes_in_flight(tmp_path):
    rec = quiet(tmp_path)
    old, new, other = RtpRelay(1, 2), RtpRelay(1, 2, codec="h264"), RtpRelay(1, 2)
    sps = unit(33, 7, 8)
    rec.follow(old, "")
    tape = old.tape
    old._tape(rtp(1, body=0) + sps, 100.001)
    old._tape(rtp(2, body=0) + b"\x41\x9a" + PICTURE, 100.002)  # the camera changed, the relay does not know yet
    rec.follow(new, "")
    new._tape(rtp(3, body=0) + b"\x42\x01" + PICTURE, 100.003)
    new._tape(rtp(4, kind=99, body=0) + sps, 100.004)  # camera 2 stays H.265
    old.tape = tape  # its thread's last packet, after the change
    old._tape(rtp(5, body=0) + sps, 100.005)
    rec.follow(other, "")
    other._tape(rtp(6, kind=96, body=0) + sps, 100.006)
    rec.close()
    assert [(row[1], row[2], row[4]) for row in heads_of(tmp_path)] == [
        (0, 1, [sps.hex()]), (1, 4, [sps.hex()]), (0, 5, [sps.hex()]), (0, 6, [sps.hex()])
    ]  # fmt: skip


def test_a_set_too_long_to_be_one_is_not_written(tmp_path):
    rec = quiet(tmp_path)
    long, right = unit(33) + bytes(lr.SET_BYTES), unit(33) + bytes(lr.SET_BYTES - 2)
    rec.packet(rtp(1, body=0) + long, 100.001, "h265")
    rec.packet(rtp(2, body=0) + unit(48) + len(long).to_bytes(2, "big") + long, 100.002, "h265")
    rec.packet(rtp(3, body=0) + right, 100.003, "h265")
    rec.close()
    assert [row[3:] for row in heads_of(tmp_path)] == [[[33], []], [[33], []], [[33], [right.hex()]]]


def test_the_relays_thread_pays_next_to_nothing(tmp_path):
    rec, data = quiet(tmp_path), rtp(1, body=1400)
    best = 1.0
    for _ in range(5):
        rec._in.clear()
        began = time.perf_counter()
        for _ in range(5000):
            rec.packet(data, 1.0)
        best = min(best, (time.perf_counter() - began) / 5000)
    assert best < 20e-6
    rec.close()


def test_the_file_has_no_address_name_position_or_key(tmp_path):
    rec = quiet(tmp_path)
    rec.follow(None, "10.47.1.5")
    secret = {"lat": 50.4501, "lon": 30.5234, "device": "Сокіл", "host": "192.168.7.31", "key": "tellnoone"}
    status = {
        **secret,
        "frames": 5,
        "ageMs": 12,
        "state": "active",
        "video": {"bitrateKbps": 3000, **secret},
        "fec": {},
    }
    rec.status(100.0, 7, status)
    rec.slow({**secret, "pingMs": 30, "dishState": 1, "path": "tunnel", "preset": "Сокіл", "dishOutage": "Сокіл"})
    rec.close()
    with gzip.open(tmp_path / lr.FILE, "rt", encoding="ascii") as file:
        text = file.read()
    for word in ("50.45", "30.52", "\\u0421\\u043e\\u043a\\u0456\\u043b", "192.168", "10.47", "tellnoone"):
        assert word not in text, word
    rows = lines(tmp_path / lr.FILE)
    assert {k: v for k, v in of(rows, "x")[0].items() if k != "t"} == {
        "k": "x", "path": "tunnel", "pingMs": 30, "dishState": 1}  # fmt: skip
    assert of(rows, "q")[0]["row"][2:7] == [5, 12, 7, "active", 3000]
    assert not {"lat", "lon", "heading", "speed", "alt", "preset", "dishOutage"} & set(lr.SLOW)


def test_the_path_is_said_without_its_address():
    assert lr.path_kind("10.47.1.5") == "tunnel"
    assert lr.path_kind("192.168.1.20") == "lan" and lr.path_kind("fe80::1") == "lan"
    assert lr.path_kind("8.8.8.8") == "other" and lr.path_kind("") == "" and lr.path_kind("camera.local") == ""


def test_it_ends_by_itself_at_its_limits_and_the_file_stays_whole(tmp_path):
    clock = Clock()
    for name, more, after in (("size", {"limit_bytes": 1}, 3), ("time", {"limit_s": 60}, 61)):
        (tmp_path / name).mkdir()
        rec = quiet(tmp_path / name, clock, **more)
        clock.t += after
        rec.packet(rtp(1), clock.t)
        rec.write()
        rec.packet(rtp(2), clock.t)
        assert rec.close()["ended"] == name
        rows = lines(tmp_path / name / lr.FILE)
        assert rows[-1]["why"] == name and rows[-1]["dropped"] == 1 and len(of(rows, "v")) == 1
    room = [1 << 40]
    rec = lr.LinkRecorder(tmp_path, clock=clock, threaded=False, free=lambda _: room[0])
    room[0] = 1 << 20
    clock.t += 11
    rec.write()
    assert rec.close()["ended"] == "disk"
    with pytest.raises(OSError):
        lr.LinkRecorder(tmp_path, threaded=False, free=lambda _: 1 << 20)


def sidecar(sock, stop, sizes=True):
    """A camera's encoder as Waybeam's «sidecar» answers: clock exchanges, and a frame's times after each."""
    sock.settimeout(0.05)
    while not stop.is_set():
        try:
            data, who = sock.recvfrom(64)
        except (TimeoutError, OSError):
            continue
        _, _, kind, number = struct.unpack(">IBBxxQ", data)
        assert kind == 3
        sock.sendto(struct.pack(">IBBxxQQQ", lr.SIDECAR_MAGIC, 1, 4, number, 500, 600), who)
        flags = 6 if sizes else 0
        frame = struct.pack(">IBBBBIIQQHHQQ", lr.SIDECAR_MAGIC, 1, 2, 0, flags, 7, 3000, 5, 1000, 65535, 12, 900, 1300)
        if sizes:
            frame += struct.pack(">IBBBBBBH", 15000, 2, 0, 0, 0, 0, 0, 0) + struct.pack(">BBxxIII", 0, 0, 3, 0, 9)
        sock.sendto(frame, who)


@pytest.mark.parametrize("sizes", [True, False])
def test_through_a_real_relay_with_the_cameras_own_frame_times(tmp_path, monkeypatch, sizes):
    camera, player = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2))
    for sock in (camera, player):
        sock.bind(("127.0.0.1", 0))
    player.settimeout(5)
    monkeypatch.setattr(lr, "SIDECAR_PORT", camera.getsockname()[1])
    stop = threading.Event()
    thread = threading.Thread(target=sidecar, args=(camera, stop, sizes), daemon=True)
    thread.start()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    relay = RtpRelay(port, player.getsockname()[1])
    assert relay.start()
    rec = lr.LinkRecorder(tmp_path, free=ROOM)
    try:
        rec.follow(relay, "127.0.0.1")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:
            for seq in range(20):
                out.sendto(video(seq, 3000), ("127.0.0.1", port))
                player.recv(2048)  # the video goes on as it did
        until = time.monotonic() + 10
        while rec._prober._n < 5 and time.monotonic() < until:
            time.sleep(0.02)
        time.sleep(0.1)
    finally:
        rec.close(timeout=5)
        relay.stop()
        stop.set()
        thread.join(5)
        camera.close()
        player.close()
    assert relay.tape is None
    rows = lines(tmp_path / lr.FILE)
    assert sum(len(v["b"]) for v in of(rows, "v")) == 20
    answered = [r for p in of(rows, "p") for r in p["rows"] if r[3] is not None]
    assert answered and all(t4 >= t1 and (t2, t3) == (500, 600) for t1, t2, t3, t4 in answered)
    told = of(rows, "f")[0]["rows"][0][1:]
    assert told == [3000, 65535, 12, 1000, 1300, 900, *((15000, 2, 3) if sizes else (None, None, None))]


def test_a_camera_without_frame_times_is_asked_seldom():
    """Another firmware: a question a second, not fifty."""

    class Recorder:
        _start = 0.0

    prober = lr.Prober(Recorder(), Clock())
    assert prober.every(1.0) == lr.PROBE_S and prober.every(6.0) == lr.QUIET_PROBE_S
    prober._heard = 5.0
    assert prober.every(6.0) == lr.PROBE_S


def test_an_unanswered_exchange_is_kept_as_lost(tmp_path):
    clock = Clock()
    rec = quiet(tmp_path, clock)

    class Dead:
        def sendto(self, *_):
            raise OSError("no route")

    rec._prober.host = "camera"
    rec._prober.ask(Dead(), clock.t)
    clock.t += lr.LOST_S + 1
    rec._prober.ask(Dead(), clock.t)
    rec.close()
    assert of(lines(tmp_path / lr.FILE), "p")[0]["rows"] == [[0, None, None, None]]


def test_a_broken_recorder_leaves_the_relay_working():
    relay = RtpRelay(1, 2)

    def broken(_data, _now, _codec):
        raise ValueError

    relay.tape = broken
    relay._tape(rtp(1), 0.0)
    assert relay.tape is None


class Agent:
    tape = None


def black_box(tmp_path, tape):
    return fl.BlackBoxRuntime(
        lambda: {"fps": 30, "armed": True},
        lambda: {"camera": "K", "cameraId": "abc"},
        settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat),
        default_folder=str(tmp_path / "box"),
        now=lambda: datetime(2026, 12, 25, 10, 0, 0),
        recorder_sample=lambda slow: {"fps": 30, "pingMs": 31, "lat": 50.45} if slow else {"fps": 30},
        run_async=False,
        link_tape=tape,
    )


def test_a_flight_is_recorded_into_its_own_folder(tmp_path):
    agent, relay = Agent(), RtpRelay(1, 2)
    tape = lr.FlightTape(
        agent,
        relay=lambda: relay,
        host=lambda: "10.47.1.5",
        dish=lambda: {"upMbps": 12.5, "latitude": 50.45},
        make=lambda folder: lr.LinkRecorder(folder, threaded=False, free=ROOM),
    )
    box = black_box(tmp_path, tape)
    box.setActive(True)
    assert agent.tape is tape.recorder is not None
    assert relay.tape == agent.tape.packet
    folder = box._log.folder
    copy = folder / lr.FILE
    path = tape.recorder.path
    kept = {}
    stop = tape.stop
    tape.stop = lambda: kept.update(stop(), rows=lines(path)) if tape.recorder else {}  # a short flight's folder goes
    box.setActive(False)
    assert path == copy and agent.tape is None and relay.tape is None
    (second,) = of(kept["rows"], "x")  # of the flight's very first moment
    assert second["path"] == "tunnel" and second["pingMs"] == 31 and second["dishUpMbps"] == 12.5
    assert "50.45" not in json.dumps(kept["rows"])


@pytest.mark.parametrize("refused", ["link-recorder", "link-prober"])
def test_no_memory_for_its_threads_leaves_nothing_running(tmp_path, monkeypatch, refused):
    begin = threading.Thread.start

    def start(thread):
        if thread.name == refused:
            raise RuntimeError("can't start new thread")
        begin(thread)

    monkeypatch.setattr(threading.Thread, "start", start)
    before = set(threading.enumerate())
    agent = Agent()
    tape = lr.FlightTape(
        agent, relay=lambda: None, host=lambda: "", dish=dict, make=lambda folder: lr.LinkRecorder(folder, free=ROOM)
    )
    tape.start(tmp_path)
    assert tape.recorder is None and agent.tape is None
    assert set(threading.enumerate()) <= before
    assert lines(tmp_path / lr.FILE)[-1]["k"] == "end"


def test_the_link_is_recorded_without_the_flight_recorder(tmp_path, monkeypatch):
    """It could not start (no memory for its thread): the link's packets and seconds are kept all the same."""

    def refuse(*_args, **_more):
        raise OSError("no")

    monkeypatch.setattr(fl.flight_recorder, "start", refuse)
    agent, relay = Agent(), RtpRelay(1, 2)
    tape = lr.FlightTape(
        agent, lambda: relay, lambda: "", dict, make=lambda folder: lr.LinkRecorder(folder, threaded=False, free=ROOM)
    )
    box = black_box(tmp_path, tape)
    box.setActive(True)
    assert relay.tape == tape.recorder.packet
    box.tick()
    tape.recorder.write()
    assert tape.recorder.lines == 2, "its head and the second"
    box.setActive(False)
    assert relay.tape is None


def test_a_recording_that_ended_by_itself_is_told_once(tmp_path, caplog):
    tape = lr.FlightTape(Agent(), lambda: None, lambda: "", dict, make=lambda folder: quiet(folder))
    tape.start(tmp_path)
    tape.recorder.ended = "size"
    tape.slow({})
    tape.slow({})
    assert tape.stop()["ended"] == "size"
    assert [r.getMessage() for r in caplog.records].count("the link recording ended by itself: size") == 1


def test_without_an_address_the_camera_is_asked_nothing(tmp_path):
    """A station that only watches gives none (startup_flight)."""
    sent, stop = [], threading.Event()

    class Sock:
        def settimeout(self, _s):
            pass

        def recvfrom(self, _n):
            if stop.wait(0.005):
                raise OSError
            raise TimeoutError

        def sendto(self, *what):
            sent.append(what)

        def close(self):
            pass

    rec = quiet(tmp_path, time.perf_counter, sock_factory=Sock)
    thread = threading.Thread(target=rec._prober.run, args=(stop,), daemon=True)
    thread.start()
    time.sleep(0.2)
    assert not sent
    rec.follow(None, "10.47.1.5")
    until = time.monotonic() + 5
    while not sent and time.monotonic() < until:
        time.sleep(0.01)
    stop.set()
    thread.join(5)
    rec.close()
    assert sent


def test_a_recording_that_cannot_begin_never_stops_the_flight(tmp_path):
    def full(_folder):
        raise OSError("not enough free disk")

    agent = Agent()
    box = black_box(tmp_path, lr.FlightTape(agent, lambda: None, lambda: "", lambda: {}, make=full))
    box.setActive(True)
    box.record()
    assert box._log is not None and agent.tape is None
    box.setActive(False)


def test_a_recording_that_stands_takes_no_time_from_the_journal(tmp_path, monkeypatch):
    """The end of a flight has one time for all its writers: the recorder of the link shares the flight recorder's half."""

    class Standing:
        def stop(self):
            time.sleep(0.3)

        def start(self, _folder):
            pass

        def slow(self, _values):
            pass

        recorder = None

    box = black_box(tmp_path, Standing())
    box.setActive(True)
    given = {}
    stop, close = fl.flight_recorder.stop, box._log.close
    monkeypatch.setattr(fl.flight_recorder, "stop", lambda timeout: given.update(recorder=timeout) or stop(timeout))
    box._log.close = lambda ended, timeout: given.update(journal=timeout) or close(ended, timeout)
    box.setActive(False)
    whole = fl.flight_files.CLOSE_S
    assert given["recorder"] <= whole / 2 - 0.25
    assert whole / 2 - 0.25 <= given["journal"] <= whole - 0.25


def test_only_the_station_its_agent_names_as_the_pilot_asks_the_camera(tmp_path):
    """A station that does not know yet who flies asked the flying camera 50 times a second (review of PR 968)."""
    _world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    host = lambda _device: "10.47.1.5"  # noqa: E731
    one, two = (lr.PilotsHost(agent, lambda: "cam", host) for agent in (a, b))
    assert one() == "10.47.1.5" and two() == ""
    status = a._status
    a._status = {}
    assert lr.PilotsHost(a, lambda: "cam", host)() == "", "its agent has not answered yet"
    assert one() == "10.47.1.5", "known once: a break of the link is just what is recorded"
    a._status, at = status, a._status_at
    a._status_at = at - 600
    assert lr.PilotsHost(a, lambda: "cam", host)() == "", "an old answer: another station may fly since"
    assert one() == "10.47.1.5"
    a._status_at = time.monotonic()
    a._status = {k: v for k, v in status.items() if k != "slots"}
    assert lr.PilotsHost(a, lambda: "cam", host)() == "10.47.1.5", "an older agent has one station only"
    a._status = status
    a._become_reader({"id": "77", "station": "B"})
    assert one() == "", "handed over"
    b._reader, b._foreign = False, {}
    assert not b.video_elsewhere("cam") and two() == "", "nobody said who flies"
    assert lr.PilotsHost(a, lambda: "", host)() == ""


def test_the_encoder_answering_while_the_agent_is_silent_is_a_lost_drone_and_no_break(tmp_path):
    """Another station's agent replaced ours and our key gets no answer: the encoder answers anybody, so the questions
    went on for as long as the other one flew (second review of PR 968)."""
    _world, (a, *_), _b = pilot_and_reader(tmp_path)
    clock, came = Clock(), [0]
    host = lr.PilotsHost(a, lambda: "cam", lambda _device: "10.47.1.5", clock)
    host.answers = lambda: came[0]

    def seconds(n, answers):
        asked = []
        for _ in range(n):
            clock.t += 1
            came[0] += answers
            asked.append(bool(host()))
        return asked

    assert seconds(1, 50) == [True]
    status = a._status
    a._status = {}
    assert all(seconds(60, 0)), "a break: nobody answers, and that is what is recorded"
    assert all(seconds(2, 50)), "the link is back, the agent's answer is on its way"
    a._status = status
    assert all(seconds(5, 50))
    a._status = {}
    assert seconds(10, 50) == [True] * 3 + [False] * 7
    a._status = status
    assert seconds(1, 0) == [True], "named again"


def test_the_agent_of_the_image_does_not_say_who_flies(tmp_path):
    """It names the station that prepared the camera, whoever flies: with the controls off here that is no pilot."""
    _world, (a, *_), _b = pilot_and_reader(tmp_path)
    assert a.pilot_here("cam")
    a._boot_agent, a._enabled = True, False
    assert not a.pilot_here("cam")
    a._enabled = True
    assert a.pilot_here("cam")


def test_the_tape_gives_the_encoders_answers_to_the_look_at_the_pilot(tmp_path):
    _world, (a, *_), _b = pilot_and_reader(tmp_path)
    host = lr.PilotsHost(a, lambda: "cam", lambda _device: "10.47.1.5")
    tape = lr.FlightTape(a, lambda: None, host, dict, make=lambda folder: quiet(folder))
    tape.start(tmp_path)
    prober = tape.recorder._prober
    prober._asked[7] = 0.0
    prober.take(struct.pack(">IBBxxQQQ", lr.SIDECAR_MAGIC, 1, 4, 7, 1, 2), 0.1)
    assert host.answers() == 1
    tape.stop()


def test_the_next_flight_does_not_take_this_station_for_the_pilot(tmp_path):
    """It flew, left, and another station flies now: until the agent says who, the camera is asked nothing."""
    _world, (a, *_), _b = pilot_and_reader(tmp_path)
    host = lr.PilotsHost(a, lambda: "cam", lambda _device: "10.47.1.5")
    tape = lr.FlightTape(a, lambda: None, host, dict, make=lambda folder: quiet(folder))
    tape.start(tmp_path)
    assert tape.recorder._prober.host == "10.47.1.5"
    tape.stop()
    a._session, a._enabled = False, False
    a._foreign, a._quiet = {}, None
    assert not a.video_elsewhere("cam")
    tape.start(tmp_path)
    tape.slow({})
    assert tape.recorder._prober.host == ""
    tape.stop()


def test_a_new_stream_of_the_encoder_is_marked_and_its_id_is_not_written(tmp_path):
    clock = Clock()
    rec = quiet(tmp_path, clock)
    for seq, stream in ((1, 0x11223344), (2, 0x11223344), (40_000, 0x55667788), (40_001, 0x55667788)):
        rec.packet(struct.pack("!BBHII", 0x80, 97, seq, 0, stream) + bytes(50), clock.t)
    rec.packet(rtp(5, kind=99), clock.t)  # camera 2 has an id of its own
    rec.close()
    one, two = of(lines(tmp_path / lr.FILE), "v")
    assert "new" not in one and one["dn"] == [0, 1] and two["new"] == 1 and two["n"] == 40_000
    with gzip.open(tmp_path / lr.FILE) as file:
        text = file.read().decode()
    assert not any(str(n) in text for n in (0x11223344, 0x55667788))


def test_what_nobody_answered_at_the_very_end_is_written(tmp_path):
    """A break that lasts to «Вийти»: the prober gives its questions up as it stops, after the writer had finished."""

    class Silent:
        def settimeout(self, s):
            self.s = s

        def recvfrom(self, _n):
            time.sleep(self.s)
            raise TimeoutError

        def sendto(self, *_):
            pass

        def close(self):
            time.sleep(0.15)  # the writer must wait for it

    rec = lr.LinkRecorder(tmp_path, free=ROOM, sock_factory=Silent)
    rec.follow(None, "10.47.1.5")
    until = time.monotonic() + 5
    while rec._prober._n < 5 and time.monotonic() < until:
        time.sleep(0.01)
    asked = rec._prober._n
    assert rec.close(timeout=5)["ended"] == ""
    rows = [r for p in of(lines(tmp_path / lr.FILE), "p") for r in p["rows"]]
    assert len(rows) >= asked >= 5 and all(r[3] is None for r in rows)


def test_a_disk_that_stands_at_the_end_holds_nobody_and_loses_nothing(tmp_path):
    rec = lr.LinkRecorder(tmp_path, free=ROOM)
    gate, held = threading.Event(), threading.Event()
    line = rec._line

    def slow(value):
        held.set()
        gate.wait(10)
        line(value)

    rec._line = slow
    rec.size = lambda: gate.wait(10) and 0  # the same disk
    rec.packet(rtp(1), rec._clock())
    assert held.wait(5)
    for seq in range(2, 250):
        rec.packet(rtp(seq), rec._clock())
    began = time.monotonic()
    said = rec.close(timeout=0.1)
    assert time.monotonic() - began < 2 and said["ended"] == "stuck" and said["bytes"] == 0
    gate.set()
    for thread in rec._threads:
        thread.join(5)
    rows = lines(tmp_path / lr.FILE)
    assert sum(len(v["b"]) for v in of(rows, "v")) == 249
    assert rows[-1]["why"] == "closed" and rows[-1]["dropped"] == 0
