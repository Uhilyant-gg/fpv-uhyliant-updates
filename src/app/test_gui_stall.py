import threading
import time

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
    assert not seen, "a short gap is no stall"
    for step in range(10):
        clock.t = 0.35 + step * 0.05
        watch.check()
    clock.t = 0.9
    watch.beat()
    release.set()
    assert len(seen) == 1
    info = seen[0]
    assert info["ms"] == 900 and info["looks"] == 11 and info["seen"] == 11  # from 60 ms on (SMALL_MS)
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
    """Only the tests' hang limit (conftest, exits anyway) may use dump_traceback_later; never the running station.
    The spare recorder's own process (recorder_helper, 2026-12-25) may too: there it ends a process that hangs already,
    and a crash while it does so ends the same process, not the station."""
    import re
    from pathlib import Path

    here = Path(__file__).resolve().parent
    users = [
        p.name
        for p in here.glob("*.py")
        if not p.name.startswith("test_")
        and p.name not in ("conftest.py", "recorder_helper.py")
        and "dump_traceback_later(" in p.read_text(encoding="utf-8")
    ]
    assert users == []
    helper = (here / "recorder_helper.py").read_text(encoding="utf-8")
    uses = re.findall(r"faulthandler\.(\w+\([^)]*\))", helper)
    assert set(uses) == {"dump_traceback_later(seconds, exit=True, file=quiet)", "cancel_dump_traceback_later()"}
    assert "PySide6" not in helper and "crash_report" not in helper, "nothing of the station runs in it"


def test_small_stalls_are_tallied_with_their_place_and_period():
    """Bench 2.1.44 bug 5: the screen 56–150 ms late every 3 s (under STALL_MS) took frames off the main video and
    nothing said why. Small stalls are told once every SMALL_EVERY_S: count, total, period and place."""
    release, ready = threading.Event(), threading.Event()
    worker = threading.Thread(target=stuck_here, args=(release, ready), daemon=True)
    worker.start()
    ready.wait(2)
    seen, small = [], []
    clock = Clock()
    watch = gui_stall.StallWatch(
        main_ident=worker.ident, on_stall=seen.append, on_small=small.append, clock=clock, small_every_s=30.0
    )
    watch.beat()
    for k in range(11):  # a 100-ms stall every 3 s for 33 s
        start = k * 3.0
        clock.t = start + 0.01
        watch.beat()
        clock.t = start + 0.08
        watch.check()
        clock.t = start + 0.11
        watch.beat()
    release.set()
    assert not seen, "small stalls are not «Екран стояв»"
    assert len(small) == 1, small
    info = small[0]
    assert info["count"] == 10 and info["periodS"] == 3.0 and 900 <= info["totalMs"] <= 1100
    assert "stuck_here" in info["places"][0]["at"]
    text = gui_stall.small_summary(info)
    assert "кожні ~3,0 с" in text and "stuck_here" in text


def test_a_stall_says_how_busy_the_whole_pc_was():
    """Bench 2.1.52: «увесь Python стояв 6 с» with 0.2 s of processor time a thread; what the PC did was not recorded."""
    clock, seen = Clock(), []
    pc = {"busy": 10.0, "total": 100.0, "freeMb": 6000, "memPct": 60.0}
    watch = gui_stall.StallWatch(main_ident=-1, on_stall=seen.append, clock=clock, thread_cpu=dict, pc=lambda: dict(pc))
    watch.beat()
    clock.t = 0.05
    watch.check()  # a quiet look: the figures before the stall
    clock.t = 5.0  # nobody ran, the watching thread neither
    pc.update(busy=108.0, total=200.0, freeMb=310, memPct=98.0)
    watch.check()
    clock.t = 5.05
    watch.beat()
    info = seen[0]
    assert info["pcCpuPct"] == 98 and info["pcFreeMb"] == 310 and info["pcMemPct"] == 98
    text = gui_stall.summary(info)
    assert "увесь ПК: процесор 98 %, вільної пам’яті 310 МБ" in text, text


def test_a_stall_without_the_pcs_figures_is_still_told():
    def broken():
        raise OSError("no")

    clock, seen = Clock(), []
    watch = gui_stall.StallWatch(main_ident=-1, on_stall=seen.append, clock=clock, thread_cpu=dict, pc=broken)
    watch.beat()
    clock.t = 0.5
    watch.check()
    clock.t = 0.6
    watch.beat()
    assert seen[0]["ms"] == 600 and "увесь ПК" not in gui_stall.summary(seen[0])


def test_the_pcs_figures_are_real():
    pc = gui_stall._pc_load()
    assert 0 <= pc["busy"] <= pc["total"] and pc["freeMb"] > 0 and 0 < pc["memPct"] <= 100


def _one_stall(do):
    """A stall of the real clocks: what the screen's thread did between two beats, looked at from another thread."""
    seen = []
    watch = gui_stall.StallWatch(on_stall=seen.append, thread_cpu=dict, pc=dict, input_ago=lambda: 40)
    stop = threading.Event()

    def look():
        while not stop.wait(0.02):
            watch.check()

    looker = threading.Thread(target=look, daemon=True)
    time.sleep(0.1)
    watch.beat()
    looker.start()
    do()
    watch.beat()
    stop.set()
    looker.join(2)
    return seen[0]


def test_a_stall_just_over_the_limit_says_whether_the_screen_worked_or_waited():
    """Fault K of trial 2.1.54-rc4: 0.30 and 0.31 s, `busy` empty, and nobody could say which of the two it was."""

    def work():
        # Windows counts processor time in ticks of 15.6 ms: 0.31 s of it can pass in 0.297 s, under the limit (main red, 2026-12-28)
        end, wall = time.thread_time() + 0.31, time.perf_counter() + 0.35
        while time.thread_time() < end or time.perf_counter() < wall:
            pass

    worked, waited = _one_stall(work), _one_stall(lambda: time.sleep(0.35))
    assert worked["screenCpuMs"] >= 280
    assert waited["screenCpuMs"] <= 100
    assert worked["inputAgoMs"] == 40
    assert "сам працював" in gui_stall.summary(waited)


def test_a_long_stall_is_read_ever_more_rarely_and_still_counted_whole(monkeypatch):
    """What the functions seen held stays until the screen goes on: a minute's stall must not gather a thousand of them."""
    clock, seen, reads = Clock(), [], []

    def where(_ident):
        reads.append(clock.t)
        return (("a.py" if clock.t < 10 else "b.py", 1, "work"),)

    monkeypatch.setattr(gui_stall, "_where", where)
    watch = gui_stall.StallWatch(main_ident=-1, on_stall=seen.append, clock=clock, thread_cpu=dict, pc=dict)
    watch.beat()
    for look in range(1200):  # 60 s
        clock.t = 0.1 + look * 0.05
        watch.check()
    watch.beat()
    assert len(reads) < 90
    assert seen[0]["looks"] == 1200 and seen[0]["at"].startswith(
        "b.py"
    ), "where it stood longest, not where it was read most"
    assert 900 < seen[0]["seen"] < 1100
