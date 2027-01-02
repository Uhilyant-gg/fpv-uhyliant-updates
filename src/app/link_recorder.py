"""Records what the real link does to the video and the controls, for tools/link_trace.py and the «Авто» bench.

A tool for a test day, OFF unless the station is started with ``UH_LINK_RECORD=1``. It writes ``link.jsonl.gz`` into the
flight's own black box folder, from «Почати політ» to «Вийти». Nothing here changes the video or the controls.

With today's camera nothing has to change in its agent for the video: Waybeam's «sidecar» (UDP 5602, stream_sync uses it
too) tells for each frame, on the camera's own clock, when its sending began and ended, its first packet's number and how many
packets it has, and answers clock exchanges. Those exchanges, sent as often as the control frames (PROBE_S), are also the only
way to see how late a command gets there: the agent's own ``ageMs`` counts from the ARRIVAL of the last command, so
commands that all stand 500 ms in a queue look fresh to it.

The threads: the relay's and the control thread only put a small tuple into a deque (packet, control: no lock, no disk, never
wait, never raise); the writer turns them into lines a little at a time; the prober has a socket of its own.

The file: gzip'ed JSON lines, the first says what every kind of line is (FIELDS). Never in it: addresses, coordinates, keys,
names. Limits: LIMIT_BYTES and LIMIT_S, and nothing is recorded with less than FREE_BYTES of the disk left."""

from __future__ import annotations

import collections
import gzip
import ipaddress
import json
import logging
import os
import shutil
import socket
import struct
import threading
import time
from pathlib import Path

import thread_start

log = logging.getLogger("link_recorder")

FORMAT = "uh-link"
VERSION = 1
FILE = "link.jsonl.gz"
ENV = "UH_LINK_RECORD"
LIMIT_BYTES = 200 * 1024 * 1024
LIMIT_S = 2 * 3600
FREE_BYTES = 2 * 1024 * 1024 * 1024
QUEUE_MAX = 60_000  # ≈ 30 s of packets if the disk stalls; past that they are counted, not kept
WRITE_S = 0.25
SLICE = 100  # packets turned into a line at once, then the other threads get Python (the relay never waits long)
FLUSH_S = 2.0
PROBE_S = 0.02  # as often as the control frames (camera_agent.SEND_MS)
QUIET_PROBE_S = 1.0  # no answer at all for QUIET_AFTER_S: asked this seldom
QUIET_AFTER_S = 5.0
CLOSE_S = 0.5  # the screen (and the sticks with it) waits for the disk no longer than this at the flight's end
LOST_S = 5.0  # an answer later than this counts as lost
UNNAMED_S = 2.5  # the encoder answers, the agent names nobody: this long and the camera is no longer ours to ask
SIDECAR_PORT = 5602
SIDECAR_MAGIC = 0x52545053

FIELDS = {
    "t": "every time is in µs of this PC's clock since the recording began, unless the camera's clock is named",
    "v": "the main video's packets as they arrived: t the first one, dt µs to the one before, n RTP number of the first, "
    "dn steps of the number (more than 1 = lost before it), b UDP payload bytes, ts RTP time of the first, dts its steps",
    "w": "camera 2's packets, the same (its RTP time is the moment of capture on the camera's clock x 0.09)",
    "new": "on a «v» line: the camera's encoder began a new stream here, its numbers and times start from another place",
    "a": "the sound's packets, the same",
    "s": "spare packets: t, dt, b, n the first number of the group each one protects",
    "h": "the beginnings of whole pictures and the parameter sets (H.265), rows [arrival, 0 the main video 1 camera 2, RTP "
    "number, NAL types in the packet, the parameter sets in it as hex]; never a byte of a picture",
    "f": "frames as the camera's encoder tells them, rows [arrival, RTP time, first number, packets, sending began, "
    "sending ended, captured, encoded bytes, type 0 P 1 I 2 IDR, packets its socket refused so far]; the three moments on the "
    "camera's clock",
    "p": "clock exchanges, rows [sent, camera got it, camera answered, answer came]; the middle two on the camera's clock; "
    "null = no answer",
    "c": "control frames sent (the first copy; a second goes 5 ms later): t of the first, dt, n number, dn",
    "q": "the agent's status: asked, came, control frames it took so far, ageMs since the last one ARRIVED there, frames "
    "sent so far, state, kbit/s asked by «Авто» or the preset, kbit/s given to the encoder, fps, why «Авто» chose it (a "
    "number), spares %",
    "x": "once a second: how the link is connected, ping, the dish's own figures (names as in flight_recorder.FIELDS)",
    "end": "why the recording ended and how many packets were not kept",
}
# What a once-a-second line may carry: numbers and fixed words only, never a name, an address or a position.
SLOW = (
    "link",
    "path",
    "pingMs",
    "agentRttMs",
    "ctrlLossPct",
    "lossPct",
    "kbps",
    "camKbps",
    "fecLost",
    "fecRebuilt",
    "relayCopies",
    "frozenMs",
    "camCpu",
    "camTempC",
    "cpuPct",
    "pcCpuPct",
    "dishMs",
    "dishDropPct",
    "dishUpMbps",
    "dishDownMbps",
    "dishBlocked",
    "dishObstructedPct",
    "dishState",
    "dishSnrOk",
    "dishUptimeS",
    "gDishMs",
    "gDishDropPct",
    "gDishState",
)
_RTP = struct.Struct("!BBHI")
WHOLE = range(16, 22)  # H.265 NAL types: pictures that need no other
SETS = range(32, 35)
TOLD = frozenset((*WHOLE, *SETS, 48))  # 48: several units in one packet
SET_BYTES = 512  # a parameter set is some tens of bytes; a longer one is not written


def wanted(env=None) -> bool:
    return (os.environ if env is None else env).get(ENV) == "1"


class LinkRecorder:
    def __init__(
        self,
        folder,
        clock=time.perf_counter,
        wall=time.time,
        sock_factory=None,
        threaded=True,
        limit_bytes=LIMIT_BYTES,
        limit_s=LIMIT_S,
        free=lambda folder: shutil.disk_usage(folder).free,
    ):
        self.path = Path(folder) / FILE
        self._clock = clock
        self._limit_bytes, self._limit_s = limit_bytes, limit_s
        self._free = free
        self._in = collections.deque()
        self.dropped = 0
        self.ended = ""  # why it ended by itself
        self.lines = 0
        self._start = clock()
        self._last: dict = {}
        self._stream = None  # the video's stream id (never written: only that it changed)
        self._new = False
        self._flushed = self._start
        self._free_at = self._start
        self._stop = threading.Event()
        self._relay = None
        if free(Path(folder)) < FREE_BYTES:
            raise OSError("not enough free disk")
        self._file = gzip.open(self.path, "wt", encoding="ascii", compresslevel=5)
        # The wall clock: Starlink changes its route at fixed seconds of a minute.
        self._line({"format": FORMAT, "version": VERSION, "startedWall": round(wall(), 3), "fields": FIELDS})
        self._prober = Prober(self, clock, sock_factory)
        self._threads = []
        if threaded:
            for work, name in ((self._run, "link-recorder"), (self._prober.run, "link-prober")):
                thread = threading.Thread(target=work, args=(self._stop,), name=name, daemon=True)
                try:
                    thread.start()
                except thread_start.NO_THREAD:  # no memory: no recording, and nothing of it left running
                    self.close()
                    raise
                self._threads.append(thread)

    # --- called by others: a tuple into the deque, nothing more ------------------------------------------------------
    def put(self, item):
        if self.ended or len(self._in) >= QUEUE_MAX:
            self.dropped += 1
        else:
            self._in.append(item)

    def packet(self, data, now, codec=""):
        """A packet from the camera, as the relay read it (its thread). ``codec``: the main video's, said by the relay
        with every packet, so a relay that takes over in flight never speaks for the one before."""
        self.put((0, now, len(data), data[:12]))
        # Camera 2 (type 99) is always H.265. The second byte of every H.265 unit here is 1 and the first one even: an
        # H.264 slice (0x41, 0x61) never passes for a set, even if the camera changed its codec and nobody knows yet.
        video = data[1] & 0x7F if len(data) > 14 and data[0] == 0x80 else 98
        if (video == 99 or (video != 98 and codec == "h265")) and _h265(data[12:14]):
            kind = data[12] >> 1 & 0x3F
            if kind == 49 and data[14] & 0x80:  # the first piece of a picture sent in several
                kind = data[14] & 0x3F
            if kind in TOLD:
                self.put((6, now, data[:15] if kind in WHOLE else data[: 13 + SET_BYTES] if kind in SETS else data))

    def control(self, seq):
        """A control frame just sent (the control thread)."""
        self.put((1, self._clock(), seq))

    def status(self, asked, sent, status):
        """The agent's answer (the screen's thread, so «came» may be late when the screen stands)."""
        self.put((2, asked, self._clock(), sent, status))

    def answers(self) -> int:
        """How many answers of the camera's encoder came so far."""
        return self._prober.answers

    def slow(self, values):
        self.put((3, self._clock(), {k: values[k] for k in SLOW if values.get(k) is not None}))

    def follow(self, relay, host):
        """The flown camera's relay and where its controls go (once a second; None, '' = none)."""
        if relay is not self._relay:
            if self._relay is not None:
                self._relay.tape = None
            self._relay = relay
            if relay is not None:
                relay.tape = self.packet
        self._prober.host = host if host and ":" not in host else ""  # Waybeam's port is IPv4 only

    # --- the writer ---------------------------------------------------------------------------------------------------
    def _us(self, at) -> int:
        return round((at - self._start) * 1e6)

    def _line(self, value):
        self._file.write(json.dumps(value, separators=(",", ":")) + "\n")
        self.lines += 1

    def _run(self, stop):
        while not self.ended and not stop.wait(WRITE_S):
            try:
                self.write(nap=0.001)
            except Exception as error:  # noqa: BLE001 - a full disk ends the recording, never the flight
                self.ended = self.ended or type(error).__name__
        for thread in self._threads:
            if thread is not threading.current_thread():
                thread.join(1.0)  # the prober hands over what nobody answered as it stops: a break at the very end
        self._finish(nap=0.001)

    def _finish(self, nap=0.0):
        """The last lines and the end of the file: by the writer, so a disk that stands holds only it."""
        try:
            if not self.ended:
                self.write(nap)
            self.dropped += len(self._in)  # it ended by itself: what still stood in the queue is said, not hidden
            self._in.clear()
            self._line({"k": "end", "why": self.ended or "closed", "dropped": self.dropped})
            self._file.close()
        except Exception as error:  # noqa: BLE001 - the disk is gone: what was flushed can still be read
            self.ended = self.ended or type(error).__name__

    def write(self, nap=0.0):
        """Everything put so far into the file, SLICE items at a time."""
        for _ in range(len(self._in) // SLICE + 1):
            items = [self._in.popleft() for _ in range(min(SLICE, len(self._in)))]
            packets: dict = {}
            controls, frames, probes, heads = [], [], [], []
            for item in items:
                kind = item[0]
                if kind == 0:
                    self._sort(item, packets)
                elif kind == 1:
                    controls.append((self._us(item[1]), item[2]))
                elif kind == 2:
                    self._status(item)
                elif kind == 3:
                    self._line({"k": "x", "t": self._us(item[1]), **item[2]})
                elif kind == 4:
                    frames.append([self._us(item[1]), *item[2]])
                elif kind == 6:
                    if row := _head(item[2]):
                        heads.append([self._us(item[1]), *row])
                else:
                    probes.append([self._us(item[1]), *item[2], None if item[3] is None else self._us(item[3])])
            for name, rows in packets.items():
                self._packets(name, rows)
            if controls:
                self._line({"k": "c", "t": controls[0][0], "n": controls[0][1], **_steps(controls, ("dt", "dn"))})
            if heads:
                self._line({"k": "h", "rows": heads})
            if frames:
                self._line({"k": "f", "rows": frames})
            if probes:
                self._line({"k": "p", "rows": probes})
            if nap:
                time.sleep(nap)
        self._bounds()

    def _sort(self, item, packets):
        _, now, size, head = item
        if len(head) < 12:
            return
        if head[:2] == b"UF":
            packets.setdefault("s", []).append((now, size, int.from_bytes(head[4:6], "big"), 0))
            return
        first, marker, seq, ts = _RTP.unpack_from(head)
        if first >> 6 == 2:
            name = {98: "a", 99: "w"}.get(marker & 0x7F, "v")
            if name == "v" and head[8:12] != self._stream:
                if self._stream is not None:
                    if rows := packets.pop("v", None):
                        self._packets("v", rows)
                    self._new = True
                self._stream = head[8:12]
            packets.setdefault(name, []).append((now, size, seq, ts))

    def _packets(self, name, rows):
        first = rows[0]
        line = {"k": name, "t": self._us(first[0]), "n": first[2]}
        if name == "v" and self._new:
            line["new"], self._new = 1, False
        times = [self._us(r[0]) for r in rows]
        line["dt"] = [0] + [b - a for a, b in zip(times, times[1:])]
        line["b"] = [r[1] for r in rows]
        if name == "s":
            line["n"] = [r[2] for r in rows]
        else:
            line["dn"] = [0] + [_signed(b[2] - a[2], 16) for a, b in zip(rows, rows[1:])]
            line["ts"] = first[3]
            line["dts"] = [0] + [_signed(b[3] - a[3], 32) for a, b in zip(rows, rows[1:])]
        self._line(line)

    def _status(self, item):
        _, asked, came, sent, status = item
        video = status.get("video") or {}
        row = [self._us(asked), self._us(came), status.get("frames"), status.get("ageMs"), sent, status.get("state")]
        row += [video.get("bitrateKbps"), video.get("encoderKbps"), video.get("fps"), video.get("reason")]
        row.append((status.get("fec") or {}).get("pct"))
        self._line({"k": "q", "row": row})

    def _bounds(self):
        now = self._clock()
        if now - self._flushed >= FLUSH_S:
            self._file.flush()
            self._flushed = now
            if self.size() >= self._limit_bytes:
                self.ended = "size"
        if now - self._start >= self._limit_s:
            self.ended = "time"
        if now - self._free_at >= 10:
            self._free_at = now
            if self._free(self.path.parent) < FREE_BYTES:
                self.ended = "disk"

    def size(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0

    def close(self, timeout=CLOSE_S) -> dict:
        """``timeout``: for both threads together."""
        self.follow(None, "")
        self._stop.set()
        until = time.monotonic() + timeout
        for thread in self._threads:
            thread.join(max(0.0, until - time.monotonic()))
        if not self._threads:
            self._finish()
        # The disk stands: the file stays with its writer, which writes the rest when the disk answers. Nothing here asks
        # that disk for anything, the file's size neither: the screen waits.
        late = any(thread.is_alive() for thread in self._threads)
        ended = self.ended or ("stuck" if late else "")
        return {"file": FILE, "bytes": 0 if late else self.size(), "dropped": self.dropped, "ended": ended}


def _h265(unit) -> bool:
    return len(unit) > 1 and not unit[0] & 0x81 and unit[1] == 1


def _head(data):
    """[stream, RTP number, NAL types, the parameter sets in hex] of a packet; None: nothing of the kind in it."""
    kind, units = data[12] >> 1 & 0x3F, []
    if kind == 48:
        at = 14
        while at + 2 < len(data):
            size = int.from_bytes(data[at : at + 2], "big")
            units.append(data[at + 2 : at + 2 + size])
            at += 2 + size
    else:
        units.append(data[12:])
    types = [data[14] & 0x3F] if kind == 49 else [unit[0] >> 1 & 0x3F for unit in units if _h265(unit)]
    if not any(t in WHOLE or t in SETS for t in types):
        return None
    sets = (
        [] if kind == 49 else [u.hex() for u in units if _h265(u) and u[0] >> 1 & 0x3F in SETS and len(u) <= SET_BYTES]
    )
    return [int(data[1] & 0x7F == 99), int.from_bytes(data[2:4], "big"), types, sets]


def _signed(step: int, bits: int) -> int:
    step &= (1 << bits) - 1
    return step - (1 << bits) if step >> (bits - 1) else step


def _steps(rows, names) -> dict:
    return {name: [0] + [b[i] - a[i] for a, b in zip(rows, rows[1:])] for i, name in enumerate(names)}


def path_kind(host: str) -> str:
    """How the controls go, without the address."""
    from wireguard_hub import NETWORK

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return ""
    if address.version == 4 and address in NETWORK:
        return "tunnel"
    return "lan" if address.is_private else "other"


class PilotsHost:
    """() -> where the controls go, only once the camera's agent said that THIS station is its pilot; "" before that and
    for a station that watches. A station that does not know yet who flies would ask the flying camera 50 times a second.
    Known once, it holds through a break of the link: the unanswered questions are what the recording is for. But the
    encoder answers anybody: it answering while the agent stays silent is no break, another station's agent runs there
    and its key is not ours. After UNNAMED_S of that the questions stop, until the agent names this station again."""

    def __init__(self, agent, device, host, clock=time.monotonic):
        self._agent, self._device, self._host, self._clock = agent, device, host, clock
        self._known = ""
        self._unnamed = None  # since when the encoder alone answers
        self._answers = 0
        self.answers = lambda: 0  # () -> how many answers of the encoder came so far (FlightTape)

    def begin(self):
        """A new flight: somebody else may have taken the drone since the last one."""
        self._known, self._unnamed, self._answers = "", None, 0

    def __call__(self):
        flown, now = self._device(), self._clock()
        answers, before = self.answers(), self._answers
        self._answers = answers
        if self._agent.pilot_here(flown):
            self._known, self._unnamed = flown, None
        elif self._agent.video_elsewhere(flown):
            self._known = ""
        elif answers == before:
            self._unnamed = None  # nobody answers: a break of the link
        elif self._unnamed is None:
            self._unnamed = now
        elif now - self._unnamed >= UNNAMED_S:
            self._known = ""
        return self._host(flown) if flown and self._known == flown else ""


class FlightTape:
    """The recording of a flight, begun and ended with its black box (flight_log). Nothing here ever raises."""

    def __init__(self, agent, relay, host, dish, make=LinkRecorder):
        self._agent, self._relay, self._host, self._dish = agent, relay, host, dish
        self._make = make
        self.recorder = None
        self._told = False  # that it ended by itself

    def start(self, folder):
        self.stop()
        self._told = False
        if isinstance(self._host, PilotsHost):
            self._host.begin()
        try:
            self.recorder = self._agent.tape = self._make(folder)
            if isinstance(self._host, PilotsHost):
                self._host.answers = self.recorder.answers
            self.recorder.follow(self._relay(), self._host() or "")  # from the first packet, not from the first second
        except Exception as error:  # noqa: BLE001 - no room or no folder: no recording, the flight goes on
            log.warning("the link is not recorded: %s", type(error).__name__)

    def slow(self, values):
        if self.recorder is None:
            return
        self._tell(self.recorder.ended)
        try:
            host = self._host() or ""
            self.recorder.follow(self._relay(), host)
            dish = self._dish() or {}
            more = {"dishUpMbps": "upMbps", "dishDownMbps": "downMbps", "dishObstructedPct": "obstructedPct"}
            more.update(dishSnrOk="snrAboveNoise", dishUptimeS="uptimeS")
            self.recorder.slow({**values, "path": path_kind(host), **{k: dish.get(v) for k, v in more.items()}})
        except Exception as error:  # noqa: BLE001
            log.warning("the link recording missed a second: %s", type(error).__name__)

    def stop(self) -> dict:
        recorder, self.recorder = self.recorder, None
        if recorder is None:
            return {}
        self._agent.tape = None
        try:
            done = recorder.close()
        except Exception as error:  # noqa: BLE001
            log.warning("the link recording did not close: %s", type(error).__name__)
            return {}
        self._tell(done["ended"])
        return done

    def _tell(self, ended):
        if ended and not self._told:
            self._told = True
            log.warning("the link recording ended by itself: %s", ended)


class Prober:
    """Asks the camera's encoder for its frames' times and its clock, PROBE_S apart, on a socket of its own."""

    def __init__(self, recorder: LinkRecorder, clock, sock_factory=None):
        self._recorder = recorder
        self._clock = clock
        self._sock_factory = sock_factory or (lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.host = ""
        self._asked: collections.OrderedDict = collections.OrderedDict()  # its number -> when sent
        self._n = 0
        self._heard = None
        self.answers = 0

    def ask(self, sock, now):
        """One clock exchange; it also keeps the camera sending the frames' times (it forgets a listener after 5 s)."""
        self._n += 1
        self._asked[self._n] = now
        try:
            sock.sendto(struct.pack(">IBBxxQ", SIDECAR_MAGIC, 1, 3, self._n), (self.host, SIDECAR_PORT))
        except OSError:
            pass
        while self._asked:
            n, at = next(iter(self._asked.items()))
            if now - at < LOST_S:
                break
            del self._asked[n]
            self._recorder.put((5, at, (None, None), None))

    def take(self, data, now):
        if len(data) < 32 or struct.unpack_from(">I", data)[0] != SIDECAR_MAGIC:
            return
        if data[5] == 4:
            n, got, answered = struct.unpack_from(">QQQ", data, 8)
            at = self._asked.pop(n, None)
            if at is not None:
                self._heard = now
                self.answers += 1
                self._recorder.put((5, at, (got, answered), now))
        elif data[5] == 2 and len(data) >= 52:
            ts, _, ready, first, count, captured, ended = struct.unpack_from(">IQQHHQQ", data, 12)
            at, flags = 52, data[7]
            size = kind = refused = None
            if flags & 2 and len(data) >= at + 12:
                size, kind = struct.unpack_from(">IB", data, at)
                at += 12
            if flags & 4 and len(data) >= at + 16:
                refused = struct.unpack_from(">I", data, at + 4)[0]
            self._recorder.put((4, now, (ts, first, count, ready, ended, captured, size, kind, refused)))

    def every(self, now) -> float:
        began = self._heard if self._heard is not None else self._recorder._start
        return QUIET_PROBE_S if now - began > QUIET_AFTER_S else PROBE_S

    def run(self, stop):
        try:
            sock = self._sock_factory()
        except OSError:
            return
        due = self._clock()
        try:
            while not stop.is_set() and not self._recorder.ended:
                now = self._clock()
                if now >= due:
                    if self.host:
                        self.ask(sock, now)
                    due = max(due + self.every(now), now)
                try:
                    sock.settimeout(max(0.001, min(0.1, due - self._clock())))  # the flight's end waits for it
                    data, _ = sock.recvfrom(2048)
                except TimeoutError:
                    continue
                except OSError:
                    stop.wait(0.05)  # Windows: «port unreachable» from a camera without the sidecar
                    continue
                self.take(data, self._clock())
        finally:
            sock.close()
            for at in self._asked.values():
                self._recorder.put((5, at, (None, None), None))
            self._asked.clear()
