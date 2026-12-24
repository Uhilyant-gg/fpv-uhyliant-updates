"""How long this PC takes to turn the video into a picture (owner, 2026-12-04, option 1 after R2 idea 1).

Once per station version, in the background and only while nothing flies, the station sends a short test
recording (3 s of real flight, 1280×720 H.265 like the camera, a white square every half second) to its own
player over the same path the camera's video takes (RTP over UDP on this PC, an SDP file, each frame's end marked by
frame_flush as the relay does, the player's own pacing) and times each square: from its last packet leaving to its
frame handed to the screen. The median is this PC's share of the video delay, without the monitor (no program can see
the monitor's own delay; «Виміряти» can).

The recording is built by tools/build_decode_probe.py and shipped as probe/decode-probe.h265.
"""

from __future__ import annotations

import socket
import statistics
import struct
import threading
import time
from pathlib import Path

import frame_flush
from json_store import read_json_dict, write_json_atomic

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

CLIP = Path(__file__).with_name("probe") / "decode-probe.h265"
FPS = 30
PAYLOAD = 97  # H.265, as the camera's pushed video
MTU = 1400
START_DELAY_MS = 20000  # after the start, not to slow it down
GIVE_UP_S = 12
# How it measures; a result of an older way is not used (1: no frame-end mark, ≈1 frame (33 ms) more than in flight).
METHOD = 2
# Every time here is time.perf_counter: time.monotonic steps by 15.6 ms on Windows (Python 3.11), so the squares'
# delays came out in whole steps (47 ms measured as 63).
FLASH_LEVEL = 225.0  # the white square; the recording itself is darkened below it


# --- the recording into RTP packets (RFC 7798) ------------------------------------------------------------
def nal_units(data: bytes) -> list[bytes]:
    """The NAL units of an Annex B stream (without the start codes)."""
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
        while end > s and data[end - 1] == 0:  # the zero of a 4-byte start code
            end -= 1
        if end > s:
            out.append(data[s:end])
    return out


def access_units(nals: list[bytes]) -> list[list[bytes]]:
    """Group NAL units into frames: a new frame starts at its first slice (or at the headers before it)."""
    frames: list[list[bytes]] = []
    current: list[bytes] = []
    has_slice = False
    for nal in nals:
        kind = (nal[0] >> 1) & 0x3F
        first_slice = kind < 32 and len(nal) > 2 and nal[2] & 0x80
        if has_slice and (first_slice or kind in (32, 33, 34, 35, 39)):
            frames.append(current)
            current, has_slice = [], False
        current.append(nal)
        if kind < 32:
            has_slice = True
    if current:
        frames.append(current)
    return frames


def packets(frame: list[bytes], seq: int, timestamp: int, ssrc: int = 0x55480001) -> list[bytes]:
    """One frame's RTP packets; the last one carries the marker."""
    payloads = []
    for nal in frame:
        if len(nal) <= MTU:
            payloads.append(nal)
            continue
        kind = (nal[0] >> 1) & 0x3F
        head = bytes([(nal[0] & 0x81) | (49 << 1), nal[1]])
        body = nal[2:]
        for off in range(0, len(body), MTU):
            fu = kind | (0x80 if off == 0 else 0) | (0x40 if off + MTU >= len(body) else 0)
            payloads.append(head + bytes([fu]) + body[off : off + MTU])
    out = []
    for i, p in enumerate(payloads):
        marker = 0x80 if i == len(payloads) - 1 else 0
        out.append(struct.pack("!BBHII", 0x80, marker | PAYLOAD, (seq + i) & 0xFFFF, timestamp, ssrc) + p)
    return out


def flash_frames(count: int) -> set[int]:
    """The frames with the white square (built every 15th from the 7th)."""
    return {n for n in range(count) if n % 15 == 7}


def pc_share(pairs: list[float]) -> int | None:
    """The median of the timed squares, the first one left out (the player is still starting)."""
    good = sorted(pairs[1:]) if len(pairs) > 2 else []
    return round(statistics.median(good)) if good else None


class DecodeProbe(QObject):
    """resultMs: this PC's share (decode and hand-over, no monitor); 0 until measured."""

    changed = Signal()
    _sent = Signal(int, float)

    def __init__(self, store: Path, version: str, busy=lambda: False, player_factory=None, clip=CLIP):
        super().__init__()
        self._store = Path(store)
        self._version = version
        self._busy = busy  # True while a camera's video plays: measure another time
        self._factory = player_factory or _qt_player
        self._clip = Path(clip)
        self._result = 0
        self._running = False
        self._sent_at: dict[int, float] = {}
        self._pairs: list[float] = []
        self._waiting: list[int] = []
        self._player = None
        self._load()
        self._sent.connect(self._on_sent)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.maybeRun)

    def _load(self):
        try:
            data = read_json_dict(self._store)
            if data.get("version") == self._version and data.get("method") == METHOD and int(data.get("ms", 0)) > 0:
                self._result = int(data["ms"])
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    @Property(int, notify=changed)
    def resultMs(self):
        return self._result

    @Property(bool, notify=changed)
    def running(self):
        return self._running

    def start(self, delay_ms=START_DELAY_MS):
        if not self._result and self._clip.is_file():
            self._timer.start(delay_ms)

    @Slot()
    def maybeRun(self):
        if self._result or self._running or not self._clip.is_file():
            return
        if self._busy():
            self._timer.start(60000)  # a camera plays now: try again in a minute
            return
        self._run()

    def _run(self):
        frames = access_units(nal_units(self._clip.read_bytes()))
        flashes = flash_frames(len(frames))
        self._expected = len(flashes)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        port = _free_port()
        self._running = True
        self._pairs, self._sent_at, self._waiting = [], {}, []
        self.changed.emit()
        flush = frame_flush.FrameFlush("h265", "main")  # as rtp_relay marks the camera's frames for the player
        frame_flush.register(port, flush)
        self._port = port
        self._player = self._factory(port, self._store.parent, self._frame)
        stop = threading.Event()
        self._stop = stop

        def send():
            time.sleep(1.0)  # the player opens its port
            seq, start = 0, time.perf_counter()
            for n, frame in enumerate(frames):
                due = start + n / FPS
                wait = due - time.perf_counter()
                if wait > 0:
                    time.sleep(wait)
                if stop.is_set():
                    break
                for p in packets(frame, seq, n * (90000 // FPS)):
                    for q in flush.out(p):
                        sock.sendto(q, ("127.0.0.1", port))
                    seq += 1
                if n in flashes:
                    self._sent.emit(n, time.perf_counter())
            sock.close()

        threading.Thread(target=send, name="decode-probe", daemon=True).start()
        QTimer.singleShot(GIVE_UP_S * 1000, self._finish)

    def _on_sent(self, n, at):
        self._waiting.append(n)
        self._sent_at[n] = at

    def _frame(self, level: float | None, now: float | None = None, number: int | None = None):
        """Called for every decoded frame with its middle brightness (and its number when the player knows
        it: a decoder that starts at the first key frame skips the earlier squares, so the order alone
        would pair a square with an earlier one, a whole second off)."""
        if not self._running or level is None or level < FLASH_LEVEL or not self._waiting:
            return
        now = time.perf_counter() if now is None else now
        # The numbering starts at the first packet the decoder took, so it may be a frame or two off: the
        # nearest square (they are 15 frames apart) is this one.
        near = [m for m in self._waiting if number is not None and abs(m - number) <= 3]
        if near:
            match = min(near, key=lambda m: abs(m - number))
            self._waiting = [m for m in self._waiting if m > match]
            self._pairs.append((now - self._sent_at[match]) * 1000.0)
            if len(self._pairs) >= getattr(self, "_expected", 0):
                self._finish()
            return
        if number is not None:
            return  # a square whose sending is not known yet: not measured
        n = self._waiting.pop(0)
        self._waiting = [m for m in self._waiting if m > n]
        self._pairs.append((now - self._sent_at[n]) * 1000.0)
        if len(self._pairs) >= getattr(self, "_expected", 0):
            self._finish()

    @Slot()
    def _finish(self):
        if not self._running:
            return
        self._running = False
        if getattr(self, "_stop", None):
            self._stop.set()
        if self._player is not None:
            try:
                self._player.close()
            except Exception:
                pass
            self._player = None
        if getattr(self, "_port", 0):
            frame_flush.register(self._port, None)
            self._port = 0
        ms = pc_share(self._pairs)
        if ms:
            self._result = ms
            try:
                write_json_atomic(self._store, {"version": self._version, "ms": ms, "method": METHOD})
            except OSError:
                pass
        self.changed.emit()


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _QtPlayer:
    """The station's own flight-video player (low_latency_player), its frames to a sink, not shown."""

    def __init__(self, port, folder, on_frame):
        from low_latency_player import LowLatencyPlayer
        from PySide6.QtMultimedia import QVideoSink
        from push_video import sdp_text
        from video_delay import brightness

        folder.mkdir(parents=True, exist_ok=True)
        self._sdp = folder / "decode-probe.sdp"
        self._sdp.write_text(sdp_text(port, "h265", PAYLOAD), encoding="ascii")
        self._sink = QVideoSink()
        self._player = LowLatencyPlayer()
        self._player.videoSink = self._sink

        def seen(frame):
            now = time.perf_counter()  # before reading the picture: that is our own work, not the PC's share
            start = frame.startTime()  # µs from the stream's first frame: which frame this is
            number = round(start * FPS / 1_000_000) if start is not None and start >= 0 else None
            on_frame(brightness(frame.toImage()), now, number)

        self._sink.videoFrameChanged.connect(seen)
        self._player.source = QUrl.fromLocalFile(str(self._sdp))
        self._player.play()

    def close(self):
        self._player.stop()
        try:
            self._sdp.unlink()
        except OSError:
            pass


def _qt_player(port, folder, on_frame):
    return _QtPlayer(port, folder, on_frame)
