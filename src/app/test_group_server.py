import json
import threading
from http.server import ThreadingHTTPServer

import pytest

import invite_code
from group_server import LOBBY, GroupServerState, make_handler, wg_node

NODE = 'aabbccddee'


SETTINGS_COPIES = True  # conftest


class FakeVault:
    """The Windows Credential Manager of the tests."""

    available = True

    def __init__(self):
        self.items = {}

    def put(self, key, value):
        assert key.startswith('group/')
        self.items[key] = bytes(value)

    def get(self, key):
        return self.items.get(key)


# --- the group: WireGuard only (ZeroTier removed 2026-12-08), this PC is the hub ------------------------------------
def wg_group(tmp_path, monkeypatch, clock=None, vault=None, password='sokil-pass'):
    import group_server
    import test_wireguard_hub as twh

    backend = twh.FakeBackend()
    hub = twh.hub(tmp_path, backend)
    hub.checkReach()
    monkeypatch.setattr(group_server, 'WIREGUARD_HUB', hub)
    kw = {'clock': clock} if clock else {}
    state = GroupServerState(tmp_path / 'g.json', vault=vault or FakeVault(), **kw)
    assert state.create('Група', {'callsign': 'Сокіл', 'email': 's@x.com'}, password) == ''
    return state, hub, backend


def secret_of(state):
    return state.keys['wgSecret']


def ask(state, n, **body):
    """A join request from a station with the WireGuard key n (the tests' keys), over the lobby."""
    import test_wireguard_hub as twh

    return state.request(LOBBY, dict({'secret': secret_of(state), 'wgKey': twh.key(n)}, **body))


def node(n):
    import test_wireguard_hub as twh

    return wg_node(twh.key(n))


def test_the_server_approves_a_station_and_keeps_its_secrets_sealed(tmp_path, monkeypatch):
    vault = FakeVault()
    state, hub, backend = wg_group(tmp_path, monkeypatch, clock=lambda: 100, vault=vault)
    assert ask(state, 5, secret='00' * 10, callsign='Орел')[0] == 403
    assert ask(state, 5, callsign='Орел', email='o@x', password='short')[0] == 400
    code, body = ask(state, 5, callsign='Орел', email='o@x', password='orel-pass-1')
    assert code == 200 and body['status'] == 'pending'
    rid = body['requestId']
    assert ask(state, 5, callsign='Орел', password='orel-pass-1')[1]['requestId'] == rid
    assert state.request_status('9999999999', rid)[0] == 404, 'only the asking station (or the lobby) sees it'
    assert [r['callsign'] for r in state.pending()] == ['Орел']
    assert state.decide(rid, True)
    assert 'hash' not in state.data['requests'][rid], 'the password hash moves to the pilot'
    assert state.request_status(node(5), rid)[1]['wgAddress'] == '10.47.0.2'
    assert [m['callsign'] for m in state.members()] == ['Сокіл', 'Орел']
    assert state.remove(node(5)) and state.member(node(5)) is None
    assert not state.remove(state.node_id), 'the owner cannot be removed'
    again = GroupServerState(tmp_path / 'g.json', vault=vault)
    assert again.ready and again.invite() == state.invite()
    plain = (tmp_path / 'g.json').read_text(encoding='utf-8')
    assert secret_of(state) not in plain and '"hash"' not in plain and '"salt"' not in plain
    sealed = (tmp_path / 'g.json.keys').read_bytes()
    assert secret_of(state).encode() not in sealed, 'the secrets file is encrypted'
    assert GroupServerState(tmp_path / 'g.json').invite() == '', 'without the vault key nothing is readable'
    assert GroupServerState(tmp_path / 'g.json').request(LOBBY, {'secret': ''})[0] == 503


@pytest.mark.parametrize('payload', [b'[]', b'not json'])
def test_the_api_refuses_bad_bodies(tmp_path, monkeypatch, payload):
    import urllib.request

    state, _, _ = wg_group(tmp_path, monkeypatch)
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(state, lambda a: LOBBY))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    req = urllib.request.Request(f'http://127.0.0.1:{server.server_address[1]}/v1/join', data=payload, method='POST')
    try:
        urllib.request.urlopen(req, timeout=3)
        code = 200
    except urllib.error.HTTPError as error:
        code = error.code
    server.shutdown()
    assert code == 400
    assert json.loads((tmp_path / 'g.json').read_text())['requests'] == {}


def test_a_pilot_signs_in_on_another_pc_with_the_password(tmp_path, monkeypatch):
    state, _, _ = wg_group(tmp_path, monkeypatch)
    assert ask(state, 2, email='s@x.com', password='wrong-pass') == (403, {'error': 'password'})
    code, body = ask(state, 2, email='s@x.com', password='sokil-pass', stationName='Ноутбук')
    assert code == 200 and body['status'] == 'approved', 'no approval needed for a pilot of the group'
    assert body['serverOwner'] == 'Сокіл' and body['wgAddress'] == '10.47.0.2'
    assert [p['stations'] for p in state.pilots()] == [2]
    assert state.change_password(node(2), 'sokil-pass', 'new-password')[0] == 200
    assert ask(state, 4, email='s@x.com', password='new-password')[0] == 200


def test_settings_newer_side_wins_and_pilots_can_be_removed(tmp_path, monkeypatch):
    state, _, backend = wg_group(tmp_path, monkeypatch)
    code, body = ask(state, 5, callsign='Орел', email='o@x.com', password='orel-pass-1')
    state.decide(body['requestId'], True)
    orel = node(5)
    assert state.put_settings(orel, 'me', {'files': {'osd-presets.json': '{}'}, 'at': 10})[0] == 200
    assert state.put_settings(orel, 'me', {'files': {'osd-presets.json': 'old'}, 'at': 5})[1]['kept'] == 'newer'
    assert state.settings(orel, 'me')[1]['files'] == {'osd-presets.json': '{}'}
    assert state.settings(state.node_id, 'me')[1]['files'] == {}, 'personal settings are per pilot'
    state.put_settings(state.node_id, 'group', {'files': {'presets.json': '[1]'}, 'at': 3})
    assert state.settings(orel, 'group')[1]['files'] == {'presets.json': '[1]'}, 'group settings are shared'
    assert not state.remove_pilot('s@x.com'), 'the owner stays'
    assert state.remove_pilot('o@x.com') and state.member(orel) is None
    import test_wireguard_hub as twh

    assert f'peer {twh.key(5)}' not in backend.requests[-1], 'its station lost the hub'


def test_password_checks_run_outside_the_lock_and_wrong_guesses_wait(tmp_path, monkeypatch):
    import group_server

    now = [1000]
    state, _, _ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    held = []
    real = group_server.check_password

    def check(*args):
        # Another thread (the owner's GUI) takes the lock while the password is being checked.
        def other():
            got = state.lock.acquire(timeout=1)
            held.append(got)
            if got:
                state.lock.release()

        thread = threading.Thread(target=other)
        thread.start()
        thread.join()
        return real(*args)

    monkeypatch.setattr(group_server, 'check_password', check)
    wrong = {'email': 's@x.com', 'password': 'wrong-pass'}
    assert ask(state, 2, **wrong)[0] == 403
    assert held == [True], 'the lock was free while the password was checked'
    for _ in range(group_server.FREE_TRIES - 1):
        assert ask(state, 2, **wrong)[0] == 403
    assert ask(state, 3, **dict(wrong, password='sokil-pass'))[1] == {'error': 'wait'}, 'per e-mail'
    now[0] += group_server.FIRST_WAIT + 1
    assert ask(state, 3, **dict(wrong, password='sokil-pass'))[0] == 200


def test_only_the_owner_writes_the_group_settings_and_files_are_never_cut(tmp_path, monkeypatch):
    state, _, _ = wg_group(tmp_path, monkeypatch)
    code, body = ask(state, 5, callsign='Орел', email='o@x.com', password='orel-pass-1')
    state.decide(body['requestId'], True)
    assert state.put_settings(node(5), 'group', {'files': {'presets.json': '{}'}, 'at': 5})[0] == 403
    assert state.settings(state.node_id, 'group')[1]['files'] == {}
    big = 'x' * 200_001
    assert state.put_settings(node(5), 'me', {'files': {'osd-presets.json': big}, 'at': 5})[0] == 413
    assert state.put_settings(state.node_id, 'group', {'files': {'presets.json': '{}'}, 'at': 5})[0] == 200


def test_a_vault_that_fails_to_answer_never_replaces_the_stored_key(tmp_path, monkeypatch):
    vault = FakeVault()
    state, _, _ = wg_group(tmp_path, monkeypatch, vault=vault)
    stored = dict(vault.items)
    secret = secret_of(state)

    def broken(key):
        raise OSError('Credential Manager busy')

    vault.get = broken
    state.new_code()
    assert vault.items == stored, 'the key is kept'
    vault.get = lambda key: vault.items.get(key)
    again = GroupServerState(tmp_path / 'g.json', vault=vault)
    assert again.keys['wgSecret'] == secret, 'the sealed file still opens with the stored key'


def test_whole_settings_files_fit_through_the_api(tmp_path, monkeypatch):
    import urllib.request

    import group_server

    state, _, _ = wg_group(tmp_path, monkeypatch)
    owner = state.node_id
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(state, lambda a: owner, lambda a: owner))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    content = json.dumps({'presets': [{'name': 'Нічний ' * 3000}]})
    data = json.dumps({'files': {'osd-presets.json': content}, 'at': 7}).encode('utf-8')
    assert len(data) > group_server.MAX_BODY
    req = urllib.request.Request(
        f'http://127.0.0.1:{server.server_address[1]}/v1/me/settings', data=data, method='POST'
    )
    try:
        code = urllib.request.urlopen(req, timeout=3).status
    finally:
        server.shutdown()
    assert code == 200 and state.settings(owner, 'me')[1]['files']['osd-presets.json'] == content


def test_the_group_code_carries_the_hub(tmp_path, monkeypatch):
    import test_wireguard_hub as twh

    state, hub, backend = wg_group(tmp_path, monkeypatch)
    assert state.ready and state.network == 'wireguard'
    code = state.invite()
    info = invite_code.parse_wireguard(code)
    assert info['hubKey'] == twh.HUB and info['endpoints'] == ['203.0.113.5:51847', '192.168.1.10:51847']
    lobby_public = invite_code.lobby_keys(info['secret'])[1]
    assert backend.requests[-1].endswith(f'lobby {lobby_public}\n'), 'whoever has the code may enter the lobby'
    assert state.members()[0]['role'] == 'owner' and state.members()[0]['wgAddress'] == '10.47.0.1'
    # kept across a restart (the secret sealed with the vault)
    again = GroupServerState(tmp_path / 'g.json', vault=state.sealed.vault)
    assert again.ready and again.invite() == code
    state.new_code()
    assert state.invite() != code


def test_a_group_left_by_an_older_zerotier_build_is_not_ready(tmp_path):
    (tmp_path / 'g.json').write_text(
        json.dumps({'mainNetwork': '8056c2e21c000001', 'lobbyNetwork': '8056c2e21c000002'})
    )
    assert not GroupServerState(tmp_path / 'g.json').ready, 'dev only: such a group is made again'


def test_a_station_joins_a_wireguard_group_through_the_lobby(tmp_path, monkeypatch):
    import group_server
    import test_wireguard_hub as twh

    state, hub, backend = wg_group(tmp_path, monkeypatch)
    secret = invite_code.parse_wireguard(state.invite())['secret']
    body = {'secret': secret, 'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1', 'wgKey': twh.key(5)}
    assert state.request(group_server.LOBBY, dict(body, secret='00' * 10))[0] == 403
    assert state.request(group_server.LOBBY, dict(body, wgKey='nope'))[0] == 400
    code, answer = state.request(group_server.LOBBY, body)
    rid = answer['requestId']
    assert code == 200 and answer['status'] == 'pending'
    assert state.request_status(group_server.LOBBY, rid)[1]['status'] == 'pending'
    assert state.decide(rid, True)
    node = group_server.wg_node(twh.key(5))
    status = state.request_status(group_server.LOBBY, rid)[1]
    assert status['status'] == 'approved' and status['network'] == 'wireguard' and status['wgAddress'] == '10.47.0.2'
    assert status['hubKey'] == twh.HUB and status['serverNode'] == state.node_id
    assert f'peer {twh.key(5)} 10.47.0.2' in backend.requests[-1], 'the hub took the station'
    # who is who over the tunnel: the lobby reaches only the join request
    node_of, member_of = group_server.node_resolver(state), group_server.member_resolver(state)
    assert node_of('10.46.0.2') == group_server.LOBBY and member_of('10.46.0.2') == ''
    assert node_of('10.47.0.2') == node and member_of('10.47.0.2') == node
    assert node_of('10.47.0.9') == '' and node_of('192.168.1.5') == ''
    # the same pilot on another PC: the password is enough, a place of its own at once
    code, other = state.request(group_server.LOBBY, dict(body, wgKey=twh.key(6), stationName='Ноутбук'))
    assert code == 200 and other['status'] == 'approved' and other['wgAddress'] == '10.47.0.3'
    # a removed station loses the hub at once
    assert state.remove(node)
    assert member_of('10.47.0.2') == '' and f'peer {twh.key(5)}' not in backend.requests[-1]
    # deleting the group: the lobby and its stations come off the hub, the station's own cameras stay
    hub.camera_config('cam-a', twh.key(1), ['203.0.113.5:51847'])
    state.delete_group()
    assert not state.ready
    assert backend.requests[-1] == f'peer {twh.key(1)} 10.47.1.0\n'


def test_wireguard_join_end_to_end(tmp_path, monkeypatch):
    import group_server
    import test_wireguard_hub as twh
    from group_client import WireGuardJoin

    state, hub, backend = wg_group(tmp_path, monkeypatch)
    handler = make_handler(state, lambda address: group_server.LOBBY if address == '127.0.0.1' else '')
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    import group_client

    def http(method, url, body=None, timeout=5):
        assert url.startswith('http://10.47.0.1:47600/')
        return group_client.http_json(method, f'http://127.0.0.1:{port}/' + url.split('/', 3)[3], body)

    def sleep(seconds):
        pending = state.pending()
        if pending:
            state.decide(pending[0]['requestId'], True)

    member_backend = twh.MemberBackend()
    member = twh.hub(tmp_path / 'm', member_backend, member=True)
    reports = []
    result = WireGuardJoin(member, http=http, sleep=sleep).run(
        state.invite(),
        {'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1'},
        lambda *a: reports.append(a[0]),
    )
    # the lobby reaches nothing else of the group
    assert group_client.http_json('GET', f'http://127.0.0.1:{port}/v1/cameras')[0] == 403
    assert group_client.http_json('GET', f'http://127.0.0.1:{port}/v1/wg/info')[0] == 403
    server.shutdown()
    assert result['status'] == 'approved' and result['network'] == 'wireguard', reports
    assert result['wg']['address'] == '10.47.0.2' and result['wg']['endpoint'] == '203.0.113.5:51847'
    assert result['serverNode'] == state.node_id and result['serverName'] == 'Група'
    lobby_private = invite_code.lobby_keys(invite_code.parse_wireguard(state.invite())['secret'])[0]
    assert member_backend.requests[0] == f'join {lobby_private} {twh.HUB} 203.0.113.5:51847\n'
    assert member_backend.requests[-1] == f'hub {twh.HUB} 203.0.113.5:51847 10.47.0.2\n'
    assert member.state == 'ready' and reports[-1] == 'approved' and 'waiting' in reports


def test_a_silent_hub_address_is_skipped_and_a_dead_server_named(tmp_path, monkeypatch):
    import test_wireguard_hub as twh
    from group_client import WireGuardJoin

    secret = invite_code.new_wireguard_secret()
    code = invite_code.make_wireguard(secret, twh.HUB, ['203.0.113.5:51847', '192.168.1.10:51847'])
    tried = []

    def http(method, url, body=None, timeout=5):
        if url.endswith('/v1/hello'):
            tried.append(backend.requests[-1].split()[-1])
            if tried[-1] == '192.168.1.10:51847':
                return 200, {}
            raise OSError('no answer')
        return 200, {'status': 'approved', 'wgAddress': '10.47.0.4', 'hubKey': twh.HUB, 'serverName': 'Г'}

    backend = twh.MemberBackend()
    member = twh.hub(tmp_path, backend, member=True)
    result = WireGuardJoin(member, http=http, sleep=lambda s: None).run(code, {}, lambda *a: None)
    assert result['status'] == 'approved' and result['wg']['endpoint'] == '192.168.1.10:51847'
    assert set(tried) == {'203.0.113.5:51847', '192.168.1.10:51847'}

    def silent(method, url, body=None, timeout=5):
        raise OSError('no answer')

    reports = []
    result = WireGuardJoin(member, http=silent, sleep=lambda s: None).run(code, {}, lambda *a: reports.append(a))
    assert result['status'] == 'failed' and 'не відповідає' in reports[-1][1]
    assert WireGuardJoin(member).run('W123', {}, lambda *a: None)['status'] == 'failed'


def test_a_station_name_reaches_the_group_list_at_once(tmp_path, monkeypatch):
    """Owner's PC 2026-12-10: the list said «Ухилянт · сервер» (the pilot) while the station is «протидія»."""
    import urllib.request

    import group_server
    import test_wireguard_hub as twh

    hub = twh.hub(tmp_path, twh.FakeBackend())
    hub.checkReach()
    monkeypatch.setattr(group_server, 'WIREGUARD_HUB', hub)
    state = GroupServerState(tmp_path / 'g.json', vault=FakeVault())
    owner = {'callsign': 'Ухилянт', 'email': 'u@x.com', 'stationName': 'протидія'}
    assert state.create('Захід', owner, 'sokil-pass') == ''
    assert [(m['stationName'], m['callsign']) for m in state.members()] == [('протидія', 'Ухилянт')]
    assert state.set_station_name(state.node_id, '  Нова   станція ') == (200, {'stationName': 'Нова станція'})
    assert state.members()[0]['stationName'] == 'Нова станція'
    assert state.set_station_name('nobody', 'x')[0] == 403
    # A member station renames itself over the API.
    rid = ask(state, 5, callsign='Орел', email='o@x.com', password='orel-pass-1', stationName='Ноут')[1]['requestId']
    assert state.decide(rid, True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(state, lambda a: node(5)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    body = json.dumps({'stationName': 'Ноут-2'}).encode()
    url = f'http://127.0.0.1:{server.server_address[1]}/v1/me/station'
    request = urllib.request.Request(url, data=body, method='POST', headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=3) as answer:
            assert answer.status == 200
    finally:
        server.shutdown()
    assert state.member(node(5))['stationName'] == 'Ноут-2'


def test_older_records_keep_one_lower_case_email(tmp_path):
    path = tmp_path / 'g.json'
    path.write_text(
        json.dumps(
            {
                'members': {'n1': {'email': ' Sokil@X.com', 'role': 'owner'}},
                'requests': {'r1': {'email': 'Orel@X.Com'}},
                'pilots': {'Sokil@X.com': {'callsign': 'Сокіл', 'email': 'Sokil@X.com'}},
            }
        ),
        encoding='utf-8',
    )
    state = GroupServerState(path, vault=FakeVault())
    assert state.data['members']['n1']['email'] == 'sokil@x.com'
    assert state.data['requests']['r1']['email'] == 'orel@x.com'
    assert state.data['pilots'] == {'sokil@x.com': {'callsign': 'Сокіл', 'email': 'sokil@x.com'}}


def test_the_group_keeps_its_stations_ssh_keys_and_a_removed_one_loses_its_place(tmp_path, monkeypatch):
    """Audit 2026-12-15, №5: who may log in to the group's cameras is the group's member list, revoked from one place."""
    state, _hub, _backend = wg_group(tmp_path, monkeypatch, clock=lambda: 100)
    owner_key = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOwner uhyliant-station'
    member_key = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMember uhyliant-station'
    assert state.ssh_keys(state.node_id, owner_key) == (200, {'keys': [owner_key]})
    rid = ask(state, 5, callsign='Орел', email='o@x', password='orel-pass-1')[1]['requestId']
    assert state.decide(rid, True)
    assert state.ssh_keys(node(5), member_key) == (200, {'keys': [owner_key, member_key]})
    assert state.ssh_keys(node(5), "ssh-ed25519 AAAA' ; rm -rf /")[1]['keys'] == [owner_key, member_key], 'junk refused'
    assert state.ssh_keys('9999999999', member_key)[0] == 403, 'only a station of the group'
    assert state.remove(node(5))
    assert state.ssh_keys(state.node_id)[1]['keys'] == [owner_key], 'a removed station is out of the list at once'


# --- audit 2026-12-15, B1: a camera's hub key is never replaced or removed while another station flies it ----------
def test_a_camera_key_is_not_replaced_or_removed_while_another_station_flies_it(tmp_path, monkeypatch):
    import group_server
    import test_wireguard_hub as twh

    now = [100.0]
    state, hub, _backend = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    removed = []
    monkeypatch.setattr(group_server, 'WIREGUARD_REMOVE', removed.append)
    rid = ask(state, 5, callsign='Орел', email='o@x', password='orel-pass-1')[1]['requestId']
    assert state.decide(rid, True)
    member = node(5)
    assert state.wireguard_camera(state.node_id, 'cam-1', twh.key(20))[0] == 200
    assert hub.peer_key('cam-1') == twh.key(20)
    assert state.flight(state.node_id, 'cam-1', True)[0] == 200  # the owner flies it
    code, body = state.wireguard_camera(member, 'cam-1', twh.key(21))
    assert (code, body['flyingBy']) == (409, 'Сокіл') and hub.peer_key('cam-1') == twh.key(20), 'key kept in flight'
    assert state.wireguard_camera(member, 'cam-1', twh.key(20))[0] == 200, 'the same key again is no change'
    assert state.remove_camera_wireguard(member, 'cam-1')[0] == 409 and removed == []
    assert state.wireguard_camera(state.node_id, 'cam-1', twh.key(20))[0] == 200, 'the pilot himself may'
    now[0] += group_server.FLIGHT_HOLD + 1  # the lock ran out: no ownership check (owner, 2026-12-15)
    assert state.wireguard_camera(member, 'cam-1', twh.key(21))[0] == 200 and hub.peer_key('cam-1') == twh.key(21)
    assert state.remove_camera_wireguard(member, 'cam-1')[0] == 200 and removed == ['cam-1']
    journal = [(e['action'], e['result'], e['callsign']) for e in state.data['cameraKeyLog']]
    assert journal == [
        ('add', 'ok', 'Сокіл'),
        ('key', 'busy', 'Орел'),
        ('remove', 'busy', 'Орел'),
        ('key', 'ok', 'Орел'),
        ('remove', 'ok', 'Орел'),
    ]


# --- audit 2026-12-15, B2: only the station that added a camera (or the owner's) moves it ------------------------
def test_only_the_adder_or_the_owner_changes_where_a_camera_is(tmp_path, monkeypatch):
    now = [1000.0]
    state, _hub, _backend = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    for n, sign in ((5, 'Орел'), (6, 'Беркут')):
        rid = ask(state, n, callsign=sign, email=f'{n}@x', password='orel-pass-1')[1]['requestId']
        assert state.decide(rid, True)
    adder, other = node(5), node(6)
    cam = {
        'id': 'c1',
        'name': 'Орел-кам',
        'host': '192.168.1.10',
        'port': 80,
        'streams': [{'port': 5600}],
        'identity': {'mac': 'aa', 'firmware': 'Uhiles 2.1'},
    }
    assert state.put_camera(adder, dict(cam, updatedAt=10**12))[1]['camera']['updatedAt'] == 1000, 'server time'
    now[0] += 1
    rogue = dict(cam, name='Нова назва', host='192.168.1.66', port=22, streams=[], identity={'mac': 'ee', 'x': 1})
    stored = state.put_camera(other, dict(rogue, updatedAt=1))[1]['camera']
    assert stored['name'] == 'Нова назва', 'the name may change, an old «updatedAt» decides nothing'
    assert (stored['host'], stored['port'], stored['streams']) == ('192.168.1.10', 80, [{'port': 5600}])
    assert stored['identity'] == {'mac': 'aa', 'x': 1} and stored['addedNode'] == adder
    now[0] += 1
    assert state.put_camera(adder, dict(cam, host='192.168.1.11'))[1]['camera']['host'] == '192.168.1.11'
    now[0] += 1
    assert state.put_camera(state.node_id, dict(cam, host='192.168.1.12'))[1]['camera']['host'] == '192.168.1.12'


def test_an_older_camera_record_finds_its_adder_by_call_sign(tmp_path, monkeypatch):
    state, _hub, _backend = wg_group(tmp_path, monkeypatch, clock=lambda: 50)
    rid = ask(state, 5, callsign='Орел', email='o@x', password='orel-pass-1')[1]['requestId']
    assert state.decide(rid, True)
    state.data['cameras'] = {'c1': {'id': 'c1', 'name': 'К', 'host': '10.0.0.5', 'addedBy': 'Орел', 'updatedAt': 9}}
    stored = state.put_camera(node(5), {'id': 'c1', 'name': 'К', 'host': '10.0.0.6'})[1]['camera']
    assert stored['host'] == '10.0.0.6' and stored['addedNode'] == node(5)


# --- audit 2.1.48, S18: one failed read of Credential Manager never costs the group its secrets -----------------------
class FlakyVault(FakeVault):
    def __init__(self):
        super().__init__()
        self.fails = False

    def get(self, key):
        if self.fails:
            raise OSError('Credential Manager busy')
        return super().get(key)


def restarted_while_the_vault_fails(tmp_path, monkeypatch):
    vault = FlakyVault()
    state, hub, _ = wg_group(tmp_path, monkeypatch, vault=vault)
    state.keys['cameraPassword'] = {'gens': [], 'cams': {'cam-1': [{'pw': 'x' * 20, 'at': 1}]}}
    state.save()
    before = json.loads(json.dumps(state.keys))
    vault.fails = True
    return vault, before, GroupServerState(tmp_path / 'g.json', vault=vault)


def test_a_failed_read_of_the_vault_is_never_saved_over_the_good_keys(tmp_path, monkeypatch):
    vault, before, again = restarted_while_the_vault_fails(tmp_path, monkeypatch)
    sealed = again.sealed.path.read_bytes()
    assert not again.ready
    again.save()
    vault.fails = False  # it answers again just before the next save
    again.sealed._retry_at = 0
    again.save()
    vault_ok = GroupServerState(tmp_path / 'g.json', vault=vault)
    assert vault_ok.keys['wgSecret'] == before['wgSecret'] and vault_ok.keys['pilots'] == before['pilots']
    assert vault_ok.keys['cameraPassword'] == before['cameraPassword']
    assert sealed and vault_ok.ready


def test_the_group_comes_back_by_itself_once_the_vault_answers(tmp_path, monkeypatch):
    vault, before, again = restarted_while_the_vault_fails(tmp_path, monkeypatch)
    assert not again.ready
    vault.fails = False
    again.sealed._retry_at = 0
    assert again.ready and again.keys['wgSecret'] == before['wgSecret']


def test_while_the_keys_are_unread_no_new_group_and_no_new_camera_password_is_made(tmp_path, monkeypatch):
    vault, before, again = restarted_while_the_vault_fails(tmp_path, monkeypatch)
    assert again.create('Інша', {'callsign': 'Сокіл', 'email': 's@x.com'}, 'sokil-pass') != ''
    code, body = again.camera_password(again.node_id, propose={'cam-1': [{'pw': 'y' * 20, 'at': 2}]})
    assert (code, body) == (503, {'error': 'vault'})
    vault.fails = False
    again.sealed._retry_at = 0
    assert again.ready and again.keys['cameraPassword'] == before['cameraPassword']


def test_a_removed_pilot_or_a_deleted_group_is_not_brought_back_by_the_late_read(tmp_path, monkeypatch):
    vault, before, again = restarted_while_the_vault_fails(tmp_path, monkeypatch)
    again.data['pilots'].pop('s@x.com')
    again.delete_group()
    vault.fails = False
    again.sealed._retry_at = 0
    again.save()
    kept = GroupServerState(tmp_path / 'g.json', vault=vault).keys
    assert 'wgSecret' not in kept and 's@x.com' not in kept['pilots']


def test_a_damaged_keys_file_is_read_from_its_copy_and_without_one_is_kept_aside(tmp_path, monkeypatch):
    import json_store

    vault = FakeVault()
    state, _, _ = wg_group(tmp_path, monkeypatch, vault=vault)
    secret, path = secret_of(state), state.sealed.path
    assert json_store.settle()
    path.write_bytes(b'\0' * 80)
    assert GroupServerState(tmp_path / 'g.json', vault=vault).keys['wgSecret'] == secret
    assert json_store.settle()
    json_store.copy_path(path).unlink()
    path.write_bytes(b'\0' * 80)
    lost = GroupServerState(tmp_path / 'g.json', vault=vault)
    assert not lost.ready
    lost.save()
    assert [p.read_bytes() for p in path.parent.glob(path.name + '.damaged-*')][-1] == b'\0' * 80
