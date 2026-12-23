"""Load RecordingPanel.qml offscreen with a real DvrRuntime."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QObject, QSettings, QUrl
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
engine = QQmlEngine()
engine.rootContext().setContextProperty("dvrRuntime", runtime)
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
