import ast
import gc
import linecache
import os
import re
import threading
import time
import weakref
from pathlib import Path

import crash_report
import gui_offload
import gui_stall
import main_thread_gc
import pytest
from PySide6.QtCore import QCoreApplication, QObject, QTimer


@pytest.fixture
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def test_generation_due_follows_python_s_own_thresholds():
    due = main_thread_gc.generation_due
    assert due((700, 0, 0), (700, 10, 10)) is None
    assert due((701, 0, 0), (700, 10, 10)) == 0
    assert due((701, 10, 0), (700, 10, 10)) == 1
    assert due((701, 10, 10), (700, 10, 10)) == 2
    assert due((5000, 0, 0), (0, 10, 10)) is None  # thresholds 0: collection was switched off on purpose


class Holder(QObject):
    """A Qt object with a running timer in a reference cycle (as CameraAgent: its own bound method connected)."""

    freed_in = []

    def __init__(self):
        super().__init__()
        self.timer = QTimer(self)
        self.timer.setInterval(10_000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.me = self  # a cycle: only the collector frees it

    def tick(self):
        pass

    def __del__(self):
        Holder.freed_in.append(threading.current_thread().name)


def test_a_qt_object_in_a_cycle_is_freed_on_the_main_thread_never_in_a_worker(app):
    was = gc.isenabled()
    gc.enable()  # as in the station before the fix (conftest keeps it off for the suite)
    collector = main_thread_gc.install(app)
    try:
        Holder.freed_in.clear()
        ref = weakref.ref(Holder())
        assert ref() is not None

        def allocate():  # a busy worker: with automatic collection on, it would collect the Holder here
            kept = [[] for _ in range(20 * gc.get_threshold()[0])]
            del kept

        worker = threading.Thread(target=allocate, name="worker")
        worker.start()
        worker.join()
        assert ref() is not None and Holder.freed_in == []
        assert not gc.isenabled()

        gc.collect()  # what tick() does once the counts are due; tick() itself below
        assert ref() is None and Holder.freed_in == ["MainThread"]

        Holder()
        kept = [[] for _ in range(gc.get_threshold()[0] + 10)]  # alive: the gen-0 count is over its threshold
        assert collector.tick() is not None
        del kept
        assert Holder.freed_in == ["MainThread", "MainThread"]
    finally:
        collector.stop()
        collector.deleteLater()
        if not was:
            gc.disable()


def test_tick_in_a_worker_collects_nothing(app):
    collector = main_thread_gc.install(app)
    try:
        got = []
        worker = threading.Thread(target=lambda: got.append(collector.tick()))
        worker.start()
        worker.join()
        assert got == [None]
    finally:
        collector.stop()
        collector.deleteLater()


def test_install_refuses_a_worker_thread(app):
    errors = []

    def run():
        try:
            main_thread_gc.install(None)
        except RuntimeError as error:
            errors.append(error)

    worker = threading.Thread(target=run)
    worker.start()
    worker.join()
    assert errors


def test_a_player_dropped_while_its_decoder_opens_dies_on_the_main_thread(app, threads_let_go_themselves):
    """Trial 2.1.54-rc4 on a slow PC, 2026-12-28: decode_probe gave up while the decoder was still opening, the player
    died in the decoder's thread, its queued last signal found no Python object: python311.dll+0x311ca."""
    import low_latency_player

    collector = main_thread_gc.install(app)
    collector._timer.stop()  # tick() by hand
    opening, go_on, died = threading.Event(), threading.Event(), []

    def opener(_source, _transport):
        opening.set()
        go_on.wait(10)
        raise OSError("timeout")

    try:
        player = low_latency_player.LowLatencyPlayer(opener=opener)
        weakref.finalize(player, lambda: died.append(threading.current_thread().name))
        player.source = "clip.sdp"
        player.play()
        assert opening.wait(10)
        player.stop()
        del player
        go_on.set()
        for thread in threading.enumerate():
            if thread.name == "video-decoder":
                thread.join(10)
        assert died == [], "never in the decoder's thread"
        app.processEvents()  # its last signal is delivered to a living player
        collector.tick()
        assert died == ["MainThread"]
    finally:
        collector.stop()
        collector.deleteLater()


def test_without_a_collector_nothing_is_kept_for_ever():
    @main_thread_gc.freed_on_screen
    class Thing:
        pass

    held = [Thing()]
    ref = weakref.ref(held[0])
    worker = threading.Thread(target=held.clear)
    worker.start()
    worker.join()
    assert ref() is None


# --- the watching threads ------------------------------------------------------------------------------------------


class Witness:
    """Tells in which thread the last reference to it went."""

    def __init__(self, seen):
        self.seen = seen

    def __del__(self):
        self.seen.append(threading.current_thread().name)


def look_of_gui_stall(stood, tmp_path):
    clock = [0.0]
    watch = gui_stall.StallWatch(main_ident=stood.ident, clock=lambda: clock[0], thread_cpu=dict, pc=dict)
    watch.beat()
    clock[0] = 0.4
    watch.check()


def look_of_crash_report(stood, tmp_path):
    clock = [0.0]
    report = crash_report.CrashReporter(tmp_path, "0.0.0", clock=lambda: clock[0])
    report.beat()
    clock[0] = 60.0
    assert report.check_freeze(stood.ident)


def look_of_gui_offload(stood, tmp_path):
    worker = gui_offload.Worker("stuck", limit_s=0.0)
    worker._replaced = gui_offload.REPLACED_MAX  # no new thread: only the look itself is of interest
    worker._running = (stood, time.monotonic() - 1.0, None)
    worker.look()


@pytest.mark.parametrize("look", [look_of_gui_stall, look_of_crash_report, look_of_gui_offload])
def test_what_a_watched_function_held_dies_on_the_main_thread_never_in_the_watching_one(
    app, look, tmp_path, monkeypatch, threads_let_go_themselves
):
    """2026-12-29: the function returns while a watching thread still holds its frame. Its variables then went in the watching
    thread; a Qt object with a timer of its own among them stopped the whole station (Python's lock against Qt's)."""
    seen, stands, go_on, returned = [], threading.Event(), threading.Event(), []

    def screen_work():
        held = Witness(seen)  # noqa: F841 - its end is the test
        stands.set()
        go_on.wait(20)

    stood = threading.Thread(target=screen_work, name="stood")

    def end_it_during_the_look(real):
        def wrapped(*args, **kwargs):
            if threading.current_thread().name == "watching" and not returned:
                returned.append(True)
                go_on.set()
                stood.join(20)
            return real(*args, **kwargs)

        return wrapped

    # Both are asked while a frame is being read, by this code or by the one before it.
    monkeypatch.setattr(linecache, "lazycache", end_it_during_the_look(linecache.lazycache))
    monkeypatch.setattr(os.path, "basename", end_it_during_the_look(os.path.basename))
    collector = main_thread_gc.install(app)
    collector._timer.stop()  # tick() by hand
    try:
        stood.start()
        assert stands.wait(20)
        watching = threading.Thread(target=look, args=(stood, tmp_path), name="watching")
        watching.start()
        watching.join(30)
        assert not watching.is_alive() and returned and not stood.is_alive()
        assert seen == [], "still held: the watching thread let nothing go"
        collector.tick()
        assert seen == ["MainThread"]
        assert not main_thread_gc._looked
    finally:
        go_on.set()
        collector.stop()
        collector.deleteLater()


def test_stacks_names_the_place_and_keeps_nothing_without_a_collector():
    ident = threading.get_ident()
    assert not main_thread_gc._installed
    mine = main_thread_gc.stacks(ident)[ident]
    assert "test_stacks_names_the_place_and_keeps_nothing_without_a_collector" in [name for _, _, name in mine]
    assert mine[-1][0] == main_thread_gc.__file__  # the innermost last
    assert main_thread_gc.stacks(ident, 2)[ident][0][2] == "stacks"  # only the innermost two
    assert ident in main_thread_gc.stacks()
    assert main_thread_gc.stacks(-1) == {}
    assert not main_thread_gc._looked


def test_nobody_else_asks_for_other_threads_frames():
    """crash_report did it for years without harm, by luck: it held its own frame too, a cycle only the screen ends."""
    folder = Path(main_thread_gc.__file__).parent
    asks = [p.name for p in folder.glob("*.py") if "_current_frames" in p.read_text(encoding="utf-8")]
    assert [name for name in asks if not name.startswith("test_")] == ["main_thread_gc.py"], "use main_thread_gc.stacks"


def test_after_the_event_loop_the_last_looks_hold_nothing(app):
    """The watching thread goes on while the station closes: what main() holds must still end with main(), before Qt does."""
    seen = []

    def main():
        held = Witness(seen)  # noqa: F841 - its end is the test
        main_thread_gc.stacks(screen)  # as the watching thread would
        assert main_thread_gc._looked
        main_thread_gc.close()
        assert main_thread_gc.stacks(screen) == {} == main_thread_gc.stacks() and not main_thread_gc._looked

    screen = threading.get_ident()
    collector = main_thread_gc.install(app)
    collector._timer.stop()
    try:
        main()
        assert seen == ["MainThread"]
    finally:
        collector.stop()
        collector.deleteLater()
    again = main_thread_gc.install(app)  # a new one looks again
    try:
        assert main_thread_gc.stacks(screen)
        again.tick()
    finally:
        again.stop()
        again.deleteLater()


# --- the shape of a Qt object that can stop the station --------------------------------------------------------------

# Made once, by an object that lives as long as the station: they never end in a worker.
LIVES_WITH_THE_STATION = {
    "DisplayPortScreen": "MspRuntime makes it in its constructor",
    "MainThreadGc": "install(), once",
    "Previewer": "VideoLibrary makes it in its constructor",
    "Throttle": "TelemetryRouter makes it in its constructor",
    "WindowMemory": "main.py makes it once, a child of the main window",
}


def made_while_running(sources):
    """{class: [where]}: Qt classes with a child Qt object of their own («QTimer(self)»), named outside the start of the station
    (main.py, startup_*.py), so perhaps made and dropped while it runs. The recorders have their own guard."""
    trees = {name: ast.parse(text) for name, text in sources.items()}
    classes = {}  # {name: every class of that name}
    for tree in trees.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                classes.setdefault(node.name, []).append(node)
    last = lambda node: ast.unparse(node).rsplit(".", 1)[-1]  # noqa: E731

    def is_a(name, wanted, seen=()):
        if wanted(name):
            return True
        bases = [last(b) for node in classes.get(name, ()) for b in node.bases]
        return name not in seen and any(is_a(b, wanted, (*seen, name)) for b in bases)

    def qt(name):
        return is_a(name, lambda n: re.match(r"Q[A-Z]", n) is not None)

    def has_child(node):
        for call in ast.walk(node):
            if isinstance(call, ast.Call) and (last(call.func) == "setParent" or qt(last(call.func))):
                given = [*call.args, *(k.value for k in call.keywords if k.arg == "parent")]
                if any(isinstance(a, ast.Name) and a.id == "self" for a in given):
                    return True
        return False

    own_child = {name for name, nodes in classes.items() if qt(name) and any(map(has_child, nodes))}
    risky = {name for name in classes if is_a(name, lambda n: n in own_child)}
    risky = {name for name in risky if not is_a(name, lambda n: n == "ThreadedRecorder")}
    found = {}
    for file, tree in trees.items():
        skip = set()  # a base class or an annotation makes nothing
        if file == "main.py" or file.startswith("startup_"):
            functions = (ast.FunctionDef, ast.Lambda)  # one inside another runs later, not at the start
            outer = [n for n in ast.walk(tree) if isinstance(n, functions)]
            later = {
                id(x)
                for n in outer
                for f in ast.walk(n)
                if f is not n and isinstance(f, functions)
                for x in ast.walk(f)
            }
            skip.update(id(n) for n in ast.walk(tree) if id(n) not in later)
        for node in ast.walk(tree):
            parts = list(node.bases) if isinstance(node, ast.ClassDef) else []
            parts += [getattr(node, "annotation", None), getattr(node, "returns", None)]
            skip.update(id(n) for part in parts if part is not None for n in ast.walk(part))
        for node in ast.walk(tree):
            name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
            if name in risky and id(node) not in skip:
                found.setdefault(name, []).append(f"{file}:{node.lineno}")
    return found


def test_no_new_qt_object_that_could_stop_the_station_when_a_worker_drops_it():
    folder = Path(main_thread_gc.__file__).parent
    sources = {
        path.name: path.read_text(encoding="utf-8")
        for path in folder.glob("*.py")
        if not path.name.startswith(("test_", "conftest"))
    }
    found = made_while_running(sources)
    new = {name: where for name, where in found.items() if name not in LIVES_WITH_THE_STATION}
    assert not new, (
        f"{new}: a Qt object with a timer (any child) of its own, made while the station runs. If its last reference goes in a "
        "worker, the station can stop for good (main_thread_gc, «the third way»). Work in threads = derive from "
        "record_threads.ThreadedRecorder; made once for the whole run = add it to LIVES_WITH_THE_STATION with the reason; "
        "otherwise give it no child object."
    )
    assert set(LIVES_WITH_THE_STATION) <= set(found), "a name in LIVES_WITH_THE_STATION that is not needed any more"


def test_the_dangerous_shape_is_recognised():
    made = made_while_running(
        {
            "a.py": "class Bad(QObject):\n def __init__(self):\n  self.t = QTimer(self)\n"
            "class Worse(Bad): pass\nclass Plain(QObject): pass\n"
            "class Rec(ThreadedRecorder):\n def __init__(self):\n  self.t = QTimer(parent=self)\n"
            "class ThreadedRecorder(QObject): pass\n",
            "b.py": "def go(x: Bad) -> Bad:\n return Worse(), Plain(), Rec()\nfactory = a.Bad\n",
            "c.py": "class Late(QObject):\n def __init__(self):\n  self.t = QTimer()\n  self.t.setParent(self)\nLate()\n"
            "class Bad: pass\n",  # a harmless namesake hides nothing
            "main.py": "Bad()",
            "startup_x.py": "def build():\n Bad()\n def later():\n  Bad()\n",
        }
    )
    assert made == {"Worse": ["b.py:2"], "Bad": ["b.py:3", "startup_x.py:4"], "Late": ["c.py:5"]}
