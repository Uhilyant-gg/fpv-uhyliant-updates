import account as account_module
import pytest
import invite_code
import test_wireguard_hub as twh
from account import AccountRuntime
from group_runtime import GroupRuntime
from group_sync import RemovedCameras

CODE = invite_code.make_wireguard('ab' * 10, twh.HUB, ['203.0.113.5:51847'])


@pytest.fixture(autouse=True)
def _runtimes_end_with_their_test(monkeypatch):
    """A runtime left alive kept its timers: they did their HTTP in the middle of a later test (test_no_gui_blocking,
    which looks for exactly that, failed when it ran after this file)."""
    import shiboken6
    import wireguard_hub

    made = []

    def remember(kind):
        init = kind.__init__

        def remembered(self, *args, **kw):
            made.append(self)
            init(self, *args, **kw)

        monkeypatch.setattr(kind, '__init__', remembered)

    remember(GroupRuntime)
    remember(wireguard_hub.WireGuardHub)
    yield
    for runtime in made:
        if shiboken6.isValid(runtime):
            shiboken6.delete(runtime)  # its timers and the answers still queued for it go with it


def wg_runtime(tmp_path, monkeypatch, account, state_path='group-server.json', **kw):
    """A runtime whose station is a WireGuard hub (groups are WireGuard only since 2026-12-08)."""
    import group_server

    backend = twh.FakeBackend()
    hub = twh.hub(tmp_path, backend)
    hub.checkReach()
    monkeypatch.setattr(group_server, 'WIREGUARD_HUB', hub)
    group = GroupRuntime(account, tmp_path / state_path if state_path else None, serve=False, run_async=False, **kw)
    group.wireguard_hub = hub
    group._listening_from = -1e9  # the station has been on for long: who flies is known
    return group, hub


def member_code(n=1):
    return invite_code.make_wireguard(f'{n:02x}' * 10, twh.HUB, ['203.0.113.5:51847'])


def test_owner_account_creates_its_server_and_shows_requests(tmp_path, monkeypatch):
    from group_server import LOBBY

    account = AccountRuntime(tmp_path / 'accounts.json')
    group, hub = wg_runtime(tmp_path, monkeypatch, account)
    group.start()
    assert group.role == '' and group.inviteCode == ''
    assert account.createAccount('owner', 'Сокіл', '', '', 'Група') != '', 'a server needs a recovery e-mail'
    assert account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Група Схід') == ''
    assert group.role == 'owner' and group.status == 'failed', 'the server needs the password typed in the wizard'
    group.setUp(account.lastCreatedId, 'short')
    assert group.status == 'failed'
    group.setUp(account.lastCreatedId, 'sokil-pass')
    assert group.status == 'ready' and group.serverName == 'Група Схід'
    assert invite_code.is_wireguard(group.inviteCode) and group.networkKind == 'wireguard'
    secret = group._state.keys['wgSecret']
    code, body = group._state.request(
        LOBBY,
        {'secret': secret, 'wgKey': twh.key(7), 'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1'},
    )
    assert code == 200
    group._tick()
    assert [r['callsign'] for r in group.requests] == ['Орел']
    group.approve(body['requestId'])
    assert group.requests == [] and [m['callsign'] for m in group.members] == ['Сокіл', 'Орел']
    old = group.inviteCode
    group.newInviteCode()
    assert group.inviteCode != old
    assert group.leaveServer()
    assert 'wgSecret' not in group._state.keys


def test_member_account_keeps_the_code_and_a_bad_code_is_refused(tmp_path):
    account = AccountRuntime(tmp_path / 'accounts.json')
    assert (
        account.createAccount('member', 'Орел', 'o@x.com', '', 'ABCDE')
        == 'Код запрошення неправильний. Перевірте його.'
    )
    assert account.createAccount('member', 'Орел', 'o@x.com', '', CODE) == ''
    assert account.mode == 'member' and account.server_info() == {
        'code': CODE,
        'status': 'pending',
        'network': 'wireguard',
    }
    account.update_server(status='approved', name='Група Схід')
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group.start()
    assert group.status == 'approved' and group.serverName == 'Група Схід' and group.inviteCode == ''


def test_servers_list_knows_which_server_is_there(tmp_path):
    path = tmp_path / 'accounts.json'
    account = AccountRuntime(path)
    account.createLocal('Сокіл', 's@x.com', '')
    account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Схід')
    owner_id = account.lastCreatedId
    account.createAccount('member', 'Сокіл', 's@x.com', '', CODE)
    member_id = account.lastCreatedId
    account.update_server_for(member_id, status='approved')
    assert account.switchTo(member_id) or account.activeId == member_id
    account = AccountRuntime(path)
    asked = []
    group = GroupRuntime(
        account,
        tmp_path / 'g.json',
        serve=False,
        run_async=False,
        probe=lambda address, port: asked.append((address, port)) or True,
    )
    group.probeServers()
    states = group.serverStates
    assert 'main' not in states, 'the local account has no server'
    assert states[owner_id] == 'stopped', 'the own server does not run while the station is on another account'
    assert states[member_id] == 'online'
    assert asked == [('10.47.0.1', 47600)], 'the group server is the hub'


def test_leaving_a_server_and_never_in_flight(tmp_path):
    path = tmp_path / 'accounts.json'
    account = AccountRuntime(path)
    account.createLocal('Сокіл', 's@x.com', '')
    account.createAccount('member', 'Сокіл', 's@x.com', '', CODE)
    member_id = account.lastCreatedId
    account.update_server_for(member_id, status='approved')
    (tmp_path / 'accounts' / member_id).mkdir(parents=True)
    (tmp_path / 'accounts' / member_id / 'devices.sqlite3').write_text('x')
    assert account.switchTo(member_id)
    account = AccountRuntime(path)
    assert account.activeId == member_id
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    left = []
    group.wireguard_hub = type('Hub', (), {'leave_group_tunnel': lambda self: left.append(1)})()
    restarts = []
    account.restartRequested.connect(lambda: restarts.append(1))
    account.setInFlight(True)
    assert not account.switchTo('main') and not group.leaveServer(), 'nothing changes in flight'
    assert left == []
    account.setInFlight(False)
    assert group.leaveServer() and restarts == [1]
    assert left == [1], 'the station leaves the hub\'s tunnel'
    after = AccountRuntime(path)
    assert after.activeId == 'main' and [s['id'] for s in after.servers] == ['main'], 'the account stays'
    assert not (tmp_path / 'accounts' / member_id).exists(), 'its data is put aside, not left in use'
    assert any((tmp_path / 'removed').iterdir())


def test_leaving_the_first_server_never_reuses_its_data(tmp_path):
    path = tmp_path / 'accounts.json'
    account = AccountRuntime(path)
    account.createLocal('Сокіл', '', '')
    assert account.leaveCurrent()
    account = AccountRuntime(path)
    assert account.servers == [] and account.callsign == 'Сокіл', 'the account stays without servers'
    assert account.createServer('local', '') == ''
    assert account.lastCreatedId != 'main', 'a new server gets its own folder'


def test_leaving_all_servers(tmp_path):
    path = tmp_path / 'accounts.json'
    account = AccountRuntime(path)
    account.createLocal('Сокіл', 's@x.com', '')
    account.createAccount('member', 'Сокіл', 's@x.com', '', CODE)
    member = account.lastCreatedId
    account.update_server_for(member, status='approved')
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    left = []
    group.wireguard_hub = type('Hub', (), {'leave_group_tunnel': lambda self: left.append(1)})()
    assert group.leaveAllServers()
    assert left == [1]
    after = AccountRuntime(path)
    assert after.servers == [] and after.callsign == 'Сокіл'


def test_a_joined_server_tells_its_owner_on_sync(tmp_path):
    account = AccountRuntime(tmp_path / 'accounts.json')
    account.createAccount('member', 'Орел', 'o@x.com', '', CODE)
    account.update_server(status='approved', name='Захід')
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group._sync_busy = True
    group._on_synced({'server': {'name': 'Захід', 'owner': 'Беркут'}})
    assert account.server_info()['owner'] == 'Беркут'
    assert next(s for s in account.servers if s['active'])['owner'] == 'Беркут'


def test_a_local_server_becomes_the_group_server_in_place(tmp_path, monkeypatch):
    import json

    class Devices:
        changed = None
        items = [{'id': 'c1'}, {'id': 'c2', 'archived': 5}]

    (tmp_path / 'presets.json').write_text(json.dumps({'presets': [{'id': 'p1'}, {'id': 'p2'}]}), encoding='utf-8')
    account = AccountRuntime(tmp_path / 'accounts.json', Devices())
    group, hub = wg_runtime(tmp_path, monkeypatch, account)
    group.start()
    assert account.createLocal('Сокіл', '', '') == ''
    info = account.localSummary
    assert (info['cameras'], info['archived'], info['dronePresets']) == (1, 1, 2)
    assert info['folder'] == str(tmp_path)
    assert 'пошту' in group.makeGroup('Схід') and account.mode == 'local'
    account.save('Сокіл', 's@x.com', '')
    assert 'пароль' in group.makeGroup('Схід')
    assert account.setPassword('', 'sokil-pass') == ''
    account.save('Сокіл', 'new@x.com', '')
    assert 'пароль' in group.makeGroup('Схід'), 'a key made for the old e-mail is not used'
    assert account.setPassword('sokil-pass', 'sokil-pass') == ''
    assert account.server_key() == account_module.server_key('sokil-pass', 'new@x.com')
    account.setInFlight(True)
    assert group.makeGroup('Схід') != '' and account.mode == 'local', 'never in flight'
    account.setInFlight(False)
    assert group.makeGroup('  Схід ') == ''
    assert account.activeId == 'main', 'the same data folder: cameras and presets stay'
    assert account.mode == 'owner' and group.status == 'ready' and group.serverName == 'Схід'
    assert group.networkKind == 'wireguard' and invite_code.parse_wireguard(group.inviteCode)['hubKey'] == twh.HUB
    assert group._main_network() == 'wg-' + group._state.node_id, 'the group has an id for its passwords and marks'
    assert group.wireguardState == 'ok' and group.wireguardText.startswith('працює')
    hub._reach = {'state': 'cgnat', 'ok': False, 'message': 'недосяжний'}
    assert group.wireguardState == 'bad' and 'недосяжний' in group.wireguardText
    assert group.makeGroup('Ще') != '', 'only a local server'


def test_an_own_group_code_is_refused_and_another_server_is_deleted_without_moving_to_it(tmp_path, monkeypatch):
    """Owner, 2026-12-05/06: the own group never joined again with its own code; «✕» beside a server the station is
    not on deletes it without a restart."""
    import app_paths

    monkeypatch.setattr(app_paths, 'BASE', tmp_path)
    path = tmp_path / 'accounts.json'
    account = AccountRuntime(path)
    group, hub = wg_runtime(tmp_path, monkeypatch, account)
    group.start()
    account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Протидія')
    owner_id = account.lastCreatedId
    group.setUp(owner_id, 'sokil-pass')
    assert group.status == 'ready'
    assert account.setPassword('', 'sokil-pass') == ''
    account.this_hub_key = lambda: twh.HUB
    assert 'сервер цієї групи' in account.createServer('member', group.inviteCode)
    other = member_code(3)
    account.this_hub_key = lambda: ''
    assert account.createServer('member', other) == ''
    member_id = account.lastCreatedId
    account.update_server_for(member_id, status='approved', name='Схід')
    assert account.switchTo(owner_id) or account.activeId == owner_id
    account = AccountRuntime(path)
    group = GroupRuntime(account, None, serve=False, run_async=False)
    restarts = []
    account.restartRequested.connect(lambda: restarts.append(1))
    assert not group.removeServer(owner_id), 'the server the station is on: only through its settings'
    assert group.removeServer(member_id)
    assert [s['id'] for s in account.servers] == [owner_id] and restarts == []


def test_a_wireguard_group_member_talks_to_the_hub(tmp_path):
    import test_wireguard_hub as twh

    account = AccountRuntime(tmp_path / 'accounts.json')
    code = invite_code.make_wireguard('ab' * 10, twh.HUB, ['203.0.113.5:51847', '192.168.1.10:51847'])
    assert account.createAccount('member', 'Орел', 'o@x.com', '', code.lower()) == ''
    assert account.server_info() == {'code': code, 'status': 'pending', 'network': 'wireguard'}
    account.this_hub_key = lambda: twh.HUB
    assert 'сервер цієї групи' in account.createServer('member', code)
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    assert group.networkKind == 'wireguard'
    wg = {
        'address': '10.47.0.2',
        'hubKey': twh.HUB,
        'endpoints': ['203.0.113.5:51847', '192.168.1.10:51847'],
        'endpoint': '203.0.113.5:51847',
    }
    group._on_joined(
        account.activeId,
        {
            'status': 'approved',
            'network': 'wireguard',
            'wg': wg,
            'serverNode': 'aa11bb22cc',
            'serverName': 'Схід',
            'serverOwner': 'Сокіл',
        },
    )
    assert account.server_info()['status'] == 'approved' and group._main_network() == 'wg-aa11bb22cc'
    assert group._server_url('/v1/cameras') == 'http://10.47.0.1:47600/v1/cameras'
    assert group.wireguard_hub_endpoint() == '203.0.113.5:51847'
    group._next_wg_endpoint()
    assert group.wireguard_hub_endpoint() == '192.168.1.10:51847'
    group._next_wg_endpoint()
    assert group.wireguard_hub_endpoint() == '203.0.113.5:51847'
    place = group.wireguard_station(twh.key(150))  # the server is not reached here: the place it was given
    assert place['address'] == '10.47.0.2' and place['hubKey'] == twh.HUB
    group._set_ping(-2)
    assert group.wireguardState == 'bad' and 'не відповідає' in group.wireguardText
    group._set_ping(23)
    assert group.wireguardState == 'ok' and '23 мс' in group.wireguardText
    # three silent checks: the hub's next address is tried
    asked = []
    group.wireguard_hub = type('Hub', (), {'checkReach': lambda self: asked.append(1)})()
    group._ping_ms = 23
    for _ in range(3):
        group._on_pinged(-2)
    assert asked == [1] and group.wireguard_hub_endpoint() == '192.168.1.10:51847'


def test_nothing_is_left_queued_for_a_runtime_that_is_gone(tmp_path):
    """Its delayed work lives in its own child timers, which die with it: a QTimer.singleShot with a callable stayed
    queued after the test and crashed the next event loop on Linux (2026-12-07)."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QTimer

    app = QCoreApplication.instance() or QCoreApplication([])
    account = AccountRuntime(tmp_path / 'accounts.json')
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group._account_changed()
    pending = [t for t in group.findChildren(QTimer) if t.isActive() and t.isSingleShot()]
    assert pending, 'the WireGuard check waits in a child timer'
    shiboken6.delete(group)
    account.changed.emit()  # the account outlives the runtime: nothing is called on it any more
    app.processEvents()


def test_no_delayed_call_of_the_runtime_outlives_it():
    """Two of them did (2026-12-24): the runtime of a finished test asked its server in the middle of a later one."""
    from pathlib import Path

    import group_runtime

    code = Path(group_runtime.__file__).read_text(encoding='utf-8')
    assert 'QTimer.singleShot(' not in code


def test_the_owner_station_name_shows_in_the_group_and_follows_a_rename(tmp_path, monkeypatch):
    account = AccountRuntime(tmp_path / 'accounts.json')
    group, _ = wg_runtime(tmp_path, monkeypatch, account)
    group.start()
    assert account.createAccount('owner', 'Ухилянт', 'u@x.com', 'протидія', 'Захід') == ''
    group.setUp(account.lastCreatedId, 'sokil-pass')
    assert group.status == 'ready'
    assert [(m['stationName'], m['callsign']) for m in group.members] == [('протидія', 'Ухилянт')]
    seen = []
    group.changed.connect(lambda: seen.append(1))
    assert account.saveStationName('Штаб')
    assert group.members[0]['stationName'] == 'Штаб' and seen, 'the list shows the new name at once'


def test_a_member_station_sends_its_new_name_to_the_group(tmp_path, monkeypatch):
    import group_runtime

    posted = []

    def http(method, url, body=None, timeout=5):
        if url.endswith('/v1/me/station'):
            posted.append(body)
        return 200, {}

    monkeypatch.setattr(group_runtime, 'http_json', http)
    account = AccountRuntime(tmp_path / 'accounts.json')
    assert account.createAccount('member', 'Орел', 'o@x.com', 'Ноут', CODE.lower()) == ''
    account.update_server(status='approved')
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group._sync = type(
        'Sync',
        (),
        {
            'changes': lambda self: [],
            'apply': lambda self, c: None,
            'sent': lambda self, r: None,
            'drop': lambda self, *a, **k: None,
            'removed': RemovedCameras(),
        },
    )()
    group._in_group = lambda: True
    group.syncNow()
    assert posted == [{'stationName': 'Ноут'}]
    group.syncNow()
    assert posted == [{'stationName': 'Ноут'}], 'sent once, not at every sync'
    account.saveStationName('Ноут-2')
    group.syncNow()
    assert posted[-1] == {'stationName': 'Ноут-2'}


def test_a_member_station_publishes_its_ssh_key_and_takes_the_groups_list(tmp_path, monkeypatch):
    """Audit 2026-12-15, №5: the station's own SSH key goes to the group's server at every sync; the list of the
    current members' keys comes back for the group's cameras (camera_prepare)."""
    import group_runtime

    own = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOwn uhyliant-station'
    other = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOther uhyliant-station'
    posted = []

    def http(method, url, body=None, timeout=5):
        if url.endswith('/v1/ssh-keys'):
            posted.append(body)
            return 200, {'keys': [other, own]}
        return 200, {}

    monkeypatch.setattr(group_runtime, 'http_json', http)
    account = AccountRuntime(tmp_path / 'accounts.json')
    assert account.createAccount('member', 'Орел', 'o@x.com', 'Ноут', CODE.lower()) == ''
    account.update_server(status='approved')
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group.ssh_key = type('Key', (), {'public_line': lambda self: own})()
    group._sync = type(
        'Sync',
        (),
        {
            'changes': lambda self: [],
            'apply': lambda self, c: None,
            'sent': lambda self, r: None,
            'drop': lambda self, *a, **k: None,
            'removed': RemovedCameras(),
        },
    )()
    group._in_group = lambda: True
    group._main_network = lambda: 'net-1'
    assert group.station_keys() is None, 'nothing heard from the group yet: no camera is touched'
    group.syncNow()
    assert posted == [{'key': own}]
    assert group.station_keys() == [other, own]


def test_sync_now_reads_no_disk_or_key_on_the_calling_thread(tmp_path, monkeypatch):
    """Bench run 2.1.38: show_home -> syncNow stood 2.7 s on the screen's thread (settings files, flash key, SSH key).
    Only the in-memory part may run there; the rest runs in the sync thread (the caller's thread here is the GUI)."""
    import threading

    import group_runtime

    monkeypatch.setattr(group_runtime, 'http_json', lambda *a, **k: (200, {}))
    account = AccountRuntime(tmp_path / 'accounts.json')
    assert account.createAccount('member', 'Орел', 'o@x.com', 'Ноут', CODE.lower()) == ''
    account.update_server(status='approved')
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=True)
    gui = threading.get_ident()
    where = {}

    def spy(name):
        def call(self=None):
            where[name] = threading.get_ident()
            return None

        return call

    group.flash_marks = type('Marks', (), {'outgoing': lambda self: spy('marks')()})()
    group.ssh_key = type('Key', (), {'public_line': lambda self: spy('ssh')() or ''})()
    group._files = [('me', type('FS', (), {'outgoing': lambda self: spy('files')()})())]
    group._sync = type(
        'Sync',
        (),
        {
            'changes': lambda self: [],
            'apply': lambda self, c, me='': None,
            'sent': lambda self, r: None,
            'drop': lambda self, *a, **k: None,
            'removed': RemovedCameras(),
        },
    )()
    group._in_group = lambda: True
    group.syncNow()
    import time

    deadline = time.monotonic() + 5
    while len(where) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert set(where) == {'marks', 'ssh', 'files'}
    assert all(t != gui for t in where.values()), 'nothing blocking on the calling (screen) thread'


def test_a_join_that_found_nobody_there_is_tried_again_by_itself(tmp_path):
    """Audit 2.1.48, A2: the owner's station or the cloud did not answer (it is switched off, no internet for a minute):
    the pilot had to come back and press «Спробувати ще». A refusal (a wrong or old code) is never repeated."""
    account = AccountRuntime(tmp_path / 'accounts.json')
    code = invite_code.make_wireguard('ab' * 10, twh.HUB, ['203.0.113.5:51847'])
    assert account.createAccount('member', 'Орел', 'o@x.com', '', code.lower()) == ''
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    started = []
    group._start_join = lambda account_id, server, password: started.append(server.get('code'))
    group._join = None
    group._on_report(account.activeId, 'failed', 'Сервер групи не відповідає.', '')
    group._on_joined(account.activeId, {'status': 'failed', 'error': 'offline'})
    assert group.status == 'failed' and 'спробує ще раз сама' in group.message
    assert 'Сервер групи не відповідає.' in group.message and group.message.count('спробує') == 1
    assert group._retry_timer.isActive() and group._retry_timer.interval() == 15000
    group._retry_join()
    assert started == [code], 'the same request again, nobody asked'
    # each miss waits longer, up to five minutes
    waits = []
    for _ in range(8):
        group._on_report(account.activeId, 'failed', 'Сервер групи не відповідає.', '')
        group._on_joined(account.activeId, {'status': 'failed', 'error': 'offline'})
        waits.append(group._retry_timer.interval() // 1000)
    assert waits == [30, 60, 120, 240, 300, 300, 300, 300]
    # the pilot's own «Спробувати ще» starts at once and the waits start over
    group.retryJoin('')
    assert len(started) == 2 and not group._retry_timer.isActive() and group._retry_step == 0
    # a refusal is final: not repeated
    group._on_report(account.activeId, 'failed', 'Код запрошення застарів. Попросіть у власника новий.', '')
    group._on_joined(account.activeId, {'status': 'failed'})
    assert not group._retry_timer.isActive() and 'сама' not in group.message
    # accepted meanwhile (or the account left the group): a waiting retry does nothing
    group._on_joined(account.activeId, {'status': 'failed', 'error': 'offline'})
    account.update_server(status='approved')
    group._retry_join()
    assert len(started) == 2


def test_no_text_asks_for_a_password_where_there_is_no_field(tmp_path):
    import group_runtime

    source = open(group_runtime.__file__, encoding='utf-8').read()
    assert 'Введіть пароль і спробуйте ще раз' not in source


def test_the_list_says_the_owner_is_awaited_only_when_the_owner_was_asked(tmp_path):
    """Second PC, 2026-12-28: «чекає схвалення власника» over the account's own group, where nobody has to agree."""
    account = AccountRuntime(tmp_path / 'accounts.json')
    code = invite_code.make_wireguard('ab' * 10, twh.HUB, ['203.0.113.5:51847'])
    assert account.createAccount('member', 'Орел', 'o@x.com', '', code) == ''
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group._start_join = lambda *a: None  # the join that reports here is the one that runs

    def label():
        return next(s for s in account.servers if s['mode'] == 'member')['statusLabel']

    group._on_report(account.activeId, 'waiting', 'Запит надіслано.', 'g' * 32)
    assert group.status == 'waiting' and label() == 'чекає схвалення власника'
    group._on_report(account.activeId, 'place', 'Чекаємо на ПК-сервер.', 'g' * 32)
    assert group.status == 'waiting' and label() == 'ще не під’єднано на цьому ПК'


def test_a_join_that_ended_awaits_nobody_and_does_not_start_again_by_itself(tmp_path):
    account = AccountRuntime(tmp_path / 'accounts.json')
    code = invite_code.make_wireguard('ab' * 10, twh.HUB, ['203.0.113.5:51847'])
    assert account.createAccount('member', 'Орел', 'o@x.com', '', code) == ''
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    started = []
    group._start_join = lambda *a: started.append(a)
    for end in ('final', 'retry'):
        group._join = object()
        group._on_report(account.activeId, 'waiting', 'Запит надіслано.', 'g' * 32)
        assert account.server_info()['asked']
        group._on_report(account.activeId, 'failed', 'Група не знає цього запиту.', '')
        if end == 'final':
            group._on_joined(account.activeId, {'status': 'failed'})
            assert started == [] and group.status == 'failed'
        else:
            group._join = None
            group.retryJoin('')
            assert len(started) == 1
        assert not account.server_info()['asked'] and not account.server_info()['requestId']


def test_a_join_the_cloud_was_too_busy_for_is_tried_again_by_itself(tmp_path):
    account = AccountRuntime(tmp_path / 'accounts.json')
    code = invite_code.make_wireguard('ab' * 10, twh.HUB, ['203.0.113.5:51847'])
    assert account.createAccount('member', 'Орел', 'o@x.com', '', code) == ''
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group._start_join = lambda *a: None
    group._join = object()
    group._on_joined(account.activeId, {'status': 'failed', 'error': 'busy'})
    assert group._retry_timer.isActive()


def test_a_join_without_the_cloud_says_only_that(tmp_path):
    """It said «група працює з копією на цьому ПК» to a PC that is in no group yet."""
    account = AccountRuntime(tmp_path / 'accounts.json')
    assert account.createAccount('member', 'Орел', 'o@x.com', '', 'UH-ABCD-EFGH-JKLM') == ''
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group.cloud = None
    group._start_join(account.activeId, account.server_info(), '')
    assert group.status == 'failed' and group.message.startswith('Немає зв’язку з хмарою.')
    assert 'копією' not in group.message


def test_an_old_list_of_who_flies_keeps_no_station_from_its_own_dish(tmp_path, monkeypatch):
    """The group's server went away: its last list says «Орел flies» for ever. A deletion still heeds it, the camera's side
    readers only as long as the server's own lock on a flight lasts."""
    import group_runtime as gr

    account = AccountRuntime(tmp_path / 'accounts.json')
    account.createAccount('member', 'Сокіл', 'o@x.com', '', CODE)
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    now = [1000.0]
    monkeypatch.setattr(gr.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(group, '_in_group', lambda: True)
    group._sync = type('S', (), {'apply': lambda *a, **k: None, 'drop': lambda *a, **k: None, 'sent': None})()
    group._on_synced({'cameras': [{'id': 'c1', 'flyingBy': 'Орел', 'flyingNode': 'n2'}]})
    assert group.flying_now('c1') == group.flown_by('c1') == 'Орел' and group.flying_now('c2') == ''
    now[0] += gr.FLIGHT_HOLD + gr.FLIGHTS_LATE_S + 1
    assert group.flying_now('c1') == '' and group.flown_by('c1') == 'Орел'
    group._on_synced({'cameras': [{'id': 'c1', 'flyingBy': 'Орел', 'flyingNode': 'n2'}]})
    assert group.flying_now('c1') == 'Орел'
