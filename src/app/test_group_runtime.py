from account import AccountRuntime
from group_runtime import GroupRuntime
from test_group_server import NODE, FakeController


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
