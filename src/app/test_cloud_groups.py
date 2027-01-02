import time

import pytest

import cloud_api
import cloud_groups
import test_wireguard_hub as twh
from cloud_groups import CloudGroup, CloudJoin, GroupClient, hub_plan, member_wg, norm_code
from group_server import wg_node
from test_group_server import wg_group

CODE = 'UH-ABCD-EFGH-JKLM'


def test_a_cloud_code_is_read_however_it_was_typed():
    assert norm_code('uh-abcd-efgh-jklm') == CODE
    assert norm_code(' ABCD EFGH JKLM ') == CODE
    assert norm_code('UHABCDEFGHJKLM') == CODE
    assert norm_code('UH-ABCD-EFGH-JKL') == ''
    assert norm_code('uh23 4567 89ab') == norm_code('UH-UH23-4567-89AB') == 'UH-UH23-4567-89AB', 'its own first letters'
    assert norm_code('UH-ABCD-EFGH-JKL1') == '', '1 is not in the alphabet'
    assert not cloud_groups.is_cloud_code('W' + 'A' * 40)


def station(n, address=''):
    return {'node': wg_node(twh.key(n)), 'wgKey': twh.key(n), 'name': 'ПК %d' % n, 'wgAddress': address}


def a_group(*stations, gen=1, hub_node='0000000009', role='owner'):
    members = [{'id': 'o' * 32, 'callsign': 'Сокіл', 'email': 's@x.com', 'role': 'owner', 'stations': []}]
    for i, s in enumerate(stations):
        members.append(
            {'id': str(i) * 32, 'callsign': 'Пілот%d' % i, 'email': 'p%d@x.com' % i, 'role': 'pilot', 'stations': [s]}
        )
    return {
        'id': 'g' * 32,
        'name': 'Альфа',
        'role': role,
        'me': 'o' * 32,
        'members': members,
        'requests': [],
        'code': CODE,
        'hub': {'node': hub_node, 'key': twh.HUB, 'endpoints': ['203.0.113.5:51847']},
        'passwordGen': gen,
    }


def test_the_hub_plan_adds_removes_and_never_touches_a_station_in_flight():
    one, two = station(1), station(2)
    plan = hub_plan(a_group(one, two), {})
    assert [a[0] for a in plan['add']] == sorted([one['node'], two['node']])
    on_hub = {
        one['node']: {'wgKey': one['wgKey'], 'wgAddress': '10.47.0.2', 'callsign': 'Пілот0'},
        'ffffffffff': {'wgKey': twh.key(5), 'wgAddress': '10.47.0.3', 'callsign': 'X'},
    }
    plan = hub_plan(a_group(one), on_hub)
    assert plan['add'] == [] and plan['remove'] == ['ffffffffff'] and plan['wait'] == []
    plan = hub_plan(a_group(one), on_hub, flying={'ffffffffff'})
    assert plan['remove'] == [] and plan['wait'] == ['ffffffffff'], 'a station in flight waits until it lands'
    # A member without a station on this hub left: the cameras still get a new password.
    assert hub_plan(a_group(one, gen=3), {one['node']: on_hub[one['node']]}, applied_gen=2)['rotate']
    assert not hub_plan(a_group(one, gen=3), {one['node']: on_hub[one['node']]}, applied_gen=0)['rotate']


def test_a_member_station_gets_the_hub_only_with_its_address():
    one = station(1)
    assert member_wg(a_group(one), one['node']) is None
    wg = member_wg(a_group(station(1, '10.47.0.4')), one['node'])
    assert wg == {
        'address': '10.47.0.4',
        'hubKey': twh.HUB,
        'endpoints': ['203.0.113.5:51847'],
        'endpoint': '203.0.113.5:51847',
    }


class FakeClient:
    """The cloud's group service of the tests: answers what it is given, remembers what it was asked."""

    def __init__(self, group=None):
        self.group = group
        self.calls = []
        self.reads = []  # (status, answer) to give before the group (a join waiting)

    def read(self, session, gid, since=-1):
        self.calls.append(('read', gid))
        if self.reads:
            state = self.reads.pop(0)
            error = cloud_api.CloudError('not found')
            error.answer = {'state': state}
            raise error
        return 7, dict(self.group)

    def act(self, session, gid, action, body=None):
        self.calls.append((action, body))
        if action == 'code' and self.group:
            self.group['code'] = 'UH-2222-3333-4444'
        return {'version': 8, 'code': 'UH-2222-3333-4444'}

    def join(self, session, code, callsign, station=None):
        self.calls.append(('join', code, station))
        return {'id': 'g' * 32, 'state': 'pending'}

    def create(self, session, name, callsign):
        self.calls.append(('create', name))
        return {'id': 'g' * 32, 'code': CODE, 'version': 1}


def cloud(tmp_path, client, idle=lambda: True):
    return CloudGroup('https://m', lambda: cloud_api.Session('s@x.com', 't'), tmp_path / 'cg.json', idle, False, client)


def test_the_hub_follows_the_cloud_group_on_the_ground_only(tmp_path, monkeypatch):
    state, hub, _ = wg_group(tmp_path, monkeypatch)
    one = station(1)
    client = FakeClient(a_group(one, hub_node=state.node_id))
    ground = {'idle': False}
    group = cloud(tmp_path, client, idle=lambda: ground['idle'])
    group.link('g' * 32, (state, hub))
    assert state.station_nodes() == {}, 'in flight the hub changes nothing'
    ground['idle'] = True
    group.refresh()
    on_hub = state.station_nodes()
    assert list(on_hub) == [one['node']] and on_hub[one['node']]['wgAddress'].startswith('10.47.0.')
    hub_call = next(c for c in client.calls if c[0] == 'hub')[1]
    assert hub_call['key'] == hub.hub_key() and hub_call['addresses'] == {one['node']: on_hub[one['node']]['wgAddress']}
    assert [p['callsign'] for p in group.pilots()] == ['Сокіл', 'Пілот0'] and group.owner
    client.group = a_group(one, hub_node=state.node_id)
    client.group['hub']['account'] = 'o' * 32
    group.refresh()
    assert [p['stations'] for p in group.pilots()] == [
        1,
        1,
    ], 'the server station counts too (bench 2.1.46: «станцій: 0»)'

    # The pilot is removed in the cloud while his station flies: it keeps its place until it lands.
    state.data.setdefault('flights', {})['cam'] = {'node': one['node'], 'callsign': 'Пілот0', 'until': 10**12}
    client.group = a_group(hub_node=state.node_id, gen=2)
    group.refresh()
    assert one['node'] in state.station_nodes()
    assert group._entry()['appliedGen'] == 1, 'the cameras keep their password while he flies'
    state.data['flights'].clear()
    group.refresh()
    assert state.station_nodes() == {}
    assert group._entry()['appliedGen'] == 2


def test_an_empty_answer_never_empties_the_hub(tmp_path, monkeypatch):
    state, hub, _ = wg_group(tmp_path, monkeypatch)
    one = station(1)
    state.admit_station(one['node'], {'callsign': 'P', 'email': 'p@x.com'}, 'ПК', one['wgKey'])
    group = cloud(tmp_path, FakeClient({'id': 'g' * 32}))
    group.link('g' * 32, (state, hub))
    assert one['node'] in state.station_nodes()


class FakeHub:
    def __init__(self):
        self.connected = None

    def ensure_ready(self):
        return True

    def own_key(self):
        return twh.key(3)

    def connect_group(self, wg):
        self.connected = wg
        return True


def test_joining_by_a_cloud_code_waits_for_the_approval_and_the_address(tmp_path):
    me = station(3)
    client = FakeClient(a_group(dict(me), role='pilot'))
    client.reads = ['pending', 'pending']
    hub = FakeHub()
    reports = []
    join = CloudJoin(hub, client, lambda: cloud_api.Session('p@x.com', 't'), sleep=lambda s: None)
    # Approved, but the hub has not given the address yet: it waits; then it has one.
    real_read = client.read
    answers = iter([None, '10.47.0.6'])

    def read(session, gid, since=-1):
        version, group = real_read(session, gid, since)
        address = next(answers, '10.47.0.6')
        if address:
            group['members'][1]['stations'] = [dict(me, wgAddress=address)]
        return version, group

    client.read = read
    result = join.run('uh abcd efgh jklm', {'callsign': 'Пілот0', 'stationName': 'ПК 3'}, lambda *a: reports.append(a))
    assert client.calls[0] == ('join', CODE, {'node': me['node'], 'wgKey': me['wgKey'], 'name': 'ПК 3'})
    assert result['status'] == 'approved' and result['cloudGroup'] == 'g' * 32 and result['serverOwner'] == 'Сокіл'
    assert hub.connected['address'] == '10.47.0.6'
    assert [r[0] for r in reports][-1] == 'approved'


def test_a_declined_cloud_request_is_said(tmp_path):
    client = FakeClient()
    client.reads = ['declined']
    join = CloudJoin(FakeHub(), client, lambda: cloud_api.Session('p@x.com', 't'), sleep=lambda s: None)
    assert join.run(CODE, {}, lambda *a: None)['status'] == 'declined'
    assert CloudJoin(FakeHub(), client, lambda: None).run(CODE, {}, lambda *a: None)['status'] == 'failed'


def test_the_group_window_uses_the_cloud_when_linked(tmp_path, monkeypatch):
    from account import AccountRuntime
    from test_group_runtime import wg_runtime

    account = AccountRuntime(tmp_path / 'accounts.json')
    runtime, hub = wg_runtime(tmp_path, monkeypatch, account)
    group = a_group(station(1))
    group['requests'] = [{'id': 'r' * 32, 'callsign': 'Орел', 'email': 'o@x.com', 'station': {'name': 'Ноут'}}]
    client = FakeClient(group)
    runtime.cloud = cloud(tmp_path, client)
    runtime.start()
    assert account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Альфа') == ''
    runtime.setUp(account.lastCreatedId, 'sokil-pass')
    assert ('create', 'Альфа') in client.calls, 'the hub station makes its cloud group by itself'
    assert account.server_info()['cloudGroup'] == 'g' * 32
    assert runtime.inCloud and runtime.cloudRole == 'owner' and runtime.canManage
    assert runtime.inviteCode == CODE
    assert [r['callsign'] for r in runtime.requests] == ['Орел']
    runtime.approve('r' * 32)
    assert ('decide', {'account': 'r' * 32, 'approve': True}) in client.calls
    assert not hasattr(runtime, 'setRole'), 'no roles: the owner and the members'
    runtime.handOver('0' * 32)
    runtime.allowStation('abcdef0123', True)
    assert ('allow', {'node': 'abcdef0123', 'approve': True}) in client.calls
    assert ('owner', {'account': '0' * 32}) in client.calls
    runtime.removePilot('p0@x.com')
    assert ('remove', {'account': '0' * 32}) in client.calls
    runtime.newInviteCode()
    assert runtime.inviteCode == 'UH-2222-3333-4444'
    assert runtime.leaveServer()
    assert ('delete', {'everyone': True}) in client.calls, 'the owner deleting the server deletes the cloud group'


def test_a_cloud_code_makes_a_member_server(tmp_path):
    from account import AccountRuntime

    account = AccountRuntime(tmp_path / 'accounts.json')
    assert account.createAccount('member', 'Орел', 'o@x.com', '', 'uh-abcd-efgh-jklm') == ''
    assert account.server_info()['code'] == CODE and account.mode == 'member'


def test_a_server_removed_from_the_list_leaves_its_cloud_group(tmp_path, monkeypatch):
    """Else this account's cameras would stay «in another group» with no way to it."""
    from account import AccountRuntime
    from test_group_runtime import wg_runtime

    account = AccountRuntime(tmp_path / 'accounts.json')
    runtime, _ = wg_runtime(tmp_path, monkeypatch, account)
    client = FakeClient()
    runtime.cloud = cloud(tmp_path, client)
    assert account.createLocal('Сокіл', 's@x.com', '') == ''
    assert account.setPassword('', 'sokil-pass') == ''
    # Whose the group is decides, not what the server is here (test_cloud_leave: over the real worker).
    for mode, extra, role, action in (
        ('member', CODE, 'pilot', 'leave'),
        ('owner', 'Бета', 'owner', 'delete'),
        ('owner', 'Гамма', 'pilot', ''),  # the group's server is this PC and others are in it: no way out
    ):
        assert account.createServer(mode, extra) == ''
        sid = account.lastCreatedId
        account.update_server_for(sid, cloudGroup=mode[0] * 32)
        client.group = dict(a_group(station(1), role=role), me='0' * 32 if role != 'owner' else 'o' * 32)
        runtime.askLeave(sid)
        client.calls.clear()
        assert runtime.removeServer(sid) == bool(action)
        assert [c[0] for c in client.calls if c[0] != 'read'] == ([action] if action else [])
        assert [s['mode'] for s in account.servers] == (['local'] if action else ['local', 'owner'])


def test_the_group_window_lists_the_cameras_and_the_adders_come_from_the_server(tmp_path, monkeypatch):
    from account import AccountRuntime
    from test_group_runtime import wg_runtime

    account = AccountRuntime(tmp_path / 'accounts.json')
    runtime, _ = wg_runtime(tmp_path, monkeypatch, account)
    group = a_group(station(1))
    group['cameras'] = [
        {'id': 'c' * 64, 'owner': '0' * 32, 'name': 'Хвіст'},
        {'id': 'd' * 64, 'owner': 'o' * 32, 'name': 'Ніс'},
    ]
    runtime.cloud = cloud(tmp_path, FakeClient(group))
    runtime.start()
    assert runtime.cameras == [] and runtime.cameraNotes == []
    assert account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Альфа') == ''
    runtime.setUp(account.lastCreatedId, 'sokil-pass')
    assert [(c['name'], c['callsign'], c['me']) for c in runtime.cameras] == [
        ('Ніс', 'Сокіл', True),
        ('Хвіст', 'Пілот0', False),
    ]
    quiet = lambda self, _cameras, me='': []  # noqa: E731
    runtime._sync = type('Sync', (), {'apply': quiet, 'drop': quiet})()
    runtime._on_synced({'me': 'n1', 'cameras': [{'id': 'c1', 'addedNode': 'n2', 'addedBy': 'Пілот0'}]})
    assert runtime.camera_adders() == ({'c1': ('n2', 'Пілот0')}, 'n1')


def test_a_place_on_the_hub_belongs_to_its_key(tmp_path, monkeypatch):
    one = station(1)
    foreign = dict(station(2), node=one['node'])
    assert hub_plan(a_group(foreign), {})['add'] == [], 'the node is not made of this key'
    # Two members say the same station: who has it on this hub keeps it.
    held = {one['node']: {'wgKey': one['wgKey'], 'wgAddress': '10.47.0.2', 'callsign': 'Пілот1', 'email': 'p1@x.com'}}
    plan = hub_plan(a_group(one, one), held)
    assert plan['add'] == [] and plan['remove'] == []
    # Another key for a station in flight waits until it lands.
    old = {one['node']: dict(held[one['node']], wgKey=twh.key(7))}
    plan = hub_plan(a_group(one), old, flying={one['node']})
    assert plan['add'] == [] and plan['wait'] == [one['node']]
    assert [a[0] for a in hub_plan(a_group(one), old)['add']] == [one['node']]

    state, _, _ = wg_group(tmp_path, monkeypatch)
    pilot = {'callsign': 'Пілот', 'email': 'p@x.com'}
    assert state.admit_station(one['node'], pilot, 'ПК', twh.key(2)) == ''
    assert state.admit_station(one['node'], pilot, 'ПК', twh.key(1))
    state.data['members'][one['node']]['wgKey'] = twh.key(7)
    state.data.setdefault('flights', {})['cam'] = {'node': one['node'], 'callsign': 'Пілот', 'until': 10**12}
    assert state.admit_station(one['node'], pilot, 'ПК', twh.key(1)) == ''
    assert state.data['members'][one['node']]['wgKey'] == twh.key(7), 'nothing of a station in flight changes'
    state.data['flights'].clear()
    assert state.admit_station(one['node'], pilot, 'ПК', twh.key(1))
    assert state.wireguard_station(one['node'], twh.key(2))[0] == 403


def test_the_hub_says_which_removals_it_has_done(tmp_path, monkeypatch):
    state, hub, _ = wg_group(tmp_path, monkeypatch)
    one = station(1)
    client = FakeClient(a_group(one, hub_node=state.node_id))
    group = cloud(tmp_path, client)
    group.link('g' * 32, (state, hub))
    said = lambda: [c[1]['applied'] for c in client.calls if c[0] == 'hub']  # noqa: E731
    assert said() == [1]
    state.data.setdefault('flights', {})['cam'] = {'node': one['node'], 'callsign': 'Пілот0', 'until': 10**12}
    client.group = a_group(hub_node=state.node_id, gen=2)
    group.refresh()
    assert max(said()) == 1, 'not yet: the station is in flight'
    state.data['flights'].clear()
    group.refresh()
    assert said()[-1] == 2 and state.station_nodes() == {}
    left = []
    client.group['hub']['applied'] = 1
    group.settled([{'id': 'g' * 32, 'gen': 2}], left.append)
    client.group['hub']['applied'] = 2
    group.settled([{'id': 'g' * 32, 'gen': 2}], left.append)
    client.reads = ['none', 'none']
    group.settled([{'id': 'g' * 32, 'gen': 2}], left.append)
    assert [len(x) for x in left] == [1, 0, 0], 'a group that is gone waits for nothing'


def test_a_station_comes_back_to_its_group_only_after_the_password_was_typed(tmp_path):
    one = station(1)
    client = FakeClient(a_group())
    group = cloud(tmp_path, client)
    group.this_station = lambda: {'node': one['node'], 'wgKey': one['wgKey'], 'name': 'ПК 1'}
    group.link('g' * 32)
    group.refresh()
    assert not [c for c in client.calls if c[0] == 'station'], 'a station taken off by the owner stays off'
    group.signed_in()
    assert [c[1]['node'] for c in client.calls if c[0] == 'station'] == [one['node']]
    group.refresh()
    assert len([c for c in client.calls if c[0] == 'station']) == 1, 'once'


def test_a_server_address_found_in_flight_is_only_learned_and_is_the_next_to_be_tried(tmp_path):
    """Review 6. One unanswered request turned the tunnel to the server at once, under a working flight. In flight, or
    with a drone armed, a new address is learned and put NEXT in turn: the usual three missed checks turn to it."""
    from account import AccountRuntime
    from group_runtime import GroupRuntime

    account = AccountRuntime(tmp_path / 'accounts.json')
    assert account.createAccount('member', 'Орел', 'o@x.com', '', CODE) == ''
    one, two, new = '203.0.113.5:51847', '[2001:db8::5]:51847', '198.51.100.77:51847'
    wg = {'address': '10.47.0.4', 'hubKey': twh.HUB, 'endpoints': [one, two], 'endpoint': one}
    account.update_server_for(account.activeId, mode='member', status='approved', wg=wg)
    checks = []

    class Hub:
        checkReach = staticmethod(lambda: checks.append(1))

    runtime = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    runtime.wireguard_hub = Hub()
    for flown in ('flight', 'armed'):
        account.update_server_for(account.activeId, wg=dict(wg))
        if flown == 'flight':
            account.setInFlight(True)
        else:
            account.droneArmed = lambda: True
        assert runtime.wireguard_hub_found([new]) is False, 'nothing to dial now'
        assert runtime.wireguard_hub_endpoint() == one, flown
        assert account.server_info()['wg']['endpoints'] == [one, new, two], 'next in turn, not last'
        assert runtime.wireguard_hub_found([new]) is False and account.server_info()['wg']['endpoints'] == [
            one,
            new,
            two,
        ]
        for _ in range(3):
            runtime._on_pinged(-2)
        assert runtime.wireguard_hub_endpoint() == new, 'after three missed checks, as any other address'
        # Eight known (all a group may name) and none answers: the server moved while this PC flies.
        many = [f'203.0.113.{n}:51847' for n in range(1, 9)]
        account.update_server_for(account.activeId, wg=dict(wg, endpoints=many, endpoint=many[2]))
        moved = [f'198.51.100.{n}:51847' for n in range(1, 7)]
        for point in moved:
            assert runtime.wireguard_hub_found([point]) is False
        have = account.server_info()['wg']['endpoints']
        assert set(many) <= set(have) and len(have) == 12, 'nothing known is pushed out, and the list has an end'
        for _ in range(3):
            runtime._on_pinged(-2)
        assert runtime.wireguard_hub_endpoint() in moved, 'the new one is tried next'
        account.setInFlight(False)
        account.droneArmed = lambda: False
    # on the ground: dialled at once, as before
    account.update_server_for(account.activeId, wg=dict(wg))
    assert runtime.wireguard_hub_found([new]) is True
    assert runtime.wireguard_hub_endpoint() == new and account.server_info()['wg']['endpoints'] == [new, one, two]


def test_the_groups_a_lost_answer_named_are_read_by_the_station_itself(tmp_path):
    import cloud_api

    one = station(1)
    client = FakeClient(None)
    group = cloud(tmp_path, client)
    group.this_station = lambda: {'node': one['node']}
    hub = lambda node, account, applied: {'node': node, 'account': account, 'applied': applied}  # noqa: E731
    views = {
        'behind': {'name': 'А', 'me': 'me', 'passwordGen': 3, 'hub': hub('b' * 10, 'other', 2)},
        'done': {'name': 'Б', 'me': 'me', 'passwordGen': 3, 'hub': hub('b' * 10, 'other', 3)},
        'new': {'name': 'В', 'me': 'me', 'passwordGen': 1, 'hub': hub('b' * 10, 'other', None)},
        'mine': {'name': 'Г', 'me': 'me', 'passwordGen': 3, 'hub': hub('b' * 10, 'me', 3)},
        'here': {'name': 'Ґ', 'me': 'me', 'passwordGen': 3, 'hub': hub(one['node'], 'me', 2)},
        'none': {'name': 'Д', 'me': 'me', 'passwordGen': 3, 'hub': None},
        'gone': cloud_api.CloudError('not found'),
    }

    def read(session, gid, since=-1):
        if isinstance(views[gid], Exception):
            raise views[gid]
        return 1, views[gid]

    client.mine = lambda session: [{'id': gid} for gid in views]
    client.read = read
    said = []
    group.unfinished(lambda groups, more: said.append((groups, more)))
    assert [(g['id'], g['gen'], g['mine'], g['here']) for g in said[-1][0]] == [
        ('behind', 3, False, False),
        ('mine', 3, True, False),
        ('here', 3, True, True),
    ] and said[-1][1] is False
    views['done'] = cloud_api.CloudError('station')
    group.unfinished(lambda groups, more: said.append((groups, more)))
    assert len(said[-1][0]) == 3 and said[-1][1] is True, 'this PC is not let into one of them (yet)'
    views['done'] = cloud_api.Offline()
    group.unfinished(lambda groups, more: said.append((groups, more)))
    assert said[-1] == (None, False), 'no answer is never «no groups»'


def test_the_tunnel_follows_a_new_address_on_the_ground_only(tmp_path):
    from account import AccountRuntime
    from group_runtime import GroupRuntime

    account = AccountRuntime(tmp_path / 'accounts.json')
    assert account.createAccount('member', 'Орел', 'o@x.com', '', CODE) == ''
    wg = {
        'address': '10.47.0.4',
        'hubKey': twh.HUB,
        'endpoints': ['203.0.113.5:51847'],
        'endpoint': '203.0.113.5:51847',
    }
    account.update_server_for(account.activeId, mode='member', status='approved', wg=wg, cloudGroup='g' * 32)
    joined = []

    class Hub:
        own_key = staticmethod(lambda: twh.key(1))
        connect_group = staticmethod(lambda place: joined.append(place['address']) or True)

    runtime = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    runtime.wireguard_hub = Hub()
    client = FakeClient(a_group(station(1, '10.47.0.9')))
    runtime.cloud = cloud(tmp_path, client)
    account.setInFlight(True)
    runtime._account_changed()
    assert joined == []
    account.setInFlight(False)
    runtime.cloud.refresh()
    assert joined == ['10.47.0.9'] and account.server_info()['wg']['address'] == '10.47.0.9'
    runtime.cloud.refresh()
    assert len(joined) == 1


def test_a_member_finds_the_server_that_moved_while_they_were_apart_from_the_groups_cloud(tmp_path):
    """Audit 2.1.48, S10. The server says its addresses to the cloud at every move; a member whose program was closed
    meanwhile knew only the old one and dialled it for good."""
    from account import AccountRuntime
    from group_runtime import GroupRuntime

    account = AccountRuntime(tmp_path / 'accounts.json')
    assert account.createAccount('member', 'Орел', 'o@x.com', '', CODE) == ''
    old, new = '203.0.113.5:51847', '198.51.100.77:51847'
    wg = {'address': '10.47.0.4', 'hubKey': twh.HUB, 'endpoints': [old], 'endpoint': old}
    account.update_server_for(account.activeId, mode='member', status='approved', wg=wg, cloudGroup='g' * 32)
    checks = []

    class Hub:
        own_key = staticmethod(lambda: twh.key(1))
        connect_group = staticmethod(lambda place: True)
        checkReach = staticmethod(lambda: checks.append(1))

    runtime = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    runtime.wireguard_hub = Hub()
    group = a_group(station(1, '10.47.0.4'))
    client = FakeClient(group)
    runtime.cloud = cloud(tmp_path, client)
    runtime._account_changed()
    runtime.cloud.refresh()
    assert account.server_info()['wg']['endpoints'] == [old] and checks == [], 'the same addresses: nothing touched'
    # the program was closed while the server moved: at its start the server is not heard yet, the cloud names the place
    group['hub']['endpoints'] = [new]
    runtime.cloud.refresh()
    assert runtime.wireguard_hub_endpoint() == new and checks == [1]
    # the server answers at an address this station knows and has one more: learned NEXT in turn, the working one stays
    two = '[2001:db8::5]:51847'
    both = dict(wg, endpoints=[old, two])
    runtime._ping_ms = 12
    group['hub']['endpoints'] = [old, two]
    account.update_server_for(account.activeId, wg=dict(both))
    del checks[:]
    group['hub']['endpoints'] = [new, old, two]
    runtime.cloud.refresh()
    assert account.server_info()['wg']['endpoints'] == [old, new, two] and runtime.wireguard_hub_endpoint() == old
    assert checks == []
    # one missed check is not silence, and a drone that is armed is flown: learned, not turned (review 6)
    for held in ('missed once', 'in flight', 'armed'):
        group['hub']['endpoints'] = [old, two]
        account.update_server_for(account.activeId, wg=dict(both))
        runtime._ping_ms = -2 if held == 'missed once' else -1
        account.setInFlight(held == 'in flight')
        account.droneArmed = lambda held=held: held == 'armed'
        del checks[:]
        group['hub']['endpoints'] = [new]
        runtime.cloud.refresh()
        assert runtime.wireguard_hub_endpoint() == old and checks == [], held
        assert account.server_info()['wg']['endpoints'] == [old, new, two], held
        for _ in range(3):  # the usual change after three missed checks has the learned address next in turn
            runtime._on_pinged(-2)
        assert runtime.wireguard_hub_endpoint() == new and checks == [1], held
    account.setInFlight(False)
    account.droneArmed = lambda: False
    runtime._ping_ms = 12
    group['hub']['endpoints'] = [old]
    del checks[:]
    # another server's key is not this station's server: its addresses are not taken
    group['hub'] = {'node': '0000000009', 'key': twh.key(77), 'endpoints': ['192.0.2.1:51847']}
    account.update_server_for(account.activeId, wg=dict(wg))
    runtime.cloud.refresh()
    assert account.server_info()['wg']['endpoints'] == [old]
    # words that are no address are not taken
    group['hub'] = {'node': '0000000009', 'key': twh.HUB, 'endpoints': ['not an address', old]}
    runtime.cloud.refresh()
    runtime._cloud_place()
    assert account.server_info()['wg']['endpoints'] == [old]


def test_a_station_says_what_a_direct_tunnel_needs_of_it_once_and_only_when_it_is_in_the_group(tmp_path):
    one = station(1)
    ssh = 'ssh-ed25519 ' + 'A' * 68
    mine = dict(one, v='2.2.0', ssh=ssh, meet='a' * 32)
    client = FakeClient(a_group(one))
    ground = {'idle': False}
    group = cloud(tmp_path, client, idle=lambda: ground['idle'])
    group.this_station = lambda: dict(mine)
    group.link('g' * 32)
    assert not [c for c in client.calls if c[0] == 'station'], 'not in flight'
    ground['idle'] = True
    group.refresh()
    said = [c[1] for c in client.calls if c[0] == 'station']
    assert len(said) == 1 and (said[0]['v'], said[0]['ssh'], said[0]['meet']) == ('2.2.0', ssh, 'a' * 32)
    assert said[0]['known'] is True, 'only said again: the cloud never puts a PC into the group by this'
    client.group = a_group(dict(one, v='2.2.0', ssh=ssh, meet='a' * 32))
    group.refresh()
    group.refresh()
    assert len([c for c in client.calls if c[0] == 'station']) == 1, 'the group has it: nothing is sent'
    # a PC the owner took off is never put back by this
    client.group = a_group()
    group.refresh()
    assert len([c for c in client.calls if c[0] == 'station']) == 1
    # one call waited for (camera_prepare): the answer, or the reason
    assert group.call_now('access', {'camera': 'c' * 64}) == ('', {'version': 8, 'code': 'UH-2222-3333-4444'})
    client.act = lambda *a: (_ for _ in ()).throw(cloud_api.CloudError('offline'))
    assert group.call_now('access', {'camera': 'c' * 64}) == ('offline', {})


def test_the_group_server_says_its_own_ssh_key_with_the_hub(tmp_path, monkeypatch):
    state, hub, _ = wg_group(tmp_path, monkeypatch)
    client = FakeClient(a_group(hub_node=state.node_id))
    group = cloud(tmp_path, client)
    ssh = 'ssh-ed25519 ' + 'B' * 68
    group.this_station = lambda: {'node': 'f' * 10, 'wgKey': twh.key(3), 'name': 'ПК', 'ssh': ssh + ' uhyliant-station'}
    group.link('g' * 32, (state, hub))
    said = [c[1] for c in client.calls if c[0] == 'hub']
    assert said[-1]['ssh'] == ssh, 'the key alone, no comment'
    assert not [c for c in client.calls if c[0] == 'station'], 'the server PC is never a station of the list'
    client.group = a_group(hub_node=state.node_id)
    client.group['hub'].update(ssh=ssh, key=hub.hub_key(), endpoints=said[-1]['endpoints'], applied=said[-1]['applied'])
    count = len(said)
    group.refresh()
    assert len([c for c in client.calls if c[0] == 'hub']) == count, 'said once'
    assert 'meet' not in said[-1] and 'v' not in said[-1], 'nothing a direct tunnel needs is there yet'
    # its mailbox and version, once it has them: by them the cloud tells this PC knows the direct tunnels
    own = {'node': 'f' * 10, 'wgKey': hub.hub_key(), 'name': 'ПК', 'ssh': ssh, 'meet': 'c' * 32, 'v': '2.2.0'}
    group.this_station = lambda: dict(own)
    group.refresh()
    said = [c[1] for c in client.calls if c[0] == 'hub']
    assert len(said) == count + 1 and (said[-1]['meet'], said[-1]['v']) == ('c' * 32, '2.2.0')
    client.group['hub'].update(meet='c' * 32, v='2.2.0')
    group.refresh()
    assert len([c for c in client.calls if c[0] == 'hub']) == count + 1


def test_the_group_server_says_the_removal_it_has_seen_while_it_waits_for_a_landing(tmp_path, monkeypatch):
    state, hub, _ = wg_group(tmp_path, monkeypatch)
    one = station(1)
    client = FakeClient(a_group(one, hub_node=state.node_id))
    group = cloud(tmp_path, client)
    group.link('g' * 32, (state, hub))
    state.data.setdefault('flights', {})['cam'] = {'node': one['node'], 'callsign': 'Пілот0', 'until': 10**12}
    client.group = a_group(hub_node=state.node_id, gen=2)
    group.refresh()
    said = [c[1] for c in client.calls if c[0] == 'hub']
    assert (said[-1]['saw'], said[-1]['applied']) == (2, 1), 'seen, not reached: that station is in flight'
    count = len(said)
    # (a cloud that does not keep it is not told again and again)
    client.group['hub'].update(key=hub.hub_key(), endpoints=said[-1]['endpoints'], applied=1)
    group.refresh()
    assert len([c for c in client.calls if c[0] == 'hub']) == count, 'said once'


def test_a_station_says_which_pc_it_is_with_every_call_about_its_group():
    asked = []

    def transport(method, url, body=None, token='', headers=None):
        asked.append((url.rsplit('/', 1)[1].split('?')[0], headers))
        return 200, {'version': 3, 'group': {'name': 'Альфа'}}

    client = GroupClient('https://cloud.example', transport)
    session = type('S', (), {'token': 't' * 40})()
    client.read(session, 'g' * 32)
    assert asked[-1][1] is None, 'a PC with no tunnel end of its own says nothing'
    proof = 'ab12cd34ef.' + '5' * 48
    client.station = lambda: proof
    client.read(session, 'g' * 32, 2)
    client.act(session, 'g' * 32, 'access', {'camera': 'c' * 64})
    assert [h for _, h in asked[-2:]] == [{'X-Uh-Station': proof}] * 2
    for bad in ('', 'no', 'ab12cd34ef.short', 'ab12cd34ef.' + 'я' * 30, None):
        client.station = lambda bad=bad: bad
        client.read(session, 'g' * 32)
        assert asked[-1][1] is None, bad
    client.station = lambda: (_ for _ in ()).throw(OSError('no key store'))
    client.read(session, 'g' * 32)
    assert asked[-1][1] is None


def test_the_owner_sees_where_a_pc_he_took_off_is_still_let_in():
    """«Доступ забрано»: a line per camera that asks the cloud itself, one for the group's own PC, until all is done.
    A line is «✓» only when the camera said, after the removal, that it holds neither the PC's tunnel end nor a key
    that may be its."""
    from cloud_groups import taken_lines

    node, other = 'a' * 10, 'b' * 10
    group = a_group()
    group['passwordGen'] = 3
    group['hub']['applied'] = 2
    group['removed'] = [{'node': node, 'account': '0' * 32, 'at': 1000, 'gen': 3, 'name': 'Ноут', 'callsign': 'Грім'}]

    def said(have, keys, at=1500, **more):
        return {'have': have, 'keys': keys, 'old': 0, 'fly': False, 'at': at, **more}

    group['cameras'] = [
        {'id': 'c1', 'name': 'Ніс', 'meet': 'm' * 32, 'said': said([other], [other])},
        {'id': 'c2', 'name': 'Хвіст', 'meet': 'n' * 32, 'said': said([node], [node], at=900)},
        {'id': 'c3', 'name': 'Крило', 'meet': 'o' * 32, 'said': said([node, other], [node, other], fly=True)},
        {'id': 'c4', 'name': 'Стара', 'owner': 'x'},  # never asked the cloud itself: nothing can be said of it
        {'id': 'c5', 'name': 'Гак', 'meet': 'p' * 32, 'said': said([node, other], [node, other])},
        {'id': 'c6', 'name': 'Дзьоб', 'meet': 'q' * 32, 'said': said([other], [node, other])},
        {'id': 'c7', 'name': 'Жало', 'meet': 'r' * 32, 'said': said([other], [other], old=2)},
    ]
    (row,) = taken_lines(group, now=2000)
    assert (row['node'], row['title'], row['barred']) == (node, 'Грім · Ноут', False)
    assert row['lines'] == [
        {'text': 'Гак: забирає', 'done': False},
        {'text': 'Дзьоб: забирає', 'done': False},  # the tunnel end is gone, the SSH key is not: not «✓»
        {'text': 'Жало: забере, коли камеру підготує станція групи', 'done': False},  # keys nobody can tell whose
        {'text': 'Крило: забере після посадки', 'done': False},
        {'text': 'Ніс: доступ забрано ✓', 'done': True},
        {'text': 'Хвіст: камера ще не виходила на зв’язок', 'done': False},
        {'text': 'ПК групи ще не забрав: вимкнений або забере за хвилину', 'done': False},
    ]
    # the group's PC has seen the removal and waits for a landing: said so, not «it was not on»
    group['hub']['saw'] = 3
    assert taken_lines(group, now=2000)[0]['lines'][-1] == {'text': 'ПК групи: забере після посадки', 'done': False}
    # every camera and the group's PC are done: the removal is not listed any more
    for camera in group['cameras']:
        if camera.get('meet'):
            camera['said'] = said([other], [other], at=1600)
    group['hub']['applied'] = 3
    assert taken_lines(group, now=2000) == []
    # … unless the owner can still let that PC back
    group['barred'] = [{'node': node, 'account': '0' * 32, 'at': 1000}]
    (row,) = taken_lines(group, now=2000)
    assert row['barred'] and all(line['done'] for line in row['lines'])
    # a PC taken off so long ago that its removal is not listed any more still has its row and its button
    group['barred'].append({'node': 'c' * 10, 'account': '0' * 32, 'at': 5, 'name': 'Старий ноут', 'callsign': 'Грім'})
    rows = taken_lines(group, now=2000)
    assert [(r['title'], r['barred'], r['lines']) for r in rows][1] == ('Грім · Старий ноут', True, [])
    # a camera that is never switched on again does not keep the line for ever
    group['barred'] = []
    group['cameras'][1]['said'] = said([node], [node], at=900)
    assert len(taken_lines(group, now=2000)) == 1 and taken_lines(group, now=1000 + 31 * 86400) == []
    # the PC came back and was taken off again: one row, the latest removal
    group['removed'].append(dict(group['removed'][0], at=1700))
    (row,) = taken_lines(group, now=2000)
    assert not any(line['done'] for line in row['lines']), 'said before the second removal'
    # a camera on a firmware that says only its tunnel ends: as it was
    group['cameras'] = [{'id': 'c1', 'name': 'Ніс', 'meet': 'm' * 32, 'said': {'have': [other], 'at': 1800}}]
    group['barred'] = [{'node': node, 'account': '0' * 32, 'at': 1700}]
    assert taken_lines(group, now=2000)[0]['lines'][0] == {'text': 'Ніс: доступ забрано ✓', 'done': True}
    # a PC of the owner's own account: the account's key it knew is on the camera yet (under the cloud's name)
    # It knows the ACCOUNT's key too, and that key opens the account's own cameras: never «✓» while a camera holds
    # it and it was not made anew. The line names the step that ends it.
    way, new_way, bars, record = 'd' * 10, 'e' * 10, group['barred'], dict(group['removed'][-1])
    group['barred'] = []
    group['removed'][-1].update(an=way, off=True, account='x' * 32)
    group['me'] = 'x' * 32
    group['members'].append({'id': 'x' * 32, 'an': way, 'callsign': 'Сокіл', 'stations': []})
    group['cameras'][0]['said'] = said([other], [other, way], at=1800)
    lines = taken_lines(group, now=2000)[0]['lines']
    assert lines[0] == {'text': 'Ніс: ще відкривається ключем вашого акаунта', 'done': False}
    assert lines[-1] == {'text': 'Щоб завершити: «Акаунт» → «Вийти на всіх інших ПК»', 'done': False}
    # another person's PC taken out without «забрати доступ»: his account's key is his to end
    group['me'] = 'o' * 32
    assert taken_lines(group, now=2000)[0]['lines'][0]['text'].startswith('Ніс: ще відкривається ключем акаунта Грім')
    # … with «забрати доступ» too: the PC's own key went, the camera is that person's own and stays his (review 5)
    group['barred'] = [{'node': group['removed'][-1]['node'], 'account': 'x' * 32, 'ans': [way]}]
    line = taken_lines(group, now=2000)[0]['lines'][0]
    assert line == {'text': 'Ніс: це камера пілота «Грім», ключ його акаунта лишається на ній', 'done': False}
    group['barred'] = []
    group['me'] = 'x' * 32
    # the PC may know a key of the account from before as well (the camera was off while it was made anew and still
    # holds the old one): not done either
    group['removed'][-1].update(ans=[new_way, way])
    group['members'][-1]['an'] = new_way
    assert taken_lines(group, now=2000)[0]['lines'][0]['text'] == 'Ніс: ще відкривається ключем вашого акаунта'
    group['removed'][-1].pop('ans')
    group['members'][-1]['an'] = way
    # the key was made anew: the camera drops the old one once it holds the new one
    group['members'][-1]['an'] = new_way
    assert taken_lines(group, now=2000)[0]['lines'][0] == {'text': 'Ніс: забирає', 'done': False}
    group['cameras'][0]['said'] = said([other], [other, new_way], at=1900)
    assert taken_lines(group, now=2000) == [], 'done: nothing left to show'
    # a PC that left by itself is nobody to keep out: its account's key is the way back, nothing to wait for
    group['members'][-1]['an'] = way
    group['cameras'][0]['said'] = said([other], [other, way], at=1800)
    group['removed'][-1].pop('off')
    assert taken_lines(group, now=2000) == []
    # a PC taken out under the cloud of a station before (the record says neither how it left nor which keys it may
    # know): «not known» is never «nothing». The account's present key on the camera may be the one it knows.
    kept = dict(group['removed'][-1])
    group['removed'][-1] = {'node': kept['node'], 'account': 'x' * 32, 'at': kept['at']}
    lines = taken_lines(group, now=2000)[0]['lines']
    assert lines[0] == {'text': 'Ніс: ще відкривається ключем вашого акаунта', 'done': False}
    assert lines[-1] == {'text': 'Щоб завершити: «Акаунт» → «Вийти на всіх інших ПК»', 'done': False}
    # «Вийти на всіх інших ПК»: the cloud writes into the record the keys there were, the account makes a new one
    group['removed'][-1].update(ans=[way], closed=True)
    group['members'][-1]['an'] = new_way
    assert taken_lines(group, now=2000)[0]['lines'][0] == {'text': 'Ніс: забирає', 'done': False}
    group['cameras'][0]['said'] = said([other], [other, new_way], at=1900)
    assert taken_lines(group, now=2000) == []
    # the same for a PC taken out before its account said any key, when the key came later
    group['removed'][-1] = dict(kept, off=True, account='x' * 32)
    group['removed'][-1].pop('an', None)
    assert taken_lines(group, now=2000)[0]['lines'][0]['text'] == 'Ніс: ще відкривається ключем вашого акаунта'
    group['removed'][-1] = kept
    group['members'][-1]['an'] = way
    group['cameras'][0]['said'] = said([other], [other, way], at=1800)
    group['members'].pop()
    group['removed'][-1], group['barred'] = record, bars
    group['cameras'][0]['said'] = said([other], [other], at=1800)
    # heard within the second of the removal: the cloud's mark tells the order
    group['cameras'][0]['said'] = said([other], [other], at=1700, after=1700)
    assert taken_lines(group, now=2000)[0]['lines'][0] == {'text': 'Ніс: доступ забрано ✓', 'done': True}
    group['cameras'][0]['said'] = said([other], [other], at=1700, after=1000)
    assert taken_lines(group, now=2000)[0]['lines'][0] == {
        'text': 'Ніс: камера ще не виходила на зв’язок',
        'done': False,
    }


def test_a_pc_whose_access_was_taken_says_so_after_a_restart_and_comes_back_by_itself(tmp_path):
    """The cloud tells such a PC nothing of the group (403 «barred» and where it stands)."""
    one = station(1)
    client = FakeClient(a_group(one))
    mine = cloud(tmp_path, client)
    mine.this_station = lambda: dict(one)
    mine.link('g' * 32)
    assert mine.message == ''

    def refuses(state):
        def read(session, gid, since=-1):
            client.calls.append(('read', gid))
            error = cloud_api.CloudError('barred')
            error.answer = {'error': 'barred', 'state': state}
            raise error

        return read

    plain = client.read
    client.read = refuses('barred')
    mine.refresh()
    assert mine.message.startswith('Власник групи забрав доступ у цього ПК')
    assert mine.group.get('name'), 'the copy on this PC stays'
    # the program is started again: it still says so (nothing was typed, nothing is asked of the cloud for it)
    again = cloud(tmp_path, client)
    again.this_station = lambda: dict(one)
    again.link('g' * 32)
    assert again.message.startswith('Власник групи забрав доступ у цього ПК')
    assert not [c for c in client.calls if c[0] == 'station'], 'a PC that was taken off never asks by itself'
    # «Повернути доступ»: the cloud lets it read again, and that is all it takes
    client.read = plain
    again.refresh()
    assert again.message == '' and not [c for c in client.calls if c[0] == 'station']
    # another PC of that account, not in the group: it asks for its place by itself and waits for the owner
    client.read = refuses('held')
    again.refresh()
    asked = [c[1] for c in client.calls if c[0] == 'station']
    assert len(asked) == 1 and asked[0]['node'] == one['node'] and 'known' not in asked[0]
    assert again.message.startswith('Цей ПК чекає дозволу власника групи')
    client.read = refuses('waiting')
    again.refresh()
    assert len([c for c in client.calls if c[0] == 'station']) == 1, 'asked once'
    assert again.message.startswith('Цей ПК чекає дозволу власника групи')
    # … in flight nothing is asked: said only
    client.read = refuses('held')
    flying = cloud(tmp_path / 'f', client, idle=lambda: False)
    flying.this_station = lambda: dict(one)
    flying.link('g' * 32)
    assert len([c for c in client.calls if c[0] == 'station']) == 1
    assert flying.message.startswith('Власник групи забрав доступ в одного з ваших ПК')


def test_only_the_owner_is_told_and_a_waiting_pc_is_said_on_both_sides(tmp_path):
    one = station(1)
    group = a_group(one)
    group['removed'] = [
        {'node': 'a' * 10, 'account': '0' * 32, 'at': 10**10, 'gen': 5, 'name': 'Ноут', 'callsign': 'Грім'}
    ]
    group['passwordGen'] = 5
    group['waiting'] = [{'node': 'b' * 10, 'account': '0' * 32, 'name': 'Новий ноут', 'at': 5}]
    client = FakeClient(group)
    mine = cloud(tmp_path, client)
    mine.link('g' * 32)
    assert [r['title'] for r in mine.taken()] == ['Грім · Ноут'] and mine.owner
    assert mine.waiting() == [{'node': 'b' * 10, 'title': 'Пілот0 · Новий ноут'}]
    rows = {p['callsign']: p for p in mine.pilots()}
    assert rows['Пілот0']['removable'] and rows['Пілот0']['canHandOver'] and not rows['Сокіл']['removable']
    assert 'roleText' not in rows['Сокіл'] and 'canRole' not in rows['Сокіл']
    client.group = dict(group, role='pilot', me='0' * 32)
    mine.refresh()
    assert mine.taken() == [] and mine.waiting() == [] and not mine.owner
    assert [(s['own'], s['removable']) for s in mine.stations()] == [(True, True)], 'only his own PC'
    # the member's new PC: the cloud holds it until the owner says so, and the station says that
    client.group = dict(a_group(), role='pilot', me='0' * 32)
    client.act = lambda session, gid, action, body=None: client.calls.append((action, body)) or {'pending': True}
    mine.this_station = lambda: dict(one)
    mine.signed_in()
    assert mine.message.startswith('Цей ПК чекає дозволу власника групи')
    client.act = lambda *a: (_ for _ in ()).throw(cloud_api.CloudError('barred'))
    mine.signed_in()
    assert mine.message.startswith('Власник групи забрав доступ у цього ПК')


def test_the_group_is_read_often_only_while_another_station_is_on_the_hub(tmp_path, monkeypatch):
    """Every read is a request to the cloud, counted by the day: the group server reads every few seconds only while
    there is somebody to take off its hub (review 3)."""
    import cloud_groups

    assert cloud_groups.MEMBER_EVERY_MS >= 60_000 and cloud_groups.HUB_EVERY_MS <= 5_000
    state, hub, _ = wg_group(tmp_path, monkeypatch)
    client = FakeClient(a_group(hub_node=state.node_id))
    group = cloud(tmp_path, client)
    group.link('g' * 32, (state, hub))
    reads = lambda: len([c for c in client.calls if c[0] == 'read'])  # noqa: E731
    first = reads()
    for _ in range(5):
        group._tick()
    assert reads() == first, 'nobody else on its hub: the calm pace'
    group._read_at -= cloud_groups.CALM_EVERY_S
    group._tick()
    assert reads() == first + 1
    one = station(1)
    state.admit_station(one['node'], {'callsign': 'P', 'email': 'p@x.com'}, 'ПК', one['wgKey'])
    client.group = a_group(one, hub_node=state.node_id)
    group._tick()
    assert reads() == first + 1, 'a station of the group that is switched off: still calm'
    state.heard[one['node']] = time.monotonic()  # it asked the group server something just now
    group._tick()
    group._tick()
    assert reads() == first + 3, 'a station is at work on the hub: every turn'
    state.heard[one['node']] -= 200
    group._tick()
    assert reads() == first + 3, 'it went silent: calm again'
    group.refresh()
    assert reads() == first + 4, 'its own click is followed by a read at once'


def test_a_pc_whose_key_store_was_cleared_says_its_new_mailbox_only_after_the_password_was_typed(tmp_path):
    one = station(1)
    client = FakeClient(a_group(one))
    group = cloud(tmp_path, client)
    said = {
        'node': one['node'],
        'wgKey': one['wgKey'],
        'name': 'ПК 1',
        'meet': 'b' * 32,
        'ssh': 'ssh-ed25519 ' + 'A' * 68,
    }
    group.this_station = lambda: dict(said)

    class Other(FakeClient):
        def read(self, session, gid, since=-1):
            if self.reads:
                self.calls.append(('read', gid))
                error = cloud_api.CloudError('station')
                error.answer = {'state': self.reads.pop(0)}
                raise error
            return super().read(session, gid, since)

    client.__class__ = Other
    client.reads = ['other']
    group.link('g' * 32)
    assert not [c for c in client.calls if c[0] == 'station'], 'not by itself: the cloud holds another mailbox'
    client.reads = ['other']
    group.signed_in()
    told = [c[1] for c in client.calls if c[0] == 'station']
    assert told and told[0]['meet'] == 'b' * 32 and told[0]['known'] is True


class NoHub(FakeHub):
    def ensure_ready(self):
        return False

    def why_not_ready(self):
        return 'Інсталятор WireGuard не має підпису WireGuard — його не запущено.'


def joining(client, answers, hub=None):
    """A join whose reads get these answers one after another: a CloudError or a group. → (its result, its reports)."""
    left, reports, waits = list(answers), [], []

    def read(session, gid, since=-1):
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return 7, answer

    client.read = read

    def sleep(seconds):
        waits.append(seconds)
        join.cancelled = not left

    join = CloudJoin(hub or FakeHub(), client, lambda: cloud_api.Session('p@x.com', 't'), sleep=sleep)
    return join.run(CODE, {}, lambda *a: reports.append(a)), reports


def refusal(code, state=''):
    error = cloud_api.CloudError(code)
    error.answer = {'state': state}
    return error


def test_the_true_reason_is_said_when_wireguard_is_not_set_up():
    result, reports = joining(FakeClient(), [], hub=NoHub())
    assert result == {'status': 'failed'}
    assert reports[-1] == ('failed', NoHub().why_not_ready())


def test_a_new_pc_of_a_member_waits_for_the_groups_pc_and_not_for_the_owner():
    client = FakeClient()
    client.join = lambda *a, **k: {'id': 'g' * 32, 'state': 'member'}
    me = station(3)
    result, reports = joining(client, [a_group(me), a_group(me), a_group(dict(me, wgAddress='10.47.0.6'))])
    assert result['status'] == 'approved'
    waited = [r for r in reports if r[0] in ('waiting', 'place')]
    assert all(r[0] == 'place' for r in waited) and not any('погодить' in r[1] for r in waited)
    assert 'ПК-сервер' in waited[-1][1] and len(waited) == 2, 'the same words are not said again at every look'


def test_the_cloud_away_during_a_join_is_said_and_the_join_goes_on():
    client = FakeClient()
    me = station(3)
    result, reports = joining(
        client, [refusal('not found', 'pending'), refusal('offline'), a_group(dict(me, wgAddress='10.47.0.6'))]
    )
    assert result['status'] == 'approved'
    assert [r[1] for r in reports if r[0] == 'waiting'] == [
        cloud_groups.TEXT['asked'],
        cloud_groups.TEXT['cloud away'],
    ]


def test_a_pc_whose_place_the_owner_has_to_give_waits_for_it():
    """The owner took off another PC of this account: this one is not «taken away», it waits for a yes."""
    client = FakeClient()
    client.join = lambda *a, **k: {'id': 'g' * 32, 'state': 'member'}
    me = station(3)
    result, reports = joining(
        client,
        [refusal('barred', 'waiting'), refusal('barred', 'waiting'), a_group(dict(me, wgAddress='10.47.0.6'))],
    )
    assert result['status'] == 'approved' and ('waiting', cloud_groups.TEXT['held'], 'g' * 32) in reports
    result, reports = joining(client, [refusal('barred', 'barred')])
    assert result['status'] == 'failed' and reports[-1][1] == cloud_groups.TEXT['barred']


def test_a_pc_the_cloud_holds_asks_for_its_place_once():
    client = FakeClient()
    me = station(3)
    joining(client, [refusal('barred', 'held'), refusal('barred', 'waiting'), a_group(dict(me, wgAddress='10.47.0.6'))])
    assert [c[0] for c in client.calls].count('station') == 1


@pytest.mark.parametrize('read', [True, False])
def test_a_key_store_that_cannot_be_read_is_named_when_the_group_refuses_the_pc(read):
    """Bench 2.1.54: joining then said «увімкніть тунель … або оновіть станцію»."""
    from group_server import wg_node

    hub, client = FakeHub(), FakeClient()
    me = {'node': wg_node(hub.own_key()), 'wgKey': hub.own_key()}
    if read:
        me.update(v='2.1.54', ssh='ssh-ed25519 ' + 'A' * 68, meet='b' * 32)
    client.join = lambda *a, **k: {'id': 'g' * 32, 'state': 'member'}
    left, reports = [refusal('station', 'none'), refusal('station', 'none')], []

    def answer(session, gid, since=-1):
        raise left.pop(0)

    client.read = answer
    join = CloudJoin(hub, client, lambda: cloud_api.Session('p@x.com', 't'), sleep=lambda s: None)
    join.station = lambda: dict(me)
    assert join.run(CODE, {}, lambda *a: reports.append(a)) == {'status': 'failed'}
    # With its mailbox and key said, the refusal is something else: the old words.
    assert reports[-1][1] == cloud_groups.TEXT['update' if read else 'key store']


@pytest.mark.parametrize('where', ['join', 'read', 'act', 'no session'])
@pytest.mark.parametrize('read', [True, False])
def test_the_key_store_is_named_however_the_join_is_refused(where, read):
    """The worker answers «update» to a PC that said no mailbox or SSH key; with the whole store unreadable there is
    no session to ask with at all."""
    from group_server import wg_node

    hub, client = FakeHub(), FakeClient()
    me = {'node': wg_node(hub.own_key()), 'wgKey': hub.own_key()}
    if read:
        me.update(v='2.1.54', ssh='ssh-ed25519 ' + 'A' * 68, meet='b' * 32)

    def refuse(code, state=''):
        def call(*a, **k):
            raise refusal(code, state)

        return call

    client.join = refuse('update') if where == 'join' else lambda *a, **k: {'id': 'g' * 32, 'state': 'member'}
    client.read = refuse('update') if where == 'read' else refuse('station', 'none')
    client.act = refuse('update')
    session = None if where == 'no session' else cloud_api.Session('p@x.com', 't')
    reports = []
    join = CloudJoin(hub, client, lambda: session, sleep=lambda s: None)
    join.store_trouble = lambda: '' if read else 'no store'
    join.station = lambda: dict(me)
    assert join.run(CODE, {}, lambda *a: reports.append(a)) == {'status': 'failed'}
    old = cloud_groups.TEXT['session' if where == 'no session' else 'update']
    assert reports[-1][1] == (old if read else cloud_groups.TEXT['key store'])


def test_a_key_store_that_reads_but_does_not_write_is_named_rightly():
    """The station has no key of its own yet and cannot keep one: «не може прочитати» was not true."""
    from group_server import wg_node
    from station_ssh_key import PC_KEY_NAME, StationSshKey

    class ReadOnly:
        available = True

        def get(self, name):
            return None

        def put(self, name, value):
            raise OSError('1312')

    hub, client = FakeHub(), FakeClient()
    me = {'node': wg_node(hub.own_key()), 'wgKey': hub.own_key()}
    me['ssh'] = StationSshKey(ReadOnly(), PC_KEY_NAME).public_line()
    assert me['ssh'] == ''

    def refuse(*a, **k):
        raise refusal('update')

    client.join = refuse
    reports = []
    join = CloudJoin(hub, client, lambda: cloud_api.Session('p@x.com', 't'), station=lambda: dict(me))
    assert join.run(CODE, {}, lambda *a: reports.append(a)) == {'status': 'failed'}
    assert 'сховищ' in reports[-1][1] and 'зберегти чи прочитати' in reports[-1][1], reports[-1][1]


def test_a_group_whose_server_pc_was_never_on_says_so():
    group = a_group(station(3))
    group['hub'] = None
    client = FakeClient()
    client.join = lambda *a, **k: {'id': 'g' * 32, 'state': 'member'}
    assert 'ще жодного разу' in joining(client, [group])[1][-1][1]


def test_a_place_the_owner_was_never_asked_for_is_not_awaited():
    """Review of #1012: the cloud took the PC's word and still holds it, and the owner has nothing to answer."""
    result, reports = joining(FakeClient(), [refusal('barred', 'held')] * 2)
    assert result == {'status': 'failed'} and reports[-1][1] == cloud_groups.TEXT['no place']
    assert not any(r[1] == cloud_groups.TEXT['held'] for r in reports)


def test_a_session_that_ended_during_a_join_ends_it_with_the_reason():
    for before in ([], [refusal('not found', 'pending')]):
        result, reports = joining(FakeClient(), before + [refusal('session')])
        assert result == {'status': 'failed'} and reports[-1][:2] == ('failed', cloud_groups.TEXT['session'])


def test_a_cloud_that_refuses_for_a_moment_is_said_and_asked_again():
    me = station(3)
    for code in ('too many', 'server'):
        result, reports = joining(FakeClient(), [refusal(code), a_group(dict(me, wgAddress='10.47.0.6'))])
        assert result['status'] == 'approved'
        assert cloud_groups.TEXT['cloud busy'] in [r[1] for r in reports]


def test_a_full_group_is_said_and_not_blamed_on_its_server_pc():
    """The Worker before 2.1.54 shows the group to any PC of the account and refuses its place apart."""
    client = FakeClient()
    client.act = lambda *a, **k: (_ for _ in ()).throw(refusal('full'))
    result, reports = joining(client, [a_group()])
    assert result == {'status': 'failed'} and reports[-1][1] == cloud_groups.TEXT['full']


def test_a_busy_cloud_never_ends_a_join_nor_tells_to_delete_the_group():
    """Second review of #1012: «server» is also the cloud's own failure; TEXT['server'] speaks of deleting a group."""
    for code in ('too many', 'server'):
        client = FakeClient()
        client.join = lambda *a, c=code, **k: (_ for _ in ()).throw(refusal(c))
        result, reports = joining(client, [])
        assert result == {'status': 'failed', 'error': 'busy'} and reports[-1][1] == cloud_groups.TEXT['cloud no']
        # its place is refused for the moment: that is said, not «switch the server PC on»
        client = FakeClient()
        client.act = lambda *a, c=code, **k: (_ for _ in ()).throw(refusal(c))
        result, reports = joining(client, [a_group()])
        assert result['status'] == 'cancelled' and reports[-1][1] == cloud_groups.TEXT['cloud busy']


def test_an_unknown_refusal_ends_a_join():
    result, reports = joining(FakeClient(), [refusal('something new')])
    assert result == {'status': 'failed'} and reports[-1][0] == 'failed'


class OldCloud(FakeClient):
    """The cloud of 2.1.53: takes every word and keeps only those it knows (its group.js, «station» and «hub»)."""

    keeps = {'station': ('node', 'wgKey', 'name'), 'hub': ('node', 'key', 'endpoints', 'applied')}

    def act(self, session, gid, action, body=None):
        answer = super().act(session, gid, action, body)
        kept = {k: v for k, v in (body or {}).items() if k in self.keeps.get(action, ())}
        if action == 'hub':
            self.group['hub'] = {**self.group['hub'], **kept, 'account': 'o' * 32}
        for member in self.group['members']:
            for mine in member['stations']:
                if action == 'hub':
                    mine['wgAddress'] = body['addresses'].get(mine['node'], mine['wgAddress'])
                elif action == 'station' and mine['node'] == body['node']:
                    mine.update(kept)
        return answer

    def said(self, action):
        return [body for a, body in (c for c in self.calls if len(c) == 2) if a == action]


class NewCloud(OldCloud):
    keeps = {k: v + ('ssh', 'meet', 'v') for k, v in OldCloud.keeps.items()}


def an_hour_of_reads(tmp_path, monkeypatch, client, hub_too):
    """(the group, its clock, the PC's words) after 720 reads, 5 s apart."""
    state, hub, _ = wg_group(tmp_path, monkeypatch)
    one = station(1, '10.47.0.4')
    client.group = a_group(one, hub_node=state.node_id)
    own = {'node': state.node_id, 'wgKey': hub.hub_key()} if hub_too else {k: one[k] for k in ('node', 'wgKey')}
    own.update(name=one['name'], ssh='ssh-ed25519 ' + 'A' * 68, meet='c' * 32, v='2.1.54')
    now = {'t': 1000.0}
    monkeypatch.setattr(cloud_groups.time, 'monotonic', lambda: now['t'])
    group = cloud(tmp_path, client)
    group.this_station = lambda: dict(own)
    group.link('g' * 32, (state, hub) if hub_too else None)
    for _ in range(710):
        now['t'] += 5
        group.refresh()
    return group, now, own


@pytest.mark.parametrize('hub_too', [True, False])
@pytest.mark.parametrize('client', [OldCloud, NewCloud])
def test_an_older_cloud_is_not_told_the_same_words_at_every_read(tmp_path, monkeypatch, client, hub_too):
    """The cloud before 2.1.54 keeps no SSH key, mailbox and version of a PC: they were said at every read, 600 writes
    an hour went in 46 minutes and then the group could not be read at all (measured on that cloud, 2026-12-28)."""
    client, kind = client(), 'hub' if hub_too else 'station'
    group, now, own = an_hour_of_reads(tmp_path, monkeypatch, client, hub_too)
    first = len(client.said(kind))
    # (the hub says once more: the addresses it gave)
    assert 1 <= first <= 2 and all(client.said(kind)[0][k] == own[k] for k in ('ssh', 'meet', 'v'))
    old = type(client) is OldCloud
    now['t'] += 3600
    group.refresh()
    assert len(client.said(kind)) == first + old, 'said again after an hour, only where it is not kept'
    own['meet'] = 'd' * 32
    group.refresh()
    assert client.said(kind)[-1]['meet'] == 'd' * 32, 'a changed word is said at once'


def test_words_the_cloud_kept_and_lost_are_said_again_at_once(tmp_path, monkeypatch):
    client = NewCloud()
    group, _, _ = an_hour_of_reads(tmp_path, monkeypatch, client, False)
    assert len(client.said('station')) == 1
    client.group['members'][1]['stations'][0].pop('meet')  # the owner gave the PC its place back, a restored copy, …
    group.refresh()
    assert len(client.said('station')) == 2


def test_the_groups_server_the_cloud_knows_by_another_mailbox_is_told_what_to_do(tmp_path):
    """Its key store was cleared: nothing on this PC can bring the old mailbox back, and it must not be silent."""

    class Other(FakeClient):
        lost = True

        def read(self, session, gid, since=-1):
            if self.lost:
                error = cloud_api.CloudError('station')
                error.answer = {'state': 'other'}
                raise error
            return super().read(session, gid, since)

    client = Other(a_group(station(1)))
    group = cloud(tmp_path, client)
    group.link('g' * 32)
    assert group.message == '', 'a member: its own way back (the password)'
    group.hub = (None, None)
    group.refresh()
    assert group.message == cloud_groups.TEXT['server lost']
    group.hub, client.lost = None, False
    group.refresh()
    assert group.message == ''
