"""«Почати політ» on a PC that has no memory for a new thread (Thread.start raises): the flight starts as usual."""

import contextlib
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
    "frame_pacing rtp_relay stream_sync camera_agent gui_offload devices controller_discovery flight_log"
).split()


@pytest.mark.parametrize("name", FLIGHT_START)
def test_no_thread_of_the_flights_start_is_started_bare(name):
    source = Path(__file__).with_name(f"{name}.py").read_text(encoding="utf-8")
    bare = re.findall(r"daemon=True\s*\)\.start\(\)|_thread\.start\(\)", source)
    assert not bare, f"{name}: use thread_start.start(), Thread.start() raises when the PC has no memory"


# --- a job decided by the state of now is never run late: memory comes back with the drone armed, another pilot…


@pytest.fixture
def agent(tmp_path, monkeypatch, no_memory):
    from test_camera_agent import make

    monkeypatch.setattr(camera_agent, "RETRY_UNREACHABLE_S", 0.0)
    no_memory.on = False
    made, shell, _sockets, telemetry, _alerts = make(tmp_path)
    made._ensure()
    made._run_async = True
    shell.ran.clear()
    yield SimpleNamespace(it=made, shell=shell, telemetry=telemetry)
    made._run_async = False
    thread_start._pending.clear()


def spin(seconds=0.15):
    wait_for(lambda: False, seconds)


def test_an_agent_replaced_on_the_ground_is_not_replaced_in_the_air(agent, no_memory):
    from test_camera_agent import RC_OTHER

    it = agent.it
    it._run_async = False
    it._status, it._status_at = {"switchable": True, "uptimeS": 900}, time.monotonic()
    it.setEnabled(True)
    it._run_async = True
    it._fc_link.rc = RC_OTHER  # the camera's scan names another receiver input: a restart, on the ground only
    it._status = {"state": "active", "switchable": True, "uptimeS": 901}
    agent.shell.ran.clear()
    no_memory.refused.clear()
    no_memory.on = True
    it._ensure()
    assert "camera-agent" in no_memory.refused and it._busy
    agent.telemetry.telemetry = {"armed": True}  # the controls work meanwhile: the pilot takes off
    no_memory.on = False
    assert wait_for(lambda: not it._busy), "the refused start is told as one that failed"
    it._status_at = time.monotonic()
    spin()
    assert not agent.shell.ran, "nothing on the camera is touched later"
    assert it.enabled and it._repair is None


def test_a_reader_never_writes_itself_as_the_pilot_late(agent, no_memory):
    it = agent.it
    it._owner_noted = False
    it._owner_command = ("10.1.1.2", camera_agent.owner_command("a" * 16, "A", ""))
    no_memory.on = True
    for _ in range(5):
        it._note_owner()
        it._unpark()
    assert not thread_start._pending, "refused jobs do not pile up"
    it._become_reader({"id": "b" * 16, "station": "B"})
    no_memory.on = False
    spin()
    assert not any("owner=" + "a" * 16 in command for command in agent.shell.ran)


@pytest.mark.parametrize("survey", [False, True], ids=["flight", "home screen"])
def test_a_port_search_allowed_on_the_ground_never_begins_in_the_air(tmp_path, monkeypatch, no_memory, survey):
    import fc_link

    armed, looked = [False], []
    items = [{"id": "cam", "openipcIdentity": {"prepared": True}}]
    link = fc_link.FcLinkRuntime(
        SimpleNamespace(activeId="cam", items=items),
        SimpleNamespace(control_host=lambda _d: "10.1.1.2"),
        lambda _host: looked.append(armed[0]),
        store_path=tmp_path / "fc.json",
        may_probe=lambda: not armed[0],
    )
    if survey:
        link.surveyOnce()
    else:
        link.setActive(True)
    assert "fc-link" in no_memory.refused and link._state == "searching"
    armed[0], no_memory.on = True, False
    assert wait_for(lambda: link._state != "searching" and not link._surveying), "it may be searched again"
    spin()
    assert not looked, "no login, no ports opened while armed"
    link.setActive(False)


def test_a_late_dish_question_does_not_go_to_the_camera_left(no_memory):
    import starlink_runtime

    asked = []
    dish = starlink_runtime.StarlinkRuntime.__new__(starlink_runtime.StarlinkRuntime)
    dish._run_async, dish._generation, dish._late = True, 0, threading.local()
    dish._lock, dish._session, dish._session_host = threading.Lock(), None, ""
    dish._shell_for = lambda host: asked.append(host)
    told = []

    def work():
        try:
            dish._with_session("10.1.1.2", lambda s: None)
        except ConnectionError:
            told.append("no answer")

    dish._run(work)
    dish._close()  # «Вийти» before there was memory
    no_memory.on = False
    assert wait_for(lambda: told == ["no answer"]) and not asked


def test_no_empty_record_is_left_when_the_compressor_has_no_memory(tmp_path, monkeypatch):
    def none(*_a, **_k):
        raise MemoryError("Can't allocate memory for compression object")

    monkeypatch.setattr(flight_recorder.gzip.zlib, "compressobj", none)
    with pytest.raises(MemoryError):
        flight_recorder.start(tmp_path / "f")
    assert not flight_recorder.recording() and not list((tmp_path / "f").iterdir())


def test_a_poll_of_the_flight_left_does_not_hide_the_dish_in_the_next(no_memory):
    import starlink_runtime

    dish = starlink_runtime.StarlinkRuntime.__new__(starlink_runtime.StarlinkRuntime)
    dish._busy, dish._no_dish_at = True, -1e9
    dish._apply({"error": "Антена Starlink не відповідає через камеру", "stale": True})
    assert not dish._busy and dish._no_dish_at == -1e9, "asked at the next poll, not in 30 s"


def test_a_refused_search_still_listens_once_there_is_memory(tmp_path, monkeypatch, no_memory):
    import fc_link

    link = fc_link.FcLinkRuntime(
        SimpleNamespace(activeId="cam", items=[{"id": "cam"}]),
        SimpleNamespace(control_host=lambda _d: "10.1.1.2"),
        lambda _host: contextlib.nullcontext(SimpleNamespace(run=lambda _c: (0, ""))),
        store_path=tmp_path / "fc.json",
        may_probe=lambda: True,
    )
    link._retry.setInterval(10)
    listened = []

    def detect(*_a, listen=True, **_k):
        listened.append(listen)
        return {"ports": [], "found": None, "streams": [], "wait": 0}

    monkeypatch.setattr(link, "_detect", detect)
    link.setActive(True)
    spin(0.1)
    assert not listened
    no_memory.on = False
    assert wait_for(lambda: listened == [True]), "the flight's one listening search is not lost"
    link.setActive(False)


# --- the screen's thread goes on at once while the new one works


def test_a_busy_new_thread_does_not_hold_the_screen_s_thread(monkeypatch):
    """«Почати політ» starts 12 threads; each that worked at once kept Python's lock 5 ms and longer (O11).
    By the order of things, not by the clock: a busy PC made the milliseconds of this test its own."""
    back, naps, worked_first = threading.Event(), [], []
    monkeypatch.setattr(thread_start.time, "sleep", lambda s: (naps.append(s), back.wait(5)))

    def busy():
        worked_first.append(not back.is_set())
        until = time.perf_counter() + 0.02
        while time.perf_counter() < until:
            pass

    for _ in range(15):
        back.clear()
        thread = threading.Thread(target=busy, daemon=True)
        thread_start.start(thread)
        back.set()  # the screen's thread goes on
        thread_start.join(thread)
        assert "run" not in vars(thread)
    assert worked_first == [False] * 15
    assert naps == [thread_start.LET_GO_S] * 15 and thread_start.LET_GO_S <= 0.002, "and the work comes no later"


def test_a_thread_started_by_another_one_begins_at_once():
    seen = []

    def outer():
        inner = threading.Thread(target=lambda: None, daemon=True)
        seen.append(thread_start.lets_go(inner) is inner and "run" not in vars(inner))

    thread = threading.Thread(target=outer, daemon=True)
    thread.start()
    thread.join(2)
    assert seen == [True]


def test_threads_begin_in_the_order_they_were_started(monkeypatch):
    """Two started back to back: the sleep of the first may end after the second's."""
    begun, sleep, naps = [], time.sleep, {"first": 0.01, "second": 0.0}
    monkeypatch.setattr(thread_start.time, "sleep", lambda s: sleep(naps.get(threading.current_thread().name, s)))
    threads = [threading.Thread(target=begun.append, args=(name,), name=name, daemon=True) for name in naps]
    for thread in threads:
        thread_start.start(thread)
    for thread in threads:
        thread_start.join(thread, 2)
    assert begun == ["first", "second"]


def test_a_thread_that_never_started_holds_nobody_back():
    thread_start.lets_go(threading.Thread(target=lambda: None))  # Windows refused it
    done = threading.Event()
    thread_start.start(threading.Thread(target=done.set, daemon=True))
    assert done.wait(1)


def test_the_controls_wait_for_no_other_thread(monkeypatch):
    """Review of PR 1112: also the thread that sends the sticks waited up to 20 ms for the one started before it."""
    import controller_discovery
    import fc_link

    monkeypatch.setattr(thread_start, "TURN_S", 5)  # a wait for another thread would be seen
    thread_start.lets_go(threading.Thread(target=lambda: None))  # Windows refused it: it never begins
    sent = threading.Event()
    loop = camera_agent.ControlLoop(sent.set, lambda: None)
    try:
        loop.start()
        assert sent.wait(2)
    finally:
        loop.stop()
    for name in sorted(thread_start.CONTROLS):
        begun = threading.Event()
        thread_start.start(threading.Thread(target=begun.set, name=name, daemon=True))
        assert begun.wait(2), name
    # The list keeps up with the code: every thread these three modules start through here steers, but for the key frame.
    started = set()
    for module in (camera_agent, controller_discovery, fc_link):
        text = Path(module.__file__).read_text(encoding="utf-8")
        started |= set(re.findall(r'threading\.Thread\(target=[\w.]+,(?: args=\([^)]*\),)? name="([\w-]+)"', text))
    assert started - {"key-frame-ssh", "agent-park", "agent-stop"} == thread_start.CONTROLS
