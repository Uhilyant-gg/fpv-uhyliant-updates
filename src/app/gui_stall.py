"""Who froze the screen (owner's drone, 2026-12-09: 70 freezes of 0.1…2.4 s in one hour, each smearing the picture).

The crash report names a freeze only from 5 s on. This watch names every stall of the screen's thread from
STALL_MS: a beat timer on the screen's thread every BEAT_MS, a background thread that, while the beat is late,
looks every SAMPLE_MS at where the screen's thread is (its Python stack). When the beat comes back, one event goes
into the flight recorder («gui-stall»: how long, the stack seen most often, how many looks saw it, whether the
watching thread itself was held — the GIL or the whole process —, Python's garbage collection during it, and the
threads that used the processor meanwhile); a stall from REPORT_MS also becomes a crash report (at most
REPORTS_MAX per run, so the reports of real crashes are never pushed out).

Reading it: a stack ending in ``threading.py … wait`` under ``Thread.start`` = starting a thread took that long;
a stack that is only ``main()`` = the screen was busy inside Qt (drawing, QML) and not in our Python code;
``heldMs`` close to the stall = no Python thread could run (garbage collection or a C call holding the GIL).
"""

from __future__ import annotations

import faulthandler
import gc
import linecache
import os
import re
import tempfile
import sys
import threading
import time
import traceback
from collections import Counter

STALL_MS = 300  # a stall from this long is named
REPORT_MS = 1000  # … and from this long also written as a crash report
REPORTS_MAX = 20
BEAT_MS = 50
SAMPLE_MS = 50
HELD_S = 0.05  # the watching thread woke this much later than asked: it was held
STACK_DEPTH = 14
# Who held all Python (2.1.32–2.1.33 bench: «увесь Python стояв ≈1 с» at random moments, the stack only «main()»):
# while the GIL is held this watch cannot look, so Python's own C watchdog (faulthandler, runs without the GIL)
# writes every thread's stack once the beat is HOLDER_AFTER_S late; re-armed by the beat every HOLDER_ARM_S.
HOLDER_AFTER_S = 0.7
HOLDER_ARM_S = 0.5
# A thread whose own line is one of these waits (it gives the GIL away): not the one holding it.
IDLE_CALLS = re.compile(
    r"\b(sleep|wait|get|select|recv\w*|accept|poll|join|readline|read|exec|_wait_for_tstate_lock)\("
)
OUR_CODE_DEPTH = 6  # frames of the summary line


def _frames(frame, depth=STACK_DEPTH):
    """(file, line, function) of the innermost `depth` frames, outermost first."""
    out = []
    while frame is not None and len(out) < depth:
        code = frame.f_code
        out.append((os.path.basename(code.co_filename), frame.f_lineno, code.co_name))
        frame = frame.f_back
    return tuple(reversed(out))


def _line(stack) -> str:
    return " → ".join(f"{name}:{line} {func}" for name, line, func in stack[-OUR_CODE_DEPTH:])


class GcClock:
    """Garbage collection time (gc.callbacks), counted in the thread that runs the collection."""

    def __init__(self, clock=time.perf_counter):
        self._clock = clock
        self._started = None
        self.total_s = 0.0
        self.longest = (0.0, -1)  # (seconds, generation)

    def __call__(self, phase, info):
        if phase == "start":
            self._started = self._clock()
        elif self._started is not None:
            took = self._clock() - self._started
            self._started = None
            self.total_s += took
            if took > self.longest[0]:
                self.longest = (took, info.get("generation", -1))

    def install(self):
        if self not in gc.callbacks:
            gc.callbacks.append(self)


def _thread_cpu():
    """{native thread id: CPU seconds}; {} when psutil cannot say."""
    try:
        import psutil

        return {t.id: t.user_time + t.system_time for t in psutil.Process().threads()}
    except Exception:  # noqa: BLE001 - the watch never fails for this
        return {}


def _names():
    return {t.native_id: t.name for t in threading.enumerate() if getattr(t, "native_id", None)}


class HolderDump:
    """Every thread's stack written by faulthandler's own C thread when the beat is HOLDER_AFTER_S late: works while
    something holds the GIL (where the Python watching thread stands too). arm() from the beat, take() after a stall."""

    def __init__(self, after_s=HOLDER_AFTER_S, arm_s=HOLDER_ARM_S, clock=time.perf_counter):
        self._after = after_s
        self._arm_s = arm_s
        self._clock = clock
        self._armed_at = None
        try:
            self._file = tempfile.TemporaryFile()
        except OSError:  # no temporary folder: the stall is still named, only without the holder
            self._file = None

    def arm(self, force=False):
        if self._file is None:
            return
        now = self._clock()
        if not force and self._armed_at is not None and now - self._armed_at < self._arm_s:
            return
        self._armed_at = now
        try:
            faulthandler.cancel_dump_traceback_later()
            self._file.seek(0)
            self._file.truncate()
            faulthandler.dump_traceback_later(self._after, repeat=False, file=self._file, exit=False)
        except (OSError, ValueError, RuntimeError):
            self._file = None

    def take(self) -> list[dict]:
        """[{thread, stack}] written since the last arm (innermost frame last); [] when the beat was never that late."""
        if self._file is None:
            return []
        try:
            faulthandler.cancel_dump_traceback_later()
            self._file.seek(0)
            text = self._file.read().decode("utf-8", "replace")
        except (OSError, ValueError):
            return []
        self._armed_at = None
        return parse_dump(text)

    def close(self):
        try:
            faulthandler.cancel_dump_traceback_later()
        except Exception:  # noqa: BLE001
            pass


def parse_dump(text: str) -> list[dict]:
    """faulthandler's «Thread 0x… (most recent call first): File "…", line N in f» → [{thread, stack, idle}]."""
    names = {t.ident: t.name for t in threading.enumerate()}
    out, current = [], None
    for raw in text.splitlines():
        head = re.match(r"\s*(?:Current thread|Thread) (0x[0-9a-fA-F]+)", raw)
        if head:
            ident = int(head.group(1), 16)
            current = {"thread": names.get(ident, head.group(1)), "ident": ident, "frames": []}
            out.append(current)
            continue
        frame = re.match(r'\s*File "(.+)", line (\d+) in (\S+)', raw)
        if frame and current is not None:
            current["frames"].append((frame.group(1), int(frame.group(2)), frame.group(3)))
    threads = []
    for t in out:
        frames = list(reversed(t["frames"][:STACK_DEPTH]))  # outermost first, as _frames
        if not frames:
            continue
        path, line, _ = frames[-1]
        idle = bool(IDLE_CALLS.search(linecache.getline(path, line)))
        threads.append(
            {
                "thread": t["thread"],
                "ident": t["ident"],
                "stack": [f"{os.path.basename(p)}:{n} {f}" for p, n, f in frames],
                "idle": idle,
            }
        )
    return threads


class StallWatch:
    """beat() on the screen's thread; check() from the watching thread (tests call both by hand)."""

    def __init__(
        self,
        main_ident=None,
        on_stall=None,
        clock=time.perf_counter,
        frames=sys._current_frames,
        thread_cpu=_thread_cpu,
        stall_ms=STALL_MS,
        holder=None,
    ):
        self.main_ident = main_ident if main_ident is not None else threading.main_thread().ident
        self._on_stall = on_stall or (lambda info: None)
        self._clock = clock
        self._frames = frames
        self._thread_cpu = thread_cpu
        self._stall_s = stall_ms / 1000.0
        self._beat = None
        self._lock = threading.Lock()
        self._stall = None  # the stall being watched: samples, cpu at its start, …
        self._last_check = None
        self.gc = GcClock(clock)
        self.stalls = 0
        self.holder = holder  # a HolderDump (the station's watch), None in most tests

    def beat(self):
        now = self._clock()
        with self._lock:
            stall, self._stall = self._stall, None
            began = self._beat
            self._beat = now
        if stall is not None and began is not None:
            self._finish(stall, (now - began) * 1000.0)
        if self.holder is not None:
            self.holder.arm(force=stall is not None)

    def check(self):
        """One look from the watching thread."""
        now = self._clock()
        held = 0.0
        if self._last_check is not None:
            late = now - self._last_check - SAMPLE_MS / 1000.0
            held = late if late >= HELD_S else 0.0  # this thread itself could not run (timer jitter left out)
        self._last_check = now
        with self._lock:
            began = self._beat
            if began is None or now - began < self._stall_s:
                return
            stall = self._stall
            if stall is None:
                stall = self._stall = {
                    "samples": Counter(),
                    "looks": 0,
                    "heldS": 0.0,
                    "gcS": self.gc.total_s,
                    "cpu": None,
                }
                self.gc.longest = (0.0, -1)  # the longest collection from here on
            stall["heldS"] += held
        frame = self._frames().get(self.main_ident)
        stack = _frames(frame) if frame is not None else ()
        stall["samples"][stack] += 1
        stall["looks"] += 1
        if stall["cpu"] is None:
            stall["cpu"] = self._thread_cpu()

    def _finish(self, stall, ms):
        self.stalls += 1
        samples = stall["samples"]
        stack, seen = samples.most_common(1)[0] if samples else ((), 0)
        after = self._thread_cpu() if stall["cpu"] else {}
        names = _names()
        busy = sorted(
            ((after[t] - stall["cpu"].get(t, after[t]), t) for t in after if t in stall["cpu"]),
            reverse=True,
        )
        busy = [{"thread": names.get(t, str(t)), "cpuMs": round(s * 1000)} for s, t in busy[:4] if s >= 0.02]
        gc_ms = (self.gc.total_s - stall["gcS"]) * 1000.0
        gc_longest, generation = self.gc.longest
        # where else it was seen (a stall can be two things in a row)
        others = [{"at": _line(s), "looks": n} for s, n in samples.most_common(4)[1:]]
        dumped = self.holder.take() if self.holder is not None else []
        # The threads that were not waiting while all Python stood: the one holding the GIL is among them.
        holders = [t for t in dumped if not t["idle"] and t["ident"] != self.main_ident]
        info = {
            "holders": [{"thread": t["thread"], "at": " → ".join(t["stack"][-OUR_CODE_DEPTH:])} for t in holders[:3]],
            "threads": [{"thread": t["thread"], "stack": t["stack"]} for t in dumped],
            "ms": round(ms),
            "at": _line(stack) if stack else "Qt (не наш код Python)",
            "stack": [f"{name}:{line} {func}" for name, line, func in stack],
            "looks": stall["looks"],
            "seen": seen,
            "others": others,
            "heldMs": round(stall["heldS"] * 1000),
            "gcMs": round(gc_ms),
            "gcLongestMs": round(gc_longest * 1000),
            "gcGeneration": generation,
            "busy": busy,
        }
        try:
            self._on_stall(info)
        except Exception:  # noqa: BLE001 - the watch never takes the station down
            pass


def summary(info: dict) -> str:
    """One line for the recorder's event list."""
    parts = [f"Екран стояв {info['ms']} мс: {info['at']}"]
    if info.get("heldMs", 0) >= 100:
        parts.append(f"увесь Python стояв {info['heldMs']} мс")
    if info.get("holders"):
        parts.append("не чекали: " + "; ".join(f"{h['thread']} {h['at']}" for h in info["holders"]))
    if info.get("gcMs", 0) >= 20:
        parts.append(f"прибирання пам’яті {info['gcMs']} мс")
    if info.get("busy"):
        parts.append("процесор: " + ", ".join(f"{b['thread']} {b['cpuMs']} мс" for b in info["busy"]))
    return " · ".join(parts)


def install(app, crashes=None):
    """Beats on the screen's thread, watched from a background thread; stalls go to the recorder and crash reports."""
    from PySide6.QtCore import QTimer

    import flight_recorder

    reports = {"n": 0}

    def on_stall(info):
        text = summary(info)
        flight_recorder.event("gui-stall", text, **{k: v for k, v in info.items() if k not in ("at", "threads")})
        if crashes is not None:
            crashes.note(text)
            if info["ms"] >= REPORT_MS and reports["n"] < REPORTS_MAX:
                reports["n"] += 1
                detail = "\n".join(
                    [text, "", "Стек екрана (найчастіше):", *info["stack"]]
                    + [f"також: {o['at']} ({o['looks']})" for o in info["others"]]
                    + [line for t in info["threads"] for line in ["", f"Потік {t['thread']}:", *t["stack"]]]
                )
                crashes.write("stall", detail, {"stall": info})

    watch = StallWatch(on_stall=on_stall, holder=HolderDump())
    watch.gc.install()
    timer = QTimer(app)
    timer.timeout.connect(watch.beat)
    timer.start(BEAT_MS)
    stop = threading.Event()

    def loop():
        while not stop.wait(SAMPLE_MS / 1000.0):
            try:
                watch.check()
            except Exception:  # noqa: BLE001
                traceback.print_exc()

    threading.Thread(target=loop, name="gui-stall-watch", daemon=True).start()
    watch.timer, watch.stop_event = timer, stop
    return watch
