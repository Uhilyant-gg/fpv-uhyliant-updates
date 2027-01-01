"""The «Інструкції» window: the radio's steps and the script written onto the radio by itself."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from radio_setup import RadioSetup
from video_firewall import VideoFirewall

app = QGuiApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
card = tmp / "card"
(card / "RADIO").mkdir(parents=True); (card / "MODELS").mkdir()
drives = [card]
setup = RadioSetup(find=lambda: list(drives))
engine = QQmlEngine()
from PySide6.QtCore import QMetaObject, Q_ARG
from controller_actions import ControllerActions
class Radio:
    def __init__(self): self.told, self.devices = [], []
    def setWatched(self, on): self.told.append(on)
    def diagnosis(self): return {"stage": "no-port", "port": ""}
    def poll(self): return list(self.devices)
radio = Radio()
actions = ControllerActions(radio, tmp / "a.json")
engine.rootContext().setContextProperty("controllerActions", actions)
engine.rootContext().setContextProperty("radioSetup", setup)
asked = []
firewall = VideoFirewall(check=lambda platform: "missing", allow=lambda platform: asked.append(1) or "ok",
                         platform="win32", run_async=False)
engine.rootContext().setContextProperty("videoFirewall", firewall)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path("InstructionsPanel.qml").resolve())))
panel = component.create()
assert panel is not None, [e.toString() for e in component.errors()]
import time
def until(what):  # the drives are looked at by a thread of their own
    end = time.monotonic() + 20
    while not what() and time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)
    assert what()
until(lambda: setup.installed)
assert radio.told == [True], "the instructions are open: the radio's port is tried again sooner"

def find(name):
    found = []
    def walk(item):
        if item.objectName() == name:
            found.append(item)
        for child in item.childItems() if isinstance(item, QQuickItem) else item.findChildren(QQuickItem):
            walk(child)
    walk(panel)
    return found[0] if found else None

assert (card / "SCRIPTS" / "FUNCTIONS" / "uhpult.lua").is_file(), "opening the instructions writes the script"
assert find("instructionsCard").property("text").startswith("✓ Скрипт уже на пульті")
assert find("instructionsStep1").property("done") is True
# This card has no settings file the station knows: the two steps on the radio stay, with the reason.
number = lambda step: find("instructionsStep%d" % step).property("number")
assert setup.settingsReason and setup.settingsReason in find("instructionsRadioReason").property("text")
assert [number(n) for n in (1, 2, 3, 4, 5)] == [1, 2, 3, 4, 5]
assert "кроки 2–5" in find("instructionsGuide_radio").parentItem().property("summary")
# The pilot goes on to step 2: the radio is no drive any more, the tick stays; what is not known is not claimed.
drives.clear()
until(lambda: setup.card == "")
card_text = lambda: find("instructionsCard").property("text")
assert find("instructionsStep1").property("done") is True
assert "який ви підключали як флешку" in card_text() and "Інший пульт" in card_text(), card_text()
assert "Крок 1 зроблено" in find("instructionsGuide_radio").parentItem().property("summary")
# A gamepad is not the radio on «USB Serial»; our script answering is.
radio.devices = [{"vendorId": 1, "productId": 2, "name": "Gamepad", "channels": [1500] * 6}]
actions.poll(); app.processEvents()
assert find("instructionsStep4").property("done") is False and find("instructionsStep5").property("done") is False
radio.devices = [{"vendorId": 0x483, "productId": 0x5740, "name": "R", "channels": [1500.0] * 16, "sticks": [0, 0, 0, 0], "unit": "us", "via": "script"}]
until(lambda: actions.poll() or find("instructionsStep5").property("done"))
assert card_text() == "✓ Скрипт на пульті працює", card_text()
# A write nobody confirmed, and the script answers from the radio: only the second is said.
setup._outcome, setup._unsure = "failed", True; setup.changed.emit(); app.processEvents()
assert "не підтверджено" in setup.message and find("instructionsMessage").property("text") == ""
setup._outcome, setup._unsure = "", False; setup.changed.emit()
radio.devices = []
until(lambda: actions.poll() or not find("instructionsStep5").property("done"))
assert find("instructionsStep1").property("done") is True
assert find("instructionsSave") is None and find("instructionsInstall") is None, "written by itself (owner 2026-12-10)"
assert not find("instructionsBody_radio").property("visible"), "the instructions fold (owner)"
find("instructionsGuide_radio").clicked.emit()
app.processEvents()
assert find("instructionsBody_radio").property("visible"), "a click on the title opens it"
# Set up by the station: two steps, no reason, and the one button only while there is something to put back.
from radio_settings import Settings
shown = lambda name: find(name).property("visible")
assert shown("instructionsStep2") and shown("instructionsStep3") and shown("instructionsStep5")
assert shown("instructionsRadioReason") and not shown("instructionsRadioUndo")
setup._settings, setup._card = Settings("ready", undo="00001"), card; setup.changed.emit(); app.processEvents()
assert not any(shown(n) for n in ("instructionsStep2", "instructionsStep3", "instructionsStep5", "instructionsRadioReason"))
assert number(1) == 1 and number(4) == 2 and shown("instructionsRadioUndo")
assert "далі крок 2" in find("instructionsGuide_radio").parentItem().property("summary")
assert find("instructionsStep1").property("done") is True and find("instructionsStep4").property("done") is False
QMetaObject.invokeMethod(panel, "openGuide", Q_ARG("QVariant", "radio"), Q_ARG("QVariant", 2)); app.processEvents()
assert find("instructionsStep4").property("focused") and not find("instructionsStep2").property("focused")
setup._card = None; setup.changed.emit(); app.processEvents()
assert not shown("instructionsRadioUndo") and find("instructionsStep1").property("done") is True
setup._settings = Settings("failed"); setup.changed.emit(); app.processEvents()
assert find("instructionsStep1").property("done") is False, "the script alone is not all of step 1"
radio.devices = [{"vendorId": 0x483, "productId": 0x5740, "name": "R", "channels": [1500.0] * 16, "sticks": [0, 0, 0, 0], "unit": "us", "via": "script"}]
until(lambda: actions.poll() or find("instructionsStep4").property("done"))
assert find("instructionsStep1").property("done") is True, "the script answers: the radio is set up"
radio.devices = []
until(lambda: actions.poll() or not find("instructionsStep4").property("done"))
panel.setProperty("openStep", 0)
# The UDP guide (owner, 2026-12-04): it says how the video comes now and ticks its steps on UDP.
find("instructionsGuide_udp").clicked.emit()
app.processEvents()
assert find("instructionsBody_udp").property("visible") and not find("instructionsBody_radio").property("visible")
panel.setProperty("transport", "tcp")
app.processEvents()
assert "TCP" in find("instructionsUdpNow").property("text") and not find("instructionsUdpStep1").property("done")
panel.setProperty("transport", "udp")
app.processEvents()
assert find("instructionsUdpNow").property("text") == "✓ Зараз: UDP" and find("instructionsUdpStep6").property("done")
# Step 3: the station adds the firewall rule itself on one press (owner, 2026-12-05).
assert find("instructionsAllowUdp").property("visible") and not find("instructionsUdpStep3").property("done")
find("instructionsAllowUdp").clicked.emit()
app.processEvents()
assert asked == [1] and find("instructionsUdpStep3").property("done")
assert not find("instructionsAllowUdp").property("visible")
# «Перед польотом»: nothing is verified in this test, so nothing is ticked and the pilot's manual items stay.
find("instructionsGuide_preflight").clicked.emit()
app.processEvents()
assert find("instructionsBody_preflight").property("visible")
assert find("preflightCamera").property("done") is False and find("preflightPc").property("done") is False
assert "0 з 10" in str(panel.property("preflightDone")) or panel.property("preflightDone") == 0
# The first live step that is not done is the current one (the radio guide: the script is on the card → step 4).
# w.openInstructions(key, step): jumps to the step and opens its «?».
panel.setProperty("openStep", 0)
panel.metaObject()
QMetaObject.invokeMethod(panel, "openGuide", Q_ARG("QVariant", "wiring"), Q_ARG("QVariant", 4))
app.processEvents()
assert panel.property("openKey") == "wiring" and panel.property("openStep") == 4
assert find("instructionsBody_wiring").property("visible") and not find("instructionsBody_preflight").property("visible")
# A guide opened without a step: its title comes into view in a small window (audit 2.1.52).
from PySide6.QtCore import QPointF
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest
small = QQuickWindow(); small.resize(680, 420); panel.setParentItem(small.contentItem())
panel.setWidth(680); panel.setHeight(420); small.show()
QTest.qWait(50)
for key in ("radio", "preflight"):
    QMetaObject.invokeMethod(panel, "openGuide", Q_ARG("QVariant", key), Q_ARG("QVariant", 0))
    for _ in range(40):  # a slow CI computer
        QTest.qWait(50)
        y = find("instructionsGuide_" + key).mapToScene(QPointF(0, 0)).y()
        if 0 <= y <= 200: break
    y = find("instructionsGuide_" + key).mapToScene(QPointF(0, 0)).y()
    assert 0 <= y <= 200, (key, y)
panel.deleteLater(); app.sendPostedEvents(None, 52); app.processEvents()  # 52: DeferredDelete
assert radio.told == [True, False], radio.told
setup.shutdown()
print("ok")
"""


def test_instructions_write_the_script_onto_the_radio():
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


def test_the_picture_names_the_same_usb_mode_as_its_step():
    """Review of #1008: step 1 asks for «USB Storage (SD)», the picture under it said «USB Serial (VCP)»."""
    here = Path(__file__).resolve().parent
    picture = (here / "InstructionDiagram.qml").read_text(encoding="utf-8")
    assert "USB Storage (SD)" in picture and "USB Serial (VCP)" not in picture
    assert "USB Storage (SD)" in (here / "InstructionsPanel.qml").read_text(encoding="utf-8")


def test_the_radio_guide_is_opened_at_a_step_that_is_always_there():
    """Two steps or five, the first one is the same; «4» was the USB Serial step of the old five."""
    here = Path(__file__).resolve().parent
    for name in ("ControllerSidePopup.qml", "StationSettingsPopup.qml"):
        assert 'openInstructions("radio", 1)' in (here / name).read_text(encoding="utf-8"), name
