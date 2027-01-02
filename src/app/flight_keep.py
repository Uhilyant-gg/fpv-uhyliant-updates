"""Which flights stay in the black box folder: KEEP_BYTES in all (audit 2026-12-31, finding 7).

Up to 2.1.54 the newest 200 flights stayed. On the owner's PC 183 of them were bench runs without ARM: they pushed real
flights out. Now, over the limit, runs in which the motors were known to stay off go first, the oldest first; then the oldest
flights with ARM and those where nobody knows (no telemetry, CRSF does not tell it). Never the flight that runs, one written to in
the last hour (its summary may be on the screen, another station may fly), nor a folder with somebody's own files in it, nor one
that is a link to another place: what is behind it is neither counted nor touched.

Which flight is older is not asked of its folder's name alone: a PC whose clock went back named the newest flight as the oldest,
and it was deleted. ORDER_FILE holds the flights in the order they came. Nothing here runs on the screen's thread.
Two stations may trim one folder at once: what is there is looked at anew before every deletion.
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import stat
import threading
import time
from pathlib import Path

import camera_logs
import flight_recorder
from flight_files import HEADER
from folder_asks import folder_key
from json_store import read_json_dict, write_json_atomic

KEEP_BYTES = 2 * 1024**3  # decided 2027-01-01
ORDER_FILE = "order.json"  # {"flights": [[folder's name, armed or null = not looked yet], ...]}, the oldest first
NAME = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}")
GOING = "~removing "
WRITTEN_S = 3600.0
WRITING_S = 10.0  # a flight that runs gets a line every second
SILENT_MOST = 20  # s without a word of ARM; of the owner's 172 bench runs 141 have less
# Not here on purpose: link_recorder.FILE (up to 200 MB, a test day's tool somebody switched on). Like a film of the pilot's it
# is not counted and keeps its flight: ten of them would push every real flight out.
OWN = (HEADER, "seconds.jsonl", "events.jsonl", "summary.json", "Підсумок.txt", "recorder-errors.txt")
OWN += (flight_recorder.FILE, flight_recorder.CHART, "desktop.ini", "Thumbs.db")  # the last two are Windows's
OWN_NAMES = frozenset(OWN) | {name + ".tmp" for name in OWN}  # .tmp: being put in place (json_store)

_turn = threading.Lock()  # the thread of the flight before may still be at it
_mine: dict[
    str, float
] = {}  # this process's own flights: folder -> time.monotonic() of the end (the PC's clock may jump)

_cut: dict = {}  # this process's flights that went to a spare folder: their own folder -> cut()

_flying: set[str] = set()  # this process's flights between begun() and closed(), by their own folder


def begun(folder):
    """This station writes the flight from now on, also when its journal goes on in the spare folder."""
    _flying.add(folder_key(folder))


def closed(folder):
    """The files of its end are written (or nobody waits for them any more)."""
    _flying.discard(folder_key(folder))


def elsewhere(folder, cut):
    """``cut()``: the whole flight is in a spare folder and here is a part of it: not a flight of its own."""
    _cut[folder_key(folder)] = cut


def _whole(folder) -> bool:
    cut = _cut.get(folder_key(folder))
    return cut is None or not cut()


def ended(folder):
    """A flight of this station ended now."""
    _mine[folder_key(folder)] = time.monotonic()


def flights(root) -> list[Path]:
    """The flight folders this station wrote, by name. Never anything else in the folder."""
    try:
        here = (p for p in Path(root).iterdir() if NAME.match(p.name) and _whole(p))
        return sorted(p for p in here if p.is_dir() and (p / HEADER).exists())
    except OSError:
        return []


def _own(path: Path) -> bool:
    """Written by the station; anything else is somebody's own file, however like its name is."""
    if path.name == flight_recorder.CAMERA_LOGS:
        return camera_logs.own(path)
    return path.name in OWN_NAMES and not flight_recorder.is_link(path) and not path.is_dir()


def size(folder: Path) -> int:
    """The station's own files only: a film the pilot put there is no reason to delete flights."""
    try:
        return sum(flight_recorder._size(path) for path in folder.iterdir() if _own(path))
    except OSError:
        return 0


def was_armed(folder: Path) -> bool | None:
    """False only when the controller said «off» all along: a flight where nobody knows stays longer. Telemetry that died
    on the ground before the ARM left a few «off» and then nothing; so did a link lost at the end. None: it is gone."""
    told_off, silent, lost = False, 0, False
    try:
        if (folder / "events.jsonl").exists() and b'"armed"' in (folder / "events.jsonl").read_bytes():
            return True
        with open(folder / "seconds.jsonl", "rb") as file:
            for line in file:  # one a second
                if b'"armed": true' in line:
                    return True
                if b'"armed": false' in line:
                    told_off, silent, lost = True, 0, False
                else:
                    silent += 1
                    lost = lost or b'"lost": true' in line or b'"fcOk": false' in line
                    if silent > SILENT_MOST:
                        return True
    except OSError:
        return True if folder.exists() else None
    return lost or not told_off


def _read_order(root: Path) -> list:
    try:
        said = read_json_dict(root / ORDER_FILE).get("flights")
    except Exception:  # noqa: BLE001 - whatever is in the file (json raises RecursionError too), the names are left
        return []
    return said if isinstance(said, list) else []


def _in_order(root: Path, newest: Path | None):
    """[(folder, armed or None)], the oldest first. Flights not seen before are newer than all that were."""
    here = {p.name: p for p in flights(root) if not flight_recorder.is_link(p)}
    known = {}
    for entry in _read_order(root):
        if isinstance(entry, list) and len(entry) == 2 and isinstance(entry[0], str) and entry[0] in here:
            known[entry[0]] = entry[1] if isinstance(entry[1], bool) else None
    new = [name for name in here if name not in known]
    if newest is not None and newest.name in new:
        new.remove(newest.name)
        new.append(newest.name)
    return [(here[name], known.get(name)) for name in [*known, *new]]


def _write_order(root: Path, order):
    entries = [[folder.name, armed] for folder, armed in order]
    if len(entries) < 2 or _read_order(root) == entries:
        return  # one flight has no order
    try:
        write_json_atomic(root / ORDER_FILE, {"flights": entries}, ensure_ascii=False, indent=0)
    except (OSError, ValueError):
        pass  # a full disk, a name that is no text: the names tell the order


def _lately(folder: Path) -> bool:
    """Written to in the last hour (or it cannot be told)."""
    mine = _mine.get(folder_key(folder))
    if mine is not None and time.monotonic() - mine < WRITTEN_S:
        return True
    try:
        return abs(time.time() - max(f.lstat().st_mtime for f in folder.iterdir())) < WRITTEN_S
    except (OSError, ValueError):
        return True


def being_written(folder) -> bool:
    """A station, this one or another, writes this flight now: its last second is fresh, or (Windows) the file is open for
    writing. Who only reads it (an antivirus, a cloud's sync) writes nothing, and a folder without rights tells nothing."""
    if folder_key(folder) in _flying:
        return True
    seconds = Path(folder) / "seconds.jsonl"
    try:
        if abs(time.time() - seconds.stat().st_mtime) < WRITING_S:
            return True
    except OSError:
        return False
    return os.name == "nt" and not _opens(seconds, writers=False) and _opens(seconds, writers=True)


_READ, _SHARE_READ, _SHARE_WRITE, _SHARE_DELETE, _OPEN_EXISTING = 0x80000000, 1, 2, 4, 3
_NO_HANDLE = ctypes.c_void_p(-1).value


def _opens(path: Path, writers: bool) -> bool:
    """Windows opens the file for reading; without ``writers`` only while nobody has it open for writing. One that opens
    with them and not without them has a writer; one that opens neither way is somebody's who shares nothing: no station's."""
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, *(wintypes.DWORD,) * 2, wintypes.LPVOID, *(wintypes.DWORD,) * 2)
    kernel.CreateFileW.argtypes += (wintypes.HANDLE,)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    share = _SHARE_READ | _SHARE_DELETE | (_SHARE_WRITE if writers else 0)
    handle = kernel.CreateFileW(str(path), _READ, share, None, _OPEN_EXISTING, 0, None)
    if handle == _NO_HANDLE:
        return False
    kernel.CloseHandle(handle)
    return True


def _read_only(path: Path) -> bool:
    return path.is_file() and not path.stat().st_mode & stat.S_IWRITE


def _stays(folder: Path) -> bool:
    """A file made read-only is somebody's wish to keep it: the whole flight stays."""
    try:
        return (
            flight_recorder.is_link(folder)
            or _lately(folder)
            or not all(_own(path) for path in folder.iterdir())
            or any(_read_only(path) for path in (*folder.iterdir(), *(folder / flight_recorder.CAMERA_LOGS).glob("*")))
        )
    except OSError:
        return True


HELD_S = 0.5  # the list of flights is read at the same moment: each of its files is open for an instant


def _remove(folder: Path) -> bool:
    """All of it or nothing: Windows does not rename a folder with an open file, while a deletion takes what it can."""
    going = folder.with_name(GOING + folder.name)
    try:
        folder.rename(going)
    except OSError:
        return False
    shutil.rmtree(going, onerror=_read_only_too)
    return True


def _read_only_too(remove, path, _error):
    """Windows deletes no read-only file; what does not go even so is tried again after the next flight."""
    try:
        if remove in (os.unlink, os.rmdir) and not flight_recorder.is_link(Path(path)):
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            remove(path)
    except OSError:
        pass


def _end_deletions(root: Path):
    """Those that did not end (the station was closed, a file was open) are tried again."""
    for folder in root.iterdir():
        if folder.name.startswith(GOING) and NAME.match(folder.name[len(GOING) :]):
            if not flight_recorder.is_link(folder):
                shutil.rmtree(folder, onerror=_read_only_too)


def _here(root: Path, order):
    """Those of ``order`` that are still there. Raises when the folder gives no list: nothing may be concluded then."""
    names = {p.name for p in root.iterdir()}
    return [entry for entry in order if entry[0].name in names]


def tidy(
    root, newest: Path | None = None, running=lambda: None, cap: int | None = None, went: list | None = None
) -> list[Path]:
    """After a flight. ``newest``: the one that just ended; ``running``: () -> the folder of the flight that runs now (it
    may begin meanwhile). The flights that stay, the oldest first; into ``went`` those that are gone. Nothing is done ([])
    while an earlier trimming is still at it: a disk that hangs must not gather threads."""
    if not _turn.acquire(blocking=False):
        return []
    try:
        return _tidy(Path(root), newest, running, KEEP_BYTES if cap is None else cap, [] if went is None else went)
    except OSError:
        return []  # the disk is gone
    finally:
        _turn.release()


def _tidy(root, newest, running, cap, went):
    _end_deletions(root)
    seen = order = _in_order(root, newest)
    # Not ended yet: its place in the order and its ARM are told after its end.
    open_yet = {f for f, _ in order if not (f / "summary.json").exists() and _lately(f)}
    sizes = {folder: size(folder) for folder, _ in order}
    if sum(sizes.values()) > cap:
        order = [(folder, was_armed(folder) if armed is None else armed) for folder, armed in order]
        passed = set()
        for folder, _ in sorted(order, key=lambda entry: entry[1] is not False):  # keeps the order inside both kinds
            order = _here(root, order)  # another station may trim too: what it took is not taken twice
            there = {f for f, _ in order}
            if sum(sizes[f] for f in there - passed) <= cap:
                break
            if folder in there and folder != newest:
                until = time.monotonic() + HELD_S
                # Asked anew before every try: somebody may lock the flight meanwhile.
                while folder != running() and not _stays(folder) and not _remove(folder) and time.monotonic() < until:
                    time.sleep(0.02)
            # One that stays or is held open counts as gone: over the limit for a while, no other flight pays for it.
            passed.add(folder)
        order = _here(root, order)
    stay = {folder for folder, _ in order}
    went += [folder for folder, _ in seen if folder not in stay]
    _write_order(root, [entry for entry in order if entry[0] not in open_yet])
    return [folder for folder, _ in order]
