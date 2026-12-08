"""«Підсумок польоту» in plain words (owner, 2026-12-08, points 1, 2, 4, 6, 7): one coloured verdict, one line per
real cause with its time, four numbers.

The verdict (thresholds kept here, in one place):
- red «Серйозні збої»: more than RED_NO_VIDEO_S without video (in one go or in total), the camera disappeared or
  restarted (the station's «Камера зникла» black box), failsafe, or the video never came at all;
- amber «Були збої»: any other cause line (a short outage, a picture that really stopped because of lost packets,
  a flight alert such as a hot camera or lost telemetry, a problem found before the flight);
- green «Політ без проблем»: no cause line. Then no window at all, only a 5-second notice.

Packet loss is a cause only when it really disturbed the picture: the relay hid broken frames or the picture
paused («⏸ втрати»). Loss the spares repaired is no problem for the pilot.

The video lost while the flight screen closes is not counted when the drone was known disarmed (the battery was
unplugged after landing); with no flight controller it is told as «наприкінці» (amber), never red.
"""

from __future__ import annotations

from datetime import datetime, timedelta

RED_NO_VIDEO_S = 5  # more seconds without video than this (one outage or all together) = red
DISTURBED_FROZEN_MS = 500  # the picture held still this long in a stretch of loss = the loss disturbed it
DISTURBED_HIDDEN = 3  # or this many broken frames hidden
DISTURBED_GAP_S = 5  # stretches of disturbed picture closer than this are one
CAMERA_BEFORE_S = 5  # «Камера зникла» is noted ~10 s after the camera's last answer: it matches an outage that
CAMERA_AFTER_S = 20  # began up to this long before it and ended up to this long after it
STARLINK_REFINE_S = 25  # the link doctor tells a Starlink outage's cause up to 20 s after it ended

LEVEL_OK, LEVEL_WARN, LEVEL_BAD = "ok", "warn", "bad"
TITLES = {LEVEL_OK: "Політ без проблем", LEVEL_WARN: "Були збої", LEVEL_BAD: "Серйозні збої"}

# What the link doctor saw while the video was gone, as a cause.
CAUSE_BY_CODE = {
    "pc-offline": "на ПК пілота пропав інтернет",
    "no-picture": "відео приходило, але камера не давала повного кадру",
    "camera-silent": "камера на зв’язку, але перестала надсилати відео",
    "camera-service": "камера на зв’язку, але перестала надсилати відео",
    "video-only": "камера на зв’язку, але перестала надсилати відео",
    "no-packets": "від камери не приходило відео",
}
CAUSE_BY_TEXT = {  # the doctor's own sentences (camera-unreachable says the channel only in its text)
    "Камера не відповідає · ймовірно, зник зв’язок Starlink на дроні": "зник зв’язок Starlink на дроні",
    "Камера не відповідає через ZeroTier": "камера не відповідала через ZeroTier",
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
}
CAMERA_RESTARTED = "камера перезапустилась"
CAMERA_LINK_ONLY = "камера не відповідала (зник зв’язок до неї), сама працювала"
CAMERA_SILENT = "камера перестала відповідати"

# Flight alerts (flight_alerts.evaluate_alerts codes): their own words, a few said shorter; red only for failsafe.
ALERT_TEXT = {
    "failsafe": "спрацював failsafe: дрон повертався додому",
    "disarmed": "мотори вимкнулись у повітрі",
    "telemetry-lost": "зникали дані польотника",
    "telemetry-stale": "дані польотника не оновлювались",
}
ALERT_RED = {"failsafe"}
ALERT_SKIP = {"far-from-home"}  # a distance the pilot chose to fly is no failure


def short_duration(seconds) -> str:
    """«8 хв», «1 хв 30 с», «45 с» — for the notice and the tiles."""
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


KEEP_CAPITAL = {"Starlink", "ZeroTier", "WireGuard", "OpenIPC", "Uhiles"}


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


def outage_runs(samples: list[dict]) -> tuple[list[dict], dict | None, bool]:
    """The seconds without video: (outages that count, the outage at the very end or None, video ever seen).

    Before the first picture the video is only starting: not an outage."""
    runs, current, seen = [], None, False
    for sample in samples:
        if sample.get("lost"):
            if seen:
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
        run["seconds"] = len(run["samples"])
        run["end"] = run["start"] + run["seconds"]
    return runs, current, seen


def _run_code_cause(run: dict, outage_events: list[dict]) -> str:
    counts: dict[str, int] = {}
    for sample in run["samples"]:
        code = str(sample.get("verdictCode") or "")
        cause = CAUSE_BY_CODE.get(code) or CAUSE_BY_TEXT.get(str(sample.get("verdictText") or ""))
        if cause:
            counts[cause] = counts.get(cause, 0) + 1
    for event in outage_events:  # a Starlink outage's cause told by the dish afterwards
        t = _number(event.get("t")) or 0.0
        if run["end"] - 2 <= t <= run["end"] + STARLINK_REFINE_S and "бік: тарілка · " in str(event.get("text")):
            return "Starlink: " + str(event["text"]).split("бік: тарілка · ", 1)[1]
    if counts:
        return max(counts, key=counts.get)
    # A cause the doctor named in its own words (a Starlink dish's reason): told as it said it.
    texts = [str(s.get("verdictText") or "") for s in run["samples"]]
    texts = [t for t in texts if t and t != "Визначаю причину…"]
    return lower_first(texts[-1]) if texts else UNKNOWN_CAUSE


def _camera_cause(lost: dict, events: list[dict]) -> str:
    back = next(
        (
            e
            for e in events
            if e.get("kind") == "camera-back"
            and (e.get("data") or {}).get("host") == (lost.get("data") or {}).get("host")
            and (_number(e.get("t")) or 0) >= (_number(lost.get("t")) or 0)
        ),
        None,
    )
    if back is None:
        return CAMERA_SILENT
    data = back.get("data") or {}
    if data.get("restarted"):
        return CAMERA_REASON.get(str(data.get("reason") or ""), CAMERA_RESTARTED)
    if data.get("restarted") is False:
        return CAMERA_LINK_ONLY
    return CAMERA_SILENT


def _disturbed(samples: list[dict]) -> list[dict]:
    """Stretches where lost packets really spoiled the picture (frames hidden, the picture paused)."""
    stretches: list[dict] = []
    for sample in samples:
        if sample.get("lost"):
            continue
        frozen = _number(sample.get("frozenMs")) or 0.0
        hidden = _number(sample.get("hiddenFrames")) or 0.0
        if not frozen and not hidden:
            continue
        t = _number(sample.get("t")) or 0.0
        last = stretches[-1] if stretches else None
        if last is None or t - last["end"] > DISTURBED_GAP_S:
            last = {"start": t, "end": t, "frozenMs": 0.0, "hidden": 0.0, "lossPct": 0.0}
            stretches.append(last)
        last["end"] = t
        last["frozenMs"] += frozen
        last["hidden"] += hidden
        last["lossPct"] = max(last["lossPct"], _number(sample.get("lossPct")) or 0.0)
    return [s for s in stretches if s["frozenMs"] >= DISTURBED_FROZEN_MS or s["hidden"] >= DISTURBED_HIDDEN]


def _pct(value: float) -> str:
    return f"{round(value, 1):g}".replace(".", ",") + " %"


def build(samples: list[dict], events: list[dict], started: str, duration: float) -> dict:
    """{level, title, causes: [{time, text, level}], noVideoS, outages, longestOutageS, notice}."""
    runs, trailing, seen = outage_runs(samples)
    armed = [s["armed"] for s in samples if isinstance(s.get("armed"), bool)]
    last_armed = armed[-1] if armed else None
    # A camera the station itself restarted (an update, «Перезавантажити») is no failure.
    camera_lost = [e for e in events if e.get("kind") == "camera-lost" and not (e.get("data") or {}).get("expected")]
    outage_events = [e for e in events if e.get("kind") == "outage"]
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
            t = _number(event.get("t")) or 0.0
            if i not in used and run["start"] - CAMERA_BEFORE_S <= t <= run["end"] + CAMERA_AFTER_S:
                used.add(i)
                return event
        return None

    counted = []
    for run in runs:
        lost = camera_for(run)
        clock = _clock_at(started, run["start"])
        if lost is not None:
            add(_camera_cause(lost, events), run["start"], clock, LEVEL_BAD, run["seconds"])
        else:
            level = LEVEL_BAD if run["seconds"] > RED_NO_VIDEO_S else LEVEL_WARN
            add(_run_code_cause(run, outage_events), run["start"], clock, level, run["seconds"])
        counted.append(run["seconds"])
    if trailing is not None:
        lost = camera_for(trailing)
        if last_armed is True:
            clock = _clock_at(started, trailing["start"])
            cause = _camera_cause(lost, events) if lost else _run_code_cause(trailing, outage_events)
            level = LEVEL_BAD if lost or trailing["seconds"] > RED_NO_VIDEO_S else LEVEL_WARN
            add(cause, trailing["start"], clock, level, trailing["seconds"])
            counted.append(trailing["seconds"])
        elif last_armed is None:
            add(
                "відео зникло наприкінці (можливо, вимкнули живлення дрона)",
                trailing["start"],
                _clock_at(started, trailing["start"]),
                LEVEL_WARN,
            )
        # known disarmed: the battery was unplugged after landing — nothing to tell
    for i, event in enumerate(camera_lost):  # the camera went silent while the video still came (another camera)
        if i not in used:
            add(_camera_cause(event, events), _number(event.get("t")) or 0.0, _event_clock(event, started), LEVEL_BAD)
    if not seen and samples and duration >= RED_NO_VIDEO_S:
        add("відео так і не з’явилось", 0.0, _clock_at(started, 0), LEVEL_BAD)
    for stretch in _disturbed(samples):
        text = "канал не встигав, картинка зупинялась"
        group = groups.get(text)
        add(text, stretch["start"], _clock_at(started, stretch["start"]), LEVEL_WARN, stretch["frozenMs"] / 1000)
        groups[text]["lossPct"] = max((group or {}).get("lossPct", 0.0), stretch["lossPct"])
    for event in events:
        kind = event.get("kind")
        data = event.get("data") or {}
        if kind == "alert" and data.get("code") not in ALERT_SKIP:
            code = str(data.get("code") or "")
            text = ALERT_TEXT.get(code) or str(data.get("text") or "").split(" · ", 1)[0]
            if text:
                text = lower_first(text)
                level = LEVEL_BAD if code in ALERT_RED else LEVEL_WARN
                add(text, _number(event.get("t")) or 0.0, _event_clock(event, started), level, key="alert:" + code)
        elif kind == "preflight":
            text = f"перед польотом: {data.get('label', '')} — {lower_first(str(data.get('text', '')))}".strip(" —:")
            add(text, _number(event.get("t")) or 0.0, _event_clock(event, started), LEVEL_WARN)

    causes = []
    for group in sorted(groups.values(), key=lambda g: g["t"]):
        text = group["text"]
        details = []
        if group["n"] > 1:
            details.append(times_word(group["n"]))
        if group.get("lossPct"):
            details.append(f"втрати до {_pct(group['lossPct'])}")
        if group["timed"] and group["seconds"]:
            word = "пауз" if "lossPct" in group else "без відео"
            total = group["seconds"]
            amount = f"{round(total, 1):g} с".replace(".", ",") if total < 10 else short_duration(total)
            details.append(f"{word}{' усього' if group['n'] > 1 else ''} {amount}")
        line = f"{group['time']} — {text}" if group["time"] else text
        if details:
            line += " (" + ", ".join(details) + ")"
        causes.append({"time": group["time"], "text": line, "level": group["level"]})
    no_video = sum(counted)
    level = LEVEL_OK
    if causes:
        level = LEVEL_WARN
    if any(c["level"] == LEVEL_BAD for c in causes) or no_video > RED_NO_VIDEO_S:
        level = LEVEL_BAD
    return {
        "level": level,
        "title": TITLES[level],
        "causes": causes,
        "noVideoS": no_video,
        "outages": len(counted),
        "longestOutageS": max(counted) if counted else 0,
        "notice": f"Політ {short_duration(duration)} · без проблем",
    }


def tiles(summary: dict) -> list[dict]:
    """The four numbers in a row: тривалість · без відео · кадри · затримка."""
    fps_avg, fps_min = summary.get("fpsAvg"), summary.get("fpsMin")
    latency = summary.get("latencyMaxMs")
    no_video = summary.get("lostS", 0) or 0
    return [
        {"label": "Тривалість", "value": short_duration(summary.get("durationS", 0)), "hint": ""},
        {
            "label": "Без відео",
            "value": short_duration(no_video),
            "hint": "" if not no_video else times_word(int(summary.get("outages") or 0)).replace("раз", "обрив", 1),
        },
        {
            "label": "Кадри",
            "value": "—" if fps_avg is None else f"{fps_avg:g} / {fps_min:g}".replace(".", ","),
            "hint": "середнє / найменше",
        },
        {
            "label": "Затримка",
            "value": "—" if latency is None else f"{latency:g} мс".replace(".", ","),
            "hint": "найбільша",
        },
    ]
