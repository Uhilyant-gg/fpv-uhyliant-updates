"""For the tests only (conftest.py here and in tools/): they never touch the station's real data of this computer.

2026-12-24: 150+ stray account folders were found in the owner's %LOCALAPPDATA%/FPV-Uhyliant, and its group-server.json was
rewritten by every test run: a runtime made with a registry in a temporary folder still took the other accounts' files from
the real one. Two walls: LOCALAPPDATA points to an empty temporary folder before any module of the station is imported (the
child processes of the tests inherit it), and a write into the real folder, however its path was found, is refused and
fails the test that did it."""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

NAME = "FPV-Uhyliant"
REAL = Path(os.environ.get("LOCALAPPDATA", Path.home())) / NAME
WRITES = {"os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.truncate", "sqlite3.connect", "shutil.rmtree"}
touched: list[str] = []
_real = os.path.normcase(os.path.abspath(REAL))


def inside(path) -> bool:
    if isinstance(path, int) or not path:
        return False
    try:
        path = os.path.normcase(os.path.abspath(os.fsdecode(path)))
    except (TypeError, ValueError):
        return False
    return path == _real or path.startswith(_real + os.sep)


def _watch(event, args):
    if event == "open":
        path, mode, flags = args
        if mode is not None and not set(str(mode)) & set("wax+"):
            return
        if mode is None and not (flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            return
        paths = (path,)
    elif event in WRITES:
        paths = args[:2] if event == "os.rename" else args[:1]
    else:
        return
    for path in paths:
        if inside(path):
            touched.append(f"{event} {path}")
            raise PermissionError(f"a test may not write into the station's real data: {path}")


def start() -> None:
    if os.environ.get("UH_TEST_DATA") and os.environ["UH_TEST_DATA"] == os.environ.get("LOCALAPPDATA"):
        return  # a pytest started by a test: already in the temporary folder
    folder = tempfile.mkdtemp(prefix="uh-test-data-")
    atexit.register(shutil.rmtree, folder, True)
    os.environ["LOCALAPPDATA"] = os.environ["UH_TEST_DATA"] = folder
    sys.addaudithook(_watch)


def check() -> None:
    """After a test: the refusal above may have been swallowed by an «except OSError»."""
    found, touched[:] = list(touched), []
    assert not found, f"this test wrote into the station's real data: {found}"
