"""Each frame goes to the screen the moment its last packet reached the player (owner 2026-12-17: «щоб вони працювали
одночасно», camera 2 lagged behind the main video).

FFmpeg's H.264/H.265 parser hands a frame to the decoder only when the NEXT frame begins: one frame of delay on every
stream. Measured on this PC with the station's own options (2026-12-17): 35.7 ms at 30 fps, 42.4 ms at 25 fps (camera 2
lost 7 ms more than the main video). An access unit delimiter right after a frame's last packet tells the parser the
frame is complete: 2.4–2.7 ms. So the station adds one to the loopback copy it hands its player (never on the network).

FFmpeg then calls the NEXT frame by the delimiter's RTP time (the frame starts in its packet), so the delimiter
carries the finished frame's time + 1 tick and this side keeps which real frame each such time stands for
(``real_ts``): the screen's pacing, the hidden frames of the intra-refresh wave (rtp_relay.DisplayHold) and the two
streams' sync (stream_sync) all use the camera's real time of the frame. Sequence numbers move on by one for each
added packet, so the player sees no loss.

The players find their stream's FrameFlush by the loopback port of their SDP (``register``/``for_port``).
"""

from __future__ import annotations

import collections
import re
import struct
import threading
from pathlib import Path

TS_MASK = 0xFFFFFFFF
# The delimiter NAL: H.265 type 35 (pic_type 2 = any) and H.264 type 9 (primary_pic_type 7 = any), stop bit set.
AUD = {"h265": bytes((35 << 1, 1, 0x50)), "h264": bytes((0x09, 0xF0))}
KEEP = 256  # frames whose real time is kept (≈ 8 s at 30 fps)
ENABLED = True  # off: the packets go as they came (a bench's «before»)

_ports: dict[int, "FrameFlush"] = {}
_lock = threading.Lock()


def register(port: int, flush: "FrameFlush | None"):
    with _lock:
        if flush is None:
            _ports.pop(int(port), None)
        else:
            _ports[int(port)] = flush


def for_port(port) -> "FrameFlush | None":
    with _lock:
        return _ports.get(int(port)) if port else None


def sdp_port(target) -> int:
    """The loopback port an SDP file names (``m=video <port>``), 0 when it cannot be read."""
    try:
        found = re.search(r"^m=video (\d+)", Path(target).read_text(encoding="ascii", errors="ignore"), re.M)
    except (OSError, TypeError, ValueError):
        return 0
    return int(found.group(1)) if found else 0


HZ = 90_000


def signed(d: int) -> int:
    """A 32-bit RTP time difference as a signed number."""
    d &= TS_MASK
    return d - 0x100000000 if d >= 0x80000000 else d


_ts_after = signed


class FrameFlush:
    """The packets for the player: each frame followed by a delimiter; FFmpeg's frame times mapped back to real ones."""

    def __init__(self, codec: str = "h265", role: str = "main", keep: int = KEEP):
        self.codec = codec if codec in AUD else "h265"
        self.role = role  # "main" or "second" (stream_sync)
        self._aud = AUD[self.codec]
        self._keep = keep
        self._shift = 0  # packets added so far: the sequence numbers the player sees move on by this
        self._frame_ts = None  # the real time of the frame being passed on (None between frames)
        self._called = None  # what FFmpeg will call the frame being passed on
        self._next_name = None  # the last delimiter's time: what FFmpeg calls the frame after it
        self._real: collections.OrderedDict = collections.OrderedDict()
        self.sent_ts = None  # FFmpeg's time of the last frame handed over whole (rtp_relay.DisplayHold)
        self.sent_real = None  # its real time
        self.added = 0

    def out(self, packet: bytes) -> list[bytes]:
        """One RTP packet for the player: the packets to send in its place (it, and a delimiter after a frame)."""
        if len(packet) < 12 or packet[0] >> 6 != 2:
            return [packet]
        if not ENABLED:
            if packet[1] & 0x80:
                self.sent_ts = self.sent_real = struct.unpack_from("!I", packet, 4)[0]
            return [packet]
        seq, ts = struct.unpack_from("!HI", packet, 2)
        if self._frame_ts is not None and ts != self._frame_ts:
            # The last frame's end was lost: this is a new frame, no delimiter came before it. This packet lets FFmpeg
            # decode the unfinished one, so it is named now, before the packet goes out: with only the frame before it
            # named, a decoder faster than this thread numbered every later frame one too early (TsBase, DisplayHold).
            self._handed_over(self._called, self._frame_ts)
            self._frame_ts = None
            self._next_name = None
        if self._frame_ts is None:
            self._frame_ts = ts
            self._called = ts if self._next_name is None else self._next_name
            self._note(self._called, ts)
        if self._shift:
            packet = packet[:2] + struct.pack("!H", (seq + self._shift) & 0xFFFF) + packet[4:]
        if not packet[1] & 0x80:
            return [packet]
        # The frame's last packet: the player may decode it now.
        self._handed_over(self._called, ts)
        self._frame_ts = None
        self._shift += 1
        self.added += 1
        name = (ts + 1) & TS_MASK
        self._next_name = name
        aud = bytes((0x80, packet[1] & 0x7F)) + struct.pack("!HI", (seq + self._shift) & 0xFFFF, name) + packet[8:12]
        return [packet, aud + self._aud]

    def _handed_over(self, called: int, real: int):
        """FFmpeg may have this frame now. A late packet of an older frame never moves the name back (it would be the
        same mistake: older than the frame being decoded); a jump of over a second back is a new stream."""
        if self.sent_ts is None or not -HZ <= signed(called - self.sent_ts) < 0:
            self.sent_ts, self.sent_real = called, real

    def _note(self, called: int, real: int):
        self._real[called] = real
        self._real.move_to_end(called)
        while len(self._real) > self._keep:
            self._real.popitem(last=False)

    def real_ts(self, called: int) -> int:
        """The camera's real RTP time of the frame FFmpeg calls ``called`` (itself when not known)."""
        return self._real.get(called & TS_MASK, called & TS_MASK)


class TsBase:
    """FFmpeg numbers a frame by its RTP time minus the first one it got. The stream's side knows the time of the last
    frame it handed over whole, never older than the frame being decoded: their difference is an upper bound of FFmpeg's
    first time and its smallest value over a few frames is the exact one (rtp_relay.DisplayHold, 2026-12-07)."""

    def __init__(self, clock_hz: int = 90_000):
        self.base = None
        self._hz = clock_hz

    def reset(self):
        self.base = None

    def called(self, sent, seconds):
        """FFmpeg's own RTP time (32 bits) of a decoded frame ``seconds`` into the stream; None when not known."""
        if seconds is None or sent is None:
            return None
        pts = round(seconds * self._hz)
        guess = (sent - pts) & TS_MASK
        if self.base is None:
            self.base = guess
        else:
            ahead = signed(guess - self.base)
            if ahead < 0 or ahead > self._hz:  # closer to the truth, or a new stream (start again)
                self.base = guess
        return (self.base + pts) & TS_MASK
