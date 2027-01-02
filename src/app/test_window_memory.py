"""The station's window opens as the pilot left it: display, mode, size and place (owner, 2026-12-08)."""

import os
import subprocess
import sys
from pathlib import Path

import window_memory as wm


def test_a_place_that_fits_is_kept_and_one_that_does_not_is_moved_in():
    area = (0, 0, 1920, 1040)
    assert wm.fit((100, 50, 1200, 700), area) == (100, 50, 1200, 700)
    assert wm.fit((1500, 600, 1200, 700), area) == (720, 340, 1200, 700), "moved in, size kept"
    # From a bigger display: 80 % of this one, centred.
    assert wm.fit((0, 0, 2560, 1400), area) == (192, 104, 1536, 832)
    # Another display left of the main one (negative coordinates).
    assert wm.fit((-1800, 100, 1200, 700), (-1920, 0, 1920, 1040)) == (-1800, 100, 1200, 700)
    assert wm.fit(None, area) == (192, 104, 1536, 832)


def test_what_was_written_is_read_back(tmp_path):
    path = tmp_path / "window.ini"
    assert wm.read(path)["mode"] == wm.FULL, "nothing saved: the whole screen (owner decision)"
    wm.write(path, {"mode": wm.WINDOWED, "screen": "DISPLAY2", "rect": (10, 20, 1000, 600)})
    assert wm.read(path) == {"mode": wm.WINDOWED, "screen": "DISPLAY2", "rect": (10, 20, 1000, 600)}
    # The station before 2.0.65 kept only «fullScreen=false»: maximised.
    old = tmp_path / "old.ini"
    old.write_text("[window]\nfullScreen=false\n", encoding="utf-8")
    assert wm.read(old)["mode"] == wm.MAXIMIZED


SCRIPT = r"""
import sys, time
from pathlib import Path
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication, QWindow
import window_memory as wm

app = QGuiApplication(sys.argv)
path = Path(sys.argv[1])

def pump(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)

win = QWindow()
assert wm.restore(win, path) == wm.FULL
memory = wm.WindowMemory(win, path, delay_ms=50)
win.showNormal(); pump()
g = win.screen().availableGeometry()
win.setGeometry(QRect(g.x() + 40, g.y() + 30, 700, 450)); pump()
memory.save()
saved = wm.read(path)
assert saved["mode"] == wm.WINDOWED and saved["rect"][2:] == (700, 450), saved
win.close()

again = QWindow()  # «the station started again»
assert wm.restore(again, path) == wm.WINDOWED
pump()
r = again.geometry()
assert (r.width(), r.height()) == (700, 450), (r.width(), r.height())
print("ok", flush=True)
import os; os._exit(0)
"""


def test_the_window_comes_back_after_a_restart(tmp_path):
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(tmp_path / "window.ini")],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]


BACK = r"""
import sys, time
from pathlib import Path
from PySide6.QtGui import QGuiApplication, QWindow
import window_memory as wm

app = QGuiApplication(sys.argv)
V = QWindow.Visibility

def pump(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)

first, second = app.screens()
for mode, seen in ((wm.FULL, V.FullScreen), (wm.MAXIMIZED, V.Maximized)):
    path = Path(sys.argv[1]) / (mode + ".ini")
    wm.write(path, {"mode": mode, "screen": second.name(), "rect": None})
    win = QWindow(); win.showMaximized()  # Main.qml opens on the main display first
    wm.restore(win, path)
    memory = wm.WindowMemory(win, path, delay_ms=50)
    pump()
    assert win.screen().name() == second.name() and win.visibility() == seen, (mode, win.screen().name(), win.visibility())
    for bad in ("the button", "the other display"):
        win.showMinimized(); pump()
        if bad == "the other display":  # what Windows did on the bench
            win.setScreen(first); win.setGeometry(first.availableGeometry())
        win.showNormal(); pump(0.5)
        assert win.screen().name() == second.name() and win.visibility() == seen, (mode, bad, win.screen().name(), win.visibility())
        assert wm.read(path)["screen"] == second.name() and wm.read(path)["mode"] == mode, wm.read(path)
    # The pilot's own change is not a minimise: it stays.
    win.showNormal(); pump()
    assert win.visibility() == V.Windowed
    win.close()
print("ok", flush=True)
import os
if sys.platform == "win32":
    # os._exit still runs every library's own farewell, and with two offscreen displays Qt's crashed in it now and then
    # (0xC0000005 after «ok», CI 2026-12-25, job 160034018757; 4 of 20 here). Nothing is left to look at: end at once.
    import ctypes
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.TerminateProcess(ctypes.c_void_p(k.GetCurrentProcess()), 0)
os._exit(0)
"""


def test_a_minimised_window_comes_back_as_it_was_on_the_same_display(tmp_path):
    """Bench 2.1.53, F5: it came back on the other display, and from the station's own button not on the whole screen."""
    screens = tmp_path / "screens.json"
    one = '{"name": "%s", "x": 0, "y": %d, "width": 1920, "height": 1080, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}'
    screens.write_text('{"screens": [%s, %s]}' % (one % ("main", 0), one % ("DELL", -1080)), encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screens.json")
    env["PYTHONPATH"] = os.pathsep.join([str(Path(__file__).resolve().parent), env.get("PYTHONPATH", "")])
    result = subprocess.run(
        [sys.executable, "-c", BACK, str(tmp_path)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]


STATION = r"""    def check():
        app = QGuiApplication.instance()
        window = next(w for w in app.topLevelWindows() if w.objectName() == '' and w.property('connected') is not None and w.property('primaryDetached') is not None)
        before = window.isVisible()
        callback()
        assert not before, 'shown on the main display before the saved place was read'
        assert window.isVisible(), 'and shown by the restore'
        (root / 'home-connection-tested').write_text('ok')
        window.setProperty('closingDown', True)  # a programmatic quit never asks «Вийти?»
        app.quit()
"""


def test_a_window_whose_place_cannot_be_restored_is_still_shown(tmp_path, monkeypatch):
    shown = []

    class Window:
        def showMaximized(self):
            shown.append("maximised")

    def broken(path):
        raise OSError("window.ini")

    monkeypatch.setattr(wm, "read", broken)
    assert wm.restore(Window(), tmp_path / "window.ini") == wm.MAXIMIZED and shown == ["maximised"]


def test_the_station_window_is_first_shown_where_it_was_left(tmp_path):
    """Bench 2.1.54: the window flashed on the main screen before it went to the saved one."""
    import test_home_connection_qml as base

    head = base.SCRIPT[: base.SCRIPT.index("    def check():")]
    tail = base.SCRIPT[base.SCRIPT.index("    return original_single_shot(delay, verify)") :]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LOCALAPPDATA=str(tmp_path))
    result = subprocess.run(
        [sys.executable, "-c", head + STATION + tail, str(tmp_path)],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    # Not by the script's last word: the station ends its process at once while something still works in the network
    # (main.still_working). This file is written only after the checks.
    told = result.stdout[-3000:] + result.stderr[-3000:]
    assert result.returncode == 0 and (tmp_path / "home-connection-tested").is_file(), told
