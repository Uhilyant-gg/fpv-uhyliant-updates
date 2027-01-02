"""The thermal camera as its own stream in its own window (owner, 2026-12-16: «варіант 1»).

Before (Uhiles ≤ 2.1.30) the camera composed the thermal picture into the main video on its CPU (camera_pip): about
97 % CPU on E3822A, the thermal picture at 13–18 fps and the main video held at 30 fps. Now the camera's own hardware
encoder sends the thermal picture as a second H.265 stream (RTP type 99, its preset; on a weak link it gives way first,
owner decision A) on every way the video takes (LAN, IPv6, «Адреса станції», WireGuard). Nothing to set up:

- camera_pip asks for it (``?stream=1``, not kept on the camera) only from a station that can show it, so an older
  station keeps the composed picture; the camera falls back to composing by itself when its encoder cannot start.
- The camera sends it to the video's port + 1 from a socket of its own (never the video's port: an older station took
  it for video, 2026-12-16). The relay listens there too (rtp_relay.on_thermal, the camera's own address only) and
  hands each type-99 packet here; it goes on over this PC's loopback to the window's player as type 97 (push_video's
  SDP). «Адреса станції» opens that port on the router too (station_reach), IPv6 punches it (relay.punch).
- extra_windows shows it as one more camera, «Камера 2 · USB» (owner 2026-12-16): it opens by itself in flight, moves,
  resizes, goes full screen and swaps with the main video like any window; closing it makes the camera stop sending it
  (camera_pip: hold=1) until the pilot opens it again.
- The recording (dvr_runtime) gets it as its own file beside the main one: ``<main name>_thermal.mp4``, the camera's
  own H.265 put into MP4 as it came (no re-encoding, the camera's frame times), in step with the main file (FileTimes).

NOT verified with the station on the real drone yet (the firmware's stream was: E3822A 2026-12-16).
"""

from __future__ import annotations

import io
import queue
import socket
import threading
import time
from collections import deque
from itertools import islice
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

import crash_mp4
import flight_recorder
import frame_flush
import push_video as pv
from crash_mp4 import CLOCK, GAP_MAX_S
from camera_pip import PAUSE_LINK, never_paused, pause_text
from rtp_relay import SEQ_JUMP, Outages, parse_rtp
from video_fec import JUMP_BACK, FecReceiver

THERMAL_PT = 99  # rtp_relay.THERMAL_PT: the camera's thermal stream in the video's own stream
PLAYER_PT = 97  # what the window's SDP names (push_video: H.265)
THERMAL_ID = "uh-thermal"  # the window's stream id (extra_windows)
RATE_S = 4.0  # its rate shown is an average this long: a whole picture every 2 s made it jump (bench 2026-12-25)
LIVE_S = 2.0  # a packet within this long: the stream comes
TELL_S = 10.0  # the black box hears of a window that cannot open its stream this often at most
LOOK_MS = 1000
OVERTAKEN = 64  # packets of one stream overtake each other by less than this many numbers
DISK_WAIT_S = 10.0  # a second file the disk has not taken this long after its end is said to be broken
QUEUE_MAX = 2000  # packets waiting for the recording's disk (≈ 10 s of the thermal stream)
APART_S = 5.0  # the camera's clock this far from the station's: it was started again, or the link held the pictures
HELD_GAIN_S = 0.75  # pictures that come this much faster than they were taken: the link held them
HELD_LOOK_S = 1.5  # looked for this long; they wait in memory meanwhile
LAG_S = 10.0  # how long the least delay is looked for
ZERO_WAIT_S = 10.0  # the main file's first picture is waited for no longer
KEY_TYPES = (19, 20, 21)  # IDR_W_RADL, IDR_N_LP, CRA
VPS = 32


def for_player(packet: bytes) -> bytes:
    """The same RTP packet with the type the window's SDP names (the marker bit kept)."""
    return packet[:1] + bytes([(packet[1] & 0x80) | PLAYER_PT]) + packet[2:]


def recording_path(main: str | Path, label: str = "") -> Path:
    """The second stream's file beside the main recording: ``flight.mp4`` → ``flight_thermal.mp4``, or with the USB
    device's name (camera_pip.deviceName): ``flight — Тепловізор USB (InfiRay).mp4``."""
    main = Path(main)
    safe = "".join(c for c in str(label or "") if c not in '<>:"/\\|?*' and ord(c) >= 32).strip(" .")[:40]
    return main.with_name(f"{main.stem} — {safe}.mp4" if safe else main.stem + "_thermal.mp4")


class Depacketizer:
    """RTP H.265 (RFC 7798: single NAL units, aggregation packets, fragmentation units) → whole access units.

    feed() returns the finished ones as (RTP timestamp, [NAL units], key frame). A lost packet drops its access unit and
    everything up to the next key frame (a recording never holds a broken picture)."""

    def __init__(self):
        self._ts = None
        self._nals: list[bytes] = []
        self._fu: bytearray | None = None
        self._seq = None
        self._broken = False
        self._wait_key = True

    def feed(self, packet: bytes) -> list[tuple[int, list[bytes], bool]]:
        if len(packet) < 14 or packet[0] >> 6 != 2:
            return []
        cc = packet[0] & 0x0F
        head = 12 + 4 * cc
        if packet[0] & 0x10:  # an extension header
            if len(packet) < head + 4:
                return []
            head += 4 + 4 * int.from_bytes(packet[head + 2 : head + 4], "big")
        end = len(packet)
        if packet[0] & 0x20:  # padding
            end -= packet[-1]
        payload = packet[head:end]
        seq = int.from_bytes(packet[2:4], "big")
        ts = int.from_bytes(packet[4:8], "big")
        marker = bool(packet[1] & 0x80)
        out = []
        lost = self._seq is not None and seq != (self._seq + 1) & 0xFFFF
        self._seq = seq
        if lost:
            self._broken = True  # the unfinished access unit may have lost it…
            self._fu = None
        if self._ts is not None and ts != self._ts:
            out += self._finish()
        if lost:
            self._broken = True  # …and so may this one: both dropped
        self._ts = ts
        if len(payload) >= 3:
            self._take(payload)
        if marker:
            out += self._finish()
        return out

    def _take(self, payload: bytes):
        kind = (payload[0] >> 1) & 0x3F
        if kind == 48:  # aggregation: 2-byte sizes and the units
            at = 2
            while at + 2 <= len(payload):
                size = int.from_bytes(payload[at : at + 2], "big")
                at += 2
                if size and at + size <= len(payload):
                    self._nals.append(bytes(payload[at : at + size]))
                at += size
        elif kind == 49:  # a fragment
            fu = payload[2]
            if fu & 0x80:
                header = bytes([(payload[0] & 0x81) | ((fu & 0x3F) << 1), payload[1]])
                self._fu = bytearray(header + payload[3:])
            elif self._fu is not None:
                self._fu += payload[3:]
            if fu & 0x40 and self._fu is not None:
                self._nals.append(bytes(self._fu))
                self._fu = None
        else:
            self._nals.append(bytes(payload))

    def _finish(self):
        nals, broken, ts = self._nals, self._broken, self._ts
        self._nals, self._broken, self._fu = [], False, None
        if not nals:
            return []
        key = any(((n[0] >> 1) & 0x3F) in KEY_TYPES for n in nals)
        if broken:
            self._wait_key = True
            return []
        if self._wait_key and not key:
            return []
        self._wait_key = False
        return [(ts, nals, key)]


def annexb(nals) -> bytes:
    return b"".join(b"\x00\x00\x00\x01" + n for n in nals)


class FileTimes:
    """Where a picture stands in the second file, so that it runs in step with the main one, whichever camera was away.

    The main file's pictures stand where they came, counted from its first one. The second camera's own times are evener,
    so they are kept while its clock runs, but that clock is the camera's time since its start: after a restart it begins
    anew and the time away was lost (2.1.54-rc1: 126 s of 77 min). So its times are tied to the station's clock: again
    after a restart, and to the least delay seen, which also takes out the drift of the two clocks.

    A link that stood and then gives everything it held looks like a restart at its first picture: late by the whole stop.
    What comes after it tells them apart: held pictures come much faster than they were taken. They keep the camera's
    times; tied to the moment they came, all of them stood in one flash."""

    def __init__(self, zero: float):
        self._zero = zero
        self._stamp = None
        self._camera = 0  # its clock, unwrapped, in 90 kHz ticks
        self._shift = 0.0  # from it to the file's time
        self._least = None
        self._since = 0.0
        self._last = None
        self._held = False  # late by over APART_S because the link held them

    @staticmethod
    def _were_held(stamp, at, later, more):
        """Did the link hold the picture (True), or was the camera started again (False)? None: not known yet."""
        for came, taken in later:
            shown = (taken - stamp) & 0xFFFFFFFF
            if shown >= 0x80000000:
                return False  # its clock begins anew right after it
            if shown / 90000 - (came - at) >= HELD_GAIN_S:
                return True
            if came - at >= HELD_LOOK_S:
                return False
        return None if more else False

    def place(self, stamp: int, at: float, later=(), more=False) -> int | None:
        """``later``: (came at, stamp) of the pictures after this one that are here; ``more``: others may come. None: where
        it stands is not known before they do; ask again then."""
        came = (at - self._zero) * 90000.0
        step = 0 if self._stamp is None else (stamp - self._stamp) & 0xFFFFFFFF
        again = self._stamp is None or step >= 0x80000000  # the first one, or its clock went back
        step = 0 if again else step
        late = came - self._camera - step - self._shift
        apart = abs(late) > APART_S * 90000
        held = self._held and apart and not again
        if apart and late > 0 and not again and (not held or at - self._since >= LAG_S):
            held = self._were_held(stamp, at, later, more)
            if held is None:
                return None
            self._since = at
        if held or self._held:
            self._least = None  # the delay is looked for again once they have caught up
            self._since = self._since if held else at
        self._held = held
        self._stamp = stamp
        self._camera += step
        if held:
            pass  # the camera's own time
        elif again or apart:
            self._shift += late
            self._least, self._since = None, at
        elif late < 0:  # it cannot have come before it was taken
            self._shift += late
            self._least = 0.0
        else:
            self._least = late if self._least is None else min(self._least, late)
            if at - self._since >= LAG_S:
                self._shift += self._least
                self._least, self._since = None, at
        # The file begins with the main one: its first picture stands from there on, as the last one does over a gap.
        last = self._last or 0
        over = round(self._camera + self._shift) - last - round(GAP_MAX_S * 90000)
        if over > 0:  # the file cannot say it: a shorter gap, out of step but whole
            self._zero += over / 90000.0
            self._shift -= over
        pts = 0 if self._last is None else max(last + 1, round(self._camera + self._shift))
        self._last = pts
        return pts


class ThermalRecorder:
    """The thermal stream into its own MP4 file, on a thread of its own (the relay never waits for the disk)."""

    def __init__(self, path, av_module=None, zero=None):
        """``zero()``: when the main file's first picture came (None: not yet)."""
        self.path = Path(path)
        self._zero = zero
        self._av = av_module
        self._queue: queue.SimpleQueue = queue.SimpleQueue()  # QUEUE_MAX packets; the end always has room (stop)
        self.frames = 0
        self.dropped = 0
        self.error = ""
        self._thread = threading.Thread(target=self._work, name="thermal-recording", daemon=True)
        self._thread.start()

    def feed(self, packet: bytes, at: float):
        if self._queue.qsize() < QUEUE_MAX:
            self._queue.put((packet, at))
        else:
            self.dropped += 1

    @property
    def working(self) -> bool:
        return self._thread.is_alive()

    def stop(self, wait_s: float | None = None):
        """No more packets; the file is closed on the recorder's thread (wait_s: wait for it, e.g. at the app's end)."""
        self._queue.put(None)
        if wait_s:
            self._thread.join(wait_s)

    def _work(self):
        av = self._av
        if av is None:
            import av  # noqa: PLC0415 - PyAV only when a recording runs
        depack = Depacketizer()
        out = stream = disk = times = None
        held = deque()  # until the main file's zero is known, or where the first of them stands
        going = True
        try:
            while going:
                item = self._queue.get()
                going = item is not None
                if going:
                    packet, at = item
                    held.extend((at, *unit) for unit in depack.feed(packet))
                if not held:
                    continue
                if times is None:
                    zero = self._zero() if self._zero is not None and going else None
                    if zero is None:
                        if self._zero is not None and going and held[-1][0] - held[0][0] < ZERO_WAIT_S:
                            continue
                        zero = held[0][0]
                    times = FileTimes(zero)
                while held:
                    at, ts, nals, key = held[0]
                    if out is None:
                        if not key or not any(((n[0] >> 1) & 0x3F) == VPS for n in nals):
                            held.popleft()
                            continue  # the file starts at a full frame with its parameter sets
                        template = av.open(io.BytesIO(annexb(nals)), format="hevc")
                        try:
                            # A crash or a power cut keeps what was recorded, as in the main file (crash_mp4).
                            disk = crash_mp4.DiskFile(self.path)
                            out = crash_mp4.open_output(av, disk)
                            stream = out.add_stream_from_template(template.streams.video[0])
                            # Its own is 1/1200000: no picture could last over 30 min (31 bits), nor a gap (GAP_MAX_S).
                            stream.time_base = CLOCK
                        finally:
                            template.close()
                    pts = times.place(ts, at, ((came, taken) for came, taken, *_ in islice(held, 1, None)), going)
                    if pts is None:
                        break  # the next pictures tell
                    held.popleft()
                    frame = av.Packet(annexb(nals))
                    frame.stream = stream
                    frame.time_base = CLOCK
                    frame.pts = frame.dts = pts
                    frame.is_keyframe = key
                    out.mux(frame)
                    self.frames += 1
        except Exception as error:  # noqa: BLE001 - the thermal file never breaks the main recording
            self.error = str(error) or type(error).__name__
        finally:
            if out is not None:
                try:
                    out.close()
                except Exception:  # noqa: BLE001
                    pass
                settled = disk.finish(DISK_WAIT_S)
                self.error = self.error or disk.problem or ("" if settled else "the disk does not answer")


def _forget_sdp(url: str):
    """The window's old SDP file (its port is gone) is removed; nothing else is touched."""
    if not url:
        return
    try:
        path = Path(QUrl(url).toLocalFile())
        if path.name.startswith("push-") and path.suffix == ".sdp":
            path.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


class ThermalRuntime(QObject):
    """«cameraThermal»: the active camera's thermal stream, forwarded to its window's player and recorded."""

    changed = Signal()

    def __init__(
        self, devices, connections, sdp_folder, clock=time.monotonic, look_ms=LOOK_MS, recorder=ThermalRecorder
    ):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._folder = Path(sdp_folder) if sdp_folder else None
        self._clock = clock
        self._recorder_factory = recorder
        self.pip = None  # camera_pip.CameraPip: the USB camera, is its stream on
        self.windows = None  # extra_windows.ExtraWindowsRuntime: the window
        self._relay = None
        self._device = ""
        self._sock = None
        self._dest = None  # ("127.0.0.1", port) of the window's player
        # Each picture to the window's decoder at its last packet, not one picture later (frame_flush, 2026-12-17).
        self._flush = frame_flush.FrameFlush("h265", "second")
        self._url = ""
        self._told_at = None  # the black box's last note that the window could not open it
        self._hooked_at = None
        self._last_at = None
        self._packets = 0
        self._live = False
        self._bytes = 0  # since the last look: the station's own figures of what really arrives
        self._spans = deque()  # (bytes, seconds) of the last looks, RATE_S of them
        self._frames = 0
        self._counted_at = None
        self._kbps = 0
        self._fps = 0.0
        # Its own losses and unevenness (owner 2026-12-16: each stream's row and chart lines): RTP numbers and times.
        self._order = FecReceiver()  # its packets back in their order for the window and the file (_see)
        self._ordered_seq = None  # the newest packet's number
        self._ordered = {}  # the last JUMP_BACK of them: number and hash (_began_again)
        self._seq_last = None  # the newest sequence number seen (16 bits); None = counted afresh from the next one
        self._outages = Outages()  # the hole of an outage is not its loss
        self._ssrc = None  # the stream those numbers are of
        self._seq_expected = 0  # packets the numbers say were sent since the last look
        self._seq_got = 0  # packets that came since the last look
        self._sent = 0  # the packets its loss is of (packets_sent)
        self._jitter = 0.0  # RFC 3550 interarrival jitter, in 90 kHz ticks
        self._transit = None
        self._loss_pct = 0.0
        self._jitter_ms = 0.0
        self._breaks = 0  # times it stopped coming while it was asked for (the black box, «Обладнання»)
        self._rec = None
        self._rec_told = None  # the one whose error the pilot knows
        self._rec_closing = None  # the last one until its file is closed: it may break there too
        self._dvr = None
        self._timer = QTimer(self)
        self._timer.setInterval(look_ms)
        self._timer.timeout.connect(self._look)
        if look_ms > 0:
            self._timer.start()

    # --- what the others ask -------------------------------------------------------------------
    @Property(bool, notify=changed)
    def live(self):
        """Thermal packets come now."""
        return self._live

    @Property(bool, notify=changed)
    def available(self):
        """The camera sends the thermal picture as its own stream (its window may be shown)."""
        pip = self.pip
        return bool(pip is not None and pip.streamOn)

    @Property(str, notify=changed)
    def url(self):
        return self._url

    @Property(int, notify=changed)
    def kbps(self):
        """What arrives of it at this station now (kbit/s)."""
        return self._kbps if self._live else 0

    @Property(float, notify=changed)
    def fps(self):
        return self._fps if self._live else 0.0

    @Property(float, notify=changed)
    def lossPct(self):
        """Its packets lost on the way over the last second (%): the gaps in the RTP numbers."""
        return self._loss_pct if self._live else 0.0

    @property
    def packets_sent(self) -> int:
        """How many packets its loss of the last second is of (the camera's «Авто»: video_presets.link_loss)."""
        return self._sent if self._live else 0

    @Property(float, notify=changed)
    def jitterMs(self):
        """How unevenly its packets arrive (RFC 3550 jitter, ms)."""
        return self._jitter_ms if self._live else 0.0

    @Property(int, notify=changed)
    def breaks(self):
        return self._breaks

    def state(self) -> str:
        """For the black box: '' (not used), 'live', 'paused' (the camera holds it for the link), 'paused-camera' (for
        its own processor or heat: an MJPG-only USB camera), 'overheated' (the only stop of a firmware that slows it
        instead), 'lost'."""
        if not self.available:
            return ""
        pip = self.pip
        stream = pip._stream() if pip is not None and hasattr(pip, "_stream") else None
        if stream and stream.get("paused") and never_paused(getattr(pip, "_state", None)):
            return "overheated"
        if stream and stream.get("paused"):
            return "paused" if pause_text(getattr(pip, "_state", None) or {}) == PAUSE_LINK else "paused-camera"
        return "live" if self._live else "lost"

    def can_receive(self, camera) -> bool:
        """This station shows a thermal stream of this camera: its video comes through the relay."""
        try:
            relay = self._connections.relay_for(camera) if camera else None
            return relay is not None and getattr(relay, "side_port", 1) is not None
        except Exception:  # noqa: BLE001
            return False

    def port_step(self, camera) -> int:
        """The second stream's port past the video's, as the camera must send it (connections.second_stream_step)."""
        step = getattr(self._connections, "second_stream_step", None)
        try:
            return int(step(camera)) if step else 1
        except Exception:  # noqa: BLE001
            return 1

    def silent_for(self) -> float:
        """Seconds without a thermal packet (since the relay was hooked when none came yet)."""
        since = self._last_at if self._last_at is not None else self._hooked_at
        return 0.0 if since is None else max(0.0, self._clock() - since)

    # --- the relay --------------------------------------------------------------------------------
    @Slot()
    def _look(self):
        self._look_recorder()
        device = str(getattr(self._devices, "activeId", "") or "")
        relay = None
        if device:
            try:
                relay = self._connections.relay_for(device)
            except Exception:  # noqa: BLE001 - no relay = no thermal window
                relay = None
        if relay is not self._relay or device != self._device:
            old = self._relay
            if old is not None and getattr(old, "on_thermal", None) is not None:
                old.on_thermal = None
            self._relay, self._device = relay, device
            self._hooked_at = self._clock() if relay is not None else None
            self._last_at = None
            self._seq_last = None  # another way or another drone: the step between their numbers is no loss
            self._order, self._ordered_seq, self._ordered = FecReceiver(), None, {}
            if relay is not None:
                self._open_output(device)
                relay.on_thermal = self._see
        elif relay is not None and not self._url and self._folder is not None:
            self._open_output(device)  # no port or no file the last time: the window still waits for its address
        now = self._clock()
        live = self._last_at is not None and now - self._last_at < LIVE_S
        if self._counted_at is not None and now > self._counted_at:
            span = now - self._counted_at
            self._spans.append((self._bytes, span))
            while sum(s for _b, s in self._spans) - self._spans[0][1] >= RATE_S - 0.05:
                self._spans.popleft()
            total = sum(s for _b, s in self._spans)
            kbps, fps = round(sum(b for b, _s in self._spans) * 8 / 1000 / total), round(self._frames / span, 1)
        else:
            kbps, fps = 0, 0.0
        if not live:
            self._spans.clear()  # back after a break: counted anew
        self._bytes, self._frames, self._counted_at = 0, 0, now
        expected, got = self._seq_expected, self._seq_got
        self._seq_expected = self._seq_got = 0
        self._sent = expected
        loss = round(max(0.0, 100.0 * (expected - got) / expected), 1) if expected > 0 else 0.0
        jitter = round(self._jitter / 90.0, 1)
        if self._live and not live and self.available:
            self._breaks += 1
        if (live, kbps, fps, loss, jitter) != (self._live, self._kbps, self._fps, self._loss_pct, self._jitter_ms):
            self._live, self._kbps, self._fps, self._loss_pct, self._jitter_ms = live, kbps, fps, loss, jitter
            self.changed.emit()

    def renew(self) -> bool:
        """The window's player could not open it: when somebody else sits on its port, a new port and address (True: the
        window opens that by itself). With the port free it is the player's to open again, as it is."""
        if self._dest is None or self._relay is None or pv.pair_is_free(self._dest[1]):
            return False
        old = self._dest[1]
        self._open_output(self._device)
        flight_recorder.event(
            "camera2-port",
            f"порт вікна камери 2 ({old}) зайнятий іншою програмою: вікно перейшло на {self._dest and self._dest[1]}",
            old=old,
            new=self._dest[1] if self._dest else 0,
        )
        return bool(self._url)

    def player_error(self, message: str):
        """The window's player stopped or never opened, for the black box: every 10 s at most, and only while the camera's
        pictures come (bench 2.1.46: two flights with 25 pictures a second and an empty window, and no word why)."""
        now = self._clock()
        if not self._live or (self._told_at is not None and now - self._told_at < TELL_S):
            return
        self._told_at = now
        flight_recorder.event(
            "camera2-window",
            "камера 2 надсилає відео, а її вікно його не відкрило",
            error=str(message or "").split(": '", 1)[0][:160],  # without the file's path: it names the PC's user
            port=self._dest[1] if self._dest else 0,
            sender=self._sock.getsockname()[1] if self._sock is not None else 0,
            portFree=bool(self._dest and pv.pair_is_free(self._dest[1])),
        )

    def _open_output(self, device):
        if self._sock is None:
            # A port of its own BEFORE the window's is chosen. Left unbound, Windows gave it one at the first packet:
            # the one next to the window's, just found free and let go. FFmpeg could not take its pair («bind failed»,
            # told as «Invalid data found») and the window stayed empty for the whole flight (bench 2.1.46; the main
            # video had the same on 2026-12-11, rtp_relay._sender).
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._sock.bind(("127.0.0.1", 0))
        port = pv.free_loopback_port()
        if not port or self._folder is None:
            self._dest, self._url = None, ""
            return
        if self._dest is not None:
            frame_flush.register(self._dest[1], None)
        self._dest = ("127.0.0.1", port)
        self._flush = frame_flush.FrameFlush("h265", "second")
        frame_flush.register(port, self._flush)
        # The port is in the file's name: a new relay (the camera restarted, the way changed) gives the window a NEW
        # address, so its player opens the new port at once. With one name for every port the window's player kept
        # listening on the old one while the pictures went to the new one (bench 2.1.33: 1.5 min «немає сигналу»).
        try:
            url = pv.write_sdp(self._folder, f"{device}-thermal-{port}", port, "h265", PLAYER_PT).as_uri()
        except OSError:
            url = ""
        if url != self._url:
            old, self._url = self._url, url
            _forget_sdp(old)
            self.changed.emit()

    def _see(self, packet: bytes | None, now: float) -> float | None:
        """In the relay's thread: never waits. A packet that came before its turn is kept a moment for the ones it
        overtook (video_fec.FecReceiver, as the main video): the file drops everything up to the next key frame at a
        break of the numbers, and the window's decoder breaks its picture. Returns in how many seconds the relay calls
        again with None when nothing came (no packet is kept: None)."""
        came = self._clock()
        order = self._order
        if packet is None:
            ready = order.poll(now)
        else:
            self._last_at = came
            self._packets += 1
            self._bytes += len(packet) + 28  # with its IP/UDP header, as the link carries it
            if len(packet) > 1 and packet[1] & 0x80:
                self._frames += 1  # a picture's last packet
            self._count(packet, came)
            if len(packet) < 12:
                return None
            ready = []
            if self._began_again(packet):
                ready = order.poll(float("inf"))
                order = self._order = FecReceiver()
            ready += order.feed(packet, now)
        dest, sock, rec = self._dest, self._sock, self._rec
        for data, arrival in ready:
            if dest is not None and sock is not None:
                for piece in self._flush.out(for_player(data)):
                    try:
                        sock.sendto(piece, dest)
                    except OSError:
                        pass
            if rec is not None:
                rec.feed(data, came - max(0.0, now - arrival))
        deadline = order.next_deadline(now)
        return None if deadline is None else max(0.0, deadline - now)

    def _began_again(self, packet: bytes) -> bool:
        """The camera's program starts with the same SSRC and numbers each time: begun again within JUMP_BACK packets, its
        new ones look late and would all be dropped, and the old numbers would then go on without a break over a lost key
        frame. A doubled packet is the same to the last byte; another packet under a number that has come is a new stream,
        and so is one under a number that never came, farther back than packets overtake each other."""
        seq, mark = int.from_bytes(packet[2:4], "big"), hash(packet)
        newest, known = self._ordered_seq, self._ordered.get(seq % JUMP_BACK)
        back = 0 if newest is None else (newest - seq) & 0xFFFF
        late = newest is not None and back < JUMP_BACK
        if known is not None and known[0] == seq:
            again = late and known[1] != mark
        else:
            again = late and back > OVERTAKEN
        # From farther back, or far ahead, FecReceiver itself starts anew: the old stream's packets are forgotten too.
        if again or JUMP_BACK <= back <= 0x10000 - SEQ_JUMP:
            self._ordered.clear()
        if again or not late:
            self._ordered_seq = seq
        self._ordered[seq % JUMP_BACK] = (seq, mark)
        return again

    def _count(self, packet: bytes, at: float):
        """Its loss (the RTP numbers' gaps) and jitter (RFC 3550) from one packet, by the main video's rules
        (rtp_relay.RtpStats.feed): a late packet fills its own gap and moves nothing back. Another SSRC, a jump no real
        loss makes or a step far back (the camera's program starts with the same SSRC and numbers each time) is the
        camera's stream started again, not a loss."""
        header = parse_rtp(packet)
        if header is None:
            return
        seq, stamp, ssrc, _ = header
        back = self._outages.back_from(at)
        last = self._seq_last
        step = 0 if last is None else (seq - last) & 0xFFFF
        if last is None or ssrc != self._ssrc or SEQ_JUMP <= step <= 0x10000 - JUMP_BACK:
            self._seq_last, self._ssrc, self._transit = seq, ssrc, None
            self._seq_expected += 1
        elif step == 0:
            return  # a duplicate
        elif step < SEQ_JUMP:
            self._seq_last = seq
            self._seq_expected += 1 if back else step
        self._seq_got += 1
        transit = at * 90000.0 - stamp
        if self._transit is not None:
            d = abs(transit - self._transit)
            if d < 90000.0 * 10:  # a jump of the clock is not jitter
                self._jitter += (d - self._jitter) / 16.0
        self._transit = transit

    # --- the recording ------------------------------------------------------------------------------
    def attach_dvr(self, dvr):
        self._dvr = dvr
        dvr.recordingChanged.connect(self._dvr_changed)

    @Slot()
    def _dvr_changed(self):
        dvr = self._dvr
        wanted = dvr is not None and (getattr(dvr, "options", None) or {}).get("second", "1") == "1"
        path = dvr.current_path() if dvr is not None and dvr.recording and wanted else None
        if path and self._rec is None:
            label = str(getattr(self.pip, "deviceName", "") or "") if self.pip is not None else ""
            self._rec = self._recorder_factory(recording_path(path, label), zero=dvr.first_picture_at)
            self._rec_closing = None
        elif not path and self._rec is not None:
            rec, self._rec = self._rec, None
            self._rec_closing = None if rec is self._rec_told else rec
            rec.stop()

    def _look_recorder(self):
        """Camera 2's file broke (its disk is gone or full, a picture it cannot take): the pilot is told once."""
        rec = self._rec or self._rec_closing
        if rec is None or rec is self._rec_told:
            return
        over = not rec.working  # asked first: its error is there when it is through
        # The main record has just left this disk as it takes nothing: this file there ends too, and its own recorder
        # would say so only when the disk does.
        left = not rec.error and not over and getattr(self._dvr, "left_behind", lambda _: False)(rec.path)
        if rec.error or left:
            self._rec_told, self._rec_closing = rec, None
            flight_recorder.event(
                "record-second-failed",
                "запис камери 2 зламався, основний іде далі",
                error="disk"
                if left
                else str(rec.error).split(": '", 1)[0][:160],  # without the file's path: it names the PC's user
                frames=rec.frames,
            )
            self._dvr.second_failed()
        elif over and rec is self._rec_closing:
            self._rec_closing = None

    def shutdown(self):
        rec, self._rec = self._rec, None
        if rec is not None:
            rec.stop(wait_s=3.0)
