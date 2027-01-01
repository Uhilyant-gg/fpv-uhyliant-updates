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
from PySide6.QtCore import QCoreApplication

import main
import station_exit
from single_instance import SingleInstance
from source_text import startup_text
from startup_harness import StartupHarness

HERE = Path(main.__file__).parent
MAIN = Path(main.__file__).read_text(encoding="utf-8")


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
    clock = [0.0]
    windows = types.SimpleNamespace(commitDataRequest=Signal())
    session = station_exit.SessionEnd(windows, clock=lambda: clock[0])
    closing = {"closingDown": False}
    root = types.SimpleNamespace(property=closing.get)
    updater = types.SimpleNamespace(state="idle")
    for who in ("account", "group", "cloud"):
        assert station_exit.reason([["--x"], who], updater, root, session) == "restart-" + who
    assert station_exit.reason([], updater, root, session) == "unknown"
    assert station_exit.reason([], updater, root, session, check=True) == "check"
    closing["closingDown"] = True
    assert station_exit.reason([], updater, root, session) == "window-closed"
    windows.commitDataRequest.slot(object())
    assert station_exit.reason([], updater, root, session) == "windows-ending"
    clock[0] = station_exit.SESSION_END_S + 1  # called off by the pilot, closed by hand much later
    assert station_exit.reason([], updater, root, session) == "window-closed"
    updater.state = "installing"
    assert station_exit.reason([], updater, root, session) == "update"
    assert station_exit.reason([], None, None) == "unknown", "a reason that cannot be read never stops the exit"


def test_the_window_says_that_it_closes():
    for name in ("Main.qml", "QuitConfirm.qml"):
        assert "closingDown = true;" in (HERE / name).read_text(encoding="utf-8")
    assert "self.state = 'installing'" in (HERE / "updater_engine.py").read_text(encoding="utf-8")


def test_the_last_words_come_before_the_traces_of_a_crash_are_cleared():
    after = MAIN.split("    code = app.exec()\n    why =", 1)[1]
    assert after.index("'exit'") < after.index("crashes.finish()") < after.index("one_station.release()")
    assert after.index("one_station.release()") < after.index("station_exit.start_again(")


# --- the record never stops or holds anything -------------------------------------------------------------------------
def test_a_folder_that_cannot_be_written_or_a_disk_that_hangs_does_not_hold_the_exit(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    station_exit.last_words(StartupHarness(blocker / "startup-stages.jsonl", "2.1.54"), "exit")

    class Broken:
        def mark(self, *_):
            raise RuntimeError

    station_exit.last_words(Broken(), "exit")
    release = threading.Event()

    class Hangs:
        def mark(self, *_):
            release.wait(20)

    began = time.monotonic()
    station_exit.last_words(Hangs(), "exit", wait_s=0.1)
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
    assert said == [station_exit.NOT_STARTED] and "Відкрийте станцію" in said[0]


def test_only_the_new_process_knows_whose_place_it_takes():
    env = {station_exit.RESTARTED_FROM: "512"}
    assert station_exit.restarted_from(env) == 512 and env == {}, "what it starts later must not inherit it"
    assert station_exit.restarted_from(env) == 0
    assert station_exit.restarted_from({station_exit.RESTARTED_FROM: "x"}) == 0


# The old station: its lock is let go, but the file stays (somebody reads it) and the process ends a little later.
OLD = """
import sys, time
import station_exit
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from single_instance import SingleInstance
from startup_harness import StartupHarness
app = QCoreApplication([])
folder, name, child = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
guard = SingleInstance(folder, name)
assert guard.acquire()
reader = open(folder / "station.lock", "rb")
guard.release()
harness = StartupHarness(folder / "startup-stages.jsonl", "old")
assert station_exit.start_again(["-c", child, str(folder), name], harness)
time.sleep(3)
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
    started, entry, end = rows(path)
    assert (started["stage"], entry["stage"], end["stage"]) == ("restart-child", "main-entry", "runs")
    assert entry["pid"] == end["pid"] and entry["detail"]["restartedFrom"] == started["pid"]
    if Path(sys.executable).resolve() == Path(getattr(sys, "_base_executable", sys.executable)).resolve():
        assert entry["pid"] == started["detail"]["childPid"]  # a venv's python.exe starts the real one as its child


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


# --- nobody is interrupted --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("who", ["account", "group", "cloud"])
def test_a_restart_waits_while_this_station_flies_or_records(who):
    """The station's own restart_allowed, with a flight that is being recorded: a recording lives only in an open flight."""
    fn = next(
        n for n in ast.walk(ast.parse(startup_text())) if isinstance(n, ast.FunctionDef) and n.name == "restart_allowed"
    )
    world = dict(
        account=types.SimpleNamespace(inFlight=True),
        group=types.SimpleNamespace(others_fly=lambda: False),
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
