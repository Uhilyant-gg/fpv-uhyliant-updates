"""Opening the station's local database so that damage never stops the start (audit 2.1.48, S2 + S3).

``open_checked(path, ready)`` returns how the file was found:

- ``ok`` — healthy, as it was;
- ``new`` — there was none and no copy either (the first start in this folder);
- ``restored`` — it was missing, empty or damaged, and the last good copy (``<name>.good``) took its place;
- ``empty`` — it was damaged and there is no good copy: the station starts with an empty one.

A damaged file is never deleted: it is set aside as ``<name>.damaged-<time>`` (the newest KEEP_DAMAGED are kept).
Whenever the state is not ``ok`` the mark ``<name>.unsynced`` is left beside the file: until the cloud sync has seen it
(cloud_station.StationData.trusted_state) what this file lacks is never told to the cloud as the pilot's deletion.
``save_good`` is called after a healthy start, off the screen's thread.
"""

from __future__ import annotations

import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

KEEP_DAMAGED = 3
RESTORED_TEXT = (
    'Файл зі списком камер на цьому комп’ютері зник або був пошкоджений. Станція повернула останню справну копію. '
    'Камери, додані після неї, повернуться з хмарного акаунта самі, щойно буде інтернет. Пошкоджений файл збережено.'
)
EMPTY_TEXT = (
    'Файл зі списком камер на цьому комп’ютері був пошкоджений, а справної копії немає. Камери повернуться з хмарного '
    'акаунта самі, щойно буде інтернет; без акаунта їх треба додати знову. Пошкоджений файл збережено.'
)


def notice(state: str) -> str:
    """What the pilot is told, once, about the state open_checked returned ('' = nothing to say)."""
    return {'restored': RESTORED_TEXT, 'empty': EMPTY_TEXT}.get(state, '')


def good_path(path) -> Path:
    return Path(str(path) + '.good')


def mark_path(path) -> Path:
    return Path(str(path) + '.unsynced')


def healthy(path) -> bool:
    """True when SQLite itself finds the file whole (a cut, zero-filled or foreign file is not)."""
    try:
        with closing(sqlite3.connect(path, timeout=2)) as db:
            row = db.execute('PRAGMA quick_check').fetchone()
        return bool(row) and row[0] == 'ok'
    except (sqlite3.Error, OSError):
        return False


def _present(path) -> bool:
    try:
        return Path(path).stat().st_size > 0
    except OSError:
        return False


def set_aside(path, now=None) -> bool:
    """Move the damaged file (and SQLite's side files) out of the way; False when Windows does not let go of it."""
    path = Path(path)
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(time.time() if now is None else now))
    moved = True
    for suffix in ('', '-journal', '-wal', '-shm'):
        source = Path(str(path) + suffix)
        if not source.exists():
            continue
        try:
            os.replace(source, Path(str(path) + '.damaged-' + stamp + suffix))
        except OSError:
            try:
                source.unlink()
            except OSError:
                moved = moved and bool(suffix)  # only the main file decides
    try:
        old = sorted(p for p in path.parent.glob(path.name + '.damaged-*') if p.name.count('-') == 2)
        for extra in old[:-KEEP_DAMAGED]:
            for suffix in ('', '-journal', '-wal', '-shm'):
                Path(str(extra) + suffix).unlink(missing_ok=True)
    except OSError:
        pass
    return moved and not path.exists()


def _copy(source, target) -> bool:
    """A consistent copy through SQLite itself, put in place in one step."""
    tmp = Path(str(target) + '.tmp')
    try:
        tmp.unlink(missing_ok=True)
        with closing(sqlite3.connect(source, timeout=2)) as src, closing(sqlite3.connect(tmp)) as dst:
            src.backup(dst)
        if not healthy(tmp):
            raise sqlite3.DatabaseError('copy is not whole')
        os.replace(tmp, target)
        return True
    except (sqlite3.Error, OSError):
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def save_good(path) -> bool:
    """Keep the present, healthy file as the last good copy."""
    return healthy(path) and _copy(path, good_path(path))


def _try(ready) -> bool:
    try:
        ready()
        return True
    except (sqlite3.Error, OSError):
        return False


def _remove(path) -> None:
    for suffix in ('', '-journal', '-wal', '-shm'):
        try:
            Path(str(path) + suffix).unlink(missing_ok=True)
        except OSError:
            pass


def open_checked(path, ready) -> tuple:
    """(state, the path to work with). ``ready(path)`` makes the tables and reads them; it may raise on a bad file.

    The path differs from ``path`` only when a damaged file can be neither moved nor deleted (another program holds
    it): the station then works in ``<name>.session`` for this run instead of not starting."""
    original = path = Path(path)
    existed = _present(path)
    if existed and healthy(path) and _try(lambda: ready(path)):
        return 'ok', path
    if path.exists() and not set_aside(path):
        path = Path(str(original) + '.session')
        _remove(path)
    good = good_path(original)
    if _present(good) and healthy(good) and _copy(good, path) and _try(lambda: ready(path)):
        state = 'restored'
    else:
        _remove(path)  # a copy that did not open
        ready(path)
        state = 'empty' if existed else 'new'
    try:
        mark_path(original).write_text(state, encoding='ascii')
    except OSError:
        pass
    return state, path


def unsynced(path) -> bool:
    return mark_path(path).exists()


def synced(path) -> None:
    try:
        mark_path(path).unlink(missing_ok=True)
    except OSError:
        pass
