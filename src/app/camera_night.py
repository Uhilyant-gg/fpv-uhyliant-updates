"""The camera's IR-cut filter («шторка») from the station (owner, 2026-12-03).

The filter is a small shutter in front of the sensor: day = in (colour), night = out (black-and-white,
sees infrared). When it sticks, the picture stays black-and-white in daylight. The camera's agent switches it
with /night/on and /night/off; «клацнути» flips it a few times to knock it loose and ends in day mode.
NOT verified on the real SSC30KQ (the endpoints and the filter's wiring on that board).
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

UNSTICK = (True, False, True, False)  # night, day, night, day
UNSTICK_GAP_S = 0.6


MESSAGE_KEEP_MS = 8000


class CameraNight(QObject):
    changed = Signal()
    _done = Signal(object, str, bool)

    def __init__(self, devices, connections, call, run_async=True, sleep=time.sleep):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._call = call  # (host, path) -> {"state": ...}
        self._run_async = run_async
        self._sleep = sleep
        self._night = None  # None = not known yet
        self._busy = False
        self._message = ""
        self._done.connect(self._finish)

    @Property(str, notify=changed)
    def mode(self):
        return "" if self._night is None else ("night" if self._night else "day")

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        return self._message

    def _forget_offline(self):
        if self._message == "Камера не на зв’язку":
            self._message = ""
            self.changed.emit()

    @Slot(bool)
    def setNight(self, night):
        self._run((bool(night),), "Ніч: шторку прибрано, картинка чорно-біла" if night else "День: шторка на місці")

    @Slot()
    def unstick(self):
        self._run(UNSTICK, "Шторку клацнуто кілька разів, камера в денному режимі")

    def _run(self, steps, text):
        if self._busy:
            return
        camera = getattr(self._devices, "activeId", "") or ""
        host = self._connections.control_host(camera) if camera else ""
        if not host:
            self._message = "Камера не на зв’язку"
            self.changed.emit()
            # Said for this click only: it never stays under the switches once the camera answers again (owner's
            # recording 2026-12-08: the line stayed while the video played).
            QTimer.singleShot(MESSAGE_KEEP_MS, self._forget_offline)
            return
        self._busy = True
        self._message = "Перемикаю шторку…"
        self.changed.emit()

        def work():
            last = None
            ok = True
            for i, night in enumerate(steps):
                if i:
                    self._sleep(UNSTICK_GAP_S)
                try:
                    result = self._call(host, "/night/on" if night else "/night/off")
                except Exception:
                    result = {"state": "failed"}
                if result.get("state") != "applied":
                    ok = False
                    text_out = (
                        "Камера ще не на прошивці Uhiles: шторку не перемкнути"
                        if result.get("state") == "unsupported"
                        else "Камера не перемкнула шторку"
                    )
                    self._done.emit(last, text_out, False)
                    return
                last = night
            self._done.emit(last, text, ok)

        if self._run_async:
            threading.Thread(target=work, name="camera-night", daemon=True).start()
        else:
            work()

    def _finish(self, night, text, ok):
        self._busy = False
        if night is not None:
            self._night = night
        self._message = text
        self.changed.emit()
