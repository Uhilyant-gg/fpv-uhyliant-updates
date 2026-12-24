"""Camera 2's own presets (owner 2026-12-16): camera 2 = the USB device's own stream on the video's port + 1.

Owner decisions (the plan for the flight screen's stream rows):

1. Each camera has its own preset, chosen from its own row; camera 2's choice never touches the main camera's.
2. ONE set of presets for the whole station (owner 2026-12-17: «пресети відео не прив'язані до дронів чи до камер»):
   «Авто 1 · Авто 2 · 0,1 · 0,2 · 0,3 · 0,6 · 1 · 1,9 · 3,4 · 6 Мбіт/с» on the keys 1, 2 and 3…0, edited in
   «Відеопотоки» (video_presets: the steps' bitrates, «Авто 1» / «Авто 2»'s limits). Each step shows the frames and the
   picture THIS device gives (a 256×192 thermal core at 9 frames, a 720×576 grabber at 25): ``stream_params`` mirrors
   the camera's own uh_usb_stream_params (Uhiles uh_usbdev.c) so the menu says what the camera will send.
3. «Авто 1» / «Авто 2» go to the camera with their limits (amin / amax, a firmware that takes them); its device's
   frames stay (smooth before sharp, it is often a thermal camera); on a weak link first less bitrate, then a smaller
   picture, then 5 frames/s (firmware up to 2.1.50: a pause). A change of the station's set reaches camera 2 at once.
4. Both on «Авто»: the link is shared and camera 2 gives way first (owner decision A, the camera's agent does it:
   uhagent.c th_level); ``split_auto`` is the same rule on the station's figures, for what the menu says.

A firmware with an older ladder or without one gets the nearest of its own steps (camera_pip.wire); a firmware
without «Авто»'s limits keeps its own tuning; the menu says so.
"""

from __future__ import annotations

import math

from PySide6.QtCore import Property, QObject, Signal, Slot

import video_presets as vp
from camera_pip import never_paused

AUTO_KEY = vp.AUTO_KEY
AUTO2_KEY = vp.AUTO2_KEY
AUTO_KEYS = vp.AUTO_KEYS
KEYS = vp.KEYS  # "3"…"0"
STEPS = dict(zip(KEYS, vp.LADDER_KBPS))  # the station's defaults; the edited ones come from video_presets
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


# Owner 2026-12-17: a firmware without the station's set says so, honestly, with what to do.
UPDATE_TO = "оновіть камеру до 2.1.34"
OLD_FIRMWARE_LIMITS = f"межі задає прошивка камери — {UPDATE_TO}"
OLD_FIRMWARE_STEP = f"прошивка камери тримає найближчий свій крок — {UPDATE_TO}"
OLD_FIRMWARE_NOTE = (
    "Камера 2 на старій прошивці: замість кроків станції бере найближчий свій, межі «Авто» — свої. "
    "Оновіть камеру до 2.1.34."
)


def _scaled(kbps: int, px: int) -> int:
    pct = max(35, min(160, px * 100 // REF_PX))
    return max(64, kbps * pct // 100)


def stream_params(key: str, src_w: int, src_h: int, src_fps: int, can_scale: bool = True, steps=None) -> dict:
    """{w, h, fps, kbps} camera 2 sends for a preset key at full link (the camera's uh_usb_stream_params, level 3)."""
    steps = steps or STEPS
    src_fps = int(src_fps or 0)
    if not src_fps or src_fps > 30:
        src_fps = SRC_FPS_DEFAULT
    big = bool(can_scale) and int(src_w) >= 640
    w, h = int(src_w) & ~15, int(src_h) & ~1
    half = ((int(src_w) // 2) & ~15, (int(src_h) // 2) & ~1)
    if key in steps:
        kbps = steps[key]
        if kbps < HALF_BELOW_KBPS and big:
            w, h = half
        fps = min(src_fps, FEW_FPS) if kbps < FEW_FPS_BELOW_KBPS else src_fps
        return {"w": w, "h": h, "fps": fps, "kbps": kbps}
    return {"w": w, "h": h, "fps": src_fps, "kbps": _scaled(AUTO_REF_KBPS, w * h)}


def key_of(preset: str, steps=None) -> str:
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
    steps = steps or STEPS
    if not kbps:
        return AUTO_KEY
    return min(steps, key=lambda k: abs(math.log(steps[k] / kbps)))


def preset_of(key: str, steps=None) -> str:
    """The row's key → the preset name (camera_pip turns it into what the camera's firmware takes)."""
    steps = steps or STEPS
    return f"k{steps[key]}" if key in steps else ("auto2" if key == AUTO2_KEY else "auto")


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
        self._sent = None  # what camera 2 was last given from the station's set (its preset name and limits)
        if hasattr(pip, "auto_limits"):
            pip.auto_limits = self._limits
        if hasattr(pip, "station_preset"):
            pip.station_preset = self._station_preset
        for source in (pip, main_presets):
            signal = getattr(source, "changed", None)
            if signal is not None:
                signal.connect(self.changed)
        signal = getattr(main_presets, "changed", None)
        if signal is not None:
            signal.connect(self._follow)

    # --- what the camera says -------------------------------------------------------------------------------
    def _state(self) -> dict:
        return dict(getattr(self._pip, "_state", None) or {})

    def _source(self) -> tuple[int, int, int, bool]:
        usb = self._state().get("usb") or {}
        raw = bool(getattr(self._pip, "rawOnly", False))
        w, h = int(usb.get("width") or 0), int(usb.get("height") or 0)
        if (self._state().get("mjpg") or {}).get("half"):  # too big an MJPG: the camera always decodes half of it
            w, h, raw = w // 2, h // 2, True
        return w, h, int(usb.get("fps") or 0), not raw

    def _steps(self) -> dict:
        """The station's steps (keys 3…0 → kbit/s), as edited in «Відеопотоки»; an empty slot keeps the default."""
        edited = list(getattr(self._main, "stepsKbps", None) or [])
        return {k: (edited[i] if i < len(edited) and edited[i] else STEPS[k]) for i, k in enumerate(KEYS)}

    def _key(self) -> str:
        kept = str(getattr(self._pip, "stationKey", "") or "")
        if kept in AUTO_KEYS or kept in STEPS:
            return kept  # the station's key: its step's bitrate is the set's, whatever was sent before
        wanted = str(getattr(self._pip, "wantedPreset", "") or getattr(self._pip, "preset", "") or "auto")
        return key_of(wanted, self._steps())

    def _station_preset(self, key: str, preset: str) -> str:
        """Camera 2 heard again: its kept key by the station's set now (an older choice without a key stays)."""
        return preset_of(key, self._steps()) if key in AUTO_KEYS or key in STEPS else preset

    def _limits(self, mode: int) -> dict:
        """«Авто 1» / «Авто 2»'s bitrates: the station's, the same for every camera."""
        get = getattr(self._main, "auto_kbps", None)
        return get(mode) if callable(get) else dict(vp.AUTO_KBPS_DEFAULTS[mode])

    def _follow(self):
        """The station's set changed (a step's bitrate, an «Авто»'s limits): camera 2 on that step or «Авто» takes it."""
        if not self.available:
            return
        key = self._key()
        mode = vp.mode_of_key(key)
        sent = (preset_of(key, self._steps()), tuple(sorted(self._limits(mode).items())) if mode else ())
        if self._sent is not None and sent != self._sent:
            self._pip.setPreset(sent[0])
        self._sent = sent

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

    @Property(str, notify=changed)
    def oldFirmwareNote(self):
        """«Відеопотоки»: camera 2's firmware cannot take the station's set (Uhiles ≤ 2.1.33) — said, with what to do."""
        return OLD_FIRMWARE_NOTE if self.available and not (self.ladder and self.limitsTaken) else ""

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
        return vp.auto_name(vp.mode_of_key(key)) if key in AUTO_KEYS else vp.step_name(self._steps()[key])

    @Property("QVariantList", notify=changed)
    def autoRows(self):
        """Its menu's «Авто 1» and «Авто 2» rows: {key, title, details, chosen}; the chosen one says its share."""
        mode, out = self._mode(), []
        for m, key in ((1, AUTO_KEY), (2, AUTO2_KEY)):
            limits = self._limits(m)
            details = vp.range_text(limits) if self.limitsTaken else OLD_FIRMWARE_LIMITS
            if m == mode:
                details += " · " + self.autoShare["text"]
            out.append({"key": key, "title": vp.auto_name(m), "details": details, "chosen": m == mode})
        return out

    @Property("QVariantList", notify=changed)
    def presets(self):
        """The ladder's steps for its menu: {key, name, size, fps, bitrateKbps, active, unavailable}."""
        w, h, fps, scale = self._source()
        key, ladder, steps = self._key(), self.ladder, self._steps()
        out = []
        for k in KEYS:
            p = stream_params(k, w, h, fps, scale, steps)
            out.append(
                {
                    "key": k,
                    "name": vp.step_name(steps[k]),
                    "size": f"{p['w']}x{p['h']}" if p["w"] and p["h"] else "",
                    "fps": p["fps"],
                    "bitrateKbps": p["kbps"],
                    "active": k == key,
                    "heavy": False,
                    "givenFps": 0,
                    # a firmware without the ladder holds its nearest preset: said, still chosen
                    "unavailable": "",
                    "nearest": "" if ladder else OLD_FIRMWARE_STEP,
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
        if share["paused"] and never_paused(self._state()):
            return {"kbps": 0, "paused": False, "text": "мінімум, 5 к/с — каналу замало, Кам 1 має перевагу"}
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

    @Slot(str, result=bool)
    def choose(self, key):
        """Its row's menu: «1» / «2» = «Авто 1» / «Авто 2», «3»…«0» the ladder's steps."""
        if not self.available or (key not in AUTO_KEYS and key not in STEPS):
            return False
        keep = getattr(self._pip, "keep_key", None)
        if callable(keep):
            keep(key)
        self._pip.setPreset(preset_of(key, self._steps()))
        self._sent = None
        return True
