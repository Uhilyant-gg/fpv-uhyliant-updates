"""An MP4 that survives a crash or a power cut while it is being written (the station's own recorder, dvr_own.py).

FFmpeg's «hybrid fragmented» MP4: while it is written the file is a row of small fragments, each with its own index, so
whatever was written opens and plays; when it is closed properly it gets the ordinary index at its end and is an ordinary
MP4. Nothing is copied or joined at the end of a record.

``DiskFile`` is what FFmpeg writes into: the bytes go to a thread of their own (the encoder never waits for the disk) and
are forced onto the disk every SYNC_S, so a power cut costs about a second and a half.

``mend``: a file that was cut plays as it is, but Windows' player shows no length for it, and a power cut may leave zeroes
at its end, which that player stumbles over. So the next start copies its whole packets into an ordinary MP4 of the same
name (nothing is encoded again); until that is written and checked the cut file stays as it was.
"""

from __future__ import annotations

import contextlib
import errno
import os
import threading
import time
from collections import deque
from fractions import Fraction
from pathlib import Path

# The pictures' clock in the file. A picture's length must fit in 31 bits of it (6.6 h); at 1/1000000 that was 35 min, and
# after a longer break every later picture stood at the same place.
CLOCK = Fraction(1, 90_000)
GAP_MAX_S = 6 * 3600.0
FRAGMENT_S = 0.5
SYNC_S = 1.0
WAITING_MAX = 64 * 1024 * 1024  # bytes waiting for the disk (about 40 s of a record): more = the disk is gone
CONTAINER = {
    "movflags": "hybrid_fragmented+delay_moov+default_base_moof",
    "frag_duration": str(int(FRAGMENT_S * 1_000_000)),
    "flush_packets": "1",
}
WRITE_BUFFER = 256 * 1024
MENDED = ".mend.tmp"
HEAD = 80


class DiskFile:
    """What FFmpeg writes a record into. The file is made with the first bytes; ``problem`` is '' or why the disk would
    not take them ('disk-full', 'disk'). A file that is there already is never written over, whatever was known of the name
    before: the next free name is taken and ``path`` says it."""

    def __init__(self, path, opener=None, sync=os.fsync, clock=time.monotonic, waiting_max=WAITING_MAX):
        self.path = Path(path)
        self._opener = opener or (lambda p: open(p, "xb", buffering=0))
        self._sync, self._clock, self._max = sync, clock, waiting_max
        self._ready = threading.Condition()
        self._jobs = deque()
        self._waiting = 0
        self._at = self._end = 0
        self._closing = False
        self._thread = None
        self.closed = False  # PyAV reads it: a true one and the file never gets its end
        self._settled = threading.Event()
        self.problem = ""
        self.synced = 0  # bytes certainly on the disk

    # --- FFmpeg's side (the encoder's thread) ---
    def write(self, data) -> int:
        data = bytes(data)
        with self._ready:
            if self.problem or self._closing:
                raise OSError(errno.EIO, "the record's file takes no more")
            if self._waiting + len(data) > self._max:
                self.problem = "disk"
                raise OSError(errno.EIO, "the disk does not keep up")
            self._jobs.append((self._at, data))
            self._waiting += len(data)
            self._at += len(data)
            self._end = max(self._end, self._at)
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="record-disk", daemon=True)
                self._thread.start()
            self._ready.notify()
        return len(data)

    def seek(self, offset, whence=0) -> int:
        with self._ready:
            self._at = offset + {0: 0, 1: self._at, 2: self._end}[whence]
            return self._at

    def tell(self) -> int:
        return self._at

    def writable(self):
        return True

    def readable(self):
        return False

    def seekable(self):
        return True

    # --- the end ---
    def finish(self, wait_s=None) -> bool:
        """No more bytes: what waits is written, forced onto the disk and the file is closed."""
        with self._ready:
            self._closing = True
            if self._thread is None:
                self.closed = True
                self._settled.set()
            self._ready.notify()
        return self._settled.wait(wait_s) if wait_s is not None else self._settled.is_set()

    # --- the disk's thread ---
    def _create(self):
        first = self.path
        for number in range(2, 1000):
            try:
                return self._opener(self.path)
            except FileExistsError:
                self.path = first.with_name(f"{first.stem}_{number}{first.suffix}")
        raise OSError(errno.EEXIST, "no free name")

    def _work(self):
        file = None
        try:
            file = self._create()
            last, dirty = self._clock(), False
            while True:
                with self._ready:
                    if not self._jobs and not self._closing:
                        self._ready.wait(SYNC_S)
                    jobs, self._jobs = self._jobs, deque()
                    over = self._closing and not jobs
                for at, data in jobs:
                    if file.tell() != at:
                        file.seek(at)
                    view = memoryview(data)
                    while view:
                        view = view[file.write(view) :]
                    dirty = True
                    with self._ready:
                        self._waiting -= len(data)
                if dirty and (over or self._clock() - last >= SYNC_S):
                    self._sync(file.fileno())
                    self.synced, last, dirty = os.fstat(file.fileno()).st_size, self._clock(), False
                if over:
                    break
        except Exception as error:  # noqa: BLE001 - the recorder hears it by ``problem``
            with self._ready:
                full = getattr(error, "errno", None) == errno.ENOSPC or getattr(error, "winerror", None) in (39, 112)
                self.problem = "disk-full" if full else "disk"
                self._jobs.clear()
        finally:
            if file is not None:
                try:
                    file.close()
                except OSError:
                    pass
            self.closed = True
            self._settled.set()


def open_output(av, target):
    """An MP4 container that writes into ``target`` (a DiskFile) as above."""
    return av.open(target, "w", format="mp4", container_options=dict(CONTAINER), buffer_size=WRITE_BUFFER)


# --- a file that was cut -----------------------------------------------------------------------------------------------
def _head(path) -> bytes:
    try:
        with open(path, "rb") as file:
            return file.read(HEAD)
    except OSError:
        return b""


def is_unfinished(path) -> bool:
    """Written by this writer and never closed: the kept place of the big ``mdat`` box still says ``free``."""
    return _never_closed(_head(path))


def _never_closed(head: bytes) -> bool:
    if len(head) < 48 or head[4:8] != b"ftyp":
        return False
    at = int.from_bytes(head[:4], "big")
    if at + 24 > len(head) or head[at : at + 8] != b"\x00\x00\x00\x08free" or head[at + 12 : at + 16] != b"free":
        return False
    at += 8 + int.from_bytes(head[at + 8 : at + 12], "big")
    return head[at + 4 : at + 8] == b"moov"


def unfinished(folders) -> list[Path]:
    found, seen = [], set()
    for folder in folders:
        try:
            inside = sorted(Path(folder).iterdir())
        except (OSError, TypeError):
            continue
        for path in inside:
            key = os.path.normcase(str(path))
            if key not in seen and path.suffix.lower() == ".mp4" and is_unfinished(path):
                seen.add(key)
                found.append(path)
    # The main record last: the line the pilot reads is about it, not about the second camera's longer name.
    return sorted(found, key=lambda p: -len(p.name))


def whole_packet(data: bytes, pieces=True) -> bool:
    """An H.264/H.265 packet as MP4 keeps it: its pieces fill it exactly and none ends in a zero (a cut or zeroed one).
    ``pieces`` False: another codec (MPEG-4 of the spare recorder), whose picture is one piece that never ends in a zero."""
    if not pieces:
        return bool(data) and data[-1] != 0
    at, size = 0, len(data)
    while at + 4 <= size:
        length = int.from_bytes(data[at : at + 4], "big")
        at += 4 + length
        if not length or at > size or data[at - 1] == 0:
            return False
    return at == size and size > 0


def readable_end(path) -> int:
    """Up to where the cut file can be read. A cut inside a fragment's index (or zeroes after the last fragment) makes
    FFmpeg refuse the whole file, so what follows the last whole index and its pictures is not shown to it. Pictures cut
    in the middle stay: the whole ones among them are kept."""
    size = os.path.getsize(path)
    at = end = 0
    indexed = False  # the box before is a whole index: its pictures may be cut
    with open(path, "rb") as file:
        while at + 8 <= size:
            file.seek(at)
            head = file.read(16)
            length, kind = int.from_bytes(head[:4], "big"), head[4:8]
            if length == 1:
                length = int.from_bytes(head[8:16], "big")
            if kind not in (b"ftyp", b"free", b"moov", b"moof", b"mdat", b"mfra") or length < 8:
                break
            if at + length > size:
                return size if kind == b"mdat" and indexed else end
            at += length
            if kind != b"moof":  # an index without a byte of its pictures says nothing
                end = at
            indexed = kind == b"moof"
    return end


def is_held(path) -> bool:
    """Somebody has the file open: another station on this PC still writes it (they share the Videos folder). Windows does
    not rename a file that is open, not even to its own name; elsewhere this is not known."""
    for wait_s in (0.2, 0.3, 0.5, 0):  # an antivirus looks into a file that was just closed: not for long
        try:
            os.rename(path, path)
            return False
        except OSError:
            time.sleep(wait_s)
    return True


class _Upto:
    """A file read as if it ended at ``end``."""

    def __init__(self, path, end):
        self._file, self._end = open(path, "rb"), end  # noqa: SIM115 - closed by close()

    def read(self, count=-1):
        left = max(0, self._end - self._file.tell())
        return self._file.read(left if count is None or count < 0 else min(count, left))

    def seek(self, offset, whence=0):
        return self._file.seek(self._end + offset) if whence == 2 else self._file.seek(offset, whence)

    def tell(self):
        return self._file.tell()

    def close(self):
        self._file.close()


def _state_of(stat):
    return stat.st_size, stat.st_mtime_ns


def _state(path):
    return _state_of(os.stat(path))


def mend(path, cancel=lambda: False, deadline=None, clock=time.monotonic, free=None, av=None):
    """The cut file becomes an ordinary MP4 of the same name. Returns (status, frames): 'done', 'whole' (nothing to do),
    'empty' (no picture in it), 'cancelled', 'timeout', 'no-space', 'failed', 'busy' (another station writes it, or did
    while it was copied): the file stays as it was. Raises OSError for a file that cannot be read: a disk that was pulled
    out says nothing of it."""
    path = Path(path)
    with open(path, "rb") as file:
        head = file.read(HEAD)
    if not _never_closed(head):
        return "whole", 0
    if av is None:
        import av  # noqa: PLC0415
    if is_held(path):
        return "busy", 0
    stat = path.stat()
    if free is not None and free < stat.st_size + 50 * 1024 * 1024:
        return "no-space", 0
    temp = path.with_name(path.name + MENDED)
    status, frames = "failed", 0
    try:
        status, frames, last = _copy_whole(av, path, temp, cancel, deadline, clock)
        if status == "done":
            with av.open(str(temp)) as made:
                video = made.streams.video[0]
                good = video.frames == frames and abs((made.duration or 0) / 1e6 - last) < 1.0
            if good and (is_held(path) or not is_unfinished(path) or _state(path) != _state_of(stat)):
                status = "busy"
            elif good:
                os.utime(temp, (stat.st_mtime, stat.st_mtime))  # when it was recorded, not when it was mended
                os.replace(temp, path)
            else:
                status = "failed"
    except Exception:  # noqa: BLE001 - whatever went wrong, the cut file is as it was and still plays
        status = "failed"
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
    return status, frames


def _copy_whole(av, path, temp, cancel, deadline, clock):
    frames, last, count = 0, 0.0, 0
    with contextlib.closing(_Upto(path, readable_end(path))) as upto, av.open(upto, buffer_size=WRITE_BUFFER) as source:
        if not source.streams.video:
            return "empty", 0, 0.0
        video = source.streams.video[0]
        pieces = video.codec_context.name in ("h264", "hevc")
        streams = [video] + list(source.streams.audio[:1])
        with av.open(str(temp), "w", format="mp4") as out:
            copies = {s.index: out.add_stream_from_template(s) for s in streams}
            video_over = False
            for packet in source.demux(*streams):
                count += 1
                if count % 200 == 0:
                    if cancel():
                        return "cancelled", 0, 0.0
                    if deadline is not None and clock() > deadline:
                        return "timeout", 0, 0.0
                    time.sleep(0)
                if packet.pts is None or packet.dts is None:
                    continue
                if packet.stream is video:
                    if video_over or packet.is_corrupt or not whole_packet(bytes(packet), pieces):
                        video_over = True  # what comes after a broken picture leans on it
                        continue
                    frames += 1
                elif packet.is_corrupt or not any(bytes(packet)):
                    continue
                # Where the file ends: a picture before a long gap is as long as the gap, the sound may go on without one.
                last = max(last, float((packet.pts + (packet.duration or 0)) * packet.time_base))
                packet.stream = copies[packet.stream.index]
                out.mux(packet)
    return ("done" if frames else "empty"), frames, last
