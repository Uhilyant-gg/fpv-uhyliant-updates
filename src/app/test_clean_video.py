"""No broken frame ever reaches the screen (owner, 2026-12-05, «А + Г»).

The station's decode-probe clip as the camera sends it (RTP, H.265), random loss on the way, then the station's
own receiving path (video_fec.FecReceiver → rtp_relay.FrameGate) and a real H.265 decoder. Every decoded frame
must be one of the clip's clean frames (bit for bit): a frame drawn from missing pieces never is.
"""

import hashlib
import random
import sys
from pathlib import Path

import pytest

av = pytest.importorskip("av")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.virtual_camera import video as vcam  # noqa: E402

import rtp_relay  # noqa: E402
import video_fec as vf  # noqa: E402

CLIP = Path(__file__).with_name("probe") / "decode-probe.h265"


def digest(frame) -> str:
    """The luma plane bit for bit (no numpy needed)."""
    plane = frame.planes[0]
    return hashlib.sha1(bytes(plane)[: plane.line_size * frame.height]).hexdigest()


@pytest.fixture(scope="module")
def clean():
    with av.open(str(CLIP)) as container:
        return {digest(f) for f in container.decode(video=0)}


def depacketize(packets) -> bytes:
    out = bytearray()
    for data in packets:
        payload = data[12 + 4 * (data[0] & 0x0F) :]
        if (payload[0] >> 1) & 0x3F == 49:  # fragmentation unit
            if payload[2] & 0x80:
                out += bytes([0, 0, 0, 1, (payload[0] & 0x81) | ((payload[2] & 0x3F) << 1), payload[1]])
            out += payload[3:]
        else:
            out += bytes([0, 0, 0, 1]) + payload
    return bytes(out)


def receive(loss_pct, spares_pct, seconds=4, seed=3, gate=True, reorder=False):
    """What the decoder gets: the clip through a lossy link and the station's receiving path."""
    clip = vcam.Clip(CLIP)
    rng = random.Random(seed)
    fec, frames = vf.FecReceiver(), rtp_relay.FrameGate()
    passed, seq, t = [], 0, 0.0

    def take(packet, now):
        if not gate:
            passed.append(packet)
            return
        got, _ = frames.feed(packet, now, now)
        passed.extend(p for p, _ in got)

    for n in range(seconds * clip.fps):
        nals = clip.frames[n % len(clip.frames)]
        pieces = [p for nal in nals for p in vcam.payload_pieces(nal, clip.codec)]
        packets = []
        for i, piece in enumerate(pieces):
            packets.append(vcam.rtp_packet(piece, seq, n * 3000, i == len(pieces) - 1, 97, 0x55))
            seq = (seq + 1) & 0xFFFF
        sends = [(t + i * 0.0002, "data", p) for i, p in enumerate(packets)]
        if reorder and n:  # the frame's last packet overtakes the others (seen on the virtual camera)
            sends[-1] = (t - 0.0001, "data", packets[-1])
            sends.sort(key=lambda s: s[0])
        for g in range(0, len(packets), vf.MAX_K):
            group = packets[g : g + vf.MAX_K]
            for spare in vf.encode(group, vf.spares_for(len(group), spares_pct)):
                sends.append((t + len(packets) * 0.0002 + 0.001, "spare", spare))
        for at, kind, data in sends:
            while (deadline := fec.next_deadline(at)) is not None and deadline <= at:
                for packet, _ in fec.poll(deadline):
                    take(packet, deadline)
            if rng.random() * 100 < loss_pct:
                continue
            for packet, _ in fec.feed(data, at) if kind == "data" else fec.spare(data, at):
                take(packet, at)
        t += 1 / clip.fps
    return passed


def decode(packets, clean):
    context = av.CodecContext.create("hevc", "r")
    shown = broken = 0
    for chunk in context.parse(depacketize(packets)):
        try:
            frames = context.decode(chunk)
        except av.error.FFmpegError:
            frames = []
        for frame in frames:
            shown += 1
            broken += digest(frame) not in clean
    return shown, broken


def test_reordered_packets_are_put_back_and_every_frame_is_clean(clean):
    shown, broken = decode(receive(0, 0, reorder=True), clean)
    assert broken == 0 and shown >= 4 * 30 - 1


def test_without_the_gate_losses_spoil_frames_the_way_the_owner_saw(clean):
    shown, broken = decode(receive(1.5, 0, gate=False), clean)
    assert broken > 10, "the test must be able to see broken frames"


@pytest.mark.parametrize("loss, spares", [(1.5, 0), (1.5, 12), (5, 25)])
def test_no_broken_frame_is_ever_shown(clean, loss, spares):
    shown, broken = decode(receive(loss, spares), clean)
    assert broken == 0, f"{broken} broken frames of {shown}"
    if spares:
        assert shown > 0.6 * 4 * 30, "the spares mend most losses: the picture mostly moves"


# --- intra refresh (owner, 2026-12-07): no periodic full frames, the camera heals losses with its wave ---------
WAVE = 12  # x265 sweeps its intra column across the picture in keyint frames


@pytest.fixture(scope="module")
def refresh_clip(tmp_path_factory):
    """A clip like our firmware's: one full frame at the start, then intra refresh only (x265 through PyAV)."""
    np = pytest.importorskip("numpy")
    if "libx265" not in av.codecs_available:
        pytest.skip("this FFmpeg has no libx265")
    from fractions import Fraction

    context = av.CodecContext.create("libx265", "w")
    context.width, context.height, context.pix_fmt = 320, 192, "yuv420p"
    context.time_base, context.framerate = Fraction(1, 30), Fraction(30)
    context.options = {
        "x265-params": f"keyint={WAVE}:min-keyint={WAVE}:intra-refresh=1:open-gop=0:bframes=0:rc-lookahead=0:"
        "scenecut=0:repeat-headers=1:log-level=error:frame-threads=1",
        "preset": "superfast",
        "tune": "zerolatency",
        "b": "500k",
    }
    yy, xx = np.mgrid[0:192, 0:320]
    data = b""
    for n in range(90):
        luma = ((xx + 2 * n) * 3 + yy) % 256
        picture = np.stack([luma, luma, luma], -1).astype(np.uint8)
        frame = av.VideoFrame.from_ndarray(picture, format="rgb24").reformat(format="yuv420p")
        frame.pts = n
        data += b"".join(bytes(p) for p in context.encode(frame))
    data += b"".join(bytes(p) for p in context.encode(None))
    path = tmp_path_factory.mktemp("refresh") / "refresh.h265"
    path.write_bytes(data)
    return path


def receive_frames(path, loss_pct, refresh, seed=5, lost_frames=()):
    """(frames as the decoder gets them: [(ts, packets)], frames that lost a packet, the gate)."""
    clip = vcam.Clip(path)
    rng = random.Random(seed)
    gate = rtp_relay.FrameGate()
    gate.refresh_frames = refresh
    frames, damaged, seq = {}, set(), 0
    for n, nals in enumerate(clip.frames):
        pieces = [p for nal in nals for p in vcam.payload_pieces(nal, clip.codec)]
        for i, piece in enumerate(pieces):
            packet = vcam.rtp_packet(piece, seq, n * 3000, i == len(pieces) - 1, 97, 0x55)
            seq = (seq + 1) & 0xFFFF
            if n in lost_frames or (n > 2 and rng.random() * 100 < loss_pct):
                damaged.add(n * 3000)
                continue
            got, _ = gate.feed(packet, n / 30, n / 30)
            for p, _ in got:
                frames.setdefault(rtp_relay.parse_rtp(p)[1], []).append(p)
    return list(frames.items()), damaged, gate


def decode_frames(frames, heal):
    """The timestamps of the pictures the decoder hands out (FFmpeg's flag as the player sets it)."""
    context = av.CodecContext.create("hevc", "r")
    if heal:
        import low_latency_player

        context.flags |= low_latency_player.OUTPUT_CORRUPT
    out = []
    for ts, packets in frames:
        try:
            out += [ts] * len(context.decode(av.Packet(depacketize(packets))))
        except av.error.FFmpegError:
            pass
    return out


def test_with_intra_refresh_the_decoder_keeps_going_and_no_broken_frame_is_shown(refresh_clip):
    frames, damaged, gate = receive_frames(refresh_clip, 3, refresh=WAVE, lost_frames={30})
    assert damaged, "the test must lose packets"
    decoded = decode_frames(frames, heal=True)
    assert len(decoded) >= 75, "every frame reaches the decoder and comes out (the wave heals them on the camera)"
    shown = [ts for ts in decoded if not gate.hides(ts)]
    assert not damaged & set(shown), "a frame that lost a packet is never on the screen"
    assert len(shown) > 10, "between losses the picture moves again without any full frame"


def test_without_the_flag_ffmpeg_freezes_until_a_full_frame_that_never_comes(refresh_clip):
    frames, _, _ = receive_frames(refresh_clip, 0, refresh=WAVE, lost_frames={20})
    assert not [
        ts for ts in decode_frames(frames, heal=False) if ts > 20 * 3000
    ], "FFmpeg's default: nothing after a lost frame until a full frame (why the player sets OUTPUT_CORRUPT)"
    assert len([ts for ts in decode_frames(frames, heal=True) if ts > 20 * 3000]) == 90 - 21
