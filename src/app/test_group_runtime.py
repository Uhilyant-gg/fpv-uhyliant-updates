import account as account_module
from account import AccountRuntime
from group_runtime import GroupRuntime
from test_group_server import NODE, FakeController, FakeLocal


def test_owner_account_creates_its_server_and_shows_requests(tmp_path):
    account = AccountRuntime(tmp_path / 'accounts.json')
    ctl = FakeController()
    group = GroupRuntime(account, ctl, tmp_path / 'group-server.json', serve=False, run_async=False)
    group.start()
    assert group.role == '' and group.inviteCode == ''
    assert account.createAccount('owner', 'Сокіл', '', '', 'Група') != '', 'a server needs a recovery e-mail'
    assert account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Група Схід') == ''
    assert group.role == 'owner' and group.status == 'failed', 'the server needs the password typed in the wizard'
    group.setUp(account.lastCreatedId, 'short')
    assert group.status == 'failed'
    group.setUp(account.lastCreatedId, 'sokil-pass')
    assert group.status == 'ready' and group.serverName == 'Група Схід'
    assert group.inviteCode.count('-') == 3
    lobby_secret = group._state.keys['secret']
    code, body = group._state.request(
        '1122334455', {'secret': lobby_secret, 'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1'}
    )
    group._tick()
    assert [r['callsign'] for r in group.requests] == ['Орел']
    group.approve(body['requestId'])
    assert group.requests == [] and [m['callsign'] for m in group.members] == ['Сокіл', 'Орел']
    old = group.inviteCode
    group.newInviteCode()
    assert group.inviteCode != old
    # Deleting the own group deletes its networks in ZeroTier too (owner, 2026-12-05).
    assert len(ctl.networks) == 2
    assert group.leaveServer()
    assert ctl.networks == {} and ctl.joined == set()


def test_member_account_keeps_the_code_and_a_bad_code_is_refused(tmp_path):
    account = AccountRuntime(tmp_path / 'accounts.json')
    assert (
        account.createAccount('member', 'Орел', 'o@x.com', '', 'ABCDE')
        == 'Код запрошення неправильний. Перевірте його.'
    )
    import invite_code

    code = invite_code.make(NODE + '000002', 'K3M9QP')
    assert account.createAccount('member', 'Орел', 'o@x.com', '', code) == ''
    assert account.mode == 'member' and account.server_info() == {'code': code, 'status': 'pending'}
    account.update_server(status='approved', name='Група Схід')
    group = GroupRuntime(account, FakeController(), tmp_path / 'g.json', serve=False, run_async=False)
    group.start()
    assert group.status == 'approved' and group.serverName == 'Група Схід' and group.inviteCode == ''


def test_servers_list_knows_which_server_is_there(tmp_path):
    import invite_code

    account = AccountRuntime(tmp_path / 'accounts.json')
    account.createLocal('Сокіл', 's@x.com', '')
    account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Схід')
    owner_id = account.lastCreatedId
    code = invite_code.make(NODE + '000002', 'K3M9QP')
    account.createAccount('member', 'Сокіл', 's@x.com', '', code)
    member_id = account.lastCreatedId
    account.update_server_for(member_id, status='approved', mainNetwork=NODE + '000002', serverNode='1122334455')
    asked = []
    group = GroupRuntime(
        account,
        FakeController(),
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
    assert asked and asked[0][0].startswith('fd') and asked[0][1] == 47600


def test_leaving_a_server_and_never_in_flight(tmp_path):
    import invite_code

    path = tmp_path / 'accounts.json'
    account = AccountRuntime(path)
    account.createLocal('Сокіл', 's@x.com', '')
    code = invite_code.make(NODE + '000002', 'K3M9QP')
    account.createAccount('member', 'Сокіл', 's@x.com', '', code)
    member_id = account.lastCreatedId
    account.update_server_for(member_id, status='approved', mainNetwork=NODE + '000002', serverNode='1122334455')
    (tmp_path / 'accounts' / member_id).mkdir(parents=True)
    (tmp_path / 'accounts' / member_id / 'devices.sqlite3').write_text('x')
    assert account.switchTo(member_id)
    account = AccountRuntime(path)
    assert account.activeId == member_id
    ctl = FakeLocal()
    group = GroupRuntime(account, ctl, tmp_path / 'g.json', serve=False, run_async=False)
    restarts = []
    account.restartRequested.connect(lambda: restarts.append(1))
    account.setInFlight(True)
    assert not account.switchTo('main') and not group.leaveServer(), 'nothing changes in flight'
    assert ctl.left == []
    account.setInFlight(False)
    assert group.leaveServer() and restarts == [1]
    assert NODE + '000002' in ctl.left, 'the station leaves the group network'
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
    import invite_code

    path = tmp_path / 'accounts.json'
    account = AccountRuntime(path)
    account.createLocal('Сокіл', 's@x.com', '')
    account.createAccount('member', 'Сокіл', 's@x.com', '', invite_code.make(NODE + '000002', 'K3M9QP'))
    member = account.lastCreatedId
    account.update_server_for(member, status='approved', mainNetwork=NODE + '000002', serverNode='1122334455')
    local = FakeLocal()
    group = GroupRuntime(account, local, tmp_path / 'g.json', serve=False, run_async=False)
    assert group.leaveAllServers()
    assert local.left == [NODE + '000002']
    after = AccountRuntime(path)
    assert after.servers == [] and after.callsign == 'Сокіл'


def test_a_joined_server_tells_its_owner_on_sync(tmp_path):
    import invite_code

    account = AccountRuntime(tmp_path / 'accounts.json')
    account.createAccount('member', 'Орел', 'o@x.com', '', invite_code.make(NODE + '000002', 'K3M9QP'))
    account.update_server(status='approved', name='Захід')
    group = GroupRuntime(account, FakeLocal(), tmp_path / 'g.json', serve=False, run_async=False)
    group._sync_busy = True
    group._on_synced({'server': {'name': 'Захід', 'owner': 'Беркут'}})
    assert account.server_info()['owner'] == 'Беркут'
    assert next(s for s in account.servers if s['active'])['owner'] == 'Беркут'


def test_a_local_server_becomes_the_group_server_in_place(tmp_path):
    import json

    class Devices:
        changed = None
        items = [{'id': 'c1'}, {'id': 'c2', 'archived': 5}]

    (tmp_path / 'presets.json').write_text(json.dumps({'presets': [{'id': 'p1'}, {'id': 'p2'}]}), encoding='utf-8')
    account = AccountRuntime(tmp_path / 'accounts.json', Devices())
    group = GroupRuntime(account, FakeController(), tmp_path / 'group-server.json', serve=False, run_async=False)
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
    assert group.makeGroup('Ще') != '', 'only a local server'


def test_zerotier_without_the_controller_is_replaced_and_the_group_created_again(tmp_path):
    from PySide6.QtCore import QObject, Signal

    class Setup(QObject):
        changed = Signal()
        canInstall = True
        state, message = '', ''

        def fix(self, service):
            self.asked = service
            self.state, self.message = 'installing', 'Ставлю ZeroTier 1.14.2…'
            self.changed.emit()

    account = AccountRuntime(tmp_path / 'accounts.json')
    ctl = FakeController()
    ctl.no_controller = True
    setup = Setup()
    group = GroupRuntime(account, ctl, tmp_path / 'g.json', serve=False, run_async=False, zerotier_setup=setup)
    group.start()
    assert account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Група Схід') == ''
    group.setUp(account.lastCreatedId, 'sokil-pass')
    assert setup.asked == 'no-controller' and group.status == 'creating' and '1.14.2' in group.message
    ctl.no_controller = False  # 1.14.2 is in place
    group.setUp(account.lastCreatedId, 'sokil-pass')  # what the timer does after «done»
    assert group.status == 'ready'


def test_an_own_group_is_never_added_twice_and_a_second_record_never_cuts_it_off(tmp_path, monkeypatch):
    """Owner, 2026-12-05: the own group joined again with its own code, then that duplicate removed,
    took the whole station out of the group's ZeroTier network."""
    import app_paths
    import invite_code

    monkeypatch.setattr(app_paths, 'BASE', tmp_path)
    path = tmp_path / 'accounts.json'
    account = AccountRuntime(path)
    ctl = FakeController()
    group = GroupRuntime(account, ctl, tmp_path / 'group-server.json', serve=False, run_async=False)
    group.start()
    account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Протидія')
    owner_id = account.lastCreatedId
    group.setUp(owner_id, 'sokil-pass')
    assert group.status == 'ready'
    main, lobby = group._state.data['mainNetwork'], group._state.data['lobbyNetwork']
    assert main in ctl.joined
    # Its own code is refused: the group is already on this station.
    assert account.setPassword('', 'sokil-pass') == ''
    reason = account.createServer('member', group.inviteCode)
    assert 'вашої власної групи «Протидія»' in reason
    # A second record made before this fix: removing it leaves the network to the own group.
    other = invite_code.make('1122334455000003', 'K3M9QP')
    assert account.createServer('member', other) == ''
    dup = account.lastCreatedId
    account.update_server_for(dup, status='approved', name='Протидія', mainNetwork=main, serverNode=NODE)
    assert account.createServer('member', other) == 'Ця станція вже в цій групі «Протидія».'
    assert account.switchTo(dup)  # the station restarts on it
    account = AccountRuntime(path)
    assert account.activeId == dup
    group = GroupRuntime(account, ctl, None, serve=False, run_async=False)
    assert group.leaveServer()
    assert main in ctl.joined and set(ctl.networks) == {main, lobby}, 'the own group is untouched'
    # Left by hand in ZeroTier: the group's own station joins its network again by itself.
    account2 = AccountRuntime(path)
    # The group's records lost on this PC: a code of a network this PC made is still refused.
    assert 'Цей комп’ютер — сервер цієї групи' in account.createServer(
        'member', invite_code.make(NODE + '0000aa', 'K3M9QP')
    )
    assert account2.activeId == owner_id
    group2 = GroupRuntime(account2, ctl, None, serve=False, run_async=False)
    group2.start()
    ctl.leave(main)
    group2._tick()
    assert main in ctl.joined


def test_a_server_is_deleted_from_the_list_without_moving_to_it(tmp_path, monkeypatch):
    """Owner, 2026-12-06 («А»): «✕» beside a server the station is not on; no restart."""
    import app_paths
    import invite_code

    monkeypatch.setattr(app_paths, 'BASE', tmp_path)
    path = tmp_path / 'accounts.json'
    account = AccountRuntime(path)
    ctl = FakeController()
    group = GroupRuntime(account, ctl, tmp_path / 'group-server.json', serve=False, run_async=False)
    group.start()
    account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Протидія')
    owner_id = account.lastCreatedId
    group.setUp(owner_id, 'sokil-pass')
    main = group._state.data['mainNetwork']
    assert account.setPassword('', 'sokil-pass') == ''
    # Another's group, joined and approved; the station stays on its own group.
    other_net = '1122334455000003'
    assert account.createServer('member', invite_code.make(other_net, 'K3M9QP')) == ''
    member_id = account.lastCreatedId
    account.update_server_for(
        member_id, status='approved', name='Схід', mainNetwork='5566778899000001', serverNode=NODE
    )
    assert account.switchTo(owner_id) or account.activeId == owner_id
    account = AccountRuntime(path)
    group = GroupRuntime(account, ctl, None, serve=False, run_async=False)
    group.start()
    ctl.join('5566778899000001')
    restarts = []
    account.restartRequested.connect(lambda: restarts.append(1))
    assert not group.removeServer(owner_id), 'the server the station is on: only through its settings'
    assert group.removeServer(member_id)
    assert [s['id'] for s in account.servers] == [owner_id] and restarts == []
    assert '5566778899000001' not in ctl.joined and main in ctl.joined, 'only that group is left'
    # The own group deleted from another server: its networks go from ZeroTier.
    account.createLocal('Сокіл', 's@x.com', '')
    local_id = account.lastCreatedId
    assert account.switchTo(local_id)
    account = AccountRuntime(path)
    group = GroupRuntime(account, ctl, None, serve=False, run_async=False)
    assert group.removeServer(owner_id)
    assert ctl.networks == {} and main not in ctl.joined
    assert [s['id'] for s in AccountRuntime(path).servers] == [local_id]


# --- a WireGuard group (owner, 2026-12-07) -------------------------------------------------------------------------
def test_an_own_wireguard_group_is_made_without_zerotier(tmp_path, monkeypatch):
    import group_server
    import invite_code
    import test_wireguard_hub as twh

    backend = twh.FakeBackend()
    hub = twh.hub(tmp_path, backend)
    hub.checkReach()
    monkeypatch.setattr(group_server, 'WIREGUARD_HUB', hub)
    account = AccountRuntime(tmp_path / 'accounts.json')
    account.createLocal('Сокіл', 's@x.com', '')
    assert account.setPassword('', 'sokil-pass') == ''
    ctl = FakeController()
    group = GroupRuntime(account, ctl, tmp_path / 'g.json', serve=False, run_async=False)
    group.wireguard_hub = hub
    group.start()
    assert group.makeGroupWith('Схід', 'wireguard') == ''
    assert group.status == 'ready' and group.networkKind == 'wireguard' and ctl.networks == {}
    assert invite_code.parse_wireguard(group.inviteCode)['hubKey'] == twh.HUB
    assert group._main_network() == 'wg-' + group._state.node_id, 'the group has an id for its passwords and marks'
    assert group.wireguardState == 'ok' and group.wireguardText.startswith('працює')
    hub._reach = {'state': 'cgnat', 'ok': False, 'message': 'недосяжний'}
    assert group.wireguardState == 'bad' and 'недосяжний' in group.wireguardText
    assert not group.canTransfer


def test_a_wireguard_group_member_talks_to_the_hub(tmp_path):
    import invite_code
    import test_wireguard_hub as twh

    account = AccountRuntime(tmp_path / 'accounts.json')
    code = invite_code.make_wireguard('ab' * 10, twh.HUB, ['203.0.113.5:51847', '192.168.1.10:51847'])
    assert account.createAccount('member', 'Орел', 'o@x.com', '', code.lower()) == ''
    assert account.server_info() == {'code': code, 'status': 'pending', 'network': 'wireguard'}
    account.this_hub_key = lambda: twh.HUB
    assert 'сервер цієї групи' in account.createServer('member', code)
    group = GroupRuntime(account, FakeController(), tmp_path / 'g.json', serve=False, run_async=False)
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
    assert group._zt_network() == '', 'never ZeroTier for its cameras'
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


def test_a_member_station_follows_its_groups_new_network(tmp_path, monkeypatch):
    import group_client
    import group_runtime
    import invite_code
    import test_wireguard_hub as twh

    account = AccountRuntime(tmp_path / 'accounts.json')
    code = invite_code.make(NODE + '000002', 'K3M9QP')
    account.createAccount('member', 'Орел', 'o@x.com', '', code)
    account.update_server(status='approved', mainNetwork=NODE + '000002', serverNode=NODE)
    local = FakeController()
    local.join(NODE + '000002')
    group = GroupRuntime(account, local, tmp_path / 'g.json', serve=False, run_async=False)
    backend = twh.MemberBackend()
    group.wireguard_hub = twh.hub(tmp_path, backend, member=True)
    calls = []

    def http(method, url, body=None, timeout=5):
        calls.append((method, url, body))
        if url.endswith('/v1/wg/station'):
            return 200, {'address': '10.47.0.3', 'hubKey': twh.HUB, 'endpoints': ['203.0.113.5:51847']}
        if url.endswith('/v1/zt/member'):
            return 200, {'mainNetwork': NODE + '000009', 'serverNode': NODE}
        return 404, {}

    monkeypatch.setattr(group_runtime, 'http_json', http)
    monkeypatch.setattr(group_client.WireGuardJoin, '_answers', lambda self: True)
    group._follow_network({'network': 'wireguard'})
    assert calls[0][1].startswith('http://[fd') and calls[0][2] == {'key': twh.key(150)}, 'asked over ZeroTier'
    info = account.server_info()
    assert info['network'] == 'wireguard' and info['wg']['address'] == '10.47.0.3' and info['mainNetwork'] == ''
    assert NODE + '000002' not in local.joined, 'no ZeroTier left for the group'
    assert backend.requests[-1] == f'hub {twh.HUB} 203.0.113.5:51847 10.47.0.3\n'
    assert group._server_url('/x') == 'http://10.47.0.1:47600/x'
    # nothing again while it is on the right network
    group._follow_network({'network': 'wireguard'})
    assert len(calls) == 1
    # and back: ZeroTier, its node told over the hub
    group._follow_network({'network': 'zerotier', 'mainNetwork': NODE + '000009', 'serverNode': NODE})
    assert calls[-1][1] == 'http://10.47.0.1:47600/v1/zt/member' and calls[-1][2] == {'node': NODE}
    info = account.server_info()
    assert info['network'] == 'zerotier' and info['mainNetwork'] == NODE + '000009'
    assert NODE + '000009' in local.joined and group.networkKind == 'zerotier'
    assert group.wireguard_hub.own_address() == '', 'the hub is no longer the way to the group'


def test_the_owner_switches_the_groups_network(tmp_path, monkeypatch):
    import group_server
    import invite_code
    import test_wireguard_hub as twh

    hub = twh.hub(tmp_path, twh.FakeBackend())
    hub.checkReach()
    monkeypatch.setattr(group_server, 'WIREGUARD_HUB', hub)
    account = AccountRuntime(tmp_path / 'accounts.json')
    account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Схід')
    group = GroupRuntime(account, FakeController(), tmp_path / 'g.json', serve=False, run_async=False)
    group.wireguard_hub = hub
    group.start()
    group.setUp(account.lastCreatedId, 'sokil-pass')
    assert group.networkKind == 'zerotier'
    account.setInFlight(True)
    assert group.switchNetwork('wireguard') != ''
    account.setInFlight(False)
    assert group.switchNetwork('wireguard') == ''
    assert group.networkKind == 'wireguard' and invite_code.is_wireguard(group.inviteCode)
    assert group.stationsMoving == 0 and 'змінено' in group.message
    assert group.switchNetwork('zerotier') == '' and group.networkKind == 'zerotier'


def test_nothing_is_left_queued_for_a_runtime_that_is_gone(tmp_path):
    """Its delayed work lives in its own child timers, which die with it: a QTimer.singleShot with a callable stayed
    queued after the test and crashed the next event loop on Linux (2026-12-07)."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QTimer

    app = QCoreApplication.instance() or QCoreApplication([])
    account = AccountRuntime(tmp_path / 'accounts.json')
    group = GroupRuntime(account, FakeController(), tmp_path / 'g.json', serve=False, run_async=False)
    group._account_changed()
    pending = [t for t in group.findChildren(QTimer) if t.isActive() and t.isSingleShot()]
    assert pending, 'the WireGuard check waits in a child timer'
    shiboken6.delete(group)
    account.changed.emit()  # the account outlives the runtime: nothing is called on it any more
    app.processEvents()
