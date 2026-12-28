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
    name = None  # which radio it is: a joystick cannot say
    def poll(self):
        return [{"vendorId": 0x1209, "productId": 0x4F54, "name": "EdgeTX Radio", "channels": list(self.frame),
                 "radio": self.name}]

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
assert text("controllerStatusLine") == "Пульт не підключено" and text("controllerStatusText") == "", "no channels read yet"
assert "USB Serial" in text("controllerStepText_usb") and find("controllerSteps").property("visible")
assert panel.property("cardLevel") == "off", "nothing plugged in is no fault: a grey card, not a red one"
assert not find("controllerNumbers").property("visible"), "no wall of «—»"
assert not find("controllerAgeChart").property("visible"), "no empty chart"
assert find("controllerRecheck").property("visible")
assert not find("configureController").property("visible"), "no radio: no stick setup"
find("controllerRecheck").clicked.emit(); app.processEvents()  # «Перевірити пульт» looks at once
line = text("controllerStatusLine") + " " + text("controllerStatusText")
assert line.startswith("Пульт: потрібна увага видно лише 4 канали") and "поставте наш скрипт" in line, line
assert panel.property("radioName") == "EdgeTX Radio"
# The radio itself is on USB too and has a problem of its own: it is told, the gamepad does not hide it.
radio.diagnosis = lambda: {"stage": "silent", "port": "COM19"}
actions.setWatching(True); actions.poll(); app.processEvents()
assert text("controllerStatusText") == "Працює лише джойстик, ним дроном не керують.", text("controllerStatusText")
told = text("controllerStepText_data")
assert "якщо це пульт" in told.lower() and "ще не налаштований" in told and "LUA" in told, told
assert find("controllerInstructions").property("visible"), "the way to the steps"
assert not find("controllerSummary").property("visible"), "no «Пульт підключено» of the gamepad over it"
del radio.diagnosis
actions.poll(); actions.setWatching(False); app.processEvents()
assert "EdgeTX Radio" in text("controllerSummary")
assert "Налаштуйте" in text("controllerSummary")
find("controllerMore").setProperty("open", True); app.processEvents()
assert find("controllerInstructions").property("visible"), "no script yet: the way to it is offered"
asked = []
panel.instructionsRequested.connect(lambda: asked.append(1))
find("controllerInstructions").clicked.emit()
assert asked == [1]
assert panel.findChild(QObject, "configureController").property("visible")
assert text("swapChannel") == "не призначено"
find("assignSwap").clicked.emit(); app.processEvents()
assert text("swapChannel") == "не призначено" and "який це пульт" in text("swapMessage"), "nothing to keep it for"
radio.name = "tx16s 00000000000000aa"
actions.poll(); app.processEvents()
assert not find("swapMessage").property("visible"), text("swapMessage")
find("assignSwap").clicked.emit()
app.processEvents()
assert text("swapChannel") == "слухаю…" and text("controllerActionPos_swap") == "Перемкніть тумблер, яким міняти потоки…"
for value in (1000, 1000, 2000, 2000, 2000, 2000):
    radio.frame = [1500, 1500, value, 1500]
    actions.poll()
app.processEvents()
assert text("swapChannel") == "Канал 3 · тумблер" and text("swapMessage") == "Потоки міняє канал 3"
actions.setWatching(True); actions.poll(); app.processEvents()
assert actions.channels == [1500, 1500, 2000, 1500], actions.channels
assert actions.channelRoles[2] == "Поміняти потоки місцями"
assert text("controllerActionChannel_ircut") == "не призначено"
find("controllerAssign_ircut").clicked.emit()
app.processEvents()
assert text("controllerActionChannel_ircut") == "слухаю…" and text("controllerActionPos_ircut") == "Перемкніть тумблер…"
radio.frame = [1500, 1500, 1000, 1500]

# «Керування дроном»: no switch (owner 2026-12-10); its state, the failsafe in one row.
agent.changed.emit(); app.processEvents()  # the agent tells its state twice a second
assert find("agentSwitch") is None and find("agentConfirm") is None and find("agentHoldReset") is None
assert text("agentState") == "пульт як джойстик: керувати дроном можна лише через наш скрипт (усі канали)", text("agentState")
assert find("controllerFailsafeRow") is not None, "the failsafe is always in sight"
find("controllerFailsafeRow").setProperty("expanded", True); app.processEvents()
assert find("agentDetails").property("visible")
assert find("agentFailsafe_stop").property("checked") and text("agentFailsafe_stop") == "Без сигналу (рекомендовано)"
assert not find("agentHoldField").property("visible"), "seconds only with «Тримати»"
assert text("agentFailsafeText") == "Спрацює фейлсейв дрона."
find("agentFailsafe_hold").clicked.emit()
app.processEvents()
assert agent.failsafe == "hold" and find("agentHoldField").property("visible")
assert text("agentFailsafe_hold") == "Тримати" and text("agentHoldField") == "3"
field = find("agentHoldField")
field.setProperty("text", "4,5")
field.editingFinished.emit()
app.processEvents()
assert agent.holdSeconds == 4.5 and text("agentHoldField") == "4,5"
said = text("agentFailsafeText")
assert said.startswith("Дрон летить з останнім положенням стіків увесь цей час") and "ACRO" in said
colour = find("agentFailsafeText").property("color")
field.setProperty("text", "600"); field.editingFinished.emit(); app.processEvents()
assert agent.holdSeconds == 600 and text("agentHoldField") == "600"
assert text("agentFailsafeText") == said and find("agentFailsafeText").property("color") == colour, "the same for every value"
# The window is 360 px wide: nothing past its edge. In a real window: without one Qt never finishes the layout (CI on Linux
# measured 346 px in the middle of it, Windows 0).
from PySide6.QtQuick import QQuickWindow
import time
window = QQuickWindow()
window.resize(360, 700)
assert panel.setProperty("parent", window.contentItem())
panel.setProperty("width", 336); panel.setProperty("height", 700)
window.show()
def past_the_edge():
    details, out = find("agentDetails"), []
    for name in ("agentFailsafe_stop", "agentFailsafe_hold", "agentHoldField", "agentFailsafeText"):
        item = find(name)
        right = item.mapToItem(details, item.width(), 0).x()
        if not (item.width() > 20 and 200 < details.width() <= 316 and right <= details.width() + 0.5):
            out.append((name, item.width(), right, details.width()))
    return out
until, good = time.monotonic() + 5, 0
while time.monotonic() < until and good < 20:  # the layout takes several turns: right only when it stays right
    app.processEvents(); time.sleep(0.01)
    good = 0 if past_the_edge() else good + 1
assert good == 20, past_the_edge()
assert text("agentMessage") == "" and not find("agentHoldNote").property("visible"), "no question, no warning"
agent._session, agent._status = True, {"holdLive": True}  # an older agent on this camera
agent.changed.emit(); app.processEvents()
assert find("agentHoldNote").property("visible") and "триматиме 10 с" in text("agentHoldNote")
assert find("agentHoldNote").property("color") == colour
agent._session, agent._status = False, {}
agent.changed.emit(); app.processEvents()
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
    frame = [1500, 1500, 1000, 1500, 1000, 1500, 1000, 1000] + [1500] * 8  # K7 up (EdgeTX: up = low)
    def _channels(self):
        self._controller, self._unit, self._via = "radio", "us", "script"
        self._raw_sticks, self._said = [1500, 1500, 1000, 1500], "tx16s 00000000000000aa"
        return list(self.frame)

app = QGuiApplication(sys.argv)
folder = Path(tempfile.mkdtemp())
(folder / "a.json").write_text(
    '{"last": "tx16s 00000000000000aa", "radios": {"tx16s 00000000000000aa": {"actions": {"rec": {"channel": 6, "low": 1000, "high": 2000}, "pip": {"channel": 6, "low": 1000, "high": 2000},'
    ' "swap": {"channel": 4, "low": 1000, "high": 2000}, "zoom": {"channel": 7, "low": 1000, "high": 2000},'
    ' "target": {"channel": 9, "low": 1000, "high": 2000}}}}}',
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
assert not find("configureController").property("visible"), "no stick setup through our script"
assert "ще не сказав" in panel.property("fcText"), "FC setup unknown: the old warning stays"
find("controllerMore").setProperty("open", True); app.processEvents()
assert find("controllerInstructions").property("visible"), "the way to the script is always in the fold"
assert find("controllerBottomRow").property("visible")
tile = find("controllerNumbers").property("items").toVariant()[0]
assert tile["value"] == "16" and tile["label"] == "Канали", tile
assert panel.property("fitHeight") > 200
# Two actions on K7 (an old file): said, with a fix.
assert find("controllerConflict_6").property("visible")
assert text("controllerActionPos_rec") == "вгору · пише" and text("controllerActionPos_zoom") == "1,0×"
# «Захват цілі» on one three-position switch: its row, its live position (the radio is at 1500 = the middle).
assert find("controllerAction_target") is not None
assert text("controllerActionChannel_target") == "Канал 10 · тумблер", text("controllerActionChannel_target")
assert text("controllerActionPos_target") == "посередині · захват", text("controllerActionPos_target")
actions.learn("target"); app.processEvents()
assert text("controllerActionPos_target") == "Натисніть/перемкніть тумблер захвату…"
actions.cancelLearning(); app.processEvents()
# The flight controller says K5 is its ARM: «Поміняти потоки» comes off it, said once.
actions.noteFcTelemetry({"fcSwitches": [{"channel": 4, "name": "ARM", "kind": "arm", "block": True},
                                        {"channel": 5, "name": "ANGLE, HORIZON", "kind": "mode", "block": True}]})
actions.poll(); app.processEvents()
assert panel.property("fcText") == "Польотник: К5 = ARM · К6 = ANGLE, HORIZON — ці тумблери станція не бере."
assert text("swapChannel") == "не призначено" and "ARM польотника" in text("swapMessage")
assert text("controllerStatusLine") == "Пульт: потрібна увага", text("controllerStatusLine")
assert find("controllerStep_drone") is not None, "③ the drone's step is in the card"
actions.noteFcTelemetry({"flightMode": "HORIZON", "fcSwitches": [{"channel": 4, "name": "ARM", "kind": "arm", "block": True},
                                        {"channel": 5, "name": "ANGLE, HORIZON", "kind": "mode", "block": True}]})
app.processEvents()
assert find("controllerFcMode").property("value") == "Канал 6 · HORIZON", find("controllerFcMode").property("value")
agent._state_look(); app.processEvents()
assert text("agentState") == "польотник не знайдено на порту камери", text("agentState")
assert text("controllerStepText_drone") == "польотник не знайдено на порту камери", text("controllerStepText_drone")
# A radio that does not say which one it is: the reason names «Як налаштувати пульт», so the button is there.
assert not find("controllerHowTo").property("visible")
said, ScriptRadio._channels = ScriptRadio._channels, lambda self: (said(self), setattr(self, "_said", None))[0]
import time as _time
actions.poll(); _time.sleep(0.6); actions.poll(); app.processEvents()
assert "який це пульт" in text("swapMessage") and find("controllerHowTo").property("visible"), text("swapMessage")
ScriptRadio._channels = said
actions.poll(); app.processEvents()
assert "який це пульт" not in text("swapMessage") and not find("controllerHowTo").property("visible")
# A second radio or a flight controller on USB: which one is read is said, beside whatever else is wrong.
actions._source.diagnosis = lambda: {"stage": "ok", "port": "COM3", "others": ["COM11"]}
actions.setWatching(True); actions.poll(); app.processEvents()
assert "Пульт читаю з COM3. На COM11 ще один пристрій" in text("controllerStatusText"), text("controllerStatusText")
actions._source.diagnosis = lambda: {"stage": "ok", "port": "COM3"}
actions.poll(); app.processEvents()
assert "COM11" not in text("controllerStatusText")
actions.setWatching(False)
if os.environ.get("PULT_SHOT"):
    from PySide6.QtQuick import QQuickWindow
    shot = QQuickWindow(); shot.resize(640, 1000); shot.setColor("#121a23")
    panel.setProperty("parent", shot.contentItem()); panel.setProperty("width", 640); panel.setProperty("height", 1000)
    shot.show()
    for _ in range(20): app.processEvents()
    shot.grabWindow().save(os.environ["PULT_SHOT"])
# The settings and the flight screen show the same window; in the hub only the × is gone.
hub = component.create()
hub.setProperty("inHub", True)
side = component.create()
side.setProperty("width", 360); side.setProperty("height", 900)
app.processEvents()
def head(inst):
    def walk(item):
        if item.objectName() == "controllerHeader":
            return item
        for child in item.childItems():
            found = walk(child)
            if found is not None:
                return found
    return walk(inst)
assert head(hub).property("closable") is False and head(side).property("closable") is True
hub.deleteLater(); side.deleteLater()
find("controllerFixConflict_6").clicked.emit(); app.processEvents()
assert find("controllerConflict_6") is None or not find("controllerConflict_6").property("visible")
assert "один тумблер" not in text("controllerStatusLine")

# Bench 2.1.45, bug 6: the controls stay «on» at the home screen, where nothing goes to the drone: no «потрібна увага».
# Bug 10: the green card is one line high, not half empty where the three steps were.
from PySide6.QtQuick import QQuickWindow
import time
win = QQuickWindow(); win.resize(360, 900); panel.setProperty("parent", win.contentItem())
panel.setProperty("width", 360); panel.setProperty("height", 900); win.show()
def settle():
    end = time.monotonic() + 0.4
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.005)
settle()
tall = find("controllerStatusCard").property("height")
assert text("controllerStatusLine") == "Пульт: потрібна увага" and tall > 80, tall
agent._devices.activeId, agent._device, agent._enabled, agent._session = "", "cam", True, True
agent._status, agent._status_at = {"state": "idle"}, time.monotonic()
agent.changed.emit(); settle()
assert agent.state["level"] == "off", agent.state
assert text("controllerStatusLine").startswith("Пульт підключено"), text("controllerStatusLine")
low = find("controllerStatusCard").property("height")
assert low < 60 < tall, (low, tall)

# Bench 2.1.47, bug 9: «Вік команд пульта на дроні» on the home screen kept the last flight's «18 мс зараз».
def age_now():
    return find("controllerAgeChart").property("nowText")
agent._devices.activeId = "cam"
agent._status, agent._status_at = {"state": "active", "ageMs": 18}, time.monotonic()
agent.changed.emit()
for _ in range(10): actions.noteLink(agent.link)
app.processEvents()
assert find("controllerAgeChart").property("hasData") and age_now() == "18", (agent.link, age_now())
agent._enabled = False  # the flight is over
agent.changed.emit()
for _ in range(10): actions.noteLink(agent.link)
app.processEvents()
assert agent.link == {"on": False} and age_now() == "—", age_now()

print("ok")
"""


class ControllerPanelQmlTests(unittest.TestCase):
    def test_panel_shows_status_and_drives_wizard(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
        if sys.platform == "win32":
            env["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"  # else no text has any width there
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
