"""«Підсумок польоту» in plain words (owner, 2026-12-08, points 1, 2, 4, 6, 7): one coloured verdict, one line per
real cause with its time, four numbers.

The verdict (thresholds kept here, in one place):
- red «Серйозні збої»: more than RED_NO_VIDEO_S without video (in one go or in total), the camera disappeared or
  restarted (the station's «Камера зникла» black box), failsafe, or the video never came at all;
- amber «Були збої»: any other cause line (a short outage, a picture that really stopped because of lost packets,
  a flight alert such as a hot camera or lost telemetry, a problem found before the flight);
- green «Політ без проблем»: no cause line. The window opens after every flight (owner 2026-12-11), green too.

Packet loss is a cause only when it really disturbed the picture: the relay hid broken frames or the picture
paused («⏸ втрати»). Loss the spares repaired is no problem for the pilot.

The video lost at the end of a flight with the drone known disarmed (the battery was unplugged after landing) is told
with its time and is no failure, camera 2 gone together with it too (bench 2.1.45, bug 4: «Без відео 0 с» for 2 min 26 s,
yellow for camera 2 alone); with no flight controller it is told as «наприкінці» (amber), never red. The same when the
station had time to note «Камера зникла» (~11 s after the cut; bench 2.1.46, row 4: red for an unplugged battery), and
when the battery was changed on the ground (ground_power_offs). Any other camera that vanished (armed, the arm state not
known, or the controller still talking) is always told, red, at the end too (2026-12-09: a camera hung 6 minutes before
the exit and the summary said nothing). A camera that came back restarted with no «Камера зникла» in this
flight (it vanished before «Почати політ», or no agent answered, so only its uptime told the restart) is a cause too
(2026-12-09 22:53: the watchdog restart at 22:54 was missing). A flight that never had video counts its whole length
without video («Без відео 0 с» said the opposite).

An outage while the station itself stalled (its screen thread stood still ≥ GUI_FREEZE_MS: the recorder's guiLagMs,
else a late 1-s sample) is the station's, not the camera's (2026-12-09: «камера не давала повного кадру» while the
PC's station stood 2,4 s).
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

RED_NO_VIDEO_S = 5  # more seconds without video than this (one outage or all together) = red
DISTURBED_FROZEN_MS = 500  # the picture held still this long in a stretch of loss = the loss disturbed it
DISTURBED_HIDDEN = 3  # or this many broken frames hidden
# … and a pause of the picture the pilot notices: a few frames hidden at 60–90 fps are 7–40 ms (bench 2.1.45, bug 8:
# «картинка зупинялась … (пауз 0 с)» made 3 clean flights of 6 yellow), two frames at 25 fps are 55 ms (bench 2.1.47:
# «пауз 0,1 с», yellow again). Short ones that come in a row still count by DISTURBED_FROZEN_MS.
DISTURBED_SEEN_MS = 200
DISTURBED_GAP_S = 5  # stretches of disturbed picture closer than this are one
EDGE_S = 2  # the picture's pause before and after an outage; farther away pauses are as rare as anywhere (200 flights)
CAMERA_BEFORE_S = 5  # «Камера зникла» is noted ~10 s after the camera's last answer: it matches an outage that
CAMERA_AFTER_S = 20  # began up to this long before it and ended up to this long after it
CAMERA2_MIN_S = 3  # camera 2 (USB) asked for and shown in its window, yet no picture this many seconds = a cause
CAMERA2_TOGETHER_S = 5  # gone at most this long before the main video at the end = it went with it
ENDED_ON_GROUND = "відео зникло до кінця польоту: дрон стояв роззброєний, схоже, вимкнули живлення"
POWERED_OFF_ON_GROUND = "дрон вимикали на землі (роззброєний), відео повернулось після ввімкнення"
ARMED_NEAR_S = 5  # the arm state of the moment the video went: heard at most this long before or after it
DISH_NOT_USED = " — на відео не вплинуло: воно йшло локальною мережею"
CAMERA2_NO_PICTURE = "камера 2 (USB) без картинки"
# Full frames with almost nothing in them (video_starved; bench 2.1.48, bug 1: half of a 40-minute check, «усе добре»).
STARVED = "камера слала замало даних, картинка була груба (або в кадрі темно)"
STARVED_GAP_S = 3  # stretches closer than this are one
USB_STUCK = "USB-камера не відповідала камері дрона"
# The station's own restart of the camera («Перезавантажити камеру», an update): the video and camera 2 are gone while
# it boots, by design (bench 2.1.36 row 16: «Серйозні збої» for it). A break inside [boot − BEFORE, boot + AFTER] is
# told as this line, never a failure; one that lasts past it is told as usual.
SAME_CAMERA_S = 10.0  # two addresses that boot, or fall silent, within this are one camera (camera_blackbox's slack)
STATION_RESTART = "камеру перезапустила станція (так задумано)"
STATION_RESTART_BEFORE_S = 25  # the camera goes down this long before its new boot (shutdown + reset, bench: 13 s)
STATION_RESTART_AFTER_S = 90  # the main video and camera 2 are back within this after the boot
BACK_STEADY_S = 20  # the main video back this long after that boot: the restart is over (main_video_restarts)
STATION_RESTART_ALERTS = {"telemetry-lost", "telemetry-stale"}  # the FC's data come through the camera
GUI_FREEZE_MS = 1000  # the station's screen stood still this long around an outage = the station's fault
GUI_FREEZE_BEFORE_S = 3  # a stall up to this long before the outage began (the video is noticed lost late)
GUI_FREEZE_AFTER_S = 2  # … or up to this long after it ended
# No second written for this long: the PC slept (its lid, its battery) or the whole station stood. What happened to the
# drone meanwhile nobody knows: no flight time, no freeze, no length of an outage (audit 2026-12-31, 8).
SLEEP_S = 30
WAKE_S = 20  # an outage right after it, no longer than this, is its end: the PC's network comes back
SLEPT = "ПК спав або станція стояла: {s} без запису"
OTHER_FLEW = "дроном керувала інша станція"  # a part of the flight (READ_ONLY_TITLE: all of it)
STARLINK_REFINE_S = 25  # the link doctor tells a Starlink outage's cause up to 20 s after it ended

LEVEL_OK, LEVEL_WARN, LEVEL_BAD = "ok", "warn", "bad"
TITLES = {LEVEL_OK: "Політ без проблем", LEVEL_WARN: "Були збої", LEVEL_BAD: "Серйозні збої"}
# The whole flight only looked at (owner 2026-12-11): another station of the group flew the drone; the video went to it.
READ_ONLY_TITLE = "Лише перегляд: дроном керувала інша станція"

# What the link doctor saw while the video was gone, as a cause.
CAUSE_BY_CODE = {
    "pc-offline": "на ПК пілота пропав інтернет",
    "no-picture": "відео приходило, але камера не давала повного кадру",
    "camera-silent": "камера на зв’язку, але перестала надсилати відео",
    "camera-service": "камера на зв’язку, але перестала надсилати відео",
    "video-only": "камера на зв’язку, але перестала надсилати відео",
    "no-packets": "від камери не приходило відео",
    "camera-restart": "камеру перезапускала станція",
}
CAUSE_BY_TEXT = {  # the doctor's own sentences (camera-unreachable says the channel only in its text)
    "Камера не відповідає · ймовірно, зник зв’язок Starlink на дроні": "зник зв’язок Starlink на дроні",
    "Камера не відповідає через WireGuard": "камера не відповідала через WireGuard",
    "Камера не відповідає в локальній мережі": "камера не відповідала в локальній мережі",
    "Пропав інтернет на ПК пілота": CAUSE_BY_CODE["pc-offline"],
    "Відео приходить, але не показується · чекаю повного кадру": CAUSE_BY_CODE["no-picture"],
    "Камера на зв’язку, але не надсилає відео": CAUSE_BY_CODE["camera-silent"],
    "Від камери не надходить жодного пакета відео": CAUSE_BY_CODE["no-packets"],
}
UNKNOWN_CAUSE = "відео зникло, причину не визначено"

# The camera's own story, from «Камера зникла» (camera_blackbox) when it answered again.
CAMERA_REASON = {
    "watchdog": "камера зависла і перезапустилась сама",
    "power-on": "у камери зникало живлення, вона перезапустилась",
    "reboot": "камеру перезапустили командою",
    "guard": "камера перезапустилась сама: станції не було 3 хв",
    "netwatch": "мережа камери не працювала, камера перезапустилась сама",
    "update": "камера перезапустилась після оновлення прошивки",
}
CAMERA_RESTARTED = "камера перезапустилась"
CAMERA_LINK_ONLY = "камера не відповідала (зник зв’язок до неї), сама працювала"
CAMERA_SILENT = "камера перестала відповідати"
CAMERA_GONE = "камера перестала відповідати (зависла або вимкнулась) і до кінця польоту не повернулась"
GUI_FROZEN = "станція на ПК підвисла на {s}, відео на екрані зупинялось"
GUI_FROZEN_MANY = "станція на ПК підвисала (до {s}), відео на екрані зупинялось"

# Flight alerts (flight_alerts.evaluate_alerts codes): their own words, a few said shorter; red only for failsafe.
ALERT_TEXT = {
    "failsafe": "спрацював фейлсейв дрона",
    "return-home": "дрон повертався додому",
    "disarmed": "мотори вимкнено",
    "telemetry-lost": "зникали дані польотника",
    "telemetry-stale": "дані польотника не оновлювались",
}
ALERT_RED = {"failsafe"}
# Said, never a failure: a disarm is the usual end of a flight; «у повітрі» is its own code, with the height
# (flight_alerts.DisarmWatch; bench 2.1.45, bug 3).
ALERT_NEUTRAL = {"disarmed"}
# «camera-restarted» is told by the camera's own events, with its reason.
ALERT_SKIP = {"far-from-home", "camera-restarted"}  # a distance the pilot chose to fly is no failure


def short_duration(seconds) -> str:
    """«8 хв», «1 хв 30 с», «45 с» — for the tiles."""
    seconds = int(round(float(seconds or 0)))
    if seconds < 60:
        return f"{seconds} с"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} хв" + (f" {rest} с" if rest else "")
    hours, minutes = divmod(minutes, 60)
    return f"{hours} год" + (f" {minutes} хв" if minutes else "")


def times_word(n: int) -> str:
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} рази"
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} раз"
    return f"{n} разів"


KEEP_CAPITAL = {"Starlink", "WireGuard", "OpenIPC", "Uhiles"}


def lower_first(text: str) -> str:
    """«Камера гаряча» → «камера гаряча» after the time; names (Starlink, GPS, LQ) stay as they are."""
    word = text.split(" ", 1)[0].rstrip(":,·")
    if len(text) < 2 or not text[1].islower() or word in KEEP_CAPITAL:
        return text
    return text[0].lower() + text[1:]


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _clock_at(started: str, t: float) -> str:
    try:
        return (datetime.strptime(started, "%Y-%m-%d %H:%M:%S") + timedelta(seconds=float(t or 0))).strftime("%H:%M")
    except (TypeError, ValueError):
        return ""


def _event_clock(event: dict, started: str) -> str:
    # From the flight's start, like the outages (the same clock for every line); the event's own wall time else.
    text = str(event.get("time") or "")
    return _clock_at(started, event.get("t", 0)) or text[:5]


class _ByTime:
    """The rows in the order of their seconds, so that those of one moment are found without reading the whole flight."""

    def __init__(self, rows: list[dict]):
        self._rows = sorted(rows, key=_seconds)
        self._times = [_seconds(row) for row in self._rows]

    def between(self, start: float, end: float) -> list[dict]:
        return self._rows[bisect_left(self._times, start) : bisect_right(self._times, end)]


def _seconds(row: dict) -> float:
    return _number(row.get("t")) or 0.0


def _going():
    """``step`` of who waits for the whole answer. Another one (flight_log.Reading.works) raises to stop the count."""


def timed(samples: list[dict]) -> list[dict]:
    """The samples with «lasts», the seconds each stands for (to the next one: a busy PC writes them rarer than once a
    second), and «slept», the seconds nobody wrote right before it (SLEEP_S)."""
    if not samples or "lasts" in samples[0]:
        return samples
    out = [dict(sample, lasts=1.0, slept=0.0) for sample in samples]
    for sample, following in zip(out, out[1:]):
        t, later = _number(sample.get("t")), _number(following.get("t"))
        if t is None or later is None or later <= t:
            continue
        if later - t > SLEEP_S:
            following["slept"] = later - t - 1
        else:
            sample["lasts"] = later - t
    return out


def slept_seconds(samples: list[dict]) -> float:
    return sum(sample["slept"] for sample in timed(samples))


def outage_runs(samples: list[dict]) -> tuple[list[dict], dict | None, bool]:
    """The seconds without video: (outages that count, the outage at the very end or None, video ever seen).

    A video the station had not yet called lost is only starting; once it says «зникло», that is an outage even before
    the first full frame (owner 2026-12-16: «Без відео 0 с» next to «Відео зникло → повернулося»)."""
    runs, current, seen, watched = [], None, False, False
    for sample in timed(samples):
        if sample.get("lost") is False:
            watched = True
        if sample.get("lost"):
            if watched:
                if current is None:
                    current = {"start": _number(sample.get("t")) or 0.0, "samples": []}
                current["samples"].append(sample)
            continue
        if _number(sample.get("fps")):
            seen = True
        if current is not None:
            runs.append(current)
            current = None
    for run in runs + ([current] if current else []):
        run["seconds"] = max(1, round(sum(s["lasts"] for s in run["samples"])))
        last = run["samples"][-1]
        run["end"] = max(run["start"] + run["seconds"], (_number(last.get("t")) or 0.0) + last["lasts"])
    return runs, current, seen


class Camera2Watch:
    """Camera 2 stopped after it had worked (bench 2.1.49: the thermal camera died when its stream was stopped, its
    window stood dimmed with «не надсилає: …» for the whole flight and the summary said «Політ без проблем»). The camera
    then no longer offers the stream at all, so the sample has no «thermal» state to judge by; this remembers, per
    camera, that its picture was seen on this station, and says «stopped» while its window is open and the camera tells
    a fault (camera_pip.cannotWhy). A device that never gave a picture (not supported, an old firmware) is no failure
    of the flight: its window says why."""

    def __init__(self):
        self._camera, self._worked = "", False

    def look(self, camera: str, window_open: bool, shown_fps, fault: str) -> bool:
        if camera != self._camera:
            self._camera, self._worked = camera, False
        if window_open and (_number(shown_fps) or 0) > 0:
            self._worked = True
            return False
        return bool(self._worked and window_open and fault)


def camera2_runs(samples: list[dict]) -> list[dict]:
    """The seconds camera 2 (the USB device's own stream) had no picture in its open window: its stream lost, its
    packets came and the window showed no frame (bench 2.1.33), or the camera could not run it any more after it had
    worked («thermalStopped», Camera2Watch; bench 2.1.49). Paused by the camera for the link, closed or not there
    is no failure. Runs shorter than CAMERA2_MIN_S (the window opening, a reconnect) are not told."""
    runs, current = [], None
    for sample in timed(samples):
        state, shown = sample.get("thermal"), sample.get("thermalShownFps")
        bad = shown is not None and (state == "lost" or (state == "live" and not _number(shown)))
        # (the camera says the USB device does not answer: that second is told by its own line, USB_STUCK, not twice)
        bad = bad or bool(sample.get("thermalStopped") and not sample.get("usbStuck"))
        # Lost, then gone altogether (its stream and window removed while the camera does not offer it): still no
        # picture until it is back (bench 2.1.36 row 16: «тривало 6 с» for 326 s).
        gone = current is not None and not state
        if bad or gone:
            if current is None:
                current = {"start": _number(sample.get("t")) or 0.0, "seconds": 0}
            current["seconds"] += sample["lasts"]
            continue
        if current is not None:
            runs.append(current)
            current = None
    if current is not None:
        runs.append(current)
    for run in runs:
        run["seconds"] = round(run["seconds"])
    return [r for r in runs if r["seconds"] >= CAMERA2_MIN_S]


def flag_runs(samples: list[dict], key: str) -> list[dict]:
    """The stretches of seconds with this flag set: [{start, seconds}]."""
    runs, last = [], None
    for sample in timed(samples):
        if not sample.get(key):
            continue
        t = _number(sample.get("t")) or 0.0
        if last is None or t - last > STARVED_GAP_S:
            runs.append({"start": t, "seconds": 0})
        runs[-1]["seconds"] += sample["lasts"]
        last = t + sample["lasts"] - 1
    for run in runs:
        run["seconds"] = max(1, round(run["seconds"]))
    return runs


def _run_code_cause(run: dict, outage_events: list[dict]) -> str:
    counts: dict[str, int] = {}
    for sample in run["samples"]:
        code = str(sample.get("verdictCode") or "")
        cause = CAUSE_BY_CODE.get(code) or CAUSE_BY_TEXT.get(str(sample.get("verdictText") or ""))
        if cause:
            counts[cause] = counts.get(cause, 0) + 1
    for event in outage_events:  # a Starlink outage's cause told by the dish afterwards
        t = _number(event.get("t")) or 0.0
        text = str(event.get("text"))
        if not run["end"] - 2 <= t <= run["end"] + STARLINK_REFINE_S:
            continue
        for side, name in (("бік: тарілка біля ПК · ", "Starlink біля ПК: "), ("бік: тарілка · ", "Starlink: ")):
            if side in text:
                cause = text.split(side, 1)[1]
                return cause if cause.startswith("Starlink") else name + cause
    if counts:
        return max(counts, key=counts.get)
    # A cause the doctor named in its own words (a Starlink dish's reason): told as it said it.
    texts = [str(s.get("verdictText") or "") for s in run["samples"]]
    texts = [t for t in texts if t and t not in ("Визначаю причину…", "Зв’язок повертається · чекаю повного кадру")]
    return lower_first(texts[-1]) if texts else UNKNOWN_CAUSE


def _camera_events(events: list[dict], step=_going) -> list[dict]:
    """«Камера зникла» events that count, each with the camera's restart that came back without one (a camera lost
    before the flight began, or a restart seen only by its uptime): ordered by time. Expected ones (the station's own
    «Перезавантажити», an update) are no failure; nor is a boot from before «▶», told only when the flight ran already.
    One camera answers at two addresses (local and tunnel): one restart, or one loss, is one event."""
    pending: dict[str, bool] = {}  # host -> a «Камера зникла» waits for its «back»
    found = []
    events = [e for e in events if e.get("kind") in ("camera-lost", "camera-back")]
    ordered = sorted(events, key=_seconds)
    for event in ordered:
        step()
        kind = event.get("kind")
        data = event.get("data") or {}
        host = str(data.get("host") or "")
        if kind == "camera-lost":
            pending[host] = True
            if not data.get("expected") and not _planned_back(event, ordered):
                found.append(event)
        elif kind == "camera-back":
            if pending.pop(host, False):
                continue
            if data.get("restarted") and not data.get("expected"):
                boot = _boot_at(event)
                if boot is None or boot > 0:
                    found.append(event)
    return _once_per_camera(found, events, step)


def _boot_at(back: dict | None) -> float | None:
    """The flight's second the camera of this «back» event started at (before the flight: negative), None = not known."""
    data = (back or {}).get("data") or {}
    uptime = _number(data.get("uptimeS")) if data.get("restarted") else None
    return None if uptime is None else (_number(back.get("t")) or 0.0) - uptime


def _back_of(lost: dict, events: list[dict]) -> dict | None:
    """The «back» event of this loss (the event itself when it is one), None = it never answered again."""
    host = (lost.get("data") or {}).get("host")
    t = _number(lost.get("t")) or 0.0
    return next(
        (
            e
            for e in events
            if e.get("kind") == "camera-back"
            and (e.get("data") or {}).get("host") == host
            and (_number(e.get("t")) or 0) >= t
        ),
        None,
    )


def _once_per_camera(found: list[dict], events: list[dict], step=_going) -> list[dict]:
    kept: list[tuple[dict, float | None, bool]] = []
    for event in found:
        step()
        back = _back_of(event, events)
        boot, gone = _boot_at(back), back is None
        host, t = (event.get("data") or {}).get("host"), _number(event.get("t")) or 0.0
        same = any(
            (other.get("data") or {}).get("host") != host
            and (
                (boot is not None and known is not None and abs(boot - known) < SAME_CAMERA_S)
                or (gone and lost_too and abs(t - (_number(other.get("t")) or 0.0)) < SAME_CAMERA_S)
            )
            for other, known, lost_too in kept
        )
        if not same:
            kept.append((event, boot, gone))
    return [event for event, _boot, _gone in kept]


def _planned_back(lost: dict, ordered: list[dict]) -> bool:
    """The camera that vanished came back from a planned restart (the station's own, an update, its guard). ``ordered``:
    the cameras' events by time."""
    host = (lost.get("data") or {}).get("host")
    t = _number(lost.get("t")) or 0.0
    for e in ordered:
        data = e.get("data") or {}
        if e.get("kind") == "camera-back" and data.get("host") == host and (_number(e.get("t")) or 0.0) >= t:
            return bool(data.get("restarted") and data.get("expected"))
    return False


def station_restarts(events: list[dict]) -> list[tuple[float, float]]:
    """The (start, end) seconds of each planned restart of the camera in this flight (its boot from the «back» event's
    uptime): breaks inside them are by design."""
    found = []
    for e in events:
        data = e.get("data") or {}
        uptime = _number(data.get("uptimeS"))
        if e.get("kind") != "camera-back" or not (data.get("restarted") and data.get("expected")) or uptime is None:
            continue
        boot = (_number(e.get("t")) or 0.0) - uptime
        found.append((boot - STATION_RESTART_BEFORE_S, boot + STATION_RESTART_AFTER_S))
    return found


def main_video_restarts(samples: list[dict], events: list[dict], step=_going) -> list[tuple[float, float]]:
    """station_restarts as the main video saw them: once it was back for BACK_STEADY_S in a row, the restart is over, and
    a later break is its own (bench 2.1.50: the video program killed 80 s after a restart was «так задумано»)."""
    found, by_time = [], _ByTime(samples)
    for start, end in station_restarts(events):
        step()
        boot, good = start + STATION_RESTART_BEFORE_S, 0
        for sample in by_time.between(boot, end):
            good = 0 if sample.get("lost") else good + 1
            if good >= BACK_STEADY_S:
                end = _seconds(sample)
                break
        found.append((start, end))
    return found


def _within(start: float, end: float, windows: list[tuple[float, float]]) -> bool:
    return any(a <= start and end <= b for a, b in windows)


def _camera_cause(lost: dict, events: list[dict]) -> str:
    back = _back_of(lost, events)
    if back is None:
        return CAMERA_GONE
    data = back.get("data") or {}
    if data.get("restarted"):
        return CAMERA_REASON.get(str(data.get("reason") or ""), CAMERA_RESTARTED)
    if data.get("restarted") is False:
        return CAMERA_LINK_ONLY
    return CAMERA_SILENT


def _armed_when(armed: _ByTime, run: dict):
    """Was the drone armed when this outage began: True / False, None = the controller did not say so just then."""
    around = armed.between(run["start"] - ARMED_NEAR_S - 1, run["start"] + ARMED_NEAR_S + 1)
    near = [s["armed"] for s in around if abs(_seconds(s) - run["start"]) <= ARMED_NEAR_S]
    return True if True in near else (False if near else None)


def ground_power_offs(
    samples: list[dict], events: list[dict], camera_events: list[dict], step=_going
) -> list[tuple[float, float]]:
    """The (start, end) seconds the drone had no power while it stood KNOWN disarmed: the battery taken off after the
    landing (end = never), or changed (the camera itself says it was a power-on). No failure of any camera. The drone's
    controller goes silent with the camera: one that still talks has power, so that camera died by itself.
    ``camera_events``: _camera_events, found once for the whole flight."""
    runs, trailing, seen = outage_runs([s for s in samples if not s.get("reader")])
    step()
    armed = _ByTime([s for s in samples if isinstance(s.get("armed"), bool)])
    backs = [e for e in events if e.get("kind") == "camera-back"]
    found = []
    for run in runs if seen else []:
        step()
        if _armed_when(armed, run) is not False:
            continue
        for event in camera_events:
            if _run_has(run, event) and _camera_cause(event, backs) == CAMERA_REASON["power-on"]:
                found.append((run["start"] - CAMERA2_TOGETHER_S, run["end"] + STATION_RESTART_AFTER_S))
                break
    if trailing is not None and seen and _armed_when(armed, trailing) is False:
        later = trailing["start"] + 2 * ARMED_NEAR_S
        if not any(isinstance(s.get("armed"), bool) for s in samples if (_number(s.get("t")) or 0.0) > later):
            found.append((trailing["start"] - CAMERA2_TOGETHER_S, math.inf))
    return found


def _run_has(run: dict, event: dict) -> bool:
    t = _number(event.get("t")) or 0.0
    return run["start"] - CAMERA_BEFORE_S <= t <= run["end"] + CAMERA_AFTER_S


def _over_the_lan(samples: _ByTime, start: float, end: float) -> bool:
    """All that time the video came over the local network and was not lost: the dish did not matter to it."""
    near = samples.between(start - 1, end + 1)
    return bool(near) and all(s.get("link") == "local" and not s.get("lost") for s in near)


def _seconds_text(seconds: float) -> str:
    return f"{round(seconds, 1):g} с".replace(".", ",")


def gui_stalls(samples: list[dict]) -> list[tuple[float, float]]:
    """(t, ms): how long the station's screen thread stood still before each 1-s sample. The recorder's guiLagMs
    when written, else the sample's own lateness (the 1-s timer runs on the same thread)."""
    stalls, previous = [], None
    for sample in timed(samples):
        t = _number(sample.get("t"))
        if t is None:
            continue
        if sample["slept"]:  # told as such (SLEPT)
            previous = t
            continue
        lag = _number(sample.get("guiLagMs")) or 0.0
        if previous is not None:
            lag = max(lag, (t - previous - 1.0) * 1000)
        previous = t
        if lag > 0:
            stalls.append((t, lag))
    return stalls


def _gui_freeze(run: dict, stalls: list[tuple[float, float]]) -> float:
    """The station's longest stall around an outage (ms), 0 when under GUI_FREEZE_MS or when the outage lasted
    much longer than the stall (then the stall explains only its start: the doctor's cause stays)."""
    worst = max(
        (
            lag
            for t, lag in stalls
            if run["start"] - GUI_FREEZE_BEFORE_S <= t <= run["end"] + GUI_FREEZE_AFTER_S + lag / 1000
        ),
        default=0.0,
    )
    if worst < GUI_FREEZE_MS or run["seconds"] > worst / 1000 + GUI_FREEZE_AFTER_S:
        return 0.0
    return worst


LINK_BROKE = "зв’язок коротко обривався, картинка зупинялась"


def _disturbed(samples: list[dict], outages: list[dict] = ()) -> list[dict]:
    """Stretches where lost packets really spoiled the picture (frames hidden, the picture paused). In one without a packet
    lost a pause right beside one of the ``outages`` is that outage's own edge, told by its line, and left out; one that
    goes on longer than an edge is the picture's own trouble and counts whole, also when outages interrupt it again and
    again."""
    stretches: list[dict] = []
    for sample in timed(samples):
        if sample.get("lost") or sample["slept"]:
            continue
        frozen = _number(sample.get("frozenMs")) or 0.0
        hidden = _number(sample.get("hiddenFrames")) or 0.0
        if not frozen and not hidden:
            continue
        t = _number(sample.get("t")) or 0.0
        last = stretches[-1] if stretches else None
        if last is None or t - last["end"] > DISTURBED_GAP_S:
            last = {"end": t, "seconds": [], "lossPct": 0.0, "cut": 0.0}
            stretches.append(last)
        last["end"] = t
        last["seconds"].append((t, frozen, hidden, t + sample["lasts"]))
        last["lossPct"] = max(last["lossPct"], _number(sample.get("lossPct")) or 0.0)
        last["cut"] += _number(sample.get("cutPackets")) or 0.0
    found = []
    for s in stretches:
        seconds = s["seconds"]
        if not s["lossPct"] and not s["cut"]:
            seconds = [x for pause in _pauses(seconds) if not _edge(pause, outages) for x in pause]
        frozen, hidden = sum(x[1] for x in seconds), sum(x[2] for x in seconds)
        worst = max((x[1] for x in seconds), default=0.0)
        if frozen >= DISTURBED_FROZEN_MS or (hidden >= DISTURBED_HIDDEN and worst >= DISTURBED_SEEN_MS):
            found.append({**s, "start": seconds[0][0], "end": seconds[-1][0], "frozenMs": frozen})
    return found


def _pauses(seconds: list[tuple]) -> list[list[tuple]]:
    """The bad seconds of a stretch, those without a good or a lost one between them together."""
    pauses: list[list[tuple]] = []
    for second in seconds:
        if pauses and second[0] - pauses[-1][-1][3] < 0.5:
            pauses[-1].append(second)
        else:
            pauses.append([second])
    return pauses


def _edge(pause: list[tuple], outages: list[dict]) -> bool:
    start, end = pause[0][0], pause[-1][3]
    return end - start < EDGE_S + 0.5 and any(
        o["start"] - EDGE_S <= start and end <= o["end"] + EDGE_S + 0.5 for o in outages
    )


PARTS = (("video", "відео"), ("fc", "дані польотника"), ("control", "керування"))
NOT_BACK = {"video": "не повернулось", "fc": "не повернулась", "control": "не повернулось"}


def _down(sample: dict) -> dict:
    """Which of the three were gone in this 1-s sample (None: not known in it)."""
    fc = sample.get("fcOk")
    ctrl = sample.get("ctrl")
    return {
        "video": bool(sample.get("lost")) if "lost" in sample else None,
        "fc": (fc is False) if isinstance(fc, bool) else None,
        # The controls switched off are no outage; on and not answered are.
        "control": (ctrl == "silent") if ctrl in ("active", "silent") else None,
    }


def link_outages(samples: list[dict]) -> list[dict]:
    """Owner 2026-12-11: every time the link went, how fast video, telemetry and control came back BY THEMSELVES.

    An outage = consecutive seconds with any of the three gone (each counted only after it was first seen working: a
    flight controller never seen, controls never on are no outage). Each: {start, seconds, back: {part: seconds after
    the outage began it was there again, None = still gone at the end}}; a part never gone in it is left out."""
    seen = {part: False for part, _ in PARTS}
    out: list[dict] = []
    current = None
    slept = 0.0
    for sample in timed(samples):
        t = _number(sample.get("t")) or 0.0
        slept += sample["slept"]
        awake = t - slept
        down = _down(sample)
        gone = {part for part, _ in PARTS if down[part] and seen[part]}
        for part, _ in PARTS:
            if down[part] is False:
                seen[part] = True
        if not gone:
            if current is not None:
                for part in current["gone"]:
                    current["back"].setdefault(part, round(awake - current["began"], 1))
                out.append(current)
                current = None
            continue
        if current is None:
            current = {"start": t, "began": awake, "gone": set(), "back": {}}
        for part in list(current["gone"]):
            if part not in gone:
                current["back"].setdefault(part, round(awake - current["began"], 1))
        current["gone"] |= gone
        current["last"] = awake + sample["lasts"]
    if current is not None:
        for part in current["gone"]:
            if part not in current["back"]:
                current["back"][part] = None
        out.append(current)
    for outage in out:
        outage["seconds"] = round(outage.pop("last") - outage.pop("began"), 1)
        outage["end"] = outage["start"] + outage["seconds"]
        gone = outage.pop("gone")
        outage["back"] = {part: outage["back"].get(part) for part, _ in PARTS if part in gone}
    return out


def _secs(value) -> str:
    return f"{round(value):g} с" if value >= 10 else f"{round(value, 1):g} с".replace(".", ",")


def breaks(
    samples: list[dict], events: list[dict] = (), camera_events: list[dict] | None = None, step=_going
) -> list[dict]:
    """THE list of a flight's link breaks (owner 2026-12-16): the list's badge, the «Обриви» tile and the «зв’язок
    зникав» lines all count this one. The link_outages of this station's own seconds, without the one at the very end
    with the drone known disarmed (the battery was unplugged after landing)."""
    own = [s for s in timed(samples) if not s.get("reader")]
    found = link_outages(own)
    step()
    if camera_events is None:
        camera_events = _camera_events(list(events), step)
    armed = [s["armed"] for s in own if isinstance(s.get("armed"), bool)]
    step()
    off = ground_power_offs(own, list(events), camera_events, step)
    step()
    unplugged = any(end == math.inf for _start, end in off)
    if found and armed and armed[-1] is False and (unplugged or not camera_events):
        if all(value is None for value in found[-1]["back"].values()):
            found = found[:-1]
    planned = main_video_restarts(own, list(events), step) + off
    return [o for o in found if not _within(o["start"], o["start"] + o["seconds"], planned)]


def recovery(
    samples: list[dict], started: str, events: list[dict] = (), camera_events: list[dict] | None = None, step=_going
) -> dict:
    """{text: «Зв’язок зникав 2 рази: повернувся за 3 с і 5 с», lines: one per outage with each part, outages}."""
    outages = breaks(samples, events, camera_events, step)
    if not outages:
        return {"text": "", "lines": [], "outages": []}
    whole = []
    lines = []
    for outage in outages:
        back = outage["back"]
        never = [name for part, name in PARTS if part in back and back[part] is None]
        whole.append(None if never else max(v for v in back.values() if v is not None))
        parts = ", ".join(
            f"{name} — " + (NOT_BACK[part] if back[part] is None else "за " + _secs(back[part]))
            for part, name in PARTS
            if part in back
        )
        clock = _clock_at(started, outage["start"])
        lines.append((f"{clock} — " if clock else "") + parts)
    told = [("не повернувся" if w is None else _secs(w)) for w in whole[:6]]
    said = told[0] if len(told) == 1 else ", ".join(told[:-1]) + " і " + told[-1]
    if len(whole) > 6:
        said += " …"
    head = "Зв’язок зникав " + times_word(len(outages)) + ": "
    if all(w is None for w in whole):
        text = head + "не повернувся"
    elif all(w is not None for w in whole):
        text = head + "повернувся за " + said
    else:
        text = head + "повертався за " + said
    return {
        "text": text,
        "lines": lines,
        "outages": [{"start": o["start"], "seconds": o["seconds"], "back": o["back"]} for o in outages],
    }


def _pct(value: float) -> str:
    return f"{round(value, 1):g}".replace(".", ",") + " %"


def build(samples: list[dict], events: list[dict], started: str, duration: float, step=_going) -> dict:
    """{level, title, causes: [{time, text, level}], noVideoS, videoNever, outages, longestOutageS, readOnlyS}.

    The seconds this station only looked (sample «reader»: another station of the group flew the drone, the video went
    to that one only) are no video outage here: only the flight's own alerts count for them. ``step()`` is called between
    the parts and in the loops that grow with the breaks and events: who counts for nobody any more stops there."""
    samples = timed(samples)
    read_only = round(sum(s["lasts"] for s in samples if s.get("reader")))
    video_samples = [s for s in samples if not s.get("reader")]
    runs, trailing, seen = outage_runs(video_samples)
    armed = [s["armed"] for s in samples if isinstance(s.get("armed"), bool)]
    last_armed = armed[-1] if armed else None
    step()
    camera_lost = _camera_events(events, step)
    powered_off = ground_power_offs(samples, events, camera_lost, step)
    # A camera the station itself restarted (an update, «Перезавантажити») is no failure.
    planned = station_restarts(events)
    video_planned = main_video_restarts(video_samples, events, step)
    expected_s = 0  # seconds without video by design (the station's own restart) or after the landing: told, never red
    end_s = 0  # … of them those at the very end
    unplugged_at = math.inf  # the drone's power went off after the landing: the controller's data went with the video
    outage_events = [e for e in events if e.get("kind") == "outage"]
    camera_backs = [e for e in events if e.get("kind") == "camera-back"]
    step()
    stalls = [stall for stall in gui_stalls(samples) if stall[1] >= GUI_FREEZE_MS]  # a shorter one explains nothing
    step()
    used: set[int] = set()
    groups: dict[str, dict] = {}  # cause (its text, an alert's code) -> {text, time, t, n, seconds, level}

    def add(text, t, clock, level, seconds=None, key=None):
        group = groups.setdefault(
            key or text, {"text": text, "time": clock, "t": t, "n": 0, "seconds": 0.0, "level": level, "timed": False}
        )
        group["n"] += 1
        if seconds is not None:
            group["seconds"] += seconds
            group["timed"] = True
        if level == LEVEL_BAD:
            group["level"] = LEVEL_BAD

    def camera_for(run):
        for i, event in enumerate(camera_lost):
            if i not in used and _run_has(run, event):
                used.add(i)
                return event
        return None

    def add_run(run, lost):
        nonlocal expected_s
        clock = _clock_at(started, run["start"])
        if lost is None and _within(run["start"], run["end"], video_planned):
            add(STATION_RESTART, run["start"], clock, LEVEL_OK, run["seconds"])
            expected_s += run["seconds"]
            return
        if lost is not None and _within(run["start"], run["end"], powered_off):
            add(POWERED_OFF_ON_GROUND, run["start"], clock, LEVEL_OK, run["seconds"])
            expected_s += run["seconds"]
            return
        if lost is not None:
            add(_camera_cause(lost, camera_backs), run["start"], clock, LEVEL_BAD, run["seconds"])
            return
        level = LEVEL_BAD if run["seconds"] > RED_NO_VIDEO_S else LEVEL_WARN
        if run["seconds"] <= WAKE_S and any(t <= run["start"] <= t + GUI_FREEZE_BEFORE_S for t in woken):
            slept = groups[SLEPT]  # everything connects anew after it: one line with the sleep itself
            slept.update(seconds=slept["seconds"] + run["seconds"], timed=True)
            slept["level"] = LEVEL_BAD if level == LEVEL_BAD else slept["level"]
            return
        frozen = _gui_freeze(run, stalls)
        if frozen:
            add(GUI_FROZEN, run["start"], clock, level, run["seconds"])
            groups[GUI_FROZEN]["freezeMs"] = max(groups[GUI_FROZEN].get("freezeMs", 0.0), frozen)
            return
        add(_run_code_cause(run, outage_events), run["start"], clock, level, run["seconds"])

    woken = []  # when it went on after each sleep
    for before, sample in zip(samples, samples[1:]):
        if sample["slept"]:
            t = _number(before.get("t")) or 0.0
            woken.append(_number(sample.get("t")) or 0.0)
            add(SLEPT, t, _clock_at(started, t), LEVEL_WARN)
            groups[SLEPT]["sleptS"] = groups[SLEPT].get("sleptS", 0.0) + sample["slept"]
    counted = []
    for run in runs:
        step()
        add_run(run, camera_for(run))
        counted.append(run["seconds"])
    if trailing is not None and seen:  # never any video: told as a whole below
        lost = camera_for(trailing)
        if _within(trailing["start"], trailing["end"], powered_off):
            lost = None  # its battery was taken off: the camera did not vanish by itself
        if last_armed is True or lost is not None:
            # In the air, or the camera itself vanished (a hang is a failure whether the drone flew or stood).
            add_run(trailing, lost)
            counted.append(trailing["seconds"])
        else:
            # Known disarmed: the battery was unplugged after landing. Not known: told in amber, never red.
            unknown = "відео зникло наприкінці (можливо, вимкнули живлення дрона)"
            text, level = (unknown, LEVEL_WARN) if last_armed is None else (ENDED_ON_GROUND, LEVEL_OK)
            add(text, trailing["start"], _clock_at(started, trailing["start"]), level, trailing["seconds"])
            if last_armed is False:
                unplugged_at = trailing["start"] - CAMERA2_TOGETHER_S
            end_s = trailing["seconds"]
            expected_s += end_s
    for i, event in enumerate(camera_lost):  # the camera went silent while the video still came (another camera)
        step()
        if i not in used:
            add(
                _camera_cause(event, camera_backs),
                _number(event.get("t")) or 0.0,
                _event_clock(event, started),
                LEVEL_BAD,
            )
    planned = planned + powered_off  # what else went with the drone's power is no trouble of its own
    never = not seen and bool(video_samples) and (len(video_samples) if read_only else duration) >= RED_NO_VIDEO_S
    if never:
        add("відео так і не з’явилось", 0.0, _clock_at(started, 0), LEVEL_BAD)
    step()
    for run in camera2_runs(video_samples):  # the second camera: told, never red (the main video flies the drone)
        if _within(run["start"], run["start"] + run["seconds"], planned):
            continue  # back in time after the station's own restart
        if trailing is not None and seen and run["start"] + run["seconds"] >= trailing["end"] - 1:
            # Still gone when the main video went for good: from there on it is one event, told by the main video's line.
            run["seconds"] = min(run["seconds"], round(trailing["start"] - run["start"]))
            if run["seconds"] <= CAMERA2_TOGETHER_S:
                continue
        add(CAMERA2_NO_PICTURE, run["start"], _clock_at(started, run["start"]), LEVEL_WARN, run["seconds"])
        groups[CAMERA2_NO_PICTURE]["word"] = "тривало"
    if video_samples:  # all of it: the title says so
        last = None
        for sample in samples:  # each part flown by another station is one line, whatever its length
            if sample.get("reader"):
                t = _number(sample.get("t")) or 0.0
                if last is None:
                    add(OTHER_FLEW, t, _clock_at(started, t), LEVEL_OK, 0.0)
                    groups[OTHER_FLEW]["word"] = "тривало"
                groups[OTHER_FLEW]["seconds"] += sample["lasts"]
            last = sample if sample.get("reader") else None
    for key, text in (("starved", STARVED), ("usbStuck", USB_STUCK)):
        step()
        for run in flag_runs(video_samples, key):
            add(text, run["start"], _clock_at(started, run["start"]), LEVEL_WARN, run["seconds"])
            groups[text]["word"] = "тривало"
    step()
    for stretch in _disturbed(video_samples, runs + ([trailing] if trailing else [])):
        if _within(stretch["start"], stretch["end"], planned):
            continue  # the picture settling after the station's own restart
        # No packet lost on the way (owner's drone 2026-12-11: 6 frames hidden, 0,08 s, 0 % loss): the link kept up,
        # so it is not «канал не встигав»; a broken frame came from the camera or the PC.
        if stretch["lossPct"] > 0:
            text = "канал не встигав, картинка зупинялась"
        elif stretch["cut"] > 0:  # a short break of the link: its packets are no loss (rtp_relay.Outages)
            text = LINK_BROKE
        else:
            text = "картинка зупинялась, хоча втрат у мережі не було"
        group = groups.get(text)
        add(text, stretch["start"], _clock_at(started, stretch["start"]), LEVEL_WARN, stretch["frozenMs"] / 1000)
        groups[text]["lossPct"] = max((group or {}).get("lossPct", 0.0), stretch["lossPct"])
    by_time = _ByTime(video_samples)
    for event in events:
        step()
        kind = event.get("kind")
        data = event.get("data") or {}
        if kind == "alert" and data.get("code") not in ALERT_SKIP:
            code = str(data.get("code") or "")
            t = _number(event.get("t")) or 0.0
            if code in STATION_RESTART_ALERTS and (_within(t, t, planned) or t >= unplugged_at):
                continue
            said = str(data.get("text") or "")  # «Мотори вимкнено у повітрі · висота 30 м»: the height is the point
            text = ALERT_TEXT.get(code) or (said if code == "disarmed-air" else said.split(" · ", 1)[0])
            if text:
                text = lower_first(text)
                level = LEVEL_BAD if code in ALERT_RED else LEVEL_OK if code in ALERT_NEUTRAL else LEVEL_WARN
                add(text, _number(event.get("t")) or 0.0, _event_clock(event, started), level, key="alert:" + code)
        elif kind == "starlink":
            # An outage or a stretch of lost packets the dish itself reported (owner 2026-12-11, proposal 2), at the
            # time it began; the same cause told again is counted («3 рази, усього 25 с»).
            t = (_number(event.get("t")) or 0.0) - float(data.get("agoS") or 0)
            text = f"{data.get('sideText') or 'Starlink'}: {data.get('text', '')}".strip(": ")
            seconds = float(data.get("seconds") or 0) or None
            level = LEVEL_WARN
            if _over_the_lan(by_time, t, t + (seconds or 0)):
                level, text = LEVEL_OK, text + DISH_NOT_USED
            add(text, max(0.0, t), _clock_at(started, max(0.0, t)), level, seconds, key="starlink:" + text)
            groups["starlink:" + text]["word"] = "тривало"
        elif kind == "preflight":
            text = f"перед польотом: {data.get('label', '')} — {lower_first(str(data.get('text', '')))}".strip(" —:")
            add(text, _number(event.get("t")) or 0.0, _event_clock(event, started), LEVEL_WARN)

    causes = []
    for group in sorted(groups.values(), key=lambda g: g["t"]):
        text = group["text"]
        if "sleptS" in group:
            text = text.format(s=short_duration(group["sleptS"]))
        if "freezeMs" in group:
            text = (GUI_FROZEN_MANY if group["n"] > 1 else text).format(s=_seconds_text(group["freezeMs"] / 1000))
        details = []
        if group["n"] > 1:
            details.append(times_word(group["n"]))
        if group.get("lossPct"):
            details.append(f"втрати до {_pct(group['lossPct'])}")
        if group["timed"] and group["seconds"]:
            word = group.get("word") or ("пауз" if "lossPct" in group else "без відео")
            total = group["seconds"]
            amount = f"{round(total, 1):g} с".replace(".", ",") if total < 10 else short_duration(total)
            details.append(f"{word}{' усього' if group['n'] > 1 else ''} {amount}")
        line = f"{group['time']} — {text}" if group["time"] else text
        if details:
            line += " (" + ", ".join(details) + ")"
        causes.append({"time": group["time"], "text": line, "level": group["level"]})
    no_video = (len(video_samples) if read_only else round(float(duration))) if never else sum(counted) + end_s
    step()
    back = recovery(samples, started, events, camera_lost, step)
    level = LEVEL_OK
    if any(c["level"] != LEVEL_OK for c in causes) or back["outages"]:
        level = LEVEL_WARN
    if any(c["level"] == LEVEL_BAD for c in causes) or no_video - (0 if never else expected_s) > RED_NO_VIDEO_S:
        level = LEVEL_BAD
    title = TITLES[level]
    if read_only and not video_samples:
        title = READ_ONLY_TITLE if level == LEVEL_OK else f"{READ_ONLY_TITLE} · {lower_first(TITLES[level])}"
    return {
        "level": level,
        "title": title,
        "readOnlyS": read_only,
        "causes": causes,
        "noVideoS": no_video,
        "endLostS": end_s,
        "videoNever": never,
        "outages": len(counted),
        "longestOutageS": max(counted) if counted else 0,
        "recovery": back,
    }


def tiles(summary: dict) -> list[dict]:
    """The four numbers in a row: тривалість · без відео · кадри · затримка."""
    fps_avg, fps_min = summary.get("fpsAvg"), summary.get("fpsMin")
    latency = summary.get("latencyMaxMs")
    no_video = summary.get("lostS", 0) or 0
    if summary.get("videoNever"):
        hint = "відео не було весь політ"
    elif summary.get("readOnlyS") and not no_video:
        hint = "лише перегляд: відео йшло станції, що керувала"
    elif no_video and not summary.get("outages") and summary.get("endLostS"):
        hint = "наприкінці польоту"
    else:
        # One count and one wording with the line under the tiles («Зв’язок зникав 4 рази: …», bench 2.1.50: the tile
        # said «5 обривів» for the same flight): the list of breaks(), not every stretch without a picture (a camera
        # restart by the station is no break).
        count = int(summary.get("breaks", summary.get("outages")) or 0)
        hint = "зв’язок зникав " + times_word(count) if no_video and count else ""
    return [
        {"label": "Тривалість", "value": short_duration(summary.get("durationS", 0)), "hint": ""},
        {
            "label": "Без відео",
            "value": short_duration(no_video),
            "hint": hint,
        },
        {
            "label": "Кадри",
            "value": "—" if fps_avg is None else f"{fps_avg:g} к/с".replace(".", ","),
            "hint": "" if fps_avg is None else f"середнє · найменше {fps_min:g} к/с".replace(".", ","),
        },
        {
            "label": "Затримка",
            "value": "—" if latency is None else f"{latency:g} мс".replace(".", ","),
            "hint": "найбільша",
        },
    ]
