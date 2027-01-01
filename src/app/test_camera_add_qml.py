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
text = find(root, "cameraAddText")[0]
assert camera_add.NO_SENSOR in text.property("text") and text.property("visible")
assert text.property("contentWidth") <= text.width() + 1
assert root.property("contentHeight") + 70 < 560, "the longest question fits the smallest window (CameraAddPopup)"
assert len(find(root, "cameraAddStep")) == 5, "the first setup step only when it comes"
assert find(root, "cameraAddQuestion")[0].property("visible")
assert not find(root, "cameraAddAction")[0].property("visible"), "no action while asking"
assert not find(root, "cameraAddOurs"), "no choice of firmware: only Uhiles (2026-12-08)"
confirm = find(root, "cameraAddConfirm")[0]
assert confirm.property("visible") and confirm.property("text") == "Так, прошити", confirm.property("text")
shot = os.environ.get("CAMERA_ADD_SHOT")
if shot:
    v.grabWindow().save(shot)
add.confirm()
reflash.finish(state="failed", text="Камера відмовилась записати прошивку")
settle()
assert not find(root, "cameraAddQuestion")[0].property("visible")
action = find(root, "cameraAddAction")[0]
assert action.property("visible") and action.property("text") == "Спробувати ще раз"
# The first setup on the camera's page (official OpenIPC 2026-12+): the station's password, copy, open the page.
add2, devices2, prepare2, reflash2, now2, setup2, read2, opened2, copied2 = t.make_new()
v.rootContext().setContextProperty("cameraAdd", add2)
add2.start("c1")
prepare2.say("c1", "needs-claim")
settle()
claim = find(root, "cameraAddClaim")[0]
assert claim.property("visible") and not find(root, "cameraAddQuestion")[0].property("visible")
assert find(root, "cameraAddPassword")[0].property("text") == "Abcdefghij2345678901"
shot = os.environ.get("CAMERA_CLAIM_SHOT")
if shot:
    v.grabWindow().save(shot)
copy = find(root, "cameraAddCopy")[0]
add2.copyPassword(); settle()
assert copied2 == ["Abcdefghij2345678901"] and copy.property("text") == "✓ Скопійовано"
prepare2.say("c1", "no-access")
add2.close()
add2.start("c1"); prepare2.say("c1", "no-access"); settle()
assert find(root, "cameraAddLogin")[0].property("visible") and not claim.property("visible")
assert not find(root, "cameraAddReset")[0].property("visible")
shot = os.environ.get("CAMERA_LOGIN_SHOT")
if shot:
    v.grabWindow().save(shot)
add2.knowsNot(); settle()
assert find(root, "cameraAddReset")[0].property("visible") and not find(root, "cameraAddLogin")[0].property("visible")
# «Оновити» (owner 2026-12-10, option «А»): plain steps, ✓ with the seconds, the running one with a bar and the time
# left, the power warning, never the camera's own English lines.
add3, devices3, prepare3, reflash3, now3 = t.make_update()
v.rootContext().setContextProperty("cameraAdd", add3)
add3.update("c1"); add3.confirm()
now3[0] = 12.0
reflash3.finish(state="working", step="write", text="Записую прошивку у флеш-пам’ять", percent=45, detail="Written: 45% (3.1 of 6.8 MB)")
now3[0] = 82.0
add3.changed.emit(); settle()
steps = find(root, "cameraAddStep")
assert len(steps) == 6, "send, write, reboot, prepare, video, ready"
bars = [x for x in find(root, "cameraAddProgress") if x.property("visible")]
assert len(bars) == 1, "one bar: the running step"
left = [x for x in find(root, "cameraAddLeft") if x.isVisible()]
assert left and left[0].property("text") == "~1 хв 20 с", left[0].property("text")
assert find(root, "cameraAddDetail")[0].property("text") == "", "never the camera's English line"
assert find(root, "cameraAddText")[0].property("text") == ""
assert find(root, "cameraAddPower")[0].property("visible")
assert "оновлення продовжиться" in find(root, "cameraAddCloseNote")[0].property("text")
assert root.property("contentHeight") < 420, root.property("contentHeight")
shot = os.environ.get("CAMERA_UPDATE_SHOT")
if shot:
    v.resize(600, int(root.property("contentHeight")) + 40); settle()
    v.grabWindow().save(shot)
reflash3.finish(state="done", text="Камеру прошито")
now3[0] = 109.0; add3._second(); settle()
assert find(root, "cameraAddText")[0].property("text") == ""
assert any(x.property("visible") for x in find(root, "cameraAddProgress")), "the reboot's bar"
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
