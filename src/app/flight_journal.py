"""What «Польотні логи» shows of one flight: the verdict card, six numbers, the latency and loss charts, the events
in plain words and the flight's video recordings (owner, 2026-12-16). The counting itself is flight_verdict's."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import dvr
import flight_verdict

CHART_POINTS = 360  # a long flight is shrunk to this many points; each keeps its worst second
NO_DATA = "немає даних для цього польоту"
CLOSED = "станцію закрито під час польоту"
# Said shorter in the events than in the verdict's cause lines.
EVENT_CAUSE = {flight_verdict.CAUSE_BY_CODE["no-picture"]: "камера не встигла дати повний кадр"}
_VIDEO_NAME = re.compile(r"_(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})(?:_\d+)?\.(?:mp4|mkv)$", re.IGNORECASE)


def _text(value, digits: int = 1) -> str:
    return "—" if value is None else f"{round(float(value), digits):g}".replace(".", ",")


def reach(summary: dict) -> str:
    """«висота 12 м · 300 м від дому», when the log has them."""
    parts = []
    if (summary.get("maxAltM") or 0) >= 2:  # a bench reading jitters by a metre
        parts.append(f"висота {summary['maxAltM']} м")
    if (summary.get("maxDistM") or 0) >= 2:
        parts.append(f"{summary['maxDistM']} м від дому")
    return " · ".join(parts)


def _breaks_words(n: int, longest: float) -> str:
    short = longest <= flight_verdict.RED_NO_VIDEO_S
    if n % 10 == 1 and n % 100 != 11:
        word = "короткий обрив" if short else "обрив"
    elif n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        word = "короткі обриви" if short else "обриви"
    else:
        word = "коротких обривів" if short else "обривів"
    return f"{n} {word}, найдовший {flight_verdict.short_duration(longest)}"


def _bare_cause(line: str) -> str:
    """«10:45 — Starlink: перешкода (без відео 3 с)» → «Starlink: перешкода»."""
    line = re.sub(r"^\d{2}:\d{2} — ", "", str(line))
    return re.sub(r" \([^()]*\)$", "", line)


def card(summary: dict, finished: bool, running: bool) -> dict:
    """{level, title, text}: the verdict and in one line what happened and why."""
    verdict = summary.get("verdict") or {}
    causes = verdict.get("causes") or []
    n = int(summary.get("breaks", summary.get("outages", 0)) or 0)
    worst = next((c for c in causes if c.get("level") == "bad"), causes[0] if causes else None)
    parts = []
    if n:
        parts.append(_breaks_words(n, summary.get("longestBreakS", summary.get("longestOutageS", 0)) or 0))
    else:
        parts.append("Обривів не було")
    if worst:
        cause = _bare_cause(worst["text"])
        parts.append("причина: " + EVENT_CAUSE.get(cause, cause))
    level, title = verdict.get("level", "off"), verdict.get("title", "Немає даних про цей політ")
    if not finished:
        level, title = "warn", "Політ триває" if running else CLOSED[0].upper() + CLOSED[1:]
    return {"level": level, "title": title, "text": " · ".join(parts) if summary else NO_DATA}


def tiles(summary: dict) -> list[dict]:
    """тривалість · без відео · затримка · кадри · втрати · обриви."""
    latency, latency_max = summary.get("latencyAvgMs"), summary.get("latencyMaxMs")
    fps, fps_min = summary.get("fpsAvg"), summary.get("fpsMin")
    loss, loss_max = summary.get("lossAvgPct"), summary.get("lossMaxPct")
    most = "в обриві до" if summary.get("lossMaxInBreak") else "макс"  # «0 % · макс 79»: the mean is without the breaks
    n = summary.get("breaks", summary.get("outages"))
    longest = summary.get("longestBreakS", summary.get("longestOutageS", 0)) or 0
    known = bool(summary)
    return [
        {
            "obj": "flightTileDuration",
            "label": "Тривалість",
            "value": flight_verdict.short_duration(summary.get("durationS", 0)) if known else "—",
            "unit": "кінець невідомий" if summary.get("endUnknown") else "",
        },
        {
            "obj": "flightTileNoVideo",
            "label": "Без відео",
            "value": flight_verdict.short_duration(summary.get("lostS", 0)) if known else "—",
        },
        {
            "obj": "flightTileLatency",
            "label": "Затримка, середня",
            "value": _text(latency, 0),
            "unit": "" if latency is None else f"мс · макс {_text(latency_max, 0)}",
        },
        {
            "obj": "flightTileFrames",
            "label": "Кадри, середнє",
            "value": _text(fps),
            "unit": "" if fps is None else f"к/с · мін {_text(fps_min)}",
        },
        {
            "obj": "flightTileLoss",
            "label": "Втрати, середні",
            "value": _text(loss),
            "unit": "" if loss is None else f"% · {most} {_text(loss_max)}",
        },
        {
            "obj": "flightTileBreaks",
            "label": "Обриви",
            "value": "—" if n is None else str(n),
            "unit": f"найдовший {flight_verdict.short_duration(longest)}" if n else "",
        },
    ]


def series(samples: list[dict], key: str, outages: list[dict]) -> dict:
    """{values, lost}: the whole flight in at most CHART_POINTS points; lost = a break happened in that point."""
    values = [s[key] if isinstance(s.get(key), (int, float)) else None for s in samples]
    if not any(v is not None for v in values):
        return {"values": [], "lost": []}
    lost = [any(o["start"] <= (s.get("t") or 0) < o["start"] + o["seconds"] for o in outages) for s in samples]
    points = min(len(samples), CHART_POINTS)
    size = len(samples) / points
    out_values, out_lost = [], []
    for i in range(points):
        a = int(i * size)
        b = max(a + 1, int((i + 1) * size)) if i + 1 < points else len(samples)
        bucket = [v for v in values[a:b] if v is not None]
        out_values.append(max(bucket) if bucket else None)
        out_lost.append(any(lost[a:b]))
    return {"values": out_values, "lost": out_lost}


def _cause_of(text: str) -> str:
    text = re.sub(r"^Причина: ", "", text)
    cause = flight_verdict.CAUSE_BY_TEXT.get(text)
    if cause:
        return EVENT_CAUSE.get(cause, cause)
    return "" if text == "Визначаю причину…" else flight_verdict.lower_first(text)


def _plain(event: dict) -> str:
    kind, text = event.get("kind"), str(event.get("text", ""))
    if kind == "verdictText":
        return _cause_of(text)
    if kind == "starlink":
        seconds = float((event.get("data") or {}).get("seconds") or 0)
        return text + (f" ({_text(seconds)} с)" if seconds else "")
    return flight_verdict.lower_first(text.split(" · бік: ", 1)[0])


def plain_events(events: list[dict]) -> list[dict]:
    """[{time, text, level}] in plain words: «відео зникло» and «повернулося» are one line with its length and cause,
    the station's technical duplicates of it are dropped, what happened in one second is one line."""
    # By their own time: an ARM is written up to a second after it, behind what came later.
    events = sorted(events, key=lambda event: event.get("t") or 0)
    used: set[int] = set()
    lines = []  # (position, time, text, level)
    for i, event in enumerate(events):
        if i in used or event.get("kind") != "lost" or event.get("text") != "Відео зникло":
            continue
        start = event.get("t") or 0
        back = next((j for j in range(i + 1, len(events)) if events[j].get("kind") == "lost"), None)
        end = (events[back].get("t") or 0) if back is not None else start
        used.add(i)
        cause = ""
        for j, other in enumerate(events):
            if other.get("kind") not in ("verdictText", "outage") or not start - 1 <= (other.get("t") or 0) <= end + 1:
                continue
            used.add(j)
            said = str(other.get("text", ""))
            if other.get("kind") == "outage":
                parts = said.split(" · ", 2)
                said = parts[2] if len(parts) > 2 else ""
            cause = cause or (_cause_of(said) if said else "")
        if back is None:
            text = "відео зникло і не повернулося"
        else:
            used.add(back)
            text = f"відео зникло на {flight_verdict.short_duration(max(1, end - start))}"
        lines.append((i, event.get("time", ""), text + (f" — {cause}" if cause else ""), "bad"))
    for i, event in enumerate(events):
        if i in used:
            continue
        text = _plain(event)
        if text:
            level = "warn" if event.get("kind") in ("alert", "starlink", "outage", "preflight", "camera-lost") else ""
            lines.append((i, event.get("time", ""), text, level))
    rows: list[dict] = []
    for i, clock, text, level in sorted(lines, key=lambda line: line[0]):
        clock = str(clock)
        if rows and rows[-1]["time"] == clock:
            row = rows[-1]
            # Two short ARMs in one second are two, never one.
            if events[i].get("kind") == "armed" or text not in row["text"].split("; "):
                row["text"] += "; " + text
            row["level"] = "bad" if "bad" in (level, row["level"]) else row["level"] or level
        else:
            rows.append({"time": clock, "text": text, "level": level})
    return rows


def details(header, summary, samples, events, finished: bool, running: bool) -> dict:
    outages = flight_verdict.breaks(samples, events)
    recovery = (summary.get("verdict") or {}).get("recovery") or {}
    return {
        "camera": summary.get("camera") or header.get("camera", "") or str(header.get("cameraId", ""))[:6].upper(),
        "link": header.get("link", ""),
        "started": header.get("started", ""),
        "card": card(summary, finished, running),
        "tiles": tiles(summary),
        "recovery": recovery.get("text", ""),
        "latency": series(samples, "latencyMs", outages),
        "loss": series(samples, "lossPct", outages),
        "events": plain_events(events),
    }


def recording_span(path: Path, written: datetime) -> tuple[datetime, datetime] | None:
    """(start from the file's name, end = its last write); None for a file the station did not name."""
    match = _VIDEO_NAME.search(path.name)
    if not match:
        return None
    try:
        start = datetime.strptime(match.group(1), "%Y-%m-%d_%H-%M-%S")
    except ValueError:
        return None
    return start, max(start, written)


def video_time(video: dict) -> tuple:
    """Recordings of several folders and cameras by the time in their names."""
    match = _VIDEO_NAME.search(video["name"])
    return match.group(1) if match else "", video["name"]


def videos(folder: str, started: str, ended: str, moved=None) -> list[dict]:
    """[{path, name}]: recordings that overlap the flight (the start from the file's name, the end = its last write).
    ``moved``: only these recordings, which went to ``folder`` as a spare one. No video when an end is not known: a
    guessed one joined a film made an hour later."""
    try:
        begin = datetime.strptime(started, "%Y-%m-%d %H:%M:%S")
        end = datetime.strptime(ended, "%Y-%m-%d %H:%M:%S")
        files = sorted(Path(folder).iterdir() if moved is None else dvr.files_of(moved))
    except (OSError, TypeError, ValueError):
        return []
    found = []
    for path in files:
        try:
            span = recording_span(path, datetime.fromtimestamp(path.stat().st_mtime))
        except (OSError, ValueError, OverflowError):
            continue
        if span and span[0] <= end and span[1] >= begin:
            found.append({"path": str(path), "name": path.name})
    return found
