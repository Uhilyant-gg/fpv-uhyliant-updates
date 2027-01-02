"""The station's small files: read with a fallback, written whole or not at all.

One place for what every settings store did by itself: a new file is written next to the old one
(``<name>.tmp``) and then takes its place in one step (``os.replace``), so a power cut or a crash
never leaves half a JSON file behind; reading a missing, unreadable or broken file gives the
caller's default instead of an error. Writes of one file from several threads take turns (one lock
per file), so they never share the waiting ``.tmp`` file.

The settings nobody can make again by a click (KEPT: accounts, the group, keys of cameras, connections, the pilot's own
settings) have a second copy, ``<name>.copy`` (audit 2.1.48, S12). Windows may keep a new file's content in memory for
seconds: a power cut then leaves it empty or full of zeros, and the station read that as «no settings». So:

- after every save the SAME content goes to the copy, flushed to the disk (fsync). That runs in a worker thread: on a
  slow disk it takes tens of milliseconds, and saves come from the screen's thread, also in flight;
- the copy is never an older version kept on purpose: what the station deleted (an account, a key) is gone from both;
- a damaged file is set aside as ``<name>.damaged-<time>``, the copy takes its place, and ``notice()`` says so;
- a file that is not there is «deleted», never damaged: its copy goes too.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

# The kept settings (see the top) and what the pilot reads about each.
KEPT = {
    'accounts.json': 'акаунти',
    'group-server.json': 'група',
    'wireguard-peers.json': 'камери у WireGuard',
    'wireguard-group-peers.json': 'камери групи у WireGuard',
    'wireguard-group.json': 'підключення до групи',
    'wireguard-lobby.json': 'код групи',
    'connections.json': 'підключення камер',
    'video-presets.json': 'якість відео',
    'fc-link.json': 'польотник',
    'camera-audio.json': 'звук',
    'osd-logo.json': 'логотип OSD',
    'osd-presets.json': 'розкладка OSD',
    'extra-windows.json': 'вікна',
    'controller-profiles.json': 'калібрування пульта',
    'controller-actions.json': 'кнопки пульта',
    'map-marks.json': 'мітки на мапі',
    'presets.json': 'пресети',
    'pairing-trust.json': 'довірені камери',
    'ui-preferences.json': 'налаштування станції',
}
SEALED = '.json.keys'  # group_server.SealedKeys: it reads and mends its file itself (only it can tell a good one)
COPY = '.copy'
KEEP_DAMAGED = 3

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def file_lock(path) -> threading.Lock:
    """The one lock of this file in this process (the same for every spelling of its path)."""
    key = os.path.normcase(os.path.abspath(str(path)))
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = threading.Lock()
        return lock


def temp_path(path: Path) -> Path:
    """Where the new content waits before it takes the file's place."""
    return path.with_name(path.name + ".tmp")


# A reader that has the file open for a moment makes Windows refuse the replace (WinError 5 / 32), and the save was
# lost with an error few callers caught; a writer in the middle of a replace makes a read fail the same way (audit
# 2.1.48, S13: 36 of 845 writes and 73 of 3314 reads in the worst-case loop). Both are tried again a few times, for a
# few milliseconds in all: short enough for the screen's thread.
RETRIES = 4
RETRY_S = 0.004


def _replace(tmp, path) -> None:
    for left in range(RETRIES, -1, -1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if left == 0:
                raise
            time.sleep(RETRY_S)


def _drop(tmp) -> None:
    """A waiting file that did not get into place is not left behind."""
    try:
        Path(tmp).unlink(missing_ok=True)
    except OSError:
        pass


def write_bytes_atomic(path, data: bytes, tmp=None, new_folder: bool = True) -> None:
    """Whole file or the old one. ``tmp`` names another waiting file (e.g. one per thread). Without ``new_folder`` a folder
    deleted meanwhile is not made again. What does not get into place (a read-only file) leaves no waiting file."""
    path = Path(path)
    if new_folder:
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tmp) if tmp is not None else temp_path(path)
    with file_lock(path):
        try:
            tmp.write_bytes(data)
            _replace(tmp, path)
        except BaseException:
            _drop(tmp)
            raise
        _copy_later(path, data)


def write_text_atomic(path, text: str, encoding: str = "utf-8") -> None:
    """Whole file or the old one: a power cut never leaves half a file behind."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = temp_path(path)
    with file_lock(path):
        try:
            tmp.write_text(text, encoding=encoding)
            _replace(tmp, path)
        except BaseException:  # a text that cannot be encoded too
            _drop(tmp)
            raise
        if kept(path):
            # The bytes a text file gets on this system, not the new file read back: that was on the screen's thread, and a
            # PC busy with its start held the screen 3.2 s there (2.1.54-rc10).
            _copy_later(path, text.replace("\n", os.linesep).encode(encoding))


def write_json_atomic(path, data: Any, **dumps) -> None:
    """``data`` as JSON, written whole; ``dumps`` go to ``json.dumps`` (indent, ensure_ascii, ...)."""
    write_text_atomic(path, json.dumps(data, **dumps))


def read_json(path, default: Any = None) -> Any:
    """The parsed file, or ``default`` when there is no path, no file, or it cannot be read or parsed."""
    if path is None:
        return default
    mend(path)
    for left in range(RETRIES, -1, -1):
        try:
            with file_lock(path):  # never while this program itself puts the new file in place
                text = Path(path).read_text(encoding="utf-8")
            return json.loads(text)
        except PermissionError:
            # Windows, while another thread puts the new file in place: for a moment it «cannot be opened». That
            # used to be read as «no file» and the caller went on with empty settings (audit 2.1.48, S13).
            if left == 0:
                return default
            time.sleep(RETRY_S)
        except (OSError, ValueError):
            return default
    return default


def read_json_dict(path) -> dict:
    """The parsed file when it holds a JSON object, else an empty dict."""
    data = read_json(path)
    return data if isinstance(data, dict) else {}


# --- the second copy of the kept settings (audit 2.1.48, S12) --------------------------------------------------------
_COPIES = threading.Condition()
_waiting: dict[str, tuple[Path, bytes]] = {}  # the newest content of each file whose copy is still to be made
_copying = False
_worker = None
_checked: set[str] = set()  # the files looked at since this start
_put_back: list[tuple[str, bool]] = []  # (what it held, was there a good copy) of this session, for the pilot


def kept(path) -> bool:
    name = Path(path).name
    return name in KEPT or name.endswith(SEALED)


def copy_path(path) -> Path:
    path = Path(path)
    return path.with_name(path.name + COPY)


def _key(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _parses(data: bytes) -> bool:
    try:
        json.loads(data.decode('utf-8'))
        return True
    except ValueError:
        return False


def _copy_later(path: Path, data: bytes) -> None:
    """The copy gets this content soon, in the worker's thread. Under the file's lock, so the newest save is last."""
    global _worker
    if not kept(path):
        return
    with _COPIES:
        _checked.add(_key(path))
        _waiting[_key(path)] = (path, data)
        if _worker is None:
            from gui_offload import Worker

            _worker = Worker('settings-copies')
    _worker.submit(_make_copies)


def _make_copies() -> None:
    global _copying
    while True:
        with _COPIES:
            if not _waiting:
                _copying = False
                _COPIES.notify_all()
                return
            _copying = True
            _, (path, data) = _waiting.popitem()
        try:
            _make_copy(path, data)
        except OSError as error:  # a full disk, a folder that is gone: the file itself is written, the old copy stays
            logging.getLogger(__name__).warning('no copy of %s: %s', path.name, error)


def _make_copy(path: Path, data: bytes) -> None:
    copy = copy_path(path)
    tmp = temp_path(copy)
    if not path.parent.is_dir():
        return
    with open(tmp, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    with file_lock(path):
        if path.exists() and _key(path) not in _waiting:
            _replace(tmp, copy)
        else:
            tmp.unlink(missing_ok=True)  # deleted meanwhile, or a newer content waits already


def settle(timeout: float = 2.0) -> bool:
    """Wait until every copy is made (the station quits); False when the disk did not manage in time."""
    with _COPIES:
        return _COPIES.wait_for(lambda: not _waiting and not _copying, timeout)


def mend(path) -> None:
    """Before a kept settings file is read: a damaged one gets its last good content back. Costs one small read at the
    first look after the start, and nothing later: this program itself writes whole files only."""
    path = Path(path)
    if not kept(path) or _key(path) in _checked or path.suffix != '.json':
        return
    with file_lock(path):
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            for old in (copy_path(path), temp_path(copy_path(path))):
                try:
                    old.unlink(missing_ok=True)  # deleted on purpose: nothing of it may come back later
                except OSError:
                    pass
            return
        except OSError:
            return  # busy or locked is not damaged: looked at again at the next read
        copy = copy_path(path)
        try:
            second = copy.read_bytes()
        except OSError:
            second = None
        if _parses(data):
            if second != data:
                _copy_later(path, data)  # the station ended before the copy was made, or another version wrote it
            _checked.add(_key(path))
            return
        good = second is not None and _parses(second)
        # Without a good copy the damaged file stays where it is too: its reader answers as it always did.
        if not set_aside(path, move=good):
            return
        if good:
            try:
                tmp = temp_path(path)
                tmp.write_bytes(second)
                _replace(tmp, path)
            except OSError:
                return
        _checked.add(_key(path))
    tell(path, good)


def set_aside(path, move: bool = True) -> bool:
    """The damaged file is kept as ``<name>.damaged-<time>`` (the newest KEEP_DAMAGED), never overwritten unseen."""
    path = Path(path)
    aside = path.with_name(f'{path.name}.damaged-{time.strftime("%Y%m%d-%H%M%S")}')
    try:
        if move:
            _replace(path, aside)
        else:
            data = path.read_bytes()
            kept_ones = sorted(path.parent.glob(path.name + '.damaged-*'))
            if not kept_ones or kept_ones[-1].read_bytes() != data:  # the same damage at every start: kept once
                aside.write_bytes(data)
    except OSError:
        return False
    for old in sorted(path.parent.glob(path.name + '.damaged-*'))[:-KEEP_DAMAGED]:
        try:
            old.unlink()
        except OSError:
            pass
    return True


def tell(path, good: bool) -> None:
    """A damaged file was found: into the log (job_faults) and, once, to the pilot (notice)."""
    import job_faults

    path = Path(path)

    _put_back.append((KEPT.get(path.name, 'ключі групи'), good))
    text = f'{path.name} was damaged: ' + ('its copy took its place' if good else 'there is no good copy')
    job_faults.note('settings', RuntimeError(text))


def notice() -> str:
    """What the pilot is told once at the start ('' = every file was whole)."""
    back = [label for label, good in _put_back if good]
    lost = [label for label, good in _put_back if not good]
    out = []
    if back:
        out.append(f'Файл налаштувань було пошкоджено ({", ".join(back)}). Станція повернула останню копію.')
    if lost:
        out.append(
            f'Файл налаштувань пошкоджено, а копію не знайдено ({", ".join(lost)}). Перевірте ці налаштування перед польотом.'
        )
    return ' '.join(out)


def forget_session() -> None:
    """The tests: as if the station was started again."""
    _checked.clear()
    _put_back.clear()
