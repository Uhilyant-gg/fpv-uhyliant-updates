"""The station must not disappear in flight (owner 2026-12-11): the watchdog brings it back after a crash, a hang or
a kill in flight; a normal exit and the ground end it; the restarted station goes back to the flight screen and
reports «відновлено за N с»."""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import station_watchdog as wd
from source_text import main_qml_text

HERE = Path(__file__).resolve().parent


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class FakeProcess:
    alive_pids: set = set()
    killed: list = []

    def __init__(self, pid):
        self.pid = pid

    def alive(self):
        return self.pid in FakeProcess.alive_pids

    def kill(self, wait_s=3.0):
        FakeProcess.killed.append(self.pid)
        FakeProcess.alive_pids.discard(self.pid)

    def close(self):
        pass


@pytest.fixture
def dog(tmp_path):
    FakeProcess.alive_pids = {10}
    FakeProcess.killed = []
    started = []
    clock = Clock()

    def start(cmd, cwd):
        pid = 11 + len(started)
        started.append(cmd)
        FakeProcess.alive_pids.add(pid)
        return pid

    w = wd.Watchdog(
        tmp_path,
        10,
        ['station.exe', '--install-root', 'X'],
        clock=clock,
        wall=lambda: 1000.0,
        process=FakeProcess,
        start=start,
    )
    w.clock, w.started_cmds = clock, started
    return w


def beat(tmp_path, pid, seq, **kw):
    wd.write_json(tmp_path / wd.BEAT, {'pid': pid, 'seq': seq, 'state': 'run', **kw})


def test_a_crash_in_flight_starts_the_station_again_with_the_camera(dog, tmp_path):
    beat(tmp_path, 10, 1, flying=True, camera='cam1')
    assert dog.step() == ''
    FakeProcess.alive_pids.discard(10)
    assert dog.step() == 'restarted'
    assert dog.started_cmds == [['station.exe', '--install-root', 'X', '--watched-by', str(os.getpid())]]
    info = wd.read_json(tmp_path / wd.RESTART)
    assert info['reason'] == 'crash' and info['camera'] == 'cam1' and info['newPid'] == 11
    assert dog.proc.pid == 11, 'now it watches the new station'


def test_a_normal_exit_or_the_ground_ends_the_watchdog(dog, tmp_path):
    beat(tmp_path, 10, 1, flying=True, camera='cam1')
    dog.step()
    beat(tmp_path, 10, 2, flying=False)
    wd.write_json(tmp_path / wd.BEAT, {'pid': 10, 'seq': 3, 'state': 'exit', 'flying': False})
    assert dog.step() == 'done'
    assert dog.started_cmds == []


def test_a_crash_on_the_ground_is_not_restarted(dog, tmp_path):
    beat(tmp_path, 10, 1, flying=False)
    dog.step()
    FakeProcess.alive_pids.discard(10)
    assert dog.step() == 'done' and dog.started_cmds == []


def test_a_hang_in_flight_is_killed_and_started_again_after_5_s(dog, tmp_path):
    beat(tmp_path, 10, 1, flying=True, camera='cam1')
    dog.step()
    dog.clock.t += wd.HANG_S - 0.2
    assert dog.step() == '', 'a long stall under 5 s is not a hang'
    dog.clock.t += 0.3
    assert dog.step() == 'restarted'
    assert FakeProcess.killed == [10]
    assert wd.read_json(tmp_path / wd.RESTART)['reason'] == 'hang'


def test_a_hang_on_the_ground_is_left_alone(dog, tmp_path):
    beat(tmp_path, 10, 1, flying=False)
    dog.step()
    dog.clock.t += 60
    assert dog.step() == '' and FakeProcess.killed == []


def test_the_pc_asleep_is_not_a_hang(dog, tmp_path):
    beat(tmp_path, 10, 1, flying=True, camera='cam1')
    dog.step()
    dog.clock.t += 600
    assert dog.step(gap=599) == '', 'the watchdog itself slept: the station gets a fresh 5 s'
    dog.clock.t += 2
    assert dog.step() == ''


def test_the_restarted_station_counts_as_in_flight_until_it_is_back(dog, tmp_path):
    beat(tmp_path, 10, 1, flying=True, camera='cam1')
    dog.step()
    FakeProcess.alive_pids.discard(10)
    dog.step()
    # The new station dies while it is still starting (no beat yet, not in flight yet): started again.
    FakeProcess.alive_pids.discard(11)
    assert dog.step() == 'restarted'
    assert dog.proc.pid == 12


def test_no_endless_loop(dog, tmp_path):
    for n in range(wd.MAX_RESTARTS):
        beat(tmp_path, dog.proc.pid, 1, flying=True, camera='c')
        dog.step()
        FakeProcess.alive_pids.discard(dog.proc.pid)
        assert dog.step() == 'restarted'
    beat(tmp_path, dog.proc.pid, 1, flying=True, camera='c')
    dog.step()
    FakeProcess.alive_pids.discard(dog.proc.pid)
    assert dog.step() == 'done'


def test_the_one_time_arguments_are_not_repeated():
    argv = ['--install-root', 'R', '--startup-token', 'abc', '--smoke-test', '--watched-by', '5', '--x']
    assert wd.restart_args(argv) == ['--install-root', 'R', '--x']


# --- the station's side ------------------------------------------------------------------------------------------
class Sink:
    def __init__(self):
        self.items = []

    def write(self, kind, text, extra=None, problem=False):
        self.items.append((kind, text, extra))


def test_the_restarted_station_goes_back_and_reports_the_seconds(tmp_path, qapp=None):
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841
    from station_watch import StationWatch

    wd.write_json(tmp_path / wd.RESTART, {'reason': 'crash', 'camera': 'cam1', 'detected': 1000.0, 'newPid': 4242})
    crashes, reports = Sink(), Sink()
    now = [1003.4]
    watch = StationWatch(tmp_path, crashes, reports, watched_by=77, pid=4242, wall=lambda: now[0])
    assert not (tmp_path / wd.RESTART).exists(), 'taken once'
    asked = []
    watch.resumeFlight.connect(asked.append)
    watch.start()
    watch.beginResume()
    assert asked == ['cam1'] and watch.resume == 'pending'
    assert wd.read_json(tmp_path / wd.BEAT)['pid'] == 4242
    watch.setFlight(True, 'cam1', None)
    assert watch.resume == 'done'
    assert crashes.items[0][0] == 'flight-restart'
    kind, summary, extra = reports.items[0]
    assert (
        kind == 'station-restart'
        and 'відновлено за 3.4 с' in summary
        and extra['recoveredSeconds'] == pytest.approx(3.4)
    )
    assert wd.read_json(tmp_path / wd.BEAT)['flying'] is True
    watch.exit()
    assert wd.read_json(tmp_path / wd.BEAT)['state'] == 'exit'


def test_an_ordinary_start_starts_the_watchdog_and_resumes_nothing(tmp_path):
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841
    from station_watch import StationWatch

    wd.write_json(tmp_path / wd.RESTART, {'reason': 'crash', 'camera': 'cam1', 'newPid': 1})  # another process's
    spawned = []
    watch = StationWatch(tmp_path, pid=50, spawn=lambda cmd, cwd: spawned.append(cmd) or 99)
    watch.start(
        argv=['C:/x/FPV-Uhyliant.exe', '--install-root', 'R', '--startup-token', 't'],
        frozen=True,
        executable='C:/x/FPV-Uhyliant.exe',
    )
    cmd = spawned[0]
    assert cmd[:2] == ['C:/x/FPV-Uhyliant.exe', '--watchdog'] and cmd[cmd.index('--pid') + 1] == '50'
    assert cmd[cmd.index('--') + 1 :] == ['C:/x/FPV-Uhyliant.exe', '--install-root', 'R']
    assert watch.resume == 'none' and watch.watchdog_pid == 99
    watch._timer.stop()


def test_the_flight_screen_asks_before_closing_and_tells_the_watchdog():
    main = main_qml_text()
    closing = main[main.index('onClosing: function (close)') :][:300]
    assert 'w.watchFlying' in closing and 'close.accepted = false' in closing and 'quitConfirm.open()' in closing
    assert 'readonly property bool watchFlying: pcHoldActive || watchArmed' in main
    assert 'stationWatch.setFlight(' in main and 'w.connectDevice(id)' in main
    quit_qml = (HERE / 'QuitConfirm.qml').read_text(encoding='utf-8')
    assert 'Дрон у польоті — справді закрити?' in quit_qml and 'failsafe' in quit_qml
    start = (HERE / 'main.py').read_text(encoding='utf-8')
    shutdown = start[start.index('def shutdown():') :][:200]
    assert 'rt.station_watch.exit()' in shutdown, 'a normal end tells the watchdog first'
    assert "sys.argv[1:2] == ['--watchdog']" in start, 'the packaged program is its own watchdog'


# --- the real processes ------------------------------------------------------------------------------------------
STATION = textwrap.dedent(
    """
    import os, sys, time
    sys.path.insert(0, {here!r})
    import station_watchdog as wd
    from pathlib import Path
    data = Path(sys.argv[1])
    restarted = '--watched-by' in sys.argv
    marker = data / 'second-start.json'
    if restarted:
        info = wd.read_json(data / wd.RESTART)
        wd.write_json(marker, {{'pid': os.getpid(), 'at': time.time(), 'restart': info}})
        for i in range(4):
            wd.write_json(data / wd.BEAT, {{'pid': os.getpid(), 'seq': i, 'state': 'run', 'flying': True}})
            time.sleep(0.1)
        wd.write_json(data / wd.BEAT, {{'pid': os.getpid(), 'seq': 99, 'state': 'exit', 'flying': False}})
        sys.exit(0)
    for i in range(int(sys.argv[2])):
        wd.write_json(data / wd.BEAT, {{'pid': os.getpid(), 'seq': i, 'state': 'run', 'flying': True,
                                       'camera': 'cam1'}})
        time.sleep(0.1)
    if sys.argv[3] == 'crash':
        os._exit(3)
    time.sleep(60)  # hung: no more beats
    """
)


@pytest.mark.parametrize('how', ['crash', 'hang'])
def test_real_watchdog_brings_the_station_back(tmp_path, how):
    script = tmp_path / 'station.py'
    script.write_text(STATION.format(here=str(HERE)), encoding='utf-8')
    station = subprocess.Popen([sys.executable, str(script), str(tmp_path), '5', how])
    dog = subprocess.Popen(
        [
            sys.executable,
            str(HERE / 'station_watchdog.py'),
            '--pid',
            str(station.pid),
            '--data',
            str(tmp_path),
            '--',
            sys.executable,
            str(script),
            str(tmp_path),
            '0',
            'none',
        ]
    )
    try:
        assert dog.wait(timeout=30) == 0
    finally:
        for p in (station, dog):
            if p.poll() is None:
                p.kill()
    second = json.loads((tmp_path / 'second-start.json').read_text(encoding='utf-8'))
    info = second['restart']
    assert info['reason'] == how and info['camera'] == 'cam1'
    took = second['at'] - info['detected']
    print(f'{how}: new station running {took:.2f} s after the failure was seen')
    assert took < 2.0
    assert station.poll() is not None, 'the hung station was ended'
