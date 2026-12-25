"""ArchiveDialog.qml with ~200 archived cameras (owner, 2026-12-05, option «А»): counter, search, filter, compact rows
newest first, a click unfolds, checkboxes act on several with one confirmation; it stays quick."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys, time, tempfile
from pathlib import Path
from PySide6.QtCore import QEvent, QObject, QUrl, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent
from PySide6.QtQuick import QQuickView
import devices as devices_module
tmp = Path(tempfile.mkdtemp())
devices_module.DATA = tmp
devices_module.DB = tmp / "station.db"
from devices_routeaware import Devices
import test_device_archive as t

class Passwords(QObject):
    def __init__(self):
        super().__init__()
        self.rotated = []
    @Slot(str)
    def rotate(self, did):
        self.rotated.append(did)

from PySide6.QtQuickControls2 import QQuickStyle
QQuickStyle.setStyle("Basic")  # as main.py
app = QGuiApplication(sys.argv)
devices = Devices()
ids = t.fill_archive(devices, 200)
passwords = Passwords()
v = QQuickView(); v.setResizeMode(QQuickView.SizeRootObjectToView)
v.rootContext().setContextProperty("devicesModel", devices)
v.rootContext().setContextProperty("cameraPasswords", passwords)
host = b'import QtQuick\nItem { width: 900; height: 680; ArchiveDialog { objectName: "dlg" } }\n'
v.setColor("#0b1016"); v.resize(900, 680)
component = QQmlComponent(v.engine())
component.setData(host, QUrl.fromLocalFile(str(Path("ArchiveHost.qml").resolve())))
root = component.create(v.rootContext())
assert root is not None, [e.toString() for e in component.errors()]
root.setParentItem(v.contentItem())
v.show()

def find(item, name, out=None):
    out = [] if out is None else out
    if item.objectName() == name: out.append(item)
    for c in item.childItems(): find(c, name, out)
    return out
def settle():
    # Texts are wrapped and rows are built when a frame is drawn, and the next frame is a few ms away: events alone may
    # all be over before it (CI 2026-12-25, job 159981485438: the long name still in one line). grabWindow draws one now.
    for _ in range(8): app.processEvents()
    v.grabWindow()
    for _ in range(8): app.processEvents()
    # A row dropped while still being built waits for deletion, unseen; app.exec() deletes it at once, processEvents()
    # never does, and rows() then gave it in place of the first camera on screen.
    app.sendPostedEvents(None, QEvent.DeferredDelete)
def one(name):
    found = find(dlg.property("contentItem"), name)
    assert found, name
    return found[0]
def shown():
    value = dlg.property("shown")
    return value.toVariant() if hasattr(value, "toVariant") else value
def rows():
    return [r for r in find(dlg.property("contentItem"), "archiveRow") if r.property("visible")]

dlg = root.findChild(QObject, "dlg")
start = time.perf_counter()
dlg.open(); settle()
took = time.perf_counter() - start
assert took < 3.0, f"opening with 200 cameras took {took:.2f} s"
assert one("archiveCount").property("text") == "У архіві: 200"
size = (dlg.property("width"), dlg.property("height"))
assert len(shown()) == 200
assert 0 < len(rows()) < 40, "only the rows on screen are built"
first = shown()[0]
assert first["id"] == ids[0], "newest first"
assert one("archiveFilter_lost").property("text") == "Втрачені (29)"

# A click on a row unfolds its details.
assert not find(rows()[0], "archiveWho")[0].property("visible")
dlg.setProperty("openId", ids[0])  # what a click on the row does
settle()
assert find(rows()[0], "archiveWho")[0].property("visible")
assert find(rows()[0], "archivePosition")[0].property("text").startswith("Остання точка: 37U DQ")

shot = os.environ.get("ARCHIVE_SHOT")
if shot:
    v.grabWindow().save(shot)

# A long name takes two lines (owner 2026-12-25), the row grows with it; a short one keeps the compact row.
label = one("archiveName"); short, kept = label.property("height"), label.property("text")
label.setProperty("text", "Дуже довга назва камери на другому розвідувальному крилі біля складу"); settle()
assert label.property("lineCount") == 2 and label.property("height") > short, label.property("lineCount")
label.setProperty("text", kept); settle()

# Search by name and by ID; a search with no match = one short line.
search = one("archiveSearch")
start = time.perf_counter()
search.setProperty("text", "крило"); settle()
took = time.perf_counter() - start
assert took < 0.5, f"searching 200 cameras took {took:.2f} s"  # 0.7-1.2 s while QML re-read the list per element
assert all("Крило" in x["displayName"] for x in shown()) and len(shown()) == 34
search.setProperty("text", ids[7][:6].upper()); settle()
assert [x["id"] for x in shown()] == [ids[7]]
search.setProperty("text", "немає такої"); settle()
assert one("archiveEmpty").property("visible") and one("archiveEmpty").property("text") == "Нічого не знайдено."
search.setProperty("text", ""); settle()

# Lost only → select all → «Повернути вибрані (29)» → one question that warns about lost cameras.
one("archiveFilter_lost").clicked.emit(); settle()
assert len(shown()) == 29 and all(x["lost"] for x in shown())
one("archiveSelectAll").clicked.emit(); settle()
restore = one("archiveRestoreSelected")
assert restore.property("visible") and restore.property("text") == "Повернути вибрані (29)"
restore.clicked.emit(); settle()
bar = one("archiveBulkConfirm")
assert bar.property("visible")
assert len(devices.archivedItems) == 200, "nothing happens before the answer"
one("archiveBulkYes").clicked.emit(); settle()
assert len(devices.archivedItems) == 171 and len(devices.homeItems) == 29
assert sorted(passwords.rotated) == sorted(i for n, i in enumerate(ids) if n % 7 == 0), "lost ones get new passwords"
assert one("archiveCount").property("text") == "У архіві: 171"
assert one("archiveEmpty").property("visible"), "no lost cameras left in the filter"

# Removed by hand → pick two → «Видалити вибрані (2)» → one confirmation.
one("archiveFilter_manual").clicked.emit(); settle()
picked = [x["id"] for x in shown()[:2]]
for r in rows()[:2]: find(r, "archiveSelect")[0].clicked.emit()
settle()
delete = one("archiveDeleteSelected")
assert delete.property("text") == "Видалити вибрані (2)", delete.property("text")
delete.clicked.emit(); settle()
assert len(devices.archivedItems) == 171
one("archiveBulkYes").clicked.emit(); settle()
assert len(devices.archivedItems) == 169 and not any(x["id"] in picked for x in devices.items)
assert (dlg.property("width"), dlg.property("height")) == size, "the window keeps its size"
print("ok")
"""


def test_archive_dialog_with_many_cameras():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    if sys.platform == "win32":  # off the screen Windows gives no fonts: every text would be 0 wide
        env.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
