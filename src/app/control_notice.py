"""«Керування з пульта ввімкнено · COM19» (owner 2026-12-16, «5Б»): control over IP starts by itself at «▶ Політ», so
the flight screen's message line says when it does, and when it stops or is lost. Events and the black box get the
same words. Only watches the agent: it never switches anything and sends nothing."""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal

NOTE_S = 10.0  # «ввімкнено» / «вимкнено» / «відновлено» stay this long; «втрачено» stays while it is lost
EVENT_LEVEL = {"info": "info", "warn": "warning", "bad": "error"}


class ControlNotice(QObject):
    changed = Signal()

    def __init__(self, agent, port, record=None, black_box=None, clock=time.monotonic, timer=True):
        super().__init__()
        self._agent, self._port = agent, port
        self._record, self._black_box, self._clock = record, black_box, clock
        self._message: dict = {}
        self._until = None
        self._steering = False  # told as on
        self._lost = False  # told as lost
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self.tick)
        if timer:
            self._timer.start()

    @Property("QVariantMap", notify=changed)
    def message(self):
        return dict(self._message)

    def tick(self):
        health, why = self._agent.control_health()
        if not self._steering:
            if health == "ok":
                self._steering, self._lost = True, False
                port = self._port()
                self._say("info", "Керування з пульта ввімкнено" + (f" · {port}" if port else ""))
        elif health == "off":
            self._steering = False
            if self._lost:
                self._until = self._clock() + NOTE_S  # «втрачено» stays a little longer, then goes
            else:
                self._say("warn", "Керування з пульта вимкнено")
        elif health == "lost" and not self._lost:
            self._lost = True
            self._say("bad", f"Керування з пульта втрачено: {why}", keep=True)
        elif health == "ok" and self._lost:
            self._lost = False
            self._say("info", "Керування з пульта відновлено")
        if self._until is not None and self._clock() >= self._until:
            self._message, self._until = {}, None
            self.changed.emit()

    def _say(self, level, text, keep=False):
        self._message = {"level": level, "text": text}
        self._until = None if keep else self._clock() + NOTE_S
        if self._record is not None:
            self._record(EVENT_LEVEL[level], text)
        if self._black_box is not None:
            self._black_box(text, level)
        self.changed.emit()
