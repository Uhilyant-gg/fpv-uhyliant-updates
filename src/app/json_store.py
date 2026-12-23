"""The station's small files: read with a fallback, written whole or not at all.

One place for what every settings store did by itself: a new file is written next to the old one
(``<name>.tmp``) and then takes its place in one step (``os.replace``), so a power cut or a crash
never leaves half a JSON file behind; reading a missing, unreadable or broken file gives the
caller's default instead of an error. Writes of one file from several threads take turns (one lock
per file), so they never share the waiting ``.tmp`` file.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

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


def write_bytes_atomic(path, data: bytes, tmp=None) -> None:
    """Whole file or the old one. ``tmp`` names another waiting file (e.g. one per thread)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tmp) if tmp is not None else temp_path(path)
    with file_lock(path):
        tmp.write_bytes(data)
        _replace(tmp, path)


def write_text_atomic(path, text: str, encoding: str = "utf-8") -> None:
    """Whole file or the old one: a power cut never leaves half a file behind."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = temp_path(path)
    with file_lock(path):
        tmp.write_text(text, encoding=encoding)
        _replace(tmp, path)


def write_json_atomic(path, data: Any, **dumps) -> None:
    """``data`` as JSON, written whole; ``dumps`` go to ``json.dumps`` (indent, ensure_ascii, ...)."""
    write_text_atomic(path, json.dumps(data, **dumps))


def read_json(path, default: Any = None) -> Any:
    """The parsed file, or ``default`` when there is no path, no file, or it cannot be read or parsed."""
    if path is None:
        return default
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
