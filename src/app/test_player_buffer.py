"""No packet is lost inside this PC while the station pauses (owner's PC, 2026-12-09).

The picture smeared with 0 % loss on the bar: the relay forwards the camera's video to FFmpeg over loopback UDP, and
FFmpeg's own receive buffer (384 KB) overflowed while the station was held for 1-2.4 s (the flight recorder's
guiLagMs/decodeMaxMs). Windows dropped the packets, nobody counted them, the decoder lost its reference.

Here a real H.265 RTP stream goes to the player's own SDP opening (the player's options) while reading stops for
2.4 s at ≈2 Mbit/s; FFmpeg's «Could not find ref» after the start means packets were lost on the way.
"""

import logging
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

av = pytest.importorskip("av")
# Windows' own loopback buffers (the station runs only there; Linux caps a socket's buffer at net.core.rmem_max).
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows socket buffers")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.virtual_camera import video as vcam  # noqa: E402

import low_latency_player as llp  # noqa: E402
import push_video as pv  # noqa: E402

FRAMES = 180
STALL_AT_S, STALL_S = 2.5, 2.4


class Errors(logging.Handler):
    def __init__(self):
        super().__init__()
        self.refs = []

    def emit(self, record):
        message = record.getMessage()
        if "Could not find ref" in message:
            self.refs.append(message)


def packets():
    clip = vcam.Clip(ROOT / "tools" / "virtual_camera" / "flight.h265")
    out, seq = [], 0
    for n in range(FRAMES):
        nals = clip.frames[n % len(clip.frames)]
        pieces = [p for nal in nals for p in vcam.payload_pieces(nal, clip.codec)]
        frame = []
        for i, piece in enumerate(pieces):
            frame.append(vcam.rtp_packet(piece, seq & 0xFFFF, n * 3000, i == len(pieces) - 1, 97, 0x55))
            seq += 1
        out.append(frame)
    return out


def missing_refs_after_a_pause(options) -> int:
    """How often the decoder missed a reference after the stream had started (lost on the way, not the join)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    sdp = Path(tempfile.mkdtemp()) / "push.sdp"
    sdp.write_text(pv.sdp_text(port, "h265"), encoding="ascii")
    frames = packets()
    kbps = sum(len(p) for f in frames for p in f) * 8 / (FRAMES / 30) / 1000
    assert kbps > 1500, "the pause must hold more than FFmpeg's own 384 KB"
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send():
        time.sleep(0.5)
        for frame in frames:
            for p in frame:
                out.sendto(p, ("127.0.0.1", port))
            time.sleep(1 / 30)

    errors = Errors()
    log = logging.getLogger("libav")
    log.addHandler(errors)
    av.logging.set_level(av.logging.ERROR)
    try:
        container = av.open(str(sdp), format="sdp", options=dict(options), timeout=(5, 3))
        sender = threading.Thread(target=send, daemon=True)
        sender.start()
        started, paused, settled = time.monotonic(), False, None
        for packet in container.demux(video=0):
            now = time.monotonic() - started
            if not paused and now > STALL_AT_S:
                settled = len(errors.refs)  # the join's own misses are done by now
                time.sleep(STALL_S)  # the station is held: nothing is read
                paused = True
            try:
                packet.decode()
            except av.error.FFmpegError:
                pass
            if not sender.is_alive() and packet.size == 0:
                break
            if now > FRAMES / 30 + 1.5:
                break
        container.close()
    finally:
        log.removeHandler(errors)
        av.logging.set_level(None)
        out.close()
    assert paused and settled is not None
    return len(errors.refs) - settled


def test_ffmpegs_own_buffer_loses_packets_while_the_station_pauses():
    options = dict(llp.DEMUX_OPTIONS)
    options.pop("buffer_size")
    assert missing_refs_after_a_pause(options) > 0, "the owner's smear: lost inside this PC, 0 % on the bar"


def test_the_players_buffer_holds_the_video_through_a_pause():
    assert int(llp.DEMUX_OPTIONS["buffer_size"]) >= 16 * 1024 * 1024
    assert missing_refs_after_a_pause(llp.DEMUX_OPTIONS) == 0
