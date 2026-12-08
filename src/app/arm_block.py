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

    def __init__(self, problems=lambda: [], prepare_block=lambda: {}, video_lost=lambda: False):
        super().__init__()
        self._problems, self._prepare_block, self._video_lost = problems, prepare_block, video_lost
        self._active = False
        self._reason = ""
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

    def current(self) -> str:
        return self._reason

    @Slot()
    def update(self):
        reason = ""
        if self._active:
            try:
                reason = critical(self._problems(), self._prepare_block(), bool(self._video_lost()))
            except Exception:  # noqa: BLE001 - nothing known = nothing blocked
                reason = ""
        if reason != self._reason:
            self._reason = reason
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
