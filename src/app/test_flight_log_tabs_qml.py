"""«Відео» and «Звіти» (owner 2026-12-16): the real panels; «Відкрити політ», delete confirm, a report opened."""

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
from station_reports import StationReports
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
copied = []
reports = StationReports(tmp / "reports", tmp / "crashes", clipboard=copied.append)
reports.write("link-problems", "Проблем: 1 · обрив", {"lines": ["Обрив 1 с"]}, problem=True)
engine = QQmlApplicationEngine()
for name, value in (("dvrRuntime", dvr), ("videoLibrary", library), ("stationReports", reports)):
    engine.rootContext().setContextProperty(name, value)
engine.loadData('''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 width: 1000; height: 700; visible: true
 property string asked: ""
 RecordingPanel { width: 1000; height: 350; objectName: "videoPage"; onFlightRequested: path => asked = path }
 ReportsPanel { y: 350; width: 1000; height: 350; objectName: "reportsPage" }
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
page = get("reportsPage")
page.setProperty("opened", "")
from PySide6.QtCore import QMetaObject, Q_ARG
QMetaObject.invokeMethod(page, "open", Q_ARG("QVariant", reports.items[0]["path"]))
QTest.qWait(200)
assert get("reportTitle").property("text") == "Проблеми зі зв’язком у польоті"
click("reportCopy")
assert copied and "Обрив 1 с" in copied[0]
print("OK")
sys.stdout.flush()
os._exit(0)
"""


def test_the_video_and_reports_pages():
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
