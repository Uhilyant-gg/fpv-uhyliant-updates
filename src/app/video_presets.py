"""Video presets of the station. Key 1 is "Auto"; nine slots on the keys 2…0 go from the
weakest link (2) up.

The presets and the limits of «Авто» are the station's, one list for every camera (owner, 2026-12-05, option
«А», as the OSD presets): a camera keeps only what it uses now — the last preset chosen, its bitrate and «Авто»
on/off; when the camera connects the station sends that preset to it again.

A preset goes into the camera without a pause in the picture (owner, 2026-12-02): the camera's agent passes it to
Waybeam's API on the camera (camera_agent.encoder_apply: only what differs from what the camera holds, applied by
the running encoder, then a full frame is asked for); the camera's answer confirms it. In flight the picture size
stays (1280×720 by default; a change of size rebuilds the encoder, a short pause, so such presets are marked and
«Авто» never picks them): presets differ in bitrate and frames, which the encoder changes on the fly. Uhiles has
one stream (owner, 2026-12-08: the station works only with Uhiles). Only fixed, validated values ever go out.

«Захист від втрат» (owner, 2026-12-05): every preset says whether the camera adds spare packets to the video
(video_fec: «Авто», «Увімкнено», «Вимкнено»; the «Авто» mode has its own, kept with its limits). The spares take part of the
bitrate the pilot chose, never more: while they go, the encoder gets the bitrate minus their share (setReserve),
and everything shown here (presets, «ЗАРАЗ», the flight bar) stays the pilot's figure.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import video_fec
from json_store import read_json_dict, write_json_atomic

AUTO_KEY = "1"
KEYS = ("2", "3", "4", "5", "6", "7", "8", "9", "0")
SIZES = ("640x360", "960x540", "1280x720", "1920x1080")
FPS = (30, 60, 90, 120)
FLIGHT_SIZE = "1280x720"  # the picture the station's presets keep in flight (owner, 2026-12-02)
MAX_FPS_BY_SIZE = {"1920x1080": 60}  # the IMX335 sensor: 1080p up to 60, 720p up to 120 frames
GOPS = (0.5, 1, 2)
MIN_KBPS, MAX_KBPS = 256, 20000
BITRATE_STEPS = (512, 768, 1024, 1536, 2048, 2560, 3072, 4096, 6144)

# The automatic ladder: nine bitrates for the keys 2…0, all at 1280×720 (owner, 2026-12-02: the
# picture size does not change in flight, so switching presets never pauses the video); 30 fps below
# 4 Mbit/s, 60 from 4 Mbit/s, a full frame every second (owner chose «А», 2026-12-06, from the quality bench
# tools/video_bench: below 4 Mbit/s 30 fps gives each frame more bits and wins in motion, a 0.5 s interval
# loses detail, 2 s gains nothing — a loss heals at once anyway, the station asks for a full frame then);
# the pilot may set 1920×1080 in a preset by hand.
# Starlink on the drone carries at most ~6 Mbit/s and works reliably up to ~2.5 Mbit/s
# (owner's measurements), so the ladder is dense below 2.5 and stops at 6.
LADDER_KBPS = (512, 768, 1024, 1536, 2048, 2560, 3072, 4096, 6144)
# Below this bitrate 30 frames a second look better than 60 (the bench), in the presets and in «Авто».
FPS_HIGH_FROM_KBPS = 4096
LOW_LINK_FPS = 30
LADDER_NAMES = (
    "Мінімум",
    "Дуже слабкий канал",
    "Ощадливий",
    "Нижче середнього",
    "Середній",
    "Добрий канал",
    "Високий",
    "Дуже високий",
    "Максимум",
)


# «Авто» is a mode of its own, not a choice among the presets (owner, 2026-12-03): the station moves the
# bitrate, the frames and the full-frame interval of each stream by itself, within the pilot's limits, to
# keep the ping to the drone under the target. The picture size never changes in it (no pause). One set of
# limits for all the camera's streams.
AUTO_LIMIT_DEFAULTS = {
    "maxKbps": 6144,
    "minKbps": 512,
    "maxFps": 60,
    # Owner, 2026-12-05: «за потреби можна пожертвувати фпс аж до 10» — the worst links may go down to 10.
    "minFps": 10,
    "maxDelayMs": 150,
    "reaction": "normal",
    # «Захист від втрат» in the «Авто» mode (owner, «Тести 2.0.51»): the same choice as in every preset.
    "fec": "auto",
}
AUTO_KBPS_RANGE = (100, 12288)  # owner, 2026-12-03: the lowest bitrate may be 100 kbit/s
AUTO_FPS_RANGE = (5, 120)
AUTO_DELAY_RANGE = (30, 1000)
# Where the limits of «Авто» and the station's presets are kept in the presets file: not camera ids.
STATION_LIMITS = "_autoLimits"
STATION_SLOTS = "_slots"
STATION_KEYS = (STATION_LIMITS, STATION_SLOTS)
REACTIONS = ("slow", "normal", "fast")


def validate_limit(key, value):
    if key in ("maxKbps", "minKbps") and AUTO_KBPS_RANGE[0] <= int(value) <= AUTO_KBPS_RANGE[1]:
        return int(value)
    if key in ("maxFps", "minFps") and AUTO_FPS_RANGE[0] <= int(value) <= AUTO_FPS_RANGE[1]:
        return int(value)
    if key == "maxDelayMs" and AUTO_DELAY_RANGE[0] <= int(value) <= AUTO_DELAY_RANGE[1]:
        return int(value)
    if key == "reaction" and value in REACTIONS:
        return value
    if key == "fec" and value in video_fec.MODES:
        return value
    raise ValueError("limit")


def build_ladder() -> dict:
    """The camera's presets built by the station: no manual filling needed."""
    ladder = {}
    for key, kbps, name in zip(KEYS, LADDER_KBPS, LADDER_NAMES):
        ladder[key] = {
            "name": name,
            "size": FLIGHT_SIZE,
            "fps": LOW_LINK_FPS if kbps < FPS_HIGH_FROM_KBPS else 60,
            "bitrateKbps": kbps,
            "gopS": 1,
            "fec": "auto",
            "auto": True,
        }
    return ladder


DEFAULTS = build_ladder()

MESSAGES = {
    "applied": "Пресет {key} «{name}» застосовано в камері",
    "bitrate": "Бітрейт {mbps} Мбіт/с застосовано в камері",
    "busy": "Камера ще застосовує попередню зміну",
    "no-camera": "Камеру не вибрано",
    "unreachable": "Камера недоступна для керування: потрібне підключення через локальну мережу або WireGuard",
    "failed": "Камера не прийняла зміну. Спробуйте ще раз",
    "empty": "Цей слот порожній. Задайте пресет у налаштуваннях пресетів відео.",
    "invalid": "Перевірте значення пресета",
    "too-fast": "1920×1080 — щонайбільше 60 к/с (так уміє сенсор камери)",
}


def validate(preset) -> dict:
    """A clean preset, or ValueError. Names are free text; numbers only from the allowed sets."""
    if not isinstance(preset, dict):
        raise ValueError("preset")
    name = str(preset.get("name", "")).strip()[:30]
    size = preset.get("size")
    fps = int(preset.get("fps", 0))
    kbps = int(preset.get("bitrateKbps", 0))
    gop = float(preset.get("gopS", 0))
    if (
        not name
        or size not in SIZES
        or fps not in FPS
        or not MIN_KBPS <= kbps <= MAX_KBPS
        or gop not in GOPS
        or fps > MAX_FPS_BY_SIZE.get(size, fps)
    ):
        raise ValueError("preset")
    clean = {"name": name, "size": size, "fps": fps, "bitrateKbps": kbps, "gopS": int(gop) if gop == int(gop) else gop}
    clean["fec"] = preset.get("fec") if preset.get("fec") in video_fec.MODES else "auto"
    if preset.get("auto"):
        clean["auto"] = True
    return clean


def _brief(preset: dict) -> dict:
    """A preset in short, for the presets menu on the flight bar."""
    return {k: preset[k] for k in ("name", "size", "fps", "bitrateKbps") if k in preset}


def channel_of(channel) -> int:
    """0 the camera's stream (Uhiles has one), -1 anything else (no presets)."""
    try:
        return 0 if int(channel) == 0 else -1
    except (TypeError, ValueError):
        return -1


def valid_kbps(kbps) -> int:
    if not MIN_KBPS <= int(kbps) <= MAX_KBPS:
        raise ValueError("bitrate")
    return int(kbps)


API_FIELDS = (("size", "size"), ("fps", "fps"), ("bitrateKbps", "bitrate"), ("gopS", "gopSize"))


RESERVE_MAX = 0.35  # the spares never take more of the bitrate than this
RESERVE_STEP = 0.03  # a smaller change of their share is not worth a request to the camera


def scaled_kbps(kbps, reserve) -> int:
    """The encoder's bitrate when the spares take ``reserve`` of the pilot's bitrate."""
    return max(MIN_KBPS, int(round(int(kbps) * (1.0 - float(reserve)))))


def scaled_changes(changes: dict, reserve: float) -> tuple[dict, bool]:
    """The main stream's bitrate in an API request made room for the spares; (changes, bitrate was in them)."""
    section = changes.get("video0")
    if not reserve or not isinstance(section, dict) or "bitrate" not in section:
        return changes, isinstance(section, dict) and "bitrate" in section
    return {**changes, "video0": {**section, "bitrate": scaled_kbps(section["bitrate"], reserve)}}, True


def api_changes(preset: dict, now=None) -> dict:
    """A preset for the camera's encoder (camera_agent.waybeam_paths): only what differs from what the camera
    holds (so an unchanged size never rebuilds the encoder). Never empty."""
    now = now or {}
    out = {}
    for key, field in API_FIELDS:
        value = preset.get(key)
        if value is None:
            continue
        held = now.get(key)
        same = held is not None and (held == value if key == "size" else float(held) == float(value))
        if not same:
            out[field] = value
    if not out:
        out["bitrate"] = int(preset.get("bitrateKbps") or now.get("bitrateKbps") or 0) or 2048
    return {"video0": out}


class VideoPresetStore:
    def __init__(self, path: Path):
        self._path = Path(path)

    def load(self) -> dict:
        return read_json_dict(self._path)

    def save(self, data: dict):
        write_json_atomic(self._path, data, ensure_ascii=False, indent=1)


class VideoPresetsRuntime(QObject):
    changed = Signal()
    _done = Signal(str, object, object)  # device id, what was applied, result

    def __init__(self, store, devices, connections, api, run_async=True, clock=None):
        super().__init__()
        # The camera's encoder through its agent, (host, changes) -> {"state": ...} (camera_agent.encoder_apply).
        self._api = api
        self._clock = clock or time.monotonic
        # «Авто» of each camera: camera id -> AutoRegulator. Kept apart so another camera never starts from this
        # one's state (a drastic drop it never needed).
        self._autos = {}
        self._auto_reason = ""  # the last «Авто» switch and why, for the flight log
        self._store = store
        self._devices = devices
        self._connections = connections
        self._run_async = run_async
        self._data = store.load()
        self._reapplied = set()  # cameras whose last preset was sent again since the station started
        self._busy = False
        self._message = ""
        self._ok = True
        # What the camera holds, as it confirmed it: device id -> {video, at}.
        self._now = {}
        self._reserve = 0.0  # the spares' share of the bitrate wanted now (video_fec)
        self._reserve_sent = {}  # device id -> the share the camera's encoder was last given
        self._done.connect(self._finish)
        if hasattr(devices, "changed"):
            devices.changed.connect(self.changed)
            devices.changed.connect(self._reapply)
        if hasattr(connections, "changed"):
            connections.changed.connect(self._reapply)

    def forget(self, device_id):
        """A camera deleted from the archive: its last choices go (the presets are the station's). Records of a
        camera's second stream (official firmware, before 2026-12-08) go with it."""
        gone = [k for k in self._data if k == device_id or k.startswith(f"{device_id}#")]
        for key in gone:
            self._data.pop(key, None)
            self._reapplied.discard(key)
        if gone:
            self._store.save(self._data)

    # --- the station's presets ---------------------------------------------------
    def _slots_map(self) -> dict:
        """The station's presets (key -> preset). Its own ladder follows the present one (1280×720 since 2.0.38);
        the pilot's presets stay as they are."""
        slots = self._data.get(STATION_SLOTS)
        if not isinstance(slots, dict):
            slots = self._data[STATION_SLOTS] = {k: dict(v) for k, v in DEFAULTS.items()}
        for key, preset in list(slots.items()):
            if isinstance(preset, dict) and preset.get("auto") and key in DEFAULTS:
                slots[key] = dict(DEFAULTS[key])
        return slots

    def _reapply(self):
        """A camera connected: it gets its last preset again, once per station run (another station or a reflash
        may have changed the camera, the preset itself may have been edited meanwhile). Only what differs from
        what the camera holds is sent; «Авто» starts by itself with the first second."""
        if self._busy:
            return
        camera = self._device_id()
        if not camera or camera in self._reapplied or not self._connections.control_host(camera):
            return
        self._reapplied.add(camera)
        record = self._data.get(camera)
        key = record.get("active") if isinstance(record, dict) and not record.get("auto") else ""
        if key and self._preset(key) is not None:
            self.apply(key, quiet=True)

    # --- state -----------------------------------------------------------------
    def _device_id(self):
        return getattr(self._devices, "activeId", "") or ""

    def _reg(self):
        """«Авто» of the active camera."""
        key = self._device_id()
        reg = self._autos.get(key)
        if reg is None:
            reg = self._autos[key] = AutoRegulator()
        return reg

    def _camera(self, device_id=None):
        """The camera's state: its last preset, «Авто» on/off and bitrate (the presets are the station's)."""
        device_id = device_id or self._device_id()
        camera = self._data.get(device_id)
        if not isinstance(camera, dict):
            camera = {"active": "", "bitrateKbps": 0}
        return camera

    def _preset(self, key):
        """A shared preset as it is set up (None when the slot is empty)."""
        preset = self._slots_map().get(key)
        try:
            return validate(preset) if preset else None
        except (ValueError, TypeError):
            return None

    @Property("QVariantList", notify=changed)
    def slots(self):
        rows = []
        for key in KEYS:
            preset = self._preset(key)
            rows.append({"key": key, "empty": preset is None, **(preset or {})})
        return rows

    @Property(str, notify=changed)
    def activeKey(self):
        return self._camera().get("active", "") if self._device_id() else ""

    @Property(int, notify=changed)
    def bitrateKbps(self):
        return int(self._camera().get("bitrateKbps") or 0) if self._device_id() else 0

    @Property(str, notify=changed)
    def label(self):
        """For the flight bar: "3 · Баланс · 4 Мбіт/с", * after a change by hand."""
        if self.auto and self._reg().kbps:
            return "Авто · " + self._reg().brief()
        key = self.activeKey
        preset = self._preset(key) if key else None
        if preset is None:
            return "Авто · як у камері" if self.auto else "Як у камері"
        kbps = self.bitrateKbps or preset["bitrateKbps"]
        mark = "*" if kbps != preset["bitrateKbps"] else ""
        head = f"Авто · {key}" if self.auto else key
        return f"{head} · {preset['name']}{mark} · {mbps(kbps)} Мбіт/с"

    @Property(bool, notify=changed)
    def auto(self):
        return bool(self._camera().get("auto")) if self._device_id() else False

    @Slot(bool)
    def setAuto(self, on):
        """The "Auto" preset: the station moves the bitrate and the frames by itself."""
        device_id = self._device_id()
        if not device_id:
            return
        camera = self._camera()
        camera["auto"] = bool(on)
        self._data[device_id] = camera
        self._store.save(self._data)
        self._autos[device_id] = AutoRegulator()
        self._say(
            "Авто: станція сама регулює бітрейт і кадри в межах, які ви задали" if on else "Авто вимкнено",
            True,
        )

    # --- the limits of «Авто» ------------------------------------------------------------
    @Property("QVariantMap", notify=changed)
    def autoLimits(self):
        return self._limits()

    def _limits(self):
        # Station-wide: the same limits for every camera, kept even with no camera picked.
        saved = self._data.get(STATION_LIMITS)
        out = dict(AUTO_LIMIT_DEFAULTS)
        for key, value in (saved or {}).items():
            try:
                out[key] = validate_limit(key, value)
            except (KeyError, ValueError, TypeError):
                pass  # a bad value
        out["minKbps"] = min(out["minKbps"], out["maxKbps"])
        out["minFps"] = min(out["minFps"], out["maxFps"])
        return out

    @Slot(str, "QVariant", result=bool)
    def setAutoLimit(self, key, value):
        """The limits of «Авто», one set for all the cameras."""
        try:
            value = validate_limit(key, value)
        except (ValueError, TypeError):
            return False
        limits = {**self._limits(), key: value}
        # A lower limit moved over the upper one takes it along, and the other way round.
        for low, high in (("minKbps", "maxKbps"), ("minFps", "maxFps")):
            if limits[low] > limits[high]:
                if key == low:
                    limits[high] = limits[low]
                else:
                    limits[low] = limits[high]
        self._data[STATION_LIMITS] = limits
        self._store.save(self._data)
        self.changed.emit()
        return True

    @Property("QVariantMap", constant=True)
    def autoRanges(self):
        """The sliders' ends in the «AUTO» section."""
        return {
            "kbps": list(AUTO_KBPS_RANGE),
            "fps": list(AUTO_FPS_RANGE),
            "delayMs": list(AUTO_DELAY_RANGE),
            "reactions": list(REACTIONS),
        }

    @Slot("QVariantMap")
    def observe(self, sample):
        """Once a second in flight: how the link behaves; «Авто» regulates the camera by it."""
        if not self._device_id() or not self.auto or self._busy:
            return
        reg = self._reg()
        now = self.cameraNow
        undo = reg.snapshot()
        if reg.kbps is None:
            reg.start(self._limits(), now.get("bitrateKbps"), now.get("fps"), self._fps_cap(), AUTO_KBPS_RANGE[1])
            self._auto_send(reg, undo)
            return
        step = reg.update(dict(sample), self._clock(), self._limits(), self._fps_cap(), AUTO_KBPS_RANGE[1])
        if step:
            self._auto_reason = f"{'нижче' if step < 0 else 'вище'}, {reg.brief()} — {reg.reason}"
            self._auto_send(reg, undo)

    def _on(self, channel, action):
        """A slot for one stream of the flight bar: only the camera's own (0) has presets."""
        return action() if channel_of(channel) == 0 else None

    def _fps_cap(self):
        """The most frames the camera may get in «Авто»."""
        return MAX_FPS_BY_SIZE.get(self._held_size() or FLIGHT_SIZE, FPS[-1])

    def _auto_send(self, reg, undo=None):
        """What «Авто» decided, into the camera: only what differs from what it holds, the size kept.
        When it does not get there, the regulator goes back to ``undo`` (what the camera still holds), so the
        flight bar never shows a bitrate the camera never got."""
        now = self.cameraNow
        want = {
            "size": now.get("size") or FLIGHT_SIZE,
            "fps": reg.fps or now.get("fps") or 30,
            "bitrateKbps": reg.kbps,
            "gopS": reg.gop,
        }
        changes = api_changes({k: v for k, v in want.items() if k != "size" and (k != "fps" or reg.fps)}, now)
        started = self._start(
            {"auto": True, "bitrateKbps": reg.kbps, "want": want, "reg": reg, "undo": undo}, "", changes
        )
        if not started and undo is not None:
            reg.restore(undo)
        return started

    @Slot(int, result="QVariantMap")
    def autoStateFor(self, channel):
        """For «ЗАРАЗ»: what «Авто» holds and why («auto» false when the camera is not in it)."""

        def state():
            if not self.auto:
                return {"auto": False}
            reg = self._reg()
            return {"auto": True, "kbps": reg.kbps or 0, "fps": reg.fps or 0, "reason": reg.reason, "trend": reg.trend}

        return dict(self._on(channel, state) or {})

    @Property(str, notify=changed)
    def autoReason(self):
        return self._auto_reason

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(bool, notify=changed)
    def messageOk(self):
        return self._ok

    # --- actions ---------------------------------------------------------------
    def _say(self, text, ok):
        self._message, self._ok = text, ok
        self.changed.emit()

    def _start(self, what, text, changes):
        """Into the camera through its agent; the camera's answer confirms it (nothing is read back over SSH)."""
        device_id = self._device_id()
        if not device_id:
            self._say(MESSAGES["no-camera"], False)
            return False
        if self._busy:
            self._say(MESSAGES["busy"], False)
            return False
        host = self._connections.control_host(device_id)
        if not host:
            self._say(MESSAGES["unreachable"], False)
            return False
        self._busy = True
        if text:
            self._say(text, True)
        # The spares take part of the bitrate: the encoder gets the rest (never more in all).
        changes, sent = scaled_changes(changes, self._reserve)
        if sent:
            what = {**what, "reserveUsed": self._reserve}
        api = self._api

        def work():
            try:
                result = api(host, changes) or {"state": "failed"}
            except Exception:  # noqa: BLE001 - the camera did not take it
                result = {"state": "failed"}
            self._done.emit(device_id, what, result)

        if self._run_async:
            threading.Thread(target=work, name="video-preset", daemon=True).start()
        else:
            work()
        return True

    # --- the spares' share of the bitrate (video_fec) ----------------------------------------
    @Property(str, notify=changed)
    def fecMode(self):
        """«Захист від втрат» now: the active preset's, «auto» in the «Авто» mode."""
        if self.auto:
            return self._limits()["fec"]  # «Авто»: its own choice, kept with its limits
        key = self.activeKey
        preset = self._preset(key) if key else None
        return (preset or {}).get("fec", "auto")

    @Property("QVariantList", constant=True)
    def fecChoices(self):
        return [{"value": m, "label": video_fec.MODE_LABELS[m]} for m in video_fec.MODES]

    def setReserve(self, fraction):
        """Once a second from video_fec: the spares' share of the bitrate. The encoder is given the pilot's
        bitrate minus it, so the total never grows; a small change is not sent."""
        try:
            fraction = round(max(0.0, min(RESERVE_MAX, float(fraction))), 2)
        except (TypeError, ValueError):
            return
        self._reserve = fraction
        device_id = self._device_id()
        if not device_id or self._busy:
            return  # tried again with the next second
        if abs(self._reserve_sent.get(device_id, 0.0) - fraction) < RESERVE_STEP and not (
            fraction == 0.0 and self._reserve_sent.get(device_id, 0.0) > 0.0
        ):
            return
        kbps = self.cameraNow.get("bitrateKbps") or self.bitrateKbps
        if not kbps:
            return
        self._start({"reserve": True, "bitrateKbps": int(kbps)}, "", {"video0": {"bitrate": int(kbps)}})

    @Slot(str, result=bool)
    def choose(self, key):
        """A key or a click by the pilot. 1 turns Auto on; any preset key turns it off."""
        if key == AUTO_KEY:
            self.setAuto(True)
            reg = self._reg()
            now = self.cameraNow
            undo = reg.snapshot()
            reg.start(self._limits(), now.get("bitrateKbps"), now.get("fps"), self._fps_cap(), AUTO_KBPS_RANGE[1])
            return self._auto_send(reg, undo)
        if self.auto:
            self.setAuto(False)
        return self.apply(key)

    @Slot(str, result=bool)
    def chooseMain(self, key):
        return self.choose(key)

    @Slot(int, result=bool)
    def stepBitrateMain(self, direction):
        return self.stepBitrate(direction)

    @Slot(str, result=bool)
    def apply(self, key, quiet=False):
        preset = self._preset(key)
        if preset is None:
            self._say(MESSAGES["empty"], False)
            return False
        what = {"key": key, "bitrateKbps": preset["bitrateKbps"], "want": preset}
        if quiet:
            what["again"] = True  # sent again on connect: the pilot's messages stay
        return self._start(what, "" if quiet else "Застосовую в камері…", api_changes(preset, self.cameraNow))

    def _held_size(self):
        now = self.cameraNow
        return now.get("size", "") if now.get("known") else ""

    def _heavy(self, preset):
        """A preset that changes the picture size: the encoder is rebuilt, a short pause in the video."""
        held = self._held_size()
        return bool(held) and preset.get("size") != held

    # --- «Зараз у камері»: what the camera confirmed, and settings set one by one --------
    @Property("QVariantMap", notify=changed)
    def cameraNow(self):
        """{size, fps, bitrateKbps, gopS, at, known}: what the camera holds, as it confirmed it."""
        now = self._now.get(self._device_id())
        if now:
            return {**now["video"], "at": now["at"], "known": bool(now["video"])}
        return {"known": False, "at": ""}

    @Slot(str, "QVariant", result=bool)
    def setNow(self, field, value):
        """One setting changed by the pilot: written into the camera at once. A choice by hand turns «Авто» off."""
        now = self.cameraNow
        active = self._preset(self.activeKey) if self.activeKey else None
        base = {
            "name": "Вручну",
            "size": now.get("size") or (active or {}).get("size") or FLIGHT_SIZE,
            "fps": now.get("fps") or (active or {}).get("fps") or 30,
            "bitrateKbps": now.get("bitrateKbps") or (active or {}).get("bitrateKbps") or 2048,
            "gopS": now.get("gopS") or (active or {}).get("gopS") or 1,
        }
        key = {"bitrate": "bitrateKbps", "gopSize": "gopS"}.get(field, field)
        if key not in ("size", "fps", "bitrateKbps", "gopS"):
            return False
        base[key] = value
        if base["gopS"] not in GOPS:
            base["gopS"] = min(GOPS, key=lambda g: abs(g - float(base["gopS"])))
        try:
            preset = validate(base)
        except (ValueError, TypeError):
            self._say(MESSAGES["invalid"], False)
            return False
        if self.auto:
            self.setAuto(False)
        return self._start(
            {"manual": True, "bitrateKbps": preset["bitrateKbps"], "want": preset},
            "Застосовую в камері…",
            api_changes(preset, now),
        )

    # --- the flight bar: one row per stream (only the camera's own has presets) --------------
    @Slot(int, result=str)
    def shortLabelFor(self, channel):
        """«Авто», a preset's name, or «Як у камері», for the stream's row on the flight bar."""
        return self._on(channel, self._short_label) or ""

    def _short_label(self):
        if not self._device_id():
            return ""
        if self.auto:
            return "Авто"
        preset = self._preset(self.activeKey) if self.activeKey else None
        return preset["name"] if preset else "Як у камері"

    @Slot(int, result=bool)
    def autoFor(self, channel):
        return bool(self._on(channel, lambda: self.auto))

    @Slot(int, result="QVariantList")
    def presetsFor(self, channel):
        """Every filled preset for the stream's menu."""

        def rows():
            out = []
            for k in KEYS:
                preset = self._preset(k)
                if preset is None:
                    continue
                out.append(
                    {
                        **_brief(preset),
                        "key": k,
                        "active": k == self.activeKey and not self.auto,
                        "heavy": self._heavy(preset),
                        "unavailable": "",
                    }
                )
            return out

        return self._on(channel, rows) or []

    @Slot(int, result="QVariantMap")
    def nowFor(self, channel):
        """What the camera holds, for its row on the flight bar."""
        return dict(self._on(channel, lambda: self.cameraNow) or {})

    @Slot(int, result="QVariantMap")
    def wantFor(self, channel):
        """The preset the camera should hold (empty when none): what differs from it is marked on the bar."""

        def want():
            preset = self._preset(self.activeKey) if self._device_id() and self.activeKey else None
            if not preset:
                return {}
            return {**_brief(preset), "bitrateKbps": self.bitrateKbps or preset["bitrateKbps"]}

        return dict(self._on(channel, want) or {})

    @Slot(int, result="QVariantMap")
    def autoLimitsFor(self, channel):
        return dict(self._on(channel, self._limits) or {})

    @Slot(int, str, result=bool)
    def chooseFor(self, channel, key):
        return bool(self._on(channel, lambda: self.choose(key)))

    @Slot(int, int, result=bool)
    def stepBitrateFor(self, channel, direction):
        return bool(self._on(channel, lambda: self.stepBitrate(direction)))

    @Slot(int, result=bool)
    def setBitrate(self, kbps):
        try:
            kbps = valid_kbps(kbps)
        except (ValueError, TypeError):
            self._say(MESSAGES["invalid"], False)
            return False
        return self._start({"bitrateKbps": kbps}, "Застосовую в камері…", {"video0": {"bitrate": kbps}})

    @Slot(int, result=bool)
    def stepBitrate(self, direction):
        """The quick − / + on the flight bar: the next step from the current bitrate."""
        current = self.bitrateKbps or (self._preset(self.activeKey) or {}).get("bitrateKbps") or 4096
        if direction > 0:
            target = next((s for s in BITRATE_STEPS if s > current), BITRATE_STEPS[-1])
        else:
            target = next((s for s in reversed(BITRATE_STEPS) if s < current), BITRATE_STEPS[0])
        return self.setBitrate(target)

    def _confirmed(self, device_id, what):
        """The camera took it: what it holds now (the pilot's bitrate, the spares' share is not shown)."""
        video = dict((self._now.get(device_id) or {}).get("video") or {})
        want = what.get("want") or {}
        for key in ("size", "fps", "bitrateKbps", "gopS"):
            if want.get(key):
                video[key] = want[key]
        if what.get("bitrateKbps") and not what.get("reserve"):
            video["bitrateKbps"] = what["bitrateKbps"]
        if video:
            self._now[device_id] = {"video": video, "at": time.strftime("%H:%M:%S")}

    def _finish(self, device_id, what, result):
        self._busy = False
        applied = result.get("state") == "applied"
        if applied and "reserveUsed" in what:
            self._reserve_sent[device_id] = what["reserveUsed"]
        if what.get("reserve"):
            self.changed.emit()  # quiet: the pilot's own messages stay; a failure is tried again next second
            return
        if not applied:
            if what.get("auto") and what.get("undo") is not None:
                what["reg"].restore(what["undo"])  # the camera did not get it: show what it still holds
            if what.get("again"):
                self.changed.emit()
            else:
                self._say(result.get("message") or MESSAGES["failed"], False)
            return
        self._confirmed(device_id, what)
        camera = self._camera(device_id)
        if "key" in what:
            camera["active"] = what["key"]
        if what.get("manual"):
            camera["active"] = ""
        camera["bitrateKbps"] = what["bitrateKbps"]
        self._data[device_id] = camera
        self._store.save(self._data)
        if what.get("again"):
            self.changed.emit()  # quiet: the pilot's own messages stay
        elif what.get("auto"):
            self._say("", True)  # «Авто» took over: the label says what it holds
        elif what.get("manual"):
            self._say("Застосовано в камері ✓", True)
        elif "key" in what:
            preset = self._preset(what["key"]) or {"name": ""}
            self._say(MESSAGES["applied"].format(key=what["key"], name=preset["name"]), True)
        else:
            self._say(MESSAGES["bitrate"].format(mbps=mbps(what["bitrateKbps"])), True)

    @Slot(str, "QVariantMap", result=bool)
    def saveSlot(self, key, preset):
        if key not in KEYS:
            return False
        try:
            clean = validate(dict(preset))
        except (ValueError, TypeError):
            fast = str(preset.get("size")) in MAX_FPS_BY_SIZE and int(preset.get("fps") or 0) > MAX_FPS_BY_SIZE.get(
                str(preset.get("size")), 999
            )
            self._say(MESSAGES["too-fast" if fast else "invalid"], False)
            return False
        clean.pop("auto", None)  # edited by the pilot: the station leaves it as it is
        self._slots_map()[key] = clean
        self._store.save(self._data)
        self._say(f"Слот {key} збережено", True)
        return True

    @Slot(result=bool)
    def rebuildLadder(self):
        """Back to the station's own presets (edited ones are replaced too)."""
        self._data[STATION_SLOTS] = {k: dict(v) for k, v in build_ladder().items()}
        self._store.save(self._data)
        self._say("Стандартні пресети відновлено", True)
        return True

    @Slot(str, result=bool)
    def clearSlot(self, key):
        if key not in KEYS:
            return False
        self._slots_map().pop(key, None)
        for record_id, record in self._data.items():  # no camera points at it any more
            if record_id not in STATION_KEYS and isinstance(record, dict) and record.get("active") == key:
                record["active"] = ""
        self._store.save(self._data)
        self._say(f"Слот {key} очищено", True)
        return True

    @Property("QVariantList", constant=True)
    def sizes(self):
        return list(SIZES)

    @Property("QVariantList", constant=True)
    def fpsChoices(self):
        return list(FPS)

    @Property("QVariantList", constant=True)
    def gopChoices(self):
        return list(GOPS)


def mbps(kbps) -> str:
    value = round(int(kbps) / 1024, 1)
    return (f"{value:g}").replace(".", ",")


FPS_STEPS = (5, 10, 15, 20, 25, 30, 45, 60, 90, 120)
# How fast «Авто» reacts: bad seconds before a step down and its size, good seconds before a step up and its size.
REACTION_STEPS = {"slow": (4, 0.85, 20, 1.05), "normal": (2, 0.75, 10, 1.10), "fast": (1, 0.65, 5, 1.15)}


class AutoRegulator:
    """«Авто» of one stream: holds the ping to the drone under the pilot's target.

    A bad link (ping over the target, losses or uneven arrival) for a few seconds: the bitrate goes down in
    a step, and once it is at the pilot's lowest, the frames; below 4 Mbit/s the frames drop to 30 in the same
    step (owner, 2026-12-06: 30 frames look better than 60 there). A good link for a while: back up, the frames
    first while the bitrate allows them, then the bitrate (60 frames again only from 4 Mbit/s). Full frames come every 0.5 s while packets are lost (the picture heals faster),
    every second otherwise. Never while the video is lost (the cause is elsewhere then)."""

    def __init__(self):
        self.kbps = None
        self.fps = None
        self.gop = 1
        self.reason = ""
        self.trend = ""  # "down", "up" or "" (holding)
        self._bad = 0
        self._good = 0

    @staticmethod
    def _fps_ceiling(kbps, fps_low, fps_high):
        """The most frames worth sending at this bitrate (None: the camera's frames are not known)."""
        if fps_high is None or kbps >= FPS_HIGH_FROM_KBPS:
            return fps_high
        return min(fps_high, max(LOW_LINK_FPS, fps_low))

    @staticmethod
    def _round(kbps):
        return int(round(kbps / 64.0) * 64)

    def snapshot(self) -> dict:
        return dict(vars(self))

    def restore(self, state: dict):
        vars(self).update(state)

    def start(self, limits, kbps, fps, fps_cap, kbps_cap):
        """From what the camera holds, within the limits (the middle when it is not known)."""
        low, high = limits["minKbps"], min(limits["maxKbps"], kbps_cap)
        self.kbps = self._round(min(max(int(kbps or (low + high) / 2), low), high))
        self.fps = (
            None
            if fps_cap is None
            else min(
                max(int(fps or limits["maxFps"]), limits["minFps"]),
                self._fps_ceiling(self.kbps, limits["minFps"], min(limits["maxFps"], fps_cap)),
            )
        )
        self.gop = 1
        self.reason, self.trend = "увімкнено", ""
        self._bad = self._good = 0

    def brief(self):
        text = f"{mbps(self.kbps)} Мбіт/с"
        return text + (f" · {self.fps} к/с" if self.fps else "")

    @staticmethod
    def _why_bad(s, target):
        parts = []
        if s.get("latencyMs") is not None and float(s["latencyMs"]) > target:
            parts.append(f"пінг {round(float(s['latencyMs']))} мс")
        if float(s.get("lossPct") or 0) >= 2:
            parts.append(f"втрати {float(s.get('lossPct')):g}%")
        if float(s.get("jitterMs") or 0) >= 30:
            parts.append(f"нерівність {round(float(s.get('jitterMs')))} мс")
        return ", ".join(parts)

    def update(self, s, now, limits, fps_cap, kbps_cap) -> int:
        """One second of the link: -1 stepped down, +1 up, 0 held."""
        if s.get("lost") or self.kbps is None:
            self._bad = self._good = 0
            return 0
        target = limits["maxDelayMs"]
        bad_for, down, good_for, up = REACTION_STEPS.get(limits.get("reaction"), REACTION_STEPS["normal"])
        why = self._why_bad(s, target)
        ping = s.get("latencyMs")
        good = (
            not why
            and float(s.get("lossPct") or 0) < 0.5
            and float(s.get("jitterMs") or 0) < 15
            and (ping is None or float(ping) < target * 0.8)
        )
        self._bad = self._bad + 1 if why else 0
        self._good = self._good + 1 if good else 0
        low, high = limits["minKbps"], min(limits["maxKbps"], kbps_cap)
        fps_low = limits["minFps"]
        fps_high = None if fps_cap is None else min(limits["maxFps"], fps_cap)
        lossy = float(s.get("lossPct") or 0) >= 2
        # The pilot may have moved the limits: keep inside them at once.
        clamped = self._clamp(low, high, fps_low, fps_high)
        if self._bad >= bad_for:
            self._bad = 0
            before = (self.kbps, self.fps, self.gop)
            # Rounding could give the same value back near the lowest limit (128 × 0.75 → 128: «Авто» stuck,
            # never reaching the frames): then at least the 64 kbit/s step below.
            stepped = self._round(self.kbps * down)
            if stepped >= self.kbps:
                stepped = (self.kbps - 1) // 64 * 64
            stepped = max(low, stepped) if self.kbps > low else self.kbps
            if stepped < self.kbps:
                self.kbps = stepped
                ceiling = self._fps_ceiling(self.kbps, fps_low, fps_high)
                if self.fps and ceiling and self.fps > ceiling:
                    self.fps = ceiling
            elif self.fps and self.fps > fps_low:
                self.fps = max([f for f in FPS_STEPS if f < self.fps and f >= fps_low] or [fps_low])
            if lossy:
                self.gop = 0.5
            self.reason, self.trend = why, "down"
            if (self.kbps, self.fps, self.gop) != before:
                return -1
            self.reason = why + " — уже на найнижчих межах"
            return 1 if clamped else 0
        if self._good >= good_for:
            self._good = 0
            before = (self.kbps, self.fps, self.gop)
            ceiling = self._fps_ceiling(self.kbps, fps_low, fps_high)
            if self.fps and ceiling and self.fps < ceiling:
                self.fps = min([f for f in FPS_STEPS if f > self.fps and f <= ceiling] or [ceiling])
            elif self.kbps < high:
                stepped = self._round(self.kbps * up)
                if stepped <= self.kbps:  # the same rounding trap on the way up
                    stepped = self.kbps // 64 * 64 + 64
                self.kbps = min(high, stepped)
            self.gop = 1
            self.reason, self.trend = "канал добрий", "up"
            if (self.kbps, self.fps, self.gop) != before:
                return 1
            self.reason, self.trend = "канал добрий, на найвищих межах", ""
        return 1 if clamped else 0

    def _clamp(self, low, high, fps_low, fps_high) -> bool:
        before = (self.kbps, self.fps)
        self.kbps = min(max(self.kbps, low), high)
        if self.fps and fps_high:
            self.fps = min(max(self.fps, fps_low), fps_high)
        if (self.kbps, self.fps) != before:
            self.reason, self.trend = "нові межі", ""
            return True
        return False
