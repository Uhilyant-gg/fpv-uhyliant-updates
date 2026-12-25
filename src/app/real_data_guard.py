"""For the tests only (conftest.py here and in tools/): they never touch the station's real data of this computer.

2026-12-24: 150+ stray account folders were found in the owner's %LOCALAPPDATA%/FPV-Uhyliant, and its group-server.json was
rewritten by every test run: a runtime made with a registry in a temporary folder still took the other accounts' files from
the real one. Two walls: LOCALAPPDATA points to an empty temporary folder before any module of the station is imported (the
child processes of the tests inherit it), and any access to the real folder, however its path was found, is refused and
fails the test that did it: reading too (the owner's accounts.json was read by every test importing app_paths, and its
second copy then made next to it). Not seen here: Path.exists() alone (Python tells nobody), and Qt's own files - those go
elsewhere by main.make_application (UH_TEST_DATA).

2026-12-25: tests that start the whole station also made empty flights in the owner's «Documents → FPV Uhyliant». The
station's folders in Documents and Videos are guarded the same way; in a test the station takes them, and the pilot's
settings (Windows' registry), from UH_TEST_DATA (app_paths.user_folder and settings)."""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

NAME = "FPV-Uhyliant"
PILOT_NAME = "FPV Uhyliant"  # the station's folder in the pilot's Documents and Videos
# A pytest started by a test has the temporary folder in LOCALAPPDATA already: the first one told it the real folder.
REAL = Path(os.environ.get("UH_REAL_DATA") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / NAME)
ONE_PATH = {"open", "os.listdir", "os.scandir", "os.mkdir", "os.remove", "os.rmdir", "os.truncate", "os.chmod"}
ONE_PATH |= {"os.utime", "os.startfile", "sqlite3.connect", "shutil.rmtree"}
TWO_PATHS = {"os.rename", "os.link", "os.symlink"}
touched: list[str] = []
_real = os.path.normcase(os.path.abspath(REAL))


def _pilot_folders() -> tuple[str, ...]:
    """The station's folders in the real Documents and Videos (Windows' registry knows them moved, e.g. to OneDrive)."""
    home = Path.home()
    found = {"Personal": home / "Documents", "My Video": home / "Videos"}
    if sys.platform == "win32":
        import winreg

        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        for name in found:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
                    found[name] = Path(os.path.expandvars(winreg.QueryValueEx(opened, name)[0]))
            except OSError:
                pass
    return tuple(os.path.normcase(os.path.abspath(path / PILOT_NAME)) for path in found.values())


_pilots = _pilot_folders()


def inside(path) -> bool:
    if isinstance(path, int) or not path:
        return False
    try:
        path = os.path.normcase(os.path.abspath(os.fsdecode(path)))
    except (TypeError, ValueError):
        return False
    return any(path == real or path.startswith(real + os.sep) for real in (_real, *_pilots))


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
