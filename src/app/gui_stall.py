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

import gc
import os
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
# Who held all Python is named by the threads' processor time («процесор: …»), never by faulthandler's
# dump_traceback_later: its C thread reads every thread's stack without the GIL, and on Python 3.11 that crashes the
# whole station when a thread starts or ends meanwhile (2.1.34, owner's drone 2026-12-17 12:23: access violation in
# python311.dll traceback.c from faulthandler's watchdog thread; reproduced on 3.11 in seconds).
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

    def beat(self):
        now = self._clock()
        with self._lock:
            stall, self._stall = self._stall, None
            began = self._beat
            self._beat = now
        if stall is not None and began is not None:
            self._finish(stall, (now - began) * 1000.0)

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
        info = {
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
        flight_recorder.event("gui-stall", text, **{k: v for k, v in info.items() if k != "at"})
        if crashes is not None:
            crashes.note(text)
            if info["ms"] >= REPORT_MS and reports["n"] < REPORTS_MAX:
                reports["n"] += 1
                detail = "\n".join(
                    [text, "", "Стек екрана (найчастіше):", *info["stack"]]
                    + [f"також: {o['at']} ({o['looks']})" for o in info["others"]]
                )
                crashes.write("stall", detail, {"stall": info})

    watch = StallWatch(on_stall=on_stall)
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
