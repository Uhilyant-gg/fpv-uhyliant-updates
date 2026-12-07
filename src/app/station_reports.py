"""«Польотні логи» → «Звіти» (owner, 2026-12-05, «менше кнопок», option А): no «Звіт…» buttons anywhere; the station
writes its reports by itself and lists them here, newest first:

- the camera before and after every flashing (over the network: firmware_update_session; through an adapter or a
  programmer: camera_flash), with the station's diagnostics at that moment;
- crash reports (crash_report.py, DATA/crash-reports);
- a link report after a flight that had link problems (outages from link_doctor, a bad link test or another problem
  of the silent check at «Почати політ»);
- «Камера зникла» (camera_journal): the station's last actions on a camera that stopped answering, completed when it
  answers again (how long it was gone, whether it restarted, the camera's own log of what happened).

Every report is a sanitised JSON file (diagnostics_bundle.export_bundle): passwords and keys never go in.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from diagnostics_bundle import export_bundle

KEEP = 100  # station reports kept, newest first (crash reports keep their own 50)
TITLES = {
    "camera-before-flash": "Камера перед прошивкою",
    "camera-after-flash": "Камера після прошивки",
    "link-problems": "Проблеми зі зв’язком у польоті",
    "crash": "Збій програми",
    "group-create": "Не вдалося створити групу",
    "camera-lost": "Камера зникла",
}
CRASH_KINDS = {
    "error": "помилка в програмі",
    "thread-error": "помилка у фоновому потоці",
    "screen-error": "помилка на екрані",
    "freeze": "екран не відповідав",
    "crash": "програма аварійно закрилася",
    "abnormal-exit": "програма закрилася не звичайно",
}
# The network update: these states mean the camera is being written / the update ended.
SESSION_WRITING = ("executing",)
SESSION_ENDED = ("verified", "error", "blocked")


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class StationReports(QObject):
    changed = Signal()

    def __init__(self, folder, crash_folder, diagnostics=None, version="", wall=time.time):
        super().__init__()
        self.folder = Path(folder)
        self.crash_folder = Path(crash_folder)
        self._diagnostics = diagnostics
        self._version = version
        self._wall = wall
        self._seq = 0
        self._items: list[dict] = []
        self._session_state = ""
        self._flash = None
        self._flash_writing = False
        self._flight_lines: list[str] = []
        self._flight_extra: dict = {}
        self._box_active = False
        self.refresh()

    # --- the list ----------------------------------------------------------------------------------------
    @Property("QVariantList", notify=changed)
    def items(self):
        return list(self._items)

    @Property(str, constant=True)
    def folderText(self):
        return str(self.folder)

    @Slot()
    def refresh(self):
        rows = []
        for path in self.folder.glob("*.json") if self.folder.is_dir() else []:
            data = _read_json(path)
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
            data = _read_json(path)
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
        rows.sort(key=lambda r: (r["time"], Path(r["path"]).name), reverse=True)
        self._items = rows
        self.changed.emit()

    @Slot(str)
    def openReport(self, path):
        if any(r["path"] == path for r in self._items):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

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
    def watch_firmware_session(self, session):
        """The network update (firmware_update_session): before = it starts writing, after = it ended."""
        session.changed.connect(lambda: self._session_changed(session))

    def _session_changed(self, session):
        result = dict(getattr(session, "result", {}) or {})
        state = str(result.get("state") or "")
        if state == self._session_state:
            return
        before, self._session_state = self._session_state, state
        transaction = dict(result.get("transaction") or {})
        extra = {
            "camera": {k: transaction.get(k) for k in ("deviceId", "host", "platform", "sensor") if k in transaction}
        }
        if state in SESSION_WRITING and before not in SESSION_WRITING:
            self.write("camera-before-flash", "Оновлення через мережу почалося", extra)
        elif state in SESSION_ENDED and before in SESSION_WRITING + ("reboot-pending", "rediscovering"):
            ok = state == "verified"
            observed = str(result.get("observedFirmware") or "")
            summary = "Оновлення через мережу: " + (
                "камера працює" + (f", прошивка {observed}" if observed else "") if ok else "зупинилося"
            )
            self.write("camera-after-flash", summary, dict(extra, update=result), problem=not ok)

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
            self.flightEnded()
        self._box_active = active

    @Slot()
    def flightEnded(self):
        lines, extra = self._flight_lines, self._flight_extra
        self._flight_lines, self._flight_extra = [], {}
        if lines:
            summary = f"Проблем: {len(lines)} · " + lines[0]
            self.write("link-problems", summary, dict(extra, lines=lines), problem=True)
