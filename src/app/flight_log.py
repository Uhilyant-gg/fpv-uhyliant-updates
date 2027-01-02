"""The flight black box: every flight gets its own folder with everything that happened.

From the moment the flight screen opens until it closes, once a second the station
writes what it sees (video frames, losses, delay, the link doctor's verdict, the
Starlink dish, the flight controller, the video preset) to ``seconds.jsonl``.
Changes worth reading (link lost and back with the cause, preset changed, armed,
recording started, ...) go to ``events.jsonl``. When the flight ends, a short
summary is written to ``summary.json`` and, in plain words, ``Підсумок.txt``, and is
shown to the pilot.

The black box folder is its own setting, like the DVR folder. How much of it stays: flight_keep.
"""

from __future__ import annotations

import app_paths

import itertools
import json
import math
import ntpath
import os
import re
import threading
import time
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

import dvr
import flight_files
import flight_journal
import flight_keep
import flight_recorder
import flight_verdict
import job_faults
import thread_start
from armed_changes import FRESH_S, ArmedChange
from folder_asks import NO_ANSWER, FolderAsks, folder_key
from json_store import read_json_dict, write_bytes_atomic
from local_path import local_path

FOLDER_KEY = "blackbox/folder"
MOVED_VIDEOS = "dvr/moved"  # dvr_runtime.MOVED_KEY: recordings that went to a spare folder
SPARE = "black-box-spare"
NOTICE_S = 10.0  # the flight screen says that long that the journal goes on in the spare folder
JOURNAL_WAITS = "Журнал польоту не записується: диск заповнений або недоступний"
JOURNAL_SPARE = "Журнал польоту пишеться в запасну папку: основна недоступна"
END_UNKNOWN = "Станцію закрито під час польоту, кінець невідомий"
SILENT_BOX = "Диск не відповідає: політ покажеться, щойно відповість"
NO_FLIGHTS = "Польотів ще немає. Кожен політ записується сам, коли відкривається екран польоту."
READING_BOX = "Читаю польоти…"
CLOSED_BOX = "Папка з польотами не відкривається: перевірте диск"
SHORT_FLIGHT_S = 20  # a shorter visit without arming is not kept in the journal (its summary window still opens)
HEADER = flight_files.HEADER
SUMMARY_VERSION = 5  # an older summary.json is counted again from the flight's own seconds (the sleep, 2027-01-02)
REACH_MPS = 200.0  # no drone climbs or flies faster: a height or a distance that jumps more is a bad reading …
REACH_STEADY_S = 5  # … while it lasts less than this
_NAME = flight_keep.NAME

# Fields whose change is an event, and how it is told.
WATCHED = {
    "lost": lambda old, new: "Відео зникло" if new else "Відео повернулося",
    "verdictText": lambda old, new: f"Причина: {new}" if new else "",
    "preset": lambda old, new: f"Пресет відео: {new}" if new else "",
    "armed": lambda old, new: "Мотори увімкнено" if new else "Мотори вимкнено",
    "flightMode": lambda old, new: f"Режим польоту: {new}" if new else "",
    "recording": lambda old, new: "Почато запис відео" if new else "Запис відео зупинено",
    "starlinkObstructed": lambda old, new: "Starlink: перешкода в небі" if new else "Starlink: небо відкрите",
    "autoReason": lambda old, new: f"Авто: {new}" if new else "",
    # The USB camera's second stream (its own window): its breaks apart from the main video's.
    "thermal": lambda old, new: {
        "live": "Друге відео (USB) іде",
        "lost": "Друге відео (USB) зникло",
        "paused": "Друге відео (USB) на паузі: слабкий канал, основне відео має перевагу",
        "paused-camera": "Друге відео (USB) на паузі: камера береже процесор для основного відео",
        "overheated": "Друге відео (USB) зупинено: камера дрона перегрілась",
    }.get(new, "Друге відео (USB) вимкнено" if old else ""),
}


def system_default_folder() -> str:
    base = app_paths.user_folder("Documents") or Path.home()
    return str(base / "FPV Uhyliant" / "Чорна скринька")


def safe_name(text: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(text or "")).strip(" .")
    return re.sub(r"\s+", " ", cleaned)[:40]


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} с"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} хв {rest:02d} с"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} год {minutes:02d} хв"


def in_time(events: list[dict]) -> list[dict]:
    """The events by their own time: an ARM is written up to a second after it, behind what came later."""
    return sorted(events, key=lambda event: event.get("t") or 0)


def armed_length(seconds: float, at_least: bool, at_most: bool) -> str:
    """How long the motors were on, no more exact than the station knows it."""
    if at_least and at_most:
        return ""
    how = "щонайменше" if at_least else "не довше" if at_most else "близько"
    exact = round(seconds, 1)
    said = f"{exact:.1f} с".replace(".", ",") if exact < 10 else format_duration(seconds)
    return f" (були увімкнені {how} {said})"


def highest(samples: list[dict], key: str) -> float | None:
    """The largest height or distance the drone really had: without the single readings no drone could have reached (one
    bad GPS second gave 12 000 m, audit 2026-12-31, 9). Below home is no height."""
    steady: list[list[tuple[float, float]]] = []  # stretches without an impossible jump
    for i, sample in enumerate(samples):
        value = sample.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
            continue
        t = sample.get("t")
        t = float(t) if isinstance(t, (int, float)) else float(i)
        last = steady[-1][-1] if steady else None
        if last is None or abs(value - last[1]) > REACH_MPS * max(1.0, t - last[0]):
            steady.append([])
        steady[-1].append((t, value))
    if not steady:
        return None
    enough = min(REACH_STEADY_S, max(len(stretch) for stretch in steady))
    return max(0.0, max(value for stretch in steady if len(stretch) >= enough for _t, value in stretch))


def summarize(
    samples: list[dict], events: list[dict], started: str, ended: str, duration: float, step=lambda: None
) -> dict:
    """The flight in a few numbers, its verdict and its causes (flight_verdict). ``step()`` is called between the parts
    (Reading.works)."""
    samples = flight_verdict.timed(samples)
    step()
    slept = flight_verdict.slept_seconds(samples)  # nobody knows what the drone did then: no time of the flight
    duration = max(0.0, duration - slept)
    verdict = flight_verdict.build(samples, events, started, duration, step)
    step()
    # Only seconds with a picture: the first moments before the video starts do not count.
    fps = [s["fps"] for s in samples if isinstance(s.get("fps"), (int, float)) and s["fps"] > 0 and not s.get("lost")]
    # Only seconds with the link: the last answer of a break is a timeout, not a delay (bench 2.1.50: «1014 мс
    # найбільша» from the middle of an outage while the flight had 3-13 ms).
    latency = [s["latencyMs"] for s in samples if isinstance(s.get("latencyMs"), (int, float)) and not s.get("lost")]
    loss = [s["lossPct"] for s in samples if isinstance(s.get("lossPct"), (int, float)) and not s.get("lost")]
    step()
    # The loss that broke the video is in no mean of the seconds with a picture, but it is the flight's largest one.
    in_breaks = max(
        (s["lossPct"] for s in samples if isinstance(s.get("lossPct"), (int, float)) and s.get("lost")), default=0
    )
    causes = []
    for sample in samples:
        text = sample.get("verdictText") or ""
        if (
            sample.get("verdictLevel") in ("warning", "lost")
            and text
            and text not in causes
            and text != "Визначаю причину…"
        ):
            causes.append(text)
    step()
    sides: dict[str, int] = {}
    for event in events:
        if event.get("kind") == "outage" and "бік: " in event.get("text", ""):
            side = event["text"].split("бік: ", 1)[1].split(" · ", 1)[0]
            sides[side] = sides.get(side, 0) + 1
    found = verdict["recovery"]["outages"]
    altitude = highest(samples, "altitude")
    step()
    distance = highest(samples, "homeDistance")
    step()
    return {
        "v": SUMMARY_VERSION,
        "breaks": len(found),
        "longestBreakS": max((o["seconds"] for o in found), default=0),
        "latencyAvgMs": round(sum(latency) / len(latency), 1) if latency else None,
        "lossAvgPct": round(sum(loss) / len(loss), 1) if loss else None,
        "maxAltM": round(altitude) if altitude is not None else None,
        "maxDistM": round(distance) if distance is not None else None,
        "outageSides": sides,
        "started": started,
        "ended": ended,
        "durationS": round(duration),
        "sleptS": round(slept),
        "outages": verdict["outages"],
        "longestOutageS": verdict["longestOutageS"],
        "lostS": verdict["noVideoS"],
        "endLostS": verdict["endLostS"],
        "videoNever": verdict["videoNever"],
        "readOnlyS": verdict["readOnlyS"],
        "fpsAvg": round(sum(fps) / len(fps), 1) if fps else None,
        "fpsMin": min(fps) if fps else None,
        "latencyMaxMs": max(latency) if latency else None,
        "lossMaxPct": max([*loss, in_breaks]) if loss or in_breaks else None,
        "lossMaxInBreak": in_breaks > max(loss, default=0),
        "causes": causes[:5],
        "events": len(events),
        "verdict": {key: verdict[key] for key in ("level", "title", "causes", "recovery")},
    }


def summary_lines(summary: dict) -> list[str]:
    """The summary in plain words, a line each (Підсумок.txt and the flights journal)."""
    verdict = summary.get("verdict") or {}
    if verdict:
        lines = [verdict.get("title", "")]
        for t in flight_verdict.tiles(summary):
            if t["label"] == "Кадри" and summary.get("fpsAvg") is not None:
                frames = f"{summary['fpsAvg']:g} к/с середнє · {summary['fpsMin']:g} к/с найменше"
                lines.append("Кадри: " + frames.replace(".", ","))
            else:
                lines.append(f"{t['label']}: {t['value']}" + (f" ({t['hint']})" if t["hint"] else ""))
        lines += [str(c.get("text", "")) for c in verdict.get("causes") or []]
        back = verdict.get("recovery") or {}
        if back.get("text"):
            lines += [back["text"]] + ["  " + line for line in back.get("lines") or []]
        return lines
    lines = [f"Тривалість: {format_duration(summary.get('durationS', 0))}"]
    if summary.get("outages"):
        lines.append(
            f"Обривів відео: {summary['outages']}, найдовший {format_duration(summary['longestOutageS'])}, "
            f"усього без відео {format_duration(summary['lostS'])}"
        )
    else:
        lines.append("Обривів відео не було")
    if summary.get("outageSides"):
        lines.append(
            "Де обривався зв’язок: " + ", ".join(f"{side} — {n}" for side, n in summary["outageSides"].items())
        )
    if summary.get("fpsAvg") is not None:
        lines.append(
            f"Кадрів за секунду: у середньому {summary['fpsAvg']:g}, найменше {summary['fpsMin']:g}".replace(".", ",")
        )
    if summary.get("latencyMaxMs") is not None:
        lines.append(f"Найбільша затримка зв’язку: {summary['latencyMaxMs']:g} мс".replace(".", ","))
    if summary.get("lossMaxPct"):
        lines.append(f"Найбільші втрати пакетів: {summary['lossMaxPct']:g}%".replace(".", ","))
    if summary.get("causes"):
        lines.append("Що заважало: " + "; ".join(summary["causes"]))
    return lines


def summary_text(header: dict, summary: dict, events: list[dict]) -> str:
    """Підсумок.txt."""
    text = [f"Політ {header.get('started', '')} · {header.get('camera', '')}", ""] + summary_lines(summary)
    if events:
        text += ["", "Події:"] + [f"{e.get('time', '')}  {e.get('text', '')}" for e in in_time(events)]
    return "\n".join(text) + "\n"


MONTHS = (
    "січня",
    "лютого",
    "березня",
    "квітня",
    "травня",
    "червня",
    "липня",
    "серпня",
    "вересня",
    "жовтня",
    "листопада",
    "грудня",
)


def day_label(day, today) -> str:
    """ "Сьогодні", "Вчора" or "28 листопада 2026"."""
    if day == today:
        return "Сьогодні"
    if (today - day).days == 1:
        return "Вчора"
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


_read_json = read_json_dict


class Stopped(Exception):
    """Nobody wants this reading any more."""


class Reading:
    """A flight that a thread reads: how long its disk has told nothing, and whether the answer is still wanted."""

    def __init__(self, stop=lambda: False):
        self._stop, self._since = stop, None
        self._rows: dict[Path, list] = {}

    def asks(self):
        """The disk is asked, or it has just answered and is asked for more."""
        self._since = time.monotonic()
        if self._stop():
            raise Stopped

    def counts(self):
        """The disk has given everything: what goes on now is the station's own work."""
        self._since = None

    def works(self):
        """Between the parts of a long count: the screen gets its turn, and nobody counts what is not wanted any more."""
        flight_recorder.breathe()
        if self._stop():
            raise Stopped

    def rows(self, path: Path) -> list[dict]:
        """read_jsonl, once for all who count this flight."""
        if path not in self._rows:
            self._rows[path] = read_jsonl(path, self)
        return self._rows[path]

    def silence(self) -> float:
        since = self._since
        return 0.0 if since is None else time.monotonic() - since


def read_jsonl(path: Path, reading: Reading | None = None) -> list[dict]:
    rows = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                flight_recorder.breathe()
                if reading is not None:
                    reading.asks()
                try:
                    entry = json.loads(line, parse_constant=lambda _: None)  # NaN, Infinity: as in FlightLog.write
                except ValueError:
                    continue
                if isinstance(entry, dict):
                    rows.append(entry)
    except OSError:
        pass
    return rows


def _older(summary: dict) -> bool:
    version = summary.get("v")
    return not isinstance(version, int) or version < SUMMARY_VERSION


def _put(folder: Path, name: str, text: str):
    """Into a flight that is there: one the pilot deleted meanwhile is not begun anew."""
    write_bytes_atomic(folder / name, text.encode("utf-8"), new_folder=False)


def read_summary(folder: Path) -> dict:
    """summary.json as it is (an older station's too: ``recount``). A flight whose station never ended it is counted and
    closed. {} = the flight runs, or there is nothing to count."""
    return _read_json(folder / "summary.json") or close_left_open(folder)


def recount(folder: Path, reading: Reading | None = None) -> dict:
    """The summary by this version: an older one is counted again from the flight's own seconds and kept. Never in the
    screen's thread."""
    reading = reading or Reading()
    reading.asks()
    summary = _read_json(folder / "summary.json")
    if not summary:
        return close_left_open(folder, reading)
    if not _older(summary):
        return summary
    samples = reading.rows(folder / "seconds.jsonl")
    if not samples:
        return summary
    events = reading.rows(folder / "events.jsonl")
    reading.counts()
    fresh = summarize(
        samples,
        events,
        summary.get("started", ""),
        summary.get("ended", ""),
        summary.get("durationS", 0) + summary.get("sleptS", 0),
        reading.works,
    )
    fresh = {**summary, **fresh}
    if summary.get("endUnknown"):
        _end_unknown(fresh)
    reading.asks()
    try:
        _put(folder, "summary.json", json.dumps(fresh, ensure_ascii=False, indent=1))
    except OSError:
        pass
    return fresh


def _end_unknown(summary: dict):
    """Its station was closed in flight: whatever the seconds say, nobody knows how the flight ended."""
    summary["endUnknown"] = True
    summary["verdict"]["title"] = END_UNKNOWN
    if summary["verdict"]["level"] == "ok":
        summary["verdict"]["level"] = "warn"


def last_seen(header: dict, samples: list[dict]) -> str:
    """When the last second of the flight was written ("" = not known)."""
    try:
        began = datetime.strptime(header.get("started", ""), "%Y-%m-%d %H:%M:%S")
        return (began + timedelta(seconds=samples[-1]["t"])).strftime("%Y-%m-%d %H:%M:%S")
    except (LookupError, OverflowError, TypeError, ValueError):
        return ""


def close_left_open(folder: Path, reading: Reading | None = None) -> dict:
    """The summary of a flight whose station was closed by a crash or a power cut, from the seconds it wrote: its end is
    the last of them. {} for one that is being written now and for one without a single second."""
    reading = reading or Reading()
    if flight_keep.being_written(folder):
        return {}
    samples, events = reading.rows(folder / "seconds.jsonl"), reading.rows(folder / "events.jsonl")
    if not samples:
        return {}
    header = _read_json(folder / HEADER)
    reading.counts()
    last = samples[-1].get("t")
    last = last if isinstance(last, (int, float)) else 0
    summary = summarize(samples, events, header.get("started", ""), last_seen(header, samples), last, reading.works)
    _end_unknown(summary)
    summary.update(camera=header.get("camera", ""), cameraId=header.get("cameraId", ""), folder=str(folder))
    reading.asks()
    try:
        if not (folder / "summary.json").exists():  # the flight's own station may have ended it meanwhile
            _put(folder, "Підсумок.txt", summary_text(header, summary, events))
            _put(folder, "summary.json", json.dumps(summary, ensure_ascii=False, indent=1))
    except OSError:
        pass  # counted again next time
    return summary


def _entry(folder: Path, summary: dict, today) -> dict | None:
    """One line of the journal; "recount": its figures are an older station's, or nobody has counted them yet."""
    try:
        started = datetime.strptime(folder.name[:19], "%Y-%m-%d_%H-%M-%S")
    except ValueError:
        return None
    header = _read_json(folder / HEADER)
    running = not summary and flight_keep.being_written(folder)
    return {
        "path": str(folder),
        "day": day_label(started.date(), today),
        "time": started.strftime("%H:%M"),
        "camera": summary.get("camera") or header.get("camera", "") or str(header.get("cameraId", ""))[:6].upper(),
        "link": header.get("link", ""),
        "finished": bool(summary) and not summary.get("endUnknown"),
        "running": running,
        "duration": format_duration(summary.get("durationS", 0)) if summary else "",
        "breaks": int(summary.get("breaks", summary.get("outages", 0)) or 0),
        "reach": flight_journal.reach(summary),
        "recount": not running and _older(summary),
    }


def _entries(root: Path, today):
    for folder in reversed(flight_keep.flights(root)):
        entry = _entry(folder, _read_json(folder / "summary.json"), today)
        if entry is not None:
            yield entry


def list_flights(root: Path, today) -> list[dict]:
    """The flights in the black box, newest first, each with its day for grouping, from what is stored: nothing is counted
    here (200 flights took 86 s, and the page said «Польотів ще немає» meanwhile)."""
    return list(_entries(root, today))


def _box_note(root: Path) -> str:
    """What the page says when its list is empty: «no flights yet» only when the folder itself says so."""
    try:
        with os.scandir(root):
            return NO_FLIGHTS
    except FileNotFoundError:
        return NO_FLIGHTS if Path(root.anchor).is_dir() else CLOSED_BOX
    except OSError:
        return CLOSED_BOX


def other_spares(spare_root) -> list[str]:
    """Spare folders on the other disks inside this PC with room for a flight; never on the screen's thread."""
    roots = [Path(folder) / SPARE for folder in dvr.other_disks([spare_root])]
    return [str(root) for root in roots if (dvr.free_bytes(root) or 0) >= dvr.MIN_FREE_BYTES]


class FlightLog:
    """One flight. Its files (flight_files) stay valid line by line even if the PC loses power; a disk that takes nothing
    never raises here: the picture, the controls' messages and the flight's numbers do not depend on it."""

    def __init__(self, folder: Path, header: dict, clock=time.monotonic, spare=None, new: bool = False):
        self._clock = clock
        self._start = clock()
        self._last: dict = {}
        self._armed: bool | None = None  # what the journal last wrote of the motors (write_armed)
        self._armed_at = self._start
        self._armed_at_least = False  # they were on before the station heard of it
        self._armed_silence = False  # the controller was silent meanwhile: they may have been off in between
        self.was_armed = False
        self.armed_told = False  # write_armed tells the motors: the once-a-second look does not tell them again
        self.samples: list[dict] = []
        self.events: list[dict] = []
        self.header = dict(header)
        self.files = flight_files.FlightFiles(folder, self.header, spare, new=new)

    @property
    def folder(self) -> Path:
        return self.files.folder

    def elapsed(self) -> float:
        return self._clock() - self._start

    def write(self, sample: dict):
        t = round(self.elapsed(), 1)
        # A controller may tell an infinite height: round() of it raises, and the whole summary was lost.
        sample = {k: None if isinstance(v, float) and not math.isfinite(v) else v for k, v in sample.items()}
        line = {"t": t, **sample}
        self.samples.append(line)
        self.files.add("seconds.jsonl", json.dumps(line, ensure_ascii=False) + "\n")
        for key, tell in WATCHED.items():
            if key not in sample or (key == "armed" and self.armed_told):
                continue
            old, new = self._last.get(key), sample[key]
            if key in self._last and old != new:
                text = tell(old, new)
                if text:
                    self.event(text, key)
            self._last[key] = new
        # Flight alerts (flight_alerts codes): each one that appears is an event the summary tells as a cause.
        alerts = sample.get("alerts")
        if isinstance(alerts, dict):
            seen = self._last.get("alerts") or {}
            for code, alert in alerts.items():
                if code not in seen and isinstance(alert, dict):
                    self.event(str(alert.get("text", "")), "alert", dict(alert, code=code))
            self._last["alerts"] = alerts

    def write_armed(self, changes: list[ArmedChange], last: bool | None, seen: float | None):
        """Every ARM and disarm the controller told since the last look, at its own time (armed_changes)."""
        self.armed_told = True
        for change in changes:
            self._write_armed(change)
        # On before the flight opened, or another protocol was chosen: known now, with no change of its own.
        now = self._clock()
        if last is not None and last != self._armed and now - seen <= FRESH_S:
            self._write_armed(ArmedChange(now, last, None))

    def _write_armed(self, change: ArmedChange):
        at, armed, before, again = change
        was, self._armed = self._armed, armed
        if armed is None:
            return
        unsure = before is None or at - before > FRESH_S  # nobody saw the moment itself
        if armed == was:
            self._armed_silence = self._armed_silence or unsure
            return
        if armed:
            self.was_armed = True
            self._armed_at, self._armed_at_least, self._armed_silence = at, unsure, False
            first = was is None and (before is None or again)
            self.event("Мотори вже були увімкнені" if first else "Мотори увімкнено", "armed", at=at)
        elif was:
            seconds = max(0.0, at - self._armed_at)
            at_most = unsure or self._armed_silence
            text = "Мотори вимкнено" + armed_length(seconds, self._armed_at_least, at_most)
            exact = not (self._armed_at_least or at_most)
            self.event(text, "armed", {"seconds": round(seconds, 1)} if exact else None, at=at)

    def event(self, text: str, kind: str = "note", data: dict | None = None, at: float | None = None):
        """at: when it happened by the journal's clock (None = now)."""
        ago = max(0.0, self._clock() - at) if at is not None else 0.0
        entry = {
            "t": round(max(0.0, self.elapsed() - ago), 1),
            "time": (datetime.now() - timedelta(seconds=ago)).strftime("%H:%M:%S"),
            "kind": kind,
            "text": text,
        }
        if data:
            entry["data"] = dict(data)
        self.events.append(entry)
        flight_recorder.event("flight-" + str(kind), text, ago, **({"data": dict(data)} if data else {}))
        self.files.add("events.jsonl", json.dumps(entry, ensure_ascii=False) + "\n")

    def close(self, ended: str, timeout: float = flight_files.CLOSE_S) -> dict:
        """The summary, also when no disk took the flight (then its ``folder`` is "")."""
        summary = summarize(self.samples, self.events, self.header.get("started", ""), ended, self.elapsed())
        summary["camera"] = self.header.get("camera", "")
        summary["cameraId"] = self.header.get("cameraId", "")  # «Втрачено» in the summary (owner, 2026-12-08)
        text = summary_text(self.header, summary, self.events)

        def files(folder):
            whole = {**summary, "folder": str(folder)}
            return {
                "Підсумок.txt": text,
                "summary.json": json.dumps(whole, ensure_ascii=False, indent=1),
            }

        saved = self.files.finish(files, timeout)
        return {**summary, "folder": str(saved) if saved else ""}


# Values the recorder samples once a second (kept between those samples).
_SLOW_KEYS = frozenset(
    (
        "lossPct cutPackets linkLossPct jitterMs kbps smoothingMs hiddenFrames frozenMs frameSize decoder fecLost fecRebuilt "
        "fecUnrebuilt fecBurst videoPackets lostRun lostInFrame lostGapMs relayRefused relayFailed relayCopies videoVia "
        "fec pingMs verdict verdictText internet link preset armBlock camTempC camLoad camCpu camUptimeS "
        "camKbps pcNet pcNetText dishMs dishDropPct dishBlocked dishState cpuPct ramMb threads pcCpuPct pcFreeMb pageFaults gpsFix sats lat "
        "lon alt speed heading homeM mah cells fcProto mode"
    ).split()
)


def recorder_trouble_text(recorded: dict) -> str:
    """What the pilot is told when the detailed record of the flight could not stay in its folder (S17)."""
    if recorded.get("movedTo"):
        return (
            "Детальний запис цього польоту (чорна скринька) дописано в запасну папку "
            + str(recorded["movedTo"])
            + ": на диску з польотними логами закінчилося місце або диск зник."
        )
    if recorded.get("noMemory"):
        return "Детального запису цього польоту (чорна скринька) немає: на ПК закінчилася пам’ять."
    if recorded.get("notStarted"):
        return "Детального запису цього польоту (чорна скринька) немає: диск заповнений або недоступний."
    if recorded.get("late"):
        return "Детальний запис цього польоту (чорна скринька) ще дописується: диск відповідає повільно."
    return "Детальний запис цього польоту (чорна скринька) обірвався: диск заповнений або недоступний."


DELETE_TRIES, DELETE_RETRY_S = 5, 0.1
FIRST_SHOWN = 20  # of a long list, while the rest is read
RECOUNT_SHOWN_S = 5.0  # the list is not built anew for every flight counted again
NOT_DELETED = "Політ не видалено: його файли відкриті в іншій програмі або диск їх не віддає."
NOT_DELETED_SILENT = "Політ не видалено: диск із польотами не відповідає."
JOURNAL_LOST = (
    "Журнал цього польоту не збережено: диск заповнений або недоступний. Підсумок пораховано з пам’яті станції."
)


def journal_moved_text(folder) -> str:
    return f"Журнал цього польоту збережено в запасній папці {folder}: на диску з польотними логами закінчилося місце або диск зник."


def flight_log_error(folder: Path, text: str):
    try:
        with open(Path(folder) / "recorder-errors.txt", "a", encoding="utf-8") as handle:
            handle.write(datetime.now().strftime("%H:%M:%S ") + text + "\n")
    except OSError:
        pass


def _show_in_explorer(path: Path) -> bool:
    import subprocess
    import sys

    if sys.platform != "win32":
        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent if path.is_file() else path))))
    try:
        if path.is_file():
            subprocess.Popen(["explorer", "/select,", str(path)])  # noqa: S603,S607 - Explorer with the file selected
        else:
            subprocess.Popen(["explorer", str(path)])  # noqa: S603,S607
        return True
    except OSError:
        return False


def _delete_flight(folder: Path, given_up) -> bool:
    """In a thread, on the pilot's press: True when it is gone, whoever deleted it. All of it or nothing (another station
    may be flying it). A folder that is a link to another place is not the station's to delete."""
    for _ in range(DELETE_TRIES):  # a thread of ours that reads it lets it go in a moment (Reading)
        if given_up.is_set() or flight_recorder.is_link(folder) or not (folder / HEADER).exists():
            break
        if flight_keep._remove(folder):
            return True
        time.sleep(DELETE_RETRY_S)
    return not os.path.lexists(folder) and folder.parent.is_dir()


def flight_folder(root, path) -> Path | None:
    """``path`` as a flight folder of the black box ``root``, never anything else."""
    try:
        folder = Path(str(path)).resolve()
        root = Path(root).resolve()
    except OSError:
        return None
    if folder.parent != root or not _NAME.match(folder.name) or not (folder / HEADER).exists():
        return None
    return folder


def read_flight(root, path, reading: Reading | None = None) -> tuple[dict, str, str]:
    """(what the page shows of one flight, when it began, when it ended)."""
    reading = reading or Reading()
    reading.asks()
    folder = flight_folder(root, path)
    if folder is None:
        return {}, "", ""
    header = _read_json(folder / HEADER)
    started = header.get("started", "")
    summary = recount(folder, reading)
    samples, events = reading.rows(folder / "seconds.jsonl"), reading.rows(folder / "events.jsonl")
    running = not summary and flight_keep.being_written(folder)
    reading.counts()
    finished = bool(summary) and not summary.get("endUnknown")
    ended = summary.get("ended", "") or last_seen(header, samples)
    if not summary and samples:  # it runs: what is written already counts
        summary = summarize(samples, events, started, "", samples[-1].get("t", 0), reading.works)
    return flight_journal.details(header, summary, samples, events, finished, running), started, ended


class BlackBoxRuntime(QObject):
    changed = Signal()
    detailsRead = Signal(str, "QVariantMap")  # askFlight's answers: the flight's path and what the page shows
    videosRead = Signal(str, "QVariantList")
    finished = Signal()
    _chartDrawn = Signal(object)  # the folder whose late chart was drawn in a thread
    _flightsRead = Signal(object)  # the journal's list, read in a thread, handed to the GUI thread
    _recounted = Signal(object)  # one line of it with newer figures; None = the thread has ended

    def __init__(
        self,
        sample,
        header,
        settings=None,
        default_folder=None,
        clock=time.monotonic,
        now=datetime.now,
        open_url=QDesktopServices.openUrl,
        interval_ms=1000,
        recorder_sample=None,
        after_flight=None,
        run_async=True,
        show_file=None,
        link_tape=None,
        armed_changes=None,
    ):
        super().__init__()
        self._link_tape = link_tape  # link_recorder.FlightTape on a test day, None as a rule
        self._armed_changes = armed_changes  # () -> armed_changes.take(): every ARM, however short; None = the samples
        # The full flight recorder (flight_recorder): recorder_sample(slow) -> dict, 10×/s; after_flight(folder,
        # header) runs in a thread once the flight is written (the camera's own logs).
        self._recorder_sample = recorder_sample
        self._after_flight = after_flight
        self._run_async = run_async
        self._show_file = show_file or _show_in_explorer
        self._no_recorder: dict = {}  # why this flight has no recorder
        self._slow: dict = {}
        self._fast_n = 0
        self._fast_at = None
        self._lag_max = 0.0  # the GUI's longest stall since the last 1-s sample (flight_verdict: «станція підвисла»)
        self._fast = QTimer(self)
        self._fast.setInterval(flight_recorder.SAMPLE_MS)
        self._fast.timeout.connect(self.record)
        self._sample = sample  # () -> dict of what the station sees now
        self._header = header  # () -> dict about the camera and the link
        self._settings = settings or app_paths.settings()
        self._default_folder = default_folder or system_default_folder()
        # Where the detailed record goes on when the logs' disk fills up or vanishes in flight (flight_recorder). A
        # caller that names the folder itself (a test) gets no folder it did not name.
        self.spare_root = None if default_folder else app_paths.BASE / SPARE
        # ... and the same on the PC's other disks: «Документи» are mostly on the one where that folder is (fault O23).
        self._other_disks = None if default_folder else other_spares
        self._other_roots: list[str] = []
        self._clock = clock
        self._now = now
        self._open_url = open_url
        self._folder = str(self._settings.value(FOLDER_KEY, "") or "").strip()
        self._log: FlightLog | None = None
        self._running: Path | None = None  # the folder of the flight that runs, before its first file is there
        self._started_ms = 0.0
        self._summary: dict = {}
        self._flights: list[dict] = []
        self._error = ""
        self._notice = ""
        self._notice_until = None
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.tick)
        self._flightsRead.connect(self._flights_read)
        self._recounted.connect(self._one_recounted)
        self._counted: dict[str, dict] = {}  # path -> its line of the journal, counted again in this session
        self._recounts, self._recount_news, self._recount_told = False, False, -RECOUNT_SHOWN_S
        self._flights_note = READING_BOX
        self._asked: Reading | None = None  # the flight the page shows, or waits for
        self._page_waits = False
        self._reading, self._shown_reading = itertools.count(1), 0
        self._lists: dict = {}  # folder -> (turn, today) asked for while it is being read, None = nothing more
        self._lists_lock = threading.Lock()
        self._asks = FolderAsks(timer=QTimer(self)) if run_async else FolderAsks(lambda job: job())
        self._look_disks()
        # Not in the list whatever was read. Being deleted: None; deleted: its turn, until a later reading is without it.
        self._deleted: dict[str, int | None] = {}
        self._ended: Path | None = None  # the flight that ended last
        self._chart_late: Path | None = None  # its recorder still writes; the thread draws its chart then
        self._chart_wanted: Path | None = None  # «Графік» was pressed meanwhile
        self._chartDrawn.connect(self._chart_drawn)

    def _read_flights(self, root, today, turn=None):
        """In a thread. Two may read at once after a flight (the list, and the trimming after its deletions): the reading
        asked for last is the one shown, whichever ends last, or a deleted flight comes back into the journal."""
        turn = turn or next(self._reading)
        if not self._shown_reading:  # the first list of this start: a disk not read yet takes seconds for 200 flights
            newest = list(itertools.islice(_entries(root, today), FIRST_SHOWN))
            if len(newest) == FIRST_SHOWN:
                self._flightsRead.emit((0, newest, "", today))
        flights = list_flights(root, today)
        self._flightsRead.emit((turn, flights, "" if flights else _box_note(Path(root)), today))

    def _read_list(self, root):
        """One thread for a folder, however often it is asked for: a disk that hangs must not gather threads."""
        while True:
            with self._lists_lock:
                asked = self._lists[root]
                if asked is None:
                    del self._lists[root]
                    return
                self._lists[root] = None
            try:
                self._read_flights(root, asked[1], asked[0])
            except Exception as error:  # noqa: BLE001 - the next reading still runs
                job_faults.note("flights-list", error)

    @Slot(object)
    def _flights_read(self, read):
        turn, flights, note, today = read
        if turn < self._shown_reading:
            return
        if turn == 0:
            self._flights = flights
            self.changed.emit()
            return
        self._shown_reading = turn
        # Counted again already, but not kept (read-only files) or after this list was read: the figures of this session.
        self._flights = [self._counted.get(f["path"], f) if f["recount"] else f for f in flights]
        self._flights_note = note
        there = {folder_key(flight["path"]) for flight in flights}
        self._deleted = {key: at for key, at in self._deleted.items() if at is None or at > turn or key in there}
        self.changed.emit()
        self._recount_later(today)

    # --- older figures, counted again -----------------------------------------
    def _recount_later(self, today):
        """After the list is shown, one flight at a time in a thread, the newest first, never while a flight runs. What is
        done is kept flight by flight: the next list goes on with the rest."""
        if self._log is not None or self._recounts:
            return
        todo = [f for f in self.flights if f["recount"] and f["path"] not in self._counted]
        if not todo:
            return
        self._recounts = True
        if not self._run_async:
            self._recount(todo, today)
            return
        job = partial(self._recount, todo, today)
        thread_start.start(threading.Thread(target=job, name="flights-recount", daemon=True))

    def _recount_stops(self, key) -> bool:
        while self._page_waits and self._log is None:  # the pilot's own question goes first
            time.sleep(0.05)
        return self._log is not None or key in self._deleted

    def _recount(self, todo, today):
        try:
            for entry in todo:
                key = folder_key(entry["path"])
                if self._log is not None:
                    break
                try:
                    folder = Path(entry["path"])
                    reading = Reading(stop=partial(self._recount_stops, key))
                    entry = _entry(folder, recount(folder, reading), today) or entry
                except Stopped:
                    continue
                except Exception as error:  # noqa: BLE001 - one broken flight never stops the others
                    job_faults.note("flights-recount", error)
                self._recounted.emit({**entry, "recount": False})
        finally:
            self._recounted.emit(None)

    @Slot(object)
    def _one_recounted(self, entry):
        now = time.monotonic()
        if entry is not None:
            path = entry["path"]
            self._counted[path] = entry
            shown = next((i for i, f in enumerate(self._flights) if f["path"] == path), None)
            if shown is not None:
                self._recount_news = self._recount_news or {**self._flights[shown], "recount": False} != entry
                self._flights[shown] = entry
            if not self._recount_news or now - self._recount_told < RECOUNT_SHOWN_S:
                return
        else:
            self._recounts = False
        if self._recount_news:
            self._recount_news, self._recount_told = False, now
            self.changed.emit()
        if entry is None:
            self._recount_later(self._now().date())  # a list read meanwhile may have more

    def _read_flights_later(self):
        """«Вийти»: every flight's JSON is read in a thread (1.2 s on the GUI thread with many flights, 2026-12-10)."""
        root, today = Path(self.folder), self._now().date()
        if not self._run_async:
            self._read_flights(root, today)
            return
        with self._lists_lock:
            reads = root in self._lists
            self._lists[root] = (next(self._reading), today)
        if not reads:
            thread_start.start(threading.Thread(target=self._read_list, args=(root,), name="flights-list", daemon=True))

    # --- what QML shows -------------------------------------------------------
    @Property(bool, notify=changed)
    def active(self):
        return self._log is not None

    @Property(float, notify=changed)
    def startedMs(self):
        """When this flight began (ms since the epoch, 0 = no flight): the windows' «політ 12:40» counts from it."""
        return self._started_ms if self._log is not None else 0.0

    @Property(str, notify=changed)
    def folder(self):
        return self._folder or self._default_folder

    @Property(bool, notify=changed)
    def folderIsDefault(self):
        return not self._folder

    @Property(QUrl, notify=changed)
    def folderUrl(self):
        return QUrl.fromLocalFile(self.folder)

    @Property("QVariantMap", notify=changed)
    def lastSummary(self):
        return dict(self._summary)

    @Property("QVariantMap", notify=changed)
    def lastVerdict(self):
        """{level ok/warn/bad, title, causes [{time, text, level}], notice} of the flight that just ended."""
        return dict(self._summary.get("verdict") or {})

    @Property("QVariantList", notify=changed)
    def lastTiles(self):
        return flight_verdict.tiles(self._summary) if self._summary else []

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Property(str, notify=changed)
    def notice(self):
        """For the flight screen: the journal of this flight cannot be written, or goes on in the spare folder."""
        return self._notice

    def _look_files(self):
        files = self._log.files
        if files.moved and not files.stuck:
            if self._notice_until is None:
                self._notice_until = self._clock() + NOTICE_S
            text = JOURNAL_SPARE if self._clock() < self._notice_until else ""
        else:
            text = JOURNAL_WAITS if files.stuck else ""
        if text != self._notice:
            if text or self._error == self._notice and not files.moved:
                self._error = text  # in «Звіти» too, until it is over or the flight ends
            self._notice = text
            self.changed.emit()

    # --- the folder -----------------------------------------------------------
    @Slot(str, result=bool)
    def setFolder(self, value):
        path = local_path(value)
        if not path:
            return False
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError:
            self._error = "Цю папку не вдалося відкрити для запису."
            self.changed.emit()
            return False
        self._folder, self._error = str(Path(path)), ""
        self._settings.setValue(FOLDER_KEY, self._folder)
        self._settings.sync()
        self.changed.emit()
        return True

    @Slot()
    def resetFolder(self):
        self._folder, self._error = "", ""
        self._settings.remove(FOLDER_KEY)
        self._settings.sync()
        self.changed.emit()

    @Slot(result=bool)
    def openFolder(self):
        Path(self.folder).mkdir(parents=True, exist_ok=True)
        return bool(self._open_url(QUrl.fromLocalFile(self.folder)))

    @Property(bool, notify=changed)
    def lastHasChart(self):
        folder = self._summary.get("folder")
        return bool(folder) and (Path(folder) / flight_recorder.FILE).exists()

    @Slot(result=bool)
    def openLastChart(self):
        """«Відкрити графік»: the flight's timeline in the browser (made now if it is not there yet)."""
        folder = self._summary.get("folder")
        if not folder:
            return False
        if self._chart_late == Path(folder):
            self._chart_wanted = Path(folder)  # opens by itself; reading a slow disk here would hold the screen
            return True
        chart = Path(folder) / flight_recorder.CHART
        if not self._chart_is_whole(chart):
            import flight_chart

            try:
                drawn = flight_chart.write(Path(folder))
            except OSError:  # a full disk: the chart drawn before is better than none
                drawn = chart.exists()
            if not drawn:
                return False
        return bool(self._open_url(QUrl.fromLocalFile(str(chart))))

    @Slot(object)
    def _chart_drawn(self, folder):
        if self._chart_late == folder:
            self._chart_late = None
        if self._chart_wanted == folder:
            self._chart_wanted = None
            if self._log is None and (folder / flight_recorder.CHART).exists():
                self._open_url(QUrl.fromLocalFile(str(folder / flight_recorder.CHART)))

    @staticmethod
    def _chart_is_whole(chart: Path) -> bool:
        """There, and not drawn before a recorder on a slow disk wrote its last lines."""
        try:
            drawn = chart.stat().st_mtime
        except OSError:
            return False
        try:
            return drawn >= (chart.parent / flight_recorder.FILE).stat().st_mtime
        except OSError:
            return True  # nothing to draw it from any more

    @Slot(result=bool)
    def showLastFile(self):
        """«Показати файл»: Explorer with the recorder file selected."""
        folder = self._summary.get("folder")
        if not folder:
            return False
        path = Path(folder) / flight_recorder.FILE
        return bool(self._show_file(path if path.exists() else Path(folder)))

    @Slot(result=bool)
    def openLastFlight(self):
        folder = self._summary.get("folder")
        return bool(folder and self._open_url(QUrl.fromLocalFile(folder)))

    # --- the flights journal --------------------------------------------------
    @Property("QVariantList", notify=changed)
    def flights(self):
        return [flight for flight in self._flights if folder_key(flight["path"]) not in self._deleted]

    @Property(str, notify=changed)
    def flightsNote(self):
        """Instead of an empty list: it is being read, there are none yet, or the folder does not open."""
        return "" if self.flights else self._flights_note or NO_FLIGHTS

    @Slot()
    def reload(self):
        """The window opened: read the journal in a thread."""
        self._read_flights_later()

    @Slot()
    def refresh(self):
        root, today = Path(self.folder), self._now().date()
        self._flights_read((next(self._reading), list_flights(root, today), _box_note(root), today))

    def flightDetails(self, path):
        """The same at once, for the tests: the page asks by askFlight."""
        return read_flight(self.folder, path)[0]

    @Slot(str, str)
    def askFlight(self, path, videos_folder):
        """What the page shows of a flight (detailsRead), then the station's recordings made during it (videosRead, oldest
        first, again after each folder that answers). In threads: a long flight held the screen 0.9 s."""
        root, key = self.folder, folder_key(path)
        # Another flight chosen, or this one being deleted: its long reading stops and holds neither.
        reading = Reading(stop=lambda: self._asked is not reading or key in self._deleted)
        self._asked, self._page_waits = reading, True

        def done(answer):
            if self._asked is not reading:
                return
            self._page_waits = False  # a silent disk too: another folder may be chosen meanwhile
            if answer is NO_ANSWER:
                card = {"level": "warn", "title": SILENT_BOX, "text": ""}
                self.detailsRead.emit(path, {"card": card})
                return
            details, started, ended = answer or ({}, "", "")
            self.detailsRead.emit(path, details)
            if ended:
                self._ask_videos(path, videos_folder, started, ended)

        self._asks.ask(
            root, lambda: read_flight(root, path, reading), done, late=done, name="flight", silence=reading.silence
        )

    def _ask_videos(self, path, videos_folder, started, ended):
        moved = self._settings.value(MOVED_VIDEOS, [])
        places = {folder_key(videos_folder): (videos_folder, None)} if videos_folder else {}
        for item in [moved] if isinstance(moved, str) else moved or []:
            parent = Path(str(item)).parent
            place = places.setdefault(folder_key(parent), (str(parent), []))
            if place[1] is not None:  # the chosen folder is looked through whole
                place[1].append(str(item))
        found = {}

        def done(videos):
            if videos and videos is not NO_ANSWER:
                found.update((folder_key(video["path"]), video) for video in videos)
                self.videosRead.emit(path, sorted(found.values(), key=flight_journal.video_time))

        for folder, items in places.values():
            work = partial(flight_journal.videos, folder, started, ended, items)
            self._asks.ask(folder, work, done, slow=True, late=done, name="flight-videos")

    @Slot(str, result=bool)
    def openFlight(self, path):
        folder = flight_folder(self.folder, path)
        return bool(folder and self._open_url(QUrl.fromLocalFile(str(folder))))

    @Slot(str, result=bool)
    def deleteFlight(self, path):
        """Out of the list at once, the files in a thread (folder_asks). False: it is no flight of this box, or it runs."""
        folder = Path(os.path.normpath(str(path)))
        names = {place.name for place in (self._running, self._log and self._log.folder) if place}
        if folder_key(folder.parent) != folder_key(self.folder) or not _NAME.match(folder.name) or folder.name in names:
            return False
        given_up = threading.Event()

        def done(gone):
            if gone is True:
                self._deleted[folder_key(folder)] = next(self._reading)  # also when the answer came after all
                self._error = ""
            else:
                self._deleted.pop(folder_key(folder), None)
                if gone is NO_ANSWER:
                    given_up.set()  # the pilot is told that it stays: it is not begun later
                    self._error = NOT_DELETED_SILENT
                elif not given_up.is_set():
                    self._error = NOT_DELETED
                elif self._error == NOT_DELETED_SILENT:
                    self._error = ""  # the disk answers again
            self.changed.emit()
            self._read_flights_later()

        self._deleted[folder_key(folder)] = None
        self.changed.emit()
        self._asks.ask(self.folder, lambda: _delete_flight(folder, given_up), done, slow=True, late=done)
        return True

    # --- a flight -------------------------------------------------------------
    @Slot(bool)
    def setActive(self, active):
        if active and self._log is None:
            self._begin()
        elif not active and self._log is not None:
            self._end()

    @Slot(str)
    def note(self, text):
        if self._log is not None and text:
            self._log.event(str(text))

    @Slot(str)
    def noteOutage(self, text):
        """One outage with the side it happened on (from the link doctor)."""
        if self._log is not None and text:
            self._log.event(str(text), "outage")

    @Slot(str, "QVariantMap")
    def noteCamera(self, kind, data):
        """«Камера зникла» / back again (camera_blackbox): the summary's camera causes."""
        if self._log is not None and kind in ("lost", "back"):
            data = dict(data or {})
            text = "Камера не відповідає" if kind == "lost" else "Камера знову відповідає"
            if kind == "back" and data.get("unseen"):
                text = "Камера перезапустилась"  # told only by its uptime: nobody saw it gone (no agent)
            self._log.event(f"{text}: {data.get('host', '')}", f"camera-{kind}", data)

    @Slot(str, str)
    def noteControl(self, text, level):
        """Control from the radio started, stopped or was lost (control_notice)."""
        if self._log is not None and text:
            self._log.event(str(text), "control", {"level": str(level)})

    @Slot("QVariantMap")
    def noteStarlink(self, data):
        """An outage a Starlink dish reported (starlink_runtime.outageSeen): a cause of the summary, at its time."""
        if self._log is not None and data:
            data = dict(data)
            text = f"{data.get('sideText') or 'Starlink'}: {data.get('text', '')}"
            self._log.event(text, "starlink", data)

    @Slot("QVariantMap")
    def noteStarlinkSafety(self, data):
        """The drone dish's update ban began, changed or lifted (starlink_runtime.safetyChanged, owner 2026-12-16)."""
        if self._log is not None and data:
            data = dict(data)
            self._log.event(str(data.get('text') or 'Starlink'), "starlink-update", data)

    @Slot("QVariantList")
    def notePreflight(self, problems):
        """The silent check at «Почати політ» found problems: each one a cause of the summary."""
        if self._log is None:
            return
        for problem in problems or []:
            problem = dict(problem or {})
            text = f"Перед польотом: {problem.get('label', '')} — {problem.get('text', '')}"
            self._log.event(text, "preflight", {"label": problem.get("label", ""), "text": problem.get("text", "")})

    def _look_disks(self):
        """The disks may hold whoever asks them, so they are asked before a flight needs them and not by the screen."""
        if self._other_disks is not None:

            def found(roots):
                if isinstance(roots, list):  # else no answer: as known before
                    self._other_roots = roots

            self._asks.ask("other disks", partial(self._other_disks, self.spare_root), found, late=found, name="disks")

    def _spares(self, name) -> list[Path]:
        """Where the flight ``name`` goes on when its own folder fails: a folder on another disk first."""
        roots = [Path(root) for root in (self.spare_root, *self._other_roots) if root]
        here = ntpath.splitdrive(self.folder)[0].lower()
        roots.sort(key=lambda root: ntpath.splitdrive(str(root))[0].lower() == here)
        return [root / name for root in roots]

    def _begin(self):
        header = dict(self._header() or {})
        started = self._now()
        self._started_ms = started.timestamp() * 1000.0
        header["started"] = started.strftime("%Y-%m-%d %H:%M:%S")
        name = started.strftime("%Y-%m-%d_%H-%M-%S")
        camera = safe_name(header.get("camera", ""))
        name = f"{name} {camera}" if camera else name
        self._chart_wanted = None  # a browser that opens by itself would cover the flight
        spare = self._spares(name)
        self._error, self._notice, self._notice_until = "", "", None
        self._log = FlightLog(Path(self.folder) / name, header, clock=self._clock, spare=spare, new=True)
        folder = self._running = self._log.files.home  # «name (2)» beside another station that began in the same second
        spare = [place.with_name(folder.name) for place in spare]
        flight_keep.begun(folder)
        self._deleted.pop(folder_key(folder), None)
        self.changed.emit()
        if self._log is not None:
            self._timer.start()
            self._take_armed()  # what happened before the flight is not its event
            self.tick()
            self._no_recorder = {}
            if self._recorder_sample is not None:
                try:
                    flight_recorder.start(
                        folder,
                        {"station": header.get("station", ""), "flight": header},
                        spare=spare,
                    )
                except (OSError, *thread_start.NO_THREAD) as error:
                    # No disk or no memory for its thread: the flight goes on without it (this slot is one line of
                    # Main.qml's handler: an error out of it skipped the lines after it). Told after the flight.
                    job_faults.note("flight-recorder", error)
                    self._no_recorder = {"error": f"{type(error).__name__}: {error}", "notStarted": True}
                    self._no_recorder["noMemory"] = not isinstance(error, OSError)
                else:
                    self._fast_n, self._fast_at, self._slow = 0, None, {}
                    self._fast.start()
            if self._link_tape is not None:
                self._link_tape.start(folder)  # never raises: no memory for its threads = no recording
            self.record()
        self._look_disks()  # for the next flight

    @Slot()
    def record(self):
        """10×/s in flight: the fast values every time, the slow ones every SLOW_EVERY-th time (flight_recorder)."""
        if self._log is None or self._recorder_sample is None or not flight_recorder.recording():
            return
        now = time.monotonic()
        lag = None
        if self._fast_at is not None:
            lag = max(0.0, (now - self._fast_at) * 1000 - flight_recorder.SAMPLE_MS)
        self._fast_at = now
        slow = self._fast_n % flight_recorder.SLOW_EVERY == 0
        self._fast_n += 1
        try:
            values = dict(self._recorder_sample(slow) or {})
        except Exception as error:  # noqa: BLE001 - one bad reading never stops the recording
            values = {}
            flight_recorder.event("recorder-error", f"{type(error).__name__}: {error}")
        if slow:
            self._slow = {k: v for k, v in values.items() if k in _SLOW_KEYS}
            if self._link_tape is not None:
                self._link_tape.slow(values)
        if lag is not None:
            values["guiLagMs"] = round(lag) if lag >= 20 else 0
            self._lag_max = max(self._lag_max, lag)
        recorder = flight_recorder._current
        if recorder is not None:
            recorder.sample({**self._slow, **values})

    def _end(self):
        self._timer.stop()
        self._fast.stop()
        if self._armed_changes is not None:
            self._log.write_armed(*self._take_armed())  # an ARM of the last second, for the recorder too
        # The screen's thread waits for the disks CLOSE_S at most, all writers together: «controls off» is said again and
        # again for 5 s by the same thread (camera_agent.OFF_WAIT_S), and a disk that does not answer must leave it room.
        # The recording of the link shares the flight recorder's half: the journal keeps its own.
        until = time.monotonic() + flight_files.CLOSE_S
        if self._link_tape is not None:
            self._link_tape.stop()
        left = until - flight_files.CLOSE_S / 2 - time.monotonic()
        recorded = flight_recorder.stop(max(0.0, left)) if flight_recorder.recording() else {}
        flight_keep.ended(self._running)
        log, self._log, self._running = self._log, None, None
        self._notice = ""
        try:
            summary = log.close(self._now().strftime("%Y-%m-%d %H:%M:%S"), until - time.monotonic())
        finally:
            if log.files.cut:
                flight_keep.elsewhere(log.files.home, lambda files=log.files: files.cut)
            flight_keep.closed(log.files.home)
        saved = summary["folder"]
        short = summary.get("durationS", 0) < SHORT_FLIGHT_S and not (
            log.was_armed or any(x.get("armed") for x in log.samples)
        )
        if short:
            # A short look at the flight screen without arming is not a flight: nothing for the journal. The summary
            # window still opens (owner 2026-12-12: «він має бути завжди»), it only has no files to show.
            log.files.remove()
            self._deleted[folder_key(log.files.home)] = next(self._reading)  # a list read before it is gone: not in it
            summary["folder"] = ""
            summary["short"] = True
        elif recorded:
            summary["recorder"] = recorded
        # Said once, in the window that opens after every flight (and in «Польотні логи»), never silently.
        told = []
        if not saved:
            told.append(JOURNAL_LOST)
        elif log.files.moved:
            told.append(journal_moved_text(saved))
        trouble = recorded or self._no_recorder
        if trouble.get("movedTo") or trouble.get("error"):
            told.append(recorder_trouble_text(trouble))
        if told:
            self._error = " ".join(told)
            verdict = summary.setdefault("verdict", {})
            verdict["causes"] = list(verdict.get("causes") or []) + [
                {"time": "", "text": text, "level": "warn"} for text in told
            ]
        elif self._error in (JOURNAL_WAITS, JOURNAL_SPARE):
            self._error = ""  # the disk came back: the flight is whole in its own folder
        self._summary = summary
        self._read_flights_later()
        self.changed.emit()
        self.finished.emit()  # after EVERY exit from the flight screen, whatever its length, and whatever the disk did
        if saved and not short:
            self._after(Path(saved), dict(log.header), recorded)

    def _after(self, folder: Path, header: dict, recorded: dict):
        """Once the flight is written: its chart, older flights trimmed, the camera's own logs; none waits for another (a
        disk that hangs, a camera that does not answer is asked for minutes)."""
        root = Path(self.folder)
        self._ended = folder
        late = flight_recorder.late_writer() if recorded.get("late") else None
        self._chart_late = folder if late else None

        def draw():
            if late is not None:  # the whole flight, not the part its slow disk had taken by then
                late.join()
            try:
                import flight_chart

                flight_chart.write(folder)
            except Exception as error:  # noqa: BLE001
                flight_log_error(folder, f"chart: {type(error).__name__}: {error}")
            if late is not None:
                self._chartDrawn.emit(folder)

        def trim():
            try:
                went = []
                stay = flight_keep.tidy(root, newest=self._ended, running=lambda: self._running, went=went)
                if went:  # the list was read before they went
                    self._read_flights(root, self._now().date())
                flight_recorder.prune_detail(stay, skip=self._running)
            except Exception as error:  # noqa: BLE001 - a flight too many is no trouble
                job_faults.note("flight-keep", error)

        def logs():
            try:
                self._after_flight(folder, header)
            except Exception as error:  # noqa: BLE001
                flight_log_error(folder, f"camera logs: {type(error).__name__}: {error}")

        jobs = ([draw] if recorded else []) + [trim]
        jobs += [logs] if recorded and self._after_flight is not None else []
        for job in jobs:
            if self._run_async:
                thread_start.start(threading.Thread(target=job, name="flight-after", daemon=True))
            else:
                job()

    def _take_armed(self):
        if self._armed_changes is None:
            return [], None, None
        try:
            return self._armed_changes()
        except Exception as error:  # noqa: BLE001 - the flight is written on without it
            job_faults.note("flight-armed", error)
            return [], None, None

    @Slot()
    def tick(self):
        if self._log is None:
            return
        try:
            sample = dict(self._sample() or {})
        except Exception:
            sample = {}
        if self._lag_max >= 20:
            sample["guiLagMs"] = round(self._lag_max)
        self._lag_max = 0.0
        if self._link_tape is not None and self._link_tape.recorder is not None and not flight_recorder.recording():
            self._link_tape.slow(sample)  # the flight recorder did not start: record() feeds it no more
        if self._armed_changes is not None:
            self._log.write_armed(*self._take_armed())
        self._log.write(sample)
        self._look_files()
