"""CameraFlashPanel.qml loads with the wizard and walks into a way."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile, time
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
v.setResizeMode(QQuickView.SizeRootObjectToView)  # as in its window; else the panel stays 0 wide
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
# A small window (audit 2.1.52): the wiring picture scrolls, «Далі» and a red message always stay on the screen.
from PySide6.QtCore import QPointF
v.resize(960, 560)
def inside(name):
    i = find(v.rootObject(), name)
    top, end = i.mapToScene(QPointF(0, 0)).y(), i.mapToScene(QPointF(0, i.height())).y()
    assert i.isVisible() and i.height() > 0 and 0 <= top and end <= v.height(), (name, wiz.way, wiz.step, top, end)
for way in ("uart", "clip"):
    wiz.begin(way)
    for n in range(len(wiz.steps)):
        wiz._step, wiz._message, wiz._message_ok = n, "Помилка: поправте дроти й спробуйте ще раз", False
        wiz.changed.emit()
        for _ in range(12): app.processEvents()
        inside("flashNext"); inside("flashMessage")
        scroll = find(v.rootObject(), "flashStepScroll")
        assert scroll.property("contentY") == 0, "a new step starts from its top"
        if wiz.steps[n]["key"] == "wires":
            assert scroll.property("contentHeight") > scroll.height(), "the picture is bigger than the window: it scrolls"
            scroll.setProperty("contentY", 100)
wiz._message = ""
v.resize(760, 720)
wiz._step = 5
wiz._message, wiz._ok, wiz._sensor_asked = "Запис може бути старим", False, True
wiz.changed.emit(); app.processEvents()
# Fourth review, N2: confirmed on a button of its own, never where «Прошити» was (a double click).
usual, anyway = find(v.rootObject(), "flashNext"), find(v.rootObject(), "flashAnyway")
assert usual.property("text") != "Все одно прошити" and not usual.property("enabled")
assert anyway.property("text") == "Все одно прошити" and anyway.isVisible()
for _ in range(12): app.processEvents()
assert anyway.mapToScene(QPointF(anyway.width(), 0)).x() < usual.mapToScene(QPointF(0, 0)).x(), "never under the pointer"
# The card grows with the warning, so the new button may come on the line where «Прошити» was: whatever the font (Linux
# has a wider one) and the window, it stays at the other edge.
from PySide6.QtCore import QRectF
from PySide6.QtGui import QFont
def rect(i):
    return QRectF(i.mapToScene(QPointF(0, 0)), i.mapToScene(QPointF(i.width(), i.height())))
def state(message, ok, asked):
    wiz._message, wiz._ok, wiz._sensor_asked = message, ok, asked
    wiz.changed.emit()
    end = time.monotonic() + 0.06  # the layout settles with the next frames
    while time.monotonic() < end: app.processEvents()
labels = [next(c for c in i.childItems() if c.property("text")) for i in (usual, anyway)]
for spacing in (-2, 0, 4, 12):
    for label in labels:
        font = QFont(label.property("font"))
        font.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
        label.setProperty("font", font)
    for size in ((960, 560), (760, 720), (460, 720), (340, 720)):
        v.resize(*size)
        state("", True, False)
        before = rect(usual)
        state("Запис може бути старим", False, True)
        now, new, where = rect(usual), rect(anyway), (spacing, size)
        assert new.width() > 0 and new.right() < min(before.left(), now.left()), ("under the pointer", where, before, now, new)
        assert abs(before.right() - now.right()) < 1, ("«Прошити» keeps its edge", where, before, now)
        for i, label in zip((usual, anyway), labels):
            assert label.height() <= i.height(), ("the words stay in the button", where)
v.resize(760, 720)
v.resize(960, 560)
for _ in range(12): app.processEvents()
inside("flashAnyway"); inside("flashMessage"); inside("flashNext")
v.resize(760, 720)
wiz._message, wiz._ok, wiz._sensor_asked = "", True, False
wiz.changed.emit(); app.processEvents()
assert not anyway.isVisible() and usual.property("enabled")
import flash_copies
wiz._copies = [flash_copies.SavedCopy(Path("x"), "23.12.2026 18:50 · E3822A")]
wiz._step = 5; wiz.changed.emit()
for _ in range(5): app.processEvents()
assert find(v.rootObject(), "flashCopy_0").property("text") == "Повернути копію: 23.12.2026 18:50 · E3822A"
wiz._step, wiz._restored = 6, True; wiz.changed.emit()
for _ in range(5): app.processEvents()
assert find(v.rootObject(), "flashNext").property("text") == "Готово" and find(v.rootObject(), "flashNext").property("enabled")
assert not find(v.rootObject(), "flashSearch").property("visible"), "the camera is known: nothing to look for"
print("ok")
"""


def test_camera_flash_panel():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    if os.name == "nt":
        env.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # else no text has any width there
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


SEARCH = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
import camera_flash as cf
sys.modules["usb"] = None
class Devices(QObject):
    changed = Signal()
    def __init__(self):
        super().__init__()
        self.found = [{"id": x, "name": x, "host": "", "onboardingState": "ready"} for x in ("A", "B")]
    items = Property("QVariantList", lambda self: self.found, notify=changed)
    homeItems = Property("QVariantList", lambda self: [], notify=changed)
    scanning = Property(bool, lambda self: True, notify=changed)
class Add(QObject):
    trial, told = "A", []
    @Slot(str, result=bool)
    def onTrialNow(self, device_id): return device_id == self.trial
    @Slot(str)
    def adapterFlashed(self, device_id): self.told.append(device_id)
app = QGuiApplication(sys.argv)
wiz, devices, add = cf.CameraFlash(None, Path(tempfile.mkdtemp()), run_async=False, ports=lambda: []), Devices(), Add()
v = QQuickView()
for name, thing in (("cameraFlash", wiz), ("devicesModel", devices), ("cameraAdd", add)):
    v.rootContext().setContextProperty(name, thing)
v.setSource(QUrl.fromLocalFile(str(Path("CameraFlashPanel.qml").resolve())))
wiz.begin("uart")
wiz._step = [x["key"] for x in wiz.steps].index("done"); wiz.changed.emit()
for _ in range(5): app.processEvents()
def change(n):
    devices.found = [dict(x, host="new") if i == n else x for i, x in enumerate(devices.found)]
    devices.changed.emit(); app.processEvents()
change(0)
assert add.told == [] and v.rootObject().property("searching"), "A proves its new firmware: not the flashed one"
add.trial = ""
devices.changed.emit(); app.processEvents()
assert add.told == [], "nor once its trial is over"
change(1)
assert add.told == ["B"] and v.rootObject().property("foundName") == "B", add.told
print("ok")
"""


def test_the_panel_looks_on_past_a_camera_on_its_trial():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    folder = Path(__file__).resolve().parent
    result = subprocess.run(
        [sys.executable, "-c", SEARCH], cwd=folder, env=env, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr
