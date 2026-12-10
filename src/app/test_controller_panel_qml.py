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
assert text("controllerStatusLine").startswith("✗ Пульт не видно"), "no channels read yet"
assert not find("controllerWizardRow").property("visible"), "no radio: no stick setup"
actions.poll(); app.processEvents()
line = text("controllerStatusLine")
assert line.startswith("⚠ Пульт: як джойстик · 4 канали") and "поставте наш скрипт" in line, line
assert "EdgeTX Radio" in text("controllerSummary")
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
assert "Не вмикається: Пульт не через наш скрипт" in text("agentBlock"), "the reason is said before any click"
assert not switch.property("enabled"), "off and it cannot go on: greyed («Тести 2.1.3»)"
assert find("agentDetails").property("visible"), "the failsafe is always in sight (owner 2026-12-10)"
assert find("agentFailsafe_stop").property("checked")
assert find("agentFailsafe_values") is None and find("agentCapture") is None, "no «Задані положення» (owner 2026-12-10)"
assert not find("agentHold").property("visible"), "the hold time only with «Тримати»"
find("agentFailsafe_hold").clicked.emit()
app.processEvents()
assert agent.failsafe == "hold" and find("agentHold").property("visible")
assert text("agentFailsafe_hold") == "Тримати 3 с, далі без сигналу" and text("agentHoldField") == "3"
assert not find("agentHoldReset").property("enabled"), "3 s is already the recommended one"
field = find("agentHoldField")
field.setProperty("text", "4,5")
field.editingFinished.emit()
app.processEvents()
assert agent.holdSeconds == 4.5 and text("agentFailsafe_hold") == "Тримати 4,5 с, далі без сигналу"
assert find("agentHoldReset").property("enabled")
import os as _os
if _os.environ.get("HOLD_SHOT"):
    from PySide6.QtQuick import QQuickWindow
    shot = QQuickWindow(); shot.resize(720, 1700); shot.setColor("#1d2430")
    panel.setProperty("parent", shot.contentItem()); panel.setProperty("width", 720); panel.setProperty("height", 1700)
    shot.show()
    for _ in range(20): app.processEvents()
    shot.grabWindow().save(_os.environ["HOLD_SHOT"])
find("agentHoldReset").clicked.emit()
app.processEvents()
assert agent.holdSeconds == 3.0 and text("agentHoldField") == "3"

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
assert not switch.property("checked"), "the switch follows the agent after a click (no broken binding)"
agent._enabled = True; agent.changed.emit(); app.processEvents()
assert switch.property("checked"), "control came on: the switch shows it"
switch.setProperty("checked", False); switch.toggled.emit(); app.processEvents()
assert find("agentConfirmOff").property("visible") and not find("agentConfirm").property("visible")
panel.setProperty("confirmAgentOff", False)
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

SCRIPT_RADIO = r"""
import sys, tempfile, os
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from controller_onboarding import ControllerOnboarding
from controller_profile_store import JsonControllerProfileStore
from controller_runtime import ControllerRuntime
from controller_actions import ControllerActions

class Nothing:
    def poll(self):
        return []

class ScriptRadio(ControllerActions):
    # Our uhpult script: 16 channels with the four sticks named.
    frame = [1500, 1500, 1000, 1500, 1000, 1500, 2000, 1000] + [1500] * 8
    def _channels(self):
        self._controller, self._unit, self._via = "radio", "us", "script"
        self._raw_sticks = [1500, 1500, 1000, 1500]
        return list(self.frame)

app = QGuiApplication(sys.argv)
folder = Path(tempfile.mkdtemp())
(folder / "a.json").write_text(
    '{"actions": {"rec": {"channel": 6, "low": 1000, "high": 2000}, "pip": {"channel": 6, "low": 1000, "high": 2000},'
    ' "swap": {"channel": 4, "low": 1000, "high": 2000}, "zoom": {"channel": 7, "low": 1000, "high": 2000}}}',
    encoding="utf-8",
)
runtime = ControllerRuntime(ControllerOnboarding(Nothing(), JsonControllerProfileStore(folder / "c.json")), interval_ms=60000)
actions = ScriptRadio(Nothing(), folder / "a.json")
engine = QQmlEngine()
engine.rootContext().setContextProperty("controllerRuntime", runtime)
engine.rootContext().setContextProperty("controllerActions", actions)
from camera_agent import CameraAgent
class O:
    def __init__(self, **kw): self.__dict__.update(kw)
(folder / "uhagent").write_bytes(b"fake")
agent = CameraAgent(O(activeId="cam"), O(control_host=lambda d: ""), None, O(_link=lambda: {}), actions,
                    O(telemetry={"armed": False}), settings_path=folder / "s.json", binary=folder / "uhagent", run_async=False)
engine.rootContext().setContextProperty("cameraAgent", agent)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path("ControllerPanel.qml").resolve())))
panel = component.create()
assert panel is not None, [e.toString() for e in component.errors()]

def find(name):
    found = []
    def walk(item):
        if item.objectName() == name:
            found.append(item)
        for child in item.childItems():
            walk(child)
    walk(panel)
    return found[0] if found else None

def text(name):
    return find(name).property("text")

actions.poll(); app.processEvents()
assert not find("controllerWizardRow").property("visible"), "no stick setup through our script"
assert "ще не сказав" in text("controllerFcSwitches"), "FC setup unknown: the old warning stays"
# Two actions on K7 (an old file): said, with a fix.
assert find("controllerConflict_6").property("visible")
assert "один тумблер на дві дії" in text("controllerStatusLine")
assert text("controllerActionPos_rec") == "вгору · пише" and text("controllerActionPos_zoom") == "1,0×"
# The flight controller says K5 is its ARM: «Поміняти потоки» comes off it, said once.
actions.noteFcTelemetry({"fcSwitches": [{"channel": 4, "name": "ARM", "kind": "arm", "block": True},
                                        {"channel": 5, "name": "ANGLE, HORIZON", "kind": "mode", "block": True}]})
actions.poll(); app.processEvents()
assert text("controllerFcSwitches") == "Польотник: К5 = ARM · К6 = ANGLE, HORIZON — ці тумблери станція не бере."
assert text("swapChannel") == "не призначено" and "ARM польотника" in text("swapMessage")
assert text("controllerStatusLine").startswith("⚠ Пульт: наш скрипт · 16 каналів · керування дроном: вимкнено")
if os.environ.get("PULT_SHOT"):
    from PySide6.QtQuick import QQuickWindow
    shot = QQuickWindow(); shot.resize(760, 1500); shot.setColor("#121a23")
    panel.setProperty("parent", shot.contentItem()); panel.setProperty("width", 760); panel.setProperty("height", 1500)
    shot.show()
    for _ in range(20): app.processEvents()
    shot.grabWindow().save(os.environ["PULT_SHOT"])
find("controllerFixConflict_6").clicked.emit(); app.processEvents()
assert find("controllerConflict_6") is None or not find("controllerConflict_6").property("visible")
assert text("controllerStatusLine") == "✓ Пульт: наш скрипт · 16 каналів · керування дроном: вимкнено"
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

    def test_script_radio_fc_switches_and_two_actions(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT_RADIO],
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
