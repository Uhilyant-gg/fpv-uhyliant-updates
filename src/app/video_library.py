"""«Польотні логи» → «Відео» (owner, 2026-12-16): the recordings by day, each with its first frame, length, size and
the flight it belongs to (its breaks, «Відкрити політ»), and how long the disk still lasts.

The folder and the flights are read in a thread. The first frame and the length are taken once per file by Qt's own
player (it decodes in its own threads), one file at a time, and kept in a cache folder."""

from __future__ import annotations

import hashlib
import shutil
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import Property, QObject, Qt, QTimer, QUrl, Signal, Slot

import app_paths
import os

import dvr
import dvr_join
import flight_journal
import flight_log
from dvr_runtime import BITRATES, LOW_SPACE_BYTES
from json_store import read_json_dict, write_json_atomic

AUDIO_BITRATE = 128_000
THUMB_WIDTH = 192
PREVIEW_TIMEOUT_MS = 8000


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
            end = start + timedelta(seconds=float(summary.get("durationS") or 3 * 3600))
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
    found, used = [], 0
    waiting = []
    for directory in dvr_join.leftovers([folder]):
        state = (states or {}).get(os.path.normcase(str(directory)), "")
        info = dvr_join.describe(directory)
        used += info["bytes"]
        if state != "recording" and info["parts"]:
            note = "запис збирається…" if state == "joining" else dvr_join.parts_text(info["parts"])
            waiting.append((directory, info, note))
    try:
        files = [p for p in Path(folder).iterdir() if p.suffix.lower() in (".mp4", ".mkv") and p.is_file()]
    except OSError:
        files = []
    here = {os.path.normcase(str(path)) for path in files}
    files += [p for p in dvr.files_of(moved) if os.path.normcase(str(p)) not in here]
    stats = []
    for path in files:
        try:
            stats.append((path, path.stat()))
        except OSError:
            continue
    spans = flight_spans(Path(box_folder))
    rows = [(stat.st_mtime, path, stat.st_size, stat.st_mtime_ns, "") for path, stat in stats]
    rows += [(info["mtime"], d, info["bytes"], int(info["mtime"] * 1e9), note) for d, info, note in waiting]
    for mtime, path, size, mtime_ns, note in sorted(rows, key=lambda row: row[0], reverse=True):
        if not note:
            used += size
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
    return found, used


class Previewer(QObject):
    """The first frame (a small JPEG) and the length of one video at a time, with Qt's own player."""

    done = Signal(str, str, float)  # key, the picture file ("" = none), seconds

    def __init__(self, cache: Path):
        super().__init__()
        self.cache = Path(cache)
        self._queue: list[tuple[str, str]] = []
        self._current: tuple[str, str] | None = None
        self._player = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PREVIEW_TIMEOUT_MS)
        self._timer.timeout.connect(lambda: self._finish(""))

    def ask(self, items: list[tuple[str, str]]):
        """[(key, path)]: what is not cached yet; replaces what waited before."""
        self._queue = [item for item in items if item != self._current]
        self._next()

    def release(self, path: str):
        """The file is about to be deleted: let go of it."""
        self._queue = [item for item in self._queue if item[1] != path]
        if self._current and self._current[1] == path:
            self._finish("", tell=False)

    def _next(self):
        if self._current is not None or not self._queue:
            return
        from PySide6.QtMultimedia import QMediaPlayer, QVideoSink

        if self._player is None:
            self._player = QMediaPlayer(self)
            self._sink = QVideoSink(self)
            self._player.setVideoSink(self._sink)
            self._sink.videoFrameChanged.connect(self._frame)
            self._player.errorOccurred.connect(lambda *_: self._finish(""))
        self._current = self._queue.pop(0)
        self._timer.start()
        self._player.setSource(QUrl.fromLocalFile(self._current[1]))
        self._player.play()

    def _frame(self, frame):
        if self._current is None or not frame.isValid():
            return
        image = frame.toImage()
        if image.isNull():
            return
        picture = self.cache / f"{self._current[0]}.jpg"
        try:
            self.cache.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        ok = image.scaledToWidth(THUMB_WIDTH, Qt.SmoothTransformation).save(str(picture), "JPG", 85)
        self._finish(str(picture) if ok else "")

    def _finish(self, picture: str, tell: bool = True):
        if self._current is None:
            return
        key, _ = self._current
        seconds = max(0, self._player.duration()) / 1000
        self._current = None
        self._timer.stop()
        self._player.stop()
        self._player.setSource(QUrl())
        if tell:
            if picture or seconds:
                try:
                    write_json_atomic(self.cache / f"{key}.json", {"seconds": seconds})
                except OSError:
                    pass
            self.done.emit(key, picture, seconds)
        QTimer.singleShot(0, self._next)


class VideoLibrary(QObject):
    changed = Signal()
    previewsChanged = Signal()
    _scanned = Signal(object)  # from the worker thread

    def __init__(self, dvr_runtime, black_box, cache=None, previewer=None, run_async=True, today=date.today):
        super().__init__()
        self._dvr = dvr_runtime
        self._box = black_box
        self._cache = Path(cache) if cache else app_paths.ACCOUNT_DATA / "video-thumbs"
        self._run_async = run_async
        self._today = today
        self._items: list[dict] = []
        self._previews: dict[str, dict] = {}
        self._disk: dict = {"text": "", "low": False, "filled": 0.0}
        self._opened = False
        self._previewer = previewer or Previewer(self._cache)
        self._previewer.done.connect(self._previewed)
        self._scanned.connect(self._show)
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

    def _follow(self):
        if self._opened:
            self.reload()

    @Slot()
    def reload(self):
        self._opened = True
        folder, box = self._dvr.folder, self._box.folder
        quality = self._dvr.options.get("quality", "high")
        writing = str(self._dvr._path or "") if self._dvr.recording else ""
        today = self._today()
        states = self._dvr.parts_states() if hasattr(self._dvr, "parts_states") else {}

        moved = self._dvr.moved_recordings() if hasattr(self._dvr, "moved_recordings") else []

        def work():
            items, used = scan(folder, box, today, writing, states, moved)
            place = Path(folder)
            while not place.exists() and place.parent != place:
                place = place.parent
            try:
                usage = shutil.disk_usage(str(place))
                free, total = usage.free, usage.total
            except OSError:
                free = total = None
            self._scanned.emit((items, disk_estimate(used, free, total, quality)))

        if self._run_async:
            threading.Thread(target=work, name="video-library", daemon=True).start()
        else:
            work()

    @Slot(object)
    def _show(self, result):
        self._items, self._disk = result
        missing = []
        for item in self._items:
            key = item["key"]
            if key in self._previews or item.get("note"):
                continue  # a record in parts has no picture yet
            meta = read_json_dict(self._cache / f"{key}.json")
            if meta:
                picture = self._cache / f"{key}.jpg"
                self._remember(key, str(picture) if picture.exists() else "", meta.get("seconds", 0))
            else:
                missing.append((key, item["path"]))
        self.changed.emit()
        self.previewsChanged.emit()
        self._previewer.ask(missing)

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
