"""CameraAddDialog.qml: the steps, the one question, a failure with ONE action (owner, 2026-12-05, option «А»)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
import camera_add, test_camera_add as t
app = QGuiApplication(sys.argv)
devices, prepare, reflash = t.Devices(), t.Prepare(), t.Reflash()
add = camera_add.CameraAdd(devices, prepare, reflash, timer=False)
v = QQuickView(); v.setResizeMode(QQuickView.SizeRootObjectToView)
v.rootContext().setContextProperty("cameraAdd", add)
v.setSource(QUrl.fromLocalFile(str(Path("CameraAddDialog.qml").resolve())))
assert v.status() == QQuickView.Ready, [e.toString() for e in v.errors()]
v.setColor("#121a23"); v.resize(600, 560); v.show()
def find(item, name, out=None):
    out = [] if out is None else out
    if item.objectName() == name: out.append(item)
    for c in item.childItems(): find(c, name, out)
    return out
def settle():
    for _ in range(8): app.processEvents()
add.start("c1")
prepare.say("c1", "needs-flash")
settle()
root = v.rootObject()
assert len(find(root, "cameraAddStep")) == 5
assert find(root, "cameraAddQuestion")[0].property("visible")
assert not find(root, "cameraAddAction")[0].property("visible"), "no action while asking"
shot = os.environ.get("CAMERA_ADD_SHOT")
if shot:
    v.grabWindow().save(shot)
add.confirm()
reflash.finish(state="failed", text="Камера відмовилась записати прошивку")
settle()
assert not find(root, "cameraAddQuestion")[0].property("visible")
action = find(root, "cameraAddAction")[0]
assert action.property("visible") and action.property("text") == "Спробувати ще раз"
print("ok")
"""


def test_camera_add_dialog():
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
