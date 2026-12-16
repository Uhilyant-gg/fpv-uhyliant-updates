"""Camera 2's own presets (owner 2026-12-16): camera 2 = the USB device's own stream on the video's port + 1.

Owner decisions (the plan for the flight screen's stream rows):

1. Each camera has its own preset, chosen from its own row; camera 2's choice never touches the main camera's.
2. The same ladder as the main camera (video_presets.LADDER_KBPS): «Авто · 0,1 · 0,3 · 0,6 · 1,2 · 2,5 · 4 · 6 Мбіт/с»
   on the keys 1 and 2…8. Each step shows the frames and the picture THIS device gives (a 256×192 thermal core at 9
   frames, a 720×576 grabber at 25): ``stream_params`` mirrors the camera's own uh_usb_stream_params (Uhiles fw#65,
   uh_usbdev.c) so the menu says what the camera will send.
3. Camera 2's «Авто» has its own tuning: its device's frames stay (smooth before sharp, it is often a thermal camera);
   on a weak link first less bitrate, then a smaller picture, then a pause.
4. Both on «Авто»: the link is shared and camera 2 gives way first (owner decision A, the camera's agent does it:
   uhagent.c th_level); ``split_auto`` is the same rule on the station's figures, for what the menu says.
5. Fixed presets together over what the link carries: «Разом 7 Мбіт/с — канал не витримає» (``overload``).

A firmware without the ladder (Uhiles ≤ 2.1.31: no "ladder" in its answer) gets the nearest of its own four
(camera_pip.older_preset); the menu says so.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot

import video_presets as vp

AUTO_KEY = vp.AUTO_KEY
KEYS = vp.KEYS[: len(vp.LADDER_KBPS)]  # "2"…"8"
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
# What the link carries when the station has not measured it yet: Starlink on the drone, ~6 Mbit/s at most.
LINK_TOP_KBPS = 6144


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
    """The camera's preset name → the row's key: "auto" → "1", "k1200" → "5"; the older four → their nearest step."""
    if preset in ("", "auto", None):
        return AUTO_KEY
    if isinstance(preset, str) and preset.startswith("k") and preset[1:].isdigit():
        return next((k for k, v in STEPS.items() if v == int(preset[1:])), AUTO_KEY)
    old = {"min": 150, "bal": 400, "max": 1000}.get(preset)
    if old is None:
        return AUTO_KEY
    return min(STEPS, key=lambda k: abs(STEPS[k] - old))


def preset_of(key: str) -> str:
    """The row's key → the camera's preset name."""
    return f"k{STEPS[key]}" if key in STEPS else "auto"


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


def overload(main_kbps: int | None, second_kbps: int | None, link_kbps: int) -> str:
    """«Разом 7 Мбіт/с — канал не витримає» when the fixed presets together are over what the link carries; ""
    otherwise. None = that camera is on «Авто» (it fits itself into what is left)."""
    fixed = [int(k) for k in (main_kbps, second_kbps) if k]
    if not fixed:
        return ""
    total = sum(fixed)
    link = int(link_kbps or 0) or LINK_TOP_KBPS
    if total <= link:
        return ""
    both = len(fixed) == 2
    head = f"Разом {vp.mbps(total)} Мбіт/с" if both else f"{vp.mbps(total)} Мбіт/с"
    return f"{head} — канал не витримає (тягне ~{vp.mbps(link)} Мбіт/с)"


def size_text(w: int, h: int) -> str:
    return f"{int(w)}×{int(h)}" if w and h else ""


class SecondPresets(QObject):
    """«secondPresets»: camera 2's row on the flight bar — its presets, its «Авто», the link's share."""

    changed = Signal()

    def __init__(self, pip, main_presets):
        super().__init__()
        self._pip = pip  # camera_pip.CameraPip: the USB device, its preset, the firmware's ladder
        self._main = main_presets  # video_presets.VideoPresetsRuntime: the main camera's choice and the link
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
    def auto(self):
        return self._key() == AUTO_KEY

    @Property(str, notify=changed)
    def shortLabel(self):
        """Its row's preset word: «Авто» or the step's name."""
        if not self.available:
            return ""
        key = self._key()
        return "Авто" if key == AUTO_KEY else NAMES[key]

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

    @Property(str, notify=changed)
    def overloadText(self):
        """«Разом 7 Мбіт/с — канал не витримає», "" when the fixed presets fit."""
        if not self.available:
            return ""
        key = self._key()
        second = STEPS.get(key) if key != AUTO_KEY else None
        main = self._main_fixed_kbps()
        if second is None or main is None:
            return ""  # one of them on «Авто» fits itself into what is left
        return overload(main, second, self._link_kbps())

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
        """Its row's menu: «1» = «Авто», «2»…«8» the ladder's steps."""
        if not self.available or (key != AUTO_KEY and key not in STEPS):
            return False
        self._pip.setPreset(preset_of(key))
        return True
