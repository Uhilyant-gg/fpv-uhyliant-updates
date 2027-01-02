"""The viewer's strip and its questions, the pilot's eye on the bar with its list (owner 2026-12-11, 2026-12-25); a stand-in agent."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys, time
import faulthandler

faulthandler.enable()
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401 - QQuickItem* properties readable
from PySide6.QtTest import QTest

app = QGuiApplication(sys.argv)


class Agent(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.v = {"controlRole": "reader", "pilotLabel": "станція «ПК А» (Іван)", "stations": [], "offer": {},
                  "offerFrom": "", "pilotState": "", "canTakeOver": False, "message": "", "roleNote": "",
                  "handoverHint": "", "handoverAsk": False, "handoverAsked": False, "radioReady": True}
        self.calls = []

    def set(self, **kw):
        self.v.update(kw)
        self.changed.emit()

    controlRole = Property(str, lambda s: s.v["controlRole"], notify=changed)
    pilotLabel = Property(str, lambda s: s.v["pilotLabel"], notify=changed)
    stations = Property("QVariantList", lambda s: s.v["stations"], notify=changed)
    offer = Property("QVariantMap", lambda s: s.v["offer"], notify=changed)
    offerFrom = Property(str, lambda s: s.v["offerFrom"], notify=changed)
    pilotState = Property(str, lambda s: s.v["pilotState"], notify=changed)
    canTakeOver = Property(bool, lambda s: s.v["canTakeOver"], notify=changed)
    message = Property(str, lambda s: s.v["message"], notify=changed)
    roleNote = Property(str, lambda s: s.v["roleNote"], notify=changed)
    radioReady = Property(bool, lambda s: s.v["radioReady"], notify=changed)
    handoverHint = Property(str, lambda s: s.v["handoverHint"], notify=changed)
    handoverAsk = Property(bool, lambda s: s.v["handoverAsk"], notify=changed)
    handoverAsked = Property(bool, lambda s: s.v["handoverAsked"], notify=changed)

    @Slot(str)
    def offerTo(self, i): self.calls.append(("offerTo", i))
    @Slot()
    def cancelOffer(self): self.calls.append(("cancelOffer",))
    @Slot()
    def acceptOffer(self): self.calls.append(("acceptOffer",))
    @Slot()
    def declineOffer(self): self.calls.append(("declineOffer",))
    @Slot()
    def takeOver(self):
        if self.v["handoverAsk"] and not self.v["handoverAsked"]:
            self.set(handoverAsked=True)
        else:
            self.calls.append(("takeOver",))
    @Slot()
    def forgetAsked(self): self.calls.append(("forgetAsked",)); self.set(handoverAsked=False)


agent = Agent()
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty("cameraAgent", agent)
engine.loadData('''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 id: w
 width: 1100; height: 620; visible: true
 Theme { id: theme }
 Rectangle { anchors.fill: parent; color: "#2d3b2a" }
 Rectangle { id: bar; anchors.left: parent.left; anchors.right: parent.right; height: 48; color: "#101820" }
 ControlHandover { id: handover; objectName: "handover"; anchors.top: bar.bottom; anchors.topMargin: 6; anchors.horizontalCenter: parent.horizontalCenter }
 ViewersButton { objectName: "viewers"; anchors.right: bar.right; anchors.rightMargin: 60; anchors.verticalCenter: bar.verticalCenter }
}
'''.encode('utf-8'), QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
assert engine.rootObjects(), "loads"
w = engine.rootObjects()[0]
w.requestActivate(); QTest.qWaitForWindowActive(w)

def pump(seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)

def find(name):
    item = w.findChild(QObject, name)
    if item is None:  # a Repeater's delegate: looked for among the visual children
        stack = []
        for popup in w.findChildren(QObject):
            if popup.metaObject().indexOfProperty("contentItem") >= 0 and popup.property("contentItem") is not None:
                stack.append(popup.property("contentItem"))
        while stack and item is None:
            node = stack.pop()
            if node.objectName() == name:
                item = node
            stack.extend(node.childItems())
    assert item is not None, name
    return item

pump()
assert find("handover").property("visible"), "a reader always sees who steers"
assert find("controlWho").property("text") == "Лише перегляд · керує станція «ПК А» (Іван)"
assert not find("takeOverButton").property("visible"), "the pilot is alive: no takeover"
assert not find("viewers").property("visible"), "the eye is the pilot's"
assert not find("controlVideo").property("visible"), "its video is here"
find("handover").setProperty("videoElsewhere", True)
pump()
assert find("controlVideo").property("visible")
assert find("controlVideo").property("text") == "відео, тепловізор і звук ідуть лише їй"
if os.environ.get("STRIP_SHOT"):
    w.grabWindow().save(os.environ["STRIP_SHOT"])
agent.set(canTakeOver=True, radioReady=False)
pump()
assert find("takeOverButton").property("visible") and not find("takeOverButton").property("enabled")
assert find("takeOverRadio").property("visible") and find("takeOverRadio").property("text") == "Підключіть пульт"
agent.set(radioReady=True)
pump()
assert find("takeOverButton").property("enabled") and not find("takeOverRadio").property("visible")
agent.set(canTakeOver=False)
find("handover").setProperty("videoElsewhere", False)
pump()

# Offered: the question opens by itself; «Прийняти» calls the agent.
agent.set(offerFrom="станція «ПК А» (Іван)")
pump(0.4)
popup = find("offerPopup")
assert popup.property("opened")
assert find("offerText").property("text") == "Станція «ПК А» (Іван) передає вам дрон — прийняти?"
# audit 2.1.26 A1: this radio's ARM switch is off while the drone flies armed: said in red, «Прийняти» greyed.
hint = "Поставте тумблери так, як їх тримає дрон: «ARM» (канал 5): у дрона вгорі (2012), у вас внизу (988)."
agent.set(handoverHint=hint)
pump(0.3)
assert find("offerMatch").property("visible") and find("offerMatch").property("text") == hint
assert not find("acceptOffer").property("enabled")
# The longest hint (an ARM switch not known yet, three switches named) stays inside the window, buttons too.
import arm_block

radio, drone = [1500] * 4 + [988] * 12, [1500] * 16
raised = [1500] * 4 + [2012] * 12
# In the air: a part of the list only.
flying = dict(flying=[1500] * 4 + [1000] * 11 + [2012], switches=None, armed=None, whole=False, kept=True)
air = arm_block.handover_why(raised, **flying)
assert "як їх тримає дрон" in air
unseen = arm_block.handover_why(raised, [1500] * 4 + [1000] * 12, None, None, True, whole=False)
assert "ще раз" in unseen
# Channels the drone reads as 0: not named yet, and modes that are.
nobody = [1500] * 4 + [2012] + [0] * 11
zeros = arm_block.handover_why(raised, take=True, mode="RTL", **{**flying, "flying": nobody})
modes = [{"channel": 4, "name": "ARM", "kind": "arm", "armUs": [[1200, 2201]]}]
modes += [{"channel": ch, "name": "функція 153", "kind": "mode"} for ch in range(5, 16)]
given = arm_block.handover_why(raised, nobody, modes, True, True, kept=True)
assert "ще раз" in zeros and "ще раз" in given
for longest in (air, unseen, zeros, given, arm_block.handover_why(radio, drone, None, False, whole=False)):
    agent.set(handoverHint=longest)
    pump(0.3)
    button, body = find("acceptOffer"), popup.property("contentItem")
    bottom = button.mapToItem(body, 0, button.height()).y()
    assert find("offerMatch").height() >= find("offerMatch").property("implicitHeight") and bottom <= body.height() + 1, (
        bottom, body.height())
shot = os.environ.get("SHOT")
if shot:
    pump(0.3)
    w.grabWindow().save(shot)
# A knob this radio may not have: a question, answered by the second press.
agent.set(handoverAsk=True)
pump(0.2)
assert find("acceptOffer").property("enabled") and find("acceptOffer").property("text") == "Прийняти"
agent.set(handoverAsked=True)
pump(0.2)
assert find("acceptOffer").property("text") == "Так, усе одно"
agent.set(handoverHint="", handoverAsk=False, handoverAsked=False)
pump(0.2)
assert not find("offerMatch").property("visible") and find("acceptOffer").property("enabled")
find("acceptOffer").clicked.emit()
assert agent.calls[-1] == ("acceptOffer",)
agent.set(offerFrom="")
pump(0.4)
assert not popup.property("opened")
assert ("declineOffer",) not in agent.calls, "closed because it was accepted, not declined"

# The pilot silent ≥10 s: «Забрати керування» with its confirmation.
agent.set(pilotState="мовчить 12 с", canTakeOver=True)
pump()
assert find("controlSilent").property("text") == "мовчить 12 с"
assert find("takeOverButton").property("visible")
find("takeOverButton").clicked.emit(); pump(0.4)
assert find("takeOverText").property("text") == "Станція «ПК А» (Іван) мовчить 12 с. Забрати керування?"
linked = arm_block.handover_why(radio, drone, [], False, take=True)
assert "прив’язаний" in linked
starter = [{"channel": 5, "name": "функція 179", "kind": "mode", "ground": True}]
starter = arm_block.handover_why(radio, [1500] * 4 + [1900] * 12, starter, False, arm_named=True)
assert "як у дрона" in starter
for hint in (arm_block.handover_why(radio, drone, None, False, take=True, whole=False), linked, unseen, zeros, starter,
             arm_block.handover_why(raised, take=True, **flying), given):
    agent.set(handoverHint=hint)
    pump(0.3)
    button, body = find("confirmTakeOver"), find("takeOverPopup").property("contentItem")
    bottom = button.mapToItem(body, 0, button.height()).y()
    match = find("takeOverMatch")
    assert match.height() >= match.property("implicitHeight") and bottom <= body.height() + 1, hint
agent.set(handoverHint="Тумблери стоять не так, як у дрона: «ANGLE» (канал 6): у дрона 1900, у вас 988. Перемикайте, доки цей напис не зникне.")
pump(0.2)
assert find("takeOverMatch").property("visible") and not find("confirmTakeOver").property("enabled")
# A question: the first press asks again, in the same window, the second takes the drone.
agent.set(handoverHint=unseen, handoverAsk=True)
pump(0.2)
button = find("confirmTakeOver")
assert button.property("enabled") and button.property("text") == "Так"
button.clicked.emit(); pump(0.3)
assert find("takeOverPopup").property("opened") and ("takeOver",) not in agent.calls
assert button.property("enabled") and button.property("text") == "Так, усе одно"
find("takeOverPopup").close(); pump(0.4)  # «Ні», Esc: opened anew it asks anew
assert agent.calls[-1] == ("forgetAsked",)
find("takeOverButton").clicked.emit(); pump(0.4)
assert button.property("text") == "Так"
agent.set(handoverHint="", handoverAsk=False)
pump(0.2)
# П7 (audit 2.1.52): the pilot came back while the question was open: it goes by itself, nothing is taken.
agent.set(pilotState="", canTakeOver=False); pump(0.4)
assert not find("takeOverPopup").property("opened") and ("takeOver",) not in agent.calls
agent.set(pilotState="мовчить 12 с", canTakeOver=True); pump()
find("takeOverButton").clicked.emit(); pump(0.4)
find("confirmTakeOver").clicked.emit(); pump(0.4)
assert agent.calls[-2:] == [("takeOver",), ("forgetAsked",)] and not find("takeOverPopup").property("opened")

# On the line but not steering (audit 2026-12-31, M2): said as such, never «мовчить».
agent.set(pilotState="не керує 31 с", canTakeOver=True); pump()
assert find("controlSilent").property("visible") and find("controlSilent").property("text") == "не керує 31 с"
find("takeOverButton").clicked.emit(); pump(0.4)
assert find("takeOverText").property("text") == "Станція «ПК А» (Іван) не керує 31 с. Забрати керування?"
agent.set(pilotState="", canTakeOver=False); pump(0.4)
assert not find("controlSilent").property("visible") and not find("takeOverPopup").property("opened")

# The pilot: nothing over the video; an eye on the bar only while another station watches.
agent.set(controlRole="pilot", stations=[], canTakeOver=False)
pump()
eye, listed = find("viewers"), find("viewersList")
assert not find("handover").property("visible") and not eye.property("visible"), "alone: nothing to show"
agent.set(stations=[{"id": "bbbb", "station": "ПК Б", "pilot": "Олена", "label": "станція «ПК Б» (Олена)"},
                    {"id": "cccc", "station": "ПК В", "pilot": "Іван", "label": "станція «ПК В» (Іван)"}])
pump()
assert not find("handover").property("visible"), "the strip over the video is the viewer's only (owner 2026-12-25)"
assert eye.property("visible") and find("viewersCount").property("text") == "2"
eye.clicked.emit(); pump(0.4)
assert listed.property("opened") and find("viewersTitle").property("text") == "Дивляться: 2"
assert find("viewersNote").property("text") == "Кому передати керування?" and not find("cancelOfferButton").property("visible")

# A long station name is read whole, on two lines (small screens audit F9: it was cut with «…»).
long = "станція «Ноутбук біля майданчика запуску» (Олександр)"
agent.set(stations=[{"id": "bbbb", "label": long}, {"id": "cccc", "label": "станція «ПК В» (Іван)"}])
pump()
name = find("viewerName_bbbb")
assert name.property("lineCount") >= 2 and not name.property("truncated"), (name.property("lineCount"), name.width())
assert name.height() >= name.property("implicitHeight") - 1
find("handOverTo_cccc").clicked.emit(); pump(0.2)
assert agent.calls[-1] == ("offerTo", "cccc")
agent.set(offer={"station": "ПК В", "label": "станція «ПК В» (Іван)", "leftS": 12}); pump()
assert listed.property("opened"), "the same place says what it waits for"
assert find("viewersTitle").property("text").replace("\u00a0", " ") == "Чекаю відповіді: станція «ПК В» (Іван) · 12 с"
assert find("viewersNote").property("text") == "Поки не прийме, керуєте ви."
find("cancelOfferButton").clicked.emit(); pump()
assert agent.calls[-1] == ("cancelOffer",)
agent.set(offer={}); pump()
assert find("viewersTitle").property("text") == "Дивляться: 2", "no answer: whom to hand it to, again"
# Waiting, and the other station went away: the offer can still be taken back.
agent.set(offer={"station": "ПК В", "label": "станція «ПК В» (Іван)", "leftS": 3}, stations=[]); pump()
assert eye.property("visible") and find("cancelOfferButton").property("visible")
# It accepted: this station only watches now, the list goes by itself.
agent.set(offer={}, controlRole="reader"); pump(0.4)
assert not listed.property("opened") and not eye.property("visible") and find("handover").property("visible")
print("ok", flush=True)
# QML goes first, the way main.py ends the station. os._exit with the engine still alive crashed on Windows with
# PySide6 6.8.3 (0xC0000005 after «ok», every run): find() above made PySide wrap QML's own popup items, and the
# PySide/Qt libraries' teardown at process exit then touched them (release runs 48765422260…48772618634).
from PySide6.QtCore import QEvent

w.deleteLater()
app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
engine.deleteLater()
app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
del w, engine
"""


def test_the_strip_and_its_windows():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    if sys.platform == "win32":
        env.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # else no text has any size there
    result = subprocess.run(
        [sys.executable, "-"],
        input=SCRIPT,
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    # A crash after «ok» (the process ending) fails too: the station ends the same way.
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]
