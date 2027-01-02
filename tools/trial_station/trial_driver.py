"""The test mode's hands and eyes inside the trial station: finds a control, presses it, turns the wheel, sends Escape,
reads the screen. Only what trial_rules.py lists.

The events are made here and given to the station's own window, so they work while it is behind others or on the second
display, and the owner's mouse and keyboard are never touched. Everything runs on the screen's thread, one step at a time.
"""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path

import trial_rules as rules
from json_store import read_json_dict, write_json_atomic
from PySide6.QtCore import (
    QBuffer,
    QCoreApplication,
    QDir,
    QEvent,
    QIODevice,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAccessible,
    QGuiApplication,
    QImage,
    QInputDevice,
    QMouseEvent,
    QPainter,
    QPointingDevice,
    QPointingDeviceUniqueId,
    QWheelEvent,
)
from PySide6.QtQml import QQmlEngine, QQmlExpression

CHECKS = "test-mode-presets.json"  # the checks of presets that are not over
CLOSE_ON_ESCAPE = 0x10  # QQuickPopup::CloseOnEscape
HINT = "hoverHintTip"  # the tip under the mouse: not a window
MAX_NOTCHES = 20
# The real drone, also behind «Налаштування екрана», whose sample numbers say «armed». Stricter than the station's own
# mayBeArmed() («ask before leaving?»): there no flight controller ever seen = nothing to ask; here it is «not known».
# Fresh data decide; without them it may be armed when a flight is open, when this station's radio steers, when a flight
# controller was seen in this flight, or when the last data known say connected or armed.
MAY_BE_ARMED = """(function(f) {
    if ((cameraAgent.leaveWarning || "") !== "") return true;
    if (f.connected === true && f.health !== "stale") return f.armed !== false;
    return w.connected || flightAlerts.telemetrySeen === true || f.connected === true || f.armed === true;
})(telemetryRuntime.fields)"""
# [the drone of the open flight or "", its data are fresh, armed]
FLIGHT_NOW = """(function(f) {
    return JSON.stringify([devicesModel.activeId, f.connected === true && f.health !== "stale", f.armed]);
})(telemetryRuntime.fields)"""
# The controller says «off» now, and the mode is shut only because this station's radio steers: its switch may start the
# motors at any moment, and the data that would say so come up to 3 s later. Only the words differ, never the refusal.
RADIO_STEERS = """(function(f) {
    return (cameraAgent.leaveWarning || "") !== "" && f.connected === true && f.health !== "stale" && f.armed === false;
})(telemetryRuntime.fields)"""
WATCH_MS = 250
CAMERA_WINDOW = "cameraSettingsDialog"
FLY_LOOK_MS = 500  # before «Політ» the flight controller and the radio are asked so often,
FLY_LOOK_S = 15.0  # and so long at most (the client waits 25 s)
LOOK_MS = 50  # a window that closes is looked at so often,
LOOKS = 30  # so many times before «it did not close»,
GONE = 2  # and is closed when it was gone twice in a row: one whose typing could not be saved opens again at once
FRAME_MS = 3000  # a picture waits so long for the screen's next frame
NOT_OFF = "UH_TRIAL_NOT_OFF"  # the station may restart itself: the new one inherits what was not known, a person's start does not
# After a change of the drone the last one's data still look fresh (3 s). The radio's thread needs as long to open a port
# and hear it (controller_runtime.FIRST_LOOK_S): «Політ» is never pressed sooner after the first look for a radio.
OTHERS_DATA_S = 4.0
AGENT_FRESH_S = 3.0  # an older answer of the camera's agent is no answer
MSP_STATUS = 101  # «armed» of Betaflight and INAV: they say it only when asked
PIPES = r"\\.\pipe"  # Windows' list of the named pipes
MAVLINK_PORT = 14550  # where every station of this computer hears its drone's MAVLink (fc_link)
UNKNOWN = (
    "мотори увімкнено або стан невідомий: тестовий режим не діє, доки польотник не скаже «вимкнено» "
    "(або до перезапуску пробної станції)"
)
STEERED = (
    "дроном керує пульт через цю станцію: мотори зараз вимкнено, але пульт може увімкнути їх будь-якої миті. "
    "Тестовий режим повернеться, коли керування буде вимкнено або після виходу з польоту"
)

OTHER_STATION = (
    "на цьому комп’ютері працює ще одна станція (або програма, що слухає MAVLink): можливо, вона зараз летить. "
    "Закрийте її або відкрийте політ самі"
)
RADIO_HERE = "до цього комп’ютера підключено пульт (або порт, схожий на нього): політ відкриває й залишає лише людина"


def _other_station() -> bool:
    """Another station of this computer runs, and may be flying. To the camera it is another one (trial_main.another_station),
    but the network, the video's and the MAVLink's ports of this computer are shared: a flight beside it is a person's
    choice. Seen by the name it is brought to the front with, in whatever case Windows lists it, which is only looked for
    (a connection would show its window), and by the port where every station hears its drone's MAVLink."""
    import psutil
    import single_instance

    name = single_instance.server_name().removesuffix("-trial")
    folder = PIPES if os.name == "nt" else QDir.tempPath()
    if name.lower() in (found.lower() for found in os.listdir(folder)):
        return True
    held = [c for c in psutil.net_connections("udp") if c.laddr and c.laddr.port == MAVLINK_PORT]
    return any(c.pid != os.getpid() for c in held)


class Refused(Exception):
    """Not done, and why. The text goes to the client."""


class Later(QObject):
    """An answer that is not there yet. ``ready`` gives a function once: it makes the answer (or raises Refused) and may
    run in any thread, so what takes long there does not stop the screen."""

    ready = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.unwanted = False  # the client went away: what it asked for is not done any more

    def refuse(self, why):
        def refused():
            raise Refused(why)

        self.ready.emit(refused)


def png_of(image, under) -> dict:
    """The picture as the client gets it, on the window's own colour. Half a second for a big window."""
    whole = QImage(image.size(), QImage.Format.Format_RGB32)
    whole.fill(under)
    painter = QPainter(whole)
    painter.drawImage(QRectF(whole.rect()), image)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    whole.save(buffer, "PNG")
    return {"png": base64.b64encode(bytes(buffer.data())).decode("ascii")}


def _has(item, prop) -> bool:
    return item.metaObject().indexOfProperty(prop) >= 0


def _kind(item) -> str:
    return item.metaObject().className().split("_QML")[0]


# What Qt itself presses, scrolls or types in; everything else only draws, unless a handler was put into it.
_NATIVE = ("QQuickControl", "QQuickMouseArea", "QQuickFlickable", "QQuickTextInput", "QQuickTextEdit")


def _handlers(item, *kinds) -> bool:
    """A handler that acts on the left button or the wheel (a tile's right click opens its settings: not that one)."""
    return any(
        child.metaObject().className().startswith(kinds)
        and child.property("enabled")
        and (not _has(child, "acceptedButtons") or _left(child.property("acceptedButtons")))
        for child in item.children()
    )


def _left(buttons) -> bool:
    return bool(int(getattr(buttons, "value", buttons)) & Qt.MouseButton.LeftButton.value)


def _takes_press(item) -> bool:
    """A text (for a link in it) and an item with a hover handler also say they take the press, and let it go on."""
    if not item.isEnabled():
        return False
    if _handlers(item, "QQuickTapHandler", "QQuickDragHandler"):
        return True
    return any(item.inherits(kind) for kind in _NATIVE) and item.acceptedMouseButtons() != Qt.MouseButton.NoButton


def _own_button(item) -> bool:
    """A button in its own right (Button, WindowButton, CloseButton say «clicked()»; a MouseArea says it with the event)."""
    return item.metaObject().indexOfSignal("clicked()") >= 0


def _spoken(item) -> str:
    """The name in the accessibility list: what a picture button says about itself."""
    face = QAccessible.queryAccessibleInterface(item)
    return face.text(QAccessible.Text.Name) if face is not None else ""


def _rect(item) -> QRectF:
    return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))


def _mouse(number, parent) -> QPointingDevice:
    """A mouse of the test mode's own: Qt keeps where each mouse was pressed, and the owner's stays out of it."""
    kinds, can = QInputDevice.DeviceType, QInputDevice.Capability
    return QPointingDevice(
        f"trial test mode {number}",
        9000 + number,
        kinds.Mouse,
        QPointingDevice.PointerType.Generic,
        can.Position | can.Scroll | can.Hover,
        1,
        3,
        "",
        QPointingDeviceUniqueId(),
        parent,
    )


def _in_paint_order(items):
    return sorted(items, key=lambda i: i.z())  # stable: equal z keeps the order they were declared in


class Driver:
    def __init__(self, root, rt=None, folder=None):
        self.root = root
        self.rt = rt  # the station's runtimes: without them no flight is opened or left
        self._looked_at = ""  # the camera whose flight controller is asked before «Політ»
        # camera -> {"before": the preset a person had, "set": what the test mode set instead}, while a check goes on
        self._checks_file = folder and Path(folder) / CHECKS
        self._checks = read_json_dict(self._checks_file) if folder else {}
        if rt is not None:
            rt.video_preset_runtime.changed.connect(self._a_person_set)
        self.context = QQmlEngine.contextForObject(root)
        self._expressions = {}  # text -> what qml() made of it
        self._presser, self._roller = _mouse(1, root), _mouse(2, root)
        self._clock = 0
        self._not_off: set[str] = set(
            json.loads(os.environ.get(NOT_OFF) or "[]")
        )  # drones whose motors were not known to be off when they were heard last
        self._drone, self._drone_since = "", float("-inf")
        self._frames = {}  # asked of Qt and not there yet
        self._watch = QTimer(root)
        self._watch.setInterval(WATCH_MS)
        self._watch.timeout.connect(self.watch)
        self._watch.start()

    def watch(self):
        """Remembers what the station forgets: once the flight is left and the data stop, its «armed» is empty, as if
        there had been no drone. Only fresh data of the same drone that say «off» clear it."""
        try:
            flight, fresh, armed = json.loads(self.qml(FLIGHT_NOW))
        except Exception:  # noqa: BLE001 - may_be_armed() cannot read them either and refuses
            return
        if flight and flight != self._drone:
            self._drone, self._drone_since = flight, time.monotonic()
            if "" in self._not_off:  # heard before any flight: whose it was is not known, so this one must say «off»
                self._not_off = self._not_off - {""} | {flight}
        own = time.monotonic() - self._drone_since > OTHERS_DATA_S and self._motors(flight) is not True
        if fresh and armed is False and own:
            self._not_off.discard(self._drone)
        elif flight or (fresh and armed):
            self._not_off.add(self._drone)
        os.environ[NOT_OFF] = json.dumps(sorted(self._not_off))

    def _motors(self, camera, since=float("-inf")) -> bool | None:
        """What the flight controller behind this camera says, read by the camera's own agent and signed with its key
        (True = motors on, None = not known). Unlike the station's telemetry it cannot be another drone's: MAVLink goes
        there through a port of this computer, where any program may be heard first."""
        try:
            agent = self.rt.camera_agent
            if not camera or agent._device != camera or not agent._session:
                return None
            if agent._status_at < since or time.monotonic() - agent._status_at > AGENT_FRESH_S:
                return None
            return agent._status.get("fcArmed")
        except Exception:  # noqa: BLE001 - not known
            return None

    def _tick(self) -> int:
        """A second after the step before at the earliest: two presses are never one double click."""
        self._clock = max(int(time.monotonic() * 1000), self._clock + 1000)
        return self._clock

    def _turn(self, device, point, notches) -> QWheelEvent:
        spot, delta = QPointF(self.root.mapToGlobal(point)), QPoint(0, -120 * notches)
        no = Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase
        source = Qt.MouseEventSource.MouseEventNotSynthesized
        return QWheelEvent(point, spot, QPoint(), delta, *no, False, source, device)

    def _click(self, point):
        # Not sent, only made: Qt writes down where a press begins on its way from the real mouse, or here. Without it the
        # home screen's header took the press for a drag from the corner and moved the window.
        self._turn(self._presser, point, 0)
        spot, at = QPointF(self.root.mapToGlobal(point)), self._tick()
        left, none, plain = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
        for kind, buttons in ((QEvent.Type.MouseButtonPress, left), (QEvent.Type.MouseButtonRelease, none)):
            event = QMouseEvent(kind, point, point, spot, left, buttons, plain, self._presser)
            event.setTimestamp(at)
            at += 30
            QCoreApplication.sendEvent(self.root, event)

    # --- what is there -------------------------------------------------------------------------------------------------
    def qml(self, text):
        """Runs constant QML of this package in Main.qml's context. Each text is made once: Qt compiles every new
        expression anew and keeps 3.6 KB of it until the station closes, and watch() asks four times a second
        (51 MB an hour, 2027-01-02)."""
        expression = self._expressions.get(text)
        if expression is None:
            expression = self._expressions[text] = QQmlExpression(self.context, self.root, text, self.root)
        expression.clearError()
        value = expression.evaluate()
        if expression.hasError():
            raise Refused("QML: " + expression.error().toString())
        return value[0] if isinstance(value, tuple) else value

    @staticmethod
    def _inside(item, text, context):
        """The same for a window or a button: its expression is kept as its child and goes with it. None = an error."""
        straight = Qt.FindChildOption.FindDirectChildrenOnly
        expression = item.findChild(QQmlExpression, text, straight)
        if expression is None:
            expression = QQmlExpression(context, item, text)
            expression.setObjectName(text)
            expression.setParent(item)  # said so, not in the constructor: there Python still deletes it after the call
        expression.clearError()
        value = expression.evaluate()
        return value[0] if isinstance(value, tuple) else value

    def may_be_armed(self) -> bool:
        self.watch()
        try:
            return bool(self._not_off) or self.qml(MAY_BE_ARMED) is not False
        except Exception:  # noqa: BLE001 - not known = may be armed
            return True

    def why_shut(self) -> str:
        try:
            return STEERED if not self._not_off and self.qml(RADIO_STEERS) is True else UNKNOWN
        except Exception:  # noqa: BLE001 - not known
            return UNKNOWN

    def page(self) -> str:
        if self.root.property("setupMode"):
            return rules.SETUP
        return rules.HOME if self.qml("pages.currentIndex") == 0 else rules.FLIGHT

    def popups(self) -> list[tuple[QObject, object]]:
        """The open windows, the lowest first: (window, its item)."""
        found = []
        for popup in self.root.findChildren(QObject):
            if not _has(popup, "closePolicy") or popup.objectName() == HINT or not popup.property("visible"):
                continue
            content = popup.property("contentItem")
            item = content.parentItem() if content is not None else None
            if item is not None and item.isVisible():
                found.append((popup, item))
        if not found:
            return []
        order = _in_paint_order(found[0][1].parentItem().childItems())
        return sorted(found, key=lambda pair: order.index(pair[1]) if pair[1] in order else -1)

    def scene(self):
        """The item everything stands in, the layer of the windows included."""
        item = self.root.contentItem()
        while item.parentItem() is not None:
            item = item.parentItem()
        return item

    def visible(self):
        """(item, the part of the window it is cut to) of everything shown."""
        todo = [(self.scene(), QRectF(0, 0, self.root.width(), self.root.height()))]
        while todo:
            item, clip = todo.pop()
            if not item.isVisible() or item.opacity() <= 0:
                continue
            yield item, clip
            if item.clip():
                clip = clip.intersected(_rect(item))
            todo.extend((child, clip) for child in reversed(item.childItems()))

    def under(self, point: QPointF, item=None):
        """The items under a point of the window, the one on top first."""
        item = self.scene() if item is None else item
        if not item.isVisible() or item.opacity() <= 0:
            return
        inside = item.contains(item.mapFromScene(point))
        if item.clip() and not inside:
            return
        children = list(reversed(_in_paint_order(item.childItems())))
        for child in children:
            if child.z() >= 0:
                yield from self.under(point, child)
        if inside:
            yield item
        for child in children:
            if child.z() < 0:
                yield from self.under(point, child)

    @staticmethod
    def _within(item, ancestor) -> bool:
        while item is not None:
            if item == ancestor:
                return True
            item = item.parentItem()
        return False

    def where(self, item, popups) -> str:
        for popup, popup_item in popups:
            if self._within(item, popup_item):
                return popup.objectName() or "?"
        return self.page()

    def _reachable(self, item, popups):
        """A modal window lets nothing under it be used."""
        above = [i for i, (popup, _) in enumerate(popups) if popup.property("modal")]
        own = next((i for i, (_, popup_item) in enumerate(popups) if self._within(item, popup_item)), -1)
        if above and own < above[-1]:
            raise Refused(f"вікно «{popups[above[-1]][0].objectName()}» відкрите поверх")

    # --- what may be done ----------------------------------------------------------------------------------------------
    def _free(self):
        """Before every step. With motors that run or may run the test mode does nothing at all."""
        if self.may_be_armed():
            raise Refused(self.why_shut())
        if QGuiApplication.mouseButtons() != Qt.MouseButton.NoButton:
            raise Refused("натиснуто кнопку миші: спробуйте ще раз")

    def _radio(self, look=True) -> bool:
        """A radio is on this computer, or may be: seen, a port like its own with whatever on it, the controls on.
        Without one no flight sends sticks; with one the station switches the controls on by itself in a flight."""
        try:
            if look:
                self.rt.controller.observe()
            port = (self.rt.controller.onboarding.source.diagnosis() or {}).get("port")
            seen = self.rt.controller.absent is not True or self.rt.controller_actions.via != ""
            return bool(port) or seen or self.rt.camera_agent.enabled is not False
        except Exception:  # noqa: BLE001 - not known = may be there
            return True

    def _why_not(self, item, name, look=False) -> str:
        """What the list does not tell about the two buttons that open and leave a flight ("" = may be pressed)."""
        if name == rules.FLY:
            # The same button also repeats a failed update of the camera, or leads to one.
            if item.property("mode") != "fly" or item.property("waitsUpdate") is not False:
                return "ця кнопка зараз веде до оновлення камери: його робить лише людина"
        elif name == rules.STREAM or rules.is_preset(name):
            return self._why_no_preset(item, name)
        elif name != rules.LEAVE or self.page() == rules.SETUP:
            return ""
        elif self._motors(self.qml("devicesModel.activeId")) is not False:
            return "камера цього польоту не підтверджує, що мотори вимкнено: із польоту виходить людина"
        return RADIO_HERE if self._radio(look) else ""

    def _why_no_preset(self, item, name) -> str:
        """The same for the list of presets and the row that opens it."""
        if self.qml("w.readOnly") is not False:
            return "цією камерою керує інша станція: її пресет звідси не змінюють"
        if name == rules.STREAM:
            return ""
        if not any(p.objectName() == rules.PRESET_MENU and p.property("channel") == 0 for p, _ in self.popups()):
            return "це список іншої камери: тестовий режим змінює пресет лише камери 1"
        if item.property("off") is not False:
            return "цей пресет камері недоступний"
        if not self._preset_now():
            return (
                "зараз у камери власні значення людини (− / +) або пресет не обрано: після перевірки їх не повернути. "
                "Хай людина спершу обере пресет"
            )
        if self._motors(self.qml("devicesModel.activeId")) is not False:
            return "камера цього польоту не підтверджує, що мотори вимкнено: пресет змінює людина"
        return ""

    def _preset_now(self) -> str:
        """The line that puts back what is set now; "" = none does: the values are a person's own (− / +) or nothing is
        chosen («Як у камері»)."""
        presets = self.rt.video_preset_runtime
        if presets._camera().get("own"):
            return ""
        if presets.auto:
            return "flightBarPresetAuto" + ("2" if presets.autoMode == 2 else "")
        return f"flightBarPreset{presets.activeKey}" if presets._preset(presets.activeKey) else ""

    def _preset_before(self) -> str:
        """What a person had set when this check began. A check begins with the first press and ends when that preset is
        back, or when a person sets something else: what they set is then the one to put back."""
        self._a_person_set()
        check = self._checks.get(self.rt.video_preset_runtime._device_id())
        return check["before"] if check else self._preset_now()

    def _a_person_set(self):
        """At every change of the presets: what the test mode did not set itself ends the check."""
        camera = self.rt.video_preset_runtime._device_id()
        if camera in self._checks and self._preset_now() not in self._checks[camera]["set"]:
            self._note_check(camera, "")

    def _note_check(self, camera, before, *done):
        """Kept on the disk too: a trial started again in the middle of a check knows what to put back."""
        self._checks.pop(camera, None)
        if set(done) - {before}:
            self._checks[camera] = {"before": before, "set": done}
        if self._checks_file is not None:
            write_json_atomic(self._checks_file, self._checks)

    def _may_press(self, where, name) -> bool:
        if rules.may_press(where, name):
            return True
        return where == rules.PRESET_MENU and rules.is_preset(name) and name == self._preset_before()

    def _press_point(self, target, clip) -> QPointF:
        """The middle of the part that takes the press: the control itself, or the line of a row that unfolds."""
        taker = None
        todo = [target]
        while todo and taker is None:
            item = todo.pop(0)
            if item is not target and (_own_button(item) or not item.isVisible()):
                continue
            if _takes_press(item):
                taker = item
            todo.extend(item.childItems())
        if taker is None:
            raise Refused("цей елемент не натискається")
        point = _rect(taker).center()
        if not clip.contains(point):
            raise Refused("елемент поза видимою частиною: спершу прокрутіть")
        top = next((item for item in self.under(point) if _takes_press(item)), None)
        if top is not taker:
            named = top
            while named is not None and not named.objectName():
                named = named.parentItem()
            raise Refused(f"елемент закритий іншим: «{named.objectName() if named is not None else '?'}»")
        return point

    def press(self, name, number=None):
        self._free()
        if not isinstance(name, str) or not name:
            raise Refused("потрібне ім’я елемента")
        popups = self.popups()
        found = [(item, clip) for item, clip in self.visible() if item.objectName() == name]
        if not found:
            raise Refused(f"«{name}» зараз не показано")
        allowed = [pair for pair in found if self._may_press(self.where(pair[0], popups), name)]
        if not allowed:
            raise Refused(f"«{name}» не в переліку дозволених")
        if number is None and len(allowed) > 1:
            raise Refused(f"«{name}» показано {len(allowed)} рази: додайте номер від 1")
        number = 1 if number is None else number
        if type(number) is not int or not 1 <= number <= len(allowed):
            raise Refused(f"номер від 1 до {len(allowed)}")
        target, clip = allowed[number - 1]
        if not target.isEnabled():
            raise Refused(f"«{name}» зараз неактивний")
        self._reachable(target, popups)
        point = self._press_point(target, clip)
        # «Політ» looks for the radio itself, for longer: the first look finds none while its thread sleeps.
        if why := self._why_not(target, name, look=name == rules.LEAVE):
            raise Refused(why)
        if name == rules.FLY:
            return self._fly(self._camera_of(target))
        if rules.is_preset(name):
            before = self._preset_before()
            camera = self.rt.video_preset_runtime._device_id()
            # Before the press: the program may end in the middle of it.
            self._note_check(camera, before, self._preset_now(), name)
            self._click(point)
            # And what came of it: a press that did nothing is not the test mode's choice.
            self._note_check(camera, before, self._preset_now())
            # What the station names now: a camera that takes no presets leaves it as it was.
            return {"pressed": name, "before": before, "now": self.qml("videoPresets.shortLabelFor(0)")}
        self._click(point)
        return {"pressed": name}

    def _camera_of(self, button) -> str:
        value = self._inside(button, "cameraCell.cameraId", QQmlEngine.contextForObject(button))
        if not isinstance(value, str) or not value:
            raise Refused("не видно, чия це кнопка")
        return value

    def _fly(self, camera) -> Later:
        """Presses «Політ» of this camera once its flight controller has said «motors off» and the radio was looked for
        long enough. Only the camera's agent is asked (started for that, as the camera's ⚙ does): nothing of it comes into
        the station's telemetry, which would remember it as a flight's. The press itself is a person's click."""
        if self._looked_at:
            raise Refused("політ уже відкривається: зачекайте")
        if self.rt is None:
            raise Refused("політ відкриває лише людина")
        agent = self.rt.camera_agent
        if getattr(agent, "_resume", ""):  # reopened after a crash: it reads that drone itself now
            raise Refused("станція ще з’ясовує, чи летить дрон, яким вона керувала: зачекайте")
        if _other_station():
            raise Refused(OTHER_STATION)
        later, timer = Later(self.root), QTimer(self.root)
        self._looked_at, since = camera, time.monotonic()

        def unheard(data):
            """The controller's bytes: only the agent's own reading of them is used."""

        def quiet():
            if agent._fc_sink is unheard:  # else a flight reads the data now
                agent.fc_stop()

        def end(work):
            timer.stop()
            timer.deleteLater()
            self._looked_at = ""
            try:
                quiet()
                # A person opened a camera's ⚙ meanwhile: it watches, and ends that itself.
                if agent.watched() == camera and not any(p.objectName() == CAMERA_WINDOW for p, _ in self.popups()):
                    agent.watchFor("")
            finally:
                later.ready.emit(work)

        def refused(why):
            def work():
                raise Refused(why)

            return work

        def look():
            try:
                if later.unwanted:
                    raise Refused("той, хто просив відкрити політ, уже не чекає")
                if _other_station():
                    raise Refused(OTHER_STATION)
                if agent.watched() != camera:
                    raise Refused("тим часом відкривали налаштування іншої камери: політ не відкрито")
                if self._radio():
                    raise Refused(RADIO_HERE)
                if self.may_be_armed():
                    raise Refused(self.why_shut())
                motors, took = self._motors(camera, since), time.monotonic() - since
                if motors:
                    raise Refused("мотори цього дрона увімкнено: політ відкриває лише людина")
                if motors is None or took < OTHERS_DATA_S:
                    if took > FLY_LOOK_S:
                        raise Refused(
                            "польотник цієї камери не сказав «мотори вимкнено», політ не відкрито. "
                            "Якщо станція щойно побачила камеру, спробуйте ще раз; інакше політ відкриває людина"
                        )
                    if self.rt.fc_link._link(camera).get("protocol") == "MSP":
                        agent.fc_ask(MSP_STATUS)
                    return
                self._free()
                quiet()
                self._click(self._fly_button(camera))
                if self.qml("w.connected") is not True:
                    raise Refused("кнопку натиснуто, але політ не відкрився")
            except Refused as why:
                end(refused(str(why)))
            except Exception as error:  # noqa: BLE001 - a fault of the test mode must never stop the station
                end(refused(f"{type(error).__name__}: {error}"))
            else:
                end(lambda: {"pressed": rules.FLY, "camera": camera})

        timer.timeout.connect(look)
        try:
            agent.watchFor(camera)
            agent.fc_start(unheard)
        except Exception as error:  # noqa: BLE001
            QTimer.singleShot(0, later, lambda why=f"{type(error).__name__}: {error}": end(refused(why)))
            return later
        timer.start(FLY_LOOK_MS)
        return later

    def _fly_button(self, camera) -> QPointF:
        """Where to press now: the list may have moved, a window opened, an update come while it was waited."""
        popups = self.popups()
        for item, clip in self.visible():
            if item.objectName() != rules.FLY or self._camera_of(item) != camera:
                continue
            if not rules.may_press(self.where(item, popups), rules.FLY):
                raise Refused(f"«{rules.FLY}» не в переліку дозволених")
            if not item.isEnabled():
                raise Refused(f"«{rules.FLY}» зараз неактивний")
            if why := self._why_not(item, rules.FLY):
                raise Refused(why)
            self._reachable(item, popups)
            return self._press_point(item, clip)
        raise Refused(f"«{rules.FLY}» цієї камери зараз не показано")

    def open(self, name):
        self._free()
        if not isinstance(name, str) or name not in rules.OPEN:
            raise Refused(f"такого вікна в переліку немає; є: {', '.join(rules.OPEN)}")
        need, text = rules.OPEN[name]
        page = self.page()
        if need == rules.HOME and page != rules.HOME:
            raise Refused("лише з головного екрана")
        if need == rules.FLIGHT and page == rules.HOME:
            raise Refused("лише на польотному екрані")
        modal = [popup.objectName() for popup, _ in self.popups() if popup.property("modal")]
        if modal:
            raise Refused(f"вікно «{modal[-1]}» відкрите: спершу закрийте його")
        self.qml(text)
        return {"opened": name}

    def close(self, name):
        self._free()
        if name not in rules.CLOSE:
            raise Refused(f"такого вікна в переліку немає; є: {', '.join(rules.CLOSE)}")
        popups = self.popups()
        popup, item = next(((p, i) for p, i in popups if p.objectName() == name), (None, None))
        if popup is None:
            raise Refused(f"«{name}» не відкрите")
        self._reachable(item, popups)
        if popup.property("modal") and not self._policy(popup) & CLOSE_ON_ESCAPE:
            raise Refused(f"«{name}» зараз зайняте: його закривають лише власні кнопки")
        self._inside(popup, "close()", self.context)
        return self._gone(popup, {"closed": name})

    def _gone(self, popup, answer) -> Later:
        """``answer`` once the window is really closed, else the refusal."""
        later = Later(self.root)
        timer = QTimer(later)
        looks = {"all": 0, "gone": 0}

        def look():
            looks["all"] += 1
            try:
                shown = bool(popup.property("visible"))
            except RuntimeError:  # taken away with what it stood in
                shown = False
            looks["gone"] = 0 if shown else looks["gone"] + 1
            if looks["gone"] >= GONE:
                timer.stop()
                later.ready.emit(lambda: answer)
            elif looks["all"] >= LOOKS:
                timer.stop()
                later.refuse(f"«{popup.objectName()}» не закрилося")

        timer.timeout.connect(look)
        timer.start(LOOK_MS)
        return later

    def _policy(self, popup) -> int:
        return int(self._inside(popup, "Number(closePolicy)", self.context) or 0)

    def escape(self):
        self._free()
        popups = self.popups()
        for popup, item in reversed(popups):
            if self._policy(popup) & CLOSE_ON_ESCAPE:
                if popup.objectName() not in rules.ESCAPE:
                    raise Refused(f"«{popup.objectName()}» не в переліку: його закриває лише людина")
                # What Qt itself does on the key (QQuickPopup::keyPressEvent). A key sent to the window's item did nothing
                # while the station was not the active program: its windows have no focus then.
                dialog = popup.metaObject().indexOfMethod("reject()") >= 0
                self._inside(popup, "reject()" if dialog else "close()", self.context)
                return self._gone(popup, {"escape": popup.objectName()})
            if popup.property("modal"):
                raise Refused(f"«{popup.objectName()}» Escape не закриває")
        if self.root.property("flightPopupOpen"):
            closed = self.qml("flightCatcher.closeAll()")  # what the key itself does (FlightCatcher.qml)
            if closed is not True or self.root.property("flightPopupOpen"):
                raise Refused("вікно не закрилося: у ньому є незбережене")
            return {"escape": "flightCatcher"}
        if self.root.property("osdMoving"):
            self.qml("finishOsdMove(false)")  # as the key: the arrangement goes back
            return {"escape": "osdMoving"}
        if self.qml("homePanel.menuOpen"):
            self.qml("homePanel.menuOpen = false")
            return {"escape": "mainMenuDrawer"}
        raise Refused("Escape зараз нічого не закриває")

    def _list(self, name, popups):
        """The scrolled list by its name, by the name of the ScrollView around it, or the biggest one of a window."""
        shown = {}
        window = next((item for popup, item in popups if popup.objectName() == name), None)
        for item, clip in self.visible():
            if not (_has(item, "contentY") and _has(item, "flickableDirection")):
                continue
            parent = item.parentItem()
            own = item.objectName() == name or (parent is not None and parent.objectName() == name)
            if own or (window is not None and self._within(item, window)):
                shown[item] = (own, item.width() * item.height(), clip.intersected(_rect(item)))
        if not shown:
            raise Refused(f"«{name}»: списку з таким ім’ям не показано")
        item = max(shown, key=lambda i: shown[i][:2])
        return item, shown[item][2]

    def wheel(self, name, notches):
        """Down with a plus, up with a minus. The place is one where nothing else takes the wheel (a slider, the map)."""
        self._free()
        if type(notches) is not int or not notches or abs(notches) > MAX_NOTCHES:
            raise Refused(f"кроки коліщатка: від −{MAX_NOTCHES} до {MAX_NOTCHES}, не 0")
        popups = self.popups()
        area, shown = self._list(name, popups)
        self._reachable(area, popups)
        if not area.property("interactive") or area.property("atYEnd" if notches > 0 else "atYBeginning"):
            raise Refused("далі прокручувати нікуди")
        point = self._wheel_point(area, shown)
        before = area.property("contentY")
        event = self._turn(self._roller, point, notches)
        event.setTimestamp(self._tick())
        QCoreApplication.sendEvent(self.root, event)
        return {"wheel": name, "before": before}

    def scrolled(self, name):
        self._quiet()
        area, _ = self._list(name, self.popups())
        return {"at": area.property("contentY"), "height": area.height(), "whole": area.property("contentHeight")}

    def _wheel_point(self, area, shown) -> QPointF:
        for column in (0.5, 0.25, 0.75, 0.05, 0.95):
            for row in (0.5, 0.3, 0.7, 0.15, 0.85, 0.05, 0.95):
                point = QPointF(shown.x() + shown.width() * column, shown.y() + shown.height() * row)
                if self._only(area, point):
                    return point
        raise Refused("немає місця, де коліщатко отримає лише цей список")

    def _only(self, area, point) -> bool:
        for item in self.under(point):
            if item == area:
                return True
            if (
                _kind(item).startswith("QQuickMouseArea")
                or _has(item, "contentY")
                or _has(item, "zoomLevel")
                or (_has(item, "wheelEnabled") and item.property("wheelEnabled"))
                or _handlers(item, "QQuickWheelHandler")
            ):
                return False
        return False

    # --- what is on the screen -----------------------------------------------------------------------------------------
    def _quiet(self):
        """Reading takes the screen's thread for a moment: never while the motors run or may run."""
        if self.may_be_armed():
            raise Refused(self.why_shut())

    def state(self):
        """Light and always answered."""
        root, armed = self.root, self.may_be_armed()
        screen = root.screen()
        found = {
            "page": self.page(),
            "mayBeArmed": armed,
            "active": root.isActive(),
            "screen": screen.name() if screen is not None else "",
            "geometry": [root.x(), root.y(), root.width(), root.height()],
        }
        if armed:
            return found | {"why": self.why_shut()}
        return found | {
            "windows": [popup.objectName() or _kind(popup) for popup, _ in self.popups()],
            "menuOpen": bool(self.qml("homePanel.menuOpen")),
            "osdMoving": bool(root.property("osdMoving")),
            "dark": bool(self.qml('uiPreferences.theme === "dark"')),
        }

    def items(self):
        """Everything shown that has a text, and every named control; a password field gives its dots."""
        self._quiet()
        popups, found = self.popups(), []
        top = popups[-1][1] if popups and popups[-1][0].property("modal") else None
        for item, clip in self.visible():
            if top is not None and not self._within(item, top):
                continue
            if _kind(item).startswith("HoverHint"):  # the words under the mouse: not on the screen
                continue
            name = item.objectName()
            prop = "displayText" if _has(item, "displayText") else "text"
            text = item.property(prop) if _has(item, prop) else ""
            text = text if isinstance(text, str) else ""
            where = self.where(item, popups) if name else ""
            allowed = bool(name) and self._may_press(where, name) and not self._why_not(item, name)
            button = _own_button(item)
            if not text and not allowed and not (name and button):
                continue
            rect = _rect(item)
            row = {"name": name, "text": text, "rect": [round(v) for v in rect.getRect()]}
            row["seen"] = clip.contains(rect.center())
            if button or allowed:
                row["label"] = _spoken(item)
                row |= {"where": where, "enabled": item.isEnabled(), "allowed": allowed}
                if _has(item, "checked"):
                    row["checked"] = bool(item.property("checked"))
            found.append(row)
        return {"items": found}

    def picture(self):
        """The window as it is drawn, taken with its next frame. grabWindow() drew one of its own beside them: Qt then
        stood still for about a second (Windows, Qt 6.8.3), and the video with it. The rest is not the screen's work."""
        self._quiet()
        root, later, under = self.root, Later(self.root), self.root.color()

        def give(image):
            if image.isNull():
                later.refuse("вікно не дало картинки")
            else:
                later.ready.emit(lambda: png_of(image, under))

        if not root.isExposed():  # minimised: it draws no frames, and nobody sees it stand still
            image = root.grabWindow()
            QTimer.singleShot(0, later, lambda: give(image))
            return later
        frame = self.scene().grabToImage()  # in the display's own pixels: Qt counts Windows' scale in by itself
        if frame is None:
            raise Refused("вікно не дало картинки")
        # Kept until Qt has said «ready», however late: freed while Qt still draws into it, it takes the station down.
        # drawn() knows only its key: holding the frame it is connected to, neither would ever be freed.
        key = id(frame)
        self._frames[key] = frame
        waiting = [True]

        def drawn():
            QTimer.singleShot(0, root, lambda: self._frames.pop(key, None))  # not inside its own signal
            if not waiting:  # too late: refused already
                return
            waiting.clear()
            timer.stop()
            if self.may_be_armed():
                later.refuse(self.why_shut())
            else:
                give(self._frames[key].image())

        def waited():
            if waiting:
                waiting.clear()
                later.refuse("вікно зараз нічого не малює")

        timer = QTimer(later)
        timer.setSingleShot(True)
        timer.timeout.connect(waited)
        timer.start(FRAME_MS)
        frame.ready.connect(drawn)
        return later
