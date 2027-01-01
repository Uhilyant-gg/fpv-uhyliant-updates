import socket
import struct
import threading
import time

import pytest

import frame_flush as ff


def rtp(seq, ts, marker=False, pt=97, payload=b"\x02\x01\xaa"):
    return struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | pt, seq & 0xFFFF, ts & 0xFFFFFFFF, 0x1234) + payload


def fields(packet):
    seq, ts = struct.unpack_from("!HI", packet, 2)
    return seq, ts, bool(packet[1] & 0x80), packet[1] & 0x7F, packet[12:]


def test_a_delimiter_follows_each_frame_and_the_numbers_stay_unbroken():
    f = ff.FrameFlush()
    out = []
    for n, ts in enumerate((1000, 4000)):
        out += f.out(rtp(2 * n, ts))
        out += f.out(rtp(2 * n + 1, ts, marker=True))
    seqs = [fields(p)[0] for p in out]
    assert seqs == [0, 1, 2, 3, 4, 5]  # no gap the player would count as a loss
    aud = [fields(p) for p in out if fields(p)[4] == ff.AUD["h265"]]
    assert [(a[1], a[2], a[3]) for a in aud] == [(1001, False, 97), (4001, False, 97)]
    assert struct.unpack_from("!I", out[2], 8)[0] == 0x1234  # the same source


def test_ffmpeg_s_names_map_back_to_the_camera_s_real_times():
    f = ff.FrameFlush()
    for seq, ts in ((0, 1000), (1, 4003), (2, 7010)):
        f.out(rtp(seq, ts, marker=True))
    # FFmpeg calls a frame by the delimiter before it: the frame after 1000 is called 1001, really 4003
    assert f.real_ts(1001) == 4003
    assert f.real_ts(4004) == 7010
    assert f.real_ts(1000) == 1000  # the first frame: its own time
    assert f.sent_ts == 4004 and f.sent_real == 7010


def test_a_frame_whose_end_was_lost_starts_anew_without_a_delimiter():
    f = ff.FrameFlush()
    f.out(rtp(0, 1000))  # its last packet never came
    f.out(rtp(1, 4000, marker=True))
    assert f.added == 1
    assert f.real_ts(4000) == 4000  # FFmpeg calls it by its own time: no delimiter came before it


def test_a_frame_whose_end_was_lost_is_named_by_the_next_frame_s_first_packet():
    """That packet lets FFmpeg decode the unfinished frame: named later, a fast decoder numbered all frames too early."""
    f, base = ff.FrameFlush(), ff.TsBase()
    f.out(rtp(0, 1000, marker=True))
    assert base.called(f.sent_ts, 0.0) == 1000
    f.out(rtp(1, 4000))  # FFmpeg calls it 1001; its last packet never comes
    assert f.sent_ts == 1000  # not handed over yet
    f.out(rtp(3, 7000))
    assert (f.sent_ts, f.sent_real) == (1001, 4000)
    assert base.called(f.sent_ts, 1 / 90000) == 1001  # decoded at once
    f.out(rtp(4, 7000, marker=True))
    assert base.called(f.sent_ts, 6000 / 90000) == 7000 and base.base == 1000


def test_a_late_packet_of_an_older_frame_never_moves_the_name_back():
    f = ff.FrameFlush()
    f.out(rtp(0, 1000, marker=True))
    f.out(rtp(3, 7000, marker=True))
    named = f.sent_ts
    f.out(rtp(2, 4000, marker=True))  # late, finished: called by the delimiter before it
    assert ff.signed(f.sent_ts - named) >= 0
    named = f.sent_ts
    f.out(rtp(4, 10000))
    f.out(rtp(1, 4000))  # late, in the middle of the next frame
    f.out(rtp(5, 10000))
    assert ff.signed(f.sent_ts - named) >= 0
    f.out(rtp(9, 10000 - 5 * ff.HZ, marker=True))  # far back: the camera's stream began anew
    assert f.sent_real == (10000 - 5 * ff.HZ) & ff.TS_MASK


def test_without_it_the_packets_go_as_they_came(monkeypatch):
    monkeypatch.setattr(ff, "ENABLED", False)
    f = ff.FrameFlush()
    packet = rtp(5, 1000, marker=True)
    assert f.out(packet) == [packet]
    assert f.sent_ts == 1000


def test_the_players_find_their_stream_by_the_sdp_s_port(tmp_path):
    sdp = tmp_path / "x.sdp"
    sdp.write_text("v=0\nm=video 50123 RTP/AVP 97\n", encoding="ascii")
    assert ff.sdp_port(sdp) == 50123
    assert ff.sdp_port(tmp_path / "missing.sdp") == 0
    flush = ff.FrameFlush()
    ff.register(50123, flush)
    try:
        assert ff.for_port(50123) is flush
    finally:
        ff.register(50123, None)
    assert ff.for_port(50123) is None


def test_the_base_of_ffmpeg_s_times_is_found_from_the_last_frame_handed_over():
    base = ff.TsBase()
    first = 0xFFFFF000  # FFmpeg's first time, near the wrap
    # decoding lags one frame behind what was handed over: the guess is too late by that frame
    assert base.called((first + 6000) & 0xFFFFFFFF, 3000 / 90000) == (first + 6000) & 0xFFFFFFFF
    # the next frame is decoded at once: now exact, and it stays
    assert base.called((first + 9000) & 0xFFFFFFFF, 9000 / 90000) == (first + 9000) & 0xFFFFFFFF
    assert base.called((first + 15000) & 0xFFFFFFFF, 12000 / 90000) == (first + 12000) & 0xFFFFFFFF
    assert base.called(None, 1.0) is None


def test_ffmpeg_hands_out_each_frame_at_once_with_it(tmp_path):
    """The real decoder: without the delimiter a frame comes out only when the next one starts (one frame late)."""
    av = pytest.importorskip("av")
    from pathlib import Path

    import push_video as pv
    from low_latency_player import DEMUX_OPTIONS

    clip = Path(__file__).resolve().parents[2] / "tools" / "virtual_camera" / "flight.h265"
    if not clip.exists():
        pytest.skip("no clip")
    import sys

    sys.path.insert(0, str(clip.parents[1]))
    from virtual_camera import video as vc

    aus = vc.access_units(vc.nal_units(clip.read_bytes()), "h265")[:40]

    def run(flush_on, folder):
        port = pv.free_loopback_port()
        sdp = pv.write_sdp(folder, f"t{int(flush_on)}", port, "h265", 97)
        flush = ff.FrameFlush()
        sent = {}

        def send():
            time.sleep(1.0)  # the player listens first: FFmpeg's first time is then 1000
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            seq, ts, t0 = 0, 1000, time.monotonic()
            for i, au in enumerate(aus):
                while time.monotonic() < t0 + i / 25:
                    time.sleep(0.001)
                pieces = [p for nal in au for p in vc.payload_pieces(nal, "h265")]
                for k, piece in enumerate(pieces):
                    packet = vc.rtp_packet(piece, seq, ts, k == len(pieces) - 1, 97, 1234)
                    seq += 1
                    for out in flush.out(packet) if flush_on else [packet]:
                        s.sendto(out, ("127.0.0.1", port))
                sent[ts] = time.monotonic()
                ts += 3600 + (i * 37) % 200 - 100
            s.close()

        threading.Thread(target=send, daemon=True).start()
        container = av.open(str(sdp), format="sdp", options=dict(DEMUX_OPTIONS), timeout=5)
        late = []
        try:
            for packet in container.demux(container.streams.video[0]):
                for frame in packet.decode():
                    called = (1000 + frame.pts) & 0xFFFFFFFF
                    real = flush.real_ts(called) if flush_on else called
                    if real in sent:
                        late.append(time.monotonic() - sent[real])
                if len(late) >= 8:
                    break
        except av.error.ExitError:  # the clip ended
            pass
        finally:
            container.close()
        assert len(late) >= 8
        late.sort()
        return late[len(late) // 2]

    assert run(False, tmp_path) > 0.030
    assert run(True, tmp_path) < 0.020
