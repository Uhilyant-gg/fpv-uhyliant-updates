import random
import socket
import struct
import threading
import time

import pytest

from rtp_relay import SEQ_JUMP, FrameGate, RtpRelay, RtpStats, parse_rtp

import frame_flush
import video_fec


def as_sent(packets):
    """What the player got without the delimiters the relay adds after each frame (frame_flush), numbers as sent."""
    out, added = [], 0
    for p in packets:
        if p[12:] in frame_flush.AUD.values():
            added += 1
            continue
        seq = (struct.unpack_from("!H", p, 2)[0] - added) & 0xFFFF
        out.append(p[:2] + struct.pack("!H", seq) + p[4:])
    return out


def packet(seq, ts=0, ssrc=0x1234, payload=97, size=1200, marker=True):
    """Marker on by default: each test packet is a whole frame (the relay passes on whole frames only)."""
    header = struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | payload, seq & 0xFFFF, ts & 0xFFFFFFFF, ssrc)
    return header + b"\0" * (size - 12)


def test_parse_rtp_header():
    assert parse_rtp(packet(7, 900, 0xABCD, 96)) == (7, 900, 0xABCD, 96)
    assert parse_rtp(b"\x00" * 20) is None, "not RTP version 2"
    assert parse_rtp(b"\x80") is None


def test_loss_bitrate_and_window_reset():
    stats = RtpStats()
    for seq in range(100):
        if seq % 10 != 3:  # 10 of 100 lost
            stats.feed(packet(seq, seq * 3000), 10.0 + seq * 0.01)
    window = stats.window(11.0)
    assert window["packets"] == 90
    assert window["lossPct"] == 10.0
    assert window["kbps"] == round(90 * 1200 * 8 / 1000)
    empty = stats.window(12.0)
    assert empty["packets"] == 0 and empty["lossPct"] == 0.0, "each window counts only its own second"


def test_bitrate_is_per_second_when_the_window_is_read_late():
    """2.0.62 on our firmware: the screen was busy for seconds, the next reading showed «26,1 Мбіт/с» at 4."""
    stats = RtpStats()
    stats.window(10.0)
    for seq in range(600):  # 6 s of 100 packets/s, 1200 bytes each = 0,96 Mbit/s
        stats.feed(packet(seq, seq * 900), 10.0 + seq * 0.01)
    assert stats.window(16.0)["kbps"] == round(600 * 1200 * 8 / 1000 / 6)


def test_sequence_wraps_around_without_false_loss():
    stats = RtpStats()
    for i, seq in enumerate([65533, 65534, 65535, 0, 1, 2]):
        stats.feed(packet(seq, i * 3000), i * 0.033)
    assert stats.window(1.0)["lossPct"] == 0.0


def test_jitter_is_zero_for_even_arrival_and_grows_for_uneven():
    even = RtpStats()
    for seq in range(60):
        even.feed(packet(seq, seq * 3000), seq / 30)  # 3000 ticks of 90 kHz = 1/30 s
    assert even.window(2.0)["jitterMs"] < 1
    uneven = RtpStats()
    for seq in range(60):
        uneven.feed(packet(seq, seq * 3000), seq / 30 + (0.06 if seq % 2 else 0))
    assert uneven.window(2.0)["jitterMs"] > 20


def test_ten_frames_a_second_with_the_sensors_clock_are_not_uneven():
    """«Тести 2.1.2» («Мінімум», 10 к/с): «Відео приходить нерівно» with jitter 54–57 ms though the frames came every
    100 ms. Waybeam steps the RTP time by the SENSOR's frame (3000 ticks at 30 fps) for each frame it sends, so at 10
    frames a second its clock runs at a third of real time. Two packets a frame, as at 100 kbit/s."""
    stats = RtpStats()
    seq = 0
    for frame in range(50):
        for part in range(2):
            stats.feed(packet(seq, frame * 3000, marker=part == 1), frame * 0.1 + part * 0.002)
            seq += 1
    assert stats.window(5.0)["jitterMs"] < 5, "even frames are even, whatever the camera's clock rate"
    uneven = RtpStats()
    seq = 0
    for frame in range(50):
        for part in range(2):
            late = 0.04 if frame % 2 else 0.0
            uneven.feed(packet(seq, frame * 3000, marker=part == 1), frame * 0.1 + late + part * 0.002)
            seq += 1
    assert uneven.window(5.0)["jitterMs"] > 15, "really uneven frames still count"


def test_restarted_stream_is_noticed_by_its_new_source_id():
    stats = RtpStats()
    stats.feed(packet(1, ssrc=1), 0.0)
    assert stats.window(1.0)["restarted"] is False
    stats.feed(packet(5000, ssrc=2), 1.5)
    stats.feed(packet(5001, ssrc=2), 1.6)
    window = stats.window(2.0)
    assert window["restarted"] is True and window["lossPct"] == 0.0, "a new stream is not packet loss"


def test_last_packet_age():
    stats = RtpStats()
    assert stats.window(5.0)["lastPacketAge"] is None
    stats.feed(packet(1), 5.0)
    assert stats.window(7.5)["lastPacketAge"] == 2.5


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_relay_forwards_every_packet_and_counts_them():
    listen, forward = free_udp_port(), free_udp_port()
    player = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    player.bind(("127.0.0.1", forward))
    player.settimeout(2)
    relay = RtpRelay(listen, forward)
    assert relay.start()
    try:
        camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for seq in range(20):
            camera.sendto(b"not video", ("127.0.0.1", listen))  # dropped, never reaches the player
            camera.sendto(packet(seq), ("127.0.0.1", listen))
        received = [player.recv(2048) for _ in range(20)]
        assert [parse_rtp(p)[0] for p in received] == list(range(20)), "same packets, same order"
        deadline = time.monotonic() + 2
        while relay.window()["packets"] < 20 and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        relay.stop()
        player.close()
        camera.close()
    # The port is free again after stop: a new relay takes it (the test itself binds only this PC).
    again = RtpRelay(listen, free_udp_port())
    assert again.start()
    again.stop()


def test_the_player_can_always_take_its_ports_while_the_relay_forwards(tmp_path):
    """Owner's drone over Starlink 2026-12-11: the relay's sender took the player's port as Windows handed it out
    (free_loopback_port had just let it go), FFmpeg failed every open of that flight. Now the sender never sits on the
    player's RTP or RTCP port, and the player opens while the camera's packets already go through."""
    import av

    import push_video as pv

    for _ in range(10):
        # Only the relay's sender may be the one to take the player's ports. The test's own sockets took them now and then
        # (Linux hands out ports at random; CI 2026-12-25): both have theirs before the player's is chosen and keep them.
        # The station's own push ports are never near it (5600…).
        camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        camera.bind(("127.0.0.1", 0))
        listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        listener.bind(("127.0.0.1", 0))
        listen, forward = listener.getsockname()[1], pv.free_loopback_port()
        relay = RtpRelay(listen, forward, sock=listener)
        assert relay.start()
        try:
            for seq in range(3):
                camera.sendto(packet(seq), ("127.0.0.1", listen))  # forwarded before the player listens
            time.sleep(0.05)
            sdp = tmp_path / "v.sdp"
            sdp.write_text(pv.sdp_text(forward, "h265", 97))
            try:
                container = av.open(str(sdp), format="sdp", options={"protocol_whitelist": "file,rtp,udp"}, timeout=0.3)
                container.close()
            except av.error.InvalidDataError as error:
                pytest.fail(f"the player could not take its port {forward}: {error}")
            except av.error.ExitError:
                pass  # nothing decodable came in time: the port itself was taken
        finally:
            camera.close()
            relay.stop()


def test_relay_that_cannot_take_the_port_says_so():
    port = free_udp_port()
    busy = RtpRelay(port, free_udp_port())  # another relay already holds the port
    assert busy.start()
    try:
        relay = RtpRelay(port, free_udp_port())
        assert relay.start() is False
        relay.stop()
    finally:
        busy.stop()


@pytest.mark.parametrize("seq", [0, 1])
def test_window_counts_a_single_packet(seq):
    stats = RtpStats()
    stats.feed(packet(seq), 1.0)
    assert stats.window(1.5)["packets"] == 1


def h265(seq, ts, nal_type, fu_start=None):
    if fu_start is None:
        body = bytes([nal_type << 1, 1]) + b"\0" * 50
    else:
        body = bytes([49 << 1, 1, (0x80 if fu_start else 0) | nal_type]) + b"\0" * 50
    return struct.pack("!BBHII", 0x80, 97, seq, ts, 7) + body


def h264(seq, ts, nal_type, fu_start=None):
    if fu_start is None:
        body = bytes([0x60 | nal_type]) + b"\0" * 50
    else:
        body = bytes([0x60 | 28, (0x80 if fu_start else 0) | nal_type]) + b"\0" * 50
    return struct.pack("!BBHII", 0x80, 96, seq, ts, 7) + body


def test_full_frame_interval_for_h265():
    stats = RtpStats(codec="h265")
    seq = 0
    for second in range(4):
        for frame in range(30):
            at = second + frame / 30
            if frame == 0:
                stats.feed(h265(seq, 0, 19, fu_start=True), at)  # IDR, first fragment
                seq += 1
                stats.feed(h265(seq, 0, 19, fu_start=False), at)  # same frame, not a new one
            else:
                stats.feed(h265(seq, 0, 1), at)
            seq += 1
    window = stats.window(4.0)
    assert window["keyframeS"] == 1.0 and window["codec"] == "H.265"


def test_full_frame_interval_for_h264_and_unknown_before_two_keyframes():
    stats = RtpStats(codec="h264")
    stats.feed(h264(0, 0, 5), 0.0)
    assert stats.window(0.5)["keyframeS"] is None
    stats.feed(h264(1, 0, 1), 0.6)
    stats.feed(h264(2, 0, 5, fu_start=True), 2.0)
    assert stats.window(2.5)["keyframeS"] == 2.0


def test_smoother_releases_on_the_cameras_clock_within_the_cap():
    from rtp_relay import Smoother

    smoother = Smoother(max_ms=40)
    smoother.set_jitter(10)
    assert smoother.delay_ms == 20
    smoother.set_jitter(100)
    assert smoother.delay_ms == 40, "never more than the cap"
    smoother.set_jitter(10)
    # frames every 1/30 s (3000 ticks); the second arrives 15 ms late, the third early
    first = smoother.release_at(10.0, 0, 1)
    second = smoother.release_at(10.0 + 1 / 30 + 0.015, 3000, 1)
    third = smoother.release_at(10.0 + 2 / 30 - 0.005, 6000, 1)
    assert abs(first - 10.02) < 1e-6
    assert abs(second - (10.02 + 1 / 30)) < 1e-6, "an evenly spaced release"
    assert abs(third - (10.0 + 2 / 30 - 0.005 + 0.02)) < 1e-6, "an early one moves the schedule to the quickest"


@pytest.mark.parametrize(
    "fps, step", [(30, 1500), (15, 3000), (10, 3000), (25, 3000), (30, 3000), (15, 6000), (60, 1500)]
)
def test_the_picture_is_smoothed_on_a_camera_clock_of_any_rate(fps, step):
    """Firmware before 99 steps its RTP time by the sensor's frame, not by the sent one; firmware 99 tells true time."""
    relay = RtpRelay(free_udp_port(), free_udp_port())
    came, given, last, chance = [], [], 0.0, random.Random(7)
    for n in range(fps * 20):
        at = 10 + n / fps + chance.random() * 0.012  # the link brings every frame up to 12 ms late
        relay._clock = lambda at=at: at
        packet = struct.pack("!BBHII", 0x80, 97, n & 0xFFFF, (n * step) & 0xFFFFFFFF, 7) + bytes(50)
        relay._stats.feed(packet, at)
        if n and n % fps == 0:
            relay.window()
        last = max(last, relay._smoother.release_at(at, (n * step) & 0xFFFFFFFF, 7))
        came.append(at)
        given.append(last)

    def uneven(times):
        gaps = [b - a - 1 / fps for a, b in zip(times, times[1:])][fps * 5 :]
        return sum(abs(x) for x in gaps) / len(gaps) * 1000

    assert uneven(given) < uneven(came) / 2, (uneven(came), uneven(given))
    assert max(b - a for a, b in zip(came, given)) < 0.0401, "never held longer than the cap"


def test_a_late_first_packet_adds_no_hidden_delay():
    from rtp_relay import Smoother

    smoother = Smoother()
    smoother.set_jitter(10)  # 20 ms
    holds = []
    for n in range(300):
        arrival = 100.0 + n / 30 + 0.010 + (0.028 if n == 0 else 0)
        holds.append(smoother.release_at(arrival, n * 3000, 1) - arrival)
    assert max(holds[1:]) < 0.0201, "held for the smoothing only, not for the first packet's lateness"


def test_smoother_starts_again_after_a_long_gap_or_a_new_stream():
    from rtp_relay import Smoother

    smoother = Smoother()
    smoother.set_jitter(5)
    smoother.release_at(1.0, 0, 1)
    late = smoother.release_at(3.0, 3000, 1)
    assert abs(late - 3.01) < 1e-9, "after a gap: from now on, not the old schedule"
    assert abs(smoother.release_at(3.5, 999999, 2) - 3.51) < 1e-9, "a new stream from the camera"


def test_relay_with_smoothing_still_delivers_everything_in_order():
    listen, forward = free_udp_port(), free_udp_port()
    player = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    player.bind(("127.0.0.1", forward))
    player.settimeout(2)
    relay = RtpRelay(listen, forward)
    relay._smoother.delay_ms = 30
    assert relay.start()
    try:
        camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        started = (
            time.perf_counter()
        )  # the relay's own clock: time.monotonic steps by 15.6 ms on Windows (30 read as 15)
        for seq in range(10):
            camera.sendto(packet(seq, seq * 3000), ("127.0.0.1", listen))
        received = [parse_rtp(player.recv(2048))[0] for _ in range(10)]
        assert received == list(range(10))
        assert time.perf_counter() - started >= 0.030, "held for the smoothing delay"
    finally:
        relay.stop()
        player.close()
        camera.close()


def test_relay_taps_the_same_packets_and_survives_a_broken_listener():
    listen, forward = free_udp_port(), free_udp_port()
    player = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    player.bind(("127.0.0.1", forward))
    player.settimeout(2)
    relay = RtpRelay(listen, forward)
    tapped = []
    relay.on_packet = tapped.append
    assert relay.start()
    try:
        camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for seq in range(5):
            camera.sendto(packet(seq), ("127.0.0.1", listen))
        received = as_sent([player.recv(2048) for _ in range(10)])  # each a whole frame: a delimiter after each
        assert [parse_rtp(p)[0] for p in received] == list(range(5))
        deadline = time.monotonic() + 2
        while len(tapped) < 5 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert [parse_rtp(p)[0] for p in tapped] == list(range(5)), "the tap sees the same packets"

        def broken(data):
            raise RuntimeError("a listener must never stop the player's video")

        relay.on_packet = broken
        camera.sendto(packet(5), ("127.0.0.1", listen))
        assert parse_rtp(player.recv(2048))[0] == 5 + 5, "video still reaches the player (after 5 delimiters)"
        assert relay.on_packet is None, "a broken listener is dropped"
    finally:
        relay.stop()
        player.close()
        camera.close()


def test_a_packet_due_now_never_overtakes_one_still_waiting():
    # Windows' coarse clock: packet 8 waits in the pacer, packet 9 is already due — it must queue behind 8.
    from rtp_relay import _PacedSender

    sent, now = [], [10.0]
    pacer = _PacedSender(sent.append, lambda: now[0])
    try:
        pacer.schedule(10.05, b"8")
        assert pacer.busy(), "a waiting packet keeps the pacer busy"
        pacer.schedule(10.05, b"9")
        now[0] = 10.1
        with pacer._cv:
            pacer._cv.notify()
        deadline = time.monotonic() + 2
        while len(sent) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert sent == [b"8", b"9"]
        assert not pacer.busy()
    finally:
        pacer.stop()


# --- whole frames only, nothing broken on the screen (owner, 2026-12-05, «А + Г») -----------------------------
def nal_packet(seq, ts, nal=1, marker=False):
    """An RTP packet whose payload begins with an H.265 NAL header of this type (19 = key frame slice)."""
    header = struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | 97, seq & 0xFFFF, ts, 0x1234)
    return header + bytes([nal << 1, 1]) + b"\0" * 100


def frame(first_seq, ts, count=4, key=False):
    out = []
    if key:
        out.append(nal_packet(first_seq, ts, nal=32))  # VPS before the key frame's slice
    for i in range(len(out), count):
        out.append(nal_packet(first_seq + i, ts, nal=19 if key else 1, marker=i == count - 1))
    return out


def test_the_gate_passes_whole_frames_and_hides_everything_after_a_gap_until_a_key_frame():
    from rtp_relay import FrameGate

    gate = FrameGate(clock=lambda: 0.0)
    passed = []

    def feed(packets, now=0.0, drop=()):
        hidden = False
        for i, p in enumerate(packets):
            if i in drop:
                continue
            got, h = gate.feed(p, now, now)
            passed.extend(parse_rtp(g)[0] for g, _ in got)
            hidden = hidden or h
        return hidden

    first = frame(100, 0, key=True)
    assert not feed(first[:-1]) and passed == [], "a frame goes on only with its last packet"
    feed(first[-1:])
    assert passed == [100, 101, 102, 103]
    assert feed(frame(104, 3000), now=0.1, drop={1}), "a frame with a hole is hidden"
    assert gate.frozen
    assert feed(frame(108, 6000), now=0.13), "whole, but it needs the hidden one: hidden too"
    assert passed == [100, 101, 102, 103]
    feed(frame(112, 9000, key=True), now=0.2)
    assert passed[-4:] == [112, 113, 114, 115] and not gate.frozen, "a whole key frame: the picture goes on"
    window = gate.window(0.3)
    assert window["hiddenFrames"] == 2 and window["freezes"] == 1 and window["frozenMs"] == 100


def test_a_lost_last_packet_ends_the_frame_at_the_next_one_and_hides_it():
    from rtp_relay import FrameGate

    gate = FrameGate(clock=lambda: 0.0)
    key = frame(0, 0, key=True)
    for p in key:
        gate.feed(p, 0.0, 0.0)
    broken = frame(4, 3000)[:-1]  # its marker packet lost
    for p in broken:
        assert gate.feed(p, 0.0, 0.0) == ([], False)
    got, hidden = gate.feed(frame(8, 6000)[0], 0.05, 0.05)
    assert got == [] and hidden and gate.frozen


def test_without_a_key_frame_the_pause_ends_after_freeze_max():
    from rtp_relay import FREEZE_MAX_S, FrameGate

    gate = FrameGate(clock=lambda: 0.0)
    for p in frame(0, 0, key=True):
        gate.feed(p, 0.0, 0.0)
    for p in frame(4, 3000)[1:]:
        gate.feed(p, 0.1, 0.1)
    assert gate.frozen
    late = FREEZE_MAX_S + 0.2
    out = []
    for p in frame(8, 6000):
        out += gate.feed(p, late, late)[0]
    assert len(out) == 4 and not gate.frozen, "the player must never time out on a pause"


def test_the_pause_still_ends_after_freeze_max_while_the_link_window_is_read_every_second():
    """link_doctor reads window() once a second: that accounting must not push the pause's start forward (audit
    2.1.37: the picture stayed frozen for good, FREEZE_MAX_S never passed)."""
    from rtp_relay import FREEZE_MAX_S, FrameGate

    gate = FrameGate(clock=lambda: 0.0)
    for p in frame(0, 0, key=True):
        gate.feed(p, 0.0, 0.0)
    for p in frame(4, 3000)[1:]:
        gate.feed(p, 0.1, 0.1)
    assert gate.frozen
    first = gate.window(1.0)
    assert first["frozenMs"] == 900 and first["frozen"]
    late = 0.1 + FREEZE_MAX_S + 0.1
    out = []
    for p in frame(8, 6000):
        out += gate.feed(p, late, late)[0]
    assert len(out) == 4 and not gate.frozen, "reading the window must not keep the picture frozen"
    # every millisecond of the pause is counted once: 900 in the first window, the rest in the next
    assert gate.window(2.0)["frozenMs"] == round((late - 1.0) * 1000)


def test_with_intra_refresh_the_pause_ends_after_freeze_max_while_the_window_is_read():
    from rtp_relay import FREEZE_MAX_S

    gate = healing_gate()
    for p in frame(0, 0, key=True):
        gate.feed(p, 0.0, 0.0)
    for p in frame(4, 3000)[1:]:
        gate.feed(p, 0.1, 0.1)
    assert gate.frozen
    seq, ts, now = 8, 6000, 0.2
    while now < 0.1 + FREEZE_MAX_S + 0.3:
        for p in frame(seq, ts):
            gate.feed(p, now, now)
        gate.window(now)  # read far more often than once a second: the worst case
        seq, ts, now = seq + 4, ts + 3000, now + 0.1
    assert not gate.frozen


def healing_gate(wave=5):
    from rtp_relay import FrameGate

    gate = FrameGate(clock=lambda: 0.0)
    gate.refresh_frames = wave
    return gate


def feed_frame(gate, packets, now, drop=()):
    out, hidden = [], False
    for i, p in enumerate(packets):
        if i in drop:
            continue
        got, h = gate.feed(p, now, now)
        out += [parse_rtp(g)[0] for g, _ in got]
        hidden = hidden or h
    return out, hidden


def test_with_intra_refresh_every_frame_goes_on_and_the_screen_waits_for_a_full_frame():
    """Owner, 2026-12-07: with intra refresh every frame goes to the decoder; the broken frame and the ones after it
    are decoded, never shown, until a whole full frame (the wave does not heal a picture: owner's drone 2026-12-09)."""
    from rtp_relay import FREEZE_MAX_S

    gate, seq, ts = healing_gate(wave=5), 0, 0
    got, _ = feed_frame(gate, frame(seq, ts, key=True), 0.0)
    assert len(got) == 4 and not gate.hides(ts)
    seq, ts = seq + 4, ts + 1500
    got, hidden = feed_frame(gate, frame(seq, ts), 0.02, drop={1})
    assert got == [seq, seq + 2, seq + 3], "the broken frame goes to the decoder too"
    assert hidden and gate.frozen and gate.hides(ts), "…and is never shown; the station asks for a full frame"
    for n in range(1, 40):  # far more than two waves of 5 frames: still waiting
        seq, ts = seq + 4, ts + 1500
        got, _ = feed_frame(gate, frame(seq, ts), 0.02 + n / 60)
        assert len(got) == 4 and gate.hides(ts), f"frame {n} after the broken one is not shown"
    assert 0.02 + 39 / 60 < FREEZE_MAX_S
    seq, ts = seq + 4, ts + 1500
    feed_frame(gate, frame(seq, ts, key=True), 0.7)
    assert not gate.frozen and not gate.hides(ts) and not gate.wants_key


def test_after_damage_the_camera_is_asked_again_until_a_full_frame_comes():
    """Owner's drone, 2026-12-09: both key frame requests fell into the camera's start-up drops, the gate let the
    picture go on after two waves, and the smear stayed 10 minutes until a preset switch brought a full frame."""
    from rtp_relay import FREEZE_MAX_S, KEY_ASK_MAX_S, KEY_ASK_S

    for wave in (12, None):
        gate = healing_gate(wave=wave) if wave else healing_gate(wave=5)
        gate.refresh_frames = wave
        seq, ts = 0, 0
        feed_frame(gate, frame(seq, ts, key=True), 0.0)
        seq, ts = 4, 3000
        _, hidden = feed_frame(gate, frame(seq, ts), 0.03, drop={1})
        assert hidden, "asked at once"
        asks, now = [], 0.03
        for n in range(1, 30 * 20):  # 20 s of clean frames, no full frame ever answers
            seq, ts, now = seq + 4, ts + 3000, 0.03 + n / 30
            _, hidden = feed_frame(gate, frame(seq, ts), now)
            if hidden:
                asks.append(now)
        assert not gate.frozen, "the screen is never held longer than FREEZE_MAX_S"
        assert len(asks) >= 20 / KEY_ASK_S - 2, f"asked every {KEY_ASK_S} s the whole time (wave {wave})"
        assert asks[-1] > 19.0 and gate.wants_key
        later = [t for t in asks if t > FREEZE_MAX_S + 0.1]  # while held, every hidden frame says so (key_frame limits)
        assert all(b - a >= KEY_ASK_S - 1e-9 for a, b in zip(later, later[1:])), "never more often than KEY_ASK_S"
        seq, ts = seq + 4, ts + 3000
        _, hidden = feed_frame(gate, frame(seq, ts, key=True), now + 0.1)
        assert not hidden and not gate.wants_key, "the full frame came: nothing more asked"
        for n in range(1, 60):
            seq, ts = seq + 4, ts + 3000
            assert not feed_frame(gate, frame(seq, ts), now + 0.1 + n / 30)[1]
    gate = healing_gate(wave=12)
    feed_frame(gate, frame(0, 0, key=True), 0.0)
    feed_frame(gate, frame(4, 3000), 0.03, drop={1})
    last = 0
    for n in range(1, int((KEY_ASK_MAX_S + 5) * 30)):
        if feed_frame(gate, frame(4 + 4 * n, 3000 + 3000 * n), 0.03 + n / 30)[1]:
            last = 0.03 + n / 30
    assert KEY_ASK_MAX_S - 1 < last <= KEY_ASK_MAX_S + 0.1, "a camera that never answers is not asked forever"
    assert FREEZE_MAX_S < KEY_ASK_MAX_S


def test_the_wave_learnt_after_the_first_connection_never_shows_the_grey_haze():
    """«Тести 2.1.13» item 10: at the first connection the player opened before the station knew the camera's intra
    refresh; when it learnt it (≈9 s) the decoder began to hand out «corrupt» P-frames over nothing and the gate did
    not hold them: a grey haze for ≈1 s. Now the screen waits for the full frame from the moment the wave is known."""
    from rtp_relay import JOIN_MAX_S, FrameGate

    gate, seq, ts = FrameGate(clock=lambda: 0.0), 0, 0
    gate.join(0.0)  # the player opened (refresh unknown yet: the decoder drops what comes before a full frame)
    now = 0.0
    for n in range(1, 30 * 6):  # 6 s of P-frames, the full frame asked for never came
        seq, ts, now = seq + 4, ts + 3000, n / 30
        feed_frame(gate, frame(seq, ts), now)
    assert not gate.frozen
    gate.set_refresh(12, now)  # camera_refresh: the agent told the wave → the decoder may show corrupt frames now
    assert gate.frozen and gate.wants_key
    asked = False
    for n in range(1, 20):
        seq, ts = seq + 4, ts + 3000
        _, hidden = feed_frame(gate, frame(seq, ts), now + n / 30)
        asked = asked or hidden
        assert gate.hides(ts), f"P-frame {n} after the wave became known is never shown (the haze)"
    assert asked, "the camera is asked for the full frame at once"
    seq, ts = seq + 4, ts + 3000
    feed_frame(gate, frame(seq, ts, key=True), now + 0.7)
    assert not gate.frozen and not gate.hides(ts), "the first frame shown is the whole full frame"
    # Never stuck: no full frame at all → the wave's pictures after JOIN_MAX_S.
    stuck = FrameGate(clock=lambda: 0.0)
    stuck.join(0.0)
    stuck.set_refresh(12, 5.0)
    seq, ts, t = 0, 0, 5.0
    while t < 5.0 + JOIN_MAX_S + 0.2:
        seq, ts, t = seq + 4, ts + 3000, t + 1 / 30
        feed_frame(stuck, frame(seq, ts), t)
    assert not stuck.frozen


def test_the_first_packets_ask_the_camera_for_a_full_frame_before_any_player_opens():
    """«Тести 2.1.13» item 10: 6 s of video without a picture at the first connection; nothing asked for a full frame
    until the player opened. Now from the first packet, every KEY_ASK_S, until a whole one passed."""
    from rtp_relay import KEY_ASK_S, FrameGate

    gate, asks = FrameGate(clock=lambda: 0.0), []
    for n in range(0, 60):
        now = n / 30
        if feed_frame(gate, frame(4 * n, 3000 * n), now)[1]:
            asks.append(now)
    assert asks[0] == 0.0 and len(asks) >= 2 / KEY_ASK_S - 1
    feed_frame(gate, frame(240, 180000, key=True), 2.0)
    assert not gate.wants_key
    assert not feed_frame(gate, frame(244, 183000), 2.6)[1], "a whole full frame came: nothing more asked"


def test_a_wave_learnt_after_a_clean_full_frame_holds_nothing():
    from rtp_relay import FrameGate

    gate = FrameGate(clock=lambda: 0.0)
    gate.join(0.0)
    feed_frame(gate, frame(0, 0, key=True), 0.5)
    feed_frame(gate, frame(4, 3000), 0.55)
    gate.set_refresh(12, 0.6)
    assert not gate.frozen
    got, hidden = feed_frame(gate, frame(8, 6000), 0.65)
    assert len(got) == 4 and not hidden and not gate.hides(6000)
    gate.set_refresh(10, 0.7)  # the wave's length changed: nothing to wait for
    assert not gate.frozen


def test_with_intra_refresh_a_full_frame_asked_for_ends_the_wait_at_once():
    gate, seq, ts = healing_gate(wave=30), 0, 0
    feed_frame(gate, frame(seq, ts, key=True), 0.0)
    feed_frame(gate, frame(4, 1500), 0.02, drop={2})
    feed_frame(gate, frame(8, 3000), 0.04)
    assert gate.hides(3000)
    feed_frame(gate, frame(12, 4500, key=True), 0.12)
    assert not gate.frozen and not gate.hides(4500), "the full frame is shown: the pause took 0.1 s, not a wave"


def test_with_intra_refresh_another_loss_starts_the_wait_again_and_freeze_max_still_bounds_it():
    from rtp_relay import FREEZE_MAX_S

    gate, seq = healing_gate(wave=5), 0
    feed_frame(gate, frame(0, 0, key=True), 0.0)
    now, ts = 0.0, 0
    for n in range(1, 200):  # a loss in every 4th frame: never two clean waves in a row
        seq, ts, now = seq + 4, ts + 1500, n / 60
        feed_frame(gate, frame(seq, ts), now, drop={1} if n % 4 == 1 else ())
        if not gate.frozen:
            break
    assert FREEZE_MAX_S <= now < FREEZE_MAX_S + 0.1, "the picture is never held longer than FREEZE_MAX_S"


def test_the_player_matches_its_frames_to_the_hidden_ones():
    """FFmpeg numbers frames from the first timestamp it got; DisplayHold finds that from the relay's last frame."""
    from rtp_relay import DisplayHold

    class Relay:
        refresh_frames = 20
        sent_ts = None
        hidden = {4_000_000_000 + 1500 * 7 & 0xFFFFFFFF}

        def hides(self, ts):
            return ts in self.hidden

    relay, hold = Relay(), DisplayHold()
    first = 4_000_000_000
    seen = []
    for n in range(12):
        # The player decodes frame n while the relay may already have handed over the next one.
        relay.sent_ts = (first + 1500 * (n + (1 if n % 3 == 0 else 0))) & 0xFFFFFFFF
        seen.append(hold.hidden(relay, n * 1500 / 90_000))
    assert seen.index(True) == 7 and seen.count(True) == 1, "exactly the hidden frame, across the 32-bit wrap"
    relay.refresh_frames = None
    assert not hold.hidden(relay, 7 * 1500 / 90_000), "a camera without intra refresh: nothing is held here"


def test_the_relay_tells_the_wave_in_seconds():
    relay = RtpRelay(0, 0, clock=lambda: 0.0)
    for n in range(3):
        relay._stats.feed(packet(n, ts=n * 1500), 0.0)
    relay.set_refresh(23)
    window = relay.window()
    assert window["refreshFrames"] == 23 and window["refreshS"] == 0.38
    relay.set_refresh(None)
    assert relay.window()["refreshS"] is None


def test_the_relay_hides_a_broken_frame_and_asks_for_a_key_frame():
    import rtp_relay

    listen, forward = free_udp_port(), free_udp_port()
    player = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    player.bind(("127.0.0.1", forward))
    player.settimeout(0.5)
    asked = []
    rtp_relay.DAMAGE["listener"] = asked.append
    relay = RtpRelay(listen, forward, smoothing=False)
    assert relay.start()
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        packets = frame(0, 0, key=True) + frame(4, 3000) + frame(8, 6000, key=True)
        for i, p in enumerate(packets):
            if i != 5:  # one packet of the second frame lost
                camera.sendto(p, ("127.0.0.1", listen))
                time.sleep(0.002)
        got = []
        try:
            while True:
                got.append(player.recv(2048))
        except TimeoutError:
            pass
        assert sum(p[12:] in frame_flush.AUD.values() for p in got) == 2, "each whole frame: at once to the decoder"
        got = [parse_rtp(p)[0] for p in as_sent(got)]
        assert got == [0, 1, 2, 3, 8, 9, 10, 11], "the broken frame never reaches the player"
        assert asked == [relay], "the station asks for a key frame"
        window = relay.window()
        assert window["hiddenFrames"] == 1 and window["lossPct"] > 0
    finally:
        rtp_relay.DAMAGE["listener"] = None
        relay.stop()
        player.close()
        camera.close()


def test_full_frame_size_against_ordinary_frames():
    """Our firmware's Waybeam (qpDelta -12) sent 1.7 KB key frames against 8.7 KB ordinary ones: the picture
    blurred once a second. The relay reports both sizes so «Зв’язок» shows it."""
    stats = RtpStats(codec="h265")
    seq = 0

    def frame(ts, nal, packets, size, at):
        nonlocal seq
        for i in range(packets):
            body = bytes([49 << 1, 1, (0x80 if i == 0 else 0) | nal]) + b"\0" * (size - 15)
            stats.feed(struct.pack("!BBHII", 0x80, 97, seq & 0xFFFF, ts, 7) + body, at)
            seq += 1

    for n in range(120):
        frame(n * 1500, 19 if n % 60 == 0 else 1, 2 if n % 60 == 0 else 7, 1012, n / 60)
    window = stats.window(2.0)
    assert window["keyframeKb"] == 2.0, "two 1000-byte payloads"
    assert window["frameKb"] == 7.0
    assert stats.window(3.0)["keyframeKb"] == 2.0, "the last key frames are kept across windows"


def test_frame_sizes_unknown_without_frames():
    window = RtpStats().window(1.0)
    assert window["keyframeKb"] is None and window["frameKb"] is None


def test_received_bitrate_counts_neither_spares_nor_duplicates():
    """«Відео» in «Обладнання» on our firmware (2.0.62 showed 26,1 Мбіт/с at cbr 4096): the relay's own path —
    every packet arriving twice and 25 % Reed–Solomon spares — still counts the video once, in kbit/s."""
    import video_fec

    fec, stats = video_fec.FecReceiver(), RtpStats()
    stats.window(0.0)
    per_frame, frames = 7, 60  # 60 fps × 7 × 1220 bytes ≈ 4,1 Mbit/s, like cbr 4096
    seq = 0
    for f in range(frames):
        now = f / frames
        group = [packet(seq + i, f * 1500, size=1220, marker=i == per_frame - 1) for i in range(per_frame)]
        spares = video_fec.encode(group, video_fec.spares_for(per_frame, 25))
        for p in group:
            for out, arrival in fec.feed(p, now) + fec.feed(p, now):  # a copy of every packet
                stats.feed(out, arrival)
        for s in spares:
            for out, arrival in fec.spare(s, now):
                stats.feed(out, arrival)
        seq += per_frame
    window = stats.window(1.0)
    assert window["packets"] == per_frame * frames
    assert window["kbps"] == round(per_frame * frames * 1220 * 8 / 1000), "≈ 4,1 Mbit/s, not ×2 or with the spares"


def _seconds(stats, numbers, start=0.0, step=0.01):
    """The loss of each second: `numbers` = (sequence number or None, ...), one every `step` seconds."""
    out, per = [], round(1 / step)
    for i, seq in enumerate(numbers):
        if seq is not None:
            stats.feed(packet(seq & 0xFFFF, i * 900), start + i * step)
        if i % per == per - 1:
            window = stats.window(start + (i + 1) * step)
            out.append((window["lossPct"], window["cutPackets"]))
    return out


@pytest.mark.parametrize("cut", [60, 200, 900])
def test_the_hole_of_an_outage_is_not_loss(cut):
    """Starlink flights 2026-12-29: 0.5-9 s of nothing, then a good link. Counted as 60-90 % loss in the second the video
    came back, it ended the quick way back of «Авто» on the camera."""
    sent = [None if 200 <= n < 200 + cut else n for n in range(1500)]
    seconds = _seconds(RtpStats(), sent)
    assert max(loss for loss, _ in seconds) == 0.0
    assert sum(gone for _, gone in seconds) == cut, "told apart, not forgotten"


def test_real_loss_right_after_an_outage_is_seen():
    sent = [None if 200 <= n < 400 or (n > 400 and n % 5 == 0) else n for n in range(1000)]
    seconds = _seconds(RtpStats(), sent)
    assert seconds[4][0] >= 17, "but for the first moment of the return (OUTAGE_EDGE_S)"
    assert min(loss for loss, _ in seconds[5:]) >= 19


def _lossy_link(on, off, seconds=20, stats=None):
    """200 packets a second over a link that works `on` seconds, then breaks for `off`."""
    sent = [n if (n * 0.005) % (on + off) < on else None for n in range(200 * seconds)]
    return _seconds(stats or RtpStats(), sent, step=0.005)


@pytest.mark.parametrize("on, off", [(1.1, 0.6), (1.5, 0.5), (1.05, 1.05), (1.7, 0.8), (4.0, 0.8)])
def test_a_link_that_keeps_breaking_is_loss(on, off):
    """Review 2026-12-31: every hole was told apart, so 34 % lost read as 0 % on the screen and in the link test."""
    seen = _lossy_link(on, off)
    everything = RtpStats()
    everything._outages.back_from = lambda arrival: False
    first = int(on + off) + 1  # the first hole may be one single outage
    assert seen[first:] == _lossy_link(on, off, stats=everything)[first:], "from the second one on nothing is forgiven"
    assert sum(1 for _, gone in seen if gone) == 1 and max(loss for loss, _ in seen) > 30


def test_outages_far_apart_are_each_told_apart():
    seen = _lossy_link(8.0, 0.8, seconds=30)
    assert max(loss for loss, _ in seen) == 0.0 and sum(1 for _, gone in seen if gone) == 3


@pytest.mark.parametrize("through_fec", [False, True])
@pytest.mark.parametrize(
    "stray",
    [
        [(4.99 + i / 10000, 600 + i) for i in range(5)],  # queued before it, first at the return
        [(4.0, 650)],  # one came through in the middle
        [(3.6, 640), (4.4, 800)],
        [(4.999, 598)],  # overtaken before it
    ],
)
def test_a_packet_astray_does_not_make_the_outage_loss(stray, through_fec):
    """Review 2026-12-31: one packet out of place at the edge of an outage or in it gave 64-67 % loss."""
    import video_fec

    astray = {n for _, n in stray}
    came = [(n * 0.005, n) for n in range(1600) if not 600 <= n < 1000 and n not in astray]
    fec, stats, seconds, at = video_fec.FecReceiver(), RtpStats(), [], 1.0
    for arrival, n in sorted(came + stray):
        while arrival >= at:
            seconds.append(stats.window(at))
            at += 1.0
        data = packet(n, n * 450)
        for out, when in fec.feed(data, arrival) + fec.poll(arrival) if through_fec else [(data, arrival)]:
            stats.feed(out, when)
    seconds.append(stats.window(at))
    assert max(w["lossPct"] for w in seconds) <= 1.0
    assert sum(w["cutPackets"] for w in seconds) >= 395


def test_packets_straying_through_for_long_are_loss():
    """One packet every 0.6 s: an outage at first, then a link that loses nearly everything."""
    sent = [n if n < 400 or n % 120 == 0 else None for n in range(200 * 30)]
    seconds = _seconds(RtpStats(), sent, step=0.005)
    assert min(loss for loss, _ in seconds[14:]) > 95


@pytest.mark.parametrize("on, off", [(0.09, 0.5), (0.05, 0.55), (0.005, 0.6)])
def test_a_link_that_collapses_into_short_bursts_is_loss_at_once(on, off):
    """Second review 2026-12-31: every burst was a stray, so the loss read 0 % for 10 s and «Авто» stepped down so much later."""
    sent = [n if n < 1000 or (n * 0.005 - 5.0) % (on + off) < on else None for n in range(200 * 15)]
    everything = RtpStats()
    everything._outages.back_from = lambda arrival: False
    told, all_loss = (_seconds(stats, sent, step=0.005) for stats in (RtpStats(), everything))
    assert told[7:] == all_loss[7:], "two seconds, then nothing is forgiven"
    assert min(loss for loss, _ in told[7:]) > 65


def test_a_hole_shorter_than_an_outage_is_loss():
    sent = [None if 200 <= n < 240 else n for n in range(400)]
    assert _seconds(RtpStats(), sent)[2] == (40.0, 0)


def test_a_link_full_of_holes_is_loss_not_outages():
    """Ten packets a second and nine of ten lost: silences of a second and more, and not one of them an outage."""
    sent = [n if n % 10 == 0 else None for n in range(400)]
    seconds = _seconds(RtpStats(), sent, step=0.1)
    assert all(gone == 0 for _, gone in seconds)
    assert min(loss for loss, _ in seconds[1:]) == 90.0


def _after_silence(missed, stats, per_second=300, seconds=8):
    """The loss of each second after `missed` packets went by unheard: every 50th packet of the link is lost."""
    for n in range(per_second * 2):
        stats.feed(packet(n, n * 300), n / per_second)
    stats.window(2.0)
    start, out = 2.0 + missed / per_second, []
    for n in range(per_second * seconds):
        if n % 50 != 25:
            stats.feed(packet(per_second * 2 + missed + n, n * 300), start + n / per_second)
        if n % per_second == per_second - 1:
            out.append(stats.window(start + (n + 1) / per_second)["lossPct"])
    return out


@pytest.mark.parametrize("silence", [8, 20, 109, 110, 120, 150, 200, 216, 300, 330, 400])
def test_loss_is_seen_after_a_silence_of_any_length(silence):
    """Review 2027-01-01: the drone handed over for 120 s and given back = 36000 packets unheard. The new numbers looked
    late, the newest one stayed behind and 2 % of loss read 0 % until they caught up with it, minutes later."""
    seconds = _after_silence(silence * 300, RtpStats())
    assert seconds[0] <= 2.0, "the silence itself is no loss"
    assert all(1.9 <= loss <= 2.1 for loss in seconds[1:]), seconds


class _NoPacer:
    def busy(self):
        return False

    def schedule(self, *_):
        pass


class _ThroughRelay:
    """The counter at the end of the relay's whole way (FecReceiver holds and orders the packets before it)."""

    def __init__(self):
        self.now = 0.0
        self.relay = RtpRelay(0, 0, clock=lambda: self.now)

    def feed(self, data, arrival):
        self.now = arrival
        self.relay._take(data, arrival, self.relay._fec, _NoPacer(), lambda _: None, 0.0)

    def window(self, at):
        self.now = at
        return self.relay.window()


def test_the_relay_of_a_flight_counts_right_after_the_drone_came_back():
    """The same relay lives as long as the flight screen is open, a handover there and back included: its whole way."""
    seconds = _after_silence(120 * 300, _ThroughRelay())
    assert seconds[0] <= 2.0 and all(1.9 <= loss <= 2.1 for loss in seconds[1:]), seconds


@pytest.mark.parametrize("counter", [RtpStats, _ThroughRelay])
@pytest.mark.parametrize("outage", [0, 300])
@pytest.mark.parametrize(
    "late, behind, between",
    [(2, 600, 1), (10, 600, 1), (30, 600, 0), (300, 840, 0), (300, 2500, 0), (200, 600, 1)],
)
def test_a_stretch_of_old_packets_is_no_loss(counter, outage, late, behind, between):
    """Review of PR 1081: two and more old packets in a live stream moved the count back, and the next live one gave 20-90 %
    of loss that never was. Old ones in one go or between the live ones, also right after an outage."""
    stats, rate, at, seconds = counter(), 300, 11.0, []
    sent = [(n / rate, n) for n in range(3000, 7500) if not 4500 <= n < 4500 + outage]
    begin = 4500 + outage + 30
    sent += [((begin + i * between) / rate + 0.0001 + i * 1e-6, begin - behind + i) for i in range(late)]
    for when, n in sorted(sent):
        while when >= at:
            seconds.append(stats.window(at))
            at += 1.0
        stats.feed(packet(n, n * 300), when)
    seconds.append(stats.window(at))
    assert max(w["lossPct"] for w in seconds[1:]) == 0.0
    assert not any(w["restarted"] for w in seconds[1:])


def _with_copies(lost, behind, rate=1250, seconds=4):
    """A live stream in which exact copies of packets `behind` numbers old came in place of the `lost` ones."""
    relay, at, out = _ThroughRelay(), 1.0, []
    for n in range(rate * seconds + 8000):
        when = n / rate
        while when >= at:
            out.append({**relay.window(at), "fec": relay.relay.fec_window()})
            at += 1.0
        number = n - behind if n in lost else n
        relay.feed(packet(number, number * 72), when)
    return out


@pytest.mark.parametrize("behind", [10, 300, 600, 2500, 4599, 7257])
def test_an_old_copy_in_place_of_a_lost_packet_is_still_a_loss(behind):
    """Owner's bench 2027-01-02: ten packets were lost and exact copies of ones 5.8 s old came in their places. The copies
    were counted as arrived: 412 ms without a picture at 0 % of loss, also for «Авто» and the spares."""
    lost = set(range(8200, 8205)) | set(range(8300, 8305))  # both in the second from 6 to 7
    seconds = _with_copies(lost, behind)
    assert seconds[6]["lossPct"] == round(100 * 10 / 1250, 1)
    assert (seconds[6]["packets"], seconds[6]["fec"]["lost"]) == (1240, 10)
    assert not seconds[6]["restarted"]
    others = seconds[1:6] + seconds[7:]
    assert max(w["lossPct"] for w in others) == 0.0 and not any(w["fec"]["lost"] for w in others)


@pytest.mark.parametrize("copied", ["all", "ends"])
@pytest.mark.parametrize("hole", [0.7, 1.5])
def test_copies_in_a_longer_pause_are_no_stream_begun_again(hole, copied):
    """Review of PR 1120: half a second of nothing but copies was taken for a file played again; a pause of Starlink is longer."""
    first, last = 8200, 8200 + round(hole * 1250) - 1
    lost, relay, bare = set(range(first, last + 1)), _ThroughRelay(), _ThroughRelay()
    for n in range(11000):
        if n == 8000:
            relay.window(6.4), bare.window(6.4)
        if n not in lost:
            relay.feed(packet(n, n * 72), n / 1250), bare.feed(packet(n, n * 72), n / 1250)
        elif copied == "all" or n in (first, last):
            relay.feed(packet(n - 7257, (n - 7257) * 72), n / 1250)
    window, without = relay.window(8.8), bare.window(8.8)
    figures = ("packets", "lossPct", "cutPackets", "restarted", "kbps")
    assert {k: window[k] for k in figures} == {k: without[k] for k in figures}, "the same as with no copies at all"
    assert window["packets"] == 3000 - len(lost) and relay.relay.stream_restarts == bare.relay.stream_restarts == 0
    fec, without = relay.relay.fec_window(), bare.relay.fec_window()
    assert fec["copies"] == (len(lost) if copied == "all" else 2) and without["copies"] == 0
    assert {**fec, "copies": 0} == without
    assert relay.relay.fec_window()["copies"] == 0, "each second its own"


def test_an_old_copy_of_a_spare_rebuilds_nothing():
    """Review of PR 1120: the spare of a one-packet frame is that packet: its copy brought a packet 5.8 s old back."""
    relay, spare_of = _ThroughRelay(), {}
    for n in range(9000):
        live = packet(n, n * 72)
        relay.feed(live, n / 1250)
        if n % 10 == 0:
            spare_of[n] = video_fec.encode([live], 1)[0]
            relay.feed(spare_of[n], n / 1250)
        if n in (8005, 8015, 8025):
            relay.feed(spare_of[n - 7005], n / 1250)
    fec = relay.relay.fec_window()
    assert (fec["lost"], fec["recovered"], fec["copies"]) == (0, 0, 3)
    assert relay.relay.stream_restarts == 0 and relay.window(7.2)["lossPct"] == 0.0


def test_a_camera_that_starts_anew_with_the_same_first_packets_loses_none_of_them():
    relay = _ThroughRelay()
    for n in range(300):
        relay.feed(packet(n, n * 300), n / 300)
    relay.window(1.0)
    for n in range(300):
        relay.feed(packet(n, n * 300 if n < 5 else 7 + n * 300), 30.0 + n / 300)
    assert relay.relay.fec_window()["copies"] == 0


def test_a_copy_by_another_way_does_not_move_the_video():
    """Only a packet that is new says that the camera changed its way: a change forgives the loss around it."""
    relay = _ThroughRelay()
    live, spare = packet(7, 7), video_fec.encode([packet(7, 7)], 1)[0]
    assert not relay.relay._copied(live) and not relay.relay._copied(spare)
    relay.feed(live, 1.0), relay.feed(spare, 1.0)
    relay.now = 6.8
    assert relay.relay._copied(live) and relay.relay._copied(spare) and not relay.relay._copied(packet(8, 8))


def test_copies_beside_a_whole_stream_change_nothing():
    relay = _ThroughRelay()
    for n in range(10000):
        relay.feed(packet(n, n * 72), n / 1250)
        if n > 7000 and n % 100 < 10:
            relay.feed(packet(n - 6000, (n - 6000) * 72), n / 1250)
        if n == 7499:
            relay.window(6.0), relay.relay.fec_window()
    window, fec = relay.window(8.0), relay.relay.fec_window()
    assert (window["lossPct"], window["packets"], window["restarted"]) == (0.0, 2500, False)
    assert (fec["lost"], fec["unrecovered"]) == (0, 0)


def test_a_late_packet_that_fills_its_gap_is_no_loss():
    relay = _ThroughRelay()
    for n in range(1250):
        if n != 600:
            relay.feed(packet(n, n * 72), n / 1250)
        if n == 603:  # within REORDER_S
            relay.feed(packet(600, 600 * 72), n / 1250)
    window = relay.window(1.0)
    assert (window["lossPct"], window["packets"]) == (0.0, 1250)


def test_a_stream_begun_again_byte_for_byte_is_followed():
    """A source that plays the same packets again (a file, a simulator) is no copy of the network: nothing else comes."""
    relay, rate = _ThroughRelay(), 300
    for n in range(rate * 4):
        relay.feed(packet(n, n * 300), n / rate)
    relay.window(4.0)
    for n in range(rate * 3):
        relay.feed(packet(n, n * 300), 4.0 + n / rate)
        if n % rate == rate - 1:
            window = relay.window(5.0 + n // rate)
    assert window["packets"] == rate and window["lossPct"] == 0.0


def test_camera_2_and_the_sound_get_no_old_copies():
    """Each stream by itself: the same number in another one is no copy."""
    relay, heard = _ThroughRelay(), []
    relay.relay.on_audio = lambda data, now: heard.append(parse_rtp(data)[0])
    for n in (1, 2, 3, 2, 4):
        relay.feed(packet(n, n * 960, payload=98, size=100), n / 50)
        relay.feed(packet(n, n * 960), n / 50)
    assert heard == [1, 2, 3, 4]
    assert relay.window(1.0)["packets"] == 4


def test_a_loss_right_after_the_silence_is_not_hidden():
    """Review of PR 1081: the first packet after it was not expected, so the first lost one was not missed."""
    stats = RtpStats()
    for n in range(100):
        stats.feed(packet(n, n * 1800), n / 50)
    stats.window(2.0)
    for n in range(50):
        if n != 20:
            stats.feed(packet(40100 + n, n * 1800), 800.0 + n / 50)
    assert stats.window(801.0)["lossPct"] == 2.0


def test_a_camera_that_counts_from_its_start_again_without_a_silence_is_followed():
    stats = RtpStats()
    for n in range(20000, 20300):
        stats.feed(packet(n, n * 300), n / 300)
    for n in range(900):
        if n % 50 != 25:
            stats.feed(packet(n, n * 300), 20300 / 300 + n / 300)
        if n % 300 == 299:
            window = stats.window(20300 / 300 + (n + 1) / 300)
    assert window["lossPct"] == 2.0


def test_a_silence_of_almost_a_whole_round_of_numbers_is_over_within_two_seconds():
    """The new numbers stand right behind the old ones, like packets that are only late: they pass them by themselves."""
    seconds = _after_silence(0x10000 - 500, RtpStats())
    assert all(1.9 <= loss <= 2.1 for loss in seconds[2:]), seconds


@pytest.mark.parametrize("behind", [1, 400, 511, 512, 700, 2000, 20000])
def test_one_very_late_packet_moves_nothing_back(behind):
    stats = RtpStats()
    for n in range(30000, 30300):
        stats.feed(packet(n, n * 300), n / 300)
        if n % 100 == 50:
            stats.feed(packet(n - behind, (n - behind) * 300), n / 300)
    window = stats.window(101.0)
    assert window["lossPct"] == 0.0 and window["cutPackets"] == 0
    for n in range(30300, 30600):  # and the loss after it is counted as ever
        if n % 50 != 25:
            stats.feed(packet(n, n * 300), n / 300)
    window = stats.window(102.0)
    assert window["lossPct"] == 2.0 and not window["restarted"]


def test_the_camera_switching_its_path_is_not_counted_as_loss():
    """Owner's camera, 2026-12-08: right after an update it pushed through WireGuard, then the station moved it to the
    LAN; the preflight said «втрачається до 15 % пакетів» on a plain LAN. The packets lost at the switch (and a
    sequence jump no link makes) are the switch, not the link."""
    stats = RtpStats()
    for seq in range(100):
        stats.feed(packet(seq, seq * 1500), 10.0 + seq * 0.005)
    stats.path_changed()  # the next packets come from the camera's LAN address
    for seq in range(130, 200):
        stats.feed(packet(seq, seq * 1500), 10.6 + seq * 0.002)
    window = stats.window(11.0)
    assert window["lossPct"] == 0.0 and window["restarted"]
    for seq in list(range(200, 250)) + list(range(9000, 9050)):  # the encoder started its count again
        stats.feed(packet(seq, seq * 1500), 11.1)
    assert stats.window(12.0)["lossPct"] == 0.0
    for seq in range(9050, 9150):  # an ordinary loss is still counted
        if seq % 10 != 5:
            stats.feed(packet(seq, seq * 1500), 11.2 + (seq - 9050) * 0.005)
    assert stats.window(13.0)["lossPct"] == 10.0


def test_parameter_sets_are_found_in_single_and_aggregated_packets():
    from rtp_relay import parameter_sets

    vps, sps, pps = b"\x40\x01v", b"\x42\x01s", b"\x44\x01p"
    assert parameter_sets(sps, "h265") == {"sps": sps}
    assert parameter_sets(b"\x26\x01frame", "h265") == {}, "an ordinary frame"
    ap = b"\x60\x01" + b"".join(len(x).to_bytes(2, "big") + x for x in (vps, sps, pps))
    assert parameter_sets(ap, "h265") == {"vps": vps, "sps": sps, "pps": pps}
    stap = b"\x18" + b"".join(len(x).to_bytes(2, "big") + x for x in (b"\x67s", b"\x68p"))
    assert parameter_sets(stap, "h264") == {"sps": b"\x67s", "pps": b"\x68p"}
    assert parameter_sets(b"\x60\x01\x00\x09\x40", "h265") == {}, "a cut aggregation packet"


def test_a_player_opened_again_waits_for_a_full_frame_and_asks_for_it():
    """Owner's drone, 2026-12-09: the player opened again mid-stream and no full frame came for 5 minutes."""
    from rtp_relay import JOIN_ASK_S, JOIN_MAX_S, KEY_ASK_S, FrameGate

    def frame(seq, key=False):
        nal = 19 if key else 1
        header = struct.pack("!BBHII", 0x80, 0x80 | 97, seq, seq * 3000, 0x55)
        return header + bytes([nal << 1, 1]) + b"x" * 50

    for wave in (None, 12):
        gate = FrameGate()
        gate.refresh_frames = wave
        # The first packet ever: no decoder has had a full frame, the camera is asked at once («Тести 2.1.13»).
        assert gate.feed(frame(1), 0, 0.0) == ([(frame(1), 0)], True)
        gate.join(1.0)
        got, ask = gate.feed(frame(2), 0, 1.01)
        assert ask and got, "asked at once; the decoder gets every frame"
        assert not gate.feed(frame(3), 0, 1.02)[1], "not again before JOIN_ASK_S"
        assert gate.feed(frame(4), 0, 1.02 + JOIN_ASK_S)[1], "and again while it waits"
        assert gate.feed(frame(5), 0, 1.02 + JOIN_ASK_S + 0.05)[1] is False
        if wave:
            assert gate.hides(4 * 3000) and gate.hides(5 * 3000), "the wave's pictures stay off the screen"
        got, ask = gate.feed(frame(6, key=True), 0, 1.7)
        assert not ask and not gate.frozen and not gate.hides(6 * 3000), "the full frame ends the wait"
        assert not gate.feed(frame(7), 0, 1.8)[1], "nothing more asked"
        gate.join(10.0)
        for n in range(8, 200):
            now = 10.0 + (n - 8) / 30
            gate.feed(frame(n), 0, now)
        assert now > 10.0 + JOIN_MAX_S and not gate.frozen, "never stuck"
        assert gate.feed(frame(200), 0, now + KEY_ASK_S)[1], "but the camera is still asked for its full frame"


def test_the_screen_hold_covers_a_frame_ffmpeg_numbers_one_late():
    from rtp_relay import DisplayHold

    class Relay:
        refresh_frames, frame_step, sent_ts = 12, 3000, 15000

        def hides(self, ts):
            return ts == 6000

    hold = DisplayHold()
    hold.base = 0
    shown = {ts: hold.hidden(Relay(), ts / 90000) for ts in (3000, 6000, 9000, 12000)}
    assert shown == {3000: False, 6000: True, 9000: True, 12000: False}, "the held frame and the one after it"


def h265_frame(first_seq, ts, ssrc, size, key=False, mtu=1200):
    """One H.265 frame as the camera sends it: one packet, or fragmentation units (type 49) when it is bigger."""
    nal = 19 if key else 1
    body = bytes([nal << 1, 1]) + bytes(range(256)) * (size // 256 + 1)
    body = body[:size]
    if len(body) <= mtu:
        return [struct.pack("!BBHII", 0x80, 0x80 | 97, first_seq & 0xFFFF, ts, ssrc) + body]
    rest, out = body[2:], []
    pieces = [rest[i : i + mtu] for i in range(0, len(rest), mtu)]
    for n, piece in enumerate(pieces):
        last = n == len(pieces) - 1
        fu = (0x80 if n == 0 else 0) | (0x40 if last else 0) | nal
        marker = 0x80 if last else 0
        header = struct.pack("!BBHII", 0x80, marker | 97, (first_seq + n) & 0xFFFF, ts, ssrc)
        out.append(header + bytes([49 << 1, 1, fu]) + piece)
    return out


def test_a_camera_that_restarted_its_stream_in_flight_is_asked_for_a_full_frame_at_once():
    """Owner's drone 2026-12-10 13:18: a power cycle in flight = a new source id, sequence and clock."""
    from rtp_relay import FrameGate

    gate = FrameGate()
    for n in range(5):
        assert gate.feed(h265_frame(n, n * 3000, 0xAA, 300, key=n == 0)[0], 0, n / 30)[0]
    assert gate.restarts == 0
    got, ask = gate.feed(h265_frame(40000, 777, 0xBB, 300)[0], 0, 30.0)
    assert gate.restarts == 1 and ask, "a new stream: the camera is asked for a full frame with its first frame"
    whole = h265_frame(40001, 777 + 18000, 0xBB, 300_000, key=True)
    passed = []
    for p in whole:
        passed += gate.feed(p, 0, 30.2)[0]
    assert [p for p, _ in passed] == whole and not gate.wants_key, "the full frame goes on whole, nothing more asked"


def test_a_300_kb_key_frame_at_5_fps_after_the_camera_restarted_comes_out_whole():
    """The relay over real sockets: the old stream, then the restarted camera from another port (new source id,
    sequence and clock) sends a 300 KB full frame at 5 frames a second: every packet of it reaches the player."""
    listen, forward = free_udp_port(), free_udp_port()
    player = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    player.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 * 1024 * 1024)
    player.bind(("127.0.0.1", forward))
    player.settimeout(3)
    relay = RtpRelay(listen, forward)
    assert relay.start()
    old, new = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sent_old = []
        for n in range(10):
            for p in h265_frame(100 + n, 5000 + n * 3000, 0x1111, 900, key=n == 0):
                old.sendto(p, ("127.0.0.1", listen))
                sent_old.append(p)
            time.sleep(1 / 30)
        got = as_sent([player.recv(65536) for _ in range(len(sent_old) + 10)])
        assert got == sent_old
        key = h265_frame(52000, 9_000_000, 0x2222, 300_000, key=True)
        after, seq = [], 52000 + len(key)
        for n in range(3):
            after.append(h265_frame(seq, 9_000_000 + (n + 1) * 18000, 0x2222, 4000))
            seq += len(after[-1])
        assert len(key) > 200
        for frame_packets in [key] + after:
            for p in frame_packets:
                new.sendto(p, ("127.0.0.1", listen))
            time.sleep(0.2)  # 5 frames a second
        expected = key + [p for f in after for p in f]
        received = as_sent([player.recv(65536) for _ in range(len(expected) + 4)])
        shift = (struct.unpack_from("!H", received[0], 2)[0] - 52000) & 0xFFFF  # the old stream's delimiters
        received = [
            p[:2] + struct.pack("!H", (struct.unpack_from("!H", p, 2)[0] - shift) & 0xFFFF) + p[4:] for p in received
        ]
        assert received == expected, "the whole full frame and the frames after it, in order"
        assert relay.stream_restarts == 1
    finally:
        relay.stop()
        for s in (player, old, new):
            s.close()


def test_a_held_picture_without_packets_is_no_pause_but_a_lost_link():
    # Bench 2026-12-11: the flight began while the camera restarted; the gate waited for a full frame from the player's
    # join with nothing arriving, so the link monitor never said «lost» (65 s without picture, two 1-s outages).
    import rtp_relay

    now = [100.0]
    relay = RtpRelay(0, 0, clock=lambda: now[0])
    relay.set_refresh(23)
    relay.joined()
    assert relay._gate.frozen
    assert relay.paused() == (False, False), "no packet ever came: not a pause"
    relay._stats.feed(packet(0, ts=0), now[0])
    assert relay.paused()[0], "packets come and the picture waits for a full frame: a pause"
    now[0] += rtp_relay.PAUSE_NEEDS_PACKETS_S + 0.5
    assert relay.paused() == (False, False), "the packets stopped: a lost link again"


# --- audit 2026-12-15, B3: only the camera's video is played -------------------------------------------------------
def test_the_sender_lock_keeps_the_camera_and_follows_its_real_moves():
    from rtp_relay import SenderLock

    lock = SenderLock(expected=["10.47.1.5"])
    cam = packet(1, ssrc=0xAAAA)
    assert lock.accept("::ffff:192.168.1.10", cam, 0.0), "the first video sender is the camera"
    assert not lock.accept("192.168.1.66", packet(2, ssrc=0xBBBB), 0.1), "a stranger's picture is dropped"
    assert not lock.accept("192.168.1.66", b"\x80\x62" + bytes(30), 0.1), "a stranger's sound too"
    assert lock.accept("192.168.1.10", packet(3, ssrc=0xAAAA), 0.15)
    assert lock.accept("100.64.0.9", packet(4, ssrc=0xAAAA), 0.2), "the camera's own stream on a new path"
    assert not lock.accept("192.168.1.10", packet(5, ssrc=0xCCCC), 0.25), "the old path is not the camera now"
    assert lock.accept("10.47.1.5", packet(6, ssrc=0xDDDD), 0.3), "the camera's own tunnel address always"
    assert lock.accept("192.168.1.66", packet(7, ssrc=0xEEEE), 0.3 + SenderLock.SWITCH_S), "after silence: restarted"
    assert lock.refused == 3


def test_the_relay_never_plays_a_second_sender():
    listen, forward = free_udp_port(), free_udp_port()
    player = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    player.bind(("127.0.0.1", forward))
    player.settimeout(1)
    relay = RtpRelay(listen, forward, smoothing=False)
    relay.senders.SWITCH_S = 60  # the camera never falls silent in this test
    assert relay.start()
    camera, rogue = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rogue.bind(("127.0.0.2", 0))
    try:
        for seq in range(10):
            camera.sendto(packet(seq, seq * 3000), ("127.0.0.1", listen))
            rogue.sendto(packet(500 + seq, seq * 3000, ssrc=0x9999), ("127.0.0.1", listen))
            time.sleep(0.005)
        got = []
        try:
            while True:
                got.append(parse_rtp(player.recv(2048))[2])
        except TimeoutError:
            pass
        assert got and set(got) == {0x1234}, "only the camera's packets reach the player"
        relay.errors += 2
        first, second = relay.fec_window(), relay.fec_window()
        assert first["refused"] == relay.senders.refused > 0 and first["failed"] == 2, "the flight's record says it"
        assert second["refused"] == second["failed"] == 0, "each second its own"
        assert second["sender"] == "127.0.0.1"
    finally:
        relay.stop()
        for s in (player, camera, rogue):
            s.close()


def test_a_packet_that_breaks_the_parser_never_ends_the_video():
    # Code audit 2.1.26 (C4): only TimeoutError / OSError were caught; any other error ended the relay's thread for good.
    listen, forward = free_udp_port(), free_udp_port()
    player = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    player.bind(("127.0.0.1", forward))
    player.settimeout(2)
    relay = RtpRelay(listen, forward)
    real_take, broken = relay._take, []

    def take(data, *a):
        if data is not None and data[:4] == b"BAD!":
            broken.append(1)
            raise IndexError("a parser bug")
        return real_take(data, *a)

    relay._take = take
    assert relay.start()
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        camera.sendto(b"BAD!" + bytes(20), ("127.0.0.1", listen))
        deadline = time.monotonic() + 2
        while not broken and time.monotonic() < deadline:
            time.sleep(0.01)
        assert broken and relay.alive() and relay.errors == 1
        camera.sendto(packet(1), ("127.0.0.1", listen))
        assert parse_rtp(player.recv(2048))[0] == 1, "the next packet still plays"
    finally:
        relay.stop()
        player.close()
        camera.close()
    assert not relay.alive()


class _ResettingSocket:
    """A real UDP socket whose first receives fail the way Windows does after an ICMP «port unreachable»."""

    def __init__(self, sock, resets):
        self._sock, self.left = sock, resets

    def recvfrom(self, size):
        if self.left > 0:
            self.left -= 1
            raise ConnectionResetError(10054, "WSAECONNRESET")
        return self._sock.recvfrom(size)

    def __getattr__(self, name):
        return getattr(self._sock, name)


def test_a_windows_connection_reset_never_ends_the_video_or_the_second_stream():
    # Audit 2.1.37: the punch toward the camera («IPv6») can come back as WSAECONNRESET on the next receive; it is
    # an OSError, so the relay's thread ended for good and nothing restarted it.
    listen, forward = free_udp_port(), free_udp_port()
    player = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    player.bind(("127.0.0.1", forward))
    player.settimeout(2)
    relay = RtpRelay(listen, forward)
    real_bind, wrapped = relay._bind, []

    def bind(*a):
        sock = real_bind(*a)
        if sock is not None:
            sock = _ResettingSocket(sock, 2)
            wrapped.append(sock)
        return sock

    relay._bind = bind
    assert relay.start()
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        deadline = time.monotonic() + 2
        while any(s.left for s in wrapped) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert wrapped and not any(s.left for s in wrapped)
        assert relay.alive() and relay.resets == 2
        assert relay._side_thread is None or relay._side_thread.is_alive()
        camera.sendto(packet(1), ("127.0.0.1", listen))
        assert parse_rtp(player.recv(2048))[0] == 1, "the video still plays after the resets"
    finally:
        relay.stop()
        player.close()
        camera.close()
    assert not relay.alive()


def test_the_pacer_sleeps_precisely_instead_of_a_tick_rounded_wait():
    # Code audit 2.1.26 (D2): the pacer's condition timeout rounded up to Windows' 15.6-ms tick.
    from rtp_relay import _PacedSender

    sent, now, naps = [], [10.0], []

    def sleep(s):
        naps.append(s)
        now[0] += s

    pacer = _PacedSender(sent.append, lambda: now[0], sleep=sleep)
    try:
        pacer.schedule(10.012, b"1")
        deadline = time.monotonic() + 2
        while not sent and time.monotonic() < deadline:
            time.sleep(0.005)
        assert sent == [b"1"] and naps and naps[0] == pytest.approx(0.012)
    finally:
        pacer.stop()


# --- audit 2.1.48: V2, V4, V7 ------------------------------------------------------------------------------------------


def test_a_full_frame_the_player_missed_is_asked_for_again():
    """V2: the asked full frame passed while FFmpeg was still opening; nobody asked again, no picture for seconds."""
    for wave in (None, 5):
        gate = FrameGate("h265")
        gate.set_refresh(wave, 0.0)
        seq, now, asks = 0, 0.0, []

        def one(key=False):
            nonlocal seq, now
            now += 1 / 30
            packets = frame(seq, seq * 100, key=key)
            seq += len(packets)
            hidden = False
            for p in packets:
                hidden = gate.feed(p, now, now)[1] or hidden
            if hidden:
                asks.append(round(now, 2))

        one(key=True)
        gate.join(now, player=True)
        asks.clear()
        one(key=True)  # …and the player got nothing of it
        for _ in range(60):
            one()
        assert len(asks) >= 3, "still asked every half second"
        gate.player_decodes(now)
        asks.clear()
        one(key=True)
        for _ in range(60):
            one()
        assert asks == [], "the player has its picture: never asked for nothing"


def test_a_player_that_decodes_the_first_full_frame_costs_no_second_one():
    gate = FrameGate("h265")
    gate.join(0.0, player=True)
    asked = [gate.feed(p, 0.1, 0.1)[1] for p in frame(0, 0, key=True)]
    gate.player_decodes(0.2)
    for n in range(1, 60):
        asked += [gate.feed(p, 0.1 + n / 30, 0.1 + n / 30)[1] for p in frame(n * 4, n * 3000)][1:]
    assert not any(asked[4:])


def test_a_second_and_a_half_of_lost_packets_is_loss_not_a_restarted_camera():
    """V4: 600 packets (1.4 s at 4 Mbit/s) counted as «the camera restarted» and the player was opened again."""
    gate = FrameGate("h265")
    for p in frame(0, 0, key=True):
        gate.feed(p, 0.0, 0.0)
    hidden = [gate.feed(p, 1.5, 1.5)[1] for p in frame(604, 135000)]
    assert gate.restarts == 0 and any(hidden), "a loss: the camera is asked for a full frame"
    for p in frame(604 + 4 + SEQ_JUMP, 270000):
        gate.feed(p, 9.0, 9.0)
    assert gate.restarts == 1, "a real jump is a new stream"
    for p in frame(100, 280000):  # the count far back: a stream started again, never waited for
        gate.feed(p, 9.1, 9.1)
    assert gate.restarts == 2


def test_the_relay_says_how_long_the_packets_flow_again():
    clock = [10.0]
    relay = RtpRelay(free_udp_port(), free_udp_port(), clock=lambda: clock[0])
    assert relay.flowing_s() == 0.0
    relay._note_flow(10.0)
    clock[0] = 11.0
    relay._note_flow(11.0)  # a second of silence before it
    clock[0] = 11.3
    relay._note_flow(11.3)
    assert abs(relay.flowing_s() - 0.3) < 1e-6
    clock[0] = 12.5
    assert relay.flowing_s() == 0.0, "nothing comes now"


class _FailingSocket:
    """Real packets after some network errors (Windows: the adapter went to sleep, WSAENETDOWN 10050)."""

    family = socket.AF_INET

    def __init__(self, real, errors):
        self.real, self.errors = real, errors

    def recvfrom(self, size):
        if self.errors:
            self.errors -= 1
            raise OSError(10050, "network is down")
        return self.real.recvfrom(size)

    def __getattr__(self, name):
        return getattr(self.real, name)


def test_a_network_error_never_ends_the_video(monkeypatch):
    """V7: any error but «connection reset» ended the relay's thread for good, and a reopen did not start another."""
    listen, forward = free_udp_port(), free_udp_port()
    real = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    real.bind(("127.0.0.1", listen))
    player = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    player.bind(("127.0.0.1", forward))
    player.settimeout(3)
    relay = RtpRelay(listen, forward, smoothing=False)
    monkeypatch.setattr(relay, "_bind", lambda port=None: _FailingSocket(real, 3) if port is None else None)
    assert relay.start()
    try:
        camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for p in frame(0, 0, key=True):
            camera.sendto(p, ("127.0.0.1", listen))
        assert player.recv(2000)
        assert relay.alive() and relay.errors >= 3
        camera.close()
    finally:
        relay.stop()
        player.close()
    assert not relay.alive(), "…and stop() still ends it"


def test_the_relay_names_a_frame_before_the_player_can_have_it():
    """The decoder may be faster than the relay's thread (a busy PC): a name written after the sending let it number every
    later frame one too early, so the last broken picture of a pause was shown."""

    class FastPlayer:
        """Asks which frame came last at the very moment its last packet arrives."""

        def __init__(self):
            self.seen = []

        def sendto(self, packet, _target):
            if packet[1] & 0x80 and len(self.seen) < 4:
                self.seen.append(relay.sent_ts)
                if len(self.seen) == 4:
                    done.set()

        def close(self):
            pass

    done, player = threading.Event(), FastPlayer()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    relay = RtpRelay(port, 9, smoothing=False, sock=sock)
    relay._sock, relay._out = sock, player
    thread = threading.Thread(target=relay._run, daemon=True)
    thread.start()
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for n in range(4):
            camera.sendto(struct.pack("!BBHII", 0x80, 0x80 | 97, n, n * 3000, 7) + b"\x02\x01\xaa", ("127.0.0.1", port))
        assert done.wait(5)
    finally:
        relay.stop()
        camera.close()
    # FFmpeg's names: the first frame by its own time, each later one by the delimiter before it (frame_flush).
    assert player.seen == [0, 1, 3001, 6001]


def test_the_relay_names_an_unfinished_frame_before_the_next_one_goes_out():
    """A frame's last packet is lost: the next frame's first packet hands the unfinished one to the decoder."""

    class FastPlayer:
        def __init__(self):
            self.seen = []

        def sendto(self, _packet, _target):
            self.seen.append(relay.sent_ts)
            if len(self.seen) == 4:
                done.set()

        def close(self):
            pass

    done, player = threading.Event(), FastPlayer()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    relay = RtpRelay(port, 9, smoothing=False, sock=sock)
    relay._sock, relay._out = sock, player
    threading.Thread(target=relay._run, daemon=True).start()
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for n, (ts, last) in enumerate(((0, True), (3000, False), (6000, False), (6000, True))):
            head = struct.pack("!BBHII", 0x80, (0x80 if last else 0) | 97, n, ts, 7)
            camera.sendto(head + b"\x02\x01\xaa", ("127.0.0.1", port))
        assert done.wait(5)
    finally:
        relay.stop()
        camera.close()
    # The first frame and its delimiter, the start of the second (called 1), then the third's first packet.
    assert player.seen[:4] == [0, 0, 0, 1]
