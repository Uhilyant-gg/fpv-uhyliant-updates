"""Load ControllerPanel.qml with a fake radio and drive the setup wizard through QML."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from controller_onboarding import ControllerOnboarding
from controller_profile_store import JsonControllerProfileStore
from controller_runtime import ControllerRuntime
from controller_actions import ControllerActions

class Radio:
    frame = [1500, 1500, 1000, 1500]
    def poll(self):
        return [{"vendorId": 0x1209, "productId": 0x4F54, "name": "EdgeTX Radio", "channels": list(self.frame)}]

app = QGuiApplication(sys.argv)
radio = Radio()
store = JsonControllerProfileStore(Path(tempfile.mkdtemp()) / "c.json")
runtime = ControllerRuntime(ControllerOnboarding(radio, store), interval_ms=60000)
engine = QQmlEngine()
engine.rootContext().setContextProperty("controllerRuntime", runtime)
actions = ControllerActions(radio, Path(tempfile.mkdtemp()) / "a.json")
engine.rootContext().setContextProperty("controllerActions", actions)
from camera_agent import CameraAgent
class O:
    def __init__(self, **kw): self.__dict__.update(kw)
agent_dir = Path(tempfile.mkdtemp())
(agent_dir / "uhagent").write_bytes(b"fake")
agent = CameraAgent(O(activeId="cam"), O(control_host=lambda d: ""), None, O(_link=lambda: {}), actions,
                    O(telemetry={"armed": False}), settings_path=agent_dir / "a.json", binary=agent_dir / "uhagent", run_async=False)
engine.rootContext().setContextProperty("cameraAgent", agent)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path("ControllerPanel.qml").resolve())))
panel = component.create()
assert panel is not None, [e.toString() for e in component.errors()]

from PySide6.QtQuick import QQuickItem

def find(name):
    # Repeater rows have no QObject parent: walk the visual tree too.
    found = []
    def walk(item):
        if item.objectName() == name:
            found.append(item)
        for child in item.childItems() if isinstance(item, QQuickItem) else item.findChildren(QQuickItem):
            walk(child)
    walk(panel)
    return found[0] if found else None

def text(name):
    item = find(name)
    assert item is not None, name
    return item.property("text")

assert runtime.active, "panel must start polling when shown"
assert text("controllerName") == "EdgeTX Radio"
assert "Налаштуйте" in text("controllerSummary")
assert find("controllerInstructions").property("visible"), "no script yet: the way to it is offered"
asked = []
panel.instructionsRequested.connect(lambda: asked.append(1))
find("controllerInstructions").clicked.emit()
assert asked == [1]
assert panel.findChild(QObject, "configureController").property("visible")
assert text("swapChannel") == "не призначено"
find("assignSwap").clicked.emit()
app.processEvents()
assert text("swapChannel") == "Перемкніть тумблер, яким міняти потоки…"
for value in (1000, 1000, 2000, 2000, 2000, 2000):
    radio.frame = [1500, 1500, value, 1500]
    actions.poll()
app.processEvents()
assert text("swapChannel") == "канал 3" and text("swapMessage") == "Потоки міняє канал 3"
actions.setWatching(True); actions.poll(); app.processEvents()
assert actions.channels == [1500, 1500, 2000, 1500], actions.channels
assert actions.channelRoles[2] == "Поміняти потоки місцями"
assert text("controllerActionChannel_ircut") == "не призначено"
find("controllerAssign_ircut").clicked.emit()
app.processEvents()
assert text("controllerActionChannel_ircut") == "Перемкніть тумблер…"
radio.frame = [1500, 1500, 1000, 1500]

# «Керування дроном»: confirmation first, then the station's checks (here: the radio is not through our script).
assert text("agentState") == "Стан: вимкнено"
assert not find("agentConfirm").property("visible")
switch = find("agentSwitch")
switch.setProperty("checked", True)  # what a click does, then its signal
switch.toggled.emit()
app.processEvents()
assert find("agentConfirm").property("visible") and not agent.enabled, "nothing happens before «Так»"
find("agentConfirmYes").clicked.emit()
app.processEvents()
assert not agent.enabled and "скрипт" in text("agentMessage")
assert not find("agentDetails").property("visible"), "the rare settings stay folded"
find("agentToggle").clicked.emit()
app.processEvents()
assert find("agentDetails").property("visible")
assert find("agentFailsafe_stop").property("checked")
find("agentFailsafe_values").clicked.emit()
app.processEvents()
assert agent.failsafe == "values" and find("agentCapture").property("visible")

# Switching off asks too (a stray click must not hand the drone to its failsafe).
agent._enabled = True; agent.changed.emit(); app.processEvents()
switch.setProperty("checked", False)
switch.toggled.emit()
app.processEvents()
assert find("agentConfirmOff").property("visible") and agent.enabled and switch.property("checked")
calls = []
agent.setEnabled = lambda on: calls.append(on)
find("agentConfirmOffYes").clicked.emit()
app.processEvents()
assert calls == [False] and not find("agentConfirmOff").property("visible")
agent._enabled = False; agent.changed.emit(); app.processEvents()

runtime.startWizard()
app.processEvents()
assert "центр" in text("wizardPrompt")
runtime.nextStep()
radio.frame = [1500, 1500, 1000, 1500]
runtime._tick(); runtime.nextStep()  # roll without movement -> human error
app.processEvents()
assert "Рух не помічено" in text("stepError"), text("stepError")

panel.deleteLater()
app.processEvents()
from PySide6.QtCore import QCoreApplication, QEvent
QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
assert not runtime.active, "closing the panel must stop polling"
assert not runtime.wizardActive, "closing the panel must cancel the wizard"
print("ok")
"""


class ControllerPanelQmlTests(unittest.TestCase):
    def test_panel_shows_status_and_drives_wizard(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT],
            cwd=Path(__file__).resolve().parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok", result.stdout)

    def test_preflight_shows_controller_row(self):
        script = r"""
import sys
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication(sys.argv)
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path("PreflightPanel.qml").resolve())))
panel = component.create()
assert panel is not None, [e.toString() for e in component.errors()]
def row():
    checks = panel.property("checks")
    checks = checks.toVariant() if hasattr(checks, "toVariant") else checks
    return next(c for c in checks if c["label"] == "Пульт")
assert row()["state"] == "unavailable"
for health, state in (("ready", "ready"), ("attention", "attention"), ("problem", "error"), ("unknown", "unavailable")):
    panel.setProperty("controllerHealth", health)
    panel.setProperty("controllerDetail", "деталь")
    assert row()["state"] == state, (health, row())
    assert row()["detail"] == "деталь"
assert panel.stateLabel("attention") == "Потрібна дія"
print("ok")
"""
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).resolve().parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
