"""The test recording as RTP packets, like majestic sends them (H.265 RFC 7798 / H.264 RFC 6184).

The recording is an Annex B file (start codes); by default the camera's own clip flight.h265 (1280×720, 30 fps,
H.265 at about 2 Mbit/s; build_clip.py). It loops for ever; the timestamps keep growing across the loops.
Never the station's decode-probe clip: that one has a white square every 15th frame for timing (owner, 2026-12-05:
it flashed in the middle of the simulator's picture).
"""

from __future__ import annotations

import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CLIP = Path(__file__).with_name("flight.h265")
MTU_PAYLOAD = 1400
CLOCK = 90000


def nal_units(data: bytes) -> list[bytes]:
    """Annex B → NAL units without their start codes."""
    out, i, n = [], 0, len(data)
    starts = []
    while True:
        j = data.find(b"\x00\x00\x01", i)
        if j < 0:
            break
        starts.append(j + 3)
        i = j + 3
    for k, s in enumerate(starts):
        end = starts[k + 1] - 3 if k + 1 < len(starts) else n
        nal = data[s:end]
        while nal.endswith(b"\x00") and k + 1 < len(starts):
            nal = nal[:-1]  # the zero of the next 4-byte start code
        if nal:
            out.append(nal)
    return out


def nal_type(nal: bytes, codec: str) -> int:
    return (nal[0] >> 1) & 0x3F if codec == "h265" else nal[0] & 0x1F


def is_first_slice(nal: bytes, codec: str) -> bool:
    t = nal_type(nal, codec)
    if codec == "h265":
        return t <= 31 and len(nal) > 2 and bool(nal[2] & 0x80)
    return t in (1, 5) and len(nal) > 1 and bool(nal[1] & 0x80)  # first_mb_in_slice == 0 (ue(v) "1")


def is_header(nal: bytes, codec: str) -> bool:
    t = nal_type(nal, codec)
    return t in (32, 33, 34, 35, 39) if codec == "h265" else t in (6, 7, 8, 9)


def is_key(frame: list[bytes], codec: str) -> bool:
    if codec == "h265":
        return any(16 <= nal_type(n, codec) <= 21 for n in frame)
    return any(nal_type(n, codec) == 5 for n in frame)


def access_units(nals: list[bytes], codec: str) -> list[list[bytes]]:
    """NAL units grouped into frames: a new frame starts at its first slice or at the headers before it."""
    frames: list[list[bytes]] = []
    current: list[bytes] = []
    has_slice = False
    for nal in nals:
        if current and has_slice and (is_header(nal, codec) or is_first_slice(nal, codec)):
            frames.append(current)
            current, has_slice = [], False
        current.append(nal)
        if not is_header(nal, codec):
            has_slice = True
    if current:
        frames.append(current)
    return frames


def guess_codec(path: Path) -> str:
    return "h264" if path.suffix.lower() in (".h264", ".264", ".avc") else "h265"


def payload_pieces(nal: bytes, codec: str, mtu=MTU_PAYLOAD) -> list[bytes]:
    """One NAL unit as RTP payloads: whole, or as fragmentation units."""
    if len(nal) <= mtu:
        return [nal]
    out = []
    if codec == "h265":
        t = nal_type(nal, codec)
        head = bytes([(nal[0] & 0x81) | (49 << 1), nal[1]])
        body, first = nal[2:], True
        while body:
            piece, body = body[: mtu - 3], body[mtu - 3 :]
            fu = (0x80 if first else 0) | (0x40 if not body else 0) | t
            out.append(head + bytes([fu]) + piece)
            first = False
    else:
        indicator = (nal[0] & 0xE0) | 28
        t = nal[0] & 0x1F
        body, first = nal[1:], True
        while body:
            piece, body = body[: mtu - 2], body[mtu - 2 :]
            fu = (0x80 if first else 0) | (0x40 if not body else 0) | t
            out.append(bytes([indicator, fu]) + piece)
            first = False
    return out


def rtp_packet(payload: bytes, seq: int, timestamp: int, marker: bool, pt: int, ssrc: int) -> bytes:
    return (
        struct.pack("!BBHII", 0x80, (0x80 if marker else 0) | pt, seq & 0xFFFF, timestamp & 0xFFFFFFFF, ssrc) + payload
    )


class Clip:
    """The recording split into frames once."""

    def __init__(self, path: Path = DEFAULT_CLIP, codec: str = "", fps: int = 30):
        self.path = Path(path)
        self.codec = codec or guess_codec(self.path)
        self.fps = fps
        self.frames = access_units(nal_units(self.path.read_bytes()), self.codec)
        if not self.frames:
            raise ValueError(f"no video in {self.path}")
        self.payload_type = 97 if self.codec == "h265" else 96
        sizes = sum(len(n) for f in self.frames for n in f)
        self.kbps = round(sizes * 8 * fps / len(self.frames) / 1000)

    def sdp(self, host: str) -> str:
        name = "H265" if self.codec == "h265" else "H264"
        lines = [
            "v=0",
            f"o=- 0 0 IN IP4 {host}",
            "s=Majestic RTSP (virtual camera)",
            f"c=IN IP4 {host}",
            "t=0 0",
            f"m=video 0 RTP/AVP {self.payload_type}",
            f"a=rtpmap:{self.payload_type} {name}/{CLOCK}",
            "a=control:trackID=0",
            f"a=framerate:{self.fps}",
        ]
        if self.codec == "h264":
            lines.append(f"a=fmtp:{self.payload_type} packetization-mode=1")
        return "\r\n".join(lines) + "\r\n"
