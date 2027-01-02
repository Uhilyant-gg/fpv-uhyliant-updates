"""«Вийти»: the sticks stop at once, and the process does not stay behind its closed window (trial 2.1.54-rc1)."""

import re
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

import camera_agent
import devices_routeaware
import main
import route_discovery
import station_exit
from test_camera_agent import Vault, make


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


class Anything:
    def __getattr__(self, _name):
        return Anything()

    def __call__(self, *_a, **_k):
        return None


def station(**parts):
    names = (
        "pc_power dvr_runtime camera_thermal timeline zone_runtime camera_agent group credentials camera_audio link_panel "
        "broadcast connections camera_features black_box map_tiles fc_link inspector video links pairing m msp_serial "
        "crsf_serial controller controller_actions radio_setup u d station_reach wireguard_hub"
    ).split()
    return types.SimpleNamespace(**{**{n: Anything() for n in names}, **parts})


def test_a_long_recording_does_not_keep_the_sticks_going():
    began, seen = time.monotonic(), {}

    def note(name, wait=0.0):
        time.sleep(wait)
        seen[name] = time.monotonic() - began

    def close(wait_s):
        assert wait_s == 0, "parking on the camera works beside the recording"
        note("controls")
        worker = threading.Thread(target=note, args=("parked", 0.6), daemon=True)
        worker.start()
        return worker

    rt = station(
        camera_agent=types.SimpleNamespace(close=close, closing_over=lambda: note("no more logins")),
        dvr_runtime=types.SimpleNamespace(shutdown=lambda: note("recorded", 0.4)),
        group=types.SimpleNamespace(shutdown=lambda: note("group")),
    )
    rt.black_box = types.SimpleNamespace(setActive=lambda on: note("black box"))
    rt.fc_link = types.SimpleNamespace(setActive=lambda on: note("fc link"))
    failed = []
    main.make_shutdown(rt, log=lambda name, error: failed.append((name, error)))()
    assert seen["controls"] <= seen["black box"] < seen["recorded"], "no link loss told that only the quit made"
    assert seen["fc link"] < seen["recorded"], "nobody looks for the controller's data over SSH meanwhile"
    assert failed == [] and seen["controls"] < 0.2 < seen["recorded"]
    assert seen["parked"] <= seen["group"], "the camera's login is kept until its agent is parked"
    assert seen["parked"] <= seen["no more logins"]


@pytest.mark.parametrize("job", ["stop", "park", "start", "unpark", "owner"])
def test_a_login_that_succeeds_while_the_closed_station_waits_for_the_new_one(tmp_path, monkeypatch, job):
    """The old process lives on, up to a minute, until the new station is at the lock: what it still had on its way to
    the camera must change nothing there, the new station or another one may have the drone by now."""
    import camera_agent_wire

    monkeypatch.setattr(camera_agent_wire, "CLOSE_STOP_S", 0.05)
    agent, shell, *_ = make(tmp_path, vault=Vault() if job == "park" else None)
    if job != "start":
        agent._ensure()
    shell.ran.clear()
    shell.files.clear()
    logged_in, real, before = threading.Event(), agent._shell_for, set(threading.enumerate())

    def slow(host):
        assert logged_in.wait(20)
        return real(host)

    agent._run_async, agent._shell_for = True, slow
    if job == "start":
        agent._install(None, False, False)
    elif job == "unpark":
        agent._unpark()
        agent._session = 0  # nothing of its own to stop: only the login on its way
    elif job == "owner":
        agent._owner_command = (agent._host, "write the pilot's name")
        agent._note_owner()
        agent._session = 0
    failed = []
    main.make_shutdown(station(camera_agent=agent), log=lambda name, error: failed.append((name, error)))()
    at_work = [
        t for t in threading.enumerate() if t not in before and t.name in ("camera-agent", "agent-park", "agent-stop")
    ]
    assert failed == [] and len(at_work) == 1 and shell.ran == []
    waited = []

    def the_new_one_loads(pid):
        logged_in.set()
        at_work[0].join(10)
        waited.append(pid)

    assert station_exit.start_again([], None, start=lambda *_: (True, 7), say=pytest.fail, ended=the_new_one_loads)
    assert waited == [7] and not at_work[0].is_alive()
    looks = {camera_agent.STEERING_PIDS, camera_agent.AGENT_LOOK}  # these only read
    assert shell.files == {} and set(shell.ran) <= looks


@pytest.mark.parametrize("armed", [True, False])
def test_nothing_that_comes_in_while_closing_brings_the_controls_back(tmp_path, armed):
    agent, shell, sock, telemetry, _actions = make(tmp_path)
    agent.setEnabled(True)
    telemetry.telemetry = {"armed": armed}
    agent.close(0)
    sent, ran = len(sock.sent), len(shell.ran)
    assert not agent._frames_allowed()
    agent._enabled = True  # as a start that ends only now would leave it
    assert not agent._frames_allowed()
    agent._finish("start", None)
    agent._ensure()
    agent._send()
    assert (len(sock.sent), len(shell.ran)) == (sent, ran)


def test_the_camera_search_stops_when_the_station_quits(app, monkeypatch):
    asked = []

    def nobody(address, timeout):
        asked.append(address)
        time.sleep(0.2)
        raise TimeoutError

    monkeypatch.setattr(route_discovery.socket, "create_connection", nobody)
    worker = devices_routeaware.DiscoveryWorker([f"192.168.77.{n}" for n in range(1, 255)])
    devices = types.SimpleNamespace(_worker=worker, _manual_worker=None, _leaving=[])
    quit_ = devices_routeaware.RouteAwareDevices
    worker.start()
    deadline = time.monotonic() + 5
    while not asked and time.monotonic() < deadline:
        time.sleep(0.01)
    assert asked and not quit_.searchesStopped(devices)
    began = time.monotonic()
    quit_.stopSearches(devices)
    assert worker.wait(3000), "a whole network of silent addresses is not asked to the end"
    assert time.monotonic() - began < 2 and quit_.searchesStopped(devices)


def test_the_process_ends_itself_while_something_still_asks_the_network():
    rt = types.SimpleNamespace(
        u=types.SimpleNamespace(stopped=lambda: True),
        d=types.SimpleNamespace(searchesStopped=lambda: True),
        m=types.SimpleNamespace(stopped=lambda: True),
    )
    before = main.still_working(rt)
    release = threading.Event()
    pool = threading.Thread(target=release.wait, args=(5,))  # as a pool's thread: Python waits for it at the end
    pool.start()
    assert main.still_working(rt)
    release.set()
    pool.join()
    assert main.still_working(rt) == before
    rt.d.searchesStopped = lambda: False
    assert main.still_working(rt)


def test_the_packaged_station_without_a_console_ends_too():
    """No console = sys.stdout is None: the flush before the end failed there and the process stayed (trial 2026-12-26)."""
    code = (
        "import sys, threading, time, main\n"
        "threading.Thread(target=time.sleep, args=(60,)).start()\n"
        "sys.stdout = sys.stderr = None\n"
        "main.end_process(7)\n"
    )
    here = str(Path(main.__file__).parent)
    assert subprocess.run([sys.executable, "-c", code], cwd=here, timeout=40).returncode == 7


# The station's end with a thread that outlives its bounded wait: main() returns, Python destroys what is left.
THE_END = """
import sys, time, types
from PySide6.QtCore import QCoreApplication
import camera_audio, main, mavlink_runtime

def slow(*_a, **_k):
    time.sleep(6)
    raise OSError("no port")

def station():
    app = QCoreApplication([])
    mavlink_runtime.mavutil.mavlink_connection = slow
    m = mavlink_runtime.MavlinkRuntime(auto_start=False)
    if sys.argv[1] == "telemetry":
        m.start()
    else:
        sink = camera_audio.ThreadedSink(slow, 1.0, lambda *_: None)
    time.sleep(0.3)
    m.shutdown()
    if sys.argv[1] == "sound":
        sink.stop(wait=True)
    rt = types.SimpleNamespace(
        u=types.SimpleNamespace(stopped=lambda: True), d=types.SimpleNamespace(searchesStopped=lambda: True), m=m
    )
    print("still working:", main.still_working(rt), flush=True)
    if main.still_working(rt):
        main.end_process(7)
    return 7

raise SystemExit(station())
"""


def the_end(what):
    here = str(Path(main.__file__).parent)
    return subprocess.run([sys.executable, "-c", THE_END, what], cwd=here, timeout=60, capture_output=True, text=True)


@pytest.mark.parametrize("what", ["telemetry", "sound"])
def test_a_thread_that_does_not_end_in_time_never_aborts_the_station(what):
    """2.1.54-rc7 on the second PC: a restart 3 s after the start, and Qt aborted the old process (0xc0000409)."""
    done = the_end(what)
    assert done.returncode == 7 and "still working: True" in done.stdout, done.stderr


def test_a_sound_output_just_opening_does_not_keep_the_old_process():
    """The real sound output (silent: nothing is written), ended while Windows opens it. By os._exit the process stayed
    for ever in 3 of 4 tries (review of the repair, 2026-12-31). A PC without sound has nothing to open: it just ends."""
    code = (
        "import time, camera_audio, main\n"
        "from PySide6.QtCore import QCoreApplication\n"
        "app = QCoreApplication([])\n"
        "sink = camera_audio.ThreadedSink(camera_audio.qt_sink, 0.0, lambda *_: None)\n"
        "time.sleep(0.05)\n"
        "main.end_process(7)\n"
    )
    here = str(Path(main.__file__).parent)
    for _ in range(4):
        assert subprocess.run([sys.executable, "-c", code], cwd=here, timeout=20).returncode == 7


def test_every_thread_of_qt_is_asked_at_the_end():
    """A new QThread in the station: main.still_working must ask about it too, then count it here."""
    folder = Path(main.__file__).parent
    found = {}
    for file in folder.glob("*.py"):
        threads = re.findall(r"\(QThread\)|= QThread\(", file.read_text(encoding="utf-8"))
        if threads and not file.name.startswith("test_"):
            found[file.name] = len(threads)
    assert found == {"camera_audio.py": 1, "devices_routeaware.py": 2, "mavlink_runtime.py": 1, "updater_engine.py": 1}
