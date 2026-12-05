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
