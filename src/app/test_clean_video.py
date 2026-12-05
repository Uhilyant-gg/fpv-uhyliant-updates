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
