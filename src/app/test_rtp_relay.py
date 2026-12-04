import socket
import struct
import time

import pytest

from rtp_relay import RtpRelay, RtpStats, parse_rtp


def packet(seq, ts=0, ssrc=0x1234, payload=97, size=1200):
    header = struct.pack("!BBHII", 0x80, payload, seq & 0xFFFF, ts & 0xFFFFFFFF, ssrc)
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
        started = time.monotonic()
        for seq in range(10):
            camera.sendto(packet(seq, seq * 3000), ("127.0.0.1", listen))
        received = [parse_rtp(player.recv(2048))[0] for _ in range(10)]
        assert received == list(range(10))
        assert time.monotonic() - started >= 0.025, "held for the smoothing delay"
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
        received = [player.recv(2048) for _ in range(5)]
        assert [parse_rtp(p)[0] for p in received] == list(range(5))
        deadline = time.monotonic() + 2
        while len(tapped) < 5 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert [parse_rtp(p)[0] for p in tapped] == list(range(5)), "the tap sees the same packets"

        def broken(data):
            raise RuntimeError("a listener must never stop the player's video")

        relay.on_packet = broken
        camera.sendto(packet(9), ("127.0.0.1", listen))
        assert parse_rtp(player.recv(2048))[0] == 9, "video still reaches the player"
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
