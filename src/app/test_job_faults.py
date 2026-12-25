"""One unexpected error never stops a background job for good, and the reason is kept (audit 2.1.48, S4-S6)."""

import pytest

import flight_recorder
import gui_offload
import job_faults
import test_wireguard_hub as twh
from account import AccountRuntime
from group_runtime import GroupRuntime
from test_group_runtime import CODE


@pytest.fixture(autouse=True)
def faults(tmp_path, monkeypatch):
    monkeypatch.setattr(job_faults, 'LOG', tmp_path / 'Дані' / 'job-faults.log')
    job_faults._last.clear()
    job_faults.recent.clear()
    return job_faults


def test_a_fault_goes_to_the_black_box_and_to_a_small_file_once(tmp_path, faults):
    recorder = flight_recorder.start(tmp_path / 'flight')
    try:
        assert faults.note('group-sync', AttributeError("'list' object has no attribute 'get'"))
        assert not faults.note('group-sync', AttributeError("'list' object has no attribute 'get'")), 'not every 5 s'
        assert faults.note('group-sync', TypeError('another one'))
    finally:
        flight_recorder.stop()
    _, _, events = flight_recorder.load(recorder.path)
    assert [e['text'] for e in events if e['ev'] == 'job-fault'] == [
        "group-sync: AttributeError: 'list' object has no attribute 'get'",
        'group-sync: TypeError: another one',
    ]
    text = faults.LOG.read_text(encoding='utf-8')
    assert text.count('AttributeError: ') >= 1 and 'group-sync' in text


def test_a_log_that_cannot_be_written_is_no_fault_itself(tmp_path, faults, monkeypatch):
    monkeypatch.setattr(job_faults, 'LOG', tmp_path / 'folder-in-the-way' / 'x.log')
    (tmp_path / 'folder-in-the-way').write_text('a file, not a folder')
    assert faults.note('any', RuntimeError('x'))


def test_the_worker_runs_the_next_job_and_keeps_the_reason(faults):
    import threading

    done = threading.Event()
    worker = gui_offload.Worker('test-worker')
    worker.submit(lambda: 1 / 0)
    worker.submit(done.set)
    assert done.wait(5)
    assert faults.recent[0]['job'] == 'test-worker' and 'ZeroDivisionError' in faults.recent[0]['error']


def member(tmp_path):
    account = AccountRuntime(tmp_path / 'accounts.json')
    account.createAccount('member', 'Орел', 'o@x.com', '', CODE)
    account.update_server(status='approved', name='Захід', network='wireguard')
    return account, GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)


@pytest.mark.parametrize('body', [[], 'text', None, 5])
def test_group_sync_runs_again_after_an_answer_nobody_expected(tmp_path, monkeypatch, faults, body):
    """S4: a 200 answer whose body is not an object raised AttributeError, the result was never sent and the sync
    stayed «busy» until the station was restarted; after 45 s the flight lock ran out."""
    import group_runtime

    from group_sync import RemovedCameras

    account, group = member(tmp_path)
    monkeypatch.setattr(group_runtime, 'http_json', lambda *a, **k: (200, body))
    group._sync = type(
        'Sync',
        (),
        {
            'changes': lambda self: [{'id': 'c1'}],
            'apply': lambda self, c, me='': None,
            'sent': lambda self, r: None,
            'drop': lambda self, *a, **k: None,
            'removed': RemovedCameras(),
        },
    )()
    for _ in range(3):
        group.syncNow()
        assert group._sync_busy is False, 'the next sync can run'
    assert [f['job'] for f in faults.recent] == ['group-sync']


def test_the_group_pc_sync_runs_again_after_an_unexpected_error(tmp_path, monkeypatch, faults):
    from test_group_runtime import wg_runtime

    account = AccountRuntime(tmp_path / 'accounts.json')
    group, hub = wg_runtime(tmp_path, monkeypatch, account)
    group.start()
    assert account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Група Схід') == ''
    group.setUp(account.lastCreatedId, 'sokil-pass')
    assert group.status == 'ready'

    def broken(*a, **k):
        raise AttributeError('unexpected')

    monkeypatch.setattr(group, '_owner_sync_steps', broken)
    result = group._owner_sync([], '', '')
    assert result['cameras'] is None and result['sent'] == []
    assert [f['job'] for f in faults.recent] == ['group-sync']


def test_a_join_that_dies_does_not_stay_on_joining(tmp_path, faults):
    account = AccountRuntime(tmp_path / 'accounts.json')
    account.createAccount('member', 'Орел', 'o@x.com', '', CODE)
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group.wireguard_hub = twh.hub(tmp_path, twh.FakeBackend())

    class Join:
        def __init__(self, *a, **k):
            pass

        def run(self, *a, **k):
            raise TypeError('unexpected')

    import group_runtime

    original = group_runtime.WireGuardJoin
    group_runtime.WireGuardJoin = Join
    try:
        group._join = None
        group._start_join(account.activeId, account.server_info(), 'orel-pass-1')
    finally:
        group_runtime.WireGuardJoin = original
    assert group._join is None, 'a new try is possible'
    assert group.status == 'failed' and 'Спробуйте ще раз' in group.message
    assert [f['job'] for f in faults.recent] == ['group-join']


def test_wireguard_set_up_does_not_stay_on_installing(tmp_path, faults):
    """S5: any error but the download's left «installing» on the screen until a restart."""

    class Backend(twh.FakeBackend):
        def setup(self, target):
            raise PermissionError(5, 'Access is denied')

    runtime = twh.hub(tmp_path, Backend(installed=False), download=lambda u, t: t.write_bytes(b'x'), verify=lambda p: 1)
    runtime.install()
    assert runtime.state == 'failed' and runtime.message
    assert runtime._busy is False
    assert [f['job'] for f in faults.recent] == ['wireguard-setup']


def test_the_mavlink_reader_starts_again_by_itself(faults, monkeypatch):
    """S6: after a reader error nothing started another: an ArduPilot drone had no data until a restart."""
    import mavlink_runtime
    from mavlink_runtime import MavlinkRuntime

    made = []

    class Worker:
        def __init__(self, *a):
            made.append(self)
            self.telemetry = self.failed = self.finished = self

        def connect(self, slot):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def deleteLater(self):
            pass

    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841 - timers need an application
    monkeypatch.setattr(mavlink_runtime, 'MavlinkWorker', Worker)
    runtime = MavlinkRuntime(auto_start=False)
    runtime._enabled = True
    runtime.start()
    assert len(made) == 1
    runtime._on_error(runtime._generation, 'port error')
    runtime._on_finished(runtime._generation, made[0])
    assert runtime._restart_timer.isActive() and runtime._restart_timer.interval() == mavlink_runtime.RESTART_FIRST_MS
    runtime._restart_after_fault()
    assert len(made) == 2, 'a new reader'
    runtime._on_finished(runtime._generation, made[1])
    assert runtime._restart_timer.interval() == 2 * mavlink_runtime.RESTART_FIRST_MS, 'a little later each time'
    runtime._on_telemetry(runtime._generation, {'connected': True})
    assert runtime._restart_delay_ms == mavlink_runtime.RESTART_FIRST_MS
    assert {f['job'] for f in faults.recent} == {'mavlink-reader'}
    assert 'port error' in faults.recent[0]['error']
    # stopped by the pilot (or a new address): no start behind his back
    runtime._restart_after_fault()
    runtime.stop()
    assert not runtime._restart_timer.isActive()
    count = len(made)
    runtime._enabled = False
    runtime._restart_after_fault()
    assert len(made) == count


def test_no_internet_at_the_start_is_looked_at_again_soon():
    """S9: «no internet» for the station address stayed on the screen 10-30 min after the internet was back."""
    import station_reach

    class Reach:
        _due = station_reach.StationReach._due
        _dirty = False
        _maps = {}
        _assessed_ports = frozenset()

        def __init__(self, state, at):
            self._net, self.now = {'state': state, 'at': at}, 1000.0

        def _clock(self):
            return self.now

        def _ports(self):
            return ()

    assert not Reach('no-internet', 1000.0 - station_reach.NO_INTERNET_RETRY_S + 1)._due()
    assert Reach('no-internet', 1000.0 - station_reach.NO_INTERNET_RETRY_S)._due()
    assert not Reach('ok', 1000.0 - station_reach.NO_INTERNET_RETRY_S - 60)._due(), 'a good state keeps its 10-30 min'


def test_a_damaged_known_hosts_file_does_not_block_every_camera(tmp_path):
    """S11: the keys file cut or zero-filled by a power loss: every SSH login failed and the camera was blamed."""
    import paramiko

    import camera_setup

    path = tmp_path / 'Користувач' / 'known_hosts'
    path.parent.mkdir()
    path.write_bytes(b'\xff\xfe\x00\x00' * 200)
    client = paramiko.SSHClient()
    camera_setup.load_known_hosts(client, path)  # never raises
    assert not path.exists() or path.read_bytes() != b'', 'left readable or set aside'
    client.save_host_keys(str(path))
    assert camera_setup.load_known_hosts(paramiko.SSHClient(), path)


def test_the_minute_publish_is_not_put_off_by_the_every_second_look():
    """S8: setInterval starts a running QTimer over; the look for a lost camera called it every second."""
    from pathlib import Path

    text = Path(__file__).with_name('wireguard_hub.py').read_text(encoding='utf-8')
    at = text.index('    def _meet_done(self, moved):')
    body = text[at : text.index('    def netLook(self):', at)]
    assert 'if self._meet_timer.interval() != every:\n' in body
    assert body.count('self._meet_timer.setInterval(every)') == 1


# --- audit 2.1.48, L18: a job that never ends ------------------------------------------------------------------------
def test_a_job_that_hangs_is_said_and_the_queue_goes_on(faults):
    import threading

    release, done, told, ended = threading.Event(), threading.Event(), threading.Event(), threading.Event()
    worker = gui_offload.Worker('hangs', limit_s=0.2)

    def stuck():
        release.wait(30)
        ended.set()

    worker.submit(stuck, gave_up=told.set)
    worker.submit(done.set)
    try:
        assert done.wait(10), 'the next job runs although the one before never ended'
        assert told.wait(5), 'its owner is told, so that no «busy» flag stays'
        assert any(r['job'] == 'hangs' and 'stuck' in r['error'] for r in faults.recent), faults.recent
    finally:
        release.set()
    assert ended.wait(5)
    order, last = [], threading.Event()
    for n in range(20):
        worker.submit(lambda n=n: order.append(n))
    worker.submit(last.set)
    assert last.wait(5) and order == list(range(20)), 'the thread that came back takes no more jobs'


def test_a_long_but_living_queue_is_left_alone(faults):
    import threading
    import time

    threads, last = set(), threading.Event()
    worker = gui_offload.Worker('busy', limit_s=1.0)
    for _ in range(30):
        worker.submit(lambda: (time.sleep(0.05), threads.add(threading.get_ident())))
    worker.submit(last.set)
    assert last.wait(20) and len(threads) == 1 and faults.recent == []


def test_group_sync_runs_again_after_a_job_that_hung(tmp_path, monkeypatch, faults):
    import threading

    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])
    _account, group = member(tmp_path)
    group._run_async = True
    group._sync_worker = gui_offload.Worker('group-sync', limit_s=0.2)
    release = threading.Event()
    group._sync_busy = True
    try:
        group._sync_run(lambda: release.wait(30))
        import time

        deadline = time.monotonic() + 10
        while group._sync_busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert not group._sync_busy
    finally:
        release.set()
