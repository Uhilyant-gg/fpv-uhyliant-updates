"""«Заборона арму» (owner, 2026-12-08: «просто при критичних помилках заборона арму і червоний значок біля обладнання»).

While the flight screen is open the station knows a CRITICAL problem: the battery too low to fly, the link «bad»,
Starlink updating or rebooting (preflight_check, level "problem"), the camera held by «Підготовка» (e.g. «Оновити»
pending) or the video lost. Then ``reason`` says it: the flight bar's «Обладнання» is red with «ARM заборонено: …», and
with «Керування дроном через станцію» on, camera_agent keeps the arm switch (channel 5, AUX1) low in the frames it sends.
The station never disarms a drone that is already armed (it only shows red) and never sends an arm value. A non-critical
problem (GPS without a fix) is only amber on «Обладнання», nothing is blocked.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

ARM_CHANNEL = 4  # channel 5 (AUX1): the usual arm switch (as camera_agent's failsafe check)
ARM_LOW = 1000
ARM_HIGH_FROM = 1500  # a switch above this is «on»
EVERY_MS = 500


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def checklist(problems, prepare_block=None, video_lost=False, telemetry=None, camera_temp=None, gps=None) -> list[dict]:
    """«Готовність до зльоту» (owner 2026-12-10, point 5): video, control, the flight controller, the battery, GPS and
    the camera's temperature, each {key, label, level, text}; level "ok" / "warn" / "bad" / "unknown". The SAME facts as
    ``critical`` (one truth): an item is "bad" exactly when ``critical`` names a reason (test_hardware_overview), so the
    ticks never disagree with «ARM заборонено». The rest is only amber or grey, never blocking."""
    problems = [dict(p or {}) for p in problems or []]
    block = dict(prepare_block or {})
    t = dict(telemetry or {})

    def problem(labels, level="problem"):
        return next((p for p in problems if p.get("level") == level and p.get("label") in labels), None)

    items = []
    if block.get("state"):
        items.append(("video", "Відео", "bad", "камера: " + str(block.get("text") or "ще не готова")))
    elif video_lost:
        items.append(("video", "Відео", "bad", "відео втрачено"))
    else:
        items.append(("video", "Відео", "ok", "є"))
    link = next((p for p in problems if p.get("level") == "problem" and p.get("group") != "hardware"), None)
    if link is not None:
        items.append(("control", "Зв’язок", "bad", f"{link.get('label', '')}: {link.get('text', '')}".strip(": ")))
    else:
        items.append(("control", "Зв’язок", "ok", "добрий"))
    fc_live = t.get("connected") is True and t.get("health") != "stale"
    items.append(("fc", "Польотник", "ok" if fc_live else "warn", "дані надходять" if fc_live else "не видно"))
    battery = next((p for p in problems if p.get("level") == "problem" and p.get("group") == "hardware"), None)
    cell, left = _number(t.get("cellVoltage")), _number(t.get("batteryRemaining"))
    if battery is not None:
        items.append(("battery", "Батарея", "bad", str(battery.get("text") or "замало для польоту")))
    elif fc_live and cell is not None and cell > 0:
        items.append(("battery", "Батарея", "ok", f"{cell:.2f} В/банку".replace(".", ",")))
    elif fc_live and left is not None and left >= 0:
        items.append(("battery", "Батарея", "ok", f"{round(left)} %"))
    else:
        items.append(("battery", "Батарея", "unknown", "польотник не надсилає"))
    # gps: gps_source's state (its one verdict, owner 2026-12-10: no module / no fix on the ground = grey, amber only
    # when a fix is lost or the drone flies without one); an old (quiet, text, source) tuple is still taken.
    if isinstance(gps, dict) and gps.get("gpsLevel"):
        level = {"ok": "ok", "warn": "warn"}.get(gps["gpsLevel"], "unknown")
        items.append(("gps", "GPS", level, str(gps.get("gpsBrief") or gps.get("gpsValue") or "").removeprefix("GPS: ")))
    else:
        gps_quiet, gps_text, gps_from = tuple(gps or (False, "", ""))[:3]
        found = problem(("GPS",), level="attention")
        fix = _number(t.get("gpsFix"))
        if gps_quiet and not (fix is not None and fix >= 2 and fc_live):
            items.append(("gps", "GPS", "ok" if gps_from == "starlink" else "unknown", gps_text or "не потрібен"))
        elif found is not None:
            items.append(("gps", "GPS", "warn", str(found.get("short") or "немає фіксу").removeprefix("GPS: ")))
        elif fc_live and fix is not None and fix >= 3:
            items.append(("gps", "GPS", "ok", "3D-фікс"))
        else:
            items.append(("gps", "GPS", "unknown", "польотник не надсилає" if fix is None else "немає фіксу"))
    temp = _number(camera_temp)
    if temp is None:
        items.append(("temp", "Камера", "unknown", "температура ще невідома"))
    else:
        text = f"{round(temp)} °C"
        items.append(("temp", "Камера", "warn" if temp >= 80 else "ok", text + (" · гаряча" if temp >= 80 else "")))
    return [{"key": k, "label": label, "level": level, "text": text} for k, label, level, text in items]


def critical(problems, prepare_block=None, video_lost=False) -> str:
    """The first critical reason, "" when none."""
    for p in problems or []:
        if (p or {}).get("level") == "problem":
            return f"{p.get('label', '')}: {p.get('text', '')}".strip(": ")
    block = dict(prepare_block or {})
    if block.get("state"):
        return "камера: " + str(block.get("text") or "ще не готова")
    if video_lost:
        return "відео втрачено"
    return ""


class ArmBlock(QObject):
    changed = Signal()

    def __init__(
        self,
        problems=lambda: [],
        prepare_block=lambda: {},
        video_lost=lambda: False,
        telemetry=lambda: {},
        camera_temp=lambda: None,
        gps=lambda: (False, "", ""),
    ):
        super().__init__()
        self._problems, self._prepare_block, self._video_lost = problems, prepare_block, video_lost
        self._telemetry, self._camera_temp = telemetry, camera_temp
        self._gps = gps
        self._active = False
        self._reason = ""
        self._checklist: list[dict] = []
        self._timer = QTimer(self)
        self._timer.setInterval(EVERY_MS)
        self._timer.timeout.connect(self.update)

    @Property(str, notify=changed)
    def reason(self):
        return self._reason

    @Slot(bool)
    def setActive(self, on):
        """Only while the flight screen is open (the station sends the drone's controls only then)."""
        self._active = bool(on)
        if self._active:
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    @Property("QVariantList", notify=changed)
    def checklist(self):
        """«Готовність до зльоту»: [] off the flight screen (nothing judged then)."""
        return list(self._checklist)

    def current(self) -> str:
        return self._reason

    @Slot()
    def update(self):
        reason, items = "", []
        if self._active:
            try:
                problems, block, lost = self._problems(), self._prepare_block(), bool(self._video_lost())
                reason = critical(problems, block, lost)
                items = checklist(problems, block, lost, self._telemetry(), self._camera_temp(), self._gps())
            except Exception:  # noqa: BLE001 - nothing known = nothing blocked
                reason, items = "", []
        if reason != self._reason or items != self._checklist:
            self._reason, self._checklist = reason, items
            self.changed.emit()


class ArmHold:
    """What camera_agent sends on the arm channel. While ``reason()`` says a critical problem and the drone is KNOWN
    disarmed, the switch goes out low. Once held, it stays low until the pilot's own switch was seen low again: lifting
    the block while the switch is up would arm the drone by itself. An armed drone (or one not known disarmed) is
    never touched."""

    def __init__(self, reason=lambda: ""):
        self._reason = reason
        self.holding = False

    def apply(self, channels, armed):
        channels = list(channels)
        if len(channels) <= ARM_CHANNEL or armed is not False:
            self.holding = False
            return channels
        up = channels[ARM_CHANNEL] > ARM_HIGH_FROM
        blocked = bool(self._reason())
        if blocked or (self.holding and up):
            self.holding = True
            channels[ARM_CHANNEL] = ARM_LOW
        else:
            self.holding = False
        return channels
