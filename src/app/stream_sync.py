"""The main video and camera 2 shown in step (owner 2026-12-17: «мета, щоб вони працювали одночасно»).

Both pictures carry the time the camera took them, on the camera's own clock:
- camera 2 (the USB device's stream, camera_thermal): its RTP time IS that moment (Uhiles uh_thermal: capture µs ×
  0.09, 90 kHz);
- the main video: Waybeam's RTP time only counts frames, so its «sidecar» (UDP 5602 on the camera, RTP_SIDECAR_PROTOCOL)
  says for each frame's RTP time when the sensor took it (capture_us, the same CLOCK_MONOTONIC).

Each player tells this side when it will show a frame (its pacing moment) and the frame's camera time. Their
difference per stream is that stream's delay plus the same unknown clock offset, so the two differences compare
directly: only the faster stream waits, by the difference (never both: bench 2.1.36, each counted the other's wait
in and the two waits crept up together, the main video's from 42 to 53 ms). Flight safety first: the main video
waits at most MAX_WAIT_MAIN_S (the pilot's picture is never made later for camera 2: a camera 2 further behind stays
that much later), and not at all for a camera 2 that is far behind (more than MAX_WAIT_S), stalled (no frame for
STALE_S) or not shown at all; camera 2 waits for the main video up to MAX_WAIT_S. Without the sidecar (a way the
camera's port 5602 cannot be reached: NAT, a relay) nothing waits. The wait moves
by at most STEP_S a frame while the two are matched, so the picture never jumps; when there is nothing to wait for
any more it ends at once.

The sidecar's clock exchange also gives each stream's whole delay from the camera's capture to this screen («від
кадру до екрана»), which the black box keeps (``video-sync``).
"""

from __future__ import annotations

import collections
import socket
import statistics
import struct
import threading
import time

import thread_start
from frame_pacing import CLOCK

TS_MASK = 0xFFFFFFFF
HZ = 90_000
MAX_WAIT_S = 0.060  # the most camera 2 waits for the main video (owner 2026-12-17: «≤60 ms»)
MAX_WAIT_MAIN_S = (
    0.015  # the most the main (flight) video waits for camera 2 (bench 2.1.36: 53 ms made the pilot later)
)
STALE_S = 0.25  # no camera 2 frame this long: it is not waited for
STEP_S = 0.002  # the wait moves by at most this much a frame
WINDOW = 30  # frames whose delays are looked at (about a second)
SIDECAR_PORT = 5602
SIDECAR_MAGIC = 0x52545053
SUBSCRIBE_S = 2.0  # the camera forgets a subscriber after 5 s
SIDECAR_STALE_S = 3.0
KEEP = 256
NOTE_S = 10.0  # the black box's note while both play


def _signed(d: int) -> int:
    d &= TS_MASK
    return d - 0x100000000 if d >= 0x80000000 else d


class Sidecar:
    """Waybeam's frame times (its RTP time → the capture moment, µs) and the camera's clock against this PC's."""

    def __init__(self, clock=CLOCK, port=SIDECAR_PORT, sock_factory=None):
        self._clock = clock
        self._port = port
        self._sock_factory = sock_factory or (lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self._host = ""
        self._sock = None
        self._thread = None
        self._lock = threading.Lock()
        self._frames: collections.OrderedDict = collections.OrderedDict()  # rtp ts -> capture µs
        self._heard = None
        self._asked = 0.0
        self.offset_s = None  # the camera's clock minus this PC's (s), from the last clock exchange
        self.camera_s = None  # the camera's clock (s) at that exchange
        self.rtt_ms = None

    def watch(self, host: str):
        """The camera's address (the main video's sender); "" stops."""
        host = str(host or "")
        if host.startswith("::ffff:"):
            host = host[7:]
        if ":" in host:
            host = ""  # an IPv6 way is punched for the video's ports only
        if host == self._host:
            return
        self._host = host
        with self._lock:
            self._frames.clear()
            self.offset_s = None
        if host and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="video-sidecar", daemon=True)
            thread_start.start(self._thread)

    def capture_us(self, rtp_ts: int):
        with self._lock:
            return self._frames.get(rtp_ts & TS_MASK)

    @property
    def live(self) -> bool:
        heard = self._heard
        return heard is not None and self._clock() - heard < SIDECAR_STALE_S

    def _ask(self, sock):
        host = self._host
        if not host:
            return
        now = self._clock()
        self._asked = now
        try:
            sock.sendto(struct.pack(">IBBxx", SIDECAR_MAGIC, 1, 1), (host, self._port))
            sock.sendto(struct.pack(">IBBxxQ", SIDECAR_MAGIC, 1, 3, int(now * 1e6)), (host, self._port))
        except OSError:
            pass

    def take(self, data: bytes, now: float):
        """One datagram from the camera's sidecar."""
        if len(data) < 32 or struct.unpack_from(">I", data)[0] != SIDECAR_MAGIC:
            return
        kind = data[5]
        if kind == 4:  # the clock exchange: t1 (ours), t2/t3 (the camera's)
            t1, t2, t3 = struct.unpack_from(">QQQ", data, 8)
            rtt = now - t1 / 1e6 - (t3 - t2) / 1e6
            if 0 <= rtt < 0.5:
                with self._lock:
                    self.offset_s = (t2 + t3) / 2e6 - (t1 / 1e6 + now) / 2
                    self.camera_s = t2 / 1e6
                    self.rtt_ms = round(rtt * 1000, 1)
            return
        if kind != 2 or len(data) < 52:
            return
        rtp_ts = struct.unpack_from(">I", data, 12)[0]
        capture = struct.unpack_from(">Q", data, 36)[0]
        if not capture:
            return
        self._heard = now
        with self._lock:
            self._frames[rtp_ts] = capture
            while len(self._frames) > KEEP:
                self._frames.popitem(last=False)

    def _run(self):
        try:
            sock = self._sock_factory()
            sock.settimeout(0.5)
        except OSError:
            self._thread = None
            return
        self._sock = sock
        try:
            while self._host:
                if self._clock() - self._asked >= SUBSCRIBE_S:
                    self._ask(sock)
                try:
                    data, _ = sock.recvfrom(2048)
                except (TimeoutError, socket.timeout):
                    continue
                except OSError:
                    time.sleep(0.5)
                    continue
                self.take(data, self._clock())
        finally:
            sock.close()
            self._sock = None
            self._thread = None


class StreamSync:
    """When each stream's frame is shown: the faster one waits for the other, within the bounds above."""

    def __init__(self, sidecar: Sidecar | None = None, clock=CLOCK, note=None):
        self.sidecar = sidecar if sidecar is not None else Sidecar(clock)
        self._clock = clock
        self._lock = threading.Lock()
        self._anchor = None  # (camera RTP time, its seconds): one unwrapped scale for both streams
        self._lags = {"main": collections.deque(maxlen=WINDOW), "second": collections.deque(maxlen=WINDOW)}
        self._last = {"main": None, "second": None}  # when each last noted a frame (this PC's clock)
        self._wait = {"main": 0.0, "second": 0.0}
        self._note = note
        self._noted_at = None
        self.enabled = True
        self.camera_host = ""  # the main video's sender (rtp_relay): the sidecar is asked only while camera 2 plays

    def _seconds(self, ts: int) -> float:
        if self._anchor is None or abs(_signed(ts - self._anchor[0])) > HZ * 3600:
            self._anchor = (ts, 0.0)
        return self._anchor[1] + _signed(ts - self._anchor[0]) / HZ

    def camera_ts(self, role: str, real_ts: int):
        """The frame's capture moment on the camera's clock, as a 90-kHz RTP time; None when not known."""
        if role == "second":
            return real_ts & TS_MASK
        capture = self.sidecar.capture_us(real_ts)
        return None if capture is None else (capture * 9 // 100) & TS_MASK

    def delay(self, role: str, real_ts, due: float) -> float:
        """How much longer this frame (its real RTP time; the moment its pacing would show it) waits, in seconds."""
        now = self._clock()
        if role == "second":
            self.sidecar.watch(self.camera_host)
        else:
            seen = self._last["second"]
            if seen is None or now - seen > SIDECAR_STALE_S:
                self.sidecar.watch("")  # camera 2 is not shown: nothing to ask the camera
        with self._lock:
            self._last[role] = now
            other = "second" if role == "main" else "main"
            cam = self.camera_ts(role, real_ts) if real_ts is not None else None
            if cam is not None:
                # A frame whose moment has passed is shown now, not then.
                self._lags[role].append(max(due, now) - self._seconds(cam))
            want = 0.0
            mine, theirs = self._lags[role], self._lags[other]
            seen = self._last[other]
            if (
                self.enabled
                and cam is not None
                and len(mine) >= 5
                and len(theirs) >= 5
                and seen is not None
                and now - seen < STALE_S
            ):
                # Their own delays only, never the other's wait: only the faster one waits.
                behind = statistics.median(theirs) - statistics.median(mine)
                if 0.0 < behind <= MAX_WAIT_S:
                    want = min(behind, MAX_WAIT_MAIN_S) if role == "main" else behind
            if want > 0.0:
                wait = self._wait[role]
                self._wait[role] = max(0.0, wait + max(-STEP_S, min(STEP_S, want - wait)))
            else:
                # Nothing to wait for (the other is stalled, closed, far behind, or this one is the slower): at once.
                self._wait[role] = 0.0
            result = self._wait[role]
        if role == "main":
            self._maybe_note(now)
        return result

    def lags_ms(self) -> dict:
        """Each stream's delay from the camera's capture to this screen (ms; None when not known), the waits and
        the difference left."""
        with self._lock:
            offset, camera_s = self.sidecar.offset_s, self.sidecar.camera_s
            anchor = None
            if offset is not None and camera_s is not None and self._anchor is not None:
                anchor = _unwrapped(self._anchor[0], camera_s)
            out = {}
            for role, lags in self._lags.items():
                if not lags or anchor is None:
                    out[role] = None
                    continue
                # a lag = shown moment (this PC) − capture moment on the anchor's scale; the capture moment on this PC's
                # clock = the camera's − offset
                out[role] = round((statistics.median(lags) + self._wait[role] - anchor + offset) * 1000, 1)
            out["waitMain"] = round(self._wait["main"] * 1000, 1)
            out["waitSecond"] = round(self._wait["second"] * 1000, 1)
            if self._lags["main"] and self._lags["second"]:
                out["apart"] = round(
                    (
                        statistics.median(self._lags["second"])
                        + self._wait["second"]
                        - statistics.median(self._lags["main"])
                        - self._wait["main"]
                    )
                    * 1000,
                    1,
                )
            else:
                out["apart"] = None
            return out

    def _maybe_note(self, now):
        if self._note is None:
            return
        seen = self._last["second"]
        if seen is None or now - seen > STALE_S:
            return
        if self._noted_at is not None and now - self._noted_at < NOTE_S:
            return
        self._noted_at = now
        try:
            self._note(self.lags_ms())
        except Exception:  # noqa: BLE001 - the black box never breaks the video
            pass


def _unwrapped(ts: int, near_s: float) -> float:
    """The camera's clock (s) of a 90-kHz RTP time, which wraps every 13.25 h: the one nearest ``near_s``."""
    span = (TS_MASK + 1) / HZ
    seconds = (ts & TS_MASK) / HZ
    return seconds + round((near_s - seconds) / span) * span


def _black_box(lags: dict):
    import flight_recorder

    def show(v):
        return "?" if v is None else f"{v:.0f}"

    flight_recorder.event(
        "video-sync",
        f"від кадру до екрана: основне {show(lags.get('main'))} мс, камера 2 {show(lags.get('second'))} мс; "
        f"різниця {show(lags.get('apart'))} мс, чекає основне {show(lags.get('waitMain'))} мс",
        **{k: v for k, v in lags.items() if v is not None},
    )


SYNC = StreamSync(note=_black_box)
