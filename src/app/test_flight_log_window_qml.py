"""The «Польоти» page: the badge, and «Видалити» only after «Так, видалити» (owner 2026-12-16).

The real FlightLogPanel.qml with the real BlackBoxRuntime, in a child process (a Qt window of its own)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import Property, QObject, QSettings, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 - gives the root object its Quick type
from PySide6.QtTest import QTest

import flight_log as fl

app = QGuiApplication(sys.argv)
from test_flight_journal import old_flight  # after the application: it uses the one there is
tmp = Path(tempfile.mkdtemp())
folder = old_flight(tmp / "box")
box = fl.BlackBoxRuntime(
    lambda: {}, lambda: {}, settings=QSettings(str(tmp / "s.ini"), QSettings.IniFormat),
    default_folder=str(tmp / "box"), run_async=False,
)
videos = tmp / "videos"
videos.mkdir()
for clock, ended in (("10-45-40", "10:46:00"), ("12-00-00", "12:05:00")):
    film = videos / f"FPV_CDA2F2_2026-12-16_{clock}.mp4"
    film.write_bytes(b"x")
    at = time.mktime(time.strptime("2026-12-16 " + ended, "%Y-%m-%d %H:%M:%S"))
    os.utime(film, (at, at))

class Dvr(QObject):
    folder = Property(str, lambda self: str(videos), constant=True)

dvr = Dvr()
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty("dvrRuntime", dvr)
engine.rootContext().setContextProperty("blackBox", box)
engine.loadData('''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 width: 1200; height: 800; visible: true
 FlightLogPanel { anchors.fill: parent; objectName: "panel" }
}
'''.encode(), QUrl.fromLocalFile(str(Path("Main.qml").resolve())))
w = engine.rootObjects()[0]
QTest.qWait(300)

def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit

def get(name):
    return find(w.contentItem(), name)

def click(name):
    get(name).clicked.emit()
    QTest.qWait(100)

panel = get("panel")
assert get("flightLogBadge").property("text") == "обривів: 1"
assert get("flightTileBreaks") is not None
assert get("flightLogTitle").property("text").startswith("CDA2F2"), "the answer came to the page"
assert get("flightLogVideo").isVisible() and len(panel.property("videos")) == 1
assert not get("flightLogDeleteCancel").isVisible()
click("flightLogDelete")
assert folder.exists() and panel.property("closeBlocked"), "the first click only asks"
assert get("flightLogDelete").property("text") == "Так, видалити"
click("flightLogDeleteCancel")
assert folder.exists() and not panel.property("closeBlocked")
click("flightLogDelete")
click("flightLogDelete")
assert not folder.exists() and box.flights == []
for day in range(1, 29):
    flight = tmp / "box" / f"2026-11-{day:02d}_10-00-00 CDA2F2"
    flight.mkdir(parents=True)
    (flight / "summary.json").write_text('{"v": %d}' % fl.SUMMARY_VERSION, encoding="utf-8")
    (flight / fl.HEADER).write_text("{}")
box.refresh()
QTest.qWait(100)
rows = get("flightLogList")
def top():
    # the flight at the upper edge, and how much of it is scrolled away
    seen = [i for i in rows.property("contentItem").childItems() if i.objectName() == "flightLogItem" and i.isVisible()]
    edge = rows.property("contentY")
    first = min((i for i in seen if i.y() + i.height() > edge), key=lambda i: i.y())
    row = first.property("modelData")  # PySide6 6.8 (CI) gives a QJSValue, 6.12 a dict
    row = row.toVariant() if hasattr(row, "toVariant") else row
    return row["path"], round(edge - first.y())
assert rows.property("count") == 28, (rows.property("count"), len(box.flights))
rows.setProperty("contentY", 760)
QTest.qWait(50)
before = top()
flight = tmp / "box" / "2026-12-30_10-00-00 CDA2F2"  # a new one, above
flight.mkdir()
(flight / "summary.json").write_text('{"v": %d}' % fl.SUMMARY_VERSION, encoding="utf-8")
(flight / fl.HEADER).write_text("{}")
box.refresh()
QTest.qWait(50)
assert rows.property("count") == 29 and top() == before, f"the list stays where the pilot scrolled it: {before} {top()}"
print("OK")
sys.stdout.flush()
os._exit(0)
"""


def test_the_flights_page_badge_and_delete_confirm():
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
