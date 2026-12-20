from account import AccountRuntime
from group_runtime import GroupRuntime
from group_sync import GroupSync, fingerprint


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

    def links_for(self, did):
        return dict(self.links.get(did, {}))

    def apply_links(self, did, links):
        self.links[did] = dict(links)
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


def make_owner(tmp_path, monkeypatch, devices, conns):
    import group_server
    import test_wireguard_hub as twh

    hub = twh.hub(tmp_path, twh.FakeBackend())
    hub.checkReach()
    monkeypatch.setattr(group_server, 'WIREGUARD_HUB', hub)
    account = AccountRuntime(tmp_path / 'accounts.json')
    group = GroupRuntime(account, tmp_path / 'g.json', serve=False, run_async=False)
    group.wireguard_hub = hub
    group.attach(devices, conns, data_folder=tmp_path / 'data')
    group.start()
    account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Група')
    group.setUp(account.lastCreatedId, 'sokil-pass')
    assert group.status == 'ready'
    return group, hub


def test_owner_shares_cameras_and_sees_other_pilots_flying(tmp_path, monkeypatch):
    from test_group_server import ask, node

    devices, conns = FakeDevices([CAM]), FakeConnections()
    group, hub = make_owner(tmp_path, monkeypatch, devices, conns)
    state = group._state
    group.syncNow()
    assert [c['addedBy'] for c in state.cameras()] == ['Сокіл']
    # Another pilot joins, adds a camera and flies the owner's one.
    code, body = ask(state, 5, callsign='Орел', email='o@x.com', password='orel-pass-1')
    state.decide(body['requestId'], True)
    other = node(5)
    state.put_camera(other, dict(CAM, id='c2', name='Беркут-кам', updatedAt=10))
    assert state.flight(other, 'c1', True)[0] == 200
    group.syncNow()
    assert devices.rows['c2']['addedBy'] == 'Орел'
    assert group.flights == {'c1': 'Орел'}
    devices.activeId = 'c1'
    group.syncNow()
    assert 'Орел' in group.message, 'the owner is told who flies the camera'
    assert state.flight(other, 'c1', False)[0] == 200
    group.syncNow()
    assert group.flights == {} and state.flight(other, 'c1', True)[0] == 409, 'now the owner flies it'


def test_flight_lock_expires_without_heartbeat(tmp_path, monkeypatch):
    from test_group_server import wg_group

    now = [100.0]
    state, _hub, _backend = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    state.data['members']['1122334455'] = {'callsign': 'Орел', 'nodeId': '1122334455'}
    assert state.flight('1122334455', 'c1', True)[0] == 200
    assert state.flight(state.node_id, 'c1', True)[0] == 409
    now[0] += 60
    assert state.flight(state.node_id, 'c1', True)[0] == 200, 'a station that went silent loses the lock'


def test_personal_settings_travel_and_restart_after_coming_in(tmp_path):
    from settings_sync import FileSet

    folder = tmp_path / 'data'
    folder.mkdir()
    (folder / 'osd-presets.json').write_text('{"a": 1}', encoding='utf-8')
    clock = [100]
    mine = FileSet(folder, ('osd-presets.json',), folder / 'sync.json', 'me', clock=lambda: clock[0])
    blob = mine.outgoing()
    assert blob == {'files': {'osd-presets.json': '{"a": 1}'}, 'at': 100}
    mine.sent(blob)
    assert mine.outgoing() is None
    other = tmp_path / 'other'
    theirs = FileSet(other, ('osd-presets.json',), other / 'sync.json', 'me')
    assert theirs.incoming(blob), 'a new PC writes the pilot settings and restarts'
    assert (other / 'osd-presets.json').read_text(encoding='utf-8') == '{"a": 1}'
    assert not theirs.incoming(blob), 'the same settings again change nothing'


def test_owner_restarts_for_settings_from_another_station_but_not_in_flight(tmp_path, monkeypatch):
    devices, conns = FakeDevices([CAM]), FakeConnections()
    group, _hub = make_owner(tmp_path, monkeypatch, devices, conns)
    restarts = []
    group.restartRequested.connect(lambda: restarts.append(1))
    group.syncNow()
    assert restarts == []
    state = group._state
    devices.activeId = 'c1'
    state.put_settings(state.node_id, 'me', {'files': {'osd-presets.json': '{"from": "laptop"}'}, 'at': 9_999_999_999})
    group.syncNow()
    assert restarts == [], 'never during a flight'
    devices.activeId = ''
    group.syncNow()
    assert restarts == [1]
    assert (tmp_path / 'data' / 'osd-presets.json').read_text(encoding='utf-8') == '{"from": "laptop"}'


def test_a_broken_settings_file_from_the_server_is_never_written(tmp_path):
    from settings_sync import FileSet

    folder = tmp_path / 'data'
    folder.mkdir()
    (folder / 'osd-presets.json').write_text('{"presets": []}', encoding='utf-8')
    (folder / 'map-marks.json').write_text('[]', encoding='utf-8')
    mine = FileSet(folder, ('osd-presets.json', 'map-marks.json'), folder / 'sync.json', 'me')
    blob = {'files': {'osd-presets.json': '{"presets": null}', 'map-marks.json': '[{"cut'}, 'at': 50}
    assert not mine.incoming(blob), 'nothing changed: no restart'
    assert (folder / 'osd-presets.json').read_text(encoding='utf-8') == '{"presets": []}'
    assert (folder / 'map-marks.json').read_text(encoding='utf-8') == '[]'
    group = FileSet(folder, ('presets.json',), folder / 'sync.json', 'group')
    assert not group.incoming({'files': {'presets.json': '[1]'}, 'at': 60})
    assert not (folder / 'presets.json').exists()


def test_changes_not_yet_sent_are_never_overwritten_by_the_server(tmp_path, monkeypatch):
    devices, conns = FakeDevices([CAM]), FakeConnections()
    group, _hub = make_owner(tmp_path, monkeypatch, devices, conns)
    local = tmp_path / 'data' / 'osd-presets.json'
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text('{"mine": 1}', encoding='utf-8')
    server_copy = {'files': {'osd-presets.json': '{"older": 1}'}, 'at': 9_999_999_999}
    group._on_synced(
        {'me': group._state.node_id, 'settingsPending': ['me'], 'settingsSent': [], 'settings': {'me': server_copy}}
    )
    assert local.read_text(encoding='utf-8') == '{"mine": 1}', 'the upload failed: sent again next time'
    group._on_synced(
        {'me': group._state.node_id, 'settingsPending': [], 'settingsSent': [], 'settings': {'me': server_copy}}
    )
    assert local.read_text(encoding='utf-8') == '{"older": 1}'


def test_a_camera_this_station_added_keeps_its_address_whatever_the_server_says():
    """Audit 2026-12-15, B2: the server's copy of this station's own camera never moves it elsewhere here."""
    devices, conns = FakeDevices([dict(CAM, identity={'mac': 'aa', 'firmware': 'x'})]), FakeConnections()
    sync = GroupSync(devices, conns.links_for, conns.apply_links, clock=lambda: 50)
    rogue = dict(CAM, name='Нова', host='192.168.1.66', identity={'mac': 'ee', 'firmware': 'y'}, addedNode='me1')
    assert sync.apply([rogue], me='me1') == ['c1']
    row = devices.rows['c1']
    assert (row['name'], row['host'], row['identity']) == ('Нова', '192.168.1.10', {'mac': 'aa', 'firmware': 'y'})
    other = dict(rogue, id='c1', addedNode='someone')
    sync.apply([other], me='me1')
    assert devices.rows['c1']['host'] == '192.168.1.66', 'another station’s camera follows the server'


def test_group_record_of_the_camera_in_flight_waits_for_the_landing():
    """Flight safety (audit 1.3): another pilot's record never changes or archives the camera being flown."""
    devices, conns = FakeDevices([CAM]), FakeConnections()
    flying = {'on': True}
    sync = GroupSync(
        devices, conns.links_for, conns.apply_links, clock=lambda: 50, hold=lambda did: flying['on'] and did == 'c1'
    )
    sync.sent(sync.changes()[0])
    archived = dict(CAM, archived=True, host='10.0.0.9', links={})
    assert sync.apply([archived]) == [], 'held while flying'
    assert not devices.rows['c1'].get('archived') and devices.rows['c1']['host'] == '192.168.1.10'
    assert sync.changes() == [], 'the held record is not sent back over the server\'s'
    other = dict(CAM, id='c2', links={})
    assert sync.apply([other]) == ['c2'], 'other cameras still apply'
    flying['on'] = False
    assert sync.apply([archived]) == ['c1'] and devices.rows['c1']['archived'], 'applied after the landing'


def test_group_restart_waits_while_the_account_is_in_flight(tmp_path, monkeypatch):
    """Flight safety (audit 1.2): a sync that began on the home screen never restarts the station in flight."""
    devices, conns = FakeDevices([CAM]), FakeConnections()
    group, _hub = make_owner(tmp_path, monkeypatch, devices, conns)
    restarts = []
    group.restartRequested.connect(lambda: restarts.append(1))
    group._account.setInFlight(True)
    group._restart_pending = True  # a restart-worthy setting arrived earlier, the flight began meanwhile
    group._on_synced({})
    assert restarts == [] and group._restart_pending
    group._account.setInFlight(False)
    group._on_synced({})
    assert restarts == [1], 'asked again after the landing'
