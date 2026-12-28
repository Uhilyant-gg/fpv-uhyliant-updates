"""«Вийти»: the sticks stop at once, and the process does not stay behind its closed window (trial 2.1.54-rc1)."""

import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

import devices_routeaware
import main
import route_discovery
from test_camera_agent import make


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
        camera_agent=types.SimpleNamespace(close=close),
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
        u=types.SimpleNamespace(stopped=lambda: True), d=types.SimpleNamespace(searchesStopped=lambda: True)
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
