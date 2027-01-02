"""«Відео» (owner 2026-12-16): the real panel; «Відкрити політ», delete confirm."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys, tempfile
from datetime import date
from pathlib import Path
from PySide6.QtCore import QObject, QSettings, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 - gives the root object its Quick type
from PySide6.QtTest import QTest

app = QGuiApplication(sys.argv)
from dvr_runtime import DvrRuntime
from test_video_library import flight, recording
from video_library import VideoLibrary

class NoPreviews(QObject):
    done = Signal(str, str, float)
    def ask(self, items): pass
    def release(self, path): pass

class Box:
    pass

tmp = Path(tempfile.mkdtemp())
(tmp / "videos").mkdir()
video = recording(tmp / "videos", "2026-12-16_10-46-00", "2026-12-16 10:50:00")
folder = flight(tmp / "box", "2026-12-16_10-45-34 Крило", "2026-12-16 10:56:10", 1)
settings = QSettings(str(tmp / "s.ini"), QSettings.IniFormat)
dvr = DvrRuntime(settings=settings, default_folder=str(tmp / "videos"))
box = Box()
box.folder = str(tmp / "box")
library = VideoLibrary(dvr, box, cache=tmp / "cache", previewer=NoPreviews(), run_async=False,
                       today=lambda: date(2026, 12, 16))
engine = QQmlApplicationEngine()
for name, value in (("dvrRuntime", dvr), ("videoLibrary", library)):
    engine.rootContext().setContextProperty(name, value)
engine.loadData('''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 width: 1000; height: 700; visible: true
 property string asked: ""
 RecordingPanel { width: 1000; height: 350; objectName: "videoPage"; onFlightRequested: path => asked = path }
}
'''.encode(), QUrl.fromLocalFile(str(Path("Main.qml").resolve())))
w = engine.rootObjects()[0]
QTest.qWait(400)

def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit

def get(name):
    item = find(w.contentItem(), name)
    assert item is not None, name
    return item

def click(name):
    get(name).clicked.emit()
    QTest.qWait(150)

assert get("recordingBadge").property("text") == "обривів: 1"
assert get("recordingDiskText").property("text").startswith("Зайнято записами")
click("recordingFlight")
assert w.property("asked") == str(folder)
click("recordingDelete")
assert video.exists() and get("videoPage").property("closeBlocked")
click("recordingDeleteCancel")
assert video.exists() and not get("videoPage").property("closeBlocked")
assert library._opened
get("videoPage").deleteLater()
QTest.qWait(150)
assert not library._opened, "nobody waits for the pictures of a closed page"
print("OK")
sys.stdout.flush()
os._exit(0)
"""


def test_the_video_page():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    run = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert run.returncode == 0 and "OK" in run.stdout, run.stdout + run.stderr
    assert "TypeError" not in run.stderr and "ReferenceError" not in run.stderr, run.stderr
