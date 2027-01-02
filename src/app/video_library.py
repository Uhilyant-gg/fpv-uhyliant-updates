"""«Польотні логи» → «Відео» (owner, 2026-12-16): the recordings by day, each with its first frame, length, size and
the flight it belongs to (its breaks, «Відкрити політ»), and how long the disk still lasts.

The folders and the flights are read off the screen's thread, each by itself (folder_asks): a disk that hangs hides only its
own recordings. The first frame and the length are taken there too, once per file, one file at a time, and kept in a cache
folder."""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImage

import app_paths
import os

import crash_mp4
import dvr
import dvr_join
import flight_journal
import flight_log
from dvr_runtime import BITRATES, LOW_SPACE_BYTES
from folder_asks import NO_ANSWER, FolderAsks, folder_key
from json_store import read_json_dict, write_json_atomic

AUDIO_BITRATE = 128_000
THUMB_WIDTH = 192
PREVIEW_S = 8.0  # previews are not taken from a folder that gives no first frame within this, until it gives it
PICTURE_S = 2.0  # a video with no picture to be decoded is left after this
FOLDER_S = 5.0  # a folder that gives no list within this is named, and the others are shown


def size_text(size: int) -> str:
    if size >= 1024**3:
        return f"{size / 1024**3:.1f} ГБ".replace(".", ",")
    mb = size / 1024**2
    return f"{mb:.0f} МБ" if mb >= 10 else f"{mb:.1f} МБ".replace(".", ",")


def disk_estimate(used: int, free: int | None, total: int | None, quality: str) -> dict:
    """{text, low, used: the disk's filled share 0..1}: the hours are what still fits at the chosen quality."""
    text = f"Зайнято записами {size_text(used)}"
    if free is None:
        return {"text": text, "low": False, "filled": 0.0}
    seconds = free * 8 / (BITRATES.get(quality, BITRATES["high"]) + AUDIO_BITRATE)
    if seconds >= 3600:
        left = f"~{seconds / 3600:.0f} год"
    else:
        left = f"~{int(seconds // 60)} хв"
    return {
        "text": f"{text} · вільного місця на {left} запису",
        "low": free < LOW_SPACE_BYTES,
        "filled": round(1 - free / total, 3) if total else 0.0,
    }


def with_silent(disk: dict, folders: list[str]) -> dict:
    """The line over the list names the folders whose disk gives no answer: their recordings are not in it now."""
    if not folders:
        return disk
    which = ", ".join(folders)
    return {**disk, "low": True, "text": f"Диск не відповідає, його записів тут зараз немає: {which}. {disk['text']}"}


def last_second(folder: Path) -> float | None:
    """The time of the last second a flight has written; None = not one."""
    try:
        with open(folder / "seconds.jsonl", "rb") as file:
            file.seek(max(0, file.seek(0, os.SEEK_END) - 64 * 1024))
            lines = file.read().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            return float(json.loads(line)["t"])
        except (KeyError, TypeError, ValueError):
            continue  # cut by a crash
    return None


def flight_spans(box_folder: Path) -> list[dict]:
    """Every flight of the black box with its start, end and, when it finished, its breaks."""
    try:
        folders = [p for p in Path(box_folder).iterdir() if (p / flight_log.HEADER).exists()]
    except OSError:
        return []
    spans = []
    for folder in folders:
        try:
            start = datetime.strptime(folder.name[:19], "%Y-%m-%d_%H-%M-%S")
        except ValueError:
            continue
        summary = flight_log.read_summary(folder)
        try:
            end = datetime.strptime(summary.get("ended", ""), "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            # It runs, or its station was closed in flight: up to its last second. Without one it has no videos.
            seconds = summary.get("durationS") or last_second(folder)
            if seconds is None:
                continue
            end = start + timedelta(seconds=float(seconds))
        breaks = int(summary.get("breaks", summary.get("outages", 0)) or 0) if summary else -1
        spans.append(
            {
                "path": str(folder),
                "start": start,
                "end": end,
                "breaks": breaks,
                "camera": summary.get("camera")
                or flight_log.read_json_dict(folder / flight_log.HEADER).get("camera", ""),
            }
        )
    return spans


def match_flight(spans: list[dict], start: datetime, end: datetime) -> dict | None:
    """The flight the recording overlaps most."""
    best, most = None, None
    for span in spans:
        overlap = (min(end, span["end"]) - max(start, span["start"])).total_seconds()
        if overlap >= 0 and (most is None or overlap > most):
            best, most = span, overlap
    return best


def scan(
    folder: str, box_folder: str, today: date, skip: str = "", states: dict | None = None, moved=()
) -> tuple[list[dict], int]:
    """(recordings newest first, their total size). A record still in parts (dvr_join) is one line too, with a note:
    «запис збирається…» while the station joins it (``states``: dvr_runtime.parts_states), «запис у N частинах» when
    it could not; the one being recorded now is not listed. ``moved``: recordings that went to a spare folder."""
    rows, used = look(folder, states, moved)
    return listing(rows, flight_spans(Path(box_folder)), today, skip), used


def look(folder: str | None, states: dict | None = None, moved=()) -> tuple[list, int]:
    """What is on the disk of ``folder`` and of the ``moved`` recordings: ([(time, path, size, its time in ns, note)],
    their total size)."""
    rows, used, files = [], 0, []
    if folder is not None:
        for directory in dvr_join.leftovers([folder]):
            state = (states or {}).get(os.path.normcase(str(directory)), "")
            info = dvr_join.describe(directory)
            used += info["bytes"]
            if state != "recording" and info["parts"]:
                note = "запис збирається…" if state == "joining" else dvr_join.parts_text(info["parts"])
                rows.append((info["mtime"], directory, info["bytes"], int(info["mtime"] * 1e9), note))
        try:
            files = [p for p in Path(folder).iterdir() if p.suffix.lower() in (".mp4", ".mkv") and p.is_file()]
        except OSError:
            files = []
    here = {os.path.normcase(str(path)) for path in files}
    files += [p for p in dvr.files_of(moved) if os.path.normcase(str(p)) not in here]
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        rows.append((stat.st_mtime, path, stat.st_size, stat.st_mtime_ns, ""))
        used += stat.st_size
    return rows, used


def listing(rows: list, spans: list[dict], today: date, skip: str = "") -> list[dict]:
    """The rows of ``look`` as «Відео» shows them (no disk is asked)."""
    found = []
    for mtime, path, size, mtime_ns, note in sorted(rows, key=lambda row: row[0], reverse=True):
        if str(path) == skip or len(found) >= 500:
            continue
        written = datetime.fromtimestamp(mtime)
        span = flight_journal.recording_span(dvr_join.final_path(path) if note else path, written)
        start, end = span if span else (written, written)
        flight = match_flight(spans, start, end)
        name = flight["camera"] if flight else ""
        if not name and path.name.startswith("FPV_") and path.name.count("_") >= 3:
            name = path.name.split("_")[1]
        key = hashlib.sha1(f"{path}|{size}|{mtime_ns}".encode()).hexdigest()[:20]
        found.append(
            {
                "path": str(path),
                "key": key,
                "day": flight_log.day_label(start.date(), today),
                "time": start.strftime("%H:%M"),
                "camera": name or "Камера",
                "size": size_text(size),
                "flight": flight["path"] if flight else "",
                "breaks": flight["breaks"] if flight else -1,
                "note": note,  # '' for a video file; a record in parts says what it waits for (its path is the folder)
            }
        )
    return found


def first_picture(path: str, picture: Path, stop: threading.Event) -> tuple[bool | None, float]:
    """(the first frame of ``path`` is saved as ``picture``, a small JPEG; the video's length in seconds). None: there was
    no time for it, or the disk did not read: another time there may be one."""
    import av  # noqa: PLC0415 - PyAV only when a video is looked at

    seconds = 0.0
    try:
        with av.open(path) as container:
            until = time.monotonic() + PICTURE_S  # the disk may have slept until now
            seconds = max(0, container.duration or 0) / av.time_base
            if not container.streams.video:
                return False, seconds
            stream = container.streams.video[0]
            stream.codec_context.thread_count = 1  # a flight may run beside it
            for packet in container.demux(stream):
                if stop.is_set() or time.monotonic() > until:
                    return None, seconds
                for frame in packet.decode():
                    height = max(1, round(THUMB_WIDTH * frame.height / frame.width))
                    small = frame.reformat(THUMB_WIDTH, height, "rgb24").to_ndarray().tobytes()
                    image = QImage(small, THUMB_WIDTH, height, 3 * THUMB_WIDTH, QImage.Format_RGB888)
                    picture.parent.mkdir(parents=True, exist_ok=True)
                    return image.save(str(picture), "JPG", 85), seconds
    except OSError:
        return None, seconds
    except (av.FFmpegError, ValueError):
        pass
    return False, seconds


def _preview(path: str, cache: Path, key: str, stop: threading.Event) -> tuple[str, float]:
    if crash_mp4.is_unfinished(path):
        return "", 0.0  # FFmpeg reads a cut one from end to end; it gets its picture when it is mended
    picture = cache / f"{key}.jpg"
    saved, seconds = first_picture(path, picture, stop)
    if (saved or seconds) and saved is not None and not stop.is_set():
        try:
            write_json_atomic(cache / f"{key}.json", {"seconds": seconds})
        except OSError:
            pass
    return str(picture) if saved else "", seconds


class Previewer(QObject):
    """The first frame (a small JPEG) and the length of one video at a time, read in a lane of its own beside its folder's
    questions: a video that takes long says nothing of its disk, whose list and deletions go on meanwhile. ``allowed``:
    False = no new one now."""

    done = Signal(str, str, float)  # key, the picture file ("" = none), seconds

    def __init__(self, cache: Path, asks: FolderAsks, allowed=lambda: True):
        super().__init__()
        self.cache = Path(cache)
        self._asks = asks
        self._allowed = allowed
        self._queue: list[tuple[str, str]] = []
        self._current: tuple[str, str] | None = None
        self._stop = threading.Event()

    def ask(self, items: list[tuple[str, str]]):
        """[(key, path)]: what is not cached yet; replaces what waited before."""
        self._queue = [item for item in items if item != self._current or self._stop.is_set()]
        self._next()

    def go_on(self):
        """``allowed`` may say another thing now."""
        self._next()

    def release(self, path: str):
        """The file is about to be deleted: let go of it."""
        self._queue = [item for item in self._queue if item[1] != path]
        if self._current and self._current[1] == path:
            self._stop.set()

    def _next(self):
        if self._current is not None or not self._queue or not self._allowed():
            return
        key, path = self._current = self._queue.pop(0)
        self._stop = threading.Event()
        work = partial(_preview, path, self.cache, key, self._stop)
        folder = Path(path).parent
        if self._asks.silent(folder):
            self._took(NO_ANSWER)
        else:
            self._asks.ask(folder / ":previews:", work, self._took, PREVIEW_S, slow=True)

    def _took(self, answer):
        key, _ = self._current
        self._current = None
        # No answer: the disk is silent, the picture is asked for again with the next list.
        if answer is not NO_ANSWER and not self._stop.is_set():
            self.done.emit(key, *(answer or ("", 0.0)))
        QTimer.singleShot(0, self, self._next)


class VideoLibrary(QObject):
    changed = Signal()
    previewsChanged = Signal()

    def __init__(self, dvr_runtime, black_box, cache=None, previewer=None, run_async=True, today=date.today):
        super().__init__()
        self._dvr = dvr_runtime
        self._box = black_box
        self._cache = Path(cache) if cache else app_paths.ACCOUNT_DATA / "video-thumbs"
        # One memory of the disks that hang; a test reads them at once.
        self._asks = dvr_runtime.asks if run_async else FolderAsks(lambda job: job())
        self._reload = None  # the newest reload
        self._spans: dict[str, list] = {}  # black box folder -> its flights as read last
        self._today = today
        self._items: list[dict] = []
        self._previews: dict[str, dict] = {}
        self._disk: dict = {"text": "", "low": False, "filled": 0.0}
        self._opened = False
        self._previewer = previewer or Previewer(self._cache, self._asks, self._may_preview)
        self._previewer.done.connect(self._previewed)
        if previewer is None:
            dvr_runtime.recordingChanged.connect(self._previewer.go_on)
            black_box.changed.connect(self._previewer.go_on)
        dvr_runtime.recordingsChanged.connect(self._follow)

    @Property("QVariantList", notify=changed)
    def items(self):
        return list(self._items)

    @Property("QVariantMap", notify=previewsChanged)
    def previews(self):
        """key -> {picture (a file URL), duration}; apart from items so the list does not jump while they come."""
        return dict(self._previews)

    @Property("QVariantMap", notify=changed)
    def disk(self):
        return dict(self._disk)

    def _may_preview(self):
        """Not while a flight or a recording is on: the processor and the disk are theirs."""
        return not self._dvr.recording and not self._box.active

    def _follow(self):
        if self._opened:
            self.reload()

    @Slot()
    def leave(self):
        """«Відео» is closed: nobody waits for its pictures."""
        self._opened = False
        self._previewer.ask([])

    @Slot()
    def reload(self):
        self._opened = True
        folder, box = self._dvr.folder, self._box.folder
        quality = self._dvr.options.get("quality", "high")
        writing = str(self._dvr._path or "") if self._dvr.recording else ""
        today = self._today()
        states = self._dvr.parts_states() if hasattr(self._dvr, "parts_states") else {}
        moved = {}  # the spare folders, each with the recordings that went there
        for path in self._dvr.moved_recordings() if hasattr(self._dvr, "moved_recordings") else []:
            if folder_key(Path(path).parent) != folder_key(folder):
                moved.setdefault(folder_key(Path(path).parent), []).append(path)
        this = self._reload = object()
        names = {"": folder, **{key: str(Path(paths[0]).parent) for key, paths in moved.items()}}
        answers = {}  # by folder; "" is the chosen one
        anew = []  # the flights read now

        def chosen():
            rows, used = look(folder, states)
            place = Path(folder)
            while not place.exists() and place.parent != place:
                place = place.parent
            try:
                usage = shutil.disk_usage(str(place))
            except OSError:
                return rows, used, None, None
            return rows, used, usage.free, usage.total

        def take(key, answer):
            if this is not self._reload:
                return
            if key == "flights":
                if isinstance(answer, list):
                    self._spans = {folder_key(box): answer}
                    anew.append(True)
            else:
                answers[key] = answer
            if len(answers) == len(names):  # the recordings do not wait for the flights: those are added when they come
                compose()

        def compose():
            known = [answer for answer in answers.values() if isinstance(answer, tuple)]
            silent = [name for key, name in names.items() if answers[key] is NO_ANSWER]
            # One remembered without its summary has ended since, nobody knows yet when: it would take the next one's videos.
            spans = [span for span in self._spans.get(folder_key(box), []) if anew or span["breaks"] != -1]
            rows = [row for answer in known for row in answer[0]]
            used = sum(answer[1] for answer in known)
            own = answers[""] if isinstance(answers[""], tuple) else (None, 0, None, None)

            known_pictures = set(self._previews)

            def work():
                items = listing(rows, spans, today, writing)
                wanted = [i["key"] for i in items if i["key"] not in known_pictures and not i["note"]]
                return items, disk_estimate(used, *own[2:], quality), self._cached(wanted)

            def done(result):
                if this is self._reload and isinstance(result, tuple):
                    self._show(result[0], with_silent(result[1], silent), result[2])

            self._asks.ask("", work, done, slow=True)  # hundreds of rows: not on the screen's thread

        def ask(key, place, work):
            one = partial(take, key)
            self._asks.ask(place, work, one, FOLDER_S, slow=True, late=one, name="videos")

        ask("flights", box, lambda: flight_spans(Path(box)))
        ask("", folder, chosen)
        for key, paths in moved.items():
            ask(key, names[key], partial(look, None, None, paths))

    def _cached(self, keys):
        """{key: (picture, seconds)} of the videos that were looked at before."""
        known = {}
        for key in keys:
            meta = read_json_dict(self._cache / f"{key}.json")
            if meta:
                picture = self._cache / f"{key}.jpg"
                known[key] = (str(picture) if picture.exists() else "", meta.get("seconds", 0))
        return known

    def _show(self, items, disk, cached):
        self._items, self._disk = items, disk
        for key, (picture, seconds) in cached.items():
            self._remember(key, picture, seconds)
        # A record in parts has no picture yet.
        missing = [(i["key"], i["path"]) for i in items if i["key"] not in self._previews and not i["note"]]
        self.changed.emit()
        self.previewsChanged.emit()
        self._previewer.ask(missing if self._opened else [])

    def _remember(self, key, picture, seconds):
        self._previews[key] = {
            "picture": QUrl.fromLocalFile(picture).toString() if picture else "",
            "duration": dvr.format_duration(seconds) if seconds else "",
        }

    @Slot(str, str, float)
    def _previewed(self, key, picture, seconds):
        self._remember(key, picture, seconds)
        self.previewsChanged.emit()

    @Slot(str)
    def release(self, path):
        self._previewer.release(path)
