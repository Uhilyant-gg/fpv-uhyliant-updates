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


def test_the_thread_holding_all_python_is_named():
    # 2.1.32–2.1.33 bench: «увесь Python стояв ≈1 с» with only «main()» seen — the watching thread itself stood.
    # faulthandler's C thread writes every stack meanwhile; the one that was not waiting is named.
    import time

    seen = []
    watch = gui_stall.StallWatch(
        main_ident=threading.get_ident(),
        on_stall=seen.append,
        thread_cpu=dict,
        holder=gui_stall.HolderDump(after_s=0.3),
    )
    try:
        watch.beat()
        done = threading.Event()
        holder = threading.Thread(target=lambda: (_hold_the_gil(0.8), done.wait(5)), name="gil-holder")
        holder.start()
        time.sleep(0.9)
        watch.check()  # the beat is late: a stall
        watch.beat()
    finally:
        watch.holder.close()
        done.set()
    assert len(seen) == 1, seen
    info = seen[0]
    assert info["holders"] and info["holders"][0]["thread"] == "gil-holder", info["holders"]
    assert "_hold_the_gil" in info["holders"][0]["at"]
    assert "не чекали: gil-holder" in gui_stall.summary(info)
    assert any(t["thread"] == "gil-holder" for t in info["threads"])


def test_no_dump_when_the_beat_is_on_time():
    dump = gui_stall.HolderDump(after_s=5)
    try:
        dump.arm(force=True)
        assert dump.take() == []
    finally:
        dump.close()
