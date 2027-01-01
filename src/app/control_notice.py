"""«Керування з пульта ввімкнено · COM19» (owner 2026-12-16, «5Б»): control over IP starts by itself at «▶ Політ», so
the flight screen's message line says when it does, and when it stops or is lost. Events and the black box get the
same words. Only watches the agent: it never switches anything and sends nothing."""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal

NOTE_S = 10.0  # «ввімкнено» / «вимкнено» / «відновлено» stay this long; «втрачено» stays while it is lost
# After an ordered restart the camera answers first; its agent with the controls is put a little later (≈11 s, bench).
RESTART_GRACE_S = 15.0
# … and before it goes down the old agent may answer once more (bench 2.1.48, bug 7: «відновлено» 10,6 s after the order,
# taken back 0,5 s later): during an ordered restart the controls are back only when they stay back.
BACK_STEADY_S = 2.0
# The camera's answers stopped. The commands may still arrive (only the way back is cut) or not: the station cannot know.
NO_ANSWER = "камера не відповідає"  # camera_agent.control_health
SILENT = "Немає відповіді від камери: невідомо, чи дрон слухає пульт"
BACK_ANSWERS = "Камера знову відповідає, керування з пульта працює"
LOST = ("lost", "silent")
EVENT_LEVEL = {"info": "info", "warn": "warning", "bad": "error"}


class ControlNotice(QObject):
    changed = Signal()

    def __init__(
        self,
        agent,
        port,
        record=None,
        black_box=None,
        clock=time.monotonic,
        timer=True,
        restarting=lambda: False,
    ):
        super().__init__()
        self._agent, self._port = agent, port
        self._record, self._black_box, self._clock = record, black_box, clock
        self._restarting = restarting  # the station itself restarts the flown camera (link_monitor.cameraRestarting)
        self._calm_until = None
        self._ok_since = None  # the controls answer again after an ordered restart, not yet told
        self._message: dict = {}
        self._until = None
        # "" (never steered here) / "on" / "calm" (gone with the ordered restart) / "lost" / "silent" (no answer from the
        # camera: whether the drone hears the radio is not known, bench 2.1.53, F10)
        self._told = ""
        self._off = ""  # why the drone does not listen to the ready radio now (camera_agent.control_off), told once
        self._off_message: dict = {}
        self._not_taken = False  # «Дрон не слухає пульт» is recorded and its end is not yet
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self.tick)
        if timer:
            self._timer.start()

    @Property("QVariantMap", notify=changed)
    def message(self):
        if self._off and self._told not in LOST and (self._told != "calm" or self._off == "arm"):
            # Stays as long as it is true, whatever else was said meanwhile (never over a real loss). The ARM switch also
            # over an ordered restart: «керування повернеться саме» is not true with it up (bench 2.1.47, bug 2).
            return dict(self._off_message)
        return dict(self._message)

    def tick(self):
        health, why = self._agent.control_health()
        self._tell_off()
        self._tell_taken(health)
        if self._restarting():
            self._calm_until = self._clock() + RESTART_GRACE_S
        calm = self._calm_until is not None and self._clock() < self._calm_until
        if health != "ok" or self._told != "calm":
            self._ok_since = None
        if not self._told:
            if health == "ok":
                self._told = "on"
                port = self._port()
                self._say("info", "Керування з пульта ввімкнено" + (f" · {port}" if port else ""))
        elif health == "off":
            if self._told in LOST:
                self._until = self._clock() + NOTE_S  # «втрачено» stays a little longer, then goes
            elif not self._off:
                self._say("warn", "Керування з пульта вимкнено")
            self._told = ""
        elif health == "ok":
            if self._told == "calm":
                if self._ok_since is None:
                    self._ok_since = self._clock()
                if self._clock() - self._ok_since < BACK_STEADY_S:
                    return
            if self._told != "on":
                silent, self._told = self._told == "silent", "on"
                self._say("info", BACK_ANSWERS if silent else "Керування з пульта відновлено")
        elif health == "lost" or self._told != "on":  # «waiting» after a loss: not back yet
            now = "calm" if calm else ("silent" if why == NO_ANSWER else "lost")
            if now != self._told:
                self._told = now
                if calm:  # the pilot (or an update) ordered it: said calmly, as at home (bench 2.1.45, bug 1)
                    self._say("info", "Камера перезапускається: керування повернеться саме", keep=True)
                elif now == "silent":
                    self._say("bad", SILENT, keep=True)
                else:
                    self._say("bad", f"Керування з пульта втрачено: {why or 'дрон його ще не бере'}", keep=True)
        if self._until is not None and self._clock() >= self._until:
            self._message, self._until = {}, None
            self.changed.emit()

    def _tell_off(self):
        """The radio is ready but the drone does not listen to it, and the pilot can change that (the ARM switch is up):
        recorded once, on the line until it is over (bench 2.1.45, bug 2)."""
        find = getattr(self._agent, "control_off", None)
        off = find() if callable(find) else {}
        key = off.get("key", "") if off.get("level") in EVENT_LEVEL else ""  # «unknown»: seconds, nothing to do
        if key == self._off:
            return
        self._off = key
        self._off_message = (
            {
                "level": off["level"],
                "text": off["text"],
                "detail": off.get("todo", "") if key not in ("takes", "held") else "",
            }
            if key
            else {}
        )
        self.changed.emit()
        if key:
            self._not_taken = self._not_taken or key == "takes"
            self._note(off["level"], off["text"])

    def _tell_taken(self, health):
        """The end of «Дрон не слухає пульт», for the events and the black box: only when the flight controller is read
        to follow the channels again."""
        if health == "off":
            self._not_taken = False
        elif self._not_taken and self._off != "takes" and getattr(self._agent, "takes", None) is True:
            self._not_taken = False
            self._note("info", "Дрон знову слухає пульт")

    def _say(self, level, text, keep=False):
        self._message = {"level": level, "text": text}
        self._until = None if keep else self._clock() + NOTE_S
        self.changed.emit()  # the pilot first: a record that fails must never keep it from the screen
        self._note(level, text)

    def _note(self, level, text):
        if self._record is not None:
            self._record(EVENT_LEVEL[level], text)
        if self._black_box is not None:
            self._black_box(text, level)
