from account import AccountRuntime
from group_runtime import GroupRuntime
from group_sync import GroupSync, fingerprint
from test_group_server import FakeController


class FakeDevices:
    def __init__(self, records=()):
        self.rows = {r['id']: dict(r) for r in records}
        self.activeId = ''

    def group_records(self):
        return [{k: v for k, v in r.items() if k != 'addedBy'} for r in self.rows.values()]

    def apply_group_record(self, record):
        self.rows[record['id']] = {
            k: record.get(k)
            for k in ('id', 'name', 'type', 'host', 'port', 'connection', 'identity', 'streams', 'archived', 'addedBy')
        }
        return True


class FakeConnections:
    def __init__(self):
        self.links = {}
        self.zt = []

    def links_for(self, did):
        return dict(self.links.get(did, {}))

    def apply_links(self, did, links):
        self.links[did] = dict(links)
        return True

    def set_group_zerotier(self, did, network, node):
        self.links[did] = {'ztNetwork': network, 'ztNode': node}
        self.zt.append((did, network, node))
        return True


CAM = {
    'id': 'c1',
    'name': 'Орел',
    'type': 'OpenIPC',
    'host': '192.168.1.10',
    'port': 80,
    'connection': 'Network',
    'identity': {},
    'streams': [],
    'archived': False,
}


def test_sync_sends_only_real_changes():
    devices, conns = FakeDevices([CAM]), FakeConnections()
    sync = GroupSync(devices, conns.links_for, conns.apply_links, clock=lambda: 50)
    changes = sync.changes()
    assert [c['id'] for c in changes] == ['c1'] and changes[0]['updatedAt'] == 50
    sync.sent(changes[0])
    assert sync.changes() == []
    devices.rows['c1']['name'] = 'Орел 2'
    assert [c['name'] for c in sync.changes()] == ['Орел 2']
    remote = dict(CAM, id='c2', name='Сокіл-кам', addedBy='Беркут', links={})
    assert sync.apply([remote]) == ['c2'] and devices.rows['c2']['addedBy'] == 'Беркут'
    assert 'c2' not in [c['id'] for c in sync.changes()], 'a camera that came from the server is not sent back'
    assert fingerprint(remote) == sync.agreed['c2']


def make_owner(tmp_path, devices, conns, joins=None):
    account = AccountRuntime(tmp_path / 'accounts.json')
    ctl = FakeController()
    group = GroupRuntime(account, ctl, tmp_path / 'g.json', serve=False, run_async=False)
    group.attach(devices, conns, joins)
    group.start()
    account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Група')
    return group, ctl


def test_owner_shares_cameras_and_sees_other_pilots_flying(tmp_path):
    devices, conns = FakeDevices([CAM]), FakeConnections()
    group, ctl = make_owner(tmp_path, devices, conns)
    state = group._state
    group.syncNow()
    assert [c['addedBy'] for c in state.cameras()] == ['Сокіл']
    # Another pilot joins, adds a camera and flies the owner's one.
    code, body = state.request('1122334455', {'secret': state.data['secret'], 'callsign': 'Орел'})
    state.decide(body['requestId'], True)
    state.put_camera('1122334455', dict(CAM, id='c2', name='Беркут-кам', updatedAt=10))
    assert state.flight('1122334455', 'c1', True)[0] == 200
    group.syncNow()
    assert devices.rows['c2']['addedBy'] == 'Орел'
    assert group.flights == {'c1': 'Орел'}
    devices.activeId = 'c1'
    group.syncNow()
    assert 'Орел' in group.message, 'the owner is told who flies the camera'
    assert state.flight('1122334455', 'c1', False)[0] == 200
    group.syncNow()
    assert group.flights == {} and state.flight('1122334455', 'c1', True)[0] == 409, 'now the owner flies it'


def test_a_camera_is_put_into_the_group_network(tmp_path):
    devices, conns = FakeDevices([CAM]), FakeConnections()
    asked = []

    def join(did, network):
        asked.append((did, network))
        return {'state': 'joined', 'node': '5566778899', 'network': network}

    group, ctl = make_owner(tmp_path, devices, conns, join)
    group.syncNow()
    main = group._state.data['mainNetwork']
    assert asked == [('c1', main)]
    assert conns.zt == [('c1', main, '5566778899')]
    assert ctl.networks[main]['members']['5566778899']['authorized']
    group.syncNow()
    assert len(asked) == 1, 'not asked again once in the network'


def test_flight_lock_expires_without_heartbeat(tmp_path):
    from group_server import GroupServerState

    now = [100.0]
    state = GroupServerState(tmp_path / 's.json', FakeController(), clock=lambda: now[0])
    state.create('Г', {'callsign': 'Сокіл'})
    state.data['members']['1122334455'] = {'callsign': 'Орел', 'nodeId': '1122334455'}
    assert state.flight('1122334455', 'c1', True)[0] == 200
    assert state.flight(state.node_id, 'c1', True)[0] == 409
    now[0] += 60
    assert state.flight(state.node_id, 'c1', True)[0] == 200, 'a station that went silent loses the lock'
