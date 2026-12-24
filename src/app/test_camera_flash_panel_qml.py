"""CameraFlashPanel.qml loads with the wizard and walks into a way."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView, QQuickItem
import camera_flash as cf
import ch341a
seen = [None]  # Windows' word about the programmer: a real one on this PC does not count
ch341a.windows_problem = lambda: seen[0]
sys.modules["usb"] = None
app = QGuiApplication(sys.argv)
ports = [{"name": "COM7", "label": "USB-SERIAL CH340 (COM7)"}]
wiz = cf.CameraFlash(None, Path(tempfile.mkdtemp()), run_async=False, ports=lambda: ports)
v = QQuickView()
v.rootContext().setContextProperty("cameraFlash", wiz)
v.setSource(QUrl.fromLocalFile(str(Path("CameraFlashPanel.qml").resolve())))
assert v.status() == QQuickView.Ready, [e.toString() for e in v.errors()]
v.resize(760, 720); v.show()
for _ in range(5): app.processEvents()
assert wiz.suggestion == "uart", "the plugged-in adapter is suggested"
def find(item, name):
    if item.objectName() == name: return item
    for c in item.childItems():
        f = find(c, name)
        if f is not None: return f
    return None
assert find(v.rootObject(), "flashWay_uart") is not None
seen[0] = 28
wiz.refresh(); app.processEvents()
assert "немає його драйвера" in find(v.rootObject(), "flashSeen_clip").property("text"), "said before the way is chosen"
wiz.begin("clip")
app.processEvents()
assert find(v.rootObject(), "flashStep").property("visible")
assert "Що потрібно" in find(v.rootObject(), "flashStepTitle").property("text")
import flash_copies
wiz._copies = [flash_copies.SavedCopy(Path("x"), "23.12.2026 18:50 · E3822A")]
wiz._step = 5; wiz.changed.emit()
for _ in range(5): app.processEvents()
assert find(v.rootObject(), "flashCopy_0").property("text") == "Повернути копію: 23.12.2026 18:50 · E3822A"
assert not find(v.rootObject(), "flashChip").property("visible"), "the camera named its chip: no question"
wiz._unnamed = "SSC30KQ"; wiz.changed.emit()
for _ in range(5): app.processEvents()
ask = find(v.rootObject(), "flashChip")
assert ask.property("visible") and "SSC30KQ" in ask.property("text") and not ask.property("checked")
wiz.confirmChip(True)
for _ in range(5): app.processEvents()
assert ask.property("checked")
wiz._step, wiz._restored = 6, True; wiz.changed.emit()
for _ in range(5): app.processEvents()
assert find(v.rootObject(), "flashNext").property("text") == "Готово" and find(v.rootObject(), "flashNext").property("enabled")
assert not find(v.rootObject(), "flashSearch").property("visible"), "the camera is known: nothing to look for"
print("ok")
"""


def test_camera_flash_panel():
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
