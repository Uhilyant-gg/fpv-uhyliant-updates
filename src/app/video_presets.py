"""Video presets of the station. Keys 1 and 2 are «Авто 1» and «Авто 2» (owner 2026-12-17: two automatic modes, each
with its own bitrate limits); eight steps on the keys 3…0 go from the weakest link (3) up.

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

import math
import time
import zlib
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import video_fec
from json_store import read_json_dict, write_json_atomic

AUTO_KEY = "1"
AUTO2_KEY = "2"
AUTO_KEYS = (AUTO_KEY, AUTO2_KEY)
KEYS = ("3", "4", "5", "6", "7", "8", "9", "0")
SIZES = ("640x360", "960x540", "1280x720", "1920x1080")
FPS = (10, 15, 30, 60)  # 90/120 gone (owner 2026-12-10): an old preset with more frames reads as 60
FLIGHT_SIZE = "1280x720"  # the picture the station's presets keep in flight (owner, 2026-12-02)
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
# (owner's measurements), so the ladder stops at 6.
# The same ladder for both cameras (owner 2026-12-17: «Авто 1 · Авто 2 · 0,1 · 0,2 · 0,3 · 0,6 · 1 · 1,9 · 3,4 · 6
# Мбіт/с», steps «у рази»; before it seven steps on the keys 2…8): eight steps on the keys 3…0. Kbit/s as the encoder
# counts them (1024 bits), so each shows as the owner's figure. Camera 2's steps are the same bitrates with its own
# frames and picture (second_presets.py, the camera's uh_usbdev.c). Frames by FPS_FOR_KBPS, so 60 only from 4 Mbit/s.
LADDER_KBPS = (100, 200, 300, 600, 1024, 1946, 3482, 6144)
LADDER_VERSION = 4  # the station's presets file holds this; an older one gets the new ladder once (dev only)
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


def top_fps(fps) -> int:
    """Frames a second as the presets take them: an old 90 or 120 is 60 now (owner 2026-12-10)."""
    return min(int(fps), FLIGHT_TOP_FPS)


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


def mbps(kbps) -> str:
    value = round(int(kbps) / 1024, 1)
    return (f"{value:g}").replace(".", ",")


def step_name(kbps) -> str:
    """A step is named by its bitrate (owner 2026-12-17: no «Мінімум … Максимум»): «0,1 Мбіт/с»."""
    return f"{mbps(kbps)} Мбіт/с"


# «Якість» of a preset: VMAF in motion at 720p from the quality bench (tools/video_bench/REPORT_UA.md, 8 real FPV scenes,
# x265 as the camera; shared note low-bitrate-100k-bench.md for 100 and 200 kbit/s at max QP 51), each point at the
# frames FPS_FOR_KBPS gives there (≤30): 100 · 10, 200 · 15, from 512 · 30. Between points by log(bitrate); above the
# last one with its slope (≈13 a doubling). More frames than the point's cost ≈3.7 per doubling (the bench's 60 vs 30
# at the same bitrate), fewer give as much back. «Плавність» = how often a new picture comes (5…60 frames, log).
QUALITY_POINTS = ((100, 34.7), (200, 41.8), (512, 41.4), (1024, 55.5), (2048, 70.0), (3072, 77.7))
QUALITY_PER_FPS_DOUBLING = 3.7


def quality_of(kbps, fps) -> int:
    """0…100: how clean the picture stays in motion (the bench's VMAF), for the «якість» bar."""
    kbps = max(MIN_KBPS, int(kbps))
    points = QUALITY_POINTS
    if kbps <= points[0][0]:
        value = points[0][1]
    else:
        lo, hi = next(((a, b) for a, b in zip(points, points[1:]) if kbps <= b[0]), (points[-2], points[-1]))
        span = math.log2(hi[0] / lo[0])
        value = lo[1] + (hi[1] - lo[1]) * math.log2(kbps / lo[0]) / span
    ref = min(30, fps_for_kbps(kbps) or 30)
    value -= QUALITY_PER_FPS_DOUBLING * math.log2(max(1, int(fps)) / ref)
    return int(round(max(0.0, min(95.0, value))))


def smoothness_of(fps) -> int:
    """0…100: 5 frames a second = 0, 60 = 100 (log): 10 → 28, 15 → 44, 30 → 72, 60 → 100."""
    fps = max(5, min(FLIGHT_TOP_FPS, int(fps)))
    return int(round(100 * math.log2(fps / 5) / math.log2(FLIGHT_TOP_FPS / 5)))


def compare_hint(preset: dict, below: dict | None, below_key: str) -> str:
    """The row's hover hint in plain words: what it gives against the preset one step lower."""
    fps, kbps = int(preset["fps"]), int(preset["bitrateKbps"])
    hold = round(1000 / fps)
    if below is None:
        return (
            f"Найменше навантаження на канал: тримається навіть на дуже поганому зв’язку, але картинка «мильна», "
            f"а новий кадр — раз на {hold} мс ({fps} к/с)."
        )
    q, q0 = quality_of(kbps, fps), quality_of(below["bitrateKbps"], below["fps"])
    parts = []
    if q - q0 >= 3:
        parts.append(f"чіткіше за {below_key}")
    elif q0 - q >= 3:
        parts.append(f"мильніше за {below_key}")
    else:
        parts.append(f"так само чітко, як {below_key}")
    if fps > int(below["fps"]):
        parts.append(f"плавніше ({below['fps']} → {fps} к/с)")
    elif fps < int(below["fps"]):
        parts.append(f"ривкіше ({below['fps']} → {fps} к/с)")
    head = ", ".join(parts)
    head = head[0].upper() + head[1:]
    if kbps > int(below["bitrateKbps"]):
        more = round(100 * (kbps / int(below["bitrateKbps"]) - 1))
        return f"{head}, але потрібно на {more} % більше каналу: при втратах картинка сиплеться швидше."
    return head + "."


# «Авто» is a mode of its own, not a choice among the presets (owner, 2026-12-03): the station moves the
# bitrate, the frames and the full-frame interval of each stream by itself, within the pilot's limits, to
# keep the ping to the drone under the target. The picture size never changes in it (no pause). Two such modes (owner
# 2026-12-17): «Авто 1» and «Авто 2», each with its own settings — bitrates, ping, reaction, loss protection (owner:
# «налаштування не мають бути спільні для обох авто»).
AUTO_LIMIT_DEFAULTS = {
    "maxKbps": 6144,
    "minKbps": 100,  # owner 2026-12-09 «А»: down to 100 kbit/s at 10 frames (FPS_FOR_KBPS)
    "maxDelayMs": 150,
    "reaction": "normal",
    # «Захист від втрат» in the «Авто» mode (owner, «Тести 2.0.51»): the same choice as in every preset.
    "fec": "auto",
}
# «Авто 2»: its own bitrates (owner 2026-12-17: 0,1…1,2 Мбіт/с by default, e.g. for a second stream).
AUTO2_KBPS_DEFAULTS = {"minKbps": 100, "maxKbps": 1229}
AUTO_KBPS_DEFAULTS = {1: {k: AUTO_LIMIT_DEFAULTS[k] for k in ("minKbps", "maxKbps")}, 2: AUTO2_KBPS_DEFAULTS}
# The choices of the limits in «Відеопотоки» (both cameras): the ladder's steps, «Авто 2»'s 1,2 and 8 / 12 Мбіт/с.
AUTO_LIMIT_CHOICES = tuple(sorted({*LADDER_KBPS, AUTO2_KBPS_DEFAULTS["maxKbps"], 8192, 12288}))
AUTO_KBPS_RANGE = (100, 12288)  # owner, 2026-12-03: the lowest bitrate may be 100 kbit/s
AUTO_DELAY_RANGE = (30, 1000)
# Where the limits of «Авто» and the station's presets are kept in the presets file: not camera ids.
STATION_LIMITS = "_autoLimits"
STATION_LIMITS2 = "_autoLimits2"  # «Авто 2»'s own settings
STATION_SLOTS = "_slots"
STATION_LADDER = "_ladder"  # the version of the station's own ladder the slots were last reset to
STATION_KEYS = (STATION_LIMITS, STATION_LIMITS2, STATION_SLOTS, STATION_LADDER)
REACTIONS = ("slow", "normal", "fast")


def _rate_text(kbps) -> str:
    return f"{mbps(kbps)} Мбіт/с" if kbps >= 1024 else f"{kbps} кбіт/с"


def with_fps(limits: dict) -> dict:
    """«Авто»'s frame limits follow its bitrate limits (FPS_FOR_KBPS; owner 2026-12-10: no frame sliders any more)."""
    limits["minKbps"] = min(limits["minKbps"], limits["maxKbps"])
    limits["minFps"] = fps_for_kbps(limits["minKbps"]) or FLIGHT_TOP_FPS
    limits["maxFps"] = fps_for_kbps(limits["maxKbps"]) or FLIGHT_TOP_FPS
    return limits


def link_limits(limits: dict, key: str) -> dict:
    """«Авто»'s limits after ``key`` was moved: a lower bitrate limit moved over the upper one takes it along, and the
    other way round; the frames follow the bitrates."""
    if limits["minKbps"] > limits["maxKbps"]:
        if key == "minKbps":
            limits["maxKbps"] = limits["minKbps"]
        else:
            limits["minKbps"] = limits["maxKbps"]
    return with_fps(limits)


def auto_name(mode) -> str:
    return "Авто 2" if mode == 2 else "Авто 1"


def mode_of_key(key) -> int:
    """«1» → 1, «2» → 2 (the two «Авто»), anything else 0."""
    return AUTO_KEYS.index(key) + 1 if key in AUTO_KEYS else 0


def range_text(limits: dict) -> str:
    """«0,1…6 Мбіт/с» for a menu row."""
    return f"{mbps(limits['minKbps'])}…{mbps(limits['maxKbps'])} Мбіт/с"


def validate_limit(key, value):
    if key in ("maxKbps", "minKbps") and AUTO_KBPS_RANGE[0] <= int(value) <= AUTO_KBPS_RANGE[1]:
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
    for key, kbps in zip(KEYS, LADDER_KBPS):
        ladder[key] = {
            "name": step_name(kbps),
            "size": FLIGHT_SIZE,
            "fps": fps_for_kbps(kbps) or FLIGHT_TOP_FPS,
            "bitrateKbps": kbps,
            "fec": "auto",
            "auto": True,
        }
    return ladder


DEFAULTS = build_ladder()

MESSAGES = {
    "applied": "Пресет {key} · {name} застосовано в камері",
    "bitrate": "Бітрейт {mbps} Мбіт/с застосовано в камері",
    "busy": "Камера ще застосовує попередню зміну",
    "no-camera": "Камеру не вибрано",
    "failed": "Камера не прийняла зміну. Спробуйте ще раз",
    "old-agent": "Прошивка камери застаріла: пресети не перемикаються, поки станція її не оновить (на землі, сама)",
    "waiting": "Прошивка камери ще не відповідає: пресет застосується, щойно відповість",
    "stuck": "Пресет не застосовано: прошивка камери не відповідає станції",
    "empty": "Цей слот порожній. Задайте пресет у налаштуваннях пресетів відео.",
    "invalid": "Перевірте значення пресета",
    "fps-bitrate": "{fps} к/с потребують щонайменше {need} — підніміть бітрейт або зменшіть кадри",
}


def validate(preset) -> dict:
    """A clean preset, or ValueError. Names are free text; numbers only from the allowed sets."""
    if not isinstance(preset, dict):
        raise ValueError("preset")
    name = str(preset.get("name", "")).strip()[:30]
    size = preset.get("size")
    fps = top_fps(preset.get("fps", 0))
    kbps = int(preset.get("bitrateKbps", 0))
    if not name or size not in SIZES or fps not in FPS or not MIN_KBPS <= kbps <= MAX_KBPS or not fps_fits(kbps, fps):
        raise ValueError("preset")
    clean = {"name": name, "size": size, "fps": fps, "bitrateKbps": kbps}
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


# The presets' numbers on the camera (agent protocol, status request): 1 «Авто» (both «Авто 1» and «Авто 2»: the table
# carries the limits of the one chosen), 3…10 the keys 3…9 and 0, 11 the pilot's own values (setNow, − / +).
NUMBER_AUTO = 1
NUMBER_OWN = 11


def number_of(key) -> int:
    """The number of a preset key in the camera's table: "3"…"9" → 3…9, "0" → 10."""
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
    # The station heard but no figures (uhagent.c AU_QUIET_WAIT): the camera steps down by itself, never stops video.
    8: "відео не доходить до станції — камера знижує крок за кроком",
    9: "станція не надсилає дані про канал — камера знижує крок за кроком",
    # The USB device's second stream gives way first on a weak link (owner decision A, uhagent.c th_level).
    10: "канал гірший — спершу знижено друге відео (USB), основне без змін",
    11: "канал добрий — друге відео (USB) повертається",
    # The last step (owner 2026-12-16, uhagent.c AU_PAUSE_AFTER): the telemetry and the controls go last.
    12: "канал не тримає й найнижчого бітрейту — основне відео на 2 с на паузі, щоб пройшли дані польотника й керування",
    # Audit 2.1.37 Є (uhagent.c AU_HOLD_FIRST): a rate that failed lately is tried again only after a clean wait.
    13: "канал добрий, але трохи вище нещодавно не тримав — камера чекає, щоб якість не стрибала",
}
# The camera eases the video for its chip's heat (uhagent.c heat_cap, the agent's «uh_heat» level), whatever «Авто» says.
HEAT_TEXT = {1: "камера гаряча — бітрейт −25 %, до 30 к/с", 2: "камера дуже гаряча — бітрейт −50 %, до 30 к/с"}


def heat_text(video: dict) -> str:
    """Why the camera itself holds the video lower than asked: its heat (the USB camera's composed picture and its
    30-fps cap are gone, owner 2026-12-16)."""
    try:
        return HEAT_TEXT.get(int(video.get("heatLevel") or 0), "")
    except (TypeError, ValueError):
        return ""


APPLY_WAIT_S = 4.0  # the camera shows the chosen preset within this, else «Камера не прийняла зміну»


def link_loss(loss_pct, packets, second_pct, second_sent) -> float:
    """The link's loss (%) by both cameras' packets: camera 1's loss and the packets that came, camera 2's loss and the
    packets it is of (0 = it does not come). With camera 2 on the full screen camera 1 may send only about 15 packets a
    second, too few to show an overload in time (third review of PR 965)."""
    loss, second = float(loss_pct or 0), float(second_pct or 0)
    sent = float(packets or 0) / (1 - loss / 100) if loss < 100 else 0.0
    total = sent + (second_sent or 0)
    return round((loss * sent + second * second_sent) / total, 1) if second_sent and total else loss


def why_text(why: int, report: dict) -> str:
    """The agent's «why» bits with the station's own figures of that second."""
    parts = []
    if why & 1:
        ping = report.get("latencyMs")
        parts.append(f"пінг {round(float(ping))} мс" if ping is not None else "пінг")
    if why & 2:
        parts.append(f"втрати {float(report.get('linkLossPct', report.get('lossPct')) or 0):g}%")
    if why & 4:
        parts.append(f"нерівність {round(float(report.get('jitterMs') or 0))} мс")
    return ", ".join(parts) or "канал гірший"


FPS_AFTER_RESUME_S = 2.0  # the camera's fps count is ignored this long after its video resumes
PING_AFTER_PAUSE_S = 6.0  # see VideoPresetsRuntime.agent_report
# A camera up less than this whose video has shown no picture since it started: the station waits for its first full
# frame, the link is not measured yet (see VideoPresetsRuntime.agent_report).
BOOT_FIGURES_S = 120.0
SAME_BOOT_S = 10.0  # boot times this close are one boot
MESSAGE_FADE_MS = 3000  # a good news line goes away by itself (owner 2026-12-10); errors stay until the next action

# What the link carries, from the station's own figures of the last seconds in flight (observe: what came in and how
# much was lost). Seconds that lost ≥ LOSS_FULL_PCT tell the ceiling (what still came through); clean seconds
# (< LOSS_CLEAN_PCT) prove at least what they carried. A ceiling below a proven rate = random losses, no ceiling.
LINK_WINDOW_S = 30.0
LINK_FRESH_S = 5.0
LOSS_FULL_PCT = 2.0
LOSS_CLEAN_PCT = 1.0
FULL_SECONDS = 2  # this many lossy seconds before a ceiling is believed
FIT_SHARE = 0.8  # «радимо»: a preset that leaves a fifth of the ceiling spare
PROVEN_SLACK = 1.15  # with no ceiling: what came in may sit a little under the set bitrate


class LinkEstimate:
    """The link's capacity as the station measured it (no test traffic: the video itself)."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._seconds: list[tuple[float, int, float]] = []

    def add(self, sample: dict):
        now = self._clock()
        self._seconds = [s for s in self._seconds if now - s[0] <= LINK_WINDOW_S]
        if sample.get("lost"):
            self._seconds.append((now, 0, 100.0))
            return
        kbps = int(sample.get("kbps") or 0)
        if kbps > 0:
            self._seconds.append((now, kbps, float(sample.get("lossPct") or 0)))

    def state(self) -> dict:
        """{"ceiling": kbps or 0, "proven": kbps or 0, "lossPct", "fresh"}."""
        now = self._clock()
        recent = [s for s in self._seconds if now - s[0] <= LINK_WINDOW_S]
        fresh = bool(recent) and now - recent[-1][0] <= LINK_FRESH_S
        if not fresh:
            return {"fresh": False, "ceiling": 0, "proven": 0, "lossPct": 0.0}
        clean = [k for _, k, loss in recent if k and loss < LOSS_CLEAN_PCT]
        full = sorted(k for _, k, loss in recent if k and loss >= LOSS_FULL_PCT)
        proven = max(clean, default=0)
        ceiling = full[len(full) // 2] if len(full) >= FULL_SECONDS else 0
        if ceiling and proven > ceiling:
            ceiling = 0  # the link carried more without losses: these were random, not a full link
        return {"fresh": True, "ceiling": ceiling, "proven": proven, "lossPct": recent[-1][2]}


def link_marks(slots: dict, link: dict) -> tuple[set, str]:
    """The presets the link cannot carry now and the best one that fits («радимо»), by the station's measurement.
    Never switches anything (owner: the pilot's choice stays)."""
    if not link.get("fresh"):
        return set(), ""
    ceiling, proven = link.get("ceiling") or 0, link.get("proven") or 0
    if ceiling:
        over = {k for k, p in slots.items() if p["bitrateKbps"] > ceiling}
        fits = [k for k, p in slots.items() if p["bitrateKbps"] <= ceiling * FIT_SHARE]
    elif proven:
        over = set()
        fits = [k for k, p in slots.items() if p["bitrateKbps"] <= proven * PROVEN_SLACK]
    else:
        return set(), ""
    best = max(fits, key=lambda k: (slots[k]["bitrateKbps"], slots[k]["fps"]), default="")
    return over, best


def link_text(link: dict) -> str:
    """«канал тягне ~3 Мбіт/с, втрат 0 %» / «канал пропускає щонайменше …» / "" before any figure."""
    if not link.get("fresh"):
        return ""
    loss = f"втрат {float(link.get('lossPct') or 0):g} %".replace(".", ",")
    if link.get("ceiling"):
        return f"канал тягне ~{_rate_text(link['ceiling'])}, {loss}"
    if link.get("proven"):
        return f"канал пропускає щонайменше {_rate_text(link['proven'])}, {loss}"
    return loss


class VideoPresetStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        return read_json_dict(self.path)

    def save(self, data: dict):
        write_json_atomic(self.path, data)


def read_only_why(agent, device_id) -> str:
    """Why this station may not change the camera now ("" = it may): another station of the group flies it."""
    reads_only = getattr(agent, "reads_only", None)
    try:
        if not device_id or not callable(reads_only) or not reads_only(device_id):
            return ""
        return str(agent.readOnlyWhy or "")
    except Exception:  # noqa: BLE001 - an agent stand-in without these
        return ""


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
        self._paused_at = -1e18  # the last second the video was lost or held (observe)
        self._boot_shown = None  # the camera's boot (station clock) since which its video showed a picture
        self._fps_paused = False  # the camera's video is paused on the home screen (its fps count means nothing)
        self._fps_resumed_at = -1e18  # when that pause ended
        self._link = LinkEstimate(self._clock)
        self._fade = QTimer(self)
        self._fade.setSingleShot(True)
        self._fade.setInterval(MESSAGE_FADE_MS)
        self._fade.timeout.connect(self._fade_now)
        self._pending = None  # {"number", "text", "at"}: a choice the camera has not shown yet
        self._seen = None  # what the camera held at the last look (changed is emitted only on a change)
        self._table_id = None  # the table last given to the agent («Авто 1» / «Авто 2» swap its limits)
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
        if not isinstance(slots, dict) or self._data.get(STATION_LADDER) != LADDER_VERSION:
            # No slots yet, or slots of an older ladder: the station's new defaults for everyone (dev only, no
            # migration: owner 2026-12-10, nine even steps).
            slots = self._data[STATION_SLOTS] = {k: dict(v) for k, v in DEFAULTS.items()}
            self._data[STATION_LADDER] = LADDER_VERSION
        for key, preset in list(slots.items()):
            if isinstance(preset, dict) and preset.get("auto") and key in DEFAULTS:
                slots[key] = dict(DEFAULTS[key])
            elif isinstance(preset, dict):
                preset.pop("gopS", None)  # the full-frame interval is gone (the camera's intra refresh)
                try:
                    preset["fps"] = top_fps(preset.get("fps", 30))
                except (TypeError, ValueError):
                    preset["fps"] = 30
        return slots

    def _push_table(self):
        """The presets and the limits of «Авто» go to the camera (the agent sends them when the camera holds another
        table: at its start, after an edit)."""
        clean = {k: self._preset(k) for k in KEYS}
        text, table_id = table_text({k: v for k, v in clean.items() if v}, self._active_limits())
        setter = getattr(self._agent, "set_presets_table", None)
        if callable(setter) and table_id != self._table_id:
            self._table_id = table_id
            setter(text, table_id)

    def _push(self):
        """The active camera's choice goes with every status request (a lost one changes nothing)."""
        setter = getattr(self._agent, "set_video", None)
        if not callable(setter):
            return
        self._push_table()  # the active camera's «Авто 1» / «Авто 2» limits ride in the table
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
            want = {"number": NUMBER_OWN, "own": (int(own["bitrateKbps"]), top_fps(own["fps"]), w, h)}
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
        state = dict(state or {})
        if "realFps" in state and self._fps_untrusted():
            state.pop("realFps")
        return state

    def _fps_untrusted(self) -> bool:
        """The camera's frame count is not the stream's while its video is paused on the home screen (≈5 к/с then) and
        for FPS_AFTER_RESUME_S after it goes again (the count still covers the paused seconds): 2.1.36 bench, every
        flight journal began with «Авто 1 · 5 к/с» while the real rate was 30."""
        paused_for = getattr(self._agent, "video_paused", None)
        try:
            paused = bool(paused_for(self._device_id())) if callable(paused_for) else False
        except Exception:
            paused = False
        now = self._clock()
        if paused:
            self._fps_paused = True
            return True
        if self._fps_paused:
            self._fps_paused = False
            self._fps_resumed_at = now
        return now - self._fps_resumed_at < FPS_AFTER_RESUME_S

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
        text = ", ".join(x for x in (text, heat_text(video)) if x)
        if not text:
            return ""
        trend = video.get("trend")
        head = f"{'нижче' if trend == 'down' else 'вище' if trend == 'up' else 'тримаю'}, {self._brief(video)}"
        return f"{head} — {text}"

    @staticmethod
    def _brief(video):
        text = f"{mbps(real_kbps(video))} Мбіт/с"
        fps = given_fps(video) or video.get("fps")  # the frames the camera really gives, else what it holds
        return text + (f" · {fps} к/с" if fps else "")

    @Property("QVariantList", notify=changed)
    def slots(self):
        """The nine presets with what the window shows of each: «якість» and «плавність» (the bench), a hint against
        the step below, «канал не витягне» / «радимо» (the station's measurement), and for the chosen one what comes in."""
        filled = {k: p for k in KEYS if (p := self._preset(k)) is not None}
        over, best = link_marks(filled, self._link.state())
        active = self.activeKey if not self.auto else ""
        rows, below, below_key = [], None, ""
        for key in KEYS:
            preset = filled.get(key)
            row = {"key": key, "empty": preset is None, **(preset or {})}
            if preset:
                row.update(
                    quality=quality_of(preset["bitrateKbps"], preset["fps"]),
                    smooth=smoothness_of(preset["fps"]),
                    hint=compare_hint(preset, below, below_key),
                    fit="over" if key in over else "best" if key == best else "",
                    real=self._real_line() if key == active else "",
                )
                below, below_key = preset, key
            rows.append(row)
        return rows

    def _real_line(self) -> str:
        """«надходить 1,9 Мбіт/с · 30 к/с»: what really comes from the camera (the station's count; the frames the
        camera delivers when its agent reads them)."""
        if not self._link.state()["fresh"]:
            return ""
        kbps = int(self._report.get("kbps") or 0)
        video = self._video()
        fps = video.get("realFps")
        if fps is None:
            fps = self._report.get("fps")
        parts = [f"{mbps(kbps)} Мбіт/с" if kbps >= 1024 else f"{kbps} кбіт/с"] if kbps else []
        if fps:
            parts.append(f"{round(float(fps))} к/с")
        return "надходить " + " · ".join(parts) if parts else ""

    @Property("QVariantMap", notify=changed)
    def autoCard(self):
        """The «Авто» card: {on, head, why, limits, link}. «Авто → 2 Мбіт/с · 30 к/с» and why: the camera's own reason
        and the station's figures of the link."""
        link = link_text(self._link.state())
        limits = self._active_limits()
        name = auto_name(self.autoMode)
        span = f"{_rate_text(limits['minKbps'])} … {_rate_text(limits['maxKbps'])} · пінг ≤ {limits['maxDelayMs']} мс"
        out = {"on": self.auto, "limits": span, "link": link, "head": "", "why": ""}
        if not self._device_id():
            out["head"] = "Камеру не вибрано"
            return out
        if not self.auto:
            key = self.activeKey
            preset = self._preset(key) if key else None
            out["head"] = "Авто вимкнено"
            out["why"] = (
                f"зараз пресет {key} «{preset['name']}»" if preset else "увімкніть — камера сама підбере бітрейт"
            )
            return out
        video = self._video()
        if video.get("number") != NUMBER_AUTO or not video.get("bitrateKbps"):
            out["head"] = f"{name} → чекаю відповіді камери"
            out["why"] = link
            return out
        out["head"] = f"{name} → " + self._brief(video)
        template = AUTO_REASONS.get(int(video.get("reason") or 0), "")
        reason = template.format(why=why_text(int(video.get("why") or 0), self._report))
        out["why"] = ", ".join(x for x in (reason if reason != AUTO_REASONS[1] else "", heat_text(video), link) if x)
        return out

    @Property("QVariantMap", notify=changed)
    def linkNow(self):
        """The station's measurement of the link for the window: {fresh, text}."""
        state = self._link.state()
        return {"fresh": state["fresh"], "text": link_text(state)}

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
        name = auto_name(self.autoMode)
        if self.auto and video.get("number") == NUMBER_AUTO and video.get("bitrateKbps"):
            return f"{name} · " + self._brief(video)
        key = self.activeKey
        preset = self._preset(key) if key else None
        if preset is None or self.auto:
            return f"{name} · як у камері" if self.auto else "Як у камері"
        kbps = self.bitrateKbps or preset["bitrateKbps"]
        mark = "*" if kbps != preset["bitrateKbps"] else ""
        if preset["name"] == step_name(preset["bitrateKbps"]):
            text = f"{key} · {mbps(kbps)} Мбіт/с{mark}"  # a step: named by its bitrate
        else:
            text = f"{key} · {preset['name']}{mark} · {mbps(kbps)} Мбіт/с"
        real = real_kbps(video) if video.get("known") and video.get("number") == number_of(key) else 0
        if real > kbps:  # the camera cannot go this low: say what it really sends
            text += f" (камера шле {mbps(real)} Мбіт/с)"
        given = given_fps(video) if video.get("number") == number_of(key) else 0
        if fps_low(video) or (given and fps_differs(given, preset["fps"])):
            text += f" · {given or round(video['realFps'])} к/с"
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

    @Property(int, notify=changed)
    def autoMode(self):
        """Which «Авто» the active camera has (or would have): 1 or 2."""
        return 2 if self._device_id() and self._camera().get("autoMode") == 2 else 1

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
        return with_fps(out)

    def _limits_of(self, mode: int) -> dict:
        """«Авто 1» or «Авто 2»: each its own settings (bitrates, ping, reaction, loss protection)."""
        if mode != 2:
            return self._limits()
        saved = self._data.get(STATION_LIMITS2) or {}
        out = {**AUTO_LIMIT_DEFAULTS, **AUTO2_KBPS_DEFAULTS}
        for key, value in saved.items():
            try:
                out[key] = validate_limit(key, value)
            except (KeyError, ValueError, TypeError):
                pass  # a bad value
        out["minKbps"] = min(out["minKbps"], out["maxKbps"])
        return with_fps(out)

    @Property("QVariantMap", notify=changed)
    def autoLimitsAll(self):
        """«Відеопотоки»: «Авто 1» and «Авто 2»'s own settings, {"1": {…}, "2": {…}}."""
        return {str(m): self._limits_of(m) for m in (1, 2)}

    @Slot(int, str, "QVariant", result=bool)
    def setAutoSetting(self, mode, key, value):
        """One setting of «Авто 1» / «Авто 2» (the same for every drone and camera); sent to the camera at once."""
        if mode == 1:
            return self.setAutoLimit(key, value)
        if mode != 2:
            return False
        try:
            value = validate_limit(key, value)
        except (KeyError, ValueError, TypeError):
            return False
        limits = link_limits({**self._limits_of(2), key: value}, key)
        self._data[STATION_LIMITS2] = {k: limits[k] for k in AUTO_LIMIT_DEFAULTS}
        self._store.save(self._data)
        self._push_table()
        self.changed.emit()
        return True

    def _active_limits(self) -> dict:
        return self._limits_of(self.autoMode)

    def auto_kbps(self, mode: int) -> dict:
        """«Авто 1» / «Авто 2»'s bitrates, {minKbps, maxKbps}: the station's, the same for every camera (owner
        2026-12-17: «пресети відео не прив'язані до дронів чи до камер»; second_presets sends them to camera 2)."""
        limits = self._limits_of(mode)
        return {k: limits[k] for k in ("minKbps", "maxKbps")}

    @Property("QVariantMap", notify=changed)
    def autoKbpsAll(self):
        """«Відеопотоки»: «Авто 1» and «Авто 2»'s bitrates, {"1": {minKbps, maxKbps}, "2": …}."""
        return {str(m): self.auto_kbps(m) for m in (1, 2)}

    @Property("QVariantList", constant=True)
    def autoLimitChoices(self):
        return list(AUTO_LIMIT_CHOICES)

    @Slot(int, str, int, result=bool)
    def setAutoKbps(self, mode, key, value):
        """One bitrate limit of «Авто 1» / «Авто 2» (for every camera); the other one of the pair moves along when it
        would cross."""
        if mode not in (1, 2) or key not in ("minKbps", "maxKbps"):
            return False
        return self.setAutoSetting(mode, key, value)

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
            "delayMs": list(AUTO_DELAY_RANGE),
            "reactions": list(REACTIONS),
        }

    @Slot("QVariantMap")
    def observe(self, sample):
        """Once a second in flight: how the link behaves (only the station sees it). The figures go to the camera with
        the status requests; «Авто» on the camera decides by them."""
        self._report = dict(sample)
        self._link.add(self._report)
        setter = getattr(self._agent, "set_video_report", None)
        if callable(setter):
            setter(self.agent_report(self._report))
        self.changed.emit()

    def agent_report(self, sample: dict) -> dict:
        """The figures «Авто» on the camera decides by. A ping measured across an outage (a Starlink handover: the
        video paused or was lost) tells the outage, not the link: 1007 ms for 5 s after a 1-s gap on the owner's drone
        (2026-12-11), and «Авто» stepped down for it. So for PING_AFTER_PAUSE_S after the video paused the ping goes
        as unknown (the losses still count; the camera itself forgives a short episode, uhagent.c AU_SHORT_BAD)."""
        now = self._clock()
        if self._first_frame_awaited(sample, now):
            # Bench 2.1.36 row 16: after an in-flight camera reboot the station waited ~6 s for the first full frame
            # and said «lost»; «Авто» on the camera took it for a link that does not carry and went 0,6 → 0,3 Мбіт/с
            # («відео не доходить до станції»). No figures until the first picture: the camera's «Авто» waits.
            return {}
        if sample.get("lost") or sample.get("held"):
            self._paused_at = now
        if "linkLossPct" in sample:
            sample = {**sample, "lossPct": sample["linkLossPct"]}  # both cameras' (link_loss)
        if now - self._paused_at < PING_AFTER_PAUSE_S and sample.get("latencyMs") is not None:
            return {**sample, "latencyMs": None}
        return sample

    def _first_frame_awaited(self, sample: dict, now: float) -> bool:
        """The camera started a moment ago (its agent's uptime) and its video has shown no picture since: the station
        still waits for the first full frame. Any drone: no agent figures (another firmware) = never waiting."""
        report_for = getattr(self._agent, "report_for", None)
        try:
            report = report_for(self._device_id()) if callable(report_for) else None
        except Exception:  # noqa: BLE001 - «Авто»'s figures never stop on an agent question
            report = None
        uptime = report.get("uptimeS") if isinstance(report, dict) else None
        if not isinstance(uptime, (int, float)) or uptime >= BOOT_FIGURES_S:
            return False
        boot = now - uptime
        if not sample.get("lost") and (sample.get("fps") or 0) > 0:
            self._boot_shown = boot  # a picture on this boot: the figures tell the link from now on
            return False
        return self._boot_shown is None or abs(boot - self._boot_shown) > SAME_BOOT_S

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
                "reason": ", ".join(
                    x
                    for x in (
                        template.format(why=why_text(int(video.get("why") or 0), self._report)),
                        heat_text(video),
                        "але камера шле замало даних, картинка груба" if self._report.get("starved") else "",
                    )
                    if x
                ),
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
        if ok and text:
            self._fade.start()
        else:
            self._fade.stop()
        self.changed.emit()

    def _fade_now(self):
        if self._ok and self._message:
            self._message = ""
            self.changed.emit()

    def _ready(self) -> bool:
        """The camera can take a preset by its number: its agent answers and keeps the presets (Uhiles)."""
        if not self._device_id():
            self._say(MESSAGES["no-camera"], False)
            return False
        why = read_only_why(self._agent, self._device_id())
        if why:
            # Another station of the group flies this camera (owner 2026-12-11): its agent takes no preset from here.
            self._say(why, False)
            return False
        video = self._video()
        if video and not video.get("presets"):
            self._say(MESSAGES["old-agent"], False)
            return False
        return True

    def _chosen(self, number, text, kbps=0):
        """The choice is sent; the camera confirms it by showing it in its status."""
        stuck = getattr(self._agent, "stuck_for", None)
        if not self._video() and callable(stuck) and stuck(self._device_id()):
            # The agent left from before the station's restart, with no key the station knows (2.1.15): nothing it is
            # sent reaches the camera; said plainly, kept as the choice for when the camera has been restarted.
            self._say(MESSAGES["stuck"], False)
            self._pending = None
            return True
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
            return self._active_limits()["fec"]  # «Авто 1» / «Авто 2»: its own choice, kept with its limits
        key = self.activeKey
        preset = self._preset(key) if key else None
        return (preset or {}).get("fec", "auto")

    @Property("QVariantList", constant=True)
    def fecChoices(self):
        return [{"value": m, "label": video_fec.MODE_LABELS[m]} for m in video_fec.MODES]

    @Slot(str, result=bool)
    def choose(self, key):
        """A key or a click by the pilot. 1 / 2 turn «Авто 1» / «Авто 2» on; any preset key turns it off."""
        mode = mode_of_key(key)
        if mode:
            if not self._ready():
                return False
            camera = self._camera()
            camera["auto"] = True
            camera["autoMode"] = mode
            camera.pop("own", None)
            self._save_camera(camera)
            limits = self._limits_of(mode)
            return self._chosen(
                NUMBER_AUTO, f"{auto_name(mode)}: камера сама регулює бітрейт у межах {range_text(limits)}"
            )
        return self.apply(key)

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
    def notAppliedFor(self, channel):
        """Why the camera does not hold the preset the bar names, "" when it does (or nothing is chosen). Owner's drone
        2026-12-11: «Мінімум» on the bar while the camera sent 6,3 Мбіт/с · 30 к/с — its agent did not answer."""
        return self._on(channel, self._not_applied) or ""

    def _not_applied(self) -> str:
        if not self._device_id():
            return ""
        key = self.activeKey if not self.auto else ""
        if not self.auto and (not key or self._preset(key) is None):
            return ""  # «Як у камері»: nothing to apply
        video = self._video()
        if not video:
            return "камера не відповідає — пресет не застосовано"
        if video.get("presets") is False or self._pending is not None or not video.get("known"):
            return ""
        number = video.get("number")
        wanted = NUMBER_AUTO if self.auto else number_of(key)
        if number not in (wanted, NUMBER_OWN):
            return "камера тримає інший пресет"
        return ""

    @Slot(int, result=str)
    def shortLabelFor(self, channel):
        """«Авто», a preset's name, or «Як у камері», for the stream's row on the flight bar."""
        return self._on(channel, self._short_label) or ""

    def _short_label(self):
        if not self._device_id():
            return ""
        if self.auto:
            return auto_name(self.autoMode)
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
            video = self._video()
            for k in KEYS:
                preset = self._preset(k)
                if preset is None:
                    continue
                active = k == self.activeKey and not self.auto
                given = given_fps(video) if active and video.get("number") == number_of(k) else 0
                out.append(
                    {
                        **_brief(preset),
                        "key": k,
                        "active": active,
                        # The frames the camera really gives for the preset in use, when they differ (the sensor's mode
                        # holds 30 for «Максимум — 60 к/с», bench 2026-12-11); 0 = as set.
                        "givenFps": given if given and fps_differs(given, preset["fps"]) else 0,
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
            # Why the camera itself holds less than the preset (its heat, the thermal picture in the stream): the bar's
            # hint says it for a fixed preset too, not only under «Авто» (owner's drone E3822A, 2.1.30 tests).
            return {
                **_brief(preset),
                "bitrateKbps": self.bitrateKbps or preset["bitrateKbps"],
                "heldWhy": heat_text(self._video()),
            }

        return dict(self._on(channel, want) or {})

    @Slot(int, result="QVariantMap")
    def autoLimitsFor(self, channel):
        return dict(self._on(channel, self._active_limits) or {})

    @Slot(int, result="QVariantList")
    def autoRowsFor(self, channel):
        """The menu's «Авто 1» and «Авто 2» rows: {key, title, details, chosen}."""

        def rows():
            on = self.auto
            out = []
            for mode, key in ((1, AUTO_KEY), (2, AUTO2_KEY)):
                limits = self._limits_of(mode)
                out.append(
                    {
                        "key": key,
                        "title": auto_name(mode),
                        "details": f"{range_text(limits)} · пінг до {limits['maxDelayMs']} мс",
                        "chosen": on and self.autoMode == mode,
                    }
                )
            return out

        return self._on(channel, rows) or []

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
            try:
                fps, kbps = top_fps(preset.get("fps") or 0), int(preset.get("bitrateKbps") or 0)
                short = MIN_KBPS <= kbps and not fps_fits(kbps, fps)
            except (TypeError, ValueError):
                short = False
            if short:
                need = kbps_for_fps(fps)
                self._say(MESSAGES["fps-bitrate"].format(fps=fps, need=_rate_text(need)), False)
            else:
                self._say(MESSAGES["invalid"], False)
            return False
        clean.pop("auto", None)  # edited by the pilot: the station leaves it as it is
        self._slots_map()[key] = clean
        self._store.save(self._data)
        self._push_table()
        self._say(f"Слот {key} збережено", True)
        return True

    @Slot(str, int, result=bool)
    def setStepKbps(self, key, kbps):
        """«Відеопотоки»: a step's bitrate changed (owner 2026-12-17: «клік — змінити»). The step is named by it; the
        frames follow it (FPS_FOR_KBPS), the picture stays the flight's; camera 2 takes the same bitrate with its own
        frames and picture."""
        if key not in KEYS:
            return False
        try:
            kbps = validate_limit("maxKbps", kbps)
        except (ValueError, TypeError):
            self._say(MESSAGES["invalid"], False)
            return False
        old = self._preset(key) or {}
        self._slots_map()[key] = {
            "name": step_name(kbps),
            "size": FLIGHT_SIZE,
            "fps": fps_for_kbps(kbps) or FLIGHT_TOP_FPS,
            "bitrateKbps": kbps,
            "fec": old.get("fec", "auto"),
        }
        self._store.save(self._data)
        self._push_table()
        self._push()
        self._say(f"Крок {key}: {step_name(kbps)}", True)
        return True

    @Property("QVariantList", notify=changed)
    def stepsKbps(self):
        """The steps' bitrates on the keys 3…0 (0 = an empty slot): camera 2 takes the same ones."""
        return [int((self._preset(k) or {}).get("bitrateKbps") or 0) for k in KEYS]

    @Slot(result=bool)
    def rebuildLadder(self):
        """Back to the station's own presets (edited ones are replaced too)."""
        self._data[STATION_SLOTS] = {k: dict(v) for k, v in build_ladder().items()}
        self._data[STATION_LADDER] = LADDER_VERSION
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


def real_kbps(video) -> int:
    """What the camera really sends for the video, from its agent's block: the pilot's bitrate, or the encoder's own
    when that is higher — Waybeam never runs below 1000 kbit/s (drone test 2026-12-09: «0,5 Мбіт/с», 1.0–1.2 sent)."""
    return max(int(video.get("bitrateKbps") or 0), int(video.get("encoderKbps") or 0))


def fps_low(video) -> bool:
    """The camera gives clearly fewer frames than it was set to (its agent said so after 3 s; agents from 2026-12-10)."""
    return bool(video.get("fpsReason")) and video.get("realFps") is not None and bool(video.get("wantFps"))


def given_fps(video) -> int:
    """The frames a second the camera really gives now (its agent reads them on the camera), 0 when not known.

    Bench 2026-12-11: the labels showed the agent's held rate — «Авто · 2,5 Мбіт/с · 5 к/с» for an hour after a power-on
    (the sensor gives 5 at boot) while 30 came, «Максимум — 60 к/с» while the sensor's mode gives 30. The agent's
    figure follows the camera, so the label follows it once the camera settled."""
    real = video.get("realFps")
    try:
        real = float(real)
    except (TypeError, ValueError):
        return 0
    return int(round(real)) if real > 0 else 0


def fps_differs(given, wanted) -> bool:
    """The camera's real frames clearly differ from the set ones (a frame or two of jitter is not worth a word)."""
    try:
        wanted = float(wanted)
    except (TypeError, ValueError):
        return False
    return bool(given) and wanted > 0 and abs(given - wanted) > max(2.0, wanted * 0.1)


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
