"""Picture-in-picture from a USB camera on our own firmware (owner, 2026-12-07).

ONE video stream, composed on the camera: the main camera plus any UVC USB camera plugged into it (an analog one
through a USB capture card too), the small picture in the top-right corner. From the station: on/off, swap places,
the small picture's size. The camera (our Waybeam module) answers GET /api/v1/pip through our agent's encoder
bridge; this asks it every few seconds and shows the controls only while a USB camera is plugged in (nothing to set
up: the camera finds it by itself, the picture is on by default).

Thermal settings (owner 2026-12-16, E3822A: an analogue thermal core through a USB grabber): the small picture's
corner (Uhiles 2.1.30+: ``corner`` in the answer) and size («Мала»/«Велика»), «Тепловізор на весь екран» (= swap:
Uhiles 2.1.30 draws the thermal picture big in the middle, 90 % of the frame; also Shift+U and the radio's swap) and
on/off. Off = the camera does not read the grabber at all (CPU and heat
down) and its agent lifts the 30-fps cap it holds while the picture is composed. Corner, size and on/off are kept
per camera here (``camera-thermal.json``) and given back to the camera each time it is heard again (the camera
keeps them too, in /etc/uhpip.conf); «на весь екран» is a flight-time switch and stays only on the camera.

Its own stream (owner 2026-12-16, «варіант 1»; Uhiles with ``stream`` in the answer): this station asks the camera
for the thermal picture as a separate H.265 stream (``stream=1``, never kept on the camera, so an older station keeps
the composed picture) whenever it can show it (camera_thermal: the video comes through the relay). The camera then
composes nothing (its CPU down, no 30-fps cap: ``active`` false) and the picture is a window of its own; the ⚙ corner
and size are that window's place, «на весь екран» its full screen. No thermal packet for STREAM_SILENT_S while the
camera says it sends: the station goes back to the composed picture for this camera until the station starts again.

NOT verified on the real SSC30KQ (test day: the camera's CPU, UVC cameras and capture cards).
"""

from __future__ import annotations

import threading
import time
import urllib.parse
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import json_store

PATH = "/api/v1/pip"
POLL_MS = 3000
NO_USB_S = 30.0  # no USB camera plugged in: asked again only this often (plugging one in shows within it)
NO_PIP_S = 300.0  # a firmware without picture-in-picture (404) is asked again only after this
SIZE_MIN, SIZE_MAX = 15, 50
SIZE_SMALL, SIZE_LARGE = 25, 40  # «Мала» / «Велика» (% of the frame's width; «Велика» = about half its height)
LARGE_FROM = 33  # a size set before (the camera's default 30, the old slider) counts as «Велика» from here
CORNERS = ("tl", "tr", "bl", "br")
SAVED_KEYS = ("enabled", "size", "corner")  # what the station keeps per camera and gives back

STREAM_SILENT_S = 15.0  # the camera sends its thermal stream but nothing comes: back to the composed picture

STREAM_TEXT = "Тепловізор іде окремим потоком у своєму вікні: камера його не склеює, обмеження 30 к/с немає."
ON_TEXT = "Камера склеює тепловізор у кадр: відео до 30 к/с, щоб не перегрівалась."
OFF_TEXT = "Тепловізор вимкнено: камера його не читає — менше навантаження й нагріву, обмеження 30 к/с знято."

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


def clean(saved: dict) -> dict:
    """A stored camera's settings, only the valid ones."""
    out = {}
    if isinstance(saved.get("enabled"), bool):
        out["enabled"] = saved["enabled"]
    if isinstance(saved.get("size"), int) and not isinstance(saved.get("size"), bool):
        out["size"] = max(SIZE_MIN, min(SIZE_MAX, saved["size"]))
    if saved.get("corner") in CORNERS:
        out["corner"] = saved["corner"]
    return out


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

    def __init__(
        self, devices, connections, agent, store_path=None, run_async=True, poll_ms=POLL_MS, clock=time.monotonic
    ):
        super().__init__()
        self._clock = clock
        self._path = Path(store_path) if store_path else None
        self._saved: dict[str, dict] = {
            k: clean(v) for k, v in json_store.read_json_dict(self._path).items() if isinstance(v, dict) and clean(v)
        }
        self._synced: set[str] = set()  # cameras given their saved settings since they were heard again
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
        self.thermal = None  # camera_thermal.ThermalRuntime: shows the thermal camera's own stream
        self._stream_since: dict[str, float] = {}  # camera → since when it says it sends its own thermal stream
        self._stream_refused: set[str] = set()  # cameras whose own stream never came (composed picture this run)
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
        if self.streamOn and self.thermal is not None:
            return self.thermal.full()
        return bool((self._state or {}).get("swap"))

    def _stream(self) -> dict | None:
        stream = (self._state or {}).get("stream")
        return stream if isinstance(stream, dict) else None

    @Property(bool, notify=changed)
    def streamOn(self):
        """The camera sends the thermal picture as its own stream (a window of its own, nothing composed)."""
        stream = self._stream()
        return bool(stream and stream.get("on") and self.enabled and self.available)

    @Property(int, notify=changed)
    def size(self):
        return int((self._state or {}).get("size") or 30)

    @Property(bool, notify=changed)
    def large(self):
        return self.size >= LARGE_FROM

    @Property(bool, notify=changed)
    def hasCorner(self):
        """This firmware places the small picture in any corner (Uhiles 2.1.30+)."""
        return (self._state or {}).get("corner") in CORNERS

    @Property(str, notify=changed)
    def corner(self):
        c = (self._state or {}).get("corner")
        return c if c in CORNERS else "tr"

    @Property(str, notify=changed)
    def cameraId(self):
        return self._camera

    @Property(str, notify=changed)
    def fpsNote(self):
        """On: the agent holds the video at 30 fps; off: the camera does not read the grabber, the cap is lifted."""
        if not self.supported:
            return ""
        if self.streamOn:
            return STREAM_TEXT
        return ON_TEXT if self.enabled else OFF_TEXT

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
        self._keep(enabled=bool(on))
        self._send({"enabled": 1 if on else 0}, {"enabled": bool(on)})

    @Slot()
    def toggle(self):
        self.setEnabled(not self.enabled)

    @Slot()
    def swap(self):
        if self.streamOn and self.thermal is not None:
            self.setFull(not self.swapped)  # its own window: the radio's swap = the window full screen
            return
        self._send({"swap": 0 if self.swapped else 1}, {"swap": not self.swapped})

    @Slot(bool)
    def setFull(self, on):
        """«Тепловізор на весь екран»: the camera swaps the two (the main camera small in the chosen corner); its own
        stream: its window goes full screen."""
        if self.streamOn and self.thermal is not None:
            self.thermal.set_full(bool(on))
            self.changed.emit()
            return
        if bool(on) != self.swapped:
            self._send({"swap": 1 if on else 0}, {"swap": bool(on)})

    @Slot()
    def toggleFull(self):
        if self.supported and self.enabled:
            self.setFull(not self.swapped)

    @Slot(int)
    def setSize(self, pct):
        pct = max(SIZE_MIN, min(SIZE_MAX, int(pct)))
        if pct != self.size:
            self._keep(size=pct)
            self._send({"size": pct}, {"size": pct})

    @Slot(bool)
    def setLarge(self, on):
        if bool(on) != self.large:
            self.setSize(SIZE_LARGE if on else SIZE_SMALL)

    @Slot(str)
    def setCorner(self, corner):
        if corner in CORNERS and self.hasCorner and corner != self.corner:
            self._keep(corner=corner)
            self._send({"corner": corner}, {"corner": corner})

    def forget(self, camera):
        """The camera was removed from the station: its thermal settings go too."""
        if self._saved.pop(camera, None) is not None:
            self._store()
        self._synced.discard(camera)

    def saved(self, camera) -> dict:
        return dict(self._saved.get(camera) or {})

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
            self._synced.discard(camera)  # heard again later: its saved settings are given back
            if self._state is not None:
                self._state = None
                self.changed.emit()
            return None
        return camera, host

    def _keep(self, **values):
        """The operator's choice, kept for this camera (given back when it is heard again)."""
        camera = self._camera
        if not camera or not self.supported:
            return
        saved = {**self._saved.get(camera, {}), **values}
        if saved != self._saved.get(camera):
            self._saved[camera] = saved
            self._store()

    def _store(self):
        if self._path is None:
            return
        try:
            json_store.write_json_atomic(self._path, {k: v for k, v in self._saved.items() if v}, indent=1)
        except OSError:
            pass  # kept on the camera anyway; tried again at the next change

    def _give_back(self, camera):
        """Once each time the camera is heard again: what the operator chose and the camera does not have."""
        self._synced.add(camera)
        state = self._state or {}
        if not (state.get("usb") or {}).get("present"):
            self._synced.discard(camera)  # no grabber: nothing shown, given back once it is plugged in
            return
        query = {}
        for key, value in (self._saved.get(camera) or {}).items():
            if key == "corner" and "corner" not in state:
                continue  # a firmware without corners (Uhiles ≤ 2.1.29)
            if key in state and state.get(key) != value:
                query[key] = (1 if value else 0) if key == "enabled" else value
        if query:
            optimistic = {k: (bool(v) if k == "enabled" else v) for k, v in query.items()}
            self._send(query, optimistic, fail_text="")

    def _follow_stream(self, camera):
        """Ask for the thermal camera's own stream whenever this station can show it; back to the composed picture
        when it never comes (STREAM_SILENT_S)."""
        stream = self._stream()
        if stream is None or self.thermal is None:
            return  # a firmware without it (Uhiles ≤ 2.1.30) or nothing to show it in
        if stream.get("on"):
            since = self._stream_since.setdefault(camera, self._clock())
            if (
                self._clock() - since >= STREAM_SILENT_S
                and self.thermal.silent_for() >= STREAM_SILENT_S
                and camera not in self._stream_refused
            ):
                self._stream_refused.add(camera)  # composed again for this run (an old way the packets cannot take)
        else:
            self._stream_since.pop(camera, None)
        want = bool(
            self.enabled and self.supported and camera not in self._stream_refused and self.thermal.can_receive(camera)
        )
        if not self.enabled:
            return  # the camera reads no grabber: nothing to change
        step = self.thermal.port_step(camera) if want else int(stream.get("pdelta") or 1)
        if want != bool(stream.get("wanted")) or step != int(stream.get("pdelta") or 1):
            self._send(
                {"stream": 1 if want else 0, "pdelta": step},
                {"stream": {**stream, "wanted": want, "pdelta": step}},
                fail_text="",
            )

    def _send(self, query: dict, optimistic: dict, fail_text="Камера не відповіла. Спробуйте ще раз"):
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
        self._run(camera, lambda: self._agent.encoder_json(host, path), fail_text)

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
            if camera not in self._synced and camera in self._saved:
                self.changed.emit()
                self._give_back(camera)
                if self._busy:
                    return
            self._follow_stream(camera)
            if self._busy:
                return
        elif was_busy:
            self._message = message
            self._state = self._before  # what the camera had before; asked again at once
            QTimer.singleShot(0, self.refresh)
        else:
            # A poll without an answer: one lost packet keeps the controls, three in a row hide them.
            self._misses += 1
            if self._misses >= 3:
                self._state = None
                self._synced.discard(camera)
        self.changed.emit()
