"""Additional video windows over the flight video: up to three, opened by the pilot.

The pilot presses "+" on a stream to see it in a window and "−" to close it; a
closed stream is stopped, so it spends no bitrate. The station never opens or
moves windows by itself; it remembers the windows of the last session and opens
them again where they stood (window_layout keeps them apart). Places and sizes
are kept as fractions of the flight area, so they survive a window resize.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import window_layout as layout
from video import VideoRuntime
from window_layout import DEFAULT_WIDTH, GAP, MAX_WIDTH, MIN_WIDTH  # noqa: F401 (kept importable from here)
from json_store import read_json_dict, write_json_atomic


MAX_WINDOWS = 3
# The map is a window like a video stream, but it spends no bitrate of the link.
MAP_ID = "map"
# The zone window (owner, 2026-12-07): a part of the main video, cut by the station from the picture it already
# has (no stream, no bitrate). A right click on the main video says where; nothing is drawn on the main video.
ZONE_ID = "zone"
ZONE_MIN, ZONE_MAX, ZONE_DEFAULT = 2.0, 8.0, 3.0
# Pseudo-streams: windows of the station's own, nothing to play for them.
OWN_IDS = (MAP_ID, ZONE_ID)
# Windows never lie over each other (owner's rule, 2026-12-07: «вікна ніколи не накладаються»): window_layout.py
# places them: a drop snaps to edges and neighbours, covered windows move aside. The «Розкладки вікон» panel and its
# «Вільне розміщення» are gone (owner, 2026-12-09: «просто прибери вікно і все»).


DISPLAY_DEFAULT = {
    "fill": False,
    "osd": False,
    # The picture settings of a stream (PictureEffect.qml): -100..100, sharpness 0..100; 0 = as sent.
    "brightness": 0,
    "contrast": 0,
    "saturation": 0,
    "gamma": 0,
    "sharpness": 0,
    "antifog": False,
}
PICTURE_KEYS = ("brightness", "contrast", "saturation", "gamma", "sharpness", "antifog")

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


def channel_for(stream) -> int:
    """Which of the camera's own encoders sends this stream: -1 for every window (Uhiles has one stream, on the
    main video; the station cannot set another window's quality)."""
    return -1


def _clamp(value, low, high):
    return max(low, min(high, float(value)))


def _zoom(value):
    """A wheel zoom {f 1…8, rx, ry}; None when there is none (1×) or it is not one."""
    try:
        f = _clamp(value["f"], 1.0, ZONE_MAX)
        if f <= 1.001:
            return None
        return {
            "f": round(f, 4),
            "rx": round(_clamp(value["rx"], 0.0, 1 - 1 / f), 5),
            "ry": round(_clamp(value["ry"], 0.0, 1 - 1 / f), 5),
        }
    except (KeyError, TypeError, ValueError):
        return None


class ExtraWindowsRuntime(QObject):
    changed = Signal()
    zoneAimed = Signal(float, float)  # a right click set the zone: the tracker follows the ground there

    def __init__(self, devices, workspace, store_path: Path, host_resolver=None, runtime_factory=None):
        super().__init__()
        self._demo = False
        self._fps = {}  # window index -> frames shown in the last second (for the flight bar)
        self._transport = {}  # window index -> "udp" / "tcp" (the spare way) / "" (for the flight bar)
        self._devices = devices
        self._workspace = workspace
        self._path = Path(store_path)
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
        for signal_name in ("changed", "streamsChanged"):
            signal = getattr(devices, signal_name, None)
            if signal is not None:
                signal.connect(self._camera_changed)
        if hasattr(workspace, "changed"):
            workspace.changed.connect(self.changed)
        self._camera = getattr(devices, "activeId", "")
        # The camera shows the zone itself (camera_zone, owner 2026-12-10): a right click only aims it, the
        # station's own zone window stays closed. A callable → bool, set at start.
        self.zone_elsewhere = lambda: False
        self.live = False  # the flight screen shows the windows (restoreSession … suspend)

    @staticmethod
    def _empty():
        return {
            "open": False,
            "streamId": "",
            "x": 0.0,
            "y": 0.0,
            "w": DEFAULT_WIDTH,
            "fullscreen": False,
            "detached": False,
            "zoom": None,  # a video window's wheel zoom {f, rx, ry} (remembered with the session)
        }

    # --- what QML shows -------------------------------------------------------
    @staticmethod
    def _label(stream_id):
        return {MAP_ID: "Мапа", ZONE_ID: "Зона"}.get(stream_id, "")

    def _streams(self):
        if self._demo:
            return [dict(s) for s in DEMO_STREAMS]
        return [s for s in getattr(self._devices, "activeStreams", []) if s.get("enabled", True)]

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
        out = []
        for index, (slot, runtime) in enumerate(zip(self._slots, self._runtimes)):
            out.append(
                {
                    **slot,
                    "index": index,
                    "name": self._label(slot["streamId"]) or self._cam(numbers.get(slot["streamId"], 0)),
                    "kind": slot["streamId"] if slot["streamId"] in OWN_IDS else "video",
                    "streamKind": slot["streamId"] if slot["streamId"] in OWN_IDS else kinds.get(slot["streamId"], ""),
                    "number": numbers.get(slot["streamId"], 0),
                    "channel": channels.get(slot["streamId"], -1),
                    "url": self._url(slot, runtime),
                    "display": self.display(slot["streamId"]) if slot["open"] else dict(DISPLAY_DEFAULT),
                    "state": self._state(slot, runtime),
                    "fps": self._fps.get(index, 0) if slot["open"] else 0,
                    "transport": self._transport.get(index, "") if slot["open"] else "",
                }
            )
        return out

    def _url(self, slot, runtime):
        if not slot["open"] or slot["streamId"] in OWN_IDS:
            return ""
        return "" if self._demo else runtime.url

    def _state(self, slot, runtime):
        if not slot["open"] or slot["streamId"] in OWN_IDS:
            return "stopped"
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
                "name": self._cam(numbers.get(s.get("id"), 0)),
                "kind": s.get("kind", ""),
                "slot": open_by_stream.get(s.get("id"), -1),
                "channel": channel_for(s),
                "number": numbers.get(s.get("id"), 0),
                "deviceId": s.get("device_id") or "",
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
            for own in (ZONE_ID, MAP_ID)
        ]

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
    @Slot(str, result="QVariantMap")
    def display(self, stream_id):
        saved = (self._camera_data().get("display") or {}).get(stream_id) or {}
        out = dict(DISPLAY_DEFAULT)
        out.update({k: saved[k] for k in DISPLAY_DEFAULT if k in saved})
        # Whether the picture is changed at all: only then does the screen spend work on it.
        out["adjusted"] = any(out[k] for k in PICTURE_KEYS)
        return out

    @Property("QVariantMap", notify=changed)
    def mainDisplay(self):
        """How the main stream is shown: its picture settings, for the big video."""
        return self.display(self._primary_id() or "")

    @Slot(str, str, "QVariant")
    def setDisplay(self, stream_id, key, value):
        """Fit or fill the window, the OSD in it, the picture settings (brightness, contrast...)."""
        if key not in DISPLAY_DEFAULT or not stream_id:
            return
        if isinstance(DISPLAY_DEFAULT[key], bool):
            value = bool(value)
        else:
            try:
                value = int(round(float(value)))
            except (TypeError, ValueError):
                return
            value = max(0 if key == "sharpness" else -100, min(100, value))
        entry = self._camera_data()
        display = entry.get("display") if isinstance(entry.get("display"), dict) else {}
        display.setdefault(stream_id, {})[key] = value
        entry["display"] = display
        self._write_camera(entry)
        self.changed.emit()

    @Slot(str)
    def resetPicture(self, stream_id):
        """The picture of one stream back to what the camera sends."""
        entry = self._camera_data()
        display = entry.get("display") if isinstance(entry.get("display"), dict) else {}
        saved = display.get(stream_id)
        if not stream_id or not isinstance(saved, dict):
            return
        for key in PICTURE_KEYS:
            saved.pop(key, None)
        entry["display"] = display
        self._write_camera(entry)
        self.changed.emit()

    # --- the zone window ---------------------------------------------------------------
    @Property("QVariantMap", notify=changed)
    def zone(self):
        """The zone: its middle as fractions of the main video's frame (x, y) and the zoom (f, 2…8×)."""
        saved = self._camera_data().get("zone")
        saved = saved if isinstance(saved, dict) else {}
        try:
            x, y = _clamp(saved.get("x", 0.5), 0.0, 1.0), _clamp(saved.get("y", 0.5), 0.0, 1.0)
            f = _clamp(saved.get("f", ZONE_DEFAULT), ZONE_MIN, ZONE_MAX)
        except (TypeError, ValueError):
            x, y, f = 0.5, 0.5, ZONE_DEFAULT
        return {"x": x, "y": y, "f": f}

    def _write_zone(self, **values):
        entry = self._camera_data()
        entry["zone"] = {**self.zone, **values}
        self._write_camera(entry)

    @Slot(float, float, result=int)
    def setZone(self, x, y):
        """A right click on the main video: the zone's middle there. Its window opens when it is closed (the
        zone itself is never drawn on the main video, so the window is how the pilot sees it)."""
        self._write_zone(x=_clamp(x, 0.0, 1.0), y=_clamp(y, 0.0, 1.0))
        self.changed.emit()
        self.zoneAimed.emit(self.zone["x"], self.zone["y"])  # the zone follows the ground there (zone_tracker)
        index = self.zoneIndex()
        if index < 0 and self.zone_elsewhere():
            return -1  # the camera's own window shows it (in the stream, the recording and the broadcast)
        return index if index >= 0 else self.open(ZONE_ID)

    def zoneIndex(self) -> int:
        """The zone window's index, -1 when it is closed."""
        return next((i for i, s in enumerate(self._slots) if s["open"] and s["streamId"] == ZONE_ID), -1)

    @Property("QVariantMap", notify=changed)
    def mainZoom(self):
        """The main video's wheel zoom of this camera as the pilot left it: f (1…8×) and the shown part's corner."""
        saved = self._camera_data().get("mainZoom")
        try:
            f = _clamp(saved["f"], 1.0, ZONE_MAX)
            return {"f": f, "rx": _clamp(saved["rx"], 0.0, 1 - 1 / f), "ry": _clamp(saved["ry"], 0.0, 1 - 1 / f)}
        except (KeyError, TypeError, ValueError):
            return {"f": 1.0, "rx": 0.0, "ry": 0.0}

    @Slot(float, float, float)
    def setMainZoom(self, f, rx, ry):
        if self._demo:
            return
        try:
            f = _clamp(f, 1.0, ZONE_MAX)
            value = {"f": round(f, 4), "rx": round(_clamp(rx, 0.0, 1.0), 5), "ry": round(_clamp(ry, 0.0, 1.0), 5)}
        except (TypeError, ValueError):
            return
        entry = self._camera_data()
        if entry.get("mainZoom") != value:
            entry["mainZoom"] = value
            self._write_camera(entry)

    @Slot(int, float, float, float)
    def setWindowZoom(self, index, f, rx, ry):
        """A video window's wheel zoom, remembered with the session (the zone keeps its own, the map has none)."""
        if not 0 <= index < MAX_WINDOWS or not self._slots[index]["open"] or self._slots[index]["streamId"] in OWN_IDS:
            return
        self._slots[index]["zoom"] = _zoom({"f": f, "rx": rx, "ry": ry})
        self._remember()

    @Slot(float)
    def setZoneFactor(self, f):
        """The wheel in the zone window: 2…8×."""
        f = _clamp(f, ZONE_MIN, ZONE_MAX)
        if abs(f - self.zone["f"]) > 1e-3:
            self._write_zone(f=round(f, 3))
            self.changed.emit()

    @Property(bool, notify=changed)
    def zoneOpen(self):
        """The zone's window is open (its tracker runs only then)."""
        return any(s["open"] and s["streamId"] == ZONE_ID for s in self._slots)

    @Property(int, notify=changed)
    def openCount(self):
        return sum(1 for s in self._slots if s["open"])

    @Property(int, notify=changed)
    def lastUsed(self):
        return self._last_used if 0 <= self._last_used < MAX_WINDOWS and self._slots[self._last_used]["open"] else -1

    # --- actions ----------------------------------------------------------------
    @Slot(str, result=int)
    def open(self, stream_id):
        return self._open(stream_id, None)

    def _open(self, stream_id, place):
        if not stream_id or stream_id == self._primary_id():
            return -1
        for index, slot in enumerate(self._slots):
            if slot["open"] and slot["streamId"] == stream_id:
                return index
        free = next((i for i, s in enumerate(self._slots) if not s["open"]), -1)
        if free < 0:
            return -1
        if stream_id not in OWN_IDS and not self._demo and not self._runtimes[free].prepare(stream_id):
            self.changed.emit()
            return -1
        self._slots[free] = {**self._empty(), "open": True, "streamId": stream_id}
        self._settle_new(free, place, from_bottom=stream_id == ZONE_ID)
        self._last_used = free
        self._remember()
        if not self._restoring:  # restoreSession tells QML once, after all its windows (each «changed» re-reads all)
            self.changed.emit()
        return free

    @Slot(int)
    def close(self, index):
        """The pilot closed a window: the next start opens the others only."""
        self._close(index)
        self._remember()

    def _close(self, index):
        if not 0 <= index < MAX_WINDOWS or not self._slots[index]["open"]:
            return
        if self._slots[index]["streamId"] not in OWN_IDS:
            self._runtimes[index].stop()
        self._slots[index] = self._empty()
        if self._last_used == index:
            self._last_used = next((i for i, s in enumerate(self._slots) if s["open"]), -1)
        self.changed.emit()

    @Slot()
    def suspend(self):
        """The windows close for a while (the drone disconnected, another camera, setting up the flight screen):
        the session stays as it was, restoreSession() opens it again."""
        self.live = False
        for index in range(MAX_WINDOWS):
            if self._slots[index]["open"]:
                self._runtimes[index].stop()
                self._slots[index] = self._empty()
        self._last_used = -1
        self.changed.emit()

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
        entry = self._camera_data()
        if entry.get("session") == session:
            return
        entry["session"] = session
        self._write_camera(entry)

    @Slot(result=int)
    def restoreSession(self):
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
                try:
                    place = (float(item["x"]), float(item["y"]), float(item["w"]))
                except (KeyError, TypeError, ValueError):
                    continue
                if item.get("streamId") == ZONE_ID and self.zone_elsewhere():
                    continue  # the camera's own window shows the zone now
                index = self._open(str(item.get("streamId", "")), place)
                if index < 0:
                    continue
                opened += 1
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
        return [(s["x"], s["y"], s["w"]) if s["open"] and not s["detached"] else None for s in self._slots]

    def _apply(self, rects):
        for slot, rect in zip(self._slots, rects):
            if rect is not None:
                slot["x"], slot["y"], slot["w"] = (round(v, 6) for v in rect)

    def _order(self, last=-1):
        """Who keeps its place first when windows must move: the one used last, then the others; `last` at the end."""
        first = [self._last_used] if 0 <= self._last_used < MAX_WINDOWS and self._last_used != last else []
        return first + [i for i in range(MAX_WINDOWS) if i not in first and i != last] + ([last] if last >= 0 else [])

    def _settle_new(self, index, place, from_bottom=False):
        """A window comes onto the flight screen: where it was saved (moved to the nearest free place), else the first
        free place; no room: every window smaller together, then tiled."""
        rects = self._rects()
        rects[index] = None
        if place:
            spot = layout.fit(place, rects, self._aspect)
        else:
            spot = layout.next_spot(rects, DEFAULT_WIDTH, self._aspect, from_bottom=from_bottom)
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
        """The pilot dropped or resized a window (fractions of the flight area): it stays there and the windows it would
        cover move aside (window_layout.drop)."""
        if 0 <= index < MAX_WINDOWS and self._slots[index]["open"]:
            rects = self._rects()
            if rects[index] is None:
                return
            self._apply(layout.drop(index, (x, y, w), rects, self._aspect, old=rects[index]))
            self._last_used = index
            self._remember()
            self.changed.emit()

    @Slot(int, float, float, float, result="QVariantMap")
    def snapped(self, index, x, y, w):
        """While the pilot drags a window: where it would stick (the area's edges, the other windows' sides)."""
        rects = self._rects()
        if 0 <= index < MAX_WINDOWS:
            rects[index] = None
        sx, sy, _ = layout.snap((x, y, w), rects, self._aspect)
        return {"x": sx, "y": sy}

    @Slot(int, float, float, result=float)
    def maxWidth(self, index, right, top):
        """Resizing by the bottom-left corner: how wide the window may grow before it reaches a neighbour."""
        if not 0 <= index < MAX_WINDOWS:
            return MIN_WIDTH
        return layout.max_width(index, right, top, self._rects(), self._aspect)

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
                self._settle_new(index, (slot["x"], slot["y"], slot["w"]))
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
        if 0 <= index < MAX_WINDOWS:
            self._runtimes[index].markPlaying()

    @Slot(int, str)
    def playbackError(self, index, message):
        if 0 <= index < MAX_WINDOWS:
            self._runtimes[index].playbackError(message)

    # --- the store: per camera, the last session's windows ---------------------------
    def _load(self) -> dict:
        return read_json_dict(self._path)

    def _camera_data(self, data=None) -> dict:
        data = self._load() if data is None else data
        entry = data.get(self._camera_key())
        return entry if isinstance(entry, dict) else {}

    def forget(self, device_id):
        """A camera deleted from the archive: its window arrangement goes."""
        data = self._load()
        if device_id and data.pop(device_id, None) is not None:
            write_json_atomic(self._path, data, ensure_ascii=False)

    def _write_camera(self, entry: dict):
        data = self._load()
        data[self._camera_key()] = entry
        write_json_atomic(self._path, data, ensure_ascii=False)

    def _current(self):
        return [{"streamId": s["streamId"], "x": s["x"], "y": s["y"], "w": s["w"]} for s in self._slots if s["open"]]

    def _camera_changed(self):
        if self._demo:
            return
        camera = getattr(self._devices, "activeId", "")
        if camera != self._camera:
            self._camera = camera
            self.suspend()
            if camera:
                self.restoreSession()  # this camera's windows as the pilot left them
        else:
            known = {s.get("id") for s in self._streams()} | set(OWN_IDS)
            for index, slot in enumerate(self._slots):
                if slot["open"] and slot["streamId"] not in known:
                    self._close(index)  # a stream gone for now: it comes back with the next session
            self.changed.emit()
