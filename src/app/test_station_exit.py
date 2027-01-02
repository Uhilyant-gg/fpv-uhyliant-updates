"""The station's last words and a restart that is sure (fault O2: twice a station was gone and nothing said why)."""

import ast
import json
import os
import subprocess
import sys
import threading
import time
import types
import uuid
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QLockFile, QTimer

import main
import single_instance
import station_exit
from single_instance import SingleInstance
from source_text import startup_text
from startup_harness import StartupHarness

HERE = Path(main.__file__).parent
MAIN = Path(main.__file__).read_text(encoding="utf-8")
TELL = station_exit.tell


@pytest.fixture(scope="module", autouse=True)
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture(autouse=True)
def own_environment(monkeypatch):
    monkeypatch.setenv(station_exit.RESTARTED_FROM, "")  # put back after the test, whatever it set
    monkeypatch.setattr(station_exit, "tell", lambda text: pytest.fail("a real window in a test"))


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def journal(tmp_path):
    return StartupHarness(tmp_path / "startup-stages.jsonl", "2.1.54")


# --- why it quit ------------------------------------------------------------------------------------------------------
class Signal:
    def connect(self, slot):
        self.slot = slot


def test_every_deliberate_exit_has_its_reason():
    closing, ends = {"closingDown": False}, [False]
    root = types.SimpleNamespace(property=closing.get)
    updater = types.SimpleNamespace(state="idle")

    def why(restart=(), **more):
        return station_exit.reason(restart, updater, root, ending=lambda: ends[0], **more)

    for who in ("account", "group", "cloud"):
        assert why([["--x"], who]) == "restart-" + who
    assert why() == "unknown" and why(check=True) == "check"
    closing["closingDown"] = True
    assert why() == "window-closed"
    ends[0] = True
    assert why() == "windows-ending"
    updater.state = "installing"
    assert why() == "update"
    assert station_exit.reason([], None, None) == "unknown", "a reason that cannot be read never stops the exit"


class Application:
    """The two signals of the real one; what is connected first is called first, as Qt does."""

    def __init__(self):
        self.commitDataRequest, self.aboutToQuit = Signal(), Signal()


def test_a_shutdown_called_off_and_the_window_closed_by_a_person(tmp_path):
    notes, station = journal(tmp_path), Application()
    root = types.SimpleNamespace(property=lambda name: True)
    updater = types.SimpleNamespace(state="idle")
    assert station_exit.windows_is_ending() is False, "this session goes on"
    words = station_exit.LastWords(station, notes, lambda: (station_exit.reason([], updater, root), False))
    station.commitDataRequest.slot(object())
    assert [r["stage"] for r in rows(notes.path)] == ["windows-asked"], "written before Windows may end the process"
    station.aboutToQuit.slot()
    words.settle()
    asked, left = rows(notes.path)
    assert (left["stage"], left["detail"]) == ("exit", {"reason": "window-closed", "restart": False})


def test_the_window_says_that_it_closes():
    for name in ("Main.qml", "QuitConfirm.qml"):
        assert "closingDown = true;" in (HERE / name).read_text(encoding="utf-8")
    assert "self.state = 'installing'" in (HERE / "updater_engine.py").read_text(encoding="utf-8")


def test_the_exit_is_written_before_the_closing_and_waited_for_after_it():
    """An update ends the process 8 s after the closing began; a kill while a slow disk is waited for must not leave the
    traces of a crash."""
    first = MAIN.index("station_exit.LastWords(app, harness, why_it_closes)")
    assert first < MAIN.index("app.aboutToQuit.connect(shutdown)") < MAIN.index("code = app.exec()")
    after = MAIN.split("    code = app.exec()\n", 1)[1]
    assert (
        after.index("crashes.finish()") < after.index("last_words.settle()") < after.index("station_exit.start_again(")
    )


def test_the_old_station_ends_without_letting_the_data_go_first():
    """What its threads still do could write beside the new station."""
    restart = MAIN.split("    if restart_args:\n", 1)[1].split("    one_station.release()", 1)[0]
    assert restart.index("station_exit.start_again(") < restart.index("end_process(code)")
    assert MAIN.split("code = app.exec()", 1)[1].split("if restart_args:", 1)[0].count("release()") == 0


# --- the record never stops or holds anything -------------------------------------------------------------------------
def test_a_folder_that_cannot_be_written_or_a_disk_that_hangs_does_not_hold_the_exit(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")

    class Broken:
        def mark(self, *_):
            raise RuntimeError

    release = threading.Event()

    class Hangs:
        def mark(self, *_):
            release.wait(20)

    for harness in (StartupHarness(blocker / "startup-stages.jsonl", "2.1.54"), Broken(), Hangs()):
        station = Application()
        words = station_exit.LastWords(station, harness, lambda: ("unknown", False))
        words.settle()  # nothing was written yet: nothing to wait for
        began = time.monotonic()
        station.aboutToQuit.slot()
        assert time.monotonic() - began < 1, "the closing itself never waits for the line"
        words.settle(wait_s=0.1)
        assert time.monotonic() - began < 5
    release.set()


def test_nothing_private_is_written(tmp_path):
    notes = journal(tmp_path)
    station_exit.start_again(["--install-root", "C:/Users/Пілот"], notes, start=lambda *_: (True, 77))
    assert "Пілот" not in notes.path.read_text(encoding="utf-8")
    assert rows(notes.path)[0]["detail"] == {"started": True, "childPid": 77, "attempt": 1}


# --- the restart ------------------------------------------------------------------------------------------------------
def refuses(*_):
    return False, -1


def fails(*_):
    raise RuntimeError("no start")


@pytest.mark.parametrize("no", [refuses, fails])
def test_a_refused_start_is_tried_once_more(no, tmp_path):
    notes, naps, asked = journal(tmp_path), [], []

    def start(program, args):
        asked.append((program, args))
        return no() if len(asked) == 1 else (True, 4321)

    assert station_exit.start_again(["a"], notes, start=start, sleep=naps.append, say=pytest.fail)
    assert asked == [(sys.executable, ["a"])] * 2 and naps == [station_exit.AGAIN_S]
    assert [(r["stage"], r["status"], r["detail"]["childPid"]) for r in rows(notes.path)] == [
        ("restart-child", "error", 0),
        ("restart-child", "ok", 4321),
    ]


def test_refused_twice_the_person_is_told(tmp_path):
    said = []
    assert not station_exit.start_again([], journal(tmp_path), start=refuses, sleep=lambda s: None, say=said.append)
    assert said == [station_exit.NOT_RESTARTED] and "відкрийте її самі" in said[0]


def message_loop(_text=""):
    """What a message window does on the thread it stands on, without the window."""
    until = time.monotonic() + 0.6
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        user32, message = ctypes.windll.user32, wintypes.MSG()
    while time.monotonic() < until:
        if sys.platform != "win32":
            QCoreApplication.processEvents()
        elif user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            user32.DispatchMessageW(ctypes.byref(message))
        time.sleep(0.005)


def test_nothing_of_the_closed_station_runs_while_the_window_stands():
    ticks = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start(20)
    try:
        message_loop()
        assert ticks, "on Qt's own thread the window would keep the cloud and everything else going"
        ticks.clear()
        began = time.monotonic()
        TELL("text", box=message_loop)
        assert time.monotonic() - began > 0.5, "the person sees it before the process ends"
        assert not ticks
    finally:
        timer.stop()


def test_the_window_never_holds_the_station_for_ever(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(station_exit, "TELL_S", -4.8)  # + 5 s
    began = time.monotonic()
    TELL("text", box=lambda text: release.wait(20))
    assert time.monotonic() - began < 5
    release.set()
    TELL("text", box=fails)
    if sys.platform == "win32":
        import ctypes

        shown = []
        user32 = types.SimpleNamespace(MessageBoxTimeoutW=lambda *a: shown.append(a))
        monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(user32=user32))
        station_exit.message_box("text", 60)
        assert shown[0][1] == "text" and shown[0][-1] == 60000, "it closes by itself"


@pytest.mark.parametrize("old, answered, told", [(512, False, 1), (512, True, 0), (0, False, 0)])
def test_main_waits_for_the_old_station_and_says_when_it_could_not(old, answered, told):
    """main()'s own lines, run with stand-ins."""
    body = next(n for n in ast.parse(MAIN).body if isinstance(n, ast.FunctionDef) and n.name == "main").body
    block = next(n for n in body if isinstance(n, ast.If) and "one_station.acquire" in ast.unparse(n.test))
    taken, said, marks = [], [], []
    world = dict(
        one_station=types.SimpleNamespace(acquire=lambda after=0: taken.append(after), answered=answered),
        old_station=old,
        harness=types.SimpleNamespace(mark=marks.append),
        signal_and_go=lambda token: None,
        x=types.SimpleNamespace(startup_token=""),
        station_exit=types.SimpleNamespace(tell=said.append, NOT_RESTARTED=station_exit.NOT_RESTARTED),
    )
    fn = ast.parse("def start(): pass").body[0]
    fn.body = [block]
    exec(compile(ast.fix_missing_locations(ast.Module([fn], [])), "main", "exec"), world)
    assert world["start"]() == 0
    assert taken == [old] and marks == ["already-running"] and said == [station_exit.NOT_RESTARTED] * told
    assert "old_station = station_exit.restarted_from()" in MAIN


def test_only_the_new_process_knows_whose_place_it_takes():
    env = {station_exit.RESTARTED_FROM: "512"}
    assert station_exit.restarted_from(env) == 512 and env == {}, "what it starts later must not inherit it"
    assert station_exit.restarted_from(env) == 0
    assert station_exit.restarted_from({station_exit.RESTARTED_FROM: "x"}) == 0


# The old station, as main() ends: it holds the lock while it starts the new one and until its process is gone.
OLD = """
import os, sys, time
import station_exit
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from single_instance import SingleInstance
from startup_harness import StartupHarness
app = QCoreApplication([])
folder, name, child = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
guard = SingleInstance(folder, name)
assert guard.acquire()
harness = StartupHarness(folder / "startup-stages.jsonl", "old")
assert station_exit.start_again(["-c", child, str(folder), name], harness)
time.sleep(3)
harness.mark("gone")
os._exit(0)
"""
# The new one, as main() begins.
NEW = """
import sys
import station_exit
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from single_instance import SingleInstance
from startup_harness import StartupHarness
app = QCoreApplication([])
folder = Path(sys.argv[1])
harness = StartupHarness(folder / "startup-stages.jsonl", "new")
old = station_exit.restarted_from()
harness.mark("main-entry", detail={"restartedFrom": old})
guard = SingleInstance(folder, sys.argv[2])
station_exit.at_the_lock(old)
harness.mark("runs" if guard.acquire(after=old) else "already-running")
guard.release()
"""


def test_the_new_station_waits_for_the_old_one_still_closing(tmp_path):
    name = "fpv-uhyliant-test-" + uuid.uuid4().hex[:8]
    old = subprocess.run([sys.executable, "-c", OLD, str(tmp_path), name, NEW], cwd=HERE, timeout=60)
    assert old.returncode == 0
    path, until = tmp_path / "startup-stages.jsonl", time.monotonic() + 40
    while rows(path)[-1]["stage"] not in ("runs", "already-running") and time.monotonic() < until:
        time.sleep(0.1)
    lines = rows(path)
    assert [r["stage"] for r in lines if r["stage"] != "main-entry"] == ["restart-child", "gone", "runs"]
    started, end = lines[0], lines[-1]
    entry = next(r for r in lines if r["stage"] == "main-entry")
    assert entry["pid"] == end["pid"] and entry["detail"]["restartedFrom"] == started["pid"]
    if Path(sys.executable).resolve() == Path(getattr(sys, "_base_executable", sys.executable)).resolve():
        assert entry["pid"] == started["detail"]["childPid"]  # a venv's python.exe starts the real one as its child


# The same new one, but its first process dies while it starts.
DIES_ONCE = """
import os, sys
from pathlib import Path
if not (Path(sys.argv[1]) / "died").exists():
    (Path(sys.argv[1]) / "died").write_text("")
    os._exit(3)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="the station's own process is looked at through Windows")
def test_a_new_station_that_dies_while_it_starts_is_started_once_more(tmp_path):
    """Windows had answered «started»: the old station left, and there was none."""
    name = "fpv-uhyliant-test-" + uuid.uuid4().hex[:8]
    old = subprocess.run([sys.executable, "-c", OLD, str(tmp_path), name, DIES_ONCE + NEW], cwd=HERE, timeout=60)
    assert old.returncode == 0
    path, until = tmp_path / "startup-stages.jsonl", time.monotonic() + 40
    while rows(path)[-1]["stage"] not in ("runs", "already-running") and time.monotonic() < until:
        time.sleep(0.1)
    lines = rows(path)
    assert lines[-1]["stage"] == "runs"
    children = [
        (r["status"], r["detail"]["attempt"], r["detail"].get("ended")) for r in lines if "-child" in r["stage"]
    ]
    assert children == [("ok", 1, None), ("error", 1, 3), ("ok", 2, None)]


def test_when_no_new_station_comes_up_the_person_is_told(tmp_path):
    notes, said = journal(tmp_path), []
    fate = dict(start=lambda *_: (True, 77), sleep=lambda s: None, say=said.append)
    assert not station_exit.start_again([], notes, ended=lambda pid: 3, **fate)
    assert said == [station_exit.NOT_RESTARTED]
    assert [r["detail"].get("ended") for r in rows(notes.path)] == [None, 3, None, 3]
    assert station_exit.start_again([], notes, ended=lambda pid: None, **fate) and len(said) == 1


# A new station that starts, does what the test says, and dies or comes to the lock.
def begun(what):
    code = "import os, sys, time, station_exit; old = station_exit.restarted_from(); " + what
    return subprocess.Popen(
        [sys.executable, "-c", code], cwd=HERE, env={**os.environ, station_exit.RESTARTED_FROM: str(os.getpid())}
    )


only_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows carries the sign")


@only_windows
def test_the_old_station_sees_whether_the_new_one_came_to_the_lock():
    for what, ended in (
        ("os._exit(7)", 7),
        ("station_exit.at_the_lock(old); os._exit(7)", None),
        ("station_exit.at_the_lock(old); time.sleep(60)", None),
    ):
        with station_exit.NewStation() as look:
            new = begun(what)
            try:
                began = time.monotonic()
                assert look.ended(new.pid) == ended, what
                assert time.monotonic() - began < 20, "a new one that came is not waited for"
            finally:
                new.kill()
                new.wait()


@only_windows
def test_a_new_station_that_still_loads_is_neither_given_up_nor_started_twice():
    """A slow PC: 20 s were not enough, and a death after them was not seen."""

    class Kernel:
        looks = 0

        def OpenProcess(self, *_):
            return 5

        def WaitForSingleObject(self, handle, ms):
            self.looks += handle == 5
            clock[0] += ms / 1000
            return 0 if handle == 5 and clock[0] >= dies else 0x102

        def GetExitCodeProcess(self, *_):
            return 1

        def CloseHandle(self, *_):
            return 1

    clock, dies = [0.0], 35.0
    look = station_exit.NewStation()
    look.__exit__()
    look._kernel, look._sign = Kernel(), 9
    assert look.ended(77, clock=lambda: clock[0]) == 0, "seen also after 35 s"
    clock, dies = [0.0], 1e9
    look._kernel = Kernel()
    assert look.ended(77, clock=lambda: clock[0]) is None, "it still loads: that is no failure"
    assert station_exit.UP_S <= clock[0] < station_exit.UP_S + 2

    slept = iter([0.0, 3600.0])  # the PC slept between two looks, then the new one died
    clock, dies = [0.0], 3605.0
    look._kernel = Kernel()

    def after_sleep():
        clock[0] += next(slept, 0.0)
        return clock[0]

    assert look.ended(77, clock=after_sleep) == 0, "the sleep used up the whole wait"


@only_windows
def test_a_journal_that_cannot_be_written_does_not_hold_the_restart(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("")
    from PySide6.QtCore import QProcess

    new = []

    def start(program, args):
        new.append(begun("station_exit.at_the_lock(old); time.sleep(60)"))
        return True, new[-1].pid

    monkeypatch.setattr(QProcess, "startDetached", start)
    began = time.monotonic()
    try:
        assert station_exit.start_again([], StartupHarness(blocker / "startup-stages.jsonl", "x"), say=pytest.fail)
        assert time.monotonic() - began < 12 and len(new) == 1
    finally:
        for process in new:
            process.kill()
            process.wait()


@only_windows
def test_the_sign_of_one_restart_is_not_seen_by_the_next(monkeypatch):
    """Named by the process: an open one from before would say «came» for a new station that has died."""
    from PySide6.QtCore import QProcess

    monkeypatch.setattr(QProcess, "startDetached", lambda *_: (True, 7))
    assert station_exit.start_again([], None, ended=lambda pid: station_exit.at_the_lock(os.getpid()))
    with station_exit.NewStation() as look:
        new = begun("os._exit(7)")
        new.wait()
        assert look.ended(new.pid) == 7


@pytest.mark.parametrize("restart", [True, False])
def test_a_restart_whose_first_modules_do_not_load_ends_at_once(restart):
    """Before main(): the error window would keep the process, and the old station waits for it."""
    code = "import sys; sys.modules['app_paths'] = None\nimport main"
    env = {k: v for k, v in os.environ.items() if k != station_exit.RESTARTED_FROM}
    env |= {station_exit.RESTARTED_FROM: "512"} if restart else {}
    done = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True)
    assert (done.returncode, "ModuleNotFoundError" in done.stderr) == ((2, False) if restart else (1, True))


def test_the_sign_is_given_directly_before_the_lock():
    """A death in make_application (Qt's platform, the display driver) came after «loaded»: nobody was left."""
    body = next(n for n in ast.parse(MAIN).body if isinstance(n, ast.FunctionDef) and n.name == "main").body
    lock = next(i for i, n in enumerate(body) if isinstance(n, ast.If) and "one_station.acquire" in ast.unparse(n.test))
    assert [ast.unparse(n) for n in body[lock - 2 : lock]] == [
        "station_exit.at_the_lock(old_station)",
        "TAKES_PLACE.clear()",
    ]
    assert MAIN.index("app = make_application()") < MAIN.index("station_exit.at_the_lock(")


def test_a_restart_that_falls_before_the_lock_ends_at_once(monkeypatch):
    """The packaged station's error window kept the process, and the old one waited for it in vain."""
    ends, logs = [], []
    monkeypatch.setattr(main, "end_process", ends.append)
    monkeypatch.setattr(main, "log_startup", lambda: logs.append(1))
    monkeypatch.setattr(main, "TAKES_PLACE", [])
    main.fell_while_starting()
    assert (ends, logs) == ([], [1]), "an ordinary start shows its error as before"
    main.TAKES_PLACE.append(512)
    main.fell_while_starting()
    assert (ends, logs) == ([1], [1, 1])

    def full():
        raise OSError("disk full")

    monkeypatch.setattr(main, "log_startup", full)
    main.fell_while_starting()
    assert ends == [1, 1]
    assert "    except BaseException:\n        fell_while_starting()\n        raise" in MAIN


def test_an_old_station_that_does_not_end_is_not_taken_for_an_open_one(tmp_path):
    """Windows takes the message for a process that has no window any more: the new one left without a word."""
    name = "fpv-uhyliant-test-" + uuid.uuid4().hex[:8]
    old, new = SingleInstance(tmp_path, name), SingleInstance(tmp_path, name)
    assert old.acquire()
    try:
        assert not new.acquire(after=os.getpid(), wait_s=0.6)
        assert not new.answered, "main() tells the person"
        assert not new.acquire() and new.answered, "an ordinary second start brings the open one to the front"
    finally:
        old.release()


def test_a_pc_that_slept_does_not_use_up_the_wait(tmp_path, monkeypatch):
    """Windows' clock goes on in sleep: after it the new station left at once, the old one being about to end."""
    clock, tries = [0.0], []

    class Lock:
        def tryLock(self, ms):
            tries.append(ms)
            return len(tries) > 4

        def error(self):
            return QLockFile.LockError.LockFailedError

        def getLockInfo(self):
            return 512, "", ""

        def fileName(self):
            return str(tmp_path)  # cannot be deleted, as a file that a station holds

        def isLocked(self):
            return False

    def sleep(seconds):
        clock[0] += 3600 if len(tries) == 2 else seconds

    monkeypatch.setattr(single_instance, "time", types.SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    guard = SingleInstance(tmp_path, "fpv-uhyliant-test-" + uuid.uuid4().hex[:8])
    guard._lock = Lock()
    assert guard.acquire(after=512)
    guard.release()


def test_never_two_stations_on_the_same_data(tmp_path):
    name = "fpv-uhyliant-test-" + uuid.uuid4().hex[:8]
    running, restarted = SingleInstance(tmp_path, name), SingleInstance(tmp_path, name)
    assert running.acquire()
    began = time.monotonic()
    assert not restarted.acquire(after=os.getpid() + 1, wait_s=20), "another station: as any second start"
    assert time.monotonic() - began < 10 and restarted.answered
    assert not restarted.acquire(after=os.getpid(), wait_s=0.6), "the old one does not end: it keeps the data"
    running.release()
    assert restarted.acquire(after=os.getpid(), wait_s=5)
    restarted.release()


def test_a_lock_that_cannot_be_made_is_not_waited_for(tmp_path, monkeypatch):
    """The folder cannot be written: one core was busy for 30 s, then a false «still closing»."""
    monkeypatch.setattr(single_instance, "REFUSED_S", 0.4)
    guard = SingleInstance(tmp_path, "fpv-uhyliant-test-" + uuid.uuid4().hex[:8])
    tries = []

    class Refused:
        def tryLock(self, ms):
            tries.append(ms)
            return False

        def error(self):
            return QLockFile.LockError.PermissionError

        def getLockInfo(self):
            return 0, "", ""

    guard._lock = Refused()
    began = time.monotonic()
    assert not guard.acquire(after=512, wait_s=20)
    assert time.monotonic() - began < 8 and len(tries) < 15


# --- nobody is interrupted --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("who", ["account", "group", "cloud"])
def test_a_restart_waits_while_this_station_flies_or_records(who):
    """The station's own restart_allowed, with a flight that is being recorded: a recording lives only in an open flight."""
    fn = next(
        n for n in ast.walk(ast.parse(startup_text())) if isinstance(n, ast.FunctionDef) and n.name == "restart_allowed"
    )
    world = dict(
        account=types.SimpleNamespace(inFlight=True),
        group=types.SimpleNamespace(why_others=lambda: False),
        drone_armed=lambda: False,
        rt=types.SimpleNamespace(camera_flash=types.SimpleNamespace(busy=False)),
        d=types.SimpleNamespace(items=[]),
        camera_reflash=types.SimpleNamespace(busy=lambda _id: False),
    )
    exec(compile(ast.Module([fn], []), "restart_allowed", "exec"), world)
    asks = {name: types.SimpleNamespace(restartRequested=Signal()) for name in ("account", "group", "cloud")}
    quits, later = [], []
    station = types.SimpleNamespace(restart_allowed=world["restart_allowed"], **asks)
    application = types.SimpleNamespace(quit=lambda: quits.append(True))
    args = main.watch_restart(station, application, later=lambda ms, call: later.append(call), say=lambda text: None)
    asks[who].restartRequested.slot()
    for _ in range(5):
        later.pop()()
    assert not quits and not args and len(later) == 1
    world["account"].inFlight = False
    while later:
        later.pop()()
    assert quits == [True] and args[1] == who
    page = (HERE / "Main.qml").read_text(encoding="utf-8")
    left = page.split("account.setInFlight(connected);", 1)[1][:200]
    assert "dvrRuntime.stop();" in left, "a recording ends with the flight"
