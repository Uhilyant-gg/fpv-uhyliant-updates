"""Picture-in-picture from a USB camera on our own firmware (owner, 2026-12-07).

ONE video stream, composed on the camera: the main camera plus any UVC USB camera plugged into it (an analog one
through a USB capture card too), the small picture in the top-right corner. From the station: on/off, swap places,
the small picture's size. The camera (our Waybeam module) answers GET /api/v1/pip through our agent's encoder
bridge; this asks it every few seconds and shows the controls only while a USB camera is plugged in (nothing to set
up: the camera finds it by itself, the picture is on by default).

NOT verified on the real SSC30KQ (test day: the camera's CPU, UVC cameras and capture cards).
"""

from __future__ import annotations

import threading
import time
import urllib.parse

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

PATH = "/api/v1/pip"
POLL_MS = 3000
NO_USB_S = 30.0  # no USB camera plugged in: asked again only this often (plugging one in shows within it)
NO_PIP_S = 300.0  # a firmware without picture-in-picture (404) is asked again only after this
SIZE_MIN, SIZE_MAX = 15, 50

# The camera's reason codes (uh_pip.c) → what the operator reads.
PROBLEMS = {
    "format": "Ця USB-камера дає лише {format}: потрібна камера або карта захоплення з форматом YUYV чи NV12",
    "usb-stream": "USB-камера не дає відео. Перепідключіть її",
    "overlay": "Камера не змогла накласти малу картинку",
    "debug-osd": "Вимкніть налагоджувальний OSD Waybeam: він займає накладку",
    "port1-busy": "Поміняти місцями зараз не можна: камера зайнята стабілізацією або розпізнаванням",
    "port1": "Ця камера не змогла поміняти картинки місцями",
    "port1-no-frames": "Ця камера не змогла поміняти картинки місцями",
    "mi-sys": "Камера не змогла поміняти картинки місцями",
    "memory": "Камері не вистачило пам’яті для малої картинки",
    "thread": "Камера не змогла запустити малу картинку",
}


def problem_text(state: dict) -> str:
    code = str(state.get("error") or "")
    if not code or code == "no-usb":
        return ""
    usb = state.get("usb") or {}
    return PROBLEMS.get(code, "Мала картинка не працює ({code})").format(format=usb.get("format") or "?", code=code)


def usb_text(usb: dict) -> str:
    parts = []
    if usb.get("width") and usb.get("height"):
        parts.append(f"{usb['width']}×{usb['height']}")
    if usb.get("fps"):
        parts.append(f"{usb['fps']} к/с")
    if usb.get("format"):
        parts.append(str(usb["format"]))
    return " · ".join(parts)


class CameraPip(QObject):
    changed = Signal()
    _got = Signal(str, object, str)  # camera id, the camera's state (or None), message

    def __init__(self, devices, connections, agent, run_async=True, poll_ms=POLL_MS, clock=time.monotonic):
        super().__init__()
        self._clock = clock
        self._absent: dict[str, float] = {}
        self._asked_at = -1e9  # camera id → when its firmware said it has no picture-in-picture
        self._devices = devices
        self._connections = connections
        self._agent = agent
        self._run_async = run_async
        self._camera = ""
        self._state: dict | None = None
        self._busy = False
        self._polling = False
        self._misses = 0
        self._before: dict | None = None
        self._message = ""
        self._got.connect(self._take)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.refresh)
        if poll_ms > 0:
            self._timer.start()

    # --- what QML shows -----------------------------------------------------------------------
    def _usb(self) -> dict:
        return (self._state or {}).get("usb") or {}

    @Property(bool, notify=changed)
    def available(self):
        """Our firmware answers and a USB camera is plugged into the camera."""
        return bool(self._state and self._usb().get("present"))

    @Property(bool, notify=changed)
    def supported(self):
        return bool(self.available and self._usb().get("supported"))

    @Property(str, notify=changed)
    def usbName(self):
        return str(self._usb().get("name") or "USB-камера").strip() or "USB-камера"

    @Property(str, notify=changed)
    def usbInfo(self):
        return usb_text(self._usb())

    @Property(bool, notify=changed)
    def enabled(self):
        return bool((self._state or {}).get("enabled"))

    @Property(bool, notify=changed)
    def swapped(self):
        return bool((self._state or {}).get("swap"))

    @Property(int, notify=changed)
    def size(self):
        return int((self._state or {}).get("size") or 30)

    @Property(bool, notify=changed)
    def active(self):
        return bool((self._state or {}).get("active"))

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        return self._message or (problem_text(self._state) if self._state else "")

    # --- actions ------------------------------------------------------------------------------
    @Slot(bool)
    def setEnabled(self, on):
        self._send({"enabled": 1 if on else 0}, {"enabled": bool(on)})

    @Slot()
    def toggle(self):
        self.setEnabled(not self.enabled)

    @Slot()
    def swap(self):
        self._send({"swap": 0 if self.swapped else 1}, {"swap": not self.swapped})

    @Slot(int)
    def setSize(self, pct):
        pct = max(SIZE_MIN, min(SIZE_MAX, int(pct)))
        if pct != self.size:
            self._send({"size": pct}, {"size": pct})

    @Slot()
    def refresh(self):
        if self._busy or self._polling:
            return
        target = self._target()
        if target is None:
            return
        camera, host = target
        if self._clock() - self._absent.get(camera, -1e9) < NO_PIP_S:
            return
        if self._state is not None and not self._usb().get("present") and self._clock() - self._asked_at < NO_USB_S:
            return  # real camera 2026-12-08: a request every 3 s answered 404 by a build without it
        self._polling = True
        self._asked_at = self._clock()
        self._run(camera, lambda: self._agent.encoder_json(host, PATH), "")

    # --- inside -------------------------------------------------------------------------------
    def _target(self):
        camera = getattr(self._devices, "activeId", "") or ""
        host = self._connections.control_host(camera) if camera else ""
        if camera != self._camera:
            self._camera = camera
            self._state = None
            self._message = ""
            self.changed.emit()
        if not host or not self._agent.runs_ours_at(host):
            if self._state is not None:
                self._state = None
                self.changed.emit()
            return None
        return camera, host

    def _send(self, query: dict, optimistic: dict):
        if self._busy or not self.supported:
            return
        target = self._target()
        if target is None:
            self._message = "Камера не на зв’язку"
            self.changed.emit()
            return
        camera, host = target
        self._busy = True
        self._message = ""
        self._before = self._state
        self._state = {**(self._state or {}), **optimistic}
        self.changed.emit()
        path = PATH + "?" + urllib.parse.urlencode(query)
        self._run(camera, lambda: self._agent.encoder_json(host, path), "Камера не відповіла. Спробуйте ще раз")

    def _run(self, camera, call, fail_text):
        def work():
            try:
                state = call()
            except Exception:
                state = None
            if state is not None and state.get("httpStatus") == 404:
                self._got.emit(camera, {"httpStatus": 404}, fail_text)
            elif state is not None and state.get("httpStatus") == 400:
                self._got.emit(camera, None, "Камера не прийняла це значення")
            elif state is None or not state.get("ok"):
                self._got.emit(camera, None, fail_text)
            else:
                self._got.emit(camera, state, "")

        if self._run_async:
            threading.Thread(target=work, name="camera-pip", daemon=True).start()
        else:
            work()

    def _take(self, camera, state, message):
        was_busy = self._busy
        self._busy = False
        self._polling = False
        if camera != self._camera:
            return
        if state is not None and state.get("httpStatus") == 404:
            self._absent[camera] = self._clock()
            state = None
            self._state = None
            if was_busy:
                self._message = message
            self.changed.emit()
            return
        if state is not None:
            self._state = state
            self._message = ""
            self._misses = 0
        elif was_busy:
            self._message = message
            self._state = self._before  # what the camera had before; asked again at once
            QTimer.singleShot(0, self.refresh)
        else:
            # A poll without an answer: one lost packet keeps the controls, three in a row hide them.
            self._misses += 1
            if self._misses >= 3:
                self._state = None
        self.changed.emit()
