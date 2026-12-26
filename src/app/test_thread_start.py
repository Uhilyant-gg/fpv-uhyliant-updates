"""«Почати політ» on a PC that has no memory for a new thread (Thread.start raises): the flight starts as usual."""

import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QObject, QSettings, QUrl, Slot
from PySide6.QtQml import QQmlComponent, QQmlEngine

import camera_agent
import flight_log
import flight_recorder
import gui_offload
import job_faults
import pc_network
import push_video
import rtp_relay
import thread_start
import wind

APP = QCoreApplication.instance() or QCoreApplication([])


class NoMemory:
    """Thread.start as Windows answers without memory, while ``on``."""

    def __init__(self, error):
        self.on, self.refused, self._error, self._real = True, [], error, threading.Thread.start

    def start(self, thread):
        if self.on:
            self.refused.append(thread.name)
            raise self._error
        self._real(thread)


@pytest.fixture(params=[RuntimeError("can't start new thread"), MemoryError()], ids=["RuntimeError", "MemoryError"])
def no_memory(request, monkeypatch):
    pc = NoMemory(request.param)
    monkeypatch.setattr(threading.Thread, "start", lambda thread: pc.start(thread))
    monkeypatch.setattr(thread_start, "RETRY_MS", 10)
    monkeypatch.setattr(job_faults, "_last", {})
    yield pc
    thread_start._pending.clear()
    flight_recorder.stop()


def wait_for(done, seconds=5.0):
    until = time.monotonic() + seconds
    while not done() and time.monotonic() < until:
        APP.processEvents()
        time.sleep(0.005)
    return done()


def black_box(tmp_path):
    return flight_log.BlackBoxRuntime(
        lambda: {"fps": 30, "armed": True},
        lambda: {"camera": "K"},
        settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat),
        default_folder=str(tmp_path / "box"),
        recorder_sample=lambda slow: {"fps": 30},
    )


class Next(QObject):
    """The lines of Main.qml's handler after ``blackBox.setActive``."""

    def __init__(self):
        super().__init__()
        self.told = []

    @Slot(bool)
    def setActive(self, on):
        self.told.append(on)


def test_the_flight_starts_without_the_recorder_and_the_rest_of_the_handler_runs(tmp_path, no_memory):
    box, after = black_box(tmp_path), Next()
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("blackBox", box)
    engine.rootContext().setContextProperty("fcLink", after)
    component = QQmlComponent(engine)
    component.setData(
        b"import QtQml\nQtObject { property bool fly: false\n"
        b"onFlyChanged: { blackBox.setActive(fly); fcLink.setActive(fly) } }",
        QUrl(),
    )
    screen = component.create()
    screen.setProperty("fly", True)
    assert after.told == [True], "an error out of the black box ended the handler"
    assert "flight-recorder" in no_memory.refused
    assert box.active and box._timer.isActive(), "the flight's own seconds are written"
    assert not flight_recorder.recording() and not box._fast.isActive()
    folder = box._log.folder
    assert not (folder / flight_recorder.FILE).exists(), "no empty file is left as a record (and none open)"
    screen.setProperty("fly", False)
    assert after.told == [True, False]
    causes = [c["text"] for c in box.lastSummary["verdict"]["causes"]]
    assert any("закінчилася пам’ять" in text for text in causes), "the pilot is told after the flight"
    no_memory.on = False  # the next flight is recorded again
    box.setActive(True)
    assert flight_recorder.recording() and box._no_recorder == {}
    box.setActive(False)
    assert wait_for(lambda: not thread_start._pending)


def test_the_spare_folder_is_not_left_with_an_empty_record(tmp_path, no_memory):
    (tmp_path / "logs").write_text("a file where the folder should be")
    with pytest.raises(thread_start.NO_THREAD):
        flight_recorder.start(tmp_path / "logs" / "f", spare=tmp_path / "spare")
    assert not flight_recorder.recording() and not (tmp_path / "spare").exists()


def test_a_refused_job_is_done_once_there_is_memory(no_memory):
    net = pc_network.PcNetwork(reader=lambda: [])
    net.setActive(True)  # raised before, and its «busy» flag stayed for the whole flight
    assert net._busy and wait_for(lambda: no_memory.refused.count("pc-network") >= 3)
    no_memory.on = False
    assert wait_for(lambda: not net._busy)
    assert net._state["state"] != "unknown"
    net.setActive(False)
    assert any(x["job"] == "pc-network" for x in job_faults.recent)


def test_the_wind_is_asked_later(no_memory):
    position = SimpleNamespace(telemetry={"latitude": 50.0, "longitude": 30.0, "altitude": 10})
    asked = []
    w = wind.WindRuntime(position, fetcher=lambda url: asked.append(url) or b"")
    w.setActive(True)
    assert not asked
    no_memory.on = False
    assert wait_for(lambda: asked and not w._busy)
    w.setActive(False)


def test_the_controls_thread_starts_later_and_never_after_stop(no_memory):
    sent = []
    loop = camera_agent.ControlLoop(lambda: sent.append(1), lambda: None)
    loop.start()
    assert loop.isActive() and not sent
    no_memory.on = False
    assert wait_for(lambda: len(sent) > 3)
    loop.stop()
    no_memory.on = True
    loop = camera_agent.ControlLoop(lambda: sent.append(1), lambda: None)
    loop.start()
    loop.stop()
    time.sleep(0.05)
    sent.clear()
    no_memory.on = False
    assert wait_for(lambda: not thread_start._pending)
    time.sleep(0.05)
    assert not sent, "the controls are off: a late thread sends nothing"


def test_a_worker_refused_its_thread_does_its_jobs_later(no_memory):
    worker, done = gui_offload.Worker("late-worker", limit_s=None), []
    worker.submit(lambda: done.append(1))
    worker.submit(lambda: done.append(2))
    no_memory.on = False
    assert wait_for(lambda: done == [1, 2])


def test_a_thread_refused_inside_a_worker_is_tried_by_the_screens_thread(no_memory):
    ran, outer = [], []
    inner = threading.Thread(target=lambda: ran.append(1), daemon=True)
    worker = threading.Thread(target=lambda: outer.append(thread_start.start(inner)), daemon=True)
    no_memory._real(worker)
    worker.join(5)
    assert outer == [inner] and thread_start.up(inner) and not ran
    no_memory.on = False
    assert wait_for(lambda: ran == [1])


def test_the_relay_stopped_before_its_thread_started_lets_the_port_go(no_memory):
    for _ in range(20):  # a port let go by the search can be given to the relay's own sender: then another one
        relay = rtp_relay.RtpRelay(push_video.free_loopback_port(), push_video.free_loopback_port())
        if relay.start():
            break
    assert relay.alive() and relay._sock is not None
    sockets = [s for s in (relay._sock, relay._side, relay._out) if s is not None]
    relay.stop()
    assert not thread_start._pending, "a relay that was stopped is never started late"
    assert all(s.fileno() == -1 for s in sockets), "its ports were let go"


# The jobs of «Почати політ» and of the flight's first seconds: every thread of theirs starts through thread_start.
FLIGHT_START = (
    "pc_network wind starlink_runtime fc_link dns_ping link_doctor link_monitor key_frame low_latency_player "
    "frame_pacing rtp_relay gui_offload devices controller_discovery flight_log"
).split()


@pytest.mark.parametrize("name", FLIGHT_START)
def test_no_thread_of_the_flights_start_is_started_bare(name):
    source = Path(__file__).with_name(f"{name}.py").read_text(encoding="utf-8")
    bare = re.findall(r"daemon=True\s*\)\.start\(\)|_thread\.start\(\)", source)
    assert not bare, f"{name}: use thread_start.start(), Thread.start() raises when the PC has no memory"
