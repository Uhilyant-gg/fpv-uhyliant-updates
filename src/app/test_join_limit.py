"""One limit for the first picture after the player opened again (measured 2026-12-25: 6.06 s instead of 3).

The camera never answers the request for a full frame. The relay held the pictures for JOIN_MAX_S, and only then did the
player ask its second question (FFmpeg's «corrupt» mark, LowLatencyPlayer._put), whose own pause of 3 s began there: the
two added up. Now both end JOIN_MAX_S after the join. Everything here goes through the player's real ``_put``.
"""

import random
import socket
import struct
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import low_latency_player as llp  # noqa: E402
import push_video as pv  # noqa: E402
import rtp_relay  # noqa: E402

FPS = 30
LIMIT = rtp_relay.JOIN_MAX_S
FRAME = 1.5 / FPS  # the picture shown is the first one decoded after the limit


@pytest.fixture
def screen(monkeypatch):
    """(a player as the main flight video, the frames that got past both its questions)."""
    shown = []
    monkeypatch.setattr(llp, "frame_to_qt", shown.append)  # None: nothing goes on to a real screen
    player = llp.LowLatencyPlayer()
    player._primary, player._tracked = True, False
    yield player, shown
    monkeypatch.setitem(llp.HOLD, "relay", None)


class Flight:
    """A stream at 30 frames a second on a clock of its own: the relay's real gate, the player's real ``_put``. FFmpeg marks
    every picture «corrupt» until it decodes a full frame. ``late``: how far the decoder is behind the relay, seconds."""

    def __init__(self, screen, monkeypatch, refresh=12):
        self.player, self.shown = screen
        self.now, self.n, self.seq = 100.0, 0, 0
        self.relay = rtp_relay.RtpRelay(0, 0, clock=lambda: self.now)
        self.relay.set_refresh(refresh)
        monkeypatch.setitem(llp.HOLD, "relay", lambda: self.relay)
        self.waiting, self.healthy, self.late, self.first = [], False, 0.0, 0
        self.run(1.0, keys={0})
        assert self.relay.frozen is False

    def join(self, late=0.0):
        self.relay.joined()
        self.player._hold, self.healthy, self.waiting = None, False, []
        self.shown.clear()
        self.joined, self.first, self.late = self.now, self.n + 1, late

    def feed(self, key, last):
        self.seq = (self.seq + 1) & 0xFFFF
        head = struct.pack("!BBHII", 0x80, (0x80 if last else 0) | 97, self.seq, self.n * 3000, 0x55)
        with self.relay._lock:
            self.relay._gate.feed(head + bytes([(19 if key else 1) << 1, 1]) + b"x" * 40, self.now, self.now)

    def run(self, seconds, keys=(), corrupt=(), packets=True):
        """Goes on for so long; ``keys``: seconds from here at which the camera sends a full frame."""
        begin, keys = self.now, sorted(keys)
        for _ in range(round(seconds * FPS)):
            self.now += 1 / FPS
            if packets:
                self.n += 1
                key = bool(keys) and self.now - begin >= keys[0]
                if key:
                    keys.pop(0)
                self.feed(key, last=True)
                self.relay.sent_ts = self.n * 3000
                self.waiting.append((self.n, key, self.now + self.late))
            while self.waiting and self.waiting[0][2] <= self.now + 1e-6:
                n, key, _ = self.waiting.pop(0)
                self.healthy = (self.healthy or key) and n not in corrupt
                frame = SimpleNamespace(
                    n=n,
                    at=self.now,
                    time=(n - self.first) / FPS,
                    is_corrupt=not self.healthy,
                    format=SimpleNamespace(name="yuv"),
                )
                self.player._put(self.player._generation, frame)

    def slow_full_frame(self, seconds=0.6, lost=True):
        """A full frame of 20 packets that takes this long to come (a narrow link), one of them lost: it is broken."""
        self.n += 1
        for i in range(20):
            self.now += seconds / 20
            if lost and i == 7:
                self.seq += 1
            else:
                self.feed(key=True, last=i == 19)
        self.relay.sent_ts = self.n * 3000
        self.waiting.append((self.n, not lost, self.now + self.late))

    def waited(self):
        """Seconds from the join to the first picture on the screen (None: none)."""
        return self.shown[0].at - self.joined if self.shown else None


@pytest.fixture
def flight(screen, monkeypatch):
    return Flight(screen, monkeypatch)


def test_a_camera_that_never_answers_first_picture_at_the_limit_and_not_before(flight):
    flight.join()
    flight.run(8)
    assert LIMIT - FRAME <= flight.waited() <= LIMIT + FRAME, "one limit, not two after each other"
    shown = [f.n for f in flight.shown]
    assert shown == list(range(shown[0], flight.n + 1)), "and then every picture, no second pause"
    assert flight.relay.frozen is False and flight.relay._gate.wants_key, "the camera is still asked"


@pytest.mark.parametrize("gap", [0.1, 1.0, 2.9, 3.5])
def test_a_second_join_soon_after_the_first_has_its_own_whole_limit(flight, gap):
    flight.join()
    flight.run(gap)
    flight.join()
    flight.run(8)
    assert LIMIT - FRAME <= flight.waited() <= LIMIT + FRAME


@pytest.mark.parametrize("late", [0.2, 1.0, 2.5, 4.0])
def test_a_late_decoder_does_not_make_the_wait_longer(flight, late):
    """Its pictures from before the limit are still marked «held» by the relay when they come out after it."""
    flight.join(late=late)
    flight.run(9)
    limit = max(LIMIT, late)  # nothing can be shown before the first picture is decoded
    assert limit - FRAME <= flight.waited() <= limit + 2 * FRAME


@pytest.mark.parametrize("late", [0.0, 0.5])
def test_a_camera_that_answers_shows_its_full_frame_at_once_and_nothing_broken_before(flight, late):
    flight.join(late=late)
    flight.run(8, keys={0.4})
    assert 0.4 + late <= flight.waited() <= 0.4 + late + 2 * FRAME
    assert not any(f.is_corrupt for f in flight.shown)


def test_a_late_decoder_still_hides_the_broken_pictures_when_the_full_frame_is_on_its_way(flight):
    """The full frame passed the relay in time; the decoder reaches it after the limit: the clean picture is certain."""
    flight.join(late=2.0)
    flight.run(8, keys={2.5})
    assert not any(f.is_corrupt for f in flight.shown)
    assert 4.5 <= flight.waited() <= 4.5 + 2 * FRAME


def test_the_limit_counts_from_the_video_when_it_comes_back_later_than_the_join(flight):
    """The flight began while the camera restarted (bench 2026-12-11): no packet for 10 s. The camera can be asked only now,
    so the broken pictures wait as they did, and still no longer than the limit."""
    flight.join()
    flight.run(10, packets=False)
    back = flight.now
    flight.run(8)
    assert LIMIT - FRAME <= flight.shown[0].at - back <= LIMIT + 2 * FRAME


@pytest.mark.parametrize("pauses", [[0.3], [1.5], [2.3], [0.3, 1.2, 2.1]])
def test_a_pause_after_some_video_does_not_begin_the_limit_again(flight, pauses):
    """The camera was already asked, and could have answered: a stuttering link must not put the first picture off."""
    flight.join()
    for at in pauses:
        flight.run(at - (flight.now - flight.joined))
        flight.run(0.6, packets=False)
    flight.run(8)
    assert LIMIT - FRAME <= flight.waited() <= LIMIT + 2 * FRAME


@pytest.mark.parametrize("at", [[0.0], [1.0], [2.3], [0.5, 1.5, 2.3]])
def test_a_slow_full_frame_that_comes_broken_does_not_begin_the_limit_again(flight, at):
    flight.join()
    for begin in at:
        if begin:
            flight.run(begin - (flight.now - flight.joined))
        flight.slow_full_frame()
    flight.run(8)
    assert LIMIT - FRAME <= flight.waited() <= LIMIT + 2 * FRAME


def test_a_slow_full_frame_that_comes_whole_is_shown_at_once(flight):
    flight.join()
    flight.run(1.0)
    flight.slow_full_frame(lost=False)
    flight.run(3)
    assert 1.6 <= flight.waited() <= 1.6 + 2 * FRAME and not any(f.is_corrupt for f in flight.shown)


@pytest.mark.parametrize("learnt", [0.5, 1.5, 2.0, 2.5, 2.9])
@pytest.mark.parametrize("lossy", [False, True])
def test_the_wave_learnt_while_the_player_waits_does_not_begin_the_limit_again(screen, monkeypatch, learnt, lossy):
    """A new relay hears of the camera's intra refresh a moment after the player opened (camera_refresh)."""
    flight = Flight(screen, monkeypatch, refresh=None)
    flight.join()
    # Until the wave is known FFmpeg hands out nothing before a full frame.
    held, flight.waiting = flight.player._put, []
    flight.player._put = lambda *_: None
    flight.run(learnt)
    if lossy:
        flight.seq += 1  # a lost packet just before: the relay already keeps the picture for its own reason
        flight.run(1 / FPS)
    flight.player._put = held
    flight.relay.window()
    flight.relay.set_refresh(12)
    learnt_at = flight.now
    flight.run(1 / FPS)
    assert (
        flight.relay.window()["frozenMs"] <= 1000 / FPS + 1
    ), "the pause is counted from when it began, not from the join"
    flight.run(8)
    assert LIMIT - FRAME <= flight.waited() <= LIMIT + 2 * FRAME and learnt_at < flight.shown[0].at


@pytest.mark.parametrize("after", [0.5, 60.0])
def test_a_reference_lost_in_normal_play_is_still_hidden_for_its_own_whole_pause(flight, after):
    """No join is waiting any more: 3 s from the first corrupt picture, as before."""
    flight.join()
    flight.run(1.0, keys={0.3})
    flight.run(after)
    count, broke = len(flight.shown), flight.now
    flight.run(6, corrupt={flight.n + 1})
    pause = flight.shown[count].at - broke
    assert rtp_relay.CORRUPT_HIDE_MAX_S - FRAME <= pause <= rtp_relay.CORRUPT_HIDE_MAX_S + 2 * FRAME


def test_in_normal_play_every_picture_is_shown_the_moment_it_is_decoded(flight):
    flight.join()
    flight.run(1.0, keys={0.3})
    before, n = len(flight.shown), flight.n
    flight.run(5)
    assert [f.n for f in flight.shown[before:]] == list(range(n + 1, flight.n + 1))


def test_the_real_stream_real_ffmpeg_and_real_player(screen, tmp_path, monkeypatch):
    """The case as measured: UDP → relay → FFmpeg → _start and _put, a camera that never sends a full frame again."""
    pytest.importorskip("av")
    import test_video_rejoin as rejoin

    if "libx265" not in rejoin.av.codecs_available:
        pytest.skip("this FFmpeg has no libx265")
    monkeypatch.setattr(rejoin, "FRAMES", 45 + 8 * FPS)
    clip, _ = rejoin.encode(tmp_path / "silent.h265")
    player, shown = screen
    forward = 0
    while not forward or not pv.pair_is_free(forward):  # not where the system hands out ports by itself
        forward = random.randrange(20000, 32000, 2)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    target = sock.getsockname()
    relay = rtp_relay.RtpRelay(target[1], forward, smoothing=False, sock=sock)
    monkeypatch.setitem(llp.HOLD, "relay", lambda: relay)
    joins, over = [], threading.Event()
    real = relay.joined
    relay.joined = lambda: (joins.append(time.perf_counter()), real())
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send():
        for packets in rejoin.rtp_frames(clip):
            for packet in packets:
                camera.sendto(packet, target)
            if over.wait(1 / FPS):
                return

    assert relay.start()
    relay.set_refresh(rejoin.WAVE)
    sender = threading.Thread(target=send, daemon=True)
    sender.start()
    session = None
    try:
        time.sleep(1.0)  # the player opens again in the middle of the stream
        session, error = player._start(player._generation, str(pv.write_sdp(tmp_path, "cam", forward)), "")
        assert session is not None, error
        _, packets, _, frame = session
        assert frame.is_corrupt, "a decoder that never had a full frame"
        opened = time.perf_counter() - joins[0]
        player._put(player._generation, frame)
        while not shown and sender.is_alive():
            for frame in next(packets).decode():
                player._put(player._generation, frame)
        waited = time.perf_counter() - joins[0]
    finally:
        over.set()
        sender.join(5)
        if session is not None:
            session[0].close()
        relay.stop()
        camera.close()
    assert shown, "never stuck"
    print("first picture", round(waited, 2), "s after the join")
    assert LIMIT - 0.1 <= waited <= max(LIMIT, opened) + 0.5, f"FFmpeg had its first picture after {opened:.2f} s"
