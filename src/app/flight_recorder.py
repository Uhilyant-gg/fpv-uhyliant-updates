"""The full flight recorder (owner, 2026-12-08, option «А»): everything the station knows during a flight, 10 times a
second, for a deep look at a problem afterwards (a video drop, a camera that hung, controls that did not switch on).

It writes into the flight's own black box folder (flight_log: one folder per flight, from «Почати політ» to «Вийти»):

``recorder.jsonl.gz`` — gzip'ed JSON lines, readable while it is written (flushed every FLUSH_S; a power cut loses
at most that much). Line 1 is the header ``{"format": "uh-flight-recorder", "version": 1, "about": …, "fields": …}``
(what every field means and its unit). Then two kinds of lines, each with ``t`` = seconds since the flight began:

* a sample ``{"t": 12.3, "fps": 30, "ctrlAgeMs": 14, …}``: only the fields that CHANGED since the previous sample
  (a field that disappeared is written as ``null``); every FULL_EVERY_S the whole sample again with ``"full": 1``.
  Fast values (video, control, attitude, battery, radio link) come every SAMPLE_MS, slow ones (camera, network,
  Starlink, the station's CPU/RAM) once a second. ``load()`` turns this back into whole rows.
* an event ``{"t": 12.3, "ev": "camera-action", "text": "…", …}``: something that happened, from any thread
  (camera_journal actions, crash reports, «Камера зникла», video target written, PC network changed, uh-meet look-ups).

After the flight the station also writes ``Графік.html`` (flight_chart: a timeline of the key series with the outages
marked, opens in any browser, no internet needed) and, when the camera answers, its own logs into ``camera-logs/``
(read-only commands over the station's key login: logread, /tmp/uh-lastboot.log, the FC probe log).

Never written: passwords, keys, tokens (events go through diagnostics_bundle._sanitize; samples carry only numbers
and short states chosen here). The GUI thread only puts a small dict into a queue; comparing, JSON and gzip happen in
the writer thread.

Rotation (prune_detail): the detailed files of the newest KEEP_DETAILED flights stay, and never more than CAP_BYTES
in all; older flights keep their summary (flight_log's own files) only.
"""

from __future__ import annotations

import gzip
import io
import json
import math
import os
import queue
import shutil
import stat
import threading
import time
import zlib
from pathlib import Path

import flight_files

FORMAT = "uh-flight-recorder"
VERSION = 1
FILE = "recorder.jsonl.gz"
CHART = "Графік.html"
CAMERA_LOGS = "camera-logs"
SAMPLE_MS = 100  # fast values: 10 times a second (read_lines counts on at most two samples in 10 ms)
SLOW_EVERY = 10  # slow values: every 10th sample (once a second)
FULL_EVERY_S = 10.0
FLUSH_S = 2.0
KEEP_DETAILED = 50
CAP_BYTES = 500 * 1024 * 1024
QUEUE_MAX = 5000  # ≈ 8 minutes of samples if the disk stalls; past that the oldest pending ones are dropped

# What each field is (the header says it, so a file explains itself years later).
FIELDS = {
    # video and link
    "fps": "frames a second shown (link monitor)",
    "lost": "1 = no video now (outage)",
    "held": "1 = the picture is held on the last clean frame after a lost packet («⏸ втрати»)",
    "lossPct": "video packets lost, % (last second)",
    "cutPackets": "video packets missing in the hole of an outage (last second), not in lossPct",
    "linkLossPct": "packets of both cameras lost, % (last second): what «Авто» decided by",
    "jitterMs": "video packet arrival unevenness, ms",
    "kbps": "video bitrate received, kbit/s",
    "smoothingMs": "the relay's smoothing hold, ms",
    "hiddenFrames": "broken frames hidden in the last second",
    "frozenMs": "how long the picture waited in the last second, ms",
    "frameSize": "video size",
    "decodeMs": "average decode time of one frame in the last window, ms",
    "decodeMaxMs": "longest decode of one frame in the last window, ms",
    "lateFrames": "frames that came after their display moment in the last window",
    "decoder": "gpu / cpu",
    "fecLost": "packets lost on the way (last second, before the spares)",
    "fecRebuilt": "packets rebuilt from the spares (last second)",
    "fecUnrebuilt": "lost packets the spares could not rebuild (last second)",
    "fecBurst": "packets lost in runs of 3 and more (last second)",
    "videoPackets": "video packets that came (last second, before the spares)",
    "lostRun": "the biggest gap of the last second: its packets that never came",
    "lostInFrame": "1 = that gap was inside one frame, 0 = it touched a frame's edge (may still be one frame)",
    "lostGapMs": "the silence before the packet after that gap, ms, as the relay read them (its own thread late = wrong: guiLagMs, pcCpuPct)",
    "relayRefused": "packets on the video port the relay did not take: not from the camera (last second)",
    "relayFailed": "packets or network calls that failed in the relay, both streams (last second)",
    "relayCopies": "old packets that came once more and were not taken, all streams of the camera (last second)",
    "videoVia": "the way the video itself came: tunnel (WireGuard) / direct",
    "fec": "«Захист від втрат» state",
    "pingMs": "the connection's own probe round trip, ms",
    "verdict": "the link doctor's verdict code",
    "verdictText": "the link doctor's verdict in words (only when not ok)",
    "internet": "the PC's internet reachable",
    "link": "the connection type the pilot chose",
    "preset": "video preset",
    # control
    "ctrl": "control over IP: off / state on the camera (active, hold, failsafe, idle) / silent",
    "ctrlAgeMs": "how long ago the camera got the last control frame, ms",
    "ctrlLossPct": "control frames lost on the way, % (≈5 s window)",
    "agentRttMs": "the camera agent's answer time, ms",
    "radioAgeMs": "age of the radio's channels at the station, ms (older than 200 ms = not sent)",
    "armBlock": "«Заборона арму» reason, empty = none",
    # flight controller
    "armed": "the drone is armed",
    "mode": "flight mode",
    "vbat": "battery voltage, V",
    "cellV": "voltage of one cell, V",
    "cells": "cell count",
    "batPct": "battery %",
    "currentA": "current, A",
    "mah": "consumed, mAh",
    "gpsFix": "GPS fix type",
    "sats": "GPS satellites",
    "lat": "latitude",
    "lon": "longitude",
    "alt": "altitude, m",
    "speed": "ground speed, m/s",
    "heading": "heading, °",
    "homeM": "distance from home, m",
    "roll": "roll, °",
    "pitch": "pitch, °",
    "yaw": "yaw, °",
    "rssi": "RSSI",
    "rssiDbm": "RSSI, dBm",
    "lq": "link quality, %",
    "fcProto": "telemetry source",
    # camera (from its agent)
    "camTempC": "camera chip temperature, °C",
    "camLoad": "camera load average",
    "camCpu": "camera CPU busy, %",
    "camUptimeS": "camera uptime, s (a drop = the camera restarted)",
    "camKbps": "bitrate the camera's encoder sends, kbit/s",
    # network
    "pcNet": "the PC's network check state",
    "pcNetText": "the PC's network in words",
    "dishMs": "Starlink dish latency, ms",
    "dishDropPct": "Starlink dish packet drop, %",
    "dishBlocked": "Starlink sky obstructed",
    "dishState": "Starlink dish state (0 unknown, 1 on the link, 2 searching, 3 booting, 4 outage, 5 no service)",
    "dishOutage": "Starlink dish: the cause of its outage now",
    "gDishMs": "Starlink dish next to the PC: latency, ms",
    "gDishDropPct": "Starlink dish next to the PC: packet drop, %",
    "gDishState": "Starlink dish next to the PC: state (as dishState)",
    "gDishOutage": "Starlink dish next to the PC: the cause of its outage now",
    # station
    "cpuPct": "the station process CPU, % of one core",
    "ramMb": "the station process memory, MB",
    "threads": "the station process threads",
    "pcCpuPct": "the whole PC's processor busy, % of all cores (100 = other programs may hold the station)",
    "pcFreeMb": "the PC's free memory, MB (near 0 = Windows pages to the disk)",
    "pageFaults": "memory pages the station had to get back, a second (a jump with little free memory = paging)",
    "guiLagMs": "how late the GUI thread ran this sample's timer, ms (big = the screen was frozen)",
}

_current: Recorder | None = None
_late: threading.Thread | None = None
_MISSING = object()


def event(kind: str, text: str = "", ago: float = 0.0, **data):
    """An event of the flight being recorded, from any thread; nothing while no flight is recorded. ago: it happened
    this many seconds before now."""
    recorder = _current
    if recorder is not None:
        recorder.event(kind, text, ago, **data)


def current():
    """The recording that goes on now (None = none): told apart from the flight before."""
    return _current


def recording() -> bool:
    return _current is not None


def _round(value):
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, float):
        if not math.isfinite(value):  # round() of an infinite one raises: that ended the record of the whole flight
            return None
        return round(value, 2) if abs(value) < 1000 else round(value)
    return value


def _open_packed(path):
    """gzip.open(path, "wt"), but nothing is left on the disk when it fails: Python 3.11's keeps the file open when its
    compressor gets no memory, and Windows does not delete an open file."""
    raw = open(path, "wb")
    try:
        packed = gzip.GzipFile(str(path), "wb", 6, raw)
        packed.myfileobj = raw  # closed together with it, as in gzip.open
        return io.TextIOWrapper(packed, encoding="utf-8")
    except (OSError, MemoryError):
        for step in (raw.close, path.unlink):
            try:
                step()
            except OSError:
                pass
        raise


class Recorder:
    """One flight's recorder: ``sample()``/``event()`` from anywhere, the writer thread does the rest."""

    def __init__(
        self, folder, header: dict | None = None, clock=time.monotonic, wall=time.time, flush_s=FLUSH_S, spare=None
    ):
        self.folder = Path(folder)
        # Where the recording goes on when its own folder cannot be written any more (the disk filled up or was
        # unplugged): before, one failed write ended the writer and the pilot learnt after the flight that there was
        # no record (audit 2.1.48, S17). ``moved`` names that folder once it is used ('' = never needed).
        self._spares = flight_files.spare_list(spare)  # those not used yet
        self.moved = ""
        self._full_next = False
        self._clock = clock
        self._start = clock()
        self._flush_s = flush_s
        self._queue: queue.Queue = queue.Queue(QUEUE_MAX)
        self._given_up = False  # nobody waits for the writer any more: it ends when its disk answers
        self.dropped = 0
        self.lines = 0
        self.writer_cpu_s = 0.0
        self.error = ""
        self.path = self.folder / FILE
        self._file = None
        self._bytes = 0
        self._refused = None  # why its own folder did not take the record: the writer begins in a spare one
        head = {
            "format": FORMAT,
            "version": VERSION,
            "about": (
                "FPV Uhyliant flight recorder. One JSON object per line; t = seconds since the flight began. "
                "A sample line has only the fields that changed since the previous sample (null = gone); "
                '"full": 1 marks a whole sample. A line with "ev" is an event. flight_recorder.load() reads it.'
            ),
            "startedWall": wall(),
            "sampleMs": SAMPLE_MS,
            "fields": FIELDS,
            **(header or {}),
        }
        self._head = head
        try:
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                self._file = _open_packed(self.path)
                self._file.write(json.dumps(head, ensure_ascii=False) + "\n")
            except OSError as error:
                if not self._spares:
                    raise
                # Another disk may sleep or hang, so only the writer's thread asks it; the lines wait in the queue.
                self._refused = error
            self._thread = threading.Thread(target=self._run, name="flight-recorder", daemon=True)
            self._thread.start()
        except (OSError, RuntimeError, MemoryError):  # e.g. no memory for a thread: no empty file is left as a record
            self._discard()
            raise

    def _discard(self):
        if self._file is None:
            return
        for step in (self._file.close, self.path.unlink):
            try:  # each on its own: a full disk refuses the close, the file must go all the same
                step()
            except (OSError, MemoryError):
                pass

    def _move(self, error) -> bool:
        """The folder takes no writes: go on in the next spare one that does, with a header of its own and a note why.
        Only in the writer's thread."""
        if not self._spares:
            return False
        left, refused = self.path, self._refused is not None and not self.moved
        try:
            self._file.close()
        except Exception:  # noqa: BLE001 - the disk is gone: nothing to finish there
            pass
        if refused and self._file is not None:
            try:
                left.unlink()  # not even its header is whole
            except OSError:
                pass
        self.error = f"{type(error).__name__}: {error}"
        head = dict(self._head, movedFrom=str(left.parent), movedAt=round(self.elapsed(), 2), movedWhy=self.error)
        while self._spares:
            spare = self._spares.pop(0)
            try:
                spare.mkdir(parents=True, exist_ok=True)
                self._file = _open_packed(spare / FILE)
                self._file.write(json.dumps(head, ensure_ascii=False) + "\n")
            except OSError:
                continue
            self.path, self.moved = spare / FILE, str(spare)
            self._full_next = True  # the new file starts with a whole sample
            return True
        return False

    def _write(self, text):
        try:
            self._file.write(text)
        except (OSError, ValueError, EOFError) as error:
            if not self._move(error):
                raise
            self._write(text)  # the next disk may refuse too

    def _flush(self):
        try:
            self._file.flush()
        except (OSError, ValueError, EOFError) as error:
            if not self._move(error):
                raise

    def elapsed(self) -> float:
        return self._clock() - self._start

    def _put(self, item):
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            self.dropped += 1

    def sample(self, values: dict):
        self._put(("s", round(self.elapsed(), 2), values))

    def event(self, kind: str, text: str = "", ago: float = 0.0, **data):
        self._put(("e", round(max(0.0, self.elapsed() - ago), 2), (str(kind), str(text or ""), data)))

    def close(self, timeout: float = 5.0) -> dict:
        """Never longer than ``timeout``: with the disk and the spare folder gone the writer has ended and its line is
        full, and waiting for a place in it froze the station for good on «Вийти» (audit 2026-12-31, finding 4)."""
        until, told = time.monotonic() + timeout, False
        while self._thread.is_alive() and time.monotonic() < until:
            try:
                self._queue.put(None, timeout=0.1)
                told = True
                break
            except queue.Full:
                continue
        self._thread.join(max(0.0, until - time.monotonic()))
        late = self._thread.is_alive()  # it writes the rest as soon as the disk answers
        if late:
            self._given_up = not told
            self.error = self.error or "TimeoutError: the disk does not answer"
        result = {
            "lines": self.lines,
            "dropped": self.dropped,
            "bytes": 0 if late else self._bytes,
            "writerCpuS": self.writer_cpu_s,
        }
        if self.moved:
            result["movedTo"] = self.moved
        if self.error:
            result["error"] = self.error
        if late and told:
            result["late"] = True
        return result

    def size(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0

    # --- the writer thread ------------------------------------------------------------------------------------------
    def _run(self):
        from diagnostics_bundle import _sanitize

        last: dict = {}
        full_at = -1e9
        flushed = time.monotonic()
        cpu0 = time.thread_time()
        try:
            if self._refused is not None:
                if not self._move(self._refused):
                    raise self._refused
            while True:
                try:
                    item = self._queue.get(timeout=self._flush_s)
                except queue.Empty:
                    item = ()
                if item is None or self._given_up:
                    break
                if item:
                    kind, t, payload = item
                    if self._full_next:
                        self._full_next, full_at, last = False, -1e9, {}
                    if kind == "s":
                        now = {k: _round(v) for k, v in payload.items() if v is not None and v != ""}
                        if t - full_at >= FULL_EVERY_S:
                            line = {"t": t, "full": 1, **now}
                            full_at = t
                        else:
                            line = {"t": t}
                            for key, value in now.items():
                                if last.get(key, _MISSING) != value:
                                    line[key] = value
                            for key in last.keys() - now.keys():
                                line[key] = None
                        last = now
                        if len(line) == 1:
                            continue  # nothing changed
                    else:
                        ev, text, data = payload
                        clean = _sanitize({k: _round(v) for k, v in data.items() if v is not None})
                        line = {"t": t, "ev": ev}
                        if text:
                            line["text"] = _sanitize(text)
                        line.update({(k if k not in line else f"_{k}"): v for k, v in clean.items()})
                    self._write(json.dumps(line, ensure_ascii=False, separators=(",", ":"), default=str) + "\n")
                    self.lines += 1
                if time.monotonic() - flushed >= self._flush_s:
                    self._flush()  # Z_SYNC_FLUSH: everything so far can be read back after a power cut
                    flushed = time.monotonic()
        except Exception as error:  # noqa: BLE001 - the recorder must never take the station down
            self.error = f"{type(error).__name__}: {error}"
        finally:
            self.writer_cpu_s = round(time.thread_time() - cpu0, 3)
            try:
                if self.dropped:
                    self._file.write(
                        json.dumps({"t": round(self.elapsed(), 2), "ev": "dropped", "n": self.dropped}) + "\n"
                    )
                self._file.close()
            except Exception:  # noqa: BLE001
                pass
            self._bytes = self.size()


def start(folder, header: dict | None = None, **kwargs) -> Recorder:
    """Starts recording this flight (the module's event() goes to it)."""
    global _current
    stop()
    _current = Recorder(folder, header, **kwargs)
    return _current


def stop(timeout: float = 5.0) -> dict:
    global _current, _late
    recorder, _current = _current, None
    if recorder is None:
        return {}
    result = recorder.close(timeout)
    _late = recorder._thread if result.get("late") else None
    return result


def late_writer() -> threading.Thread | None:
    """The thread that still writes the flight stopped last (its disk is slow), None = all is written."""
    return _late


# --- reading it back -------------------------------------------------------------------------------------------------
BUSY_S, NAP_S = 0.004, 0.002
_turn = threading.local()


def breathe():
    """Called inside the long loops that read a flight back. In a background thread («flight-after») it sleeps a
    moment every few milliseconds: while such a loop holds Python, every value the screen reads back waits for it
    (stall 1169 ms on bench 2.1.40). The screen's thread itself never sleeps."""
    if threading.current_thread() is threading.main_thread():
        return
    now = time.perf_counter()
    if now - getattr(_turn, "since", 0.0) >= BUSY_S:
        time.sleep(NAP_S)
        _turn.since = time.perf_counter()


def _unpacked(path):
    """The bytes of a gzip file piece by piece, up to the very place where it is cut or damaged. (gzip.open reads ahead
    and drops all of that when its end is damaged: a short flight was lost whole.)"""
    unpack = zlib.decompressobj(31)
    try:
        with open(path, "rb") as file:
            while not unpack.eof and (piece := file.read(65536)):
                before = unpack.copy()
                try:
                    yield unpack.decompress(piece)
                except zlib.error:
                    for at in range(len(piece)):  # again, byte by byte, up to the damage
                        yield before.decompress(piece[at : at + 1])
                    return
    except (OSError, zlib.error):
        return


def read_lines(path):
    """Every JSON line of a recorder file; a file cut by a power loss, or with zeros or rubbish at its end, gives what was
    flushed before that. Rubbish may also unpack into real lines said again: no time, time that goes back, or a sample said
    twice in one moment (the writer leaves out a sample in which nothing changed), is not this flight any more. A line or
    two that rubbish makes up with a later time cannot be told from real ones."""
    out, rest, said, at = [], b"", set(), 0.0  # said: the lines of the moment ``at``
    for data in _unpacked(path):
        *lines, rest = (rest + data).split(b"\n") if b"\n" in data else (rest + data,)
        for line in lines:
            breathe()
            try:
                entry = json.loads(line.decode("utf-8", errors="replace"))
            except ValueError:
                return out  # rubbish
            if not isinstance(entry, dict) or (out and not isinstance(entry.get("t"), (int, float))):
                return out  # only the header has no time
            if "ev" in entry:
                if line in said:
                    continue
            elif out:
                if line in said or entry["t"] < at:
                    return out
                if entry["t"] > at:
                    said.clear()
                at = entry["t"]
            said.add(line)
            out.append(entry)
    return out  # ``rest`` has no end of line: half of one


def load(path) -> tuple[dict, list[dict], list[dict]]:
    """(header, rows, events): rows are whole samples (every field known at that moment), events as written."""
    lines = read_lines(path)
    if not lines or lines[0].get("format") != FORMAT:
        return {}, [], []
    header, rows, events, state = lines[0], [], [], {}
    for line in lines[1:]:
        breathe()
        if "ev" in line:
            events.append(line)
            continue
        if line.get("full"):
            state = {}
        for key, value in line.items():
            if key == "full":
                continue
            if value is None:
                state.pop(key, None)
            else:
                state[key] = value
        rows.append(dict(state))
    return header, rows, events


# --- rotation ---------------------------------------------------------------------------------------------------------
LINKS = (
    0xA0000003,
    0xA000000C,
)  # reparse tags: a junction (mount point), a symbolic link; OneDrive's folders have others


def _leads_elsewhere(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) in LINKS


def is_link(path: Path) -> bool:
    """A junction or a symbolic link: what is behind it is not the station's to delete."""
    try:
        return _leads_elsewhere(os.lstat(path))
    except OSError:
        return False


def _detail_paths(folder: Path) -> list[Path]:
    import camera_logs  # it imports this module

    if is_link(folder):
        return []
    paths = [p for p in (folder / FILE, folder / CHART) if p.exists() and not is_link(p)]
    logs = folder / CAMERA_LOGS
    return paths + [logs] if logs.is_dir() and camera_logs.own(logs) else paths


def _size(path: Path) -> int:
    """With everything in it; no link is followed."""
    try:
        info = os.lstat(path)
        if _leads_elsewhere(info):
            return 0
        return sum(_size(child) for child in path.iterdir()) if stat.S_ISDIR(info.st_mode) else info.st_size
    except OSError:
        return 0


def prune_detail(flights: list[Path], keep: int = KEEP_DETAILED, cap: int = CAP_BYTES, skip: Path | None = None):
    """flights: the black box's flight folders, the oldest first (flight_keep.tidy). The newest ``keep`` keep
    their detail while it all fits in ``cap``; older ones lose it (their summary stays). ``skip``: the flight being written."""
    total = 0
    kept = 0
    for folder in reversed(flights):
        details = _detail_paths(folder)
        if not details:
            continue
        if skip is not None and folder == skip:
            continue
        size = sum(_size(p) for p in details)
        if kept < keep and total + size <= cap:
            kept += 1
            total += size
            continue
        for path in details:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                try:
                    path.unlink()
                except OSError:
                    pass
