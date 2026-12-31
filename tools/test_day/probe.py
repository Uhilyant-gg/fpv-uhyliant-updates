"""The part of a scenario that runs ON a PC: the same file on this computer and, copied over SSH, on another one.

    python probe.py job.json      does the job, writes its result to the job's «out» (or prints it)
    python probe.py clock         answers every line of its input with this PC's time (how far the two clocks are apart)

Only Python's own library on Windows; beside it lie trial_ctl.py, trial_rules.py and flight_recorder.py (scenario.py puts
them there). It reads what the station writes itself (the flight's black box, crash reports), Windows' log of crashes and
the processes. It starts and ends only stations of its own, and presses only what the trial station's test mode allows.
No address, mail, coordinate, name of a person or of a camera leaves here: states, numbers and texts passed through hide().
"""

from __future__ import annotations

import ctypes
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _place in (HERE, HERE.parent, HERE.parent / "trial_station", HERE.parents[1] / "src" / "app"):
    if _place.is_dir() and str(_place) not in sys.path:
        sys.path.append(str(_place))

import flight_recorder  # noqa: E402
import trial_ctl  # noqa: E402
import trial_rules  # noqa: E402

WINDOWS = sys.platform == "win32"
STATION = "fpv-uhyliant"
LATE_S = 15  # Windows writes a crash into its log up to this late: asked at once it says «none»
SETTLED_S = 15  # the picture's first seconds in a flight are not judged
ROW_GAP_S = 1.6  # the black box writes once a second
FRESH_S = 5
WIZARD_S = 5  # on empty data the first-run wizard opens this soon after the first answer (seen within 1 s)
SEEN_S = 0.7  # an opened window works on for a moment: its stops are watched too
STEP_S = 0.03


def hide(text) -> str:
    text = re.sub(r"\S+@\S+", "<пошта>", str(text or ""))
    text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<адреса>", text)
    text = re.sub(r"(?i)(?<![\w:])(?:[0-9a-f]{0,4}:){3,7}[0-9a-f]{0,4}(?![\w:])", "<адреса>", text)
    text = re.sub(r"-?\b\d{1,3}[.,]\d{4,}\b", "<число>", text)
    text = re.sub(r"(?i)([a-z]:[\\/]+users[\\/]+|/home/)[^\\/\s\"']+", r"\1<ім’я>", text)
    return " ".join(text.split())[:200]


def numbers(values) -> dict | None:
    v = sorted(x for x in values if isinstance(x, (int, float)) and not isinstance(x, bool))
    if not v:
        return None
    at = lambda part: v[min(len(v) - 1, int(len(v) * part))]  # noqa: E731
    return {"n": len(v), "min": v[0], "med": at(0.5), "p95": at(0.95), "p99": at(0.99), "max": v[-1]}


# --- processes ----------------------------------------------------------------------------------------------
class _Entry(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_uint32),
        ("usage", ctypes.c_uint32),
        ("pid", ctypes.c_uint32),
        ("heap", ctypes.c_size_t),
        ("module", ctypes.c_uint32),
        ("threads", ctypes.c_uint32),
        ("parent", ctypes.c_uint32),
        ("priority", ctypes.c_long),
        ("flags", ctypes.c_uint32),
        ("name", ctypes.c_wchar * 260),
    ]


class _Memory(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("faults", ctypes.c_uint32)] + [(f"m{i}", ctypes.c_size_t) for i in range(8)]


class _Status(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [(f"m{i}", ctypes.c_uint64) for i in range(7)]


def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = k.OpenProcess.restype = ctypes.c_void_p
    for f in (k.Process32FirstW, k.Process32NextW, k.GetExitCodeProcess, k.K32GetProcessMemoryInfo):
        f.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + ([ctypes.c_uint32] if f is k.K32GetProcessMemoryInfo else [])
    k.GetProcessTimes.argtypes = [ctypes.c_void_p] * 5
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    return k


class Process:
    """One process, held open: its number cannot go to another one, and its exit code can be read afterwards."""

    def __init__(self, pid, handle, name, exe):
        self.pid, self.handle, self.name, self.exe = pid, handle, name, exe
        self.threads = 0
        self.first = self.last = time.time()

    def alive(self) -> bool:
        if WINDOWS:
            return _K.WaitForSingleObject(self.handle, 0) == 0x102
        return self.handle.is_running() and self.handle.status() != "zombie"

    def code(self):
        if not WINDOWS or self.alive():
            return None
        code = ctypes.c_uint32()
        return code.value if _K.GetExitCodeProcess(self.handle, ctypes.byref(code)) else None

    def used(self) -> tuple[float, int]:
        """(processor seconds since its start, memory in MB)."""
        if not WINDOWS:
            t = self.handle.cpu_times()
            return t.user + t.system, self.handle.memory_info().rss >> 20
        times = [ctypes.c_uint64() for _ in range(4)]
        _K.GetProcessTimes(self.handle, *map(ctypes.byref, times))
        memory = _Memory(size=ctypes.sizeof(_Memory))
        _K.K32GetProcessMemoryInfo(self.handle, ctypes.byref(memory), memory.size)
        return (times[2].value + times[3].value) / 1e7, memory.m1 >> 20


_K = _kernel() if WINDOWS else None


class Stations:
    """The station's processes on this PC, met again at every look: a restart shows as another one.

    ``exe`` = only this very program; ``root`` = only that process and the ones it started (this tool's own station)."""

    def __init__(self, exe="", pids=(), root=None):
        self.exe, self.pids = os.path.normcase(str(exe)), set(pids)
        self.family = {root} if root else None
        self.met: dict[int, Process] = {}
        self._others: set = set()

    def look(self) -> list[Process]:
        now = time.time()
        listed = self._windows() if WINDOWS else self._linux()
        for pid, name, threads in listed:
            process = self.met.get(pid)
            if process is None or not process.alive():
                process = self._open(pid, name)
                if process is None:
                    continue
                self.met[pid] = process
                if self.family is not None:
                    self.family.add(pid)
            process.threads = threads
        alive = [p for p in self.met.values() if p.alive()]
        for process in alive:
            process.last = now
        return alive

    def _wanted(self, pid, name, parent=0) -> bool:
        if self.family is not None:
            return pid in self.family or parent in self.family
        return pid in self.pids or (not self.pids and STATION in name.lower() and "launcher" not in name.lower())

    def _windows(self):
        shot = _K.CreateToolhelp32Snapshot(2, 0)
        entry, out = _Entry(size=ctypes.sizeof(_Entry)), []
        more = _K.Process32FirstW(shot, ctypes.byref(entry))
        while more:
            if self._wanted(entry.pid, entry.name, entry.parent):
                out.append((entry.pid, entry.name, entry.threads))
            more = _K.Process32NextW(shot, ctypes.byref(entry))
        _K.CloseHandle(shot)
        return out

    def _linux(self):
        import psutil

        return [
            (p.pid, p.info["name"] or "", p.info["num_threads"] or 0)
            for p in psutil.process_iter(["name", "num_threads"])
            if self._wanted(p.pid, p.info["name"] or "")
        ]

    def _open(self, pid, name):
        if not WINDOWS:
            import psutil

            try:
                return Process(pid, psutil.Process(pid), name, "")
            except psutil.Error:
                return None
        handle = _K.OpenProcess(0x101000, False, pid)  # read its limited facts, wait for its end
        if not handle:
            return None
        path, size = ctypes.create_unicode_buffer(1024), ctypes.c_uint32(1024)
        _K.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
        if self.exe and os.path.normcase(path.value) != self.exe:
            _K.CloseHandle(handle)
            return None
        return Process(pid, handle, name, path.value)


def pc_times() -> tuple[float, float]:
    """(busy, all) processor time of the whole PC."""
    if not WINDOWS:
        import psutil

        t = psutil.cpu_times()
        return sum(t) - t.idle - getattr(t, "iowait", 0), sum(t)
    idle, kernel, user = (ctypes.c_uint64() for _ in range(3))
    _K.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
    whole = kernel.value + user.value
    return whole - idle.value, whole


def free_mb() -> int:
    if not WINDOWS:
        import psutil

        return psutil.virtual_memory().available >> 20
    status = _Status(size=ctypes.sizeof(_Status))
    _K.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.m1 >> 20


class Load(threading.Thread):
    """Once a second: the processor and memory of the PC and of the station's processes."""

    def __init__(self, stations, every=1.0):
        super().__init__(daemon=True)
        self.stations, self.every, self.rows, self.over = stations, every, [], threading.Event()
        self.failed = ""

    def run(self):
        try:
            busy, whole = pc_times()
            used, at = {}, time.monotonic()
            while not self.over.wait(self.every):
                b, w = pc_times()
                now, alive = time.monotonic(), self.stations.look()
                cpu, memory, seen = 0.0, 0, {}
                for p in alive:
                    seconds, mb = p.used()
                    seen[p.pid] = seconds
                    memory += mb
                    cpu += max(0.0, seconds - used.get(p.pid, seconds)) / (now - at) * 100
                self.rows.append(
                    {"pcCpu": 100 * (b - busy) / max(1e-9, w - whole), "freeMb": free_mb(), "cpu": cpu, "mb": memory}
                    | {"pids": sorted(seen), "threads": sum(p.threads for p in alive)}
                )
                busy, whole, used, at = b, w, seen, now
        except Exception as error:  # noqa: BLE001 - said in the report as «not measured»
            self.failed = type(error).__name__

    def done(self) -> dict:
        self.over.set()
        self.join(10)
        rows = self.rows
        out = {key: numbers(round(r[key], 1) for r in rows) for key in ("pcCpu", "freeMb", "cpu", "mb", "threads")}
        with_station = [r for r in rows if r["pids"]]
        processes = {pid for r in rows for pid in r["pids"]}
        return out | {
            "failed": self.failed,
            "samples": len(rows),
            "withStation": len(with_station),
            "processes": len(processes),
            "restarted": bool(with_station) and with_station[0]["pids"] != with_station[-1]["pids"],
            "gone": bool(with_station) and not rows[-1]["pids"],
            "mbGrew": with_station[-1]["mb"] - with_station[0]["mb"] if with_station else None,
        }


# --- what the station and Windows wrote -----------------------------------------------------------------------
def places(names) -> list[Path]:
    """The files or folders of the settings, the last used first. A name may hold ``*``: the next trial has another number."""

    def used(path):
        inner = path / "FPV-Uhyliant-Trial" / "FPV-Uhyliant"
        return (inner if inner.is_dir() else path).stat().st_mtime

    return sorted({Path(p) for name in names or () if name for p in glob.glob(str(name))}, key=used, reverse=True)


def data_folders(job) -> list[Path]:
    """The station's data on this PC: the installed one's, the trial's, and those the job names (or, with ``only``, just
    the latter)."""
    base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    roots = places(job.get("data")) + ([] if job.get("only") else [base])
    out = [r / "FPV-Uhyliant-Trial" / "FPV-Uhyliant" for r in roots] + [r / "FPV-Uhyliant" for r in roots]
    return [p for p in dict.fromkeys(out) if p.is_dir()]


def documents() -> Path:
    if WINDOWS:
        path = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, path) == 0 and path.value:
            return Path(path.value)
    return Path.home() / "Documents"


def box_folders(job) -> list[Path]:
    roots = [p / "Documents" for p in places(job.get("data"))]
    roots += [] if job.get("only") else [documents(), Path.home() / "Documents"]
    out = [Path(p) for p in job.get("boxes") or ()] + [r / "FPV Uhyliant" / "Чорна скринька" for r in roots]
    return [p for p in dict.fromkeys(out) if p.is_dir()]


def flights(job, since) -> list[Path]:
    """The flights recorded after ``since``, the newest last."""
    found = []
    for root in box_folders(job):
        for folder in root.iterdir():
            try:
                found.append(((folder / "seconds.jsonl").stat().st_mtime, folder))
            except OSError:
                continue
    return [folder for at, folder in sorted(found) if at >= since]


def json_lines(path) -> list[dict]:
    out = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue  # the line being written now
    except OSError:
        pass
    return [x for x in out if isinstance(x, dict)]


def role(row) -> str:
    """What this station was to the drone in that second: «reads» another pilot's flight, «steers», or neither."""
    if row.get("reader"):
        return "reads"
    ctrl = row.get("ctrl")
    return "steers" if ctrl == "active" else (str(ctrl) if ctrl not in (None, "", "off") else "off")


def flight(folder: Path, began: float, ended: float) -> dict:
    header, rows, events = flight_recorder.load(folder / flight_recorder.FILE)
    seconds = json_lines(folder / "seconds.jsonl")
    start = header.get("startedWall")
    if not start and seconds:  # no recorder beside it: its last second was written at the file's own time
        start = (folder / "seconds.jsonl").stat().st_mtime - seconds[-1].get("t", 0)
    inside = lambda x: began <= (start or 0) + x.get("t", -1e12) <= ended  # noqa: E731
    seconds = [r for r in seconds if inside(r)]
    rows, events = [r for r in rows if inside(r)], [e for e in events if inside(e)]
    settled = [r for r in seconds if r["t"] > SETTLED_S]
    try:
        camera = str(json.loads((folder / "flight.json").read_text(encoding="utf-8")).get("cameraId") or "")
    except (OSError, ValueError, AttributeError):
        camera = ""
    values = {}
    for key in ("fps", "latencyMs", "kbps", "jitterMs"):
        values[key] = numbers(r.get(key) for r in settled)
    for key in (
        *("lossPct", "linkLossPct", "pingMs", "ctrlAgeMs", "ctrlLossPct", "guiLagMs", "cpuPct", "ramMb"),
        *("pcCpuPct", "camTempC", "camCpu", "camLoad", "fecUnrebuilt", "relayFailed", "decodeMs", "dishMs"),
    ):
        values[key] = numbers(r.get(key) for r in rows if r["t"] > SETTLED_S)
    roles, was, last = [], None, None
    for r in seconds:
        if last is not None and r["t"] - last > FRESH_S:
            roles.append([round(start + last, 1), "gone"])
            was = None
        last = r["t"]
        if role(r) != was:
            was = role(r)
            roles.append([round(start + last, 1), was])
    if last is not None:
        roles.append([round(start + last, 1), "gone"])
    texts = [e for e in events if e["ev"] in ("gui-stall", "error")]
    return {
        "camera": hashlib.sha256(camera.encode()).hexdigest()[:12] if camera else "",
        "seconds": len(seconds),
        "settled": len(settled),
        "values": values,
        "states": {
            key: dict(Counter(str(r[key]) for r in source if r.get(key) not in (None, "")).most_common(6))
            for source, keys in (
                (settled, ("link", "lost", "fcOk", "armed", "verdictCode", "preset", "thermal")),
                (rows, ("videoVia", "fcProto", "decoder")),
            )
            for key in keys
        },
        "readerSeconds": sum(1 for r in settled if r.get("reader")),
        "ownLost": sum(1 for r in settled if r.get("lost") and not r.get("reader")),
        "gaps": sum(1 for a, b in zip(seconds, seconds[1:]) if b["t"] - a["t"] > ROW_GAP_S),
        "roles": roles,
        "stalls": sorted((e.get("ms") or 0 for e in events if e["ev"] == "gui-stall"), reverse=True)[:5],
        "events": dict(Counter(e["ev"] for e in events).most_common(20)),
        "texts": [hide(e.get("text")) for e in texts[:5]],
    }


def reports(job, began) -> list[dict]:
    """The station's own crash reports written since ``began``: their kind and first line."""
    out = []
    for data in data_folders(job):
        folder = data / "crash-reports"
        for path in folder.glob("*.json") if folder.is_dir() else ():
            kind = re.fullmatch(r"\d{8}-\d{6}-\d+-([\w-]+)\.json", path.name)
            try:
                if kind is None or path.stat().st_mtime < began:
                    continue
                text = str(json.loads(path.read_text(encoding="utf-8")).get("text") or "")
            except (OSError, ValueError, AttributeError):
                text = ""
            lines = [x for x in text.splitlines() if x.strip()]
            line = (lines[-1] if "Traceback (most recent" in text else lines[0]) if lines else ""
            out.append({"kind": kind[1], "text": hide(line)})
    return out


def crashes_in(xml: str, began: float, pids=()) -> list[str]:
    """Windows' records of a station that crashed or hung, from ``wevtutil … /f:xml``."""
    from datetime import datetime

    out = []
    for event in re.findall(r"<Event .*?</Event>", xml, re.S):
        at = re.search(r"SystemTime=['\"](\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", event)
        if at is None or datetime.fromisoformat(at[1] + "+00:00").timestamp() < began - 1:
            continue
        data = dict(re.findall(r"<Data Name=['\"](\w+)['\"]>([^<]*)</Data>", event))
        try:
            mine = int(data.get("ProcessId", ""), 16) in pids
        except ValueError:
            mine = False
        if STATION not in event.lower() and not mine:
            continue
        if "Application Hang" in event:
            out.append("не відповідала")
        else:
            out.append(f"{data.get('ExceptionCode', '?')} у {data.get('ModuleName', '?')}")
    return out


def windows_crashes(began, pids=()) -> list[str] | None:
    """None = Windows' log could not be read."""
    if not WINDOWS:
        return None
    query = "/q:*[System[Provider[@Name='Application Error' or @Name='Application Hang']]]"
    try:
        done = subprocess.run(
            ["wevtutil", "qe", "Application", query, "/c:60", "/rd:true", "/f:xml"],
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return crashes_in(done.stdout.decode("utf-8", "replace"), began, pids) if done.returncode == 0 else None


# --- the trial station's windows ------------------------------------------------------------------------------
class Trial:
    """The test mode of the trial station on this PC. ``slowest`` = its longest answer: it answers on the screen's
    thread, so that is how long the screen stood still."""

    def __init__(self, mark):
        self.mark, self.slowest = Path(mark), 0.0

    def ask(self, do, name=None, **more) -> dict:
        at = time.perf_counter()
        answer = trial_ctl.ask(do, file=self.mark, timeout=60, **({} if name is None else {"name": name}), **more)
        self.slowest = max(self.slowest, (time.perf_counter() - at) * 1000)
        return answer

    def state(self) -> dict | None:
        try:
            answer = self.ask("state")
        except trial_ctl.NoStation:
            return None
        return answer if answer.get("ok") else None

    def until(self, ready, seconds):
        """The first true ``ready(state)`` and how many ms it took; None = not in time."""
        began = time.perf_counter()
        while time.perf_counter() - began < seconds:
            state = self.state()
            if state is not None and (found := ready(state)):
                return found, round((time.perf_counter() - began) * 1000)
            time.sleep(STEP_S)
        return None


def running_trial(job) -> Trial | None:
    files = [Path(job["mark"])] if job.get("mark") else [d / trial_ctl.mark_file().name for d in data_folders(job)]
    return next((t for t in map(Trial, files) if t.mark.exists() and t.state()), None)


def try_windows(trial: Trial) -> dict:
    """Every window the test mode may open on this page, one by one, and closed again; the look of the screen there and
    back. A window that was open before is left as it was."""
    state = trial.state()
    if state is None or "windows" not in state:
        return {"skipped": hide((state or {}).get("why") or "пробна станція не відповідає"), "rows": []}
    if "firstRunWizard" in state["windows"]:
        # pressed again while it is there: its button is not on the screen yet while it opens
        trial.until(
            lambda s: "firstRunWizard" not in s.get("windows", ()) or trial.ask("press", "wizardLater") is None, 5
        )
        state = trial.state() or state
    page, before, rows = state["page"], state.get("windows", []), []
    if page == trial_rules.SETUP:
        return {"skipped": "відкрито «Налаштування екрана»", "rows": []}
    names = [n for n, (need, _) in trial_rules.OPEN.items() if need in ("", page) and n not in ("setup", "flightbar")]
    for name in names:
        trial.slowest = 0.0
        answer = trial.ask("open", name)
        if not answer.get("ok"):
            rows.append({"name": name, "refused": hide(answer.get("why"))})
            continue
        new = lambda s: [w for w in s.get("windows", ()) if w not in before]  # noqa: E731
        opened = trial.until(new, 5)
        seen = time.monotonic() + SEEN_S
        while time.monotonic() < seen:
            trial.state()
            time.sleep(STEP_S)
        closed = trial.until(lambda s: "windows" in s and (not new(s) or _close(trial, new(s)[-1])), 8)
        rows.append(
            {
                "name": name,
                "openMs": opened[1] if opened else None,
                "closeMs": closed[1] if closed else None,
                "stopMs": round(trial.slowest),
            }
        )
        if closed is None:
            break  # with a window left open the next ones would say nothing true
    if page == trial_rules.HOME and not (rows and rows[-1].get("closeMs") is None and "refused" not in rows[-1]):
        rows.append(_theme(trial, state.get("dark")))
    return {"page": page, "rows": rows}


def _close(trial, window) -> bool:
    if not trial.ask("close", window).get("ok"):
        trial.ask("escape")
    return False  # looked at again: the window has its time to go


def _theme(trial, dark) -> dict:
    trial.slowest, took = 0.0, []
    for wanted in (not dark, dark):
        trial.ask("press", "homeThemeToggle")
        took.append(trial.until(lambda s, w=wanted: "dark" in s and s["dark"] == w, 5))
    return {
        "name": "світла/темна тема",
        "openMs": took[0][1] if took[0] else None,
        "closeMs": took[1][1] if took[1] else None,
        "stopMs": round(trial.slowest),
    }


# --- the jobs ---------------------------------------------------------------------------------------------------
def watch(job) -> dict:
    """Looks at what runs now; with ``waitFlight`` first waits until a flight is being recorded (a person opens it)."""
    out: dict = {}
    if job.get("waitFlight"):
        end = time.time() + job["waitFlight"]
        while not flights(job, time.time() - FRESH_S) and time.time() < end:
            time.sleep(1)
        if flights(job, time.time() - FRESH_S):
            time.sleep(SETTLED_S)
    stations = Stations(pids=job.get("pids") or ())
    stations.look()
    began = out["began"] = time.time()
    load = Load(stations)
    load.start()
    while time.time() - began < job["seconds"]:
        time.sleep(0.2)
    out["load"] = load.done()
    ended = out["ended"] = time.time()
    trial = running_trial(job)
    if trial is not None and job.get("windows"):
        out["windows"] = try_windows(trial)
    elif trial is not None:
        out["trial"] = {k: v for k, v in (trial.state() or {}).items() if k in ("page", "mayBeArmed")}
    late = time.monotonic() + (LATE_S if WINDOWS else 0)
    if folders := flights(job, began):
        time.sleep(flight_recorder.FLUSH_S + 1)  # its last seconds reach the disk
        read = [flight(folder, began, ended) for folder in folders]
        out["flight"] = read[-1]
        # A flight left and opened again within the run is another folder: who steered is told over all of them.
        same = [f for f in read if f["camera"] == read[-1]["camera"]]
        out["flight"]["roles"] = sorted(r for f in same for r in f["roles"])
    out["reports"] = reports(job, began)
    time.sleep(max(0.0, late - time.monotonic()))
    out["crashes"] = windows_crashes(began, stations.met)
    return out


def _windows_of(pids) -> list:
    user, found = ctypes.WinDLL("user32"), []
    kind = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    user.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user.IsWindowVisible.argtypes = [ctypes.c_void_p]

    def one(handle, _):
        pid = ctypes.c_uint32()
        user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        if pid.value in pids and user.IsWindowVisible(handle):
            found.append(handle)
        return 1

    user.EnumWindows(kind(one), None)
    return found


def close_station(stations, limit=30) -> dict:
    """Closes this tool's own station as a person does, by its window; by force only when it stays."""
    alive = stations.look()
    if not alive:
        return {"ms": None, "code": None, "forced": False, "gone": True}
    user = ctypes.WinDLL("user32")
    user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_size_t, ctypes.c_ssize_t]
    began = time.monotonic()
    for handle in _windows_of({p.pid for p in alive}):
        user.PostMessageW(handle, 0x10, 0, 0)  # WM_CLOSE
    while stations.look() and time.monotonic() - began < limit:
        time.sleep(0.05)
    took, left = round((time.monotonic() - began) * 1000), stations.look()
    end_by_force(stations)
    return {"ms": took, "code": alive[-1].code() if not left else None, "forced": bool(left), "gone": False}


def end_by_force(stations):
    """Only for ``stations`` with a ``root``: the process this tool started and those that one started."""
    for process in stations.look():
        try:
            os.kill(process.pid, 9)
        except OSError:
            pass


def start(job) -> dict:
    """Starts this tool's own trial station ``cycles`` times, on empty data or on a copy of ``signed`` data, waits for it
    by its state, tries its windows and closes it."""
    exe, kit = next(iter(places([job["exe"]])), None), Path(job["folder"])
    if not WINDOWS or not exe or not exe.is_file():
        return {"notRun": "немає пробної станції за шляхом із налаштувань"}
    signed = next((p for p in places([job.get("signed")]) if p.is_dir()), None)
    if job.get("signed") and not signed:
        return {"notRun": "немає папки даних зі входом"}
    stations = Stations(exe=exe)
    if stations.look():
        return {"notRun": "ця пробна станція вже працює: чужу не чіпаю"}
    began, runs, seen = time.time(), [], set()
    kit.mkdir(parents=True, exist_ok=True)
    for number in range(job.get("cycles") or 1):
        data = kit / f"data-{os.getpid()}-{number}"
        try:
            if signed:
                shutil.copytree(signed, data)
            else:
                data.mkdir()
            runs.append(_one_start(job, exe, data))
            seen |= set(runs[-1].pop("pids"))
        finally:
            for _ in range(20):  # it may hold the copy of a sign-in; a program just ended lets its files go late
                shutil.rmtree(data, ignore_errors=True)
                if not data.exists():
                    break
                time.sleep(0.5)
        runs[-1]["left"] = data.exists()
    time.sleep(LATE_S)
    return {"began": began, "ended": time.time(), "runs": runs, "crashes": windows_crashes(began, seen)}


def _one_start(job, exe, data) -> dict:
    row: dict = {}
    trial = Trial(data / "FPV-Uhyliant-Trial" / "FPV-Uhyliant" / trial_ctl.mark_file().name)
    began, wall = time.monotonic(), time.time()
    process = subprocess.Popen([str(exe)], env=dict(os.environ, LOCALAPPDATA=str(data)), cwd=exe.parent)
    stations = Stations(exe=exe, root=process.pid)
    load = Load(stations, every=0.2)
    load.start()
    try:
        first = trial.until(lambda s: True, job.get("firstWithin") or 90)
        row["firstMs"] = first and first[1]
        if first and job.get("signed"):
            row["cameraMs"] = _camera_shown(trial, began, job.get("cameraWithin") or 120)
        if first and job.get("windows"):
            if not job.get(
                "signed"
            ):  # empty data: the first-run wizard comes a moment after the first answer and covers the rest
                trial.until(lambda s: "firstRunWizard" in s.get("windows", ()), WIZARD_S)
            row["windows"] = try_windows(trial)
    finally:
        row["load"] = load.done()
        met = sorted(stations.met.values(), key=lambda p: p.first)
        row["restarts"] = max(0, len(met) - 1)
        row["overlapS"] = round(max([a.last - b.first for a, b in zip(met, met[1:])] + [0]), 1)
        row["close"] = close_station(stations)
        row["codes"] = [p.code() for p in met]
        row["pids"] = [p.pid for p in met]
        row["reports"] = reports({"data": [str(data)], "only": True}, wall)
    return row


def _camera_shown(trial, began, limit):
    """ms until the home screen has a camera that may be flown (its «Політ» is there); None = not in time."""
    while time.monotonic() - began < limit:
        try:
            items = trial.ask("items").get("items") or ()
        except trial_ctl.NoStation:
            items = ()  # the station restarts itself once after joining a group
        if any(i.get("name") == "cameraFly" and i.get("seen") for i in items):
            return round((time.monotonic() - began) * 1000)
        time.sleep(0.5)
    return None


def desk(job) -> dict:
    """Has ``job["job"]`` done on the desktop of the person signed in here, which a program started over SSH has not: this
    PC's own scheduled task runs ``startFile``, so for the moment of the start that file holds our command."""
    folder, start_file = Path(job["folder"]), Path(job["startFile"])
    kept, inner = start_file.with_name(start_file.name + ".kit-kept"), folder / "inner.json"
    result, started = folder / "result.json", folder / "started"
    if kept.exists():
        os.replace(kept, start_file)  # an earlier run was cut before it put the file back
    result.unlink(missing_ok=True)
    started.unlink(missing_ok=True)
    inner.write_text(json.dumps(job["job"] | {"out": str(result), "started": str(started)}), encoding="utf-8")
    python = Path(sys.executable).with_name("pythonw.exe")
    command = f'@chcp 65001 >nul\r\n@start "" "{python}" "{HERE / "probe.py"}" "{inner}"\r\n'
    shutil.copy2(start_file, kept)
    try:
        start_file.write_bytes(command.encode())
        done = subprocess.run(["schtasks", "/run", "/tn", job["task"]], capture_output=True, timeout=30)
        end = time.monotonic() + (30 if done.returncode == 0 else 0)
        while not started.exists() and time.monotonic() < end:
            time.sleep(0.2)
    finally:
        os.replace(kept, start_file)
    if not started.exists():
        return {"notRun": "вікна не відкриваються: на тому ПК ніхто не увійшов у Windows або його завдання зайняте"}
    end = time.monotonic() + job["limit"]
    while not result.exists() and time.monotonic() < end:
        time.sleep(0.3)
    if not result.exists():
        return {"notRun": "перевірка не вклалась у свій час"}
    return json.loads(result.read_text(encoding="utf-8"))


def run(job) -> dict:
    result = {"job": job["do"], "clock": time.time()}
    try:
        return result | {"watch": watch, "start": start, "desk": desk}[job["do"]](job)
    except Exception as error:  # noqa: BLE001 - said in the report: this PC was not checked
        return result | {"notRun": hide(f"{type(error).__name__}: {error}")}


def main(argv) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if argv == ["clock"]:
        for _ in sys.stdin:
            print(time.time(), flush=True)
        return 0
    job = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    if job.get("started"):
        Path(job["started"]).write_text(str(os.getpid()), encoding="utf-8")
    text = json.dumps(run(job), ensure_ascii=False)
    if job.get("out"):
        part = Path(job["out"] + ".part")
        part.write_text(text, encoding="utf-8")
        os.replace(part, job["out"])
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
