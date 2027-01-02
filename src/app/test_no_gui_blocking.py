"""Code audit 2.1.26, batch 3 (C1–C7): nothing the pilot presses waits on the network, a disk or a SYSTEM task on the
screen's thread; the station's quit runs every step and is bounded."""

import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication

import test_wireguard_hub as twh
from account import AccountRuntime
from group_runtime import GroupRuntime
from test_group_runtime import CODE


def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def gone():
    """Qt objects a test made, deleted on the main thread at its end (their timers never fire in a later test)."""
    import shiboken6

    made = []
    yield made
    app().processEvents()
    for obj in made:
        stop = getattr(obj, "shutdown", None)
        if callable(stop):
            stop()
        if shiboken6.isValid(obj):
            shiboken6.delete(obj)


_nap = time.sleep  # the test's own waiting, taken before gui_thread_guard watches time.sleep


def wait_until(condition, seconds=5.0):
    """Runs the Qt events (the workers' queued answers) until ``condition()`` or the time is up."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app().processEvents()
        if condition():
            return True
        _nap(0.01)
    return condition()


class SlowBackend(twh.FakeBackend):
    """The hub's SYSTEM task: schtasks and its answer take seconds (here 0.3 s), noted as a blocking call."""

    def __init__(self, guard):
        super().__init__()
        self.guard = guard
        self.threads = []

    def apply(self, text):
        self.guard.blocking("wireguard apply")
        self.threads.append(threading.current_thread().name)
        time.sleep(0.3)
        return super().apply(text)


def owner_group(tmp_path, monkeypatch, guard):
    import group_server

    backend = SlowBackend(guard)
    hub = twh.hub(tmp_path, backend)
    monkeypatch.setattr(group_server, "WIREGUARD_HUB", hub)
    account = AccountRuntime(tmp_path / "accounts.json")
    group = GroupRuntime(account, tmp_path / "group-server.json", serve=False, run_async=False)
    group.wireguard_hub = hub
    group.start()
    account.createAccount("owner", "Сокіл", "s@x.com", "", "Група Схід")
    group.setUp(account.lastCreatedId, "sokil-pass")
    assert group.status == "ready"
    group._run_async = True  # from here on as in the station: workers
    return account, group, backend


def test_deleting_the_own_group_never_waits_on_the_screen_thread(tmp_path, monkeypatch, gui_thread_guard, gone):
    app()
    account, group, backend = owner_group(tmp_path, monkeypatch, gui_thread_guard)
    gone += [group, group.wireguard_hub, account]
    restarts = []
    account.restartRequested.connect(lambda: restarts.append(1))
    applied = len(backend.requests)
    backend.threads.clear()  # the group's setting up above ran without workers
    with gui_thread_guard():
        started = time.monotonic()
        assert group.leaveServer()
        assert time.monotonic() - started < 0.2, "the slot returns at once"
        assert group.leaving and restarts == [], "the station restarts only after the hub's work"
        assert not group.leaveServer(), "pressed twice: one leave"
        assert wait_until(lambda: restarts == [1])
    assert not group.leaving
    assert "wgSecret" not in group._state.keys
    assert len(backend.requests) == applied + 1, "the hub is told once (the lobby off), not once per station"
    assert backend.threads and "MainThread" not in backend.threads


def test_a_member_leaves_the_hub_tunnel_in_a_worker(tmp_path, gui_thread_guard, gone):
    app()
    path = tmp_path / "accounts.json"
    account = AccountRuntime(path)
    account.createLocal("Сокіл", "s@x.com", "")
    account.createAccount("member", "Сокіл", "s@x.com", "", CODE)
    member_id = account.lastCreatedId
    account.update_server_for(member_id, status="approved")
    assert account.switchTo(member_id)
    account = AccountRuntime(path)
    group = GroupRuntime(account, tmp_path / "g.json", serve=False, run_async=True)
    gone += [group, account]
    left = []

    class Hub:
        def leave_group_tunnel(self):
            gui_thread_guard.blocking("leave_group_tunnel")
            time.sleep(0.2)
            left.append(threading.current_thread().name)

    group.wireguard_hub = Hub()
    restarts = []
    account.restartRequested.connect(lambda: restarts.append(1))
    with gui_thread_guard():
        assert group.leaveServer()
        assert wait_until(lambda: restarts == [1])
    assert left and left[0] != "MainThread"
    assert AccountRuntime(path).activeId == "main"


def test_the_group_password_changes_in_a_worker(tmp_path, monkeypatch, gui_thread_guard, gone):
    app()
    account, group, _backend = owner_group(tmp_path, monkeypatch, gui_thread_guard)
    gone += [group, group.wireguard_hub, account]
    monkeypatch.setattr(group, "_in_group", lambda: True)
    done = []
    real = group._state.change_password
    monkeypatch.setattr(
        group._state, "change_password", lambda *a: done.append(threading.current_thread().name) or real(*a)
    )
    with gui_thread_guard():
        group._key_changed("sokil-pass", "sokil-pass-2")  # hashes the password (pbkdf2): never on the screen
        assert wait_until(lambda: done)
    assert done[0] != "MainThread"


def test_dvr_free_space_is_read_off_the_screen_thread(tmp_path, monkeypatch, gui_thread_guard, gone):
    import dvr
    from PySide6.QtCore import QSettings

    from dvr_runtime import DvrRuntime

    app()
    runtime = DvrRuntime(
        settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), default_folder=str(tmp_path / "rec")
    )
    gone.append(runtime)
    with gui_thread_guard():
        first = runtime.freeSpaceText
        assert first == "", "not known yet: the bindings never wait for the disk"
        assert wait_until(lambda: runtime.freeSpaceText != "")
        for _ in range(30):
            runtime.lowSpace, runtime.freeSpaceText  # noqa: B018 - the bindings, read every second before
    monkeypatch.setattr(dvr, "free_bytes", lambda folder: 3 * 1024**3)
    runtime._look_free()
    assert wait_until(lambda: runtime.lowSpace)


def test_recordings_list_skips_a_file_deleted_meanwhile(tmp_path, monkeypatch):
    from pathlib import Path

    from PySide6.QtCore import QSettings

    from dvr_runtime import DvrRuntime

    folder = tmp_path / "rec"
    folder.mkdir()
    (folder / "a.mp4").write_bytes(b"x")
    (folder / "b.mp4").write_bytes(b"y")
    runtime = DvrRuntime(
        settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat),
        default_folder=str(folder),
        disk=lambda job: job(),
    )
    real_stat = Path.stat

    def stat(self, *a, **kw):
        if self.name == "b.mp4" and kw.get("follow_symlinks", True) and not a:
            raise FileNotFoundError(self)
        return real_stat(self, *a, **kw)

    monkeypatch.setattr(Path, "is_file", lambda self: True)
    monkeypatch.setattr(Path, "stat", stat)
    runtime.refreshRecordings()
    assert [r["name"] for r in runtime.recordings] == ["a.mp4"]


def test_the_recordings_folder_is_read_off_the_screens_thread(tmp_path, monkeypatch):
    from pathlib import Path

    from PySide6.QtCore import QSettings

    from dvr_runtime import DvrRuntime

    app()
    folder = tmp_path / "rec"
    folder.mkdir()
    (folder / "a.mp4").write_bytes(b"x")
    runtime = DvrRuntime(settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), default_folder=str(folder))
    release, seen = threading.Event(), []
    real = Path.iterdir

    def slow(self):
        if self == folder:
            seen.append(threading.current_thread() is threading.main_thread())
            release.wait(5)  # a sleeping disk
        return real(self)

    monkeypatch.setattr(Path, "iterdir", slow)
    started = time.monotonic()
    runtime.refreshRecordings()
    assert time.monotonic() - started < 1 and runtime.recordings == []
    release.set()
    assert wait_until(lambda: [r["name"] for r in runtime.recordings] == ["a.mp4"])
    assert seen == [False]


def test_mavlink_stop_never_waits_and_keeps_the_running_thread(monkeypatch):
    import mavlink_runtime

    app()
    runtime = mavlink_runtime.MavlinkRuntime(auto_start=False)
    release = threading.Event()

    class Worker:
        def __init__(self):
            self.stopped = False
            self.waited = []

        def stop(self):
            self.stopped = True

        def wait(self, ms):
            self.waited.append(ms)
            release.wait(ms / 1000)

        def deleteLater(self):
            pass

    worker = Worker()
    runtime._worker = worker
    started = time.monotonic()
    runtime.stop()
    assert time.monotonic() - started < 0.1 and worker.stopped and worker.waited == []
    assert worker in runtime._stopping, "a thread still running is never freed under itself"
    runtime._on_finished(runtime._generation, worker)
    assert worker not in runtime._stopping


def test_the_station_quit_runs_every_step_even_after_a_failure():
    import main

    done = []

    class Step:
        def __init__(self, name, fail=False):
            self.name, self.fail = name, fail

        def __getattr__(self, method):
            def call(*a):
                done.append(self.name)
                if self.fail:
                    raise RuntimeError(self.name)

            return call

    names = (
        "pc_power dvr_runtime timeline station_reach wireguard_hub zone_runtime camera_agent group credentials camera_audio camera_thermal link_panel "
        "broadcast connections camera_features black_box map_tiles fc_link inspector video links pairing m msp_serial "
        "crsf_serial controller controller_actions radio_setup u d"
    ).split()
    rt = type("Rt", (), {n: Step(n, fail=n in ("pc_power", "camera_agent")) for n in names})()
    failed = []
    main.make_shutdown(rt, log=lambda name, error: failed.append(name))()
    assert done[:4] == ["camera_agent", "black_box", "fc_link", "d"], "the sticks stop before anything that may wait"
    assert done[5:10] == [
        "dvr_runtime",
        "camera_thermal",  # the USB camera's own file closes with the recording
        "timeline",
        "station_reach",
        "wireguard_hub",
    ], "the recording and the ports first"
    assert set(names) <= set(done), "every step runs"
    assert failed == ["controls", "pc power", "camera agent"]


def test_camera_agent_stop_at_quit_waits_a_bounded_time(tmp_path, monkeypatch):
    import camera_agent as ca
    from test_camera_agent import make

    agent, shell, *_ = make(tmp_path)
    agent.setEnabled(True)

    def slow(command):
        time.sleep(1.5)  # a camera gone: the SSH login waits for its timeout
        shell.ran.append(command)

    shell.run = slow
    monkeypatch.setattr(ca, "CLOSE_STOP_S", 0.2)
    agent._run_async = True
    started = time.monotonic()
    agent.close()
    assert time.monotonic() - started < 1.0


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_netsh_runs_without_a_console_window_and_reads_its_code_page(platform, monkeypatch):
    import subprocess

    import firewall_rule

    monkeypatch.setattr(firewall_rule.sys, "platform", platform)
    seen = {}

    def run(argv, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(argv, 0, stdout="Program: C:\\X.EXE\n")

    assert firewall_rule.rule_state("c:\\x.exe", run) is True
    assert seen["errors"] == "replace"
    if platform == "win32":
        assert seen["encoding"] == "oem" and seen["creationflags"] == 0x08000000  # CREATE_NO_WINDOW
    else:
        assert seen["text"] is True


def test_fc_bytes_over_ssh_never_wait_for_a_stuck_channel(tmp_path, gone):
    import fc_link as fl
    from test_fc_link import Connections, Devices

    app()
    rt = fl.FcLinkRuntime(Devices(), Connections(), lambda h: None, tmp_path / "fc.json")
    gone.append(rt)
    release = threading.Event()

    class Stuck:
        sent = []

        def sendall(self, data):
            release.wait(5)  # the SSH window full / a rekey: paramiko waits without a limit
            self.sent.append(bytes(data))

    rt._channel = Stuck()
    started = time.monotonic()
    results = [rt.write(b"x") for _ in range(fl.WRITES_MAX + 5)]
    assert time.monotonic() - started < 0.2, "the screen's thread never waits"
    assert results.count(False) >= 5, "a stuck channel's queue is bounded"
    release.set()
    assert wait_until(lambda: len(Stuck.sent) >= fl.WRITES_MAX - 1)


def test_station_report_diagnostics_never_run_route_print_on_the_screen_thread(tmp_path, monkeypatch, gui_thread_guard):
    import diagnostics_runtime
    from test_diagnostics_runtime import Tests
    from diagnostic_events import DiagnosticEvents
    from station_reports import StationReports

    def routes():
        gui_thread_guard.blocking("route print")
        return [{"destination": "0.0.0.0"}]

    monkeypatch.setattr(diagnostics_runtime, "system_routes", routes)
    monkeypatch.setattr(diagnostics_runtime, "interfaces", lambda: [])
    d, links, t, u = Tests().base()
    diag = diagnostics_runtime.DiagnosticsRuntime("2.1.26", d, links, t, u, DiagnosticEvents(), tmp_path)
    reports = StationReports(tmp_path / "reports", tmp_path / "crash", diagnostics=diag)
    with gui_thread_guard():
        assert reports.write("camera-lost", "Камера зникла")  # a camera lost mid-flight
        assert wait_until(lambda: diag._system["at"] is not None)
        diag.build()
    assert diag._system["routes"] == [{"destination": "0.0.0.0"}]


def test_the_pcs_ipv6_is_read_in_a_worker_and_the_screen_only_sees_the_answer(tmp_path, gui_thread_guard, gone):
    """Stall report 2.1.39: ``_watch_pc_ipv6`` stood the screen 2.4 s on the first start (the socket read)."""
    import connection_profiles as cp
    from connections_runtime import ConnectionsRuntime
    from test_connections import FakeDevices, Prober

    app()
    reads = []

    def read():
        gui_thread_guard.blocking("pc ipv6 read")
        reads.append(threading.current_thread().name)
        time.sleep(0.2)
        return "2001:db8:a::5"

    rt = ConnectionsRuntime(
        FakeDevices(), cp.ConnectionStore(tmp_path / "c.json"), prober=Prober(), run_async=True, pc_ipv6=read
    )
    gone.append(rt)
    with gui_thread_guard():
        started = time.monotonic()
        rt.refresh()
        assert time.monotonic() - started < 0.15, "refresh returns at once"
        assert wait_until(lambda: rt._pc_v6[0] == "2001:db8:a::5")
    assert reads and "MainThread" not in reads
