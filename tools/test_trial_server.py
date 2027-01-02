"""The door of the trial station's test mode and its client: who is let in, what is said back, when it is not there."""

import base64
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import trial_ctl
from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtNetwork import QHostAddress

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src" / "app"), str(ROOT / "tools" / "trial_station")]
import trial_driver  # noqa: E402
import trial_main  # noqa: E402
import trial_server  # noqa: E402

PICTURE = b"\x89PNG" + bytes(range(256)) * 20000  # 5 MB: more than one write to the network


class Driver:
    """The driver's methods, each noting what it was asked."""

    def __init__(self):
        self.asked = []

    def state(self):
        self.asked.append(("state",))
        return {"page": "home"}

    def press(self, name, number=None):
        self.asked.append(("press", name, number))
        if name != "homeThemeToggle":
            raise trial_driver.Refused(f"«{name}» не в переліку дозволених")
        return {"pressed": name}

    def wheel(self, name, notches):
        self.asked.append(("wheel", name, notches))
        return {"wheel": name, "before": 0}

    def scrolled(self, name):
        return {"at": 120}

    def picture(self):
        return {"png": base64.b64encode(PICTURE).decode()}

    def items(self):
        raise RuntimeError("broken")


@pytest.fixture
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def server(app, tmp_path):
    made = trial_server.Server(Driver(), tmp_path, app)  # as in the station
    assert made.start()
    yield made
    made.stop()


def beside(work):
    """Runs ``work`` in a thread while the station's side answers here."""
    result = {}

    def run():
        try:
            result["got"] = work()
        except BaseException as error:  # noqa: BLE001 - raised again below
            result["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    end = time.monotonic() + 30
    while thread.is_alive() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.002)
    assert not thread.is_alive(), "no answer"
    if "error" in result:
        raise result["error"]
    return result["got"]


def mark(server):
    return json.loads(server.path.read_text(encoding="utf-8"))


def raw(server, data: bytes, *more) -> bytes:
    def talk():
        with socket.create_connection(("127.0.0.1", mark(server)["port"]), timeout=15) as s:
            s.sendall(data)
            for piece in more:
                time.sleep(0.1)
                s.sendall(piece)
            try:
                return b"".join(iter(lambda: s.recv(65536), b""))
            except ConnectionError:
                return b""

    return beside(talk)


def line(**fields) -> bytes:
    return json.dumps(fields).encode() + b"\n"


# --- what other test files left -------------------------------------------------------------------------------------------
LEFT = """
import threading
from PySide6.QtCore import QCoreApplication, QObject, QTimer

app = QCoreApplication.instance() or QCoreApplication([])
died_in = []

class Left(QObject):
    def __init__(self):
        super().__init__()
        self.itself, self.timer = self, QTimer(self)
        self.timer.start(1)

    def __del__(self):
        died_in.append(threading.current_thread() is threading.main_thread())

def test_leaves_it():
    Left()
"""
LATER = """
import threading
from test_a_left import died_in

def test_a_thread_makes_much():
    thread = threading.Thread(target=lambda: [[] for _ in range(200_000)])
    thread.start()
    thread.join()
    assert died_in == [True]
"""


def test_what_a_test_left_dies_on_the_main_thread(tmp_path):
    """Linux, 2027-01-02: a worker of this file freed the running timers of test_trial_own_keys, the event loop crashed."""
    (tmp_path / "conftest.py").write_text((ROOT / "tools" / "conftest.py").read_text("utf-8").replace(
        "Path(__file__).resolve().parents[1]", f"Path({str(ROOT)!r})"), "utf-8")  # fmt: skip
    (tmp_path / "test_a_left.py").write_text(LEFT, "utf-8")
    (tmp_path / "test_b_later.py").write_text(LATER, "utf-8")
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path)]
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr


# --- the door --------------------------------------------------------------------------------------------------------
def test_it_listens_on_this_computer_only(server):
    assert server._tcp.serverAddress() == QHostAddress(QHostAddress.SpecialAddress.LocalHost)
    assert mark(server)["port"] == server._tcp.serverPort() != 0
    assert mark(server)["pid"] == os.getpid()


def test_the_secret_is_long_and_new_at_every_start(app, tmp_path):
    seen = set()
    for _ in range(3):
        made = trial_server.Server(Driver(), tmp_path, app)  # as in the station
        assert made.start()
        seen.add(mark(made)["secret"])
        made.stop()
    assert len(seen) == 3 and all(len(secret) == 64 for secret in seen)


def test_the_file_with_the_secret_goes_with_the_station(server):
    assert server.path.exists()
    server.stop()
    assert not server.path.exists()


def test_the_right_secret_is_answered(server):
    answer = json.loads(raw(server, line(secret=mark(server)["secret"], do="state")))
    assert answer == {"ok": True, "page": "home"}


@pytest.mark.parametrize(
    "data",
    [
        line(do="state"),
        line(secret="", do="state"),
        line(secret="0" * 64, do="state"),
        line(secret=None, do="state"),
        line(secret=["x"], do="state"),
        line(secret="ї\ud800", do="state"),
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
        b"POST / HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}",
        b"[]\n",
        b"5\n",
        b"\n",
        b"\xff\xfe\n",
        b"[" * 4000 + b"\n",
        b"x" * 9000,
        b"x" * 9000 + b"\n",
    ],
)
def test_without_the_secret_nothing_is_said_and_nothing_done(server, data):
    assert raw(server, data) == b""
    assert server._driver.asked == []


def test_a_web_page_with_the_secret_in_its_body_is_not_let_in_either(server):
    body = line(secret=mark(server)["secret"], do="state")
    assert raw(server, b"POST / HTTP/1.1\r\nContent-Length: %d\r\n\r\n" % len(body) + body) == b""
    assert server._driver.asked == []


@pytest.mark.parametrize(
    "fields",
    [
        {"do": "fly"},
        {"do": "qml", "text": "1"},
        {"do": "answer"},
        {"do": "__init__"},
        {"do": None},
        {"do": ["state"]},
        {},
        {"do": "state", "name": "x"},
        {"do": "press", "name": "homeThemeToggle", "where": "home"},
    ],
)
def test_an_unknown_command_or_a_field_too_many_does_nothing(server, fields):
    answer = json.loads(raw(server, line(secret=mark(server)["secret"], **fields)))
    assert answer["ok"] is False and answer["why"]
    assert server._driver.asked == []


def test_every_command_is_a_method_of_the_driver_and_takes_what_is_written():
    import inspect

    for method, names in trial_server.COMMANDS.values():
        found = inspect.signature(getattr(trial_driver.Driver, method)).parameters
        assert tuple(found)[1:] == names, method
    assert set(trial_server.COMMANDS) == {
        "state", "items", "picture", "scrolled", "press", "open", "close", "wheel", "escape",
    }  # fmt: skip


def test_a_command_in_pieces_is_put_together_and_one_connection_is_one_command(server):
    whole = line(secret=mark(server)["secret"], do="state")
    assert json.loads(raw(server, whole[:20], whole[20:]))["ok"]
    server._driver.asked.clear()
    assert raw(server, whole + whole).count(b"\n") == 1
    assert server._driver.asked == [("state",)]


def test_a_fault_of_the_test_mode_is_an_answer_and_the_station_goes_on(server, capsys):
    answer = json.loads(raw(server, line(secret=mark(server)["secret"], do="items")))
    assert answer == {"ok": False, "why": "RuntimeError: broken"}
    assert json.loads(raw(server, line(secret=mark(server)["secret"], do="state")))["ok"]


def test_a_silent_connection_is_closed_and_a_slow_reader_gets_the_whole_picture(server, monkeypatch):
    monkeypatch.setattr(trial_server, "PATIENCE_MS", 1500)
    monkeypatch.setattr(sys.modules[__name__], "PICTURE", PICTURE * 4)  # more than the system holds (Linux)
    began = time.monotonic()
    assert raw(server, b"") == b""
    assert time.monotonic() - began < 10

    def slowly():
        with socket.socket() as s:
            s.settimeout(15)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 16)  # else the system takes the picture at once
            s.connect(("127.0.0.1", mark(server)["port"]))
            s.sendall(line(secret=mark(server)["secret"], do="picture"))
            got = b""
            with s.makefile("rb") as reader:
                while piece := reader.read(1 << 18):  # a whole piece, in however many parts it comes
                    got += piece
                    time.sleep(0.04)  # altogether longer than the patience, each pause much shorter
            return got

    assert base64.b64decode(json.loads(beside(slowly))["png"]) == PICTURE


class Slow(Driver):
    """Answers later, as a picture does."""

    def __init__(self, work=None, after_ms=0):
        super().__init__()
        self.work, self.after_ms, self.threads = work, after_ms, []

    def picture(self):
        later = trial_driver.Later()
        self.kept = later

        def made():
            self.threads.append(threading.current_thread())
            return self.work()

        QTimer.singleShot(self.after_ms, lambda: later.ready.emit(made))
        return later


def test_what_takes_long_is_made_beside_the_screen_and_the_client_waits_for_it(server, monkeypatch):
    monkeypatch.setattr(trial_server, "PATIENCE_MS", 300)

    def work():
        time.sleep(0.6)  # longer than a silent client is waited for
        return {"png": "x" * 3_000_000}

    server._driver = Slow(work, after_ms=500)
    ticks = []
    beat = QTimer()
    beat.timeout.connect(lambda: ticks.append(time.monotonic()))
    beat.start(10)
    answer = json.loads(raw(server, line(secret=mark(server)["secret"], do="picture")))
    assert answer == {"ok": True, "png": "x" * 3_000_000}
    assert server._driver.threads[0] is not threading.main_thread()
    assert len(ticks) > 20, "the screen's thread went on"


def test_a_later_answer_may_be_a_refusal_or_a_fault(server, capsys):
    def refuse():
        raise trial_driver.Refused("не вийшло")

    server._driver = Slow(refuse)
    assert json.loads(raw(server, line(secret=mark(server)["secret"], do="picture"))) == {
        "ok": False,
        "why": "не вийшло",
    }
    server._driver = Slow(lambda: 1 / 0)
    assert "ZeroDivisionError" in json.loads(raw(server, line(secret=mark(server)["secret"], do="picture")))["why"]


def test_a_client_that_went_away_before_its_answer_harms_nothing(server):
    server._driver = Slow(lambda: {"png": "x"}, after_ms=400)

    def leave():
        with socket.create_connection(("127.0.0.1", mark(server)["port"]), timeout=15) as s:
            s.sendall(line(secret=mark(server)["secret"], do="picture"))
            time.sleep(0.1)

    beside(leave)
    beside(lambda: time.sleep(0.8))
    assert server._driver.threads and not server._sockets
    assert json.loads(raw(server, line(secret=mark(server)["secret"], do="state")))["ok"]


def test_the_answer_knows_that_its_client_went_away(server):
    server._driver = Slow(dict, after_ms=60_000)
    secret = mark(server)["secret"]

    def ask_and_go():
        with socket.create_connection(("127.0.0.1", mark(server)["port"])) as s:
            s.sendall(line(secret=secret, do="picture"))
            time.sleep(0.3)

    beside(ask_and_go)
    beside(lambda: time.sleep(0.3))
    assert server._driver.kept.unwanted is True and server._waits == {}


def test_too_many_connections_are_closed(server):
    def many():
        port = mark(server)["port"]
        held = [socket.create_connection(("127.0.0.1", port), timeout=15) for _ in range(trial_server.MOST)]
        time.sleep(0.3)
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=15) as s:
                try:
                    return s.recv(10)
                except ConnectionError:
                    return b""
        finally:
            for s in held:
                s.close()

    assert beside(many) == b""


# --- the client --------------------------------------------------------------------------------------------------------
@pytest.fixture
def client(server, monkeypatch):
    monkeypatch.setattr(trial_ctl, "mark_file", lambda: server.path)
    monkeypatch.setattr(trial_ctl, "SETTLE_S", 0.01)
    return lambda *argv: beside(lambda: trial_ctl.main(list(argv)))


def test_the_client_says_done_refused_and_no_station(client, server, capsys):
    assert client("press", "homeThemeToggle") == 0
    assert json.loads(capsys.readouterr().out) == {
        "ok": True,
        "pressed": "homeThemeToggle",
        "state": {"ok": True, "page": "home"},
    }
    assert client("press", "cameraFly") == 1
    assert "не в переліку" in capsys.readouterr().err
    server.stop()
    assert client("state") == trial_ctl.NO_STATION
    assert "не працює" in capsys.readouterr().err


def test_a_file_left_by_a_station_that_died_is_no_station(client, server, capsys):
    kept = server.path.read_text(encoding="utf-8")
    server.stop()
    server.path.write_text(kept, encoding="utf-8")
    assert client("state") == trial_ctl.NO_STATION
    server.path.write_text("{", encoding="utf-8")
    assert client("state") == trial_ctl.NO_STATION


def test_the_client_never_shows_the_secret(client, server, capsys):
    for argv in (("state",), ("press", "cameraFly"), ("items",)):
        client(*argv)
    said = capsys.readouterr()
    assert mark(server)["secret"] not in said.out + said.err


def test_the_wheel_waits_and_says_where_the_list_is(client, server, capsys):
    assert client("wheel", "hardwareScroll", "-3") == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "wheel": "hardwareScroll", "before": 0, "at": 120}
    assert server._driver.asked == [("wheel", "hardwareScroll", -3)]


def test_the_picture_goes_to_the_file(client, tmp_path, capsys):
    assert client("picture", str(tmp_path / "w.png")) == 0
    assert (tmp_path / "w.png").read_bytes() == PICTURE


def test_the_list_says_what_may_be_pressed():
    lines = trial_ctl.item_lines(
        [
            {"name": "homeArchive", "text": "Архів", "seen": True, "allowed": True},
            {"name": "cameraFly", "text": "", "label": "Летіти", "seen": True, "allowed": False, "enabled": False},
            {"name": "", "text": "просто\nтекст", "seen": True},
            {"name": "hubClose", "text": "x", "seen": False, "allowed": True},
        ]
    )
    assert [x.split() for x in lines] == [
        ["+", "homeArchive", "Архів"],
        ["-", "cameraFly", "Летіти", "(неактивна)"],
        ["·", "просто", "текст"],
    ]


# --- when it is there ---------------------------------------------------------------------------------------------------
def test_a_built_program_needs_a_trial_version():
    assert trial_main.allowed("2.1.54-rc1", True)
    for version in ("2.1.54", "2.1.54-rc", "2.1.54-rc1.2", "2.1.54-beta1", "v2.1.54-rc1", ""):
        assert not trial_main.allowed(version, True), version
    assert trial_main.allowed("2.1.54", False), "from the source"


def test_a_release_built_from_this_entry_does_not_start(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(trial_main.station, "VERSION", "2.1.54")
    monkeypatch.setattr(trial_main.station, "main", lambda: pytest.fail("started"))
    with pytest.raises(SystemExit, match="not a trial version"):
        trial_main.run()


@pytest.mark.parametrize("smoke", [True, False])
def test_no_door_in_the_first_run_check(app, monkeypatch, tmp_path, smoke):
    from types import SimpleNamespace

    made = []

    class Server:
        def __init__(self, driver, folder, parent):
            made.append(folder)

        def start(self):
            return False

    monkeypatch.setattr(trial_server, "Server", Server)
    monkeypatch.setattr(trial_driver, "Driver", lambda root, rt, folder: None)
    monkeypatch.setattr(trial_main.station, "DATA", tmp_path)
    began = []
    started = trial_main.with_test_mode(lambda *a: began.append(a))
    started(1, SimpleNamespace(first_run_acceptance_smoke=smoke), 3, app, 5)
    assert len(began) == 1, "the station itself starts either way"
    assert made == ([] if smoke else [tmp_path])


def test_a_fault_at_its_start_leaves_the_station_running(app, monkeypatch, tmp_path):
    from types import SimpleNamespace

    def full(*_a, **_k):
        raise OSError("no space")

    monkeypatch.setattr(trial_server, "write_json_atomic", full)
    monkeypatch.setattr(trial_driver, "Driver", lambda root, rt, folder: None)
    monkeypatch.setattr(trial_main.station, "DATA", tmp_path)
    trial_main.with_test_mode(lambda *a: None)(1, SimpleNamespace(first_run_acceptance_smoke=False), 3, app, 5)
    assert "no space" in (tmp_path / "startup.log").read_text(encoding="utf-8")


def test_a_double_click_does_not_open_the_installed_stations_data(tmp_path):
    """trial_main.py as the program itself, with a stand-in for the station: what LOCALAPPDATA it is loaded with."""
    code = (
        "import os, runpy, sys, types\nfrom PySide6.QtCore import QStandardPaths\n"
        "class Main(types.ModuleType):\n"
        "    def __getattr__(self, name):\n"
        "        if name == 'VERSION': self.first = os.environ['LOCALAPPDATA']; return '1.2.3-rc1'\n"
        "        if name == 'schedule_start': return None\n"
        "        raise AttributeError(name)\n"
        "    def main(self): print(self.first, QStandardPaths.isTestModeEnabled(), sep='|'); return 0\n"
        "sys.modules['main'] = Main('main')\nsys.argv = ['trial']\nrunpy.run_path(FILE, run_name='__main__')"
    ).replace("FILE", repr(trial_main.__file__))
    env = {k: v for k, v in os.environ.items() if k != "UH_TEST_DATA"} | {"LOCALAPPDATA": str(tmp_path)}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == f"{tmp_path / 'FPV-Uhyliant-Trial'}|True", done.stderr


def test_the_client_looks_where_the_trial_station_writes(monkeypatch, tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path)}
    trial_main.own_folder(env)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert trial_ctl.mark_file() == Path(env["LOCALAPPDATA"]) / "FPV-Uhyliant" / trial_server.FILE
    first = dict(env)
    trial_main.own_folder(env)  # the station restarted itself
    import wireguard_hub

    # … and by that very folder the PC's WireGuard hub tells a trial from the installed station
    assert wireguard_hub.trial_mark(Path(env["LOCALAPPDATA"]) / "FPV-Uhyliant").startswith("-trial-")
    assert env == first
    monkeypatch.setenv("LOCALAPPDATA", env["LOCALAPPDATA"])  # a shell that inherited it
    assert trial_ctl.mark_file() == Path(first["LOCALAPPDATA"]) / "FPV-Uhyliant" / trial_server.FILE


def test_what_was_not_known_goes_over_to_a_restarted_station(app, monkeypatch):
    from PySide6.QtCore import QObject

    said = {"now": ["", True, True]}
    monkeypatch.setenv(trial_driver.NOT_OFF, "")
    monkeypatch.setattr(trial_driver.QQmlEngine, "contextForObject", lambda root: None)
    monkeypatch.setattr(
        trial_driver.Driver,
        "qml",
        lambda self, text: json.dumps(said["now"]) if text == trial_driver.FLIGHT_NOW else False,
    )
    roots = [QObject(), QObject()]
    first = trial_driver.Driver(roots[0])
    assert first.may_be_armed() is True  # armed, heard at home before any flight
    said["now"] = ["", False, None]
    second = trial_driver.Driver(roots[1])
    assert second.may_be_armed() is True  # the station restarted itself, the data are old
    said["now"] = ["cam1", True, False]
    assert second.may_be_armed() is True
    second._drone_since -= trial_driver.OTHERS_DATA_S + 1
    assert second.may_be_armed() is False  # that drone says «off»: enough
    assert json.loads(os.environ[trial_driver.NOT_OFF]) == []


def test_another_station_of_this_computer_is_noticed(monkeypatch):
    from types import SimpleNamespace

    import psutil
    import single_instance

    names = []
    monkeypatch.setattr(single_instance, "server_name", lambda: "station-x-trial")
    monkeypatch.setattr(trial_driver.os, "listdir", lambda folder: names)

    def held(*pids, port=trial_driver.MAVLINK_PORT):
        rows = [SimpleNamespace(laddr=SimpleNamespace(port=port), pid=pid) for pid in pids]
        monkeypatch.setattr(psutil, "net_connections", lambda kind: rows + [SimpleNamespace(laddr=(), pid=1)])
        return trial_driver._other_station()

    assert held() is False and held(os.getpid()) is False and held(os.getpid() + 1, port=5760) is False
    assert held(os.getpid(), os.getpid() + 1) is True and held(None) is True
    names.append("station-x-trial")  # its own
    assert held() is False
    names.append("station-x")
    assert held() is True


def test_the_installed_stations_name_is_seen_without_calling_it(monkeypatch):
    import single_instance
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtNetwork import QLocalServer

    app = QCoreApplication.instance() or QCoreApplication([])
    name = f"uh-test-station-{os.getpid()}"
    monkeypatch.setattr(single_instance, "server_name", lambda: name + "-trial")
    monkeypatch.setattr(trial_driver, "MAVLINK_PORT", 1)
    assert trial_driver._other_station() is False
    server = QLocalServer()
    assert server.listen(name)
    try:
        assert trial_driver._other_station() is True
        app.processEvents()
        assert not server.hasPendingConnections(), "its window would come to the front"
    finally:
        server.close()


def test_a_radio_that_is_there_or_may_be_there_is_noticed():
    from types import SimpleNamespace as Space

    def driver(absent=True, port="", via="", enabled=False, **more):
        looks = []
        source = Space(diagnosis=lambda: {"stage": "x", "port": port})
        controller = Space(absent=absent, onboarding=Space(source=source), observe=lambda: looks.append(1))
        rt = Space(controller=controller, controller_actions=Space(via=via), camera_agent=Space(enabled=enabled))
        return Space(rt=Space(**(vars(rt) | more)), looks=looks)

    radio = trial_driver.Driver._radio
    none = driver()
    assert radio(none) is False and none.looks == [1]
    assert radio(none, look=False) is False and none.looks == [1]
    # Seen; a port of its kind that is silent or busy; its channels are read; the controls are on.
    for there in (driver(absent=False), driver(port="COM5"), driver(via="script"), driver(enabled=True)):
        assert radio(there) is True
    assert radio(driver(controller=None)) is True, "not known"
    assert radio(Space(rt=None)) is True


@pytest.mark.parametrize("names, expected", [(["A", "B"], ("max", "B")), (["A"], ("window", ""))])
def test_the_first_start_leaves_the_main_display_alone(monkeypatch, tmp_path, names, expected):
    from types import SimpleNamespace

    import window_memory
    from PySide6 import QtGui

    screens = [SimpleNamespace(name=lambda n=n: n) for n in names]
    monkeypatch.setattr(
        QtGui, "QGuiApplication", SimpleNamespace(screens=lambda: screens, primaryScreen=lambda: screens[0])
    )
    path = tmp_path / "window.ini"
    restore = trial_main.beside_the_owner(lambda window, path: window_memory.read(path))
    first = restore(None, path)
    assert (first["mode"], first["screen"]) == expected
    window_memory.write(path, {"mode": "full", "screen": "A"})  # chosen since then
    assert restore(None, path)["mode"] == "full"


# --- the watch of the motors runs for days ---------------------------------------------------------------------------
WATCHED = """
import os
import psutil
import trial_driver as td
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 - the window is one

app, engine = QGuiApplication([]), QQmlApplicationEngine()
engine.loadData(b'''import QtQuick
import QtQuick.Window
Window { property var fields: ({connected: true, health: "ok", armed: false}); property var broken: null
    property var telemetryRuntime: ({fields: fields}); property var devicesModel: ({activeId: "camera"}) }''')
root = engine.rootObjects()[0]
driver, own = td.Driver(root), psutil.Process()

def watched(times):
    for number in range(times):
        driver.watch()
        if number % 100 == 0:
            app.processEvents()
    return own.memory_full_info().uss

before = watched(1000)
print("grown", watched(6000) - before)
# The same text says what is so now, and after an error too.
print(driver.qml(td.FLIGHT_NOW))
root.setProperty("fields", {"connected": True, "health": "ok", "armed": True})
print(driver.qml(td.FLIGHT_NOW))
try:
    driver.qml("broken.word")
except td.Refused:
    print("refused")
root.setProperty("broken", {"word": "whole"})
print(driver.qml("broken.word"), flush=True)
os._exit(0)
"""


def test_the_watch_keeps_no_memory():
    """Every look left 3.6 KB for good: an idle trial station grew by 51 MB an hour (2027-01-02)."""
    folders = os.pathsep.join([str(ROOT / "tools" / "trial_station"), str(ROOT / "src" / "app")])
    env = os.environ | {"QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": folders}
    done = subprocess.run([sys.executable, "-c", WATCHED], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    grown, off, on, error, mended = done.stdout.splitlines()
    assert int(grown.split()[1]) < 5_000_000, f"{grown} bytes in 6000 looks"  # before: 21 million
    assert (off, on) == ('["camera",true,false]', '["camera",true,true]')
    assert (error, mended) == ("refused", "whole")


WINDOWS_OFTEN = """
import os
import psutil
import trial_driver as td
from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 - the window is one

app, engine = QGuiApplication([]), QQmlApplicationEngine()
engine.loadData(b'''import QtQuick
import QtQuick.Controls
ApplicationWindow {
    Popup { objectName: "popup"; property int times: 0; closePolicy: Popup.CloseOnEscape; function reject() { times++ } }
    Item { id: cameraCell; property string cameraId: "cam1"; Item { objectName: "button" } } }''')
root = engine.rootObjects()[0]
td.Driver.qml = lambda self, text: '["", false, null]' if text == td.FLIGHT_NOW else False
driver, own = td.Driver(root), psutil.Process()
popup, button = root.findChild(QObject, "popup"), root.findChild(QObject, "button")
driver._free, driver.popups = lambda: None, lambda: [(popup, None)]
driver._gone = lambda popup, answer: answer
td.rules.ESCAPE = ("popup",)

def used(times):
    for number in range(times):
        assert driver._policy(popup) == td.CLOSE_ON_ESCAPE and driver._camera_of(button) == "cam1"
        driver.escape()
        if number % 100 == 0:
            app.processEvents()
    return own.memory_full_info().uss

before = used(500)
print("grown", used(3000) - before, popup.property("times"), flush=True)
os._exit(0)
"""


def test_the_commands_keep_no_memory():
    folders = os.pathsep.join([str(ROOT / "tools" / "trial_station"), str(ROOT / "src" / "app")])
    env = os.environ | {"QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": folders}
    done = subprocess.run([sys.executable, "-c", WINDOWS_OFTEN], env=env, capture_output=True, text=True, timeout=120)
    # Not its exit code: Qt Quick Controls sometimes end badly in os._exit(), after everything was done and said.
    assert len(done.stdout.split()) == 3, (done.returncode, done.stderr)
    _, grown, times = done.stdout.split()
    assert int(times) == 3500, "each one is really done"
    assert int(grown) < 5_000_000, f"{grown} bytes in 3000 commands"


def test_no_timer_of_the_test_mode_outlives_its_object():
    """The rule of the station's own files (test_timer_owner.py); those may not name the test mode, so it is asked here."""
    from test_timer_owner import unsafe

    files = sorted((ROOT / "tools" / "trial_station").glob("*.py"))
    assert files and [(f.name, line) for f in files for line in unsafe(f.read_text(encoding="utf-8"), f.name)] == []


# --- the picture of a real window -----------------------------------------------------------------------------------
REAL_WINDOW = """
import base64, os, sys, time
import trial_driver as td
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 - the window is one

app, engine = QGuiApplication([]), QQmlApplicationEngine()
engine.loadData(b'''import QtQuick
import QtQuick.Controls
ApplicationWindow { width: 1600; height: 900; visible: true; color: "#203040"
    Rectangle { width: 90; height: 90; color: "lime"; NumberAnimation on x { to: 900; loops: -1; duration: 900 } } }''')
root = engine.rootObjects()[0]

def turn(until, seconds):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        app.processEvents()

turn(lambda: False, 0.5)
td.Driver.qml = lambda self, text: '["", false, null]' if text == td.FLIGHT_NOW else False
driver, freed = td.Driver(root), []

def picture(wait):
    td.FRAME_MS, got = wait, []
    later = driver.picture()
    list(driver._frames.values())[-1].destroyed.connect(lambda: freed.append(1))
    later.ready.connect(got.append)
    turn(lambda: got, 10)
    later.deleteLater()
    return got[0]

image = QImage.fromData(QByteArray(base64.b64decode(picture(5000)()["png"])))
late = 0
for number in range(120):
    late += picture(number % 24).__name__ == "refused"
turn(lambda: len(freed) == 121, 10)
print(image.width(), image.height(), late > 0, len(driver._frames), len(freed), flush=True)
os._exit(0)
"""


def test_a_late_frame_does_not_take_the_station_down_and_the_size_is_the_displays_own():
    """Qt draws in a thread of its own there: a frame let go while it was being drawn ended the whole program."""
    env = os.environ | {
        "QT_QPA_PLATFORM": "offscreen",
        "QSG_RENDER_LOOP": "threaded",
        "QT_SCALE_FACTOR": "1.5",
        "PYTHONPATH": os.pathsep.join([str(ROOT / "tools" / "trial_station"), str(ROOT / "src" / "app")]),
    }
    done = subprocess.run([sys.executable, "-c", REAL_WINDOW], env=env, capture_output=True, text=True, timeout=90)
    assert done.stdout.split() == ["2400", "1350", "True", "0", "121"], (done.returncode, done.stderr[-2000:])


def test_a_slow_answer_is_made_without_waiting_for_its_thread_to_start(server, monkeypatch):
    # Thread.start() waits until Windows runs the thread: the station's screen stood 1.4 s (2026-12-28).
    began = []
    monkeypatch.setattr(trial_server.gui_offload, "spawn", began.append)
    monkeypatch.setattr(threading.Thread, "start", lambda _self: pytest.fail("the screen would wait here"))
    server._make(None, trial_driver.Later(), lambda: {})
    assert len(began) == 1
