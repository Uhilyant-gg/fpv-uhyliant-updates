"""A folder the pilot chose (a plain path or a file:// URL from a folder dialog) as a path of this system."""

from __future__ import annotations

import ntpath
import os
import re
from pathlib import Path
from urllib.parse import unquote

from PySide6.QtCore import QUrl

_DRIVE = re.compile(r"^/*([A-Za-z]:[\\/].*)$")


def local_path(value, windows: bool | None = None) -> str:
    """Plain path in this system's spelling ('C:\\\\Users\\\\...' on Windows); '' for nothing."""
    windows = os.name == "nt" if windows is None else windows
    text = str(value or "").strip()
    if not text:
        return ""
    if text.lower().startswith("file:"):
        url = QUrl(text)
        path = url.toLocalFile() if url.isValid() and url.isLocalFile() else ""
        if not path or (windows and not _DRIVE.match(path) and not path.startswith("//")):
            # A hand-made 'file://C:\\folder' is not a valid URL: take what follows the scheme.
            rest = unquote(text[5:])
            drive = _DRIVE.match(rest)
            path = drive.group(1) if drive else "/" + rest.lstrip("/")
        text = path
    drive = _DRIVE.match(text) if windows else None
    if drive:
        text = drive.group(1)
    return ntpath.normpath(text) if windows else str(Path(text))
