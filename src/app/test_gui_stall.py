import threading

import gui_stall


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def stuck_here(event, ready):
    ready.set()
    event.wait(5)


def test_a_stall_names_where_the_screen_stood():
    release, ready = threading.Event(), threading.Event()
    worker = threading.Thread(target=stuck_here, args=(release, ready), daemon=True)
    worker.start()
    ready.wait(2)
    seen = []
    clock = Clock()
    cpu = iter([{1: 0.0}, {1: 0.4}])
    watch = gui_stall.StallWatch(
        main_ident=worker.ident, on_stall=seen.append, clock=clock, thread_cpu=lambda: next(cpu)
    )
    watch.beat()
    clock.t = 0.1
    watch.check()
    assert not seen and watch._stall is None, "a short gap is no stall"
    for step in range(10):
        clock.t = 0.35 + step * 0.05
        watch.check()
    clock.t = 0.9
    watch.beat()
    release.set()
    assert len(seen) == 1
    info = seen[0]
    assert info["ms"] == 900 and info["looks"] == 10 and info["seen"] == 10
    assert "stuck_here" in info["at"], info["at"]
    assert info["busy"] and info["busy"][0]["cpuMs"] == 400
    assert "Екран стояв 900 мс" in gui_stall.summary(info)
    clock.t = 0.95
    watch.beat()
    assert len(seen) == 1, "one event per stall"


def test_garbage_collection_time_is_counted():
    clock = Clock()
    gcc = gui_stall.GcClock(clock)
    gcc("start", {"generation": 2})
    clock.t = 0.25
    gcc("stop", {"generation": 2})
    assert gcc.total_s == 0.25 and gcc.longest == (0.25, 2)


def test_held_watcher_is_measured():
    clock = Clock()
    seen = []
    watch = gui_stall.StallWatch(main_ident=-1, on_stall=seen.append, clock=clock, thread_cpu=dict)
    watch.beat()
    clock.t = 0.05
    watch.check()
    clock.t = 0.75  # the watching thread itself could not run for 0.65 s
    watch.check()
    clock.t = 0.8
    watch.beat()
    assert seen[0]["heldMs"] == 650 and seen[0]["at"].startswith("Qt")


def _hold_the_gil(seconds):
    """A C call that keeps the GIL (ctypes.PyDLL never lets it go): what the bench's «увесь Python стояв» looks like."""
    import ctypes
    import sys

    if sys.platform == "win32":
        ctypes.PyDLL("kernel32").Sleep(int(seconds * 1000))
    else:
        ctypes.PyDLL(None).usleep(int(seconds * 1_000_000))


def test_a_whole_python_stall_never_arms_faulthandlers_watchdog(monkeypatch):
    # 2.1.34, owner's drone 2026-12-17 12:23: the station died (access violation in python311.dll traceback.c) in
    # faulthandler's dump_traceback_later thread, which the watch armed to name who held the GIL: on Python 3.11 that
    # C thread reads every thread's stack without the GIL and crashes when a thread starts or ends meanwhile.
    import faulthandler
    import time

    armed = []
    monkeypatch.setattr(faulthandler, "dump_traceback_later", lambda *a, **k: armed.append((a, k)))
    seen = []
    watch = gui_stall.StallWatch(main_ident=threading.get_ident(), on_stall=seen.append, thread_cpu=dict)
    watch.beat()
    holder = threading.Thread(target=_hold_the_gil, args=(0.5,), name="gil-holder")
    holder.start()
    time.sleep(0.6)
    watch.check()
    holder.join()
    watch.beat()
    assert len(seen) == 1, seen
    assert armed == []
    assert "не чекали" not in gui_stall.summary(seen[0])


def test_no_station_module_arms_faulthandlers_watchdog():
    """Only the tests' hang limit (conftest, exits anyway) may use dump_traceback_later; never the running station."""
    from pathlib import Path

    here = Path(__file__).resolve().parent
    users = [
        p.name
        for p in here.glob("*.py")
        if not p.name.startswith("test_")
        and p.name != "conftest.py"
        and "dump_traceback_later(" in p.read_text(encoding="utf-8")
    ]
    assert users == []
