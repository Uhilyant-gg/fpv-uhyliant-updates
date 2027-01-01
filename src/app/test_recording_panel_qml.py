"""Load RecordingPanel.qml offscreen with a real DvrRuntime."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import Property, QObject, QSettings, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from dvr_runtime import DvrRuntime

app = QGuiApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
opened = []
runtime = DvrRuntime(
    settings=QSettings(str(tmp / "s.ini"), QSettings.IniFormat),
    default_folder=str(tmp / "default"),
    disk=lambda job: job(),
    open_url=lambda url: opened.append(str(Path(url.toLocalFile()))) or True,
)
class Library(QObject):
    changed = Signal()
    rows = []
    @Property("QVariantList", notify=changed)
    def items(self):
        return list(self.rows)
    @Property("QVariantMap", notify=changed)
    def previews(self):
        return {}
    @Property("QVariantMap", notify=changed)
    def disk(self):
        return {}

library = Library()
engine = QQmlEngine()
engine.rootContext().setContextProperty("dvrRuntime", runtime)
engine.rootContext().setContextProperty("videoLibrary", library)
records_component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path("RecordingPanel.qml").resolve())))
records = records_component.create()
assert records is not None
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path("RecordingSettingsPanel.qml").resolve())))
panel = component.create()
assert panel is not None, [e.toString() for e in component.errors()]

from PySide6.QtQuick import QQuickItem

def find(name):
    stack = list(panel.findChildren(QQuickItem))
    while stack:
        item = stack.pop()
        if item.objectName() == name:
            return item
        stack.extend(item.childItems())
    return None

def child(name):
    item = panel.findChild(QObject, name) or find(name)
    assert item is not None, name
    return item

# Owner 2026-12-16: the state on top; the format and the folder in the always visible block «Файл».
assert child("recordingVerdictTitle").property("text").startswith("Запис вимкнено")
assert "«● REC»" in child("recordingVerdictText").property("text")
assert child("recordingFolderRow").property("visible")
# Every setting of the page is still there, each value a segment or a box.
for key, allowed in __import__("dvr_runtime").OPTIONS.items():
    if key == "format":
        continue  # always MP4: nothing to choose (owner 2026-12-23)
    if key in ("osd", "overlays", "sound"):
        child("dvrOption-" + key)
    else:
        for value in allowed:
            child(f"dvrOption-{key}-{value}")
assert child("recordingFolderText").property("text") == str(tmp / "default") + "  (типова)"
assert not child("resetRecordingFolder").property("visible")
assert not child("recordingState").property("visible")
assert panel.findChild(QObject, "dvrOption-format-mp4") is None and panel.findChild(QObject, "dvrOption-format-mkv") is None
assert runtime.options["format"] == "mp4"
(tmp / "my").mkdir()
(tmp / "my" / "FPV_x.mp4").write_bytes(b"x")
assert runtime.setFolder(str(tmp / "my"))
app.processEvents()
assert child("recordingFolderText").property("text") == str(tmp / "my")
assert child("resetRecordingFolder").property("visible")
assert child("recordingState").property("text") == "Нові записи зберігатимуться в цю папку."
assert len(runtime.recordings) == 1
child("resetRecordingFolder").clicked.emit()
app.processEvents()
assert child("recordingFolderText").property("text").endswith("(типова)")
# The records list: the folder to open and a way to these settings; nothing to change there (owner).
def rec(name):
    stack = list(records.findChildren(QQuickItem))
    while stack:
        item = stack.pop()
        if item.objectName() == name:
            return item
        stack.extend(item.childItems())
assert rec("recordingSettings") is not None and rec("chooseRecordingFolder") is None and rec("dvrOption-format-mp4") is None
asked = []
records.settingsRequested.connect(lambda: asked.append(1))
rec("recordingSettings").clicked.emit()
assert asked == [1]
rec("openRecordingFolder").clicked.emit()
assert opened[-1] == str(tmp / "default")
# A record still in parts (owner 2026-12-23): one calm line, the folder opens on a click, nothing to delete.
parts_dir = tmp / "default" / "FPV_cam_2026-12-23_10-00-00.parts"
parts_dir.mkdir(parents=True)
row = {"path": str(parts_dir), "key": "k", "day": "Сьогодні", "time": "10:00", "camera": "cam", "size": "1,8 ГБ", "flight": "", "breaks": -1}
for note, button in (("запис збирається…", "Відкрити папку"), ("запис у 20 частинах", "Відкрити папку"), ("", "Переглянути")):
    library.rows = [dict(row, note=note)]
    library.changed.emit()
    app.processEvents()
    assert rec("recordingFacts").property("text") == (note + " · " if note else "") + "1,8 ГБ", rec("recordingFacts").property("text")
    assert rec("recordingPlay").property("text") == button
    assert rec("recordingDelete").property("visible") == (note == "")
    if note:
        rec("recordingPlay").clicked.emit()
        assert opened[-1] == str(parts_dir)
# The names of the flights come after the recordings: the list keeps its place (second check of PR 1074).
records.setProperty("width", 900)
records.setProperty("height", 500)
library.rows = [dict(row, key=str(i), note="", day=f"{30 - i // 4} грудня", path=f"v{i}") for i in range(60)]
library.changed.emit()
app.processEvents()
shown = rec("recordingList")
shown.setProperty("contentY", 1500.0)
app.processEvents()
for step in range(3):
    library.rows = [dict(one, flight=f"f{step}") for one in library.rows]
    library.changed.emit()
    app.processEvents()
    assert abs(shown.property("contentY") - 1500) < 1, shown.property("contentY")
library.rows = library.rows[:2]
library.changed.emit()
app.processEvents()
assert shown.property("contentY") <= max(0, shown.property("contentHeight") - shown.property("height")), "a shorter list"
print("ok")
"""


def test_folder_setting_through_panel():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout


# 2027-01-01: «Як на екрані» was not stored on the second PC. A real press of the mouse, in a wide and in a small window.
CLICKS = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from dvr_runtime import DvrRuntime

app = QGuiApplication(sys.argv)
for size in ((1000, 800), (640, 500)):
    tmp = Path(tempfile.mkdtemp())
    settings = QSettings(str(tmp / "s.ini"), QSettings.IniFormat)
    runtime = DvrRuntime(settings=settings, default_folder=str(tmp), disk=lambda job: job(), open_url=lambda url: True)
    view = QQuickView()
    view.rootContext().setContextProperty("dvrRuntime", runtime)
    view.setResizeMode(QQuickView.SizeRootObjectToView)
    view.setSource(QUrl.fromLocalFile(str(Path("RecordingSettingsPanel.qml").resolve())))
    view.resize(*size)
    view.show()
    QTest.qWait(200)

    def find(name):
        stack = [view.rootObject()]
        while stack:
            item = stack.pop()
            if item.objectName() == name:
                return item
            stack += item.childItems()
        raise AssertionError(name)

    for value in ("screen", "custom", "clean", "screen"):
        button = find("dvrOption-content-" + value)
        QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint())
        QTest.qWait(50)
        assert runtime.options["content"] == value and find("dvrOption-content-" + value).property("on"), (size, value)
    settings.sync()
    assert QSettings(str(tmp / "s.ini"), QSettings.IniFormat).value("dvr/content") == "screen", "kept for the next start"
    view.close()
print("ok")
"""


def test_a_press_of_the_mouse_keeps_what_is_recorded():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    result = subprocess.run(
        [sys.executable, "-c", CLICKS],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr
