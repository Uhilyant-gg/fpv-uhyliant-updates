"""The camera's IR-cut filter («шторка») from the station (owner, 2026-12-03).

The filter is a small shutter in front of the sensor: day = in (colour), night = out (black-and-white,
sees infrared). When it sticks, the picture stays black-and-white in daylight. The camera's agent switches it
with /night/on and /night/off; «клацнути» flips it a few times to knock it loose and ends in day mode.

The filter alone does not make the picture black and white (Тести 2.1.3: «Ніч» clicked the filter, the picture stayed
in colour): after it the ISP's colour-to-grey is switched through Uhiles' picture module (``/api/v1/picture?mono=on``,
image v0.2.13+; off by day). The message says only what the camera confirmed: an older image has no «mono» in its
answer, so the station says the filter moved and the picture could not turn grey. The remote's switch (channel 10)
comes here too (Main.qml → setNight). NOT verified on the real SSC30KQ (the filter's wiring, ColorToGray there).
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

UNSTICK = (True, False, True, False)  # night, day, night, day
UNSTICK_GAP_S = 0.6
MONO = "/api/v1/picture?mono="  # Uhiles v0.2.13+: on / off; the answer is the picture module's status


MESSAGE_KEEP_MS = 8000


class CameraNight(QObject):
    changed = Signal()
    _done = Signal(object, str, bool)

    def __init__(self, devices, connections, call, picture=None, run_async=True, sleep=time.sleep):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._call = call  # (host, path) -> {"state": ...}
        self._picture = picture  # (host, path) -> the encoder's JSON answer or None (camera_agent.encoder_json)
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
        self._run((bool(night),))

    @Slot()
    def unstick(self):
        self._run(UNSTICK, unstick=True)

    # The camera ⚙ («Налаштування камери», owner 2026-12-10: «День / Ніч / Клацнути» moved there from «Пульт»): that
    # camera, not only the one flown (with none flown the agent follows the ⚙'s camera, cameraAgent.watchFor).
    @Slot(str, bool)
    def setNightFor(self, camera, night):
        self._run((bool(night),), camera=str(camera or ""))

    @Slot(str)
    def unstickFor(self, camera):
        self._run(UNSTICK, unstick=True, camera=str(camera or ""))

    def _mono(self, host, night) -> str:
        """The ISP's colour-to-grey after the filter: "ok" (the camera says it is so now), "unsupported" (an image
        without it: no «mono» in the answer, or no picture module at all), "failed" (no answer / another state)."""
        if self._picture is None:
            return "unsupported"
        try:
            answer = self._picture(host, MONO + ("on" if night else "off"))
        except Exception:  # noqa: BLE001 - the camera went away
            answer = None
        if not isinstance(answer, dict):
            return "failed"
        if int(answer.get("httpStatus") or 200) >= 400 or not isinstance(answer.get("mono"), dict):
            return "unsupported"
        return "ok" if bool(answer["mono"].get("on")) == bool(night) else "failed"

    @staticmethod
    def _text(night, mono, unstick=False) -> str:
        if unstick:
            text = "Шторку клацнуто кілька разів, камера в денному режимі"
            return text + (", але колір камера не повернула" if mono == "failed" else "")
        if night:
            return {
                "ok": "Ніч: шторку прибрано, картинка чорно-біла",
                "unsupported": "Ніч: шторку прибрано. Чорно-білою картинку ця прошивка камери не робить — оновіть Uhiles",
                "failed": "Ніч: шторку прибрано, але чорно-білою картинку камера не зробила",
            }[mono]
        return {
            "ok": "День: шторка на місці, картинка кольорова",
            "unsupported": "День: шторка на місці",
            "failed": "День: шторка на місці, але колір камера не повернула",
        }[mono]

    def _run(self, steps, unstick=False, camera=""):
        if self._busy:
            return
        camera = camera or getattr(self._devices, "activeId", "") or ""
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
            self._done.emit(last, self._text(last, self._mono(host, last), unstick), ok)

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
