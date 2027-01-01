"""A flight's record parts joined into ONE MP4 (owner, 2026-12-23: parts while flying, one file after the flight).

Today's station writes no parts (dvr_own: one file that opens after a crash); this joins what an older version left.
It wrote a record as parts of a minute into ``<name>.parts`` beside where the record would be: ``0001.mp4``, ``0002.mp4``, … and ``parts.jsonl``, one line per part with the moment of its first frame on the
record's own clock. A power cut or a station crash costs the last part only: every earlier one is a finished file.

The seam. A part begins with a key frame (an encoder's first frame is one) and holds EVERY frame from there on
(the frames a starting encoder refused were kept and sent in order). The part before was
fed the same frames until the new one ran, so its tail repeats them. The join keeps of the part before only the frames
OLDER than the next part's first frame and then goes on with the next part from its key frame: nothing twice, nothing
lost, and nothing is decoded or encoded (the packets are copied as they are, with their times moved to the record's
clock). A tail can only be cut when the frames are stored in the order they are shown (no B-frames; a live encoder
writes none); a part where that does not hold is not joined, the parts stay.

The join never touches a part until the new file is written, opened again and checked (frame count, length, size);
an interrupted or failed join leaves the parts as they were and is done again later. PyAV (the FFmpeg libraries the
station already ships for the thermal file and the sound) does the work; no program is started.
"""

from __future__ import annotations

import errno
import json
import os
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import crash_mp4
import dvr

PARTS_SUFFIX = ".parts"
JOURNAL = "parts.jsonl"
JOINED = "joined.tmp"
SPACE_MARGIN = 50 * 1024 * 1024  # beside the size of the parts: the new file's index and a little room
JOIN_MAX_S = 900.0  # a join that took this long is given up (a sleeping or dying disk); the parts stay
SEAM_US = 500  # two times this close are the same frame (a file keeps times in 1/30000 s and finer)
YIELD_EVERY = 200  # packets between two moments the join lets other threads run
US = Fraction(1, 1_000_000)


@dataclass
class Result:
    """How a join ended: ``done`` (one file, the parts are gone), ``empty`` (no part with a byte: nothing to keep),
    ``cancelled`` / ``timeout`` / ``no-space`` / ``busy`` (another station writes it) / ``failed`` (the parts stay as they were)."""

    status: str
    path: Path | None = None
    parts: int = 0  # the parts that hold a picture
    left_out: int = 0  # parts that do not open (cut by a crash, or not read): they stay in their folder
    seconds: float = 0.0  # how long the join took
    reason: str = ""
    left: str = ""  # the parts that stay, by name and size (parts_mark)

    @property
    def ok(self):
        return self.status == "done"


def parts_dir(final: Path | str) -> Path:
    """Where the parts of the record that will be ``final`` live."""
    final = Path(final)
    return final.with_name(final.stem + PARTS_SUFFIX)


def final_path(directory: Path | str) -> Path:
    directory = Path(directory)
    return directory.with_name(directory.name[: -len(PARTS_SUFFIX)] + ".mp4")


def is_parts_dir(path: Path | str) -> bool:
    path = Path(path)
    try:
        return path.name.endswith(PARTS_SUFFIX) and len(path.name) > len(PARTS_SUFFIX) and path.is_dir()
    except OSError:
        return False


def part_file(directory: Path | str, number: int) -> Path:
    return Path(directory) / f"{int(number):04d}.mp4"


def unique_final(folder: Path | str, name: str) -> Path:
    """A free name in ``folder`` for a record: neither the file nor its parts folder exists."""
    folder = Path(folder)
    stem, suffix = os.path.splitext(name)
    candidate, counter = folder / name, 2
    while candidate.exists() or parts_dir(candidate).exists():
        candidate = folder / f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate


def note_part(directory: Path | str, number: int, start_us: int) -> None:
    """Part ``number`` took its first frame ``start_us`` after the record's first: one line, on the disk at once."""
    line = json.dumps({"part": int(number), "start_us": int(start_us)}) + "\n"
    with open(Path(directory) / JOURNAL, "a", encoding="utf-8") as out:
        out.write(line)
        out.flush()
        try:
            os.fsync(out.fileno())
        except OSError:
            pass


def read_journal(directory: Path | str) -> list[tuple[int, Path, int]]:
    """[(number, file, start_us)] in the record's order; a line cut by a power loss is passed over."""
    directory = Path(directory)
    found = {}
    try:
        text = (directory / JOURNAL).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in text.splitlines():
        try:
            item = json.loads(line)
            number, start = int(item["part"]), int(item["start_us"])
        except (ValueError, TypeError, KeyError):
            continue
        found[number] = start  # a part whose encoder was given up is started again under its number: the last word
    return [(number, part_file(directory, number), found[number]) for number in sorted(found)]


def leftovers(folders) -> list[Path]:
    """The parts folders in ``folders`` (records not joined yet), oldest first."""
    found, seen = [], set()
    for folder in folders:
        try:
            inside = sorted(Path(folder).iterdir())
        except (OSError, TypeError):
            continue
        for path in inside:
            key = os.path.normcase(str(path))
            if key not in seen and is_parts_dir(path):
                seen.add(key)
                found.append(path)
    return found


def describe(directory: Path | str) -> dict:
    """{parts, bytes, mtime} of a parts folder (for the list of recordings)."""
    parts, size, newest = 0, 0, 0.0
    try:
        files = [p for p in Path(directory).iterdir() if p.suffix.lower() == ".mp4"]
    except OSError:
        files = []
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size > 0:
            parts += 1
            size += stat.st_size
            newest = max(newest, stat.st_mtime)
    return {"parts": parts, "bytes": size, "mtime": newest}


def parts_mark(directory: Path | str) -> str:
    """Which parts lie in ``directory``: the same word as long as none comes, goes or changes its size."""
    try:
        files = [p for p in Path(directory).iterdir() if p.suffix.lower() == ".mp4"]
        return " ".join(f"{path.stem}:{path.stat().st_size}" for path in sorted(files))
    except OSError:
        return ""


def parts_text(parts: int) -> str:
    return f"запис у {int(parts)} частинах"


def _remove(path: Path) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def clear(directory: Path | str, joined=()) -> int:
    """The parts that are in the ``joined`` file go, then the station's other files and the folder. A part with bytes
    that is not in it stays with the journal, whatever is wrong with it: a disk that reads badly for a moment looks the
    same as a part cut by a crash. Returns how many stay."""
    directory = Path(directory)
    try:
        inside = list(directory.iterdir())
    except OSError:
        return 0
    kept = 0
    for path in inside:
        if path.suffix.lower() == ".mp4" and path.stem.isdigit():
            try:
                goes = path in joined or not path.stat().st_size
            except OSError:
                goes = False
            if goes:
                _remove(path)
            else:
                kept += 1
    for name in (JOINED,) if kept else (JOINED, JOURNAL):
        _remove(directory / name)
    try:
        directory.rmdir()
    except OSError:
        pass
    return kept


def _place(source: Path, final: Path) -> Path:
    """``source`` under the first free name from ``final`` on. The name is taken by making the file: a recording that is
    there already is never replaced, whatever the disk said of it before."""
    first, number = final, 2
    while True:
        try:
            open(final, "xb").close()
            break
        except FileExistsError:
            final, number = first.with_name(f"{first.stem}_{number}{first.suffix}"), number + 1
    try:
        os.replace(source, final)
    except OSError:
        _remove(final)  # the empty one made here
        raise
    return final


class _Part:
    """One whole part: opened, its streams and where its first frame stands."""

    def __init__(self, av, number, path, start_us):
        self.number, self.path, self.start_us = number, path, start_us
        self.size = path.stat().st_size
        self.container = av.open(str(path))
        try:
            videos, audios = self.container.streams.video, self.container.streams.audio
            if not videos:
                raise ValueError("no video")
            self.video = videos[0]
            self.audio = audios[0] if audios else None
            context = self.video.codec_context
            self.codec = context.name
            self.width, self.height = context.width, context.height
            self.extradata = bytes(context.extradata or b"")
            self.audio_key = None
            if self.audio is not None:
                a = self.audio.codec_context
                self.audio_key = (a.name, a.sample_rate, bytes(a.extradata or b""))
            self.zero = self.video.start_time or 0  # the first frame's time in the file (Qt: 0)
        except Exception:
            self.close()
            raise

    def close(self):
        try:
            self.container.close()
        except Exception:  # noqa: BLE001
            pass


def _parameter_sets(extradata: bytes) -> bytes | None:
    """The SPS and PPS of an H.264 file's header (avcC) as they go in front of a key frame (4-byte lengths); None
    when the header is not the kind this can read."""
    data = extradata
    if len(data) < 7 or data[0] != 1 or (data[4] & 3) != 3:
        return None
    out, at = b"", 6
    try:
        for count in (data[5] & 0x1F, None):
            if count is None:
                count = data[at]
                at += 1
            for _ in range(count):
                size = int.from_bytes(data[at : at + 2], "big")
                nal = data[at + 2 : at + 2 + size]
                if len(nal) != size or not size:
                    return None
                out += size.to_bytes(4, "big") + nal
                at += 2 + size
    except IndexError:
        return None
    return out


def _mismatch(first: _Part, part: _Part) -> str:
    if (part.codec, part.width, part.height) != (first.codec, first.width, first.height):
        return "different-picture"
    if part.audio_key != first.audio_key:
        return "different-sound"
    if part.extradata != first.extradata and (part.codec != "h264" or _parameter_sets(part.extradata) is None):
        return "different-header"
    return ""


def _us(value, base) -> int:
    return int(round(Fraction(value) * base / US))


def join(
    directory,
    final=None,
    cancel=lambda: False,
    max_s: float = JOIN_MAX_S,
    free=dvr.free_bytes,
    clock=time.monotonic,
    av=None,
) -> Result:
    """Join the parts of ``directory`` into ``final`` (the name the folder stands for). Never raises. A file instead of
    a folder = a record of the station's own recorder that was cut: crash_mp4.mend (status ``whole``: nothing to do)."""
    directory = Path(directory)
    if directory.suffix.lower() == ".mp4" and not directory.is_dir():
        began = clock()
        try:
            status, _ = crash_mp4.mend(directory, cancel, began + max_s, clock, free(directory.parent), av)
        except Exception as error:  # noqa: BLE001 - the cut file is as it was and plays
            return Result("failed", path=directory, reason=type(error).__name__, seconds=clock() - began)
        return Result(status, path=directory, seconds=clock() - began)
    final = Path(final) if final else final_path(directory)
    began = clock()
    try:
        if av is None:
            import av  # noqa: PLC0415 - PyAV only when a record is joined
        result = _join(av, directory, final, cancel, began + max_s, free, clock)
    except OSError as error:
        _remove(directory / JOINED)
        full = error.errno == errno.ENOSPC
        result = Result("no-space" if full else "failed", reason=type(error).__name__)
    except Exception as error:  # noqa: BLE001 - whatever went wrong, the parts are as they were
        _remove(directory / JOINED)
        result = Result("failed", reason=str(error) or type(error).__name__)
    result.seconds = clock() - began
    if not result.parts:
        result.parts = describe(directory)["parts"]
    return result


def _join(av, directory, final, cancel, deadline, free, clock) -> Result:
    _remove(directory / JOINED)  # what an interrupted join left
    entries = read_journal(directory)
    if not entries and any(
        p.suffix.lower() == ".mp4" and p.stem.isdigit() and _has_bytes(p) for p in directory.iterdir()
    ):
        return Result("failed", reason="no-journal")  # lost, or the disk does not read it: the parts stay
    journal = [item for item in entries if _has_bytes(item[1])]
    whole = []
    try:
        for number, path, start_us in journal:
            try:
                whole.append(_Part(av, number, path, start_us))
            except OSError:
                raise  # the disk does not read: that says nothing of the part, and nothing is removed
            except Exception:  # noqa: BLE001, S110 - cut by a crash, or its index was not read: it stays (clear)
                pass
        left_out = len(journal) - len(whole)
        if not whole:
            left_out = clear(directory)
            if not left_out:
                return Result("empty")
            return Result("failed", parts=left_out, left_out=left_out, reason="unreadable")
        if len(whole) == 1:
            # One part is the record as it is: it only moves to its name (no second copy, no time).
            part = whole[0]
            part.close()
            target = _place(part.path, final)
            return Result("done", path=target, parts=1, left_out=clear(directory))
        for part in whole[1:]:
            problem = _mismatch(whole[0], part)
            if problem:
                return Result("failed", parts=len(whole), left_out=left_out, reason=problem)
        need = sum(part.size for part in whole) + SPACE_MARGIN
        room = free(directory)
        if room is not None and room < need:
            return Result("no-space", parts=len(whole), left_out=left_out, reason=f"{room} < {need}")
        numbers = [item[0] for item in journal]
        written = _copy(av, directory / JOINED, whole, numbers, cancel, deadline, clock)
        if isinstance(written, str):
            _remove(directory / JOINED)
            return Result(written, parts=len(whole), left_out=left_out)
        frames, last_us, payload = written
        problem = _check(av, directory / JOINED, frames, last_us, payload)
        if problem:
            _remove(directory / JOINED)
            return Result("failed", parts=len(whole), left_out=left_out, reason=problem)
        newest = max(part.path.stat().st_mtime for part in whole)
    finally:
        for part in whole:
            part.close()
    # The file says when the flight was recorded, not when it was joined (the flight summary finds it by that).
    os.utime(directory / JOINED, (newest, newest))
    target = _place(directory / JOINED, final)
    left_out = clear(directory, [part.path for part in whole])
    return Result("done", path=target, parts=len(whole), left_out=left_out)


def _has_bytes(path: Path) -> bool:
    """False: empty or not there. A disk that does not say raises: a part is never taken for empty then."""
    try:
        return path.stat().st_size > 0
    except FileNotFoundError:
        return False


def _copy(av, target, whole, numbers, cancel, deadline, clock):
    """Copy the packets of the parts into ``target``. (frames, the last frame's time in µs, bytes of the packets) or
    the word of why it stopped."""
    first = whole[0]
    sets_of = {}
    out = av.open(str(target), "w", format="mp4")
    try:
        video = out.add_stream_from_template(first.video)
        audio = out.add_stream_from_template(first.audio) if first.audio is not None else None
        frames = payload = count = 0
        last_video = last_audio = last_us = -1
        for index, part in enumerate(whole):
            offset = part.start_us - first.start_us
            # The tail is cut only where the next part of the record follows at once (a part left out is a real hole).
            nxt = whole[index + 1] if index + 1 < len(whole) else None
            follows = nxt is not None and numbers.index(nxt.number) == numbers.index(part.number) + 1
            cut = nxt.start_us - part.start_us if follows else None
            sets = b""
            if part.extradata != first.extradata:
                sets = sets_of.setdefault(part.extradata, _parameter_sets(part.extradata))
            tail = False
            streams = [part.video] + ([part.audio] if part.audio is not None and audio is not None else [])
            zero_us = _us(part.zero, part.video.time_base)
            for packet in part.container.demux(*streams):
                count += 1
                if count % YIELD_EVERY == 0:
                    if cancel():
                        return "cancelled"
                    if clock() > deadline:
                        return "timeout"
                    time.sleep(0)  # the screen's thread goes first
                if packet.dts is None or packet.pts is None:
                    continue
                base = packet.stream.time_base
                at = _us(packet.pts, base) - zero_us
                if packet.stream is part.video:
                    if cut is not None and at >= cut - SEAM_US:
                        tail = True
                        continue
                    if tail:
                        return "failed"  # a frame shown before the cut is stored after it: the tail cannot be cut
                    pts = offset + at
                    dts = pts - _us(packet.pts - packet.dts, base)
                    if dts <= last_video:
                        return "failed"
                    last_video = dts
                    last_us = max(last_us, pts)
                    if sets and packet.is_keyframe:
                        key = av.Packet(sets + bytes(packet))
                        key.duration, key.is_keyframe, packet = packet.duration, True, key
                    frames += 1
                    packet.stream = video
                else:
                    length = _us(packet.duration or 0, base)
                    if cut is not None and at + length // 2 >= cut:
                        continue
                    pts = dts = offset + at
                    if dts <= last_audio or pts < 0:
                        continue  # a piece of sound at a seam that is already there
                    last_audio = dts
                    packet.stream = audio
                packet.time_base = US
                packet.pts, packet.dts = pts, dts
                if packet.duration:
                    packet.duration = _us(packet.duration, base)
                payload += packet.size
                out.mux(packet)
    finally:
        out.close()
    return frames, last_us, payload


def _check(av, path, frames, last_us, payload) -> str:
    """'' when the joined file opens and holds what went into it."""
    size = path.stat().st_size
    if size < payload or size > payload + max(8 * 1024 * 1024, payload // 20):
        return "size"
    with av.open(str(path)) as container:
        if not container.streams.video:
            return "no-video"
        video = container.streams.video[0]
        if video.frames and video.frames != frames:
            return "frames"
        length = (container.duration or 0) / 1_000_000
        if frames < 1 or abs(length - last_us / 1_000_000) > 1.0:
            return "length"
    return ""


class Background:
    """The thread that joins runs at Windows' background priority (processor and disk): a join never takes time from
    the flight screen. Elsewhere it does nothing."""

    def __enter__(self):
        self._set(0x00010000)  # THREAD_MODE_BACKGROUND_BEGIN
        return self

    def __exit__(self, *_):
        self._set(0x00020000)  # THREAD_MODE_BACKGROUND_END

    @staticmethod
    def _set(mode):
        if os.name != "nt":
            return
        try:
            import ctypes  # noqa: PLC0415

            kernel = ctypes.windll.kernel32
            kernel.GetCurrentThread.restype = ctypes.c_void_p
            kernel.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
            kernel.SetThreadPriority(kernel.GetCurrentThread(), mode)
        except Exception:  # noqa: BLE001 - the join still runs, only not in the background
            pass
