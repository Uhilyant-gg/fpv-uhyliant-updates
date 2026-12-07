import json
import threading

import pytest

import invite_code
import zerotier_local as zt
from group_client import GroupJoin
from group_server import GroupServerState, make_handler, sender_node
from http.server import ThreadingHTTPServer

NODE = 'aabbccddee'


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


class FakeController:
    """The local ZeroTier service with its network controller."""

    def __init__(self):
        self.networks = {}
        self.joined = set()
        self.counter = 0

    def call(self, method, path, body=None, timeout=2):
        parts = path.strip('/').split('/')
        self.timeouts = getattr(self, 'timeouts', []) + [timeout]
        fail = getattr(self, 'fail', None)  # (path part, times): ZeroTier too slow to answer
        hit = fail and (path.startswith(fail[0][1:]) if fail[0].startswith('^') else fail[0] in path)
        if hit and fail[1] > 0:
            self.fail = (fail[0], fail[1] - 1)
            raise OSError('timed out')
        if parts[0] == 'controller' and len(parts) == 2 and method == 'GET':
            return list(self.networks)
        if parts[0] == 'controller' and len(parts) == 3 and method == 'GET':
            if parts[2] not in self.networks:
                raise OSError('404')
            return {'id': parts[2], 'name': self.networks[parts[2]]['config']['name']}
        if parts[0] == 'controller' and len(parts) == 3 and method == 'DELETE':
            self.networks.pop(parts[2])
            return {}
        if parts[0] == 'network' and method == 'DELETE':
            self.joined.discard(parts[1])
            return {}
        if path == '/status':
            return {'address': NODE, 'online': True}
        if path == '/controller':
            if getattr(self, 'no_controller', False):
                raise OSError('404')
            return {'controller': True}
        if parts[0] == 'controller' and len(parts) == 3 and method == 'POST':
            self.counter += 1
            nwid = NODE + f'{self.counter:06x}'
            self.networks[nwid] = {'config': body, 'members': {}}
            return {'id': nwid}
        if parts[0] == 'controller' and parts[3:4] == ['member'] and len(parts) == 4:
            return {m: 1 for m in self.networks[parts[2]]['members']}
        if parts[0] == 'controller' and len(parts) == 5:
            members = self.networks[parts[2]]['members']
            if method == 'POST':
                members.setdefault(parts[4], {}).update(body)
            return members.get(parts[4], {})
        if parts[0] == 'network' and method == 'POST':
            self.joined.add(parts[1])
            return {}
        raise OSError(path)

    def snapshot(self):
        return {'service': 'ok', 'nodeId': NODE, 'networks': {n: {'status': 'OK'} for n in self.joined}}

    def join(self, network):
        self.joined.add(network)
        return True

    def leave(self, network):
        self.joined.discard(network)
        return True


def test_a_slow_zerotier_is_waited_for_and_a_failed_try_is_finished_not_repeated(tmp_path):
    # Owner, «Тести 2.0.49»: every try broke on the lobby (2 s limit) and left a new pair of networks.
    ctl = FakeController()
    naps = []
    state = GroupServerState(tmp_path / 'g.json', ctl, vault=FakeVault(), sleep=naps.append)
    ctl.fail = ('/member/', 2)  # two slow answers: waited for, tried again
    assert state.create('Протидія', {'email': 'a@x.com'}) == ''
    assert naps == [1, 2] and 15 in ctl.timeouts and len(ctl.networks) == 2
    # A try that still fails keeps its pair; the next try finishes that pair.
    ctl2 = FakeController()
    state2 = GroupServerState(tmp_path / 'g2.json', ctl2, vault=FakeVault(), sleep=naps.append)
    ctl2.fail = ('^/network/', 9)
    assert state2.create('Протидія', {'email': 'a@x.com'}) != ''
    assert 'join' in state2.last_problem and len(ctl2.networks) == 2
    ctl2.fail = None
    assert state2.create('Протидія', {'email': 'a@x.com'}) == ''
    assert len(ctl2.networks) == 2 and set(ctl2.networks) == {state2.data['mainNetwork'], state2.data['lobbyNetwork']}
    assert 'pending' not in state2.data


def test_empty_networks_of_failed_tries_are_taken_away(tmp_path):
    ctl = FakeController()
    for name in ('Протидія', 'протидія лобі', 'Протидія лобі', 'Інша'):
        ctl.counter += 1
        ctl.networks[NODE + f'{ctl.counter:06x}'] = {'config': {'name': name}, 'members': {NODE: {}}}
    ctl.counter += 1
    busy = NODE + f'{ctl.counter:06x}'
    ctl.networks[busy] = {'config': {'name': 'Протидія'}, 'members': {NODE: {}, '1122334455': {}}}
    ctl.counter += 1
    saved = NODE + f'{ctl.counter:06x}'
    ctl.networks[saved] = {'config': {'name': 'Протидія лобі'}, 'members': {}}
    (tmp_path / 'other-group.json').write_text('{"mainNetwork": "%s"}' % saved, encoding='utf-8')
    state = GroupServerState(tmp_path / 'g.json', ctl, vault=FakeVault(), sleep=lambda s: None)
    assert state.create('Протидія', {'email': 'a@x.com'}) == ''
    names = sorted(n['config']['name'] for n in ctl.networks.values())
    assert names == ['Інша', 'Протидія', 'Протидія', 'Протидія лобі', 'Протидія лобі'], names
    assert busy in ctl.networks and saved in ctl.networks, 'someone else in it / another saved group: kept'


def test_deleting_the_group_deletes_its_networks_in_zerotier(tmp_path):
    ctl = FakeController()
    state = GroupServerState(tmp_path / 'g.json', ctl, vault=FakeVault(), sleep=lambda s: None)
    assert state.create('Протидія', {'email': 'a@x.com'}) == ''
    ctl.counter += 1
    foreign = 'aaaaaaaaaa' + f'{ctl.counter:06x}'
    state.data['pending'] = {'main': foreign}  # never another controller's network
    ctl.networks[foreign] = {'config': {'name': 'x'}, 'members': {}}
    ctl.joined.add(foreign)
    assert len(state.delete_networks()) == 3
    assert list(ctl.networks) == [foreign] and ctl.joined == set()
    assert not state.ready and 'mainNetwork' not in json.loads((tmp_path / 'g.json').read_text(encoding='utf-8'))


def test_sender_is_known_only_inside_the_group_networks():
    nwid = NODE + '000001'
    assert sender_node(zt.rfc4193_address(nwid, '1122334455'), nwid) == '1122334455'
    assert sender_node('fd00::1', nwid) == ''
    assert sender_node('192.168.1.5', nwid) == ''


def test_server_creates_its_networks_and_approves_a_station(tmp_path):
    ctl = FakeController()
    vault = FakeVault()
    state = GroupServerState(tmp_path / 'g.json', ctl, clock=lambda: 100, vault=vault)
    assert state.create('Група Схід', {'callsign': 'Сокіл', 'email': 's@x.com'}) == ''
    main, lobby = state.data['mainNetwork'], state.data['lobbyNetwork']
    assert ctl.networks[main]['config']['private'] is True
    assert {main, lobby} <= ctl.joined, 'the owner station is in both networks'
    assert ctl.networks[main]['members'][NODE]['authorized']
    assert invite_code.parse(state.invite()) == (lobby, state.keys['secret'])

    ctl.networks[lobby]['members']['1122334455'] = {'authorized': False}
    assert state.admit_lobby() == 1 and ctl.networks[lobby]['members']['1122334455']['authorized']

    assert state.request('1122334455', {'secret': 'WRONG1', 'callsign': 'Орел'})[0] == 403
    assert (
        state.request(
            '1122334455', {'secret': state.keys['secret'], 'callsign': 'Орел', 'email': 'o@x', 'password': 'short'}
        )[0]
        == 400
    )
    code, body = state.request(
        '1122334455', {'secret': state.keys['secret'], 'callsign': 'Орел', 'email': 'o@x', 'password': 'orel-pass-1'}
    )
    assert code == 200 and body['status'] == 'pending'
    rid = body['requestId']
    assert (
        state.request('1122334455', {'secret': state.keys['secret'], 'callsign': 'Орел', 'password': 'orel-pass-1'})[1][
            'requestId'
        ]
        == rid
    )
    assert state.request_status('9999999999', rid)[0] == 404, 'only the asking station sees its request'
    assert [r['callsign'] for r in state.pending()] == ['Орел']
    assert state.decide(rid, True)
    assert ctl.networks[main]['members']['1122334455'] == {'authorized': True, 'name': 'Орел'}
    assert 'hash' not in state.data['requests'][rid], 'the password hash moves to the pilot'
    assert state.request_status('1122334455', rid)[1]['mainNetwork'] == main
    assert [m['callsign'] for m in state.members()] == ['Сокіл', 'Орел']
    assert state.remove('1122334455') and not ctl.networks[main]['members']['1122334455']['authorized']
    assert not state.remove(NODE), 'the owner cannot be removed'
    again = GroupServerState(tmp_path / 'g.json', ctl, vault=vault)
    assert again.ready and again.invite() == state.invite()
    plain = (tmp_path / 'g.json').read_text(encoding='utf-8')
    assert state.keys['secret'] not in plain and '"hash"' not in plain and '"salt"' not in plain
    sealed = (tmp_path / 'g.json.keys').read_bytes()
    assert state.keys['secret'].encode() not in sealed, 'the secrets file is encrypted'
    assert GroupServerState(tmp_path / 'g.json', ctl).invite() == '', 'without the vault key nothing is readable'
    assert GroupServerState(tmp_path / 'g.json', ctl).request('1122334455', {'secret': ''})[0] == 403


class FakeLocal:
    def __init__(self):
        self.joined, self.left = [], []

    def join(self, network):
        self.joined.append(network)
        return True

    def leave(self, network):
        self.left.append(network)
        return True

    def snapshot(self):
        return {'networks': {n: {'status': 'OK'} for n in self.joined}}


def test_a_station_joins_through_the_lobby_and_waits_for_approval(tmp_path):
    ctl = FakeController()
    state = GroupServerState(tmp_path / 'g.json', ctl)
    state.create('Група', {'callsign': 'Сокіл'})
    handler = make_handler(state, lambda address: '1122334455' if address in ('::1', '127.0.0.1') else '')
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    import group_client

    def http(method, url, body=None):
        path = url.split(']:', 1)[1].split('/', 1)[1]
        return group_client.http_json(method, f'http://127.0.0.1:{port}/' + path, body)

    reports = []
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        pending = state.pending()
        if pending:
            state.decide(pending[0]['requestId'], True)

    local = FakeLocal()
    join = GroupJoin(local, http=http, sleep=sleep)
    result = join.run(
        state.invite(),
        {'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1'},
        lambda *a: reports.append(a[0]),
    )
    server.shutdown()
    assert result['status'] == 'approved' and result['mainNetwork'] == state.data['mainNetwork']
    assert result['serverOwner'] == 'Сокіл', 'the joined station learns who owns the server'
    assert local.joined == [state.data['lobbyNetwork'], state.data['mainNetwork']]
    assert local.left == [state.data['lobbyNetwork']]
    assert reports == ['joining', 'waiting', 'approved']


def test_a_wrong_code_is_refused_at_once():
    reports = []
    assert GroupJoin(FakeLocal()).run('ABCDE-FGHJK', {}, lambda *a: reports.append(a))['status'] == 'failed'
    assert 'неправильний' in reports[0][1]


@pytest.mark.parametrize('payload', [b'[]', b'not json'])
def test_the_api_refuses_bad_bodies(tmp_path, payload):
    import urllib.request

    state = GroupServerState(tmp_path / 'g.json', FakeController())
    state.create('Г', {'callsign': 'С'})
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(state, lambda a: '1122334455'))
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


def test_a_pilot_signs_in_on_another_pc_with_the_password(tmp_path):
    ctl = FakeController()
    state = GroupServerState(tmp_path / 'g.json', ctl)
    state.create('Група', {'callsign': 'Сокіл', 'email': 'S@x.com'}, 'sokil-pass')
    secret = state.keys['secret']
    assert state.request('2222222222', {'secret': secret, 'email': 's@x.com', 'password': 'wrong-pass'}) == (
        403,
        {'error': 'password'},
    )
    code, body = state.request(
        '2222222222', {'secret': secret, 'email': 's@x.com', 'password': 'sokil-pass', 'stationName': 'Ноутбук'}
    )
    assert code == 200 and body['status'] == 'approved', 'no approval needed for a pilot of the group'
    assert body['serverOwner'] == 'Сокіл'
    assert ctl.networks[state.data['mainNetwork']]['members']['2222222222']['authorized']
    assert [p['stations'] for p in state.pilots()] == [2]
    temporary = state.reset_password('s@x.com')
    assert (
        temporary
        and state.request('3333333333', {'secret': secret, 'email': 's@x.com', 'password': temporary})[0] == 200
    )
    assert state.change_password('3333333333', temporary, 'new-password')[0] == 200
    assert state.request('4444444444', {'secret': secret, 'email': 's@x.com', 'password': 'new-password'})[0] == 200


def test_settings_newer_side_wins_and_pilots_can_be_removed(tmp_path):
    ctl = FakeController()
    state = GroupServerState(tmp_path / 'g.json', ctl)
    state.create('Група', {'callsign': 'Сокіл', 'email': 's@x.com'}, 'sokil-pass')
    code, body = state.request(
        '1122334455',
        {'secret': state.keys['secret'], 'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1'},
    )
    state.decide(body['requestId'], True)
    assert state.put_settings('1122334455', 'me', {'files': {'osd-presets.json': '{}'}, 'at': 10})[0] == 200
    assert state.put_settings('1122334455', 'me', {'files': {'osd-presets.json': 'old'}, 'at': 5})[1]['kept'] == 'newer'
    assert state.settings('1122334455', 'me')[1]['files'] == {'osd-presets.json': '{}'}
    assert state.settings(state.node_id, 'me')[1]['files'] == {}, 'personal settings are per pilot'
    state.put_settings(state.node_id, 'group', {'files': {'presets.json': '[1]'}, 'at': 3})
    assert state.settings('1122334455', 'group')[1]['files'] == {'presets.json': '[1]'}, 'group settings are shared'
    assert not state.remove_pilot('s@x.com'), 'the owner stays'
    assert state.remove_pilot('o@x.com') and state.member('1122334455') is None
    assert not ctl.networks[state.data['mainNetwork']]['members']['1122334455']['authorized']


def test_the_server_moves_to_another_station(tmp_path):
    ctl = FakeController()
    old = GroupServerState(tmp_path / 'old.json', ctl)
    old.create('Група', {'callsign': 'Сокіл', 'email': 's@x.com'}, 'sokil-pass')
    code, body = old.request(
        '1122334455', {'secret': old.keys['secret'], 'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1'}
    )
    old.decide(body['requestId'], True)
    old.put_camera('1122334455', {'id': 'c1', 'name': 'Кам', 'links': {'ztNode': '5566778899'}, 'updatedAt': 1})
    assert old.transfer_state('1122334455')[0] == 403, 'not offered yet'
    assert old.offer_transfer('1122334455') and not old.offer_transfer(old.node_id)
    code, imported = old.transfer_state('1122334455')
    assert code == 200 and imported['cameraNodes'] == ['5566778899']
    new = GroupServerState(tmp_path / 'new.json', ctl)
    assert new.create('', {'callsign': 'Орел', 'email': 'o@x.com'}, '', imported) == ''
    main = new.data['mainNetwork']
    for node in (old.node_id, '1122334455', '5566778899'):
        assert ctl.networks[main]['members'][node]['authorized'], node
    assert (
        new.request('7777777777', {'secret': new.keys['secret'], 'email': 's@x.com', 'password': 'sokil-pass'})[0]
        == 200
    ), 'pilots and passwords moved'
    assert [c['id'] for c in new.cameras()] == ['c1']
    assert old.transfer_done('1122334455', {'mainNetwork': main, 'serverNode': new.node_id})[0] == 200
    assert old.moved_to()['mainNetwork'] == main


def _group_with_pilot(tmp_path, now=None):
    ctl = FakeController()
    state = GroupServerState(tmp_path / 'g.json', ctl, clock=(lambda: now[0]) if now else __import__('time').time)
    state.create('Група', {'callsign': 'Сокіл', 'email': 's@x.com'}, 'sokil-pass')
    return state


def test_password_checks_run_outside_the_lock_and_wrong_guesses_wait(tmp_path, monkeypatch):
    import group_server

    now = [1000]
    state = _group_with_pilot(tmp_path, now)
    secret = state.keys['secret']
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
    wrong = {'secret': secret, 'email': 's@x.com', 'password': 'wrong-pass'}
    assert state.request('2222222222', wrong)[0] == 403
    assert held == [True], 'the lock was free while the password was checked'
    for _ in range(group_server.FREE_TRIES - 1):
        assert state.request('2222222222', wrong)[0] == 403
    assert state.request('3333333333', dict(wrong, password='sokil-pass'))[1] == {'error': 'wait'}, 'per e-mail'
    now[0] += group_server.FIRST_WAIT + 1
    assert state.request('3333333333', dict(wrong, password='sokil-pass'))[0] == 200


def test_only_the_owner_writes_the_group_settings_and_files_are_never_cut(tmp_path):
    state = _group_with_pilot(tmp_path)
    code, body = state.request(
        '1122334455',
        {'secret': state.keys['secret'], 'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1'},
    )
    state.decide(body['requestId'], True)
    assert state.put_settings('1122334455', 'group', {'files': {'presets.json': '{}'}, 'at': 5})[0] == 403
    assert state.settings(state.node_id, 'group')[1]['files'] == {}
    big = 'x' * 200_001
    assert state.put_settings('1122334455', 'me', {'files': {'osd-presets.json': big}, 'at': 5})[0] == 413
    assert state.put_settings(state.node_id, 'group', {'files': {'presets.json': '{}'}, 'at': 5})[0] == 200


def test_a_vault_that_fails_to_answer_never_replaces_the_stored_key(tmp_path):
    vault = FakeVault()
    state = GroupServerState(tmp_path / 'g.json', FakeController(), vault=vault)
    state.create('Група', {'callsign': 'Сокіл', 'email': 's@x.com'}, 'sokil-pass')
    stored = dict(vault.items)
    secret = state.keys['secret']

    def broken(key):
        raise OSError('Credential Manager busy')

    vault.get = broken
    state.new_code()
    assert vault.items == stored, 'the key is kept'
    vault.get = lambda key: vault.items.get(key)
    again = GroupServerState(tmp_path / 'g.json', FakeController(), vault=vault)
    assert again.keys['secret'] == secret, 'the sealed file still opens with the stored key'


def test_whole_settings_files_fit_through_the_api(tmp_path):
    import urllib.request

    import group_server

    state = _group_with_pilot(tmp_path)
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(state, lambda a: NODE, lambda a: NODE))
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
    assert code == 200 and state.settings(NODE, 'me')[1]['files']['osd-presets.json'] == content


def test_a_zerotier_without_the_controller_is_named(tmp_path):
    from group_server import NO_CONTROLLER

    ctl = FakeController()
    ctl.no_controller = True
    state = GroupServerState(tmp_path / 'g.json', ctl, clock=lambda: 100, vault=FakeVault())
    assert state.create('Група', {'callsign': 'Сокіл', 'email': 's@x.com'}) == NO_CONTROLLER
    assert ctl.networks == {}


# --- a WireGuard group (owner, 2026-12-07): no ZeroTier, this PC is the hub ------------------------------------------
def wg_group(tmp_path, monkeypatch):
    import group_server
    import test_wireguard_hub as twh

    backend = twh.FakeBackend()
    hub = twh.hub(tmp_path, backend)
    hub.checkReach()
    monkeypatch.setattr(group_server, 'WIREGUARD_HUB', hub)
    ctl = FakeController()
    state = GroupServerState(tmp_path / 'g.json', ctl, vault=FakeVault())
    assert state.create_wireguard('Група', {'callsign': 'Сокіл', 'email': 's@x.com'}, 'sokil-pass') == ''
    return state, hub, backend, ctl


def test_a_wireguard_group_needs_no_zerotier_and_its_code_carries_the_hub(tmp_path, monkeypatch):
    import test_wireguard_hub as twh

    state, hub, backend, ctl = wg_group(tmp_path, monkeypatch)
    assert state.ready and state.wireguard and ctl.networks == {} and ctl.joined == set(), 'nothing of ZeroTier'
    code = state.invite()
    info = invite_code.parse_wireguard(code)
    assert info['hubKey'] == twh.HUB and info['endpoints'] == ['203.0.113.5:51847', '192.168.1.10:51847']
    lobby_public = invite_code.lobby_keys(info['secret'])[1]
    assert backend.requests[-1].endswith(f'lobby {lobby_public}\n'), 'whoever has the code may enter the lobby'
    assert state.members()[0]['role'] == 'owner' and state.members()[0]['wgAddress'] == '10.47.0.1'
    # kept across a restart (the secret sealed with the vault)
    again = GroupServerState(tmp_path / 'g.json', ctl, vault=state.sealed.vault)
    assert again.ready and again.invite() == code
    state.new_code()
    assert state.invite() != code


def test_a_station_joins_a_wireguard_group_through_the_lobby(tmp_path, monkeypatch):
    import group_server
    import test_wireguard_hub as twh

    state, hub, backend, _ = wg_group(tmp_path, monkeypatch)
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
    # the ZeroTier-only calls are refused in a WireGuard group
    assert state.authorize_camera(state.node_id, '1122334455')[0] == 400
    assert not state.offer_transfer(group_server.wg_node(twh.key(6)))
    # deleting the group: the lobby and its stations come off the hub, the station's own cameras stay
    hub.camera_config('cam-a', twh.key(1), ['203.0.113.5:51847'])
    assert state.delete_networks() == [] and not state.ready
    assert backend.requests[-1] == f'peer {twh.key(1)} 10.47.1.0\n'


def test_wireguard_join_end_to_end(tmp_path, monkeypatch):
    import group_server
    import test_wireguard_hub as twh
    from group_client import WireGuardJoin

    state, hub, backend, _ = wg_group(tmp_path, monkeypatch)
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


def test_a_zerotier_group_moves_to_wireguard_and_back(tmp_path, monkeypatch):
    import group_server
    import test_wireguard_hub as twh

    backend = twh.FakeBackend()
    hub = twh.hub(tmp_path, backend)
    hub.checkReach()
    monkeypatch.setattr(group_server, 'WIREGUARD_HUB', hub)
    ctl = FakeController()
    state = GroupServerState(tmp_path / 'g.json', ctl, vault=FakeVault())
    assert state.create('Група', {'callsign': 'Сокіл', 'email': 's@x.com'}, 'sokil-pass') == ''
    rid = state.request(
        '1122334455',
        {'secret': state.keys['secret'], 'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1'},
    )[1]['requestId']
    assert state.decide(rid, True)
    old_main = state.data['mainNetwork']
    # to WireGuard: the hub takes the group, ZeroTier stays while a station has not moved
    assert state.switch_to_wireguard() == ''
    assert state.wireguard and state.ready and invite_code.is_wireguard(state.invite())
    assert state.network_answer()['network'] == 'wireguard' and state.unmoved() == ['1122334455']
    assert not state.switch_cleanup() and state.data['mainNetwork'] == old_main
    zt_addr = zt.rfc4193_address(old_main, '1122334455')
    assert group_server.member_resolver(state)(zt_addr) == '1122334455', 'the old way still works meanwhile'
    code, answer = state.wireguard_station('1122334455', twh.key(7))  # the station asks over ZeroTier
    assert code == 200 and answer['address'] == '10.47.0.2'
    assert group_server.member_resolver(state)('10.47.0.2') == '1122334455'
    assert state.unmoved() == [] and state.switch_cleanup()
    assert 'mainNetwork' not in state.data and ctl.networks == {}, 'no ZeroTier left'
    assert group_server.member_resolver(state)('10.47.0.2') == '1122334455'
    # and back to ZeroTier: new networks, the station tells its ZeroTier node over the hub
    assert state.switch_to_zerotier() == ''
    assert not state.wireguard and state.data['mainNetwork'] and len(ctl.networks) == 2
    assert state.network_answer() == {
        'network': 'zerotier',
        'mainNetwork': state.data['mainNetwork'],
        'serverNode': NODE,
    }
    assert group_server.member_resolver(state)('10.47.0.2') == '1122334455', 'the hub still serves it meanwhile'
    assert state.unmoved() == ['1122334455'] and not state.switch_cleanup()
    code, answer = state.zt_member('1122334455', '5544332211')
    assert code == 200 and answer['serverNode'] == NODE
    new_addr = zt.rfc4193_address(state.data['mainNetwork'], '5544332211')
    assert group_server.member_resolver(state)(new_addr) == '1122334455'
    assert ctl.networks[state.data['mainNetwork']]['members']['5544332211']['authorized']
    assert state.switch_cleanup() and 'wgSecret' not in state.keys and 'lobby' not in backend.requests[-1]
    assert group_server.member_resolver(state)('10.47.0.2') == ''


def test_a_wireguard_group_moves_to_zerotier(tmp_path, monkeypatch):
    import group_server
    import test_wireguard_hub as twh

    state, hub, backend, ctl = wg_group(tmp_path, monkeypatch)
    secret = invite_code.parse_wireguard(state.invite())['secret']
    body = {'secret': secret, 'callsign': 'Орел', 'email': 'o@x.com', 'password': 'orel-pass-1', 'wgKey': twh.key(5)}
    state.decide(state.request(group_server.LOBBY, body)[1]['requestId'], True)
    member = group_server.wg_node(twh.key(5))
    assert state.switch_to_zerotier() == ''
    assert state.zt_server_node() == NODE and state.node_id != NODE, 'the group keeps its own id'
    assert state.unmoved() == [member]
    assert state.zt_member(member, '5544332211')[0] == 200
    assert state.switch_cleanup()
    addr = zt.rfc4193_address(state.data['mainNetwork'], '5544332211')
    assert group_server.member_resolver(state)(addr) == member
    assert state.remove(member)
    assert not ctl.networks[state.data['mainNetwork']]['members']['5544332211']['authorized']
