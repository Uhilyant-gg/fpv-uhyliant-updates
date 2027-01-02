"""Additional video windows over the flight video: up to three, opened by the pilot.

The pilot presses "+" on a stream to see it in a window and "−" to close it; a
closed stream is stopped, so it spends no bitrate. The station never opens or
moves windows by itself; it remembers the windows of the last session and opens
them again where they stood (window_layout keeps them apart). Places and sizes
are kept as fractions of the flight area, so they survive a window resize.

A window's size is locked until the pilot unlocks that window (owner 2026-12-16); unlocked, any edge or corner resizes
it into any shape. The lock is kept per stream and camera, with the place and size.
"""

from __future__ import annotations

import copy
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import thread_start
import window_layout as layout
from video import VideoRuntime
from window_layout import DEFAULT_WIDTH, GAP, MAX_WIDTH, MIN_WIDTH  # noqa: F401 (kept importable from here)
from json_store import read_json_dict, write_json_atomic


MAX_WINDOWS = 3
# The map is a window like a video stream, but it spends no bitrate of the link.
MAP_ID = "map"
# «Зона» (removed 2026-12-16): a window a session remembered from before never opens again.
ZONE_ID = "zone"
ZOOM_MAX = 8.0  # the wheel zoom of the main video and of a window
# Pseudo-streams: windows of the station's own, nothing to play for them.
OWN_IDS = (MAP_ID,)
# The drone camera's USB camera, «Камера 2 · USB» (camera_pip / camera_thermal, owner 2026-12-16): a window like a
# camera's stream, played from this PC's loopback (the relay hands its packets on). Listed while a USB device is plugged
# in; the camera sends it only while its window is open (closed = hold, to save traffic).
THERMAL_ID = "uh-thermal"
MAX_PLACES = 16  # windows whose last place is kept (per camera)
# Each window's last place, lock aside, kept per stream also while it is not open (the key is the older «closed»).
PLACES = "closed"
FILE_LOOK_S = 2.0  # the store's file is looked at this often for another writer (never on the GUI thread)
NO_FILE = ()  # its mark when there is none
# Windows never lie over each other (owner's rule, 2026-12-07: «вікна ніколи не накладаються»): window_layout.py
# places them: a drop snaps to edges and neighbours, covered windows move aside. The «Розкладки вікон» panel and its
# «Вільне розміщення» are gone (owner, 2026-12-09: «просто прибери вікно і все»).


# «Антитуман» (PictureEffect.qml): this PC's own haze removal for a stream, on the video card.
DISPLAY_DEFAULT = {"fill": False, "osd": False, "antifog": False}
# This PC's other picture settings of a stream (brightness, contrast, saturation, shadows, sharpness on the video card)
# are GONE (owner, 2026-12-10: «приберай, але потрібно щоб був антитуман»): they doubled the camera's own «Картинка»
# (which also reaches the recording, the broadcast and the encoder) and a forgotten −95 darkened the owner's picture.
# Values stored by older versions are ignored (= as the camera sends) and dropped at the next write.
RETIRED_PICTURE_KEYS = ("brightness", "contrast", "saturation", "gamma", "sharpness")
# …except for camera 2 when its USB device cannot do them itself (owner 2026-12-17, «якщо налаштування карти
# захоплення чи uvc не доступні то тоді вже на пк»): brightness / contrast / saturation of camera 2's window on this
# PC's video card, −100…100, 0 = as the device sends (usb_picture.pcKeys says which ones; never one the device has).
# Shown only while set (not 0), so a stream without them looks as before.
PC_PICTURE_KEYS = ("pcBrightness", "pcContrast", "pcSaturation")

# «Налаштування польотного екрана» (no drone): the streams a camera would have; their windows show a still
# picture (ExtraVideoWindow.qml), nothing plays.
DEMO_STREAMS = (
    # Two streams, as on the station's camera (owner, 2026-12-02): the SSC30KQ's own and the thermal
    # camera on its USB capture card, both encoded by the SSC30KQ.
    {"id": "demo-main", "name": "Кам 1", "kind": "main"},
    {
        "id": "demo-thermal",
        "name": "Кам 2",
        "kind": "thermal",
        "path": "/stream=3",
        "controls": ["bitrate", "size", "fps", "gopSize"],
    },
)
DEMO_KEY = "setup-demo"  # the windows arranged while setting up are kept apart from the cameras'


SECOND_CHANNEL = 1  # camera 2 (the USB device's own stream): its presets are second_presets', not the main video's


def channel_for(stream) -> int:
    """Which of the camera's own encoders sends this stream: 1 for camera 2 (the USB device's own stream, its own
    presets: owner 2026-12-16), -1 for every other window (the station cannot set that window's quality)."""
    return SECOND_CHANNEL if (stream or {}).get("id") == THERMAL_ID else -1


def _clamp(value, low, high):
    return max(low, min(high, float(value)))


def _place(item):
    """A saved place (x, y, w) or (x, y, w, h); None when it is not one."""
    try:
        place = (float(item["x"]), float(item["y"]), float(item["w"]))
        return place if item.get("h") is None else (*place, float(item["h"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _rect_of(slot):
    place = (slot["x"], slot["y"], slot["w"])
    return (*place, slot["h"]) if slot.get("h") else place


def _geometry(slot):
    """What a window's place is kept as: where, how big, shaped by the pilot, in its own Windows window."""
    return (
        {"x": slot["x"], "y": slot["y"], "w": slot["w"], "detached": bool(slot["detached"])}
        | ({"h": slot["h"]} if slot["h"] else {})
        | ({"free": True} if slot["free"] else {})
    )


def _keep_place(entry: dict, stream_id, item: dict):
    """`item` is the stream's last place from now on (the newest MAX_PLACES are kept)."""
    places = dict(entry[PLACES]) if isinstance(entry.get(PLACES), dict) else {}
    if places.get(stream_id) == item:
        return
    places.pop(stream_id, None)
    places[stream_id] = item
    entry[PLACES] = dict(list(places.items())[-MAX_PLACES:])


def _zoom(value):
    """A wheel zoom {f 1…8, rx, ry}; None when there is none (1×) or it is not one."""
    try:
        f = _clamp(value["f"], 1.0, ZOOM_MAX)
        if f <= 1.001:
            return None
        return {
            "f": round(f, 4),
            "rx": round(_clamp(value["rx"], 0.0, 1 - 1 / f), 5),
            "ry": round(_clamp(value["ry"], 0.0, 1 - 1 / f), 5),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _pc_level(value) -> int:
    """A PC picture level as kept: a whole number −100…100 (0 also for anything not a number)."""
    try:
        return max(-100, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return 0


class ExtraWindowsRuntime(QObject):
    changed = Signal()

    def __init__(self, devices, workspace, store_path: Path, host_resolver=None, runtime_factory=None):
        super().__init__()
        self._demo = False
        self._fps = {}  # window index -> frames shown in the last second (for the flight bar)
        self._transport = {}  # window index -> "udp" / "tcp" (the spare way) / "" (for the flight bar)
        self._devices = devices
        self._workspace = workspace
        self._path = Path(store_path)
        self._kept: tuple = (None, {})  # (the file's mark, what it holds; None = never looked): see _load
        self._kept_lock = threading.Lock()
        self._saves = 0
        self._clock = time.monotonic
        self._looked_at = time.monotonic()
        self._looking = False
        factory = runtime_factory or (lambda: VideoRuntime(devices))
        self._runtimes = [factory() for _ in range(MAX_WINDOWS)]
        for runtime in self._runtimes:
            if host_resolver is not None:
                runtime.host_resolver = host_resolver
            runtime.changed.connect(self.changed)
        self._slots = [self._empty() for _ in range(MAX_WINDOWS)]
        self._last_used = -1
        self._restoring = False  # opening the last session's windows: nothing is written meanwhile
        self._aspect = 1366 / 724  # width / height of the flight area; QML keeps it current
        self._told_streams = None  # the list of streams the screen was last told about (_streams_changed)
        for name, take in (("changed", self._camera_changed), ("streamsChanged", self._streams_changed)):
            signal = getattr(devices, name, None)
            if signal is not None:
                signal.connect(take)
        if hasattr(workspace, "changed"):
            workspace.changed.connect(self.changed)
        self._camera = getattr(devices, "activeId", "")
        self.live = False  # the flight screen shows the windows (restoreSession … suspend)
        self._thermal = None  # camera_thermal.ThermalRuntime (attach_thermal)
        self._thermal_shown = None  # what the screen was last told about camera 2 (_thermal_changed)
        # Any other `changed` told the screen something else since: the next answer of camera 2 is told again.
        self.changed.connect(self._forget_shown)

    # --- the thermal camera's own stream (camera_thermal) ---------------------------------------------
    def attach_thermal(self, thermal):
        self._thermal = thermal
        thermal.windows = self
        thermal.changed.connect(self._thermal_changed)
        pip = getattr(thermal, "pip", None)
        if pip is not None and hasattr(pip, "changed"):
            pip.changed.connect(self._thermal_changed)

    def _pip(self):
        return getattr(self._thermal, "pip", None) if self._thermal is not None else None

    def _thermal_on(self) -> bool:
        """«Камера 2 · USB» is listed: a USB video device is plugged into the flown camera, or the flown drone had one
        and it is gone or deaf now (camera_pip.listed: its button and window stay, with the reason)."""
        pip = self._pip()
        return bool(not self._demo and pip is not None and getattr(pip, "listed", pip.available))

    def _thermal_there(self) -> bool:
        pip = self._pip()
        return bool(not self._demo and pip is not None and pip.available)

    def _usb_off(self) -> bool:
        """The pilot closed «Камера 2 · USB» (kept per camera): it does not open by itself, the camera does not send."""
        return self._camera_data().get("usbOff") is True

    def _set_usb_off(self, off: bool):
        entry = self._camera_data(sure=True)
        if bool(entry.get("usbOff")) != off:
            if off:
                entry["usbOff"] = True
            else:
                entry.pop("usbOff", None)
            self._write_camera(entry)

    def _tell_shown(self):
        pip = self._pip()
        if pip is not None and hasattr(pip, "set_shown"):
            pip.set_shown(self._thermal_index() >= 0)

    def _thermal_index(self) -> int:
        return next((i for i, s in enumerate(self._slots) if s["open"] and s["streamId"] == THERMAL_ID), -1)

    def thermal_place(self):
        """Where «Камера 2 · USB» opens the first time: the top-right corner, a quarter of the width."""
        w = max(MIN_WIDTH, min(MAX_WIDTH, 0.25))
        return (round(max(0.0, 1.0 - w - layout.MARGIN), 6), round(layout.MARGIN, 6), w)

    def _thermal_changed(self):
        """A USB device was plugged in or out: «Камера 2 · USB» is listed or not; its window opens by itself in flight
        unless the pilot closed it (then the camera does not send it until the pilot opens it again)."""
        index = self._thermal_index()
        if not self._thermal_on():
            if index >= 0 and not self._demo:
                self._close(index)  # unplugged (or another camera): the window goes, the pilot's choice stays
        elif index < 0 and self.live and not self._usb_off() and self._thermal_there():
            # The camera tells of its USB device a moment after the flight screen is there (and again after a
            # reconnect): the window comes back as it was, not as a new one (owner, 2.1.32: its size was lost).
            self._reopen(THERMAL_ID, self.thermal_place(), as_left=True)
        self._tell_shown()
        # Its tile: listed, sending or not, why. Only when what the screen shows really changed: the camera's answers
        # come every 1-3 s, each came here twice (camera_thermal.changed is also passed on as camera_pip.changed),
        # and every `changed` makes the screen read all the windows again (audit 2.1.48, P2).
        try:
            shown = (self.windows, self.sources)
        except Exception:
            shown = None  # cannot tell: say it, as before
        if shown is None or shown != self._thermal_shown:
            self.changed.emit()  # forgets what was told (_forget_shown) ...
            self._thermal_shown = shown  # ... so it is kept only after

    def _forget_shown(self):
        self._thermal_shown = None

    @staticmethod
    def _empty():
        return {
            "open": False,
            "streamId": "",
            "x": 0.0,
            "y": 0.0,
            "w": DEFAULT_WIDTH,
            "h": None,  # the pilot's own height (fraction of the area); None: 16:9
            "free": False,  # shaped with Shift: the window keeps it instead of taking its picture's shape
            "fullscreen": False,
            "detached": False,
            "zoom": None,  # a video window's wheel zoom {f, rx, ry} (remembered with the session)
        }

    # --- what QML shows -------------------------------------------------------
    def _label(self, stream_id):
        if stream_id == THERMAL_ID:
            # «Камера 2 · USB», or the device's name with «· USB» (camera_pip.label)
            pip = self._pip()
            return str(getattr(pip, "label", "") or "") or "Камера 2 · USB"
        return {MAP_ID: "Мапа"}.get(stream_id, "")

    def _streams(self):
        if self._demo:
            return [dict(s) for s in DEMO_STREAMS]
        streams = [s for s in getattr(self._devices, "activeStreams", []) if s.get("enabled", True)]
        if self._thermal_on():
            streams.append({"id": THERMAL_ID, "kind": "thermal", "device_id": getattr(self._devices, "activeId", "")})
        return streams

    def _primary_id(self):
        if self._demo:
            return DEMO_STREAMS[0]["id"]
        return (getattr(self._workspace, "state", {}) or {}).get("primaryId", "")

    def _camera_key(self):
        return DEMO_KEY if self._demo else getattr(self._devices, "activeId", "")

    @Property(bool, notify=changed)
    def demo(self):
        return self._demo

    @Slot(bool)
    def setDemo(self, on):
        """Setting up the flight screen: the windows offer the sample streams instead of a camera's."""
        on = bool(on)
        if on == self._demo:
            return
        self.suspend()
        self._demo = on
        self.changed.emit()

    @staticmethod
    def _cam(number):
        """Streams are named by their number (owner, 2026-12-02): «Кам 1», «Кам 2»… not «Тепловізор»."""
        return f"Кам {number}" if number else ""

    def _numbers(self):
        """Streams are told apart by number, not by name: 1 is the main one, the others follow."""
        primary = self._primary_id()
        others = [s.get("id") for s in self._streams() if s.get("id") != primary]
        return {stream_id: index + 2 for index, stream_id in enumerate(others)} | {primary: 1}

    @Property("QVariantList", notify=changed)
    def windows(self):
        kinds = {s.get("id"): s.get("kind", "") for s in self._streams()}
        channels = {s.get("id"): channel_for(s) for s in self._streams()}
        numbers = self._numbers()
        unlocked = self._unlocked()
        out = []
        for index, (slot, runtime) in enumerate(zip(self._slots, self._runtimes)):
            out.append(
                {
                    **slot,
                    "index": index,
                    "locked": slot["streamId"] not in unlocked,
                    "name": self._label(slot["streamId"]) or self._cam(numbers.get(slot["streamId"], 0)),
                    "kind": slot["streamId"] if slot["streamId"] in OWN_IDS else "video",
                    "streamKind": slot["streamId"] if slot["streamId"] in OWN_IDS else kinds.get(slot["streamId"], ""),
                    "number": numbers.get(slot["streamId"], 0),
                    "channel": channels.get(slot["streamId"], -1),
                    "url": self._url(slot, runtime),
                    "display": self.display(slot["streamId"]) if slot["open"] else dict(DISPLAY_DEFAULT),
                    "state": self._state(slot, runtime),
                    "fps": self._fps.get(index, 0) if slot["open"] else 0,
                    "kbps": self._kbps(slot),
                    "transport": self._transport.get(index, "") if slot["open"] else "",
                    # camera 2 cannot send at all: the window says why instead of staying black
                    "why": self._pip_says(slot, "cannotWhy"),
                    # the camera itself stopped it (its heat; an older firmware also the link, its processor): «Обладнання» tells it
                    "rest": self._pip_says(slot, "pauseWhy"),
                }
            )
        return out

    def _kbps(self, slot) -> int:
        """What the window's stream carries now (kbit/s) for the flight bar's row: the thermal stream's own count
        (bench 2.1.31: the row said «— Мбіт/с» while ~0,4 Мбіт/с came); 0 = not known."""
        if not slot["open"] or slot["streamId"] != THERMAL_ID or self._thermal is None:
            return 0
        try:
            return int(getattr(self._thermal, "kbps", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def _url(self, slot, runtime):
        if not slot["open"] or slot["streamId"] in OWN_IDS:
            return ""
        if slot["streamId"] == THERMAL_ID:
            return self._thermal.url if self._thermal is not None else ""
        return "" if self._demo else runtime.url

    def _state(self, slot, runtime):
        if not slot["open"] or slot["streamId"] in OWN_IDS:
            return "stopped"
        if slot["streamId"] == THERMAL_ID:
            return "playing" if self._thermal is not None and self._thermal.live else "connecting"
        return "playing" if self._demo else runtime.state

    @Property("QVariantList", notify=changed)
    def sources(self):
        """Streams of the camera in flight that can go into a window (not the main one)."""
        primary = self._primary_id()
        open_by_stream = {s["streamId"]: i for i, s in enumerate(self._slots) if s["open"]}
        numbers = self._numbers()
        return [
            {
                "id": s.get("id"),
                "name": self._label(s.get("id")) or self._cam(numbers.get(s.get("id"), 0)),
                "kind": s.get("kind", ""),
                "slot": open_by_stream.get(s.get("id"), -1),
                "channel": channel_for(s),
                "number": numbers.get(s.get("id"), 0),
                "deviceId": s.get("device_id") or "",
                # the camera sends this stream now (the tile green, owner 2026-12-16): a pulled stream while its
                # window is open, «Камера 2 · USB» while the camera says so
                "sending": self._sending(s.get("id"), open_by_stream),
                # camera 2 the drone had is not there now: its button stays, dimmed, the reason in «why»
                "lost": s.get("id") == THERMAL_ID and not self._thermal_there(),
                "why": self._why(s.get("id")),
            }
            for s in self._streams()
            if s.get("id") != primary
        ] + [
            {
                "id": own,
                "name": self._label(own),
                "kind": own,
                "slot": open_by_stream.get(own, -1),
                "channel": -1,
                "number": 0,
            }
            for own in OWN_IDS
        ]

    def _sending(self, stream_id, open_by_stream) -> bool:
        if stream_id == THERMAL_ID:
            pip = self._pip()
            return bool(pip is not None and pip.sending and stream_id in open_by_stream and self._thermal_there())
        return stream_id in open_by_stream

    def _why(self, stream_id) -> str:
        pip = self._pip()
        if stream_id != THERMAL_ID or pip is None:
            return ""
        return str(getattr(pip, "notSendingWhy", "") or "")

    def _pip_says(self, slot, name: str) -> str:
        pip = self._pip() if slot["open"] and slot["streamId"] == THERMAL_ID and not self._demo else None
        return str(getattr(pip, name, "") or "")

    @Property(str, notify=changed)
    def mainId(self):
        """The main stream's id (in the simulation the teaching one): its ⚙ «Картинка» is kept under it."""
        return self._primary_id() or ""

    @Property(str, notify=changed)
    def mainDeviceId(self):
        """The camera the main stream comes from: the ⚙'s «Камера» block asks THAT id («Тести 2.1.3», 2026-12-10: it was
        given the stream's own id, no camera has it, so the block never showed)."""
        primary = self._primary_id()
        stream = next((s for s in self._streams() if s.get("id") == primary), None)
        if stream is not None and stream.get("device_id"):
            return str(stream["device_id"])
        return "" if self._demo else str(getattr(self._devices, "activeId", "") or "")

    @Property(str, notify=changed)
    def mainName(self):
        return self._cam(1) if self._streams() else ""

    # --- how each stream is shown in its window -----------------------------------
    def _pc_key(self, stream_id) -> str:
        """Where this PC's picture levels of a stream are kept: camera 2's belong to its USB device, not to the window
        (a card swapped for a USB camera must not leave it the card's brightness). "" = no device, no levels."""
        if stream_id != THERMAL_ID:
            return stream_id
        dev = str(getattr(self._pip(), "deviceId", "") or "")
        return f"{THERMAL_ID}@{dev}" if dev else ""

    @Slot(str, result="QVariantMap")
    def display(self, stream_id):
        kept = self._camera_data().get("display") or {}
        saved, levels = kept.get(stream_id) or {}, kept.get(self._pc_key(stream_id)) or {}
        out = dict(DISPLAY_DEFAULT)
        out.update({k: bool(saved[k]) for k in DISPLAY_DEFAULT if k in saved})
        for key in PC_PICTURE_KEYS:
            value = _pc_level(levels.get(key))
            if value:
                out[key] = value
        return out

    @Property("QVariantMap", notify=changed)
    def mainDisplay(self):
        """How the main stream is shown (fit/fill, the OSD, «Антитуман»), for the big video."""
        return self.display(self._primary_id() or "")

    @Slot(str, str, "QVariant")
    def setDisplay(self, stream_id, key, value):
        """Fit or fill the window, the OSD in it, «Антитуман»."""
        if (key not in DISPLAY_DEFAULT and key not in PC_PICTURE_KEYS) or not stream_id:
            return
        entry = self._camera_data(sure=True)
        display = entry.get("display") if isinstance(entry.get("display"), dict) else {}
        for saved in display.values():
            if isinstance(saved, dict):
                for old in RETIRED_PICTURE_KEYS:
                    saved.pop(old, None)
        if key in PC_PICTURE_KEYS:
            level, where = _pc_level(value), self._pc_key(stream_id)
            if not where:
                return  # unplugged this very moment
            if level:
                display.setdefault(where, {})[key] = level
            else:
                (display.get(where) or {}).pop(key, None)
        else:
            display.setdefault(stream_id, {})[key] = bool(value)
        entry["display"] = display
        self._write_camera(entry)
        self.changed.emit()

    @Property("QVariantMap", notify=changed)
    def mainZoom(self):
        """The main video's wheel zoom of this camera as the pilot left it: f (1…8×) and the shown part's corner."""
        saved = self._camera_data().get("mainZoom")
        try:
            f = _clamp(saved["f"], 1.0, ZOOM_MAX)
            return {"f": f, "rx": _clamp(saved["rx"], 0.0, 1 - 1 / f), "ry": _clamp(saved["ry"], 0.0, 1 - 1 / f)}
        except (KeyError, TypeError, ValueError):
            return {"f": 1.0, "rx": 0.0, "ry": 0.0}

    @Slot(float, float, float)
    def setMainZoom(self, f, rx, ry):
        if self._demo:
            return
        try:
            f = _clamp(f, 1.0, ZOOM_MAX)
            value = {"f": round(f, 4), "rx": round(_clamp(rx, 0.0, 1.0), 5), "ry": round(_clamp(ry, 0.0, 1.0), 5)}
        except (TypeError, ValueError):
            return
        entry = self._camera_data(sure=True)
        if entry.get("mainZoom") != value:
            entry["mainZoom"] = value
            self._write_camera(entry)

    @Slot(int, float, float, float)
    def setWindowZoom(self, index, f, rx, ry):
        """A video window's wheel zoom, remembered with the session (the map has none)."""
        if not 0 <= index < MAX_WINDOWS or not self._slots[index]["open"] or self._slots[index]["streamId"] in OWN_IDS:
            return
        self._slots[index]["zoom"] = _zoom({"f": f, "rx": rx, "ry": ry})
        self._remember()

    @Property(int, notify=changed)
    def openCount(self):
        return sum(1 for s in self._slots if s["open"])

    @Property(int, notify=changed)
    def lastUsed(self):
        return self._last_used if 0 <= self._last_used < MAX_WINDOWS and self._slots[self._last_used]["open"] else -1

    # --- actions ----------------------------------------------------------------
    @Slot(str, result=int)
    def open(self, stream_id):
        """The pilot opens a window: where it stood when it was closed last (also across a restart; «Тести 2.1.13»
        item 18: the map came back in the default corner), else the first free place."""
        index = self._reopen(stream_id)
        if stream_id == THERMAL_ID and index >= 0:
            self._set_usb_off(False)  # opened by the pilot: opens by itself again, the camera sends it
        return index

    def _reopen(self, stream_id, default=None, as_left=False):
        """A window where this stream stood last. `as_left`: it went by itself (not closed by the pilot), so its zoom
        and full screen come back too."""
        places = self._camera_data().get(PLACES)
        item = places.get(stream_id) if isinstance(places, dict) else None
        place = _place(item) if isinstance(item, dict) else None
        was_open = any(s["open"] and s["streamId"] == stream_id for s in self._slots)
        self._restoring = True  # the screen is told (and the place written) once, the whole window at once
        try:
            index = self._open(stream_id, place or default)
        finally:
            self._restoring = False
        if index < 0 or was_open:
            return index
        if place is None:
            self._remember()
            self.changed.emit()
            return index
        slot = self._slots[index]
        slot["free"] = item.get("free") is True
        slot["detached"] = item.get("detached") is True
        if as_left:
            slot["zoom"] = _zoom(item.get("zoom"))
            slot["fullscreen"] = item.get("fullscreen") is True and not slot["detached"]
            if slot["fullscreen"]:
                self._last_used = index
        self._remember()
        self.changed.emit()
        return index

    def _open(self, stream_id, place):
        if not stream_id or stream_id == ZONE_ID or stream_id == self._primary_id():
            return -1  # the old «Зона» window (removed) or the main video itself
        for index, slot in enumerate(self._slots):
            if slot["open"] and slot["streamId"] == stream_id:
                return index
        free = next((i for i, s in enumerate(self._slots) if not s["open"]), -1)
        if free < 0:
            return -1
        if stream_id == THERMAL_ID and not self._thermal_on():
            return -1  # listed only while a USB device is plugged in
        if (
            stream_id not in OWN_IDS
            and stream_id != THERMAL_ID
            and not self._demo
            and not self._runtimes[free].prepare(stream_id)
        ):
            self.changed.emit()
            return -1
        self._slots[free] = {**self._empty(), "open": True, "streamId": stream_id}
        self._settle_new(free, place)
        self._last_used = free
        self._remember()
        if stream_id == THERMAL_ID:
            self._tell_shown()  # opened: the camera sends it again (hold=0)
        if not self._restoring:  # restoreSession tells QML once, after all its windows (each «changed» re-reads all)
            self.changed.emit()
        return free

    @Slot(int)
    def close(self, index):
        """The pilot closed a window: the next start opens the others only; its place is kept for when it opens again."""
        if 0 <= index < MAX_WINDOWS and self._slots[index]["open"]:
            slot = self._slots[index]
            entry = self._camera_data(sure=True)
            _keep_place(entry, slot["streamId"], _geometry(slot))
            self._write_camera(entry)
            # A window of a camera 2 that is not there is only put away: back by itself when the camera 2 is.
            thermal = slot["streamId"] == THERMAL_ID and self._thermal_there()
        else:
            thermal = False
        self._close(index)
        self._remember()
        if thermal:
            self._set_usb_off(True)  # closed by the pilot: the camera stops sending it; not opened by itself again

    def _close(self, index):
        if not 0 <= index < MAX_WINDOWS or not self._slots[index]["open"]:
            return
        if self._slots[index]["streamId"] not in OWN_IDS and self._slots[index]["streamId"] != THERMAL_ID:
            self._runtimes[index].stop()
        thermal = self._slots[index]["streamId"] == THERMAL_ID
        self._slots[index] = self._empty()
        if thermal:
            self._tell_shown()  # closed: the camera holds it (hold=1)
        if self._last_used == index:
            self._last_used = next((i for i, s in enumerate(self._slots) if s["open"]), -1)
        self.changed.emit()

    @Slot()
    def suspend(self):
        """The windows close for a while (the drone disconnected, another camera, setting up the flight screen):
        the session stays as it was, restoreSession() opens it again."""
        shown = self.live or self.openCount > 0
        self.live = False
        for index in range(MAX_WINDOWS):
            if self._slots[index]["open"]:
                self._runtimes[index].stop()
                self._slots[index] = self._empty()
        self._last_used = -1
        self._tell_shown()  # «Камера 2 · USB» not shown: the camera holds it
        if shown:  # suspended already (leaving a flight asks twice, opening one from the home screen): nothing new
            self.changed.emit()
        return shown

    # --- the last session (owner, 2026-12-08: «станція має пам'ятати, як вікна були розташовані в останній сесії») ---
    def _remember(self):
        """Every change the pilot makes is written at once: what is open, where, how big, full screen or in its own
        Windows window. A crash or a power cut keeps it too."""
        if self._restoring:
            return
        session = [
            {**item, "fullscreen": bool(s["fullscreen"]), "detached": bool(s["detached"])}
            | ({"zoom": s["zoom"]} if s.get("zoom") else {})
            for item, s in zip(self._current(), [s for s in self._slots if s["open"]])
        ]
        entry = self._camera_data(sure=True)
        before = dict(entry)
        entry["session"] = session
        # Each open window's place is also kept by stream: a window that opens later than the others (camera 2) or
        # is not in the session any more comes back where it was.
        for slot in self._slots:
            if slot["open"]:
                item = _geometry(slot) | ({"fullscreen": True} if slot["fullscreen"] else {})
                _keep_place(entry, slot["streamId"], item | ({"zoom": slot["zoom"]} if slot.get("zoom") else {}))
        if entry != before:
            self._write_camera(entry)

    @Slot(result=int)
    def restoreSession(self):
        opened = self._restore()
        if self._thermal_on() and self._thermal_index() < 0:
            self._thermal_changed()  # the thermal stream comes already: its window too
        return opened

    def _restore(self):
        """The flight screen opens (the drone connected, the station started again): the windows the pilot had open
        last time, where they stood. A place that no longer fits this screen (another display or resolution) goes to
        the nearest free one; no room: all smaller together, then tiled (window_layout), never over each other."""
        self.live = True
        if self.openCount:
            return 0
        session = self._camera_data().get("session")
        if not isinstance(session, list) or not session:
            return 0
        self._restoring = True
        opened = 0
        try:
            for item in session[:MAX_WINDOWS]:
                if not isinstance(item, dict):
                    continue
                place = _place(item)
                if place is None:
                    continue
                index = self._open(str(item.get("streamId", "")), place)
                if index < 0:
                    continue
                opened += 1
                self._slots[index]["free"] = item.get("free") is True
                self._slots[index]["zoom"] = _zoom(item.get("zoom"))
                if item.get("detached") is True:
                    self._slots[index]["detached"] = True
                elif item.get("fullscreen") is True:
                    self._slots[index]["fullscreen"] = True
                    self._last_used = index
        finally:
            self._restoring = False
        self.changed.emit()
        return opened

    def _height(self, w):
        """A 16:9 window's height as a fraction of the flight area's height."""
        return layout.height(w, self._aspect)

    def _rects(self):
        """Every window's place on the flight screen; None: closed or in its own Windows window (takes no room)."""
        return [_rect_of(s) if s["open"] and not s["detached"] else None for s in self._slots]

    def _apply(self, rects):
        for slot, rect in zip(self._slots, rects):
            if rect is not None:
                slot["x"], slot["y"], slot["w"] = (round(v, 6) for v in rect[:3])
                slot["h"] = round(rect[3], 6) if len(rect) > 3 else None

    def _order(self, last=-1):
        """Who keeps its place first when windows must move: the one used last, then the others; `last` at the end."""
        first = [self._last_used] if 0 <= self._last_used < MAX_WINDOWS and self._last_used != last else []
        return first + [i for i in range(MAX_WINDOWS) if i not in first and i != last] + ([last] if last >= 0 else [])

    def _settle_new(self, index, place):
        """A window comes onto the flight screen: where it was saved (moved to the nearest free place), else the first
        free place; no room: every window smaller together, then tiled."""
        rects = self._rects()
        rects[index] = None
        if place:
            spot = layout.fit(layout.flush(place, rects, self._aspect), rects, self._aspect)
        else:
            spot = layout.next_spot(rects, DEFAULT_WIDTH, self._aspect)
        if spot is None:
            rects[index] = tuple(place) if place else (1 - DEFAULT_WIDTH - layout.MARGIN, layout.MARGIN, DEFAULT_WIDTH)
            rects = layout.settle(rects, self._aspect, order=self._order(last=index))
        else:
            rects[index] = spot
        self._apply(rects)

    def _settle_all(self):
        self._apply(layout.settle(self._rects(), self._aspect, order=self._order()))

    @Slot(float)
    def setAspect(self, aspect):
        """The flight area changed its shape: keep the windows apart and on screen."""
        if aspect > 0 and abs(aspect - self._aspect) > 1e-3:
            self._aspect = float(aspect)
            self._settle_all()
            self.changed.emit()

    @Slot(int, float, float, float)
    def place(self, index, x, y, w):
        """The pilot dropped a window (fractions of the flight area): it stays there and the windows it would
        cover move aside (window_layout.drop)."""
        if 0 <= index < MAX_WINDOWS and self._slots[index]["open"]:
            rects = self._rects()
            if rects[index] is None:
                return
            h = self._slots[index]["h"]
            rect = (x, y, w, h) if h else (x, y, w)
            self._apply(layout.drop(index, rect, rects, self._aspect, old=rects[index]))
            self._last_used = index
            self._remember()
            self.changed.emit()

    @Slot(int, float, float, float, result="QVariantMap")
    def snapped(self, index, x, y, w):
        """While the pilot drags a window: where it would stick (the area's edges, the other windows' sides)."""
        rects = self._rects()
        if 0 <= index < MAX_WINDOWS:
            rects[index] = None
        h = self._slots[index]["h"] if 0 <= index < MAX_WINDOWS else None
        sx, sy = layout.snap((x, y, w, h) if h else (x, y, w), rects, self._aspect)[:2]
        return {"x": sx, "y": sy}

    # --- the lock and the free resize (owner 2026-12-16) -----------------------------------------------------------
    def _unlocked(self) -> list:
        saved = self._camera_data().get("unlocked")
        return saved if isinstance(saved, list) else []

    @Slot(int, bool)
    def setLocked(self, index, on):
        """Locked (the default): the window cannot be resized. Moving it stays as ever."""
        if not (0 <= index < MAX_WINDOWS and self._slots[index]["open"]):
            return
        stream = self._slots[index]["streamId"]
        unlocked = [s for s in self._unlocked() if s != stream]
        if not on:
            unlocked.append(stream)
        entry = self._camera_data(sure=True)
        entry["unlocked"] = unlocked[-MAX_PLACES:]
        self._write_camera(entry)
        self.changed.emit()

    @Slot(int, float, float, float, float, float, float, float, float, result="QVariantMap")
    def resized(self, index, x, y, w, h, nx, ny, nw, nh):
        """While edges are dragged from (x, y, w, h) to (nx, ny, nw, nh): where they go, stuck to the area's edges and
        the other windows and never over one."""
        rects = self._rects()
        if 0 <= index < MAX_WINDOWS:
            rects[index] = None
        out = layout.resize((x, y, w, h), (nx, ny, nw, nh), rects, self._aspect)
        return dict(zip(("x", "y", "w", "h"), out))

    @Slot(int, float, float, float, float)
    def resize(self, index, x, y, w, h):
        """The pilot let go of a resized window (values from `resized`). A locked window stays as it was."""
        if not (0 <= index < MAX_WINDOWS and self._slots[index]["open"]):
            return
        slot = self._slots[index]
        if slot["streamId"] not in self._unlocked() or slot["detached"]:
            return
        slot.update(x=round(x, 6), y=round(y, 6), w=round(w, 6), h=round(h, 6))
        self._last_used = index
        self._remember()
        self.changed.emit()

    @Slot(int, float, float, float, float, float, str, bool)
    def finishResize(self, index, x, y, w, h, ratio, sides, free):
        """`resize`, then the picture's shape (`ratio`, 0 = a map or a filled picture: none) unless Shift was held."""
        if not (0 <= index < MAX_WINDOWS and self._slots[index]["open"]):
            return
        slot = self._slots[index]
        if slot["streamId"] not in self._unlocked() or slot["detached"]:
            return
        slot["free"] = bool(free)
        self.resize(index, x, y, w, h)
        self._fit(index, ratio, sides)

    @Slot(int, float)
    def fitPicture(self, index, ratio):
        """A video window is never larger than its picture (no black bands inside), locked or not."""
        self._fit(index, ratio, "")

    def _fit(self, index, ratio, sides):
        if not (0 <= index < MAX_WINDOWS and ratio > 0):
            return
        slot = self._slots[index]
        if not slot["open"] or slot["free"] or slot["detached"] or slot["streamId"] in OWN_IDS:
            return
        rects = self._rects()
        old = layout._box(rects[index], self._aspect)
        rects[index] = None
        new = layout.keep_aspect(old, ratio, sides, rects, self._aspect)
        if max(abs(a - b) for a, b in zip(old, new)) < 0.002:  # about a pixel: nothing to do
            return
        slot.update(x=round(new[0], 6), y=round(new[1], 6), w=round(new[2], 6), h=round(new[3], 6))
        self._remember()
        self.changed.emit()

    @Slot(int, bool)
    def setFullscreen(self, index, on):
        if 0 <= index < MAX_WINDOWS and self._slots[index]["open"]:
            self._slots[index]["fullscreen"] = bool(on)
            self._last_used = index
            self._remember()
            self.changed.emit()

    @Slot(int, bool)
    def setDetached(self, index, on):
        if 0 <= index < MAX_WINDOWS and self._slots[index]["open"]:
            self._slots[index]["detached"] = bool(on)
            self._slots[index]["fullscreen"] = False
            if not on:  # back on the flight screen: its old place, or the nearest free one
                slot = self._slots[index]
                self._settle_new(index, _rect_of(slot))
            self._remember()
            self.changed.emit()

    @Slot(int)
    def touch(self, index):
        """The pilot used this window: Tab and the controller switch go to it."""
        if 0 <= index < MAX_WINDOWS and self._slots[index]["open"]:
            self._last_used = index
            self.changed.emit()

    # --- playback bookkeeping for QML ---------------------------------------------
    @Slot(int, result=bool)
    def reconnect(self, index):
        if 0 <= index < MAX_WINDOWS and self._slots[index]["streamId"] == THERMAL_ID:
            # Nothing to reconnect on the camera: the window's player opens its loopback again (its SDP names the
            # newest port). False here left the player stopped for good after its first error (bench 2.1.33: camera 2
            # began sending a few seconds after a camera restart, the player gave up at 2 s, «немає сигналу» for the
            # whole flight until «Вийти» → «Підключитися знову»). Its port taken by somebody else: a new one, and the
            # window opens its new address by itself (bench 2.1.46: it asked for the taken one again all flight long).
            if self._slots[index]["open"] and hasattr(self._thermal, "renew"):
                self._thermal.renew()
            return bool(self._slots[index]["open"])
        return 0 <= index < MAX_WINDOWS and self._slots[index]["open"] and self._runtimes[index].reconnect()

    @Slot(int, int)
    def reportFps(self, index, fps):
        """Once a second from each window: how many frames it showed (the flight bar's rows)."""
        if 0 <= index < MAX_WINDOWS and self._fps.get(index) != int(fps):
            self._fps[index] = int(fps)
            self.changed.emit()

    @Slot(int, str)
    def reportTransport(self, index, transport):
        """How the window's video comes: "udp", or "tcp" when UDP does not get through (amber on the bar)."""
        if 0 <= index < MAX_WINDOWS and self._transport.get(index, "") != transport:
            self._transport[index] = transport
            self.changed.emit()

    @Slot(int)
    def markPlaying(self, index):
        if 0 <= index < MAX_WINDOWS and self._slots[index]["streamId"] != THERMAL_ID:
            self._runtimes[index].markPlaying()

    @Slot(int, str)
    def playbackError(self, index, message):
        if not 0 <= index < MAX_WINDOWS:
            return
        if self._slots[index]["streamId"] != THERMAL_ID:
            self._runtimes[index].playbackError(message)
        elif hasattr(self._thermal, "player_error"):
            self._thermal.player_error(message)

    # --- the store: per camera, the last session's windows ---------------------------
    def _load(self, sure=False) -> dict:
        """The file's data, a copy of its own. The windows ask for it many times a second on the GUI thread: they get what
        is in memory. Another writer of the file (the account's sync, a restore) is looked for every FILE_LOOK_S in a
        thread of its own: one slow look at the disk stood the screen for 397 ms at the flight's start (bench 2.1.44)
        and 56–150 ms in flight (2.1.45). `sure`: before a write the file is looked at now, so nobody's change is lost."""
        self._fresh(sure)
        return copy.deepcopy(self._kept[1])

    def _fresh(self, sure=False):
        if sure or self._kept[0] is None:
            self._look_at_file()
        elif not self._looking and self._clock() - self._looked_at >= FILE_LOOK_S:
            self._looking = True
            self._looked_at = self._clock()
            self._in_background(self._look_later)

    @staticmethod
    def _in_background(work):
        thread_start.start(threading.Thread(target=work, name="windows-file", daemon=True))

    def _look_later(self):
        try:
            self._look_at_file()
        finally:
            self._looking = False

    def _look_at_file(self):
        """The file read again when it itself changed; a save made meanwhile wins over what was read before it."""
        saves = self._saves
        mark = self._file_mark()
        if mark == self._kept[0]:
            return
        data = read_json_dict(self._path)
        with self._kept_lock:
            if saves == self._saves:
                self._kept = (mark, data)

    def _file_mark(self):
        try:
            stat = self._path.stat()
        except OSError:
            return NO_FILE
        return stat.st_mtime_ns, stat.st_size

    def _save(self, data: dict):
        write_json_atomic(self._path, data, ensure_ascii=False)
        mark = self._file_mark()
        with self._kept_lock:
            self._saves += 1
            self._kept = (mark, copy.deepcopy(data))

    def _camera_data(self, data=None, sure=False) -> dict:
        """This camera's entry. ``sure`` (before a write): a copy of the caller's own, read from the file now. Without
        it the entry is only READ, so it is handed out as it is kept: every such read used to copy the settings of ALL
        saved cameras, 38-76 times for one answer of camera 2 — 170-345 ms on the screen's thread with 40 cameras
        (audit 2.1.48, P1). Whoever reads it this way must not change it."""
        if data is None and not sure:
            self._fresh()
            data = self._kept[1]
        elif data is None:
            data = self._load(sure)
        entry = data.get(self._camera_key())
        return entry if isinstance(entry, dict) else {}

    def forget(self, device_id):
        """A camera deleted from the archive: its window arrangement goes."""
        data = self._load(sure=True)
        if device_id and data.pop(device_id, None) is not None:
            self._save(data)

    def _write_camera(self, entry: dict):
        data = self._load(sure=True)
        data[self._camera_key()] = entry
        self._save(data)

    def _current(self):
        return [
            {"streamId": s["streamId"], "x": s["x"], "y": s["y"], "w": s["w"]}
            | ({"h": s["h"]} if s["h"] else {})
            | ({"free": True} if s["free"] else {})
            for s in self._slots
            if s["open"]
        ]

    def _streams_changed(self):
        """«changed» and «streamsChanged» come in a row from one reading of the list (devices._load makes a new one every
        time): the second time the screen has it already."""
        if self._told_streams is None or self._told_streams is not getattr(self._devices, "streams", None):
            self._camera_changed()

    def _camera_changed(self):
        if self._demo:
            return
        self._told_streams = getattr(self._devices, "streams", None)
        camera = getattr(self._devices, "activeId", "")
        if camera != self._camera:
            self._camera = camera
            told = self.suspend()
            opened = self.restoreSession() if camera else 0  # this camera's windows as the pilot left them
            if not told and not opened:
                self.changed.emit()  # another camera all the same
        else:
            known = {s.get("id") for s in self._streams()} | set(OWN_IDS)
            for index, slot in enumerate(self._slots):
                if slot["open"] and slot["streamId"] not in known:
                    self._close(index)  # a stream gone for now: it comes back with the next session
            self.changed.emit()
