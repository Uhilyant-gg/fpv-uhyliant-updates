"""The Starlink window's buttons on screen, against fake dishes: the dish is named, a risky command asks first
(«ДРОН У ПОВІТРІ!» while armed), «Скасувати» sends nothing, the answer is shown under the button."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys
sys.path.insert(0, sys.argv[2])
from PySide6.QtCore import QObject, Property, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

app = QGuiApplication([])
import test_starlink_control as tc

drone = tc.FakeDevice({1004: (2004, tc.dish_status("drone-dish")), 1001: "close", 2010: ("grpc", 7, "Permission denied")})
ground = tc.FakeDevice({1004: (2004, tc.dish_status("pc-dish")), 2010: (2010, tc.msg(1, tc.config()))})
router = tc.FakeDevice({1004: (3004, tc.msg(1, b"\x12\x02v3"))})
rt = tc.runtime(ground=ground, router=router, drone_dish=drone)
rt.setMenuOpen(True)
app.processEvents()


class Telemetry(QObject):
    changed = Signal()

    @Property("QVariantMap", notify=changed)
    def fields(self):
        return {"connected": True, "health": "ok", "armed": self.armed}

    armed = True


tel = Telemetry()
engine = QQmlEngine()
engine.rootContext().setContextProperty("starlinkDish", rt)
engine.rootContext().setContextProperty("telemetryRuntime", tel)
engine.rootContext().setContextProperty("flightAlerts", None)
# Hosted as in the station: a window with the station's palette (Main.qml).
HOST = b'''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 Theme { id: theme }
 width: 640; height: 780; visible: true; color: theme.bg
 palette.window: theme.surface; palette.windowText: theme.text; palette.text: theme.text
 palette.buttonText: theme.text; palette.button: theme.surface2; palette.base: theme.surface
 palette.highlight: theme.accent; palette.highlightedText: theme.onAccent
 StarlinkControls { id: main; x: 12; y: 12; width: 610 }
 StarlinkControls { id: sky; mode: "sky"; x: 12; y: 700 }
}
'''
component = QQmlComponent(engine)
component.setData(HOST, QUrl.fromLocalFile(os.path.join(os.path.dirname(sys.argv[1]), "starlink-controls-host.qml")))
window = component.create()
assert window is not None, [e.toString() for e in component.errors()]
item = window.findChild(QObject, "starlinkControls-main")
for _ in range(5): app.processEvents()


def find(name, root=None):
    # The commands block first (the target switch and the sky button are the same component with other modes), then
    # the whole window: the overlay with the question too.
    if root is None:
        return find(name, item) or find(name, window.contentItem())
    for node in root.childItems():
        if node.objectName() == name:
            return node
        found = find(name, node)
        if found is not None:
            return found
    return None


def visible(name):
    node = find(name)
    return node is not None and node.isVisible()


assert item.isVisible()
# Owner 2026-12-16: the dish asks for a reboot to finish its update: the card says so; the station never reboots it.
assert not visible("starlinkRebootAsk")
rt._safety = rt._gate.observe(True, {"stateText": "на зв’язку", "updateRequiresReboot": True})
rt.changed.emit()
for _ in range(3): app.processEvents()
assert visible("starlinkRebootAsk")
assert "лише після посадки" in find("starlinkRebootAsk").property("text"), "armed: the reboot waits for the landing"
assert tc.EXPECTED["reboot"] not in drone.got, "nothing sent by itself"
rt._safety = rt._gate.observe(True, {"stateText": "на зв’язку", "softwareUpdateState": 3, "softwareUpdateProgress": 42})
rt.changed.emit()
for _ in range(3): app.processEvents()
assert "42 %" in find("starlinkRebootAsk").property("text")
rt._safety = {"blocked": False}
rt.changed.emit()
for _ in range(3): app.processEvents()
assert not visible("starlinkRebootAsk")
# The card shows its buttons at once (approved design 2026-12-15); the reset button is by the map, not among them.
assert visible("starlinkAction-reboot"), "the card is not folded any more"
sky_node = find("starlinkAction-skyMap", find("starlinkControls-sky"))
assert sky_node is not None and sky_node.isVisible(), "«Скинути мапу неба» by the map"
assert find("starlinkAction-skyMap", item) is None, "not among the commands"
assert visible("starlinkAction-reboot")
assert visible("starlinkAction-deferral") and visible("starlinkAction-rf") and visible("starlinkAction-gps")
assert find("starlinkTargetCaption").property("text") == "антена на дроні"
assert find("starlinkControlTarget").property("text") == "у повітрі · обережно", "armed: the card says so"
assert visible("starlinkTarget-drone") and visible("starlinkTarget-ground"), "two dishes: the pilot picks"
assert find("starlinkTarget-drone").property("checked") is True
assert visible("starlinkControlsLocked") and "акаунта Starlink" in find("starlinkControlsLocked").property("text"), "learnt by itself"
assert not find("starlinkActionSwitch-deferral").property("enabled")
reboot = find("starlinkActionButton-reboot")
reboot.clicked.emit()
for _ in range(5): app.processEvents()
confirm = item.findChild(QObject, "starlinkConfirm")
assert confirm.property("visible") and confirm.property("title") == "Перезавантажити антену на дроні?"
assert visible("starlinkConfirmArmed") and find("starlinkConfirmArmed").property("text") == "ДРОН У ПОВІТРІ!"
assert "1–2 хв без зв’язку" in find("starlinkConfirmText").property("text")
assert confirm.property("width") <= 460, "a compact card, not a window across the screen"
if os.environ.get("STARLINK_SHOT"):
    window.grabWindow().save(os.environ["STARLINK_SHOT"])
find("starlinkConfirmCancel").clicked.emit()
for _ in range(5): app.processEvents()
assert tc.EXPECTED["reboot"] not in drone.got, "«Скасувати» sends nothing"
reboot.clicked.emit()
for _ in range(5): app.processEvents()
find("starlinkConfirmGo").clicked.emit()
for _ in range(10): app.processEvents()
assert tc.EXPECTED["reboot"] in drone.got and tc.EXPECTED["reboot"] not in ground.got
assert find("starlinkActionNote-reboot").property("text").startswith("Команду надіслано")
# The PC's dish: its router's buttons are there.
find("starlinkTarget-ground").clicked.emit()
for _ in range(10): app.processEvents()
assert visible("starlinkAction-speed") and visible("starlinkAction-routerReboot")
# Owner 2026-12-17: «Тест швидкості» asks only in the air; «Пінг з роутера» never asks.
find("starlinkActionButton-speed").clicked.emit()
for _ in range(5): app.processEvents()
assert confirm.property("visible") and confirm.property("title") == "Почати тест швидкості?", "armed: asked first"
assert visible("starlinkConfirmArmed"), "and told the drone is in the air"
find("starlinkConfirmCancel").clicked.emit()
for _ in range(5): app.processEvents()
tel.armed = False
tel.changed.emit()
for _ in range(5): app.processEvents()
find("starlinkActionButton-ping").clicked.emit()
for _ in range(10): app.processEvents()
assert not confirm.property("visible"), "the ping never asks"
find("starlinkActionButton-speed").clicked.emit()
for _ in range(10): app.processEvents()
assert not confirm.property("visible"), "on the ground the speed test starts at once"
# An answer is named without the button's «(≈30 с)» (2.1.32 bench: «Тест швидкості (≈30 с): ↓ 300 Мбіт/с»).
from PySide6.QtCore import QMetaObject, Q_RETURN_ARG, Q_ARG
_name = QMetaObject.invokeMethod(item, "noteLabel", Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", {"key": "speed", "title": "Тест"}))
assert _name == "Тест швидкості", _name
_name = QMetaObject.invokeMethod(item, "noteLabel", Q_RETURN_ARG("QVariant"), Q_ARG("QVariant", {"key": "ping", "title": "Пінг"}))
assert _name == "Пінг з роутера", _name
print("ok", flush=True)
os._exit(0)
"""


def test_starlink_controls_on_screen():
    here = Path(__file__).parent
    env = dict(os.environ, QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(here / "StarlinkControls.qml"), str(here)],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        cwd=here,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr
