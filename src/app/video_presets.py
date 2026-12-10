"""Video presets of the station. Key 1 is "Auto"; nine slots on the keys 2…0 go from the
weakest link (2) up.

The presets and the limits of «Авто» are the station's, one list for every camera (owner, 2026-12-05, option
«А», as the OSD presets): a camera keeps only what it uses now — the last preset chosen, its bitrate and «Авто»
on/off; when the camera connects the station sends that preset to it again.

Presets live on the camera (owner, 2026-12-09, roadmap items 5 and 6): the station gives the camera's agent the
whole table (the nine presets and the limits of «Авто», agent type 5, only when the camera holds another one) and then
only the NUMBER of the chosen preset, in every status request (2×/s: a lost request changes nothing). The camera puts
the whole preset into its encoder at once and says in its status what it holds — that is «ЗАРАЗ» and the flight bar.
«Авто» runs on the camera itself (camera_agent / uhagent.c), once a second, on the station's figures of the link
(losses, uneven arrival, ping: only the station sees them), sent in the same requests; when no request comes for
1.5 s the camera goes to the lowest bitrate of «Авто» by itself (a preset chosen by hand too, back at once when the
station is heard again; owner «1 А, 2 Б»). In flight the picture size stays (1280×720 by default; a change of size
rebuilds the encoder, a short pause, so such presets are marked and «Авто» never changes the size). Uhiles has one
stream. Only fixed, validated values ever go out. An agent without presets (older build) takes none (owner «3 А»).

«Захист від втрат» (owner, 2026-12-05): every preset says whether the camera adds spare packets to the video
(video_fec: «Авто», «Увімкнено», «Вимкнено»; the «Авто» mode has its own, kept with its limits). The spares take part of
the bitrate the pilot chose, never more: the camera's agent gives the encoder the bitrate minus their real share, and
everything shown here (presets, «ЗАРАЗ», the flight bar) stays the pilot's figure.
"""

from __future__ import annotations

import time
import zlib
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import video_fec
from json_store import read_json_dict, write_json_atomic

AUTO_KEY = "1"
KEYS = ("2", "3", "4", "5", "6", "7", "8", "9", "0")
SIZES = ("640x360", "960x540", "1280x720", "1920x1080")
FPS = (10, 15, 30, 60, 90, 120)
FLIGHT_SIZE = "1280x720"  # the picture the station's presets keep in flight (owner, 2026-12-02)
MAX_FPS_BY_SIZE = {"1920x1080": 60}  # the IMX335 sensor: 1080p up to 60, 720p up to 120 frames
GOPS = (0.5, 1, 2)
MIN_KBPS, MAX_KBPS = 100, 20000
BITRATE_STEPS = (100, 256, 512, 768, 1024, 1536, 2048, 2560, 3072, 4096, 6144)

# Bitrate and frames go together (owner 2026-12-09, «А»): the most frames a bitrate carries at 720p in motion, from the
# quality bench (tools/video_bench; shared note low-bitrate-100k-bench.md: 100 kbit/s holds only at ≤10 frames with
# the highest max QP, ~200 at 15, 30 frames from ~0.4 Mbit/s, 60 from 4). Below each limit at most that many frames; from
# FPS_HIGH_FROM_KBPS any. The camera's agent keeps the same table (uhagent.c fps_for_kbps): «Авто» there never lowers
# the bitrate without lowering the frames; the station's sliders and preset fields follow it both ways.
FPS_FOR_KBPS = ((200, 10), (400, 15), (4096, 30))

# The automatic ladder: nine bitrates for the keys 2…0, all at 1280×720 (owner, 2026-12-02: the
# picture size does not change in flight, so switching presets never pauses the video); 30 fps below
# 4 Mbit/s, 60 from 4 Mbit/s, a full frame every second (owner chose «А», 2026-12-06, from the quality bench
# tools/video_bench: below 4 Mbit/s 30 fps gives each frame more bits and wins in motion, a 0.5 s interval
# loses detail, 2 s gains nothing — a loss heals at once anyway, the station asks for a full frame then);
# the pilot may set 1920×1080 in a preset by hand.
# Starlink on the drone carries at most ~6 Mbit/s and works reliably up to ~2.5 Mbit/s
# (owner's measurements), so the ladder is dense below 2.5 and stops at 6.
LADDER_KBPS = (100, 512, 1024, 1536, 2048, 2560, 3072, 4096, 6144)
# Below this bitrate 30 frames a second look better than 60 (the bench), in the presets and in «Авто».
FPS_HIGH_FROM_KBPS = 4096
LOW_LINK_FPS = 30
FLIGHT_TOP_FPS = 60  # the ladder's frames from FPS_HIGH_FROM_KBPS (the owner's choice, 2026-12-06)


def fps_for_kbps(kbps) -> int:
    """The most frames this bitrate carries (FPS_FOR_KBPS); 0 = any."""
    for below, fps in FPS_FOR_KBPS:
        if int(kbps) < below:
            return fps
    return 0


def kbps_for_fps(fps) -> int:
    """The least bitrate that carries this many frames (FPS_FOR_KBPS the other way round)."""
    low = MIN_KBPS
    for below, most in FPS_FOR_KBPS:
        if int(fps) <= most:
            return low
        low = below
    return low


def fps_fits(kbps, fps) -> bool:
    top = fps_for_kbps(kbps)
    return not top or int(fps) <= top


def link_pair(values: dict, moved: str) -> dict:
    """Bitrate and frames of one setting kept together after ``moved`` changed (FPS_FOR_KBPS): less bitrate takes
    the frames down to what it carries; more frames lift the bitrate to the least that carries them."""
    kbps, fps = int(values["bitrateKbps"]), int(values["fps"])
    if fps_fits(kbps, fps):
        return values
    if moved == "fps":
        values["bitrateKbps"] = max(kbps, kbps_for_fps(fps))
    else:
        values["fps"] = max([f for f in FPS if fps_fits(kbps, f)] or [min(FPS)])
    return values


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
    "minKbps": 100,  # owner 2026-12-09 «А»: down to 100 kbit/s at 10 frames (FPS_FOR_KBPS)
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


def _rate_text(kbps) -> str:
    return f"{mbps(kbps)} Мбіт/с" if kbps >= 1024 else f"{kbps} кбіт/с"


def link_limits(limits: dict, key: str) -> dict:
    """«Авто»'s limits with bitrate and frames linked (owner 2026-12-09, FPS_FOR_KBPS), after ``key`` was moved:
    a bitrate limit sets its frames limit to what that bitrate carries; the lowest frames set the lowest bitrate to
    the least that carries them; the highest frames lift the highest bitrate when it does not carry them. A lower
    limit moved over the upper one takes it along, and the other way round."""
    if key == "minKbps":
        limits["minFps"] = fps_for_kbps(limits["minKbps"]) or FLIGHT_TOP_FPS
    elif key == "maxKbps":
        limits["maxFps"] = fps_for_kbps(limits["maxKbps"]) or FLIGHT_TOP_FPS
    elif key == "minFps":
        limits["minKbps"] = max(AUTO_KBPS_RANGE[0], kbps_for_fps(limits["minFps"]))
    elif key == "maxFps":
        limits["maxKbps"] = max(limits["maxKbps"], kbps_for_fps(limits["maxFps"]))
    for low, high in (("minKbps", "maxKbps"), ("minFps", "maxFps")):
        if limits[low] > limits[high]:
            if key in (low, "minKbps", "minFps"):
                limits[high] = limits[low]
            else:
                limits[low] = limits[high]
    return limits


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
            "fps": fps_for_kbps(kbps) or FLIGHT_TOP_FPS,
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
    "failed": "Камера не прийняла зміну. Спробуйте ще раз",
    "old-agent": "Агент камери застарий: пресети не перемикаються, поки станція його не оновить (на землі, сама)",
    "waiting": "Агент камери ще не відповідає: пресет застосується, щойно відповість",
    "empty": "Цей слот порожній. Задайте пресет у налаштуваннях пресетів відео.",
    "invalid": "Перевірте значення пресета",
    "too-fast": "1920×1080 — щонайбільше 60 к/с (так уміє сенсор камери)",
    "fps-bitrate": "{fps} к/с потребують щонайменше {need} — підніміть бітрейт або зменшіть кадри",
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
        or not fps_fits(kbps, fps)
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


# The presets' numbers on the camera (agent protocol, status request): 1 «Авто», 2…10 the keys 2…9 and 0, 11 the
# pilot's own values (setNow, the quick − / + on the flight bar).
NUMBER_AUTO = 1
NUMBER_OWN = 11


def number_of(key) -> int:
    """The number of a preset key in the camera's table: "2"…"9" → 2…9, "0" → 10."""
    return 10 if key == "0" else int(key) if key in KEYS else 0


def table_text(slots: dict, limits: dict) -> tuple[str, int]:
    """The station's presets and the limits of «Авто» as the camera keeps them (agent type 5) and their id: the camera
    says the id it holds in every status answer, so the station sends the table only when it differs."""
    reaction = REACTIONS.index(limits.get("reaction")) if limits.get("reaction") in REACTIONS else 1
    lines = [
        "lim={} {} {} {} {} {}".format(
            limits["minKbps"], limits["maxKbps"], limits["minFps"], limits["maxFps"], limits["maxDelayMs"], reaction
        )
    ]
    for key in KEYS:
        preset = slots.get(key)
        if preset:
            lines.append(f"{key}={preset['size']} {int(preset['fps'])} {int(preset['bitrateKbps'])}")
    body = "\n".join(lines) + "\n"
    table_id = zlib.crc32(body.encode()) or 1
    return f"id={table_id:08x}\n{body}", table_id


# Why «Авто» on the camera made its last step (the agent's codes), in words.
AUTO_REASONS = {
    0: "",
    1: "увімкнено",
    2: "{why}",
    3: "{why} — уже на найнижчих межах",
    4: "канал добрий",
    5: "канал добрий, на найвищих межах",
    6: "нові межі",
    7: "немає зв’язку зі станцією — найнижчий бітрейт",
}
APPLY_WAIT_S = 4.0  # the camera shows the chosen preset within this, else «Камера не прийняла зміну»


def why_text(why: int, report: dict) -> str:
    """The agent's «why» bits with the station's own figures of that second."""
    parts = []
    if why & 1:
        ping = report.get("latencyMs")
        parts.append(f"пінг {round(float(ping))} мс" if ping is not None else "пінг")
    if why & 2:
        parts.append(f"втрати {float(report.get('lossPct') or 0):g}%")
    if why & 4:
        parts.append(f"нерівність {round(float(report.get('jitterMs') or 0))} мс")
    return ", ".join(parts) or "канал гірший"


class VideoPresetStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        return read_json_dict(self.path)

    def save(self, data: dict):
        write_json_atomic(self.path, data)


class VideoPresetsRuntime(QObject):
    changed = Signal()

    def __init__(self, store, devices, connections, agent, clock=None):
        super().__init__()
        # The camera's agent (camera_agent.CameraAgent): keeps the presets' table on the camera, takes the number of
        # the chosen preset and the link's figures with every status request, says what the camera holds.
        self._agent = agent
        self._clock = clock or time.monotonic
        self._auto_reason = ""  # the last «Авто» step and why, for the flight log
        self._store = store
        self._devices = devices
        self._connections = connections
        self._data = store.load()
        self._message = ""
        self._ok = True
        self._report: dict = {}  # the link's last second (observe), for the words of «Авто»'s reason
        self._pending = None  # {"number", "text", "at"}: a choice the camera has not shown yet
        self._seen = None  # what the camera held at the last look (changed is emitted only on a change)
        if hasattr(devices, "changed"):
            devices.changed.connect(self.changed)
            devices.changed.connect(self._push)
        if hasattr(agent, "changed"):
            agent.changed.connect(self._look)
        self._push_table()
        self._push()

    def forget(self, device_id):
        """A camera deleted from the archive: its last choices go (the presets are the station's)."""
        gone = [k for k in self._data if k == device_id or k.startswith(f"{device_id}#")]
        for key in gone:
            self._data.pop(key, None)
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

    def _push_table(self):
        """The presets and the limits of «Авто» go to the camera (the agent sends them when the camera holds another
        table: at its start, after an edit)."""
        clean = {k: self._preset(k) for k in KEYS}
        text, table_id = table_text({k: v for k, v in clean.items() if v}, self._limits())
        setter = getattr(self._agent, "set_presets_table", None)
        if callable(setter):
            setter(text, table_id)

    def _push(self):
        """The active camera's choice goes with every status request (a lost one changes nothing)."""
        setter = getattr(self._agent, "set_video", None)
        if not callable(setter):
            return
        device_id = self._device_id()
        if not device_id:
            setter("", None)
            return
        camera = self._camera(device_id)
        own = camera.get("own") if isinstance(camera.get("own"), dict) else None
        if camera.get("auto"):
            want = {"number": NUMBER_AUTO}
        elif own:
            w, h = (int(x) for x in str(own.get("size") or FLIGHT_SIZE).split("x"))
            want = {"number": NUMBER_OWN, "own": (int(own["bitrateKbps"]), int(own["fps"]), w, h)}
        elif camera.get("active") and self._preset(camera["active"]) is not None:
            want = {"number": number_of(camera["active"])}
        else:
            want = None  # nothing chosen: the camera keeps what it has
        setter(device_id, want)

    # --- state -----------------------------------------------------------------
    def _device_id(self):
        return getattr(self._devices, "activeId", "") or ""

    def _camera(self, device_id=None):
        """The camera's state: its last preset, «Авто» on/off, the pilot's own values (the presets are the station's)."""
        device_id = device_id or self._device_id()
        camera = self._data.get(device_id)
        if not isinstance(camera, dict):
            camera = {"active": "", "bitrateKbps": 0}
        return camera

    def _save_camera(self, camera):
        self._data[self._device_id()] = camera
        self._store.save(self._data)
        self._push()

    def _preset(self, key):
        """A shared preset as it is set up (None when the slot is empty)."""
        preset = self._slots_map().get(key)
        try:
            return validate(preset) if preset else None
        except (ValueError, TypeError):
            return None

    def _video(self) -> dict:
        """What the camera holds and does now (the agent's status), {} while its agent does not answer."""
        get = getattr(self._agent, "video_state", None)
        state = get() if callable(get) else None
        return dict(state or {})

    def _look(self):
        """The agent answered: the flight bar and «ЗАРАЗ» follow the camera; a choice it shows is confirmed."""
        video = self._video()
        seen = tuple(sorted((k, v) for k, v in video.items() if k != "at"))
        pending = self._pending
        if pending is not None:
            kbps = pending.get("kbps")
            if (
                video.get("number") == pending["number"]
                and video.get("known")
                and not video.get("failed")
                and (not kbps or video.get("bitrateKbps") == kbps or video.get("noStation"))
            ):
                self._pending = None
                if pending["text"]:
                    self._say(pending["text"], True)
            elif video.get("failed") or self._clock() - pending["at"] > APPLY_WAIT_S:
                self._pending = None
                self._say(MESSAGES["failed"], False)
        if video.get("number") == NUMBER_AUTO:
            reason = self._auto_text(video)
            if reason and reason != self._auto_reason:
                self._auto_reason = reason
        if seen != self._seen:
            self._seen = seen
            self.changed.emit()

    def _auto_text(self, video):
        template = AUTO_REASONS.get(int(video.get("reason") or 0), "")
        text = template.format(why=why_text(int(video.get("why") or 0), self._report))
        if not text:
            return ""
        trend = video.get("trend")
        head = f"{'нижче' if trend == 'down' else 'вище' if trend == 'up' else 'тримаю'}, {self._brief(video)}"
        return f"{head} — {text}"

    @staticmethod
    def _brief(video):
        text = f"{mbps(real_kbps(video))} Мбіт/с"
        fps = round(video["realFps"]) if fps_low(video) else video.get("fps")  # the truth when the camera gives fewer
        return text + (f" · {fps} к/с" if fps else "")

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
        """The pilot's bitrate now: his own, else the active preset's."""
        if not self._device_id():
            return 0
        camera = self._camera()
        own = camera.get("own") if isinstance(camera.get("own"), dict) else None
        if own:
            return int(own.get("bitrateKbps") or 0)
        return int((self._preset(camera.get("active") or "") or {}).get("bitrateKbps") or 0)

    @Property(str, notify=changed)
    def label(self):
        """For the flight bar: "3 · Баланс · 4 Мбіт/с", * after a change by hand."""
        video = self._video()
        if self.auto and video.get("number") == NUMBER_AUTO and video.get("bitrateKbps"):
            return "Авто · " + self._brief(video)
        key = self.activeKey
        preset = self._preset(key) if key else None
        if preset is None:
            return "Авто · як у камері" if self.auto else "Як у камері"
        kbps = self.bitrateKbps or preset["bitrateKbps"]
        mark = "*" if kbps != preset["bitrateKbps"] else ""
        head = f"Авто · {key}" if self.auto else key
        text = f"{head} · {preset['name']}{mark} · {mbps(kbps)} Мбіт/с"
        real = real_kbps(video) if video.get("known") and video.get("number") == number_of(key) else 0
        if real > kbps:  # the camera cannot go this low: say what it really sends
            text += f" (камера шле {mbps(real)} Мбіт/с)"
        if fps_low(video):
            text += f" · {round(video['realFps'])} к/с"
        return text

    @Property(str, notify=changed)
    def fpsNote(self):
        """Why the camera gives fewer frames than set, "" when it gives them all («Обладнання» → «Кам 1»)."""
        return fps_note(self._video()) if self._device_id() else ""

    @Property(str, notify=changed)
    def fpsBrief(self):
        return fps_brief(self._video()) if self._device_id() else ""

    @Property(bool, notify=changed)
    def auto(self):
        return bool(self._camera().get("auto")) if self._device_id() else False

    @Slot(bool)
    def setAuto(self, on):
        """«Авто»: the camera moves the bitrate and the frames by itself."""
        if not self._device_id():
            return
        camera = self._camera()
        camera["auto"] = bool(on)
        self._save_camera(camera)
        self._say(
            "Авто: камера сама регулює бітрейт і кадри в межах, які ви задали" if on else "Авто вимкнено",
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
        """The limits of «Авто», one set for all the cameras (kept on the camera too)."""
        try:
            value = validate_limit(key, value)
        except (ValueError, TypeError):
            return False
        limits = {**self._limits(), key: value}
        link_limits(limits, key)
        self._data[STATION_LIMITS] = limits
        self._store.save(self._data)
        self._push_table()
        self.changed.emit()
        return True

    @Slot(str, "QVariant", result="QVariantMap")
    def linkedLimits(self, key, value):
        """«Авто»'s limits as they would be with ``key`` moved to ``value`` (the sliders' pair moves while dragged)."""
        limits = self._limits()
        try:
            limits[key] = validate_limit(key, value)
        except (KeyError, ValueError, TypeError):
            return limits
        return link_limits(limits, key)

    @Slot(int, result=int)
    def fpsForKbps(self, kbps):
        """The most frames a bitrate carries (0 = any): the preset editor follows it."""
        return fps_for_kbps(kbps)

    @Slot(int, result=int)
    def kbpsForFps(self, fps):
        return kbps_for_fps(fps)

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
        """Once a second in flight: how the link behaves (only the station sees it). The figures go to the camera with
        the status requests; «Авто» on the camera decides by them."""
        self._report = dict(sample)
        setter = getattr(self._agent, "set_video_report", None)
        if callable(setter):
            setter(self._report)

    def _on(self, channel, action):
        """A slot for one stream of the flight bar: only the camera's own (0) has presets."""
        return action() if channel_of(channel) == 0 else None

    @Slot(int, result="QVariantMap")
    def autoStateFor(self, channel):
        """For «ЗАРАЗ»: what «Авто» on the camera holds and why («auto» false when the camera is not in it)."""

        def state():
            if not self.auto:
                return {"auto": False}
            video = self._video()
            if video.get("number") != NUMBER_AUTO:
                return {"auto": True, "kbps": 0, "fps": 0, "reason": "чекаю відповіді камери", "trend": ""}
            template = AUTO_REASONS.get(int(video.get("reason") or 0), "")
            return {
                "auto": True,
                "kbps": real_kbps(video),
                "fps": video.get("fps") or 0,
                "reason": template.format(why=why_text(int(video.get("why") or 0), self._report)),
                "trend": video.get("trend") or "",
            }

        return dict(self._on(channel, state) or {})

    @Property(str, notify=changed)
    def autoReason(self):
        return self._auto_reason

    @Property(bool, notify=changed)
    def busy(self):
        """Never: a choice goes with the next status request, a newer one simply replaces it."""
        return False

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

    def _ready(self) -> bool:
        """The camera can take a preset by its number: its agent answers and keeps the presets (Uhiles)."""
        if not self._device_id():
            self._say(MESSAGES["no-camera"], False)
            return False
        video = self._video()
        if video and not video.get("presets"):
            self._say(MESSAGES["old-agent"], False)
            return False
        return True

    def _chosen(self, number, text, kbps=0):
        """The choice is sent; the camera confirms it by showing it in its status."""
        if not self._video():
            self._say(MESSAGES["waiting"], True)  # sent as soon as the agent answers
            self._pending = None
            return True
        self._pending = {"number": number, "text": text, "at": self._clock(), "kbps": kbps}
        self._say("Застосовую в камері…", True)
        return True

    @Property(str, notify=changed)
    def fecMode(self):
        """«Захист від втрат» now: the active preset's, «Авто»'s own in the «Авто» mode."""
        if self.auto:
            return self._limits()["fec"]  # «Авто»: its own choice, kept with its limits
        key = self.activeKey
        preset = self._preset(key) if key else None
        return (preset or {}).get("fec", "auto")

    @Property("QVariantList", constant=True)
    def fecChoices(self):
        return [{"value": m, "label": video_fec.MODE_LABELS[m]} for m in video_fec.MODES]

    @Slot(str, result=bool)
    def choose(self, key):
        """A key or a click by the pilot. 1 turns Auto on; any preset key turns it off."""
        if key == AUTO_KEY:
            if not self._ready():
                return False
            camera = self._camera()
            camera["auto"] = True
            camera.pop("own", None)
            self._save_camera(camera)
            return self._chosen(NUMBER_AUTO, "Авто: камера сама регулює бітрейт і кадри в межах, які ви задали")
        return self.apply(key)

    @Slot(str, result=bool)
    def chooseMain(self, key):
        return self.choose(key)

    @Slot(int, result=bool)
    def stepBitrateMain(self, direction):
        return self.stepBitrate(direction)

    @Slot(str, result=bool)
    def apply(self, key):
        preset = self._preset(key)
        if preset is None:
            self._say(MESSAGES["empty"], False)
            return False
        if not self._ready():
            return False
        camera = self._camera()
        camera.update({"active": key, "auto": False, "bitrateKbps": preset["bitrateKbps"]})
        camera.pop("own", None)
        self._save_camera(camera)
        return self._chosen(
            number_of(key), MESSAGES["applied"].format(key=key, name=preset["name"]), preset["bitrateKbps"]
        )

    def _held_size(self):
        now = self.cameraNow
        return now.get("size", "") if now.get("known") else ""

    def _heavy(self, preset):
        """A preset that changes the picture size: the encoder is rebuilt, a short pause in the video."""
        held = self._held_size()
        return bool(held) and preset.get("size") != held

    # --- «Зараз у камері»: what the camera holds, as its agent says, and settings set one by one ------
    @Property("QVariantMap", notify=changed)
    def cameraNow(self):
        """{size, fps, bitrateKbps, at, known}: what the camera holds (the pilot's bitrate, before the spares)."""
        video = self._video()
        if not video.get("known"):
            return {"known": False, "at": ""}
        out = {"fps": video.get("fps") or 0, "bitrateKbps": real_kbps(video), "at": video.get("at", "")}
        if video.get("size"):
            out["size"] = video["size"]
        return {**out, "known": True}

    def _set_own(self, own: dict, text: str) -> bool:
        """The pilot's own values (not a preset): number 11 with them; «Авто» goes off."""
        if not self._ready():
            return False
        camera = self._camera()
        camera["auto"] = False
        camera["own"] = own
        camera["bitrateKbps"] = own["bitrateKbps"]
        self._save_camera(camera)
        return self._chosen(NUMBER_OWN, text, own["bitrateKbps"])

    def _base(self):
        now = self.cameraNow
        active = self._preset(self.activeKey) if self.activeKey else None
        own = self._camera().get("own") if isinstance(self._camera().get("own"), dict) else {}
        return {
            "name": "Вручну",
            "size": own.get("size") or (active or {}).get("size") or now.get("size") or FLIGHT_SIZE,
            "fps": own.get("fps") or (active or {}).get("fps") or now.get("fps") or 30,
            "bitrateKbps": own.get("bitrateKbps")
            or (active or {}).get("bitrateKbps")
            or now.get("bitrateKbps")
            or 2048,
            "gopS": 1,
        }

    @Slot(str, "QVariant", result=bool)
    def setNow(self, field, value):
        """One setting changed by the pilot: into the camera at once. A choice by hand turns «Авто» off."""
        base = self._base()
        key = {"bitrate": "bitrateKbps"}.get(field, field)
        if key not in ("size", "fps", "bitrateKbps"):
            return False
        base[key] = value
        try:
            preset = validate(link_pair(base, key) if key != "size" else base)
        except (ValueError, TypeError):
            self._say(MESSAGES["invalid"], False)
            return False
        own = {k: preset[k] for k in ("size", "fps", "bitrateKbps")}
        return self._set_own(own, "Застосовано в камері ✓")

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
            preset = self._preset(self.activeKey) if self._device_id() and self.activeKey and not self.auto else None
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
        base = self._base()
        own = link_pair({"size": base["size"], "fps": base["fps"], "bitrateKbps": kbps}, "bitrateKbps")
        return self._set_own(own, MESSAGES["bitrate"].format(mbps=mbps(kbps)))

    @Slot(int, result=bool)
    def stepBitrate(self, direction):
        """The quick − / + on the flight bar: the next step from the current bitrate."""
        current = self.bitrateKbps or self.cameraNow.get("bitrateKbps") or 4096
        if direction > 0:
            target = next((s for s in BITRATE_STEPS if s > current), BITRATE_STEPS[-1])
        else:
            target = next((s for s in reversed(BITRATE_STEPS) if s < current), BITRATE_STEPS[0])
        return self.setBitrate(target)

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
            try:
                fps, kbps = int(preset.get("fps") or 0), int(preset.get("bitrateKbps") or 0)
                short = not fast and MIN_KBPS <= kbps and not fps_fits(kbps, fps)
            except (TypeError, ValueError):
                short = False
            if short:
                need = kbps_for_fps(fps)
                self._say(MESSAGES["fps-bitrate"].format(fps=fps, need=_rate_text(need)), False)
            else:
                self._say(MESSAGES["too-fast" if fast else "invalid"], False)
            return False
        clean.pop("auto", None)  # edited by the pilot: the station leaves it as it is
        self._slots_map()[key] = clean
        self._store.save(self._data)
        self._push_table()
        self._say(f"Слот {key} збережено", True)
        return True

    @Slot(result=bool)
    def rebuildLadder(self):
        """Back to the station's own presets (edited ones are replaced too)."""
        self._data[STATION_SLOTS] = {k: dict(v) for k, v in build_ladder().items()}
        self._store.save(self._data)
        self._push_table()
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
        self._push_table()
        self._push()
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


def real_kbps(video) -> int:
    """What the camera really sends for the video, from its agent's block: the pilot's bitrate, or the encoder's own
    when that is higher — Waybeam never runs below 1000 kbit/s (drone test 2026-12-09: «0,5 Мбіт/с», 1.0–1.2 sent)."""
    return max(int(video.get("bitrateKbps") or 0), int(video.get("encoderKbps") or 0))


def fps_low(video) -> bool:
    """The camera gives clearly fewer frames than it was set to (its agent said so after 3 s; agents from 2026-12-10)."""
    return bool(video.get("fpsReason")) and video.get("realFps") is not None and bool(video.get("wantFps"))


FPS_WHY = {
    "sensor-fixing": "сенсор сповільнився — камера сама повертає його частоту",
    "sensor-stuck": "сенсор сповільнився — допоможе оновлення прошивки камери або її перезапуск на землі",
    "encoder": "кодер віддає менше кадрів — камера перепідключає його",
}


def fps_note(video) -> str:
    """«камера дає 5 к/с замість 30: сенсор сповільнився — …»; "" while the frames are as set (or not known)."""
    if not fps_low(video):
        return ""
    head = f"камера дає {round(video['realFps'])} к/с замість {video['wantFps']}"
    why = FPS_WHY.get(video["fpsReason"], "")
    return f"{head}: {why}" if why else head


def fps_brief(video) -> str:
    """For the flight bar, ≤26 characters: «камера: 5 к/с замість 30»."""
    return f"камера: {round(video['realFps'])} к/с замість {video['wantFps']}" if fps_low(video) else ""


def mbps(kbps) -> str:
    value = round(int(kbps) / 1024, 1)
    return (f"{value:g}").replace(".", ",")
