"""«Польотні логи» → «Звіти» (owner, 2026-12-05, «менше кнопок», option А): no «Звіт…» buttons anywhere; the station
writes its reports by itself and lists them here, newest first:

- the camera before and after every flashing through an adapter or a programmer (camera_flash), with the station's diagnostics at that moment;
- crash reports (crash_report.py, DATA/crash-reports);
- a link report after a flight that had link problems (outages from link_doctor, a bad link test or another problem
  of the silent check at «Почати політ»);
- «Камера зникла» (camera_journal): the station's last actions on a camera that stopped answering, completed when it
  answers again (how long it was gone, whether it restarted, the camera's own log of what happened).

Every report is a sanitised JSON file (diagnostics_bundle.export_bundle): passwords and keys never go in.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication

from diagnostics_bundle import _sanitize, export_bundle
from flight_log import day_label
from json_store import read_json_dict

KEEP = 100  # station reports kept, newest first (crash reports keep their own 50)
TITLES = {
    "camera-before-flash": "Камера перед прошивкою",
    "camera-after-flash": "Камера після прошивки",
    "link-problems": "Проблеми зі зв’язком у польоті",
    "crash": "Збій програми",
    "group-create": "Не вдалося створити групу",
    "camera-lost": "Камера зникла",
    "camera-restart": "Камера перезапустилась",
    "control": "Керування дроном між станціями",
}
# The row's icon (Icon.qml) by what the report is about.
ICONS = {
    "camera-before-flash": "cpu",
    "camera-after-flash": "cpu",
    "link-problems": "wifi",
    "crash": "alert-triangle",
    "group-create": "users",
    "control": "users",
    "camera-lost": "camera",
    "camera-restart": "camera",
}
COPY_LIMIT = 40_000  # what fits a chat message
CRASH_KINDS = {
    "error": "помилка в програмі",
    "thread-error": "помилка у фоновому потоці",
    "screen-error": "помилка на екрані",
    "freeze": "екран не відповідав",
    "crash": "програма аварійно закрилася",
    "abnormal-exit": "програма закрилася не звичайно",
}
# The network update: these states mean the camera is being written / the update ended.


_read_json = read_json_dict


def day_of(text: str, today: date) -> str:
    """«Сьогодні», «Вчора» or «28 листопада 2026» of a report's «YYYY-MM-DD HH:MM:SS»."""
    try:
        return day_label(datetime.strptime(str(text)[:10], "%Y-%m-%d").date(), today)
    except ValueError:
        return "Без дати"


def what_happened(data: dict, kind: str) -> list[str]:
    """The report in plain lines."""
    if kind == "crash":
        lines = [CRASH_KINDS.get(str(data.get("kind") or ""), "збій програми")]
        if data.get("version"):
            lines.append("Версія станції " + str(data["version"]))
        text = str(data.get("text") or "").strip().splitlines()
        if text:
            lines.append("Технічний рядок: " + text[-1][:200])
        return lines
    lines = [str(data.get("summary") or "")]
    lines += [str(line) for line in data.get("lines") or []]
    state = data.get("lastState") or {}
    if isinstance(state, dict) and state.get("text"):
        lines.append("Перед тим камера: " + str(state["text"]))
    return [line for line in lines if line]


def handled(data: dict, kind: str) -> dict:
    """{level, title, text}: did the station deal with it by itself."""

    def answer(level, title, text=""):
        return {"level": level, "title": title, "text": text}

    if data.get("expected"):
        return answer("ok", "Так було задумано", "Станція сама перезапускала камеру.")
    if kind == "crash":
        return answer("warn", "Станція лише записала збій", "Якщо повториться, скопіюйте звіт для Claude.")
    if kind == "link-problems":
        back = [o.get("back") or {} for o in data.get("recovery") or []]
        if back and all(value is not None for parts in back for value in parts.values()):
            return answer("ok", "Так: зв’язок повернувся сам")
        return answer("warn", "Не все: перевірте, що заважало", "Повного повернення зв’язку у звіті немає.")
    if kind == "camera-lost":
        returned = data.get("returned") or {}
        if returned.get("gapSeconds") is not None:
            return answer("ok", "Так: камера повернулась сама")
        return answer("bad", "Ні: камера не повернулась", "Перевірте живлення дрона і його зв’язок.")
    if kind == "camera-restart":
        if data.get("problem"):
            return answer("warn", "Камера піднялась сама, але причину варто перевірити")
        return answer("ok", "Так: камера піднялась сама")
    if kind == "camera-after-flash":
        if data.get("problem"):
            return answer("bad", "Ні: прошивка зупинилась", "Запустіть прошивку ще раз.")
        return answer("ok", "Так: прошивка записана")
    if kind == "camera-before-flash":
        return answer("ok", "Це запис перед прошивкою", "Нічого робити не треба.")
    if kind == "group-create":
        return answer("bad", "Ні: групу не створено", "Спробуйте створити її ще раз.")
    if data.get("problem"):
        return answer("warn", "Станція лише записала це")
    return answer("ok", "Нічого робити не треба")


def copy_text(title: str, data: dict, lines: list[str]) -> str:
    """The report for a chat: plain lines, then the whole record; passwords and keys never (the bundle's redaction)."""
    record = _sanitize(data)
    said = [f"Звіт станції FPV Uhyliant: {title}", f"Коли: {data.get('time', '')}", ""]
    said += [_sanitize(line) for line in lines]
    body = json.dumps(record, ensure_ascii=False, indent=1, default=str)
    text = "\n".join(said) + "\n\nПовний запис:\n" + body
    text = re.sub(r'(?i)([\\/]Users[\\/]+)[^\\/"]+', r"\1…", text)  # the Windows account's name stays on the PC
    return text if len(text) <= COPY_LIMIT else text[:COPY_LIMIT] + "\n… (обрізано)"


class StationReports(QObject):
    changed = Signal()
    _warmed = Signal()  # the reports were read in the background: the list is made on the screen's thread

    def __init__(
        self, folder, crash_folder, diagnostics=None, version="", wall=time.time, clipboard=None, background=False
    ):
        super().__init__()
        self._clipboard = clipboard or (lambda text: QGuiApplication.clipboard().setText(text))
        self.folder = Path(folder)
        self.crash_folder = Path(crash_folder)
        self._diagnostics = diagnostics
        self._version = version
        self._wall = wall
        self._seq = 0
        self._items: list[dict] = []
        self._flash = None
        self._flash_writing = False
        self._flight_lines: list[str] = []
        self._flight_extra: dict = {}
        self._box_active = False
        # path -> (its size and mtime, its data): a refresh reads only new or changed files (bench 2026-12-18: a
        # report written froze the screen 1029 ms while every report was read again on the GUI thread).
        self._read_cache: dict[str, tuple[tuple[int, int], dict]] = {}
        self._warmed.connect(self.refresh)
        if background:
            # The station's start (audit 2.1.48, L16): 150 reports read before the window appeared took 2.9 s on a
            # cold disk. They are read in a thread; the list fills a moment after the window is there.
            threading.Thread(target=self._warm, name="reports-read", daemon=True).start()
        else:
            self.refresh()

    def _warm(self):
        try:
            for folder in (self.folder, self.crash_folder):
                for path in folder.glob("*.json") if folder.is_dir() else []:
                    self._cached_json(path)
        except OSError:
            pass
        try:
            self._warmed.emit()
        except RuntimeError:
            pass  # the station closed meanwhile

    def _cached_json(self, path: Path) -> dict:
        try:
            st = path.stat()
            stamp = (st.st_size, st.st_mtime_ns)
        except OSError:
            return {}
        hit = self._read_cache.get(str(path))
        if hit is not None and hit[0] == stamp:
            return hit[1]
        data = _read_json(path)
        self._read_cache[str(path)] = (stamp, data)
        return data

    # --- the list ----------------------------------------------------------------------------------------
    @Property("QVariantList", notify=changed)
    def items(self):
        return list(self._items)

    @Slot()
    def refresh(self):
        rows = []
        seen = set()
        for path in self.folder.glob("*.json") if self.folder.is_dir() else []:
            seen.add(str(path))
            data = self._cached_json(path)
            kind = str(data.get("kind") or "")
            rows.append(
                {
                    "path": str(path),
                    "kind": kind,
                    "title": TITLES.get(kind, "Звіт станції"),
                    "time": str(data.get("time") or ""),
                    "detail": str(data.get("summary") or ""),
                    "problem": bool(data.get("problem")),
                }
            )
        for path in self.crash_folder.glob("*.json") if self.crash_folder.is_dir() else []:
            if path.name == "running.json":
                continue
            seen.add(str(path))
            data = self._cached_json(path)
            text = str(data.get("text") or "").strip().splitlines()
            rows.append(
                {
                    "path": str(path),
                    "kind": "crash",
                    "title": TITLES["crash"],
                    "time": str(data.get("time") or ""),
                    "detail": " · ".join(
                        p
                        for p in (
                            CRASH_KINDS.get(str(data.get("kind") or ""), str(data.get("kind") or "")),
                            ("версія " + str(data["version"])) if data.get("version") else "",
                            text[-1][:160] if text else "",
                        )
                        if p
                    ),
                    "problem": True,
                }
            )
        self._read_cache = {k: v for k, v in self._read_cache.items() if k in seen}
        rows.sort(key=lambda r: (r["time"], Path(r["path"]).name), reverse=True)
        today = date.fromtimestamp(self._wall())
        for row in rows:
            row["day"] = day_of(row["time"], today)
            row["clock"] = row["time"][11:16]
            row["icon"] = ICONS.get(row["kind"], "file-text")
        self._items = rows
        self.changed.emit()

    @Slot(str)
    def openReport(self, path):
        if any(r["path"] == path for r in self._items):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _report(self, path):
        row = next((r for r in self._items if r["path"] == path), None)
        if row is None:
            return None, {}
        return row, _read_json(Path(path))

    @Slot(str, result="QVariantMap")
    def details(self, path):
        row, data = self._report(path)
        if row is None:
            return {}
        return {
            "title": row["title"],
            "when": f"{row['day']}, {row['clock']}",
            "what": [_sanitize(line) for line in what_happened(data, row["kind"])],
            "handled": handled(data, row["kind"]),
        }

    @Slot(str, result=bool)
    def copyForClaude(self, path):
        row, data = self._report(path)
        if row is None:
            return False
        self._clipboard(copy_text(row["title"], data, what_happened(data, row["kind"])))
        return True

    @Slot()
    def openFolder(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    # --- writing -----------------------------------------------------------------------------------------
    def write(self, kind, summary, extra=None, problem=False) -> str:
        """One report; never raises (a report must never take the station down)."""
        try:
            self._seq += 1
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self._wall()))
            path = self.folder / f"{stamp}-{self._seq:03d}-{kind}.json"
            report = {
                "kind": kind,
                "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._wall())),
                "version": self._version,
                "summary": summary,
                "problem": bool(problem),
                **(extra or {}),
            }
            if self._diagnostics is not None:
                try:
                    report["diagnostics"] = self._diagnostics.build()
                except Exception:  # noqa: BLE001 - the report goes without them
                    report["diagnostics"] = {}
            export_bundle(path, report)
            self._prune()
            self.refresh()
            return str(path)
        except Exception:  # noqa: BLE001
            return ""

    def update(self, path, summary, extra=None) -> bool:
        """A report written earlier gets more (camera_journal: «повернулась через N с»); never raises."""
        try:
            target = Path(path)
            if not path or target.parent != self.folder or not target.is_file():
                return False
            report = _read_json(target)
            if not report:
                return False
            report.update(extra or {})
            report["summary"] = summary
            report["updated"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._wall()))
            export_bundle(target, report)
            self.refresh()
            return True
        except Exception:  # noqa: BLE001
            return False

    def _prune(self):
        files = sorted(self.folder.glob("*.json"), reverse=True)
        for old in files[KEEP:]:
            try:
                old.unlink()
            except OSError:
                pass

    # --- the camera before / after flashing ----------------------------------------------------------------
    def watch_camera_flash(self, flash):
        """Flashing through a USB-UART adapter or a programmer (camera_flash): before = the «flash» step starts
        writing, after = that step ended (done or stopped)."""
        self._flash = flash
        flash.changed.connect(self._flash_changed)

    def _flash_changed(self):
        flash = self._flash
        steps = list(flash.steps or [])
        step = int(flash.step)
        key = steps[step]["key"] if 0 <= step < len(steps) else ""
        extra = {"way": {"uart": "USB-UART адаптер", "clip": "програматор"}.get(flash.way, flash.way)}
        if key == "flash" and flash.busy and not self._flash_writing:
            self._flash_writing = True
            self.write(
                "camera-before-flash",
                "Прошивка через " + extra["way"] + " почалася",
                dict(extra, backup=flash.backupPath),
            )
        elif self._flash_writing and not flash.busy:
            self._flash_writing = False
            ok = key == "done"
            self.write(
                "camera-after-flash",
                (
                    "Прошивка через "
                    + extra["way"]
                    + (" записана" if ok else " зупинилася")
                    + (": " + flash.message if flash.message else "")
                ),
                dict(extra, message=flash.message, log=flash.log),
                problem=not ok,
            )

    # --- the link after a flight ------------------------------------------------------------------------------
    def watch_flight(self, black_box, link_doctor):
        """Outages are collected while the flight screen is open; a report is written when it closes, only if
        there were problems."""
        link_doctor.outageRecorded.connect(self.noteLinkProblem)
        black_box.changed.connect(lambda: self._box_changed(black_box))

    @Slot(str)
    def noteLinkProblem(self, line):
        line = str(line or "").strip()
        if line:
            self._flight_lines.append(line)
            del self._flight_lines[:-100]

    @Slot("QVariantMap")
    def notePreflight(self, result):
        """The silent check at «Почати політ»: kept for this flight's report."""
        self._flight_extra["preflight"] = dict(result or {})
        for problem in (result or {}).get("problems") or []:
            self.noteLinkProblem(
                "Перед польотом: " + str(problem.get("label", "")) + " — " + str(problem.get("text", ""))
            )

    def _box_changed(self, black_box):
        active = bool(getattr(black_box, "active", False))
        if active and not self._box_active:
            self._flight_lines, self._flight_extra = [], {}
        elif self._box_active and not active:
            # How fast the link came back each time (flight_verdict.recovery), from the flight just summed up.
            back = ((getattr(black_box, "lastSummary", None) or {}).get("verdict") or {}).get("recovery") or {}
            if back.get("text") and self._flight_lines:
                self._flight_lines += [back["text"]] + list(back.get("lines") or [])
                self._flight_extra["recovery"] = back.get("outages") or []
            self.flightEnded()
        self._box_active = active

    @Slot()
    def flightEnded(self):
        lines, extra = self._flight_lines, self._flight_extra
        self._flight_lines, self._flight_extra = [], {}
        if lines:
            summary = f"Проблем: {len(lines)} · " + lines[0]
            self.write("link-problems", summary, dict(extra, lines=lines), problem=True)
