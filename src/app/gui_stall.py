"""Who froze the screen (owner's drone, 2026-12-09: 70 freezes of 0.1…2.4 s in one hour, each smearing the picture).

The crash report names a freeze only from 5 s on. This watch names every stall of the screen's thread from
STALL_MS: a beat timer on the screen's thread every BEAT_MS, a background thread that, while the beat is late,
looks every SAMPLE_MS at where the screen's thread is (its Python stack). When the beat comes back, one event goes
into the flight recorder («gui-stall»: how long, the stack seen most often, how many looks saw it, whether the
watching thread itself was held — the GIL or the whole process —, Python's garbage collection during it, and the
threads that used the processor meanwhile, how busy the whole PC was and its free memory); a stall from REPORT_MS also becomes a crash report (at most
REPORTS_MAX per run, so the reports of real crashes are never pushed out).

Reading it: a stack ending in ``threading.py … wait`` under ``Thread.start`` = starting a thread took that long;
a stack that is only ``main()`` = the screen was busy inside Qt (drawing, QML) and not in our Python code;
``heldMs`` close to the stall = no Python thread could run (garbage collection, a C call holding the GIL, or the PC gave
the station no processor: then ``pcCpuPct`` is near 100 and the threads' own time small; ``pcMemPct`` near 100 = paging).
``screenCpuMs`` = processor time of the screen's thread over the WHOLE stall: close to its length = it worked (drawing,
QML), far less = it waited (Windows, the graphics driver, a lock). ``busy`` is counted only from STALL_MS on, so an empty
one says nothing about a stall just over that (fault K of trial 2.1.54-rc4). ``inputAgoMs`` = the last key, click or mouse
move on this PC before the stall ended: less than its length = a person was doing something in it.
"""

from __future__ import annotations

import gc
import os
import threading
import time
import traceback
from collections import Counter

import main_thread_gc

STALL_MS = 300  # a stall from this long is named
# Bench 2.1.44 bug 5 (owner's drone, 2026-12-22, clean LAN): the main video showed 18–24 frames instead of 30 every 3 s,
# each time the screen's thread was 56–150 ms late — under STALL_MS, so nothing named the cause. Stalls from SMALL_MS
# are now tallied (where the screen's thread was) and told once every SMALL_EVERY_S as one «gui-small-stalls» event:
# how many, their total, the period between them (a timer's work shows as a steady one) and the places seen most.
SMALL_MS = 60
SMALL_EVERY_S = 30.0
REPORT_MS = 1000  # … and from this long also written as a crash report
REPORTS_MAX = 20
BEAT_MS = 50
SAMPLE_MS = 50
# What the functions seen in a stall held stays until the screen goes on (main_thread_gc.stacks). So after LOOKS_EACH looks
# the stack is read ever more rarely (each time a tenth more looks have passed), and each reading counts for those left out.
LOOKS_EACH = 40
HELD_S = 0.05  # the watching thread woke this much later than asked: it was held
STACK_DEPTH = 14
# Who held all Python is named by the threads' processor time («процесор: …»), never by faulthandler's
# dump_traceback_later: its C thread reads every thread's stack without the GIL, and on Python 3.11 that crashes the
# whole station when a thread starts or ends meanwhile (2.1.34, owner's drone 2026-12-17 12:23: access violation in
# python311.dll traceback.c from faulthandler's watchdog thread; reproduced on 3.11 in seconds).
PC_EVERY_S = 0.5  # between stalls the PC's figures are read this often: what a stall is measured from
OUR_CODE_DEPTH = 6  # frames of the summary line


def _where(ident, depth=STACK_DEPTH):
    """(file, line, function) of the innermost `depth` calls of a thread, outermost first; () when it does not run."""
    stack = main_thread_gc.stacks(ident, depth).get(ident, ())
    return tuple((os.path.basename(path), line, name) for path, line, name in stack)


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


def _pc_load():
    """The whole PC: processor seconds since its start (busy, total), free memory (MB) and memory used (%)."""
    import psutil

    times, memory = psutil.cpu_times(), psutil.virtual_memory()
    busy = times.user + times.system
    return {
        "busy": busy,
        "total": busy + times.idle,
        "freeMb": round(memory.available / 1048576),
        "memPct": memory.percent,
    }


def _input_ago_ms():
    """How long ago the last key, click or mouse move on this PC was; None when Windows does not say."""
    try:
        import ctypes

        class LastInput(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        last = LastInput(ctypes.sizeof(LastInput), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last)):
            return None
        return (ctypes.windll.kernel32.GetTickCount() - last.dwTime) & 0xFFFFFFFF
    except Exception:  # noqa: BLE001 - the watch never fails for this
        return None


def _names():
    return {t.native_id: t.name for t in threading.enumerate() if getattr(t, "native_id", None)}


class StallWatch:
    """beat() on the screen's thread; check() from the watching thread (tests call both by hand)."""

    def __init__(
        self,
        main_ident=None,
        on_stall=None,
        clock=time.perf_counter,
        thread_cpu=_thread_cpu,
        pc=_pc_load,
        stall_ms=STALL_MS,
        small_ms=SMALL_MS,
        on_small=None,
        small_every_s=SMALL_EVERY_S,
        screen_cpu=time.thread_time,
        input_ago=_input_ago_ms,
    ):
        self.main_ident = main_ident if main_ident is not None else threading.main_thread().ident
        self._on_stall = on_stall or (lambda info: None)
        self._clock = clock
        self._thread_cpu = thread_cpu
        self._pc_load = pc
        self._pc_before = None  # (when, the PC's figures) of the last quiet look
        self._stall_s = stall_ms / 1000.0
        self._small_s = min(small_ms, stall_ms) / 1000.0
        self._on_small = on_small or (lambda info: None)
        self._small_every = small_every_s
        self._small = {"n": 0, "ms": 0.0, "at": [], "places": Counter(), "since": None}
        self._beat = None
        self._screen_cpu = screen_cpu  # called only by beat(): the processor time of the thread that beats
        self._input_ago = input_ago
        self._cpu_at_beat = 0.0
        self._lock = threading.Lock()
        self._stall = None  # the stall being watched: samples, cpu at its start, …
        self._last_check = None
        self.gc = GcClock(clock)
        self.stalls = 0

    def beat(self):
        now, cpu = self._clock(), self._screen_cpu()
        worked, self._cpu_at_beat = cpu - self._cpu_at_beat, cpu
        with self._lock:
            stall, self._stall = self._stall, None
            began = self._beat
            self._beat = now
        if stall is not None and began is not None:
            ms = (now - began) * 1000.0
            if ms >= self._stall_s * 1000.0:
                self._finish(stall, ms, worked * 1000.0)
            else:
                self._tally_small(stall, ms, now)
        self._tell_small(now)

    def _tally_small(self, stall, ms, now):
        small = self._small
        stack = stall["samples"].most_common(1)[0][0] if stall["samples"] else ()
        small["n"] += 1
        small["ms"] += ms
        small["at"].append(now)
        small["places"][_line(stack) if stack else "Qt (не наш код Python)"] += 1

    def _tell_small(self, now):
        small = self._small
        if small["since"] is None:
            small["since"] = now
        if now - small["since"] < self._small_every:
            return
        if small["n"]:
            gaps = sorted(b - a for a, b in zip(small["at"], small["at"][1:]))
            info = {
                "count": small["n"],
                "totalMs": round(small["ms"]),
                "periodS": round(gaps[len(gaps) // 2], 2) if gaps else None,
                "places": [{"at": at, "n": n} for at, n in small["places"].most_common(3)],
            }
            try:
                self._on_small(info)
            except Exception:  # noqa: BLE001 - the watch never takes the station down
                pass
        self._small = {"n": 0, "ms": 0.0, "at": [], "places": Counter(), "since": now}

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
            quiet = began is None or now - began < self._small_s
        if quiet:
            if self._pc_before is None or now - self._pc_before[0] >= PC_EVERY_S:
                self._pc_before = (now, self._pc())
            return
        with self._lock:
            if self._beat != began:
                return  # the beat came back meanwhile
            stall = self._stall
            if stall is None:
                stall = self._stall = {
                    "samples": Counter(),
                    "looks": 0,
                    "read": 0,  # the look the stack was read at last
                    "heldS": 0.0,
                    "gcS": self.gc.total_s,
                    "cpu": None,
                    "pc": self._pc_before[1] if self._pc_before else {},
                }
                self.gc.longest = (0.0, -1)  # the longest collection from here on
            stall["heldS"] += held
        stall["looks"] += 1
        if stall["looks"] <= LOOKS_EACH or stall["looks"] >= stall["read"] * 1.1:
            stall["samples"][_where(self.main_ident)] += stall["looks"] - stall["read"]
            stall["read"] = stall["looks"]
        if stall["cpu"] is None and now - began >= self._stall_s:
            stall["cpu"] = self._thread_cpu()  # only for a real stall (a small one is only tallied)

    def _pc(self) -> dict:
        try:
            return self._pc_load() or {}
        except Exception:  # noqa: BLE001 - the watch never fails for this
            return {}

    def _pc_during(self, before) -> dict:
        """The whole PC from the last quiet look to now: processor busy (%), free memory (MB), memory used (%)."""
        now = self._pc()
        if not now:
            return {}
        out = {"pcFreeMb": now["freeMb"], "pcMemPct": now["memPct"]}
        passed = now["total"] - before["total"] if before else 0
        if passed > 0:
            out["pcCpuPct"] = round(min(max(100 * (now["busy"] - before["busy"]) / passed, 0), 100))
        return out

    def _finish(self, stall, ms, worked_ms):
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
            "screenCpuMs": round(worked_ms),
            "inputAgoMs": self._input_ago(),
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
            **self._pc_during(stall["pc"]),
        }
        try:
            self._on_stall(info)
        except Exception:  # noqa: BLE001 - the watch never takes the station down
            pass


def summary(info: dict) -> str:
    """One line for the recorder's event list."""
    parts = [f"Екран стояв {info['ms']} мс: {info['at']}"]
    if info.get("screenCpuMs") is not None:
        parts.append(f"сам працював {info['screenCpuMs']} мс")
    if info.get("heldMs", 0) >= 100:
        parts.append(f"увесь Python стояв {info['heldMs']} мс")
    if info.get("gcMs", 0) >= 20:
        parts.append(f"прибирання пам’яті {info['gcMs']} мс")
    if info.get("busy"):
        parts.append("процесор: " + ", ".join(f"{b['thread']} {b['cpuMs']} мс" for b in info["busy"]))
    pc = []
    if info.get("pcCpuPct") is not None:
        pc.append(f"процесор {info['pcCpuPct']} %")
    if info.get("pcFreeMb") is not None:
        pc.append(f"вільної пам’яті {info['pcFreeMb']} МБ")
    if pc:
        parts.append("увесь ПК: " + ", ".join(pc))
    return " · ".join(parts)


def small_summary(info: dict) -> str:
    """One line for the recorder: the small stalls of the last SMALL_EVERY_S."""
    text = f"Дрібні затримки екрана: {info['count']} за {round(SMALL_EVERY_S)} с, разом {info['totalMs']} мс"
    if info.get("periodS"):
        text += f", кожні ~{info['periodS']} с".replace(".", ",")
    if info.get("places"):
        text += " · " + "; ".join(f"{p['at']} ×{p['n']}" for p in info["places"])
    return text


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

    def on_small(info):
        flight_recorder.event("gui-small-stalls", small_summary(info), **info)

    watch = StallWatch(on_stall=on_stall, on_small=on_small)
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
