"""Camera 2's own presets (owner 2026-12-16): camera 2 = the USB device's own stream on the video's port + 1.

Owner decisions (the plan for the flight screen's stream rows):

1. Each camera has its own preset, chosen from its own row; camera 2's choice never touches the main camera's.
2. The same layout as the main camera (owner 2026-12-17, video_presets.LADDER_KBPS): «Авто 1 · Авто 2 · 0,1 · 0,2 ·
   0,3 · 0,6 · 1 · 1,9 · 3,4 · 6 Мбіт/с» on the keys 1, 2 and 3…0. Each step shows the frames and the picture THIS
   device gives (a 256×192 thermal core at 9 frames, a 720×576 grabber at 25): ``stream_params`` mirrors the camera's
   own uh_usb_stream_params (Uhiles uh_usbdev.c) so the menu says what the camera will send.
3. Camera 2's «Авто 1» / «Авто 2» have their own bitrate limits (kept by the station, sent with the preset as amin /
   amax to a firmware that takes them); its device's frames stay (smooth before sharp, it is often a thermal camera);
   on a weak link first less bitrate, then a smaller picture, then a pause.
4. Both on «Авто»: the link is shared and camera 2 gives way first (owner decision A, the camera's agent does it:
   uhagent.c th_level); ``split_auto`` is the same rule on the station's figures, for what the menu says.

A firmware with an older ladder or without one gets the nearest of its own steps (camera_pip.wire); a firmware
without «Авто»'s limits keeps its own tuning; the menu says so.
"""

from __future__ import annotations

import math

from PySide6.QtCore import Property, QObject, Signal, Slot

import video_presets as vp

AUTO_KEY = vp.AUTO_KEY
AUTO2_KEY = vp.AUTO2_KEY
AUTO_KEYS = vp.AUTO_KEYS
KEYS = vp.KEYS[: len(vp.LADDER_KBPS)]  # "3"…"0"
STEPS = dict(zip(KEYS, vp.LADDER_KBPS))
NAMES = dict(zip(KEYS, vp.LADDER_NAMES))
# The camera's own numbers (uh_usbdev.c), kept the same here: below 0,6 Mbit/s a big picture is halved, below 0,2 at
# most 15 frames; «Авто» from its 0,4 Mbit/s for a 720×576 picture, scaled by the pixels.
HALF_BELOW_KBPS = 600
FEW_FPS_BELOW_KBPS = 200
FEW_FPS = 15
AUTO_REF_KBPS = 400
REF_PX = 720 * 576
SRC_FPS_DEFAULT = 25
# The link shared by two «Авто» (decision A): camera 2 takes at most a quarter, never so much that the main video
# falls under 1,2 Mbit/s; under 0,1 Mbit/s for it — paused.
SECOND_SHARE = 0.25
MAIN_FLOOR_KBPS = 1200
SECOND_MIN_KBPS = 100


def _scaled(kbps: int, px: int) -> int:
    pct = max(35, min(160, px * 100 // REF_PX))
    return max(64, kbps * pct // 100)


def stream_params(key: str, src_w: int, src_h: int, src_fps: int, can_scale: bool = True) -> dict:
    """{w, h, fps, kbps} camera 2 sends for a preset key at full link (the camera's uh_usb_stream_params, level 3)."""
    src_fps = int(src_fps or 0)
    if not src_fps or src_fps > 30:
        src_fps = SRC_FPS_DEFAULT
    big = bool(can_scale) and int(src_w) >= 640
    w, h = int(src_w) & ~15, int(src_h) & ~1
    half = ((int(src_w) // 2) & ~15, (int(src_h) // 2) & ~1)
    if key in STEPS:
        kbps = STEPS[key]
        if kbps < HALF_BELOW_KBPS and big:
            w, h = half
        fps = min(src_fps, FEW_FPS) if kbps < FEW_FPS_BELOW_KBPS else src_fps
        return {"w": w, "h": h, "fps": fps, "kbps": kbps}
    return {"w": w, "h": h, "fps": src_fps, "kbps": _scaled(AUTO_REF_KBPS, w * h)}


def key_of(preset: str) -> str:
    """The preset name → the row's key: "auto" → "1", "auto2" → "2", "k1024" → "7"; an older step or the older four →
    their nearest step."""
    if preset in ("", "auto", None):
        return AUTO_KEY
    if preset == "auto2":
        return AUTO2_KEY
    if isinstance(preset, str) and preset.startswith("k") and preset[1:].isdigit() and int(preset[1:]) > 0:
        kbps = int(preset[1:])
    else:
        kbps = {"min": 150, "bal": 400, "max": 1000}.get(preset)
    if not kbps:
        return AUTO_KEY
    return min(STEPS, key=lambda k: abs(math.log(STEPS[k] / kbps)))


def preset_of(key: str) -> str:
    """The row's key → the preset name (camera_pip turns it into what the camera's firmware takes)."""
    return f"k{STEPS[key]}" if key in STEPS else ("auto2" if key == AUTO2_KEY else "auto")


def split_auto(link_kbps: int, second_top_kbps: int, main_auto: bool = True, main_kbps: int = 0) -> dict:
    """How the link is shared (decision A, camera 2 gives way first): {main, second, paused}. Both «Авто»: camera 2
    gets at most SECOND_SHARE of the link and only what leaves the main video MAIN_FLOOR_KBPS; the main camera on a
    fixed preset: camera 2 gets what that leaves."""
    link = max(0, int(link_kbps or 0))
    top = max(0, int(second_top_kbps or 0))
    if main_auto:
        second = min(top, int(link * SECOND_SHARE), max(0, link - MAIN_FLOOR_KBPS))
    else:
        second = min(top, max(0, link - int(main_kbps or 0)))
    if second < SECOND_MIN_KBPS:
        return {"main": link if main_auto else int(main_kbps or 0), "second": 0, "paused": True}
    return {"main": (link - second) if main_auto else int(main_kbps or 0), "second": second, "paused": False}


def size_text(w: int, h: int) -> str:
    return f"{int(w)}×{int(h)}" if w and h else ""


class SecondPresets(QObject):
    """«secondPresets»: camera 2's row on the flight bar — its presets, its «Авто», the link's share."""

    changed = Signal()

    def __init__(self, pip, main_presets):
        super().__init__()
        self._pip = pip  # camera_pip.CameraPip: the USB device, its preset, the firmware's ladder
        self._main = main_presets  # video_presets.VideoPresetsRuntime: the main camera's choice and the link
        if hasattr(pip, "auto_limits"):
            pip.auto_limits = self._limits
        for source in (pip, main_presets):
            signal = getattr(source, "changed", None)
            if signal is not None:
                signal.connect(self.changed)

    # --- what the camera says -------------------------------------------------------------------------------
    def _state(self) -> dict:
        return dict(getattr(self._pip, "_state", None) or {})

    def _source(self) -> tuple[int, int, int, bool]:
        usb = self._state().get("usb") or {}
        raw = bool(getattr(self._pip, "rawOnly", False))
        return int(usb.get("width") or 0), int(usb.get("height") or 0), int(usb.get("fps") or 0), not raw

    def _key(self) -> str:
        return key_of(str(getattr(self._pip, "wantedPreset", "") or getattr(self._pip, "preset", "") or "auto"))

    def _limits(self, mode: int) -> dict:
        """Camera 2's «Авто 1» / «Авто 2» bitrates (kept by the station with the main camera's presets)."""
        get = getattr(self._main, "second_kbps", None)
        return get(mode) if callable(get) else dict(vp.AUTO_KBPS_DEFAULTS[mode])

    def _mode(self) -> int:
        return vp.mode_of_key(self._key())

    def _link_kbps(self) -> int:
        return int(getattr(self._main, "linkCeilingKbps", 0) or 0)

    def _main_fixed_kbps(self):
        """The main camera's bitrate when it is on a fixed preset, None on «Авто»."""
        if bool(getattr(self._main, "auto", False)):
            return None
        return int(getattr(self._main, "bitrateKbps", 0) or 0) or None

    # --- QML ---------------------------------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def available(self):
        """Camera 2 can be set from here: its firmware takes a preset."""
        return bool(getattr(self._pip, "hasPreset", False))

    @Property(bool, notify=changed)
    def ladder(self):
        return bool(getattr(self._pip, "ladder", False))

    @Property(bool, notify=changed)
    def limitsTaken(self):
        """The camera's firmware takes «Авто»'s limits for camera 2 (else it keeps its own tuning)."""
        return bool(getattr(self._pip, "autoLimits", False))

    @Property(bool, notify=changed)
    def auto(self):
        return self._key() in AUTO_KEYS

    @Property(str, notify=changed)
    def shortLabel(self):
        """Its row's preset word: «Авто» or the step's name."""
        if not self.available:
            return ""
        key = self._key()
        return vp.auto_name(vp.mode_of_key(key)) if key in AUTO_KEYS else NAMES[key]

    @Property("QVariantList", notify=changed)
    def autoRows(self):
        """Its menu's «Авто 1» and «Авто 2» rows: {key, title, details, chosen}; the chosen one says its share."""
        mode, out = self._mode(), []
        for m, key in ((1, AUTO_KEY), (2, AUTO2_KEY)):
            limits = self._limits(m)
            details = vp.range_text(limits) if self.limitsTaken else "межі задає прошивка камери"
            if m == mode:
                details += " · " + self.autoShare["text"]
            out.append({"key": key, "title": vp.auto_name(m), "details": details, "chosen": m == mode})
        return out

    @Property("QVariantList", notify=changed)
    def presets(self):
        """The ladder's steps for its menu: {key, name, size, fps, bitrateKbps, active, unavailable}."""
        w, h, fps, scale = self._source()
        key, ladder = self._key(), self.ladder
        out = []
        for k in KEYS:
            p = stream_params(k, w, h, fps, scale)
            out.append(
                {
                    "key": k,
                    "name": NAMES[k],
                    "size": f"{p['w']}x{p['h']}" if p["w"] and p["h"] else "",
                    "fps": p["fps"],
                    "bitrateKbps": p["kbps"],
                    "active": k == key,
                    "heavy": False,
                    "givenFps": 0,
                    # a firmware without the ladder holds its nearest preset: said, still chosen
                    "unavailable": "",
                    "nearest": "" if ladder else "прошивка камери тримає найближчий із своїх пресетів",
                }
            )
        return out

    @Property("QVariantMap", notify=changed)
    def autoShare(self):
        """{kbps, paused, text}: what «Авто» of camera 2 gets of the link now (decision A)."""
        w, h, fps, scale = self._source()
        top = stream_params(AUTO_KEY, w, h, fps, scale)["kbps"]
        if self.limitsTaken:
            top = self._limits(self._mode() or 1)["maxKbps"]
        link = self._link_kbps()
        if not link:
            return {
                "kbps": top,
                "paused": False,
                "text": f"до {vp.mbps(top)} Мбіт/с · канал ділить з Кам 1, поступається першою",
            }
        main = self._main_fixed_kbps()
        share = split_auto(link, top, main_auto=main is None, main_kbps=main or 0)
        if share["paused"]:
            return {"kbps": 0, "paused": True, "text": "пауза — каналу замало, Кам 1 має перевагу"}
        return {
            "kbps": share["second"],
            "paused": False,
            "text": f"≈{vp.mbps(share['second'])} з ~{vp.mbps(link)} Мбіт/с · поступається Кам 1 першою",
        }

    @Property("QVariantMap", notify=changed)
    def now(self):
        """What the camera sends now: {size, fps, bitrateKbps}, {} when it sends nothing."""
        stream = self._state().get("stream") or {}
        if not stream.get("on"):
            return {}
        return {
            "size": f"{stream.get('w')}x{stream.get('h')}" if stream.get("w") and stream.get("h") else "",
            "fps": int(stream.get("fpsSet") or 0),
            "bitrateKbps": int(stream.get("kbps") or 0),
            "paused": bool(stream.get("paused")),
        }

    @Slot(str, result=str)
    def choiceOf(self, camera):
        """A camera's row key, connected or not (never chosen = «Авто»)."""
        saved = str(self._pip.saved(camera).get("preset") or "")
        if camera and camera == getattr(self._pip, "_camera", ""):
            return self._key()
        return key_of(saved)

    @Slot(int, str, int, result=bool)
    def setAutoKbps(self, mode, key, value):
        """«Відеопотоки»: one bitrate limit of camera 2's «Авто 1» / «Авто 2»; the camera on that «Авто» takes it now."""
        setter = getattr(self._main, "setAutoKbps", None)
        if not callable(setter) or not setter(2, int(mode), key, int(value)):
            return False
        if self.available and self._mode() == mode:
            self._pip.setPreset(preset_of(self._key()))
        self.changed.emit()
        return True

    @Slot(str, str, result=bool)
    def chooseCamera(self, camera, key):
        """«Налаштування станції» → «Відеопотоки»: kept for the camera, sent when it is heard."""
        if not camera or (key not in AUTO_KEYS and key not in STEPS):
            return False
        self._pip.choosePreset(camera, preset_of(key))
        return True

    @Slot(str, result=bool)
    def choose(self, key):
        """Its row's menu: «1» / «2» = «Авто 1» / «Авто 2», «3»…«0» the ladder's steps."""
        if not self.available or (key not in AUTO_KEYS and key not in STEPS):
            return False
        self._pip.setPreset(preset_of(key))
        return True
