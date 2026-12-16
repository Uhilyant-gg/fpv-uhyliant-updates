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

«USB-пристрої» (owner 2026-12-16): any USB video device — an analogue grabber (with a thermal or a day camera
behind it), a digital USB thermal core (InfiRay / Topdon / HIKMICRO, Y16), a USB camera. The camera finds and names
them itself (``devices`` in the answer); the station shows the list (unsupported ones with the reason), lets the
pilot pick which one is used (``dev``, one at a time), the preset (``preset``: Авто / Мінімум / Баланс / Максимум,
kept on the camera and here) and how it is shown (``display``: its own window — the second stream — or the corner of
the main video, composed; kept here only). A grabber cannot tell a thermal camera from a day one: the pilot may name
it (``names``, kept here); the window and the recording use that name.

Held off-flight (owner 2026-12-16, «Автоперевірка 2.1.31»: the thermal stream went on after «Вийти»): a camera whose
firmware knows ``hold`` (Uhiles 2.1.32+) is told ``hold=1`` as soon as its flight ends — it stops reading, encoding
and sending the USB picture, the device and every setting stay — and ``hold=0`` when it flies again.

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
SAVED_KEYS = ("enabled", "size", "corner", "preset", "dev")  # what the station keeps per camera and gives back
PRESETS = ("auto", "min", "bal", "max")
PRESET_TEXT = {"auto": "Авто", "min": "Мінімум", "bal": "Баланс", "max": "Максимум"}
# Camera 2's ladder (owner 2026-12-16: the same steps as the main camera, second_presets.py): «k<kbit/s>», taken only
# by a firmware that says "ladder" (Uhiles fw#65); an older one gets the nearest of its own four.
LADDER = ("k100", "k300", "k600", "k1200", "k2560", "k4096", "k6144")


def older_preset(preset: str) -> str:
    """A ladder step as a firmware without the ladder takes it: the nearest of «Мінімум / Баланс / Максимум»."""
    if preset not in LADDER:
        return preset
    kbps = int(preset[1:])
    return "min" if kbps <= 300 else ("bal" if kbps <= 600 else "max")


DISPLAYS = ("window", "corner")  # its own window (the second stream) / composed into the main video's corner
KIND_TEXT = {"grabber": "Аналогова камера (граббер)", "thermal": "Тепловізор USB", "camera": "USB-камера"}
WHY_TEXT = {
    "mjpeg": "дає лише MJPEG — камера не розпаковує його, не перевантажуючи процесор",
    "h264": "дає лише H.264 — передати його як є камера не вміє",
    "format": "невідомий формат картинки",
}
RAW_ONLY = ("Y16", "GREY")  # a digital thermal core's raw picture: only its own window (never composed)
NAME_MAX = 24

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
    if saved.get("preset") in PRESETS + LADDER:
        out["preset"] = saved["preset"]
    if isinstance(saved.get("dev"), str) and dev_id_ok(saved["dev"]):
        out["dev"] = saved["dev"]
    if saved.get("display") in DISPLAYS:
        out["display"] = saved["display"]
    names = saved.get("names")
    if isinstance(names, dict):
        names = {k: v.strip()[:NAME_MAX] for k, v in names.items() if dev_id_ok(k) and isinstance(v, str) and v.strip()}
        if names:
            out["names"] = names
    return out


def dev_id_ok(dev: str) -> bool:
    """A USB vendor:product id as the camera gives it ("534d:2109"), or "" (the first one it can use)."""
    if dev == "":
        return True
    head, _, tail = dev.partition(":")
    hexa = set("0123456789abcdef")
    return len(head) == 4 and len(tail) == 4 and set(head + tail) <= hexa


def device_name(dev: dict, names: dict | None = None) -> str:
    """What the pilot reads for a USB device: his own name for it, else its kind and the device's own name."""
    own = (names or {}).get(str(dev.get("id") or ""))
    if own:
        return own
    kind = str(dev.get("kind") or "")
    label = str(dev.get("name") or "").strip()
    if kind == "grabber":
        return KIND_TEXT["grabber"]
    if kind in KIND_TEXT:
        return f"{KIND_TEXT[kind]} ({label})" if label else KIND_TEXT[kind]
    return label or "USB-пристрій"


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
    # Its own window (the own stream): «на весь екран» swaps the thermal window and the main video (Main.qml
    # swapWithWindow), owner 2026-12-16 «Автоперевірка 2.1.31».
    swapWindowRequested = Signal()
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
        self._flown = ""  # the camera flown at the last look (its flight's end holds its USB picture)
        self._thermal_main = False  # the thermal window and the main video changed places (Main.qml)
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
            return self._thermal_main or self.thermal.full()
        return bool((self._state or {}).get("swap"))

    @Slot(bool)
    def setThermalShownAsMain(self, on):
        """Main.qml: the thermal window is (not) on the big screen, the main video in its place."""
        if bool(on) != self._thermal_main:
            self._thermal_main = bool(on)
            self.changed.emit()

    def _names(self) -> dict:
        return dict((self._saved.get(self._camera) or {}).get("names") or {})

    def _devices_list(self) -> list:
        devices = (self._state or {}).get("devices")
        return [d for d in devices if isinstance(d, dict)] if isinstance(devices, list) else []

    def _active_device(self) -> dict:
        usb = self._usb()
        for dev in self._devices_list():
            if usb.get("id") and dev.get("id") == usb.get("id"):
                return dev
        return {
            "id": usb.get("id", ""),
            "name": usb.get("name", ""),
            "kind": usb.get("kind", ""),
            "fmt": usb.get("format", ""),
        }

    @Property("QVariantList", notify=changed)
    def devices(self):
        """«USB-пристрої»: every USB video device the camera found, for QML."""
        names = self._names()
        active = self._usb().get("id", "")
        out = []
        for dev in self._devices_list():
            dims = f"{dev.get('w')}×{dev.get('h')}" if dev.get("w") and dev.get("h") else ""
            info = " · ".join(
                str(x) for x in (dims, f"{dev['fps']} к/с" if dev.get("fps") else "", dev.get("fmt")) if x
            )
            out.append(
                {
                    "id": str(dev.get("id") or ""),
                    "name": device_name(dev, names),
                    "kind": str(dev.get("kind") or ""),
                    "ok": bool(dev.get("ok")),
                    "why": ""
                    if dev.get("ok")
                    else "Не підтримується: " + WHY_TEXT.get(str(dev.get("why") or ""), "невідомий формат"),
                    "info": info,
                    "active": bool(active) and dev.get("id") == active,
                    "renamable": dev.get("kind") == "grabber",
                }
            )
        return out

    @Property(bool, notify=changed)
    def canStream(self):
        """The camera can send it as its own stream (and this station show it): «Показ» is a choice."""
        return self._stream() is not None and self.thermal is not None

    @Property(bool, notify=changed)
    def hasDevices(self):
        """The camera told its list of USB devices (a firmware with «USB-пристрої»)."""
        return bool(self._devices_list())

    @Property(str, notify=changed)
    def deviceName(self):
        """The used device's name: the window's and the recording's label."""
        return device_name(self._active_device(), self._names()) if self.available else ""

    @Property(str, notify=changed)
    def preset(self):
        state = self._state or {}
        return state.get("preset") if state.get("preset") in PRESETS + LADDER else "auto"

    @Property(bool, notify=changed)
    def hasPreset(self):
        return "preset" in (self._state or {})

    @Property(bool, notify=changed)
    def ladder(self):
        """This firmware takes camera 2's ladder steps (k100…k6144)."""
        return (self._state or {}).get("ladder") is True

    @Property(str, notify=changed)
    def wantedPreset(self):
        """The pilot's choice for camera 2 (a ladder step even where the firmware holds its nearest one)."""
        return str((self._saved.get(self._camera) or {}).get("preset") or self.preset)

    @Property(str, notify=changed)
    def display(self):
        """«Окремим вікном» (default) / «У кутку основного відео»."""
        if self.rawOnly:
            return "window"
        return (self._saved.get(self._camera) or {}).get("display", "window")

    @Property(bool, notify=changed)
    def rawOnly(self):
        """A digital thermal core's raw picture: the camera cannot compose it, only its own window."""
        return str(self._usb().get("format") or "") in RAW_ONLY

    @Property(str, notify=changed)
    def streamInfo(self):
        """What the second stream really carries now: «25 к/с · 400 кбіт/с · 720×576», or the pause."""
        stream = self._stream() or {}
        if not stream.get("on"):
            return ""
        if stream.get("paused"):
            return "пауза — слабкий канал, основне відео має перевагу; повернеться саме"
        parts = []
        if stream.get("fps"):
            parts.append(f"{round(float(stream['fps']))} к/с")
        kbps = stream.get("kbpsReal") or stream.get("kbps")
        if kbps:
            parts.append(f"{round(float(kbps))} кбіт/с")
        if stream.get("w") and stream.get("h"):
            parts.append(f"{stream['w']}×{stream['h']}")
        return " · ".join(parts)

    @Property(str, notify=changed)
    def summary(self):
        """«Обладнання»: the USB device's line — how it is shown and what really arrives at this station."""
        if not self.available:
            return ""
        if not self.supported:
            return "не підтримується"
        if not self.enabled:
            return "вимкнено"
        stream = self._stream() or {}
        if not stream.get("on"):
            fps = (self._state or {}).get("fps")
            return "у кутку основного відео" + (f" · {round(float(fps))} к/с" if fps else "")
        if stream.get("paused"):
            return "окремим вікном · пауза: слабкий канал, основне відео має перевагу"
        thermal = self.thermal
        got = []
        if thermal is not None and getattr(thermal, "live", False):
            got.append(f"{round(float(thermal.fps))} к/с")
            got.append(f"{int(thermal.kbps)} кбіт/с")
        else:
            got.append("не доходить")
        if stream.get("w") and stream.get("h"):
            got.append(f"{stream['w']}×{stream['h']}")
        breaks = int(getattr(thermal, "breaks", 0) or 0) if thermal is not None else 0
        if breaks:
            got.append(f"обривів: {breaks}")
        return "окремим вікном · " + " · ".join(got)

    @Property(bool, notify=changed)
    def lagging(self):
        """The second stream asked for and not arriving or paused («Обладнання» amber)."""
        stream = self._stream() or {}
        thermal = self.thermal
        return bool(
            stream.get("on") and (stream.get("paused") or not (thermal is not None and getattr(thermal, "live", False)))
        )

    @Property(int, notify=changed)
    def receivedKbps(self):
        """What arrives of the second stream now (kbit/s): «Зв’язок» adds it to the video's."""
        thermal = self.thermal
        return int(getattr(thermal, "kbps", 0) or 0) if thermal is not None else 0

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
        stream: its window and the main video change places (owner 2026-12-16: a real swap — the main video in the
        small window, never gone; again = back)."""
        if self.streamOn and self.thermal is not None:
            if self.thermal.full():
                self.thermal.set_full(False)  # a full-screen window first back in its place (it hid the main video)
            if bool(on) != self._thermal_main:
                self.swapWindowRequested.emit()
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

    @Slot(str)
    def setPreset(self, preset):
        if preset in PRESETS + LADDER and self.hasPreset:
            self._keep(preset=preset)
            held = preset if self.ladder else older_preset(preset)
            self._send({"preset": held}, {"preset": held})

    @Slot(str)
    def setDevice(self, dev):
        """«USB-пристрої»: this device is used (one at a time)."""
        if dev_id_ok(dev) and self.hasDevices:
            self._keep(dev=dev)
            self._send({"dev": dev}, {"dev": dev})

    @Slot(str)
    def setDisplay(self, mode):
        """«Окремим вікном» / «У кутку основного відео»: kept here; the next look asks the camera for it."""
        if mode in DISPLAYS and self.supported:
            self._keep(display=mode)
            self.changed.emit()
            camera = self._camera
            if camera and not self._busy:
                self._follow_stream(camera)

    @Slot(str, str)
    def rename(self, dev, name):
        """The pilot's own name for a device (a grabber cannot tell a thermal camera from a day one); "" = its own."""
        if not dev_id_ok(dev) or not dev:
            return
        names = self._names()
        name = str(name or "").strip()[:NAME_MAX]
        if name:
            names[dev] = name
        else:
            names.pop(dev, None)
        self._keep(names=names)
        self.changed.emit()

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
        # The flown camera, else the one whose ⚙ is open on the home screen (bench 2.1.31: with no camera flown the
        # ⚙ never showed «USB-пристрої», its only place outside the flight).
        watched = getattr(self._agent, "watched", None)
        active = getattr(self._devices, "activeId", "") or ""
        if self._flown and active != self._flown:
            self._hold_after_flight(self._flown)
        self._flown = active
        camera = active or (watched() if callable(watched) else "") or ""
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
        if not camera or not (self.supported or self.hasDevices):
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
            if key == "preset" and state.get("ladder") is not True:
                value = older_preset(value)  # a firmware without the ladder: its nearest preset
            if key in state and state.get(key) != value:
                query[key] = (1 if value else 0) if key == "enabled" else value
        if query:
            optimistic = {k: (bool(v) if k == "enabled" else v) for k, v in query.items()}
            self._send(query, optimistic, fail_text="")

    def _flying(self, camera) -> bool:
        return bool(camera) and camera == (getattr(self._devices, "activeId", "") or "")

    def _hold_after_flight(self, camera):
        """«Вийти»: the flown camera stops its USB picture at once (hold=1), whatever is looked at next. A firmware
        without ``hold`` answers 400: nothing changes there."""
        host = self._connections.control_host(camera)
        if not host or not self._agent.runs_ours_at(host):
            return
        if camera == self._camera and self._state is not None and "hold" not in self._state:
            return  # a firmware without it (Uhiles ≤ 2.1.31)
        self._run(camera, lambda: self._agent.encoder_json(host, PATH + "?hold=1"), "")

    def _follow_hold(self, camera):
        """The USB picture only while this camera flies (hold=0), held otherwise (hold=1)."""
        state = self._state or {}
        if "hold" not in state or not (state.get("usb") or {}).get("present"):
            return  # a firmware without it, or nothing plugged in
        hold = not self._flying(camera)
        if bool(state.get("hold")) != hold:
            self._send({"hold": 1 if hold else 0}, {"hold": hold}, fail_text="")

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
        corner = self.display == "corner"
        want = bool(
            self.enabled
            and self.supported
            and not corner
            and camera not in self._stream_refused
            and self.thermal.can_receive(camera)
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
        if self._busy or not (self.supported or (set(query) == {"dev"} and self.hasDevices)):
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
            self._follow_hold(camera)  # first: the picture back before its stream is asked for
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
