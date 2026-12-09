"""Тести 2.1.3 (owner's drone, 2026-12-10): the screen stood 1.0 s at «Почати політ» (devices.noteSeen's UPDATE), 1.4 s
at «Вийти» (devices.clearActive → camera_features._close waiting for a login's lock) and 0.4-2.5 s in
route_discovery.system_routes (`route print` on the screen's thread). Each is run here on this test's thread as the
screen runs it, with the slow part made slow on purpose (1 s), and watched by the station's own gui_stall.StallWatch
the way gui_stall.install watches the screen: no stall (≥300 ms) may be named."""

import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

import camera_features as cf
import devices as devices_module
import devices_routeaware
import gui_stall

SLOW_S = 1.0


def stalls(action):
    """Runs action on this thread, watched like the screen's thread (beats around it, looks every 50 ms)."""
    seen = []
    watch = gui_stall.StallWatch(main_ident=threading.get_ident(), on_stall=seen.append)
    stop = threading.Event()

    def look():
        while not stop.wait(gui_stall.SAMPLE_MS / 1000.0):
            watch.check()

    watcher = threading.Thread(target=look, daemon=True)
    watch.beat()
    watcher.start()
    try:
        action()
    finally:
        watch.beat()
        stop.set()
        watcher.join(2)
    return seen


def wait_for(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return condition()


class Connections:
    def control_host(self, device):
        return "192.168.1.10"


@pytest.fixture
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def station(monkeypatch, tmp_path: Path, app):
    monkeypatch.setattr(devices_module, "DATA", tmp_path)
    monkeypatch.setattr(devices_module, "DB", tmp_path / "devices.sqlite3")
    monkeypatch.setattr(devices_module, "interfaces", lambda: [])
    monkeypatch.setattr(devices_routeaware, "interfaces", lambda: [])
    d = devices_routeaware.Devices()
    did = d.addDevice("Cam", "OpenIPC", "192.168.1.10", 80, "Network", "")
    with d._connect() as db:
        db.execute("UPDATE devices SET active=1 WHERE id=?", (did,))
    d._load()
    return d, did


def test_the_watch_names_a_stall_on_this_thread():
    """The measuring itself: half a second on the watched thread is named, with where it stood."""
    seen = stalls(lambda: time.sleep(0.5))
    assert len(seen) == 1 and seen[0]["ms"] >= 450
    assert "test_gui_stall_start_exit" in " ".join(seen[0]["stack"]), seen[0]


def test_note_seen_never_waits_for_the_disk(station):
    """«Почати політ»: the probe that answered notes the camera on the screen's thread; the disk write is not there."""
    d, did = station
    real = d._connect

    @contextmanager
    def slow_disk():
        time.sleep(SLOW_S)
        with real() as db:
            yield db

    d._connect = slow_disk
    assert stalls(lambda: d.noteSeen(did, "10.0.0.5", now=1_000_000)) == []
    d.flushSeen()
    d._connect = real
    d._load()
    assert (d.items[0]["lastObservedAt"], d.items[0]["lastSeenAddress"]) == (1_000_000, "10.0.0.5"), "still written"


class Shell:
    """A camera login that takes SLOW_S (the session lock is held meanwhile, as in _with_session)."""

    def __init__(self, log):
        self.log = log

    def __enter__(self):
        self.log.append("login")
        time.sleep(SLOW_S)
        return self

    def __exit__(self, *exc):
        self.log.append("closed")

    def run(self, command, timeout=None):
        return 0, ""


def test_leaving_the_flight_never_waits_for_a_camera_login(station):
    d, did = station
    log = []
    features = cf.CameraFeaturesRuntime(d, Connections(), lambda h: Shell(log))
    features.poll()  # a login starts in its own thread and holds the session lock
    assert wait_for(lambda: log == ["login"], 2)
    assert stalls(d.clearActive) == [], "«Вийти»: the active camera is cleared at once"
    assert wait_for(lambda: "closed" in log and features._session is None), "the old camera's session still closes"


def test_a_session_of_the_next_camera_is_kept(station):
    d, did = station
    log = []
    features = cf.CameraFeaturesRuntime(d, Connections(), lambda h: Shell(log), run_async=False)
    features._close_soon()  # the camera changed …
    features._with_session("192.168.1.10", lambda s: None)  # … and the next one logged in after it
    assert features._session is not None and log == ["login"]
    features._close_soon()
    assert features._session is None and log == ["login", "closed"]


def test_a_search_plans_its_routes_in_its_own_thread(station, monkeypatch):
    d, did = station

    def slow_routes():
        time.sleep(SLOW_S)
        return []

    monkeypatch.setattr(devices_routeaware, "system_routes", slow_routes)
    monkeypatch.setattr(devices_routeaware, "discover_targets", lambda targets, cancel, update, found: [])
    assert stalls(d.discoverOpenIPC) == []
    assert d.scanning
    assert wait_for(lambda: not d.scanning, 5), "the search still runs to its end"
