"""For the tests only (conftest.py here and in tools/): they never touch the station's real data of this computer.

2026-12-24: 150+ stray account folders were found in the owner's %LOCALAPPDATA%/FPV-Uhyliant, and its group-server.json was
rewritten by every test run: a runtime made with a registry in a temporary folder still took the other accounts' files from
the real one. Two walls: LOCALAPPDATA points to an empty temporary folder before any module of the station is imported (the
child processes of the tests inherit it), and any access to the real folder, however its path was found, is refused and
fails the test that did it: reading too (the owner's accounts.json was read by every test importing app_paths, and its
second copy then made next to it). Not seen here: Path.exists() alone (Python tells nobody), and Qt's own files - those go
elsewhere by main.make_application (UH_TEST_DATA)."""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

NAME = "FPV-Uhyliant"
# A pytest started by a test has the temporary folder in LOCALAPPDATA already: the first one told it the real folder.
REAL = Path(os.environ.get("UH_REAL_DATA") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / NAME)
ONE_PATH = {"open", "os.listdir", "os.scandir", "os.mkdir", "os.remove", "os.rmdir", "os.truncate", "os.chmod"}
ONE_PATH |= {"os.utime", "os.startfile", "sqlite3.connect", "shutil.rmtree"}
TWO_PATHS = {"os.rename", "os.link", "os.symlink"}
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
    if event in ONE_PATH:
        paths = args[:1]
    elif event in TWO_PATHS:
        paths = args[:2]
    else:
        return
    for path in paths:
        if inside(path):
            touched.append(f"{event} {path}")
            raise PermissionError(f"a test may not touch the station's real data: {path}")


def start() -> None:
    sys.addaudithook(_watch)
    if os.environ.get("UH_REAL_DATA"):
        return  # a pytest started by a test: already in a temporary folder
    os.environ["UH_REAL_DATA"] = str(REAL)
    folder = tempfile.mkdtemp(prefix="uh-test-data-")
    atexit.register(shutil.rmtree, folder, True)
    os.environ["LOCALAPPDATA"] = os.environ["UH_TEST_DATA"] = folder


def check() -> None:
    """After a test: the refusal above may have been swallowed by an «except OSError»."""
    found, touched[:] = list(touched), []
    assert not found, f"this test touched the station's real data: {found}"
