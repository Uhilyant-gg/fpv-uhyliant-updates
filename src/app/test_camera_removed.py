"""«Видалити» holds (bench 2.1.46: a deleted camera was back after 3–4 s, from the group server's copy): the group's
server on this PC, a second station that still has the record, a restart, no connection, a flight."""

import gc
import sqlite3
from contextlib import closing, contextmanager

import devices as devices_module
import group_runtime
import pytest
from account import AccountRuntime
from devices_routeaware import Devices
from group_runtime import GroupRuntime
from group_server import wg_node
from group_sync import ASK, GONE, MINE
from test_group_runtime import CODE
from test_group_sync import FakeConnections
from test_wireguard_hub import key

BIRD = wg_node(key(5))  # the second station, another pilot's
LAPTOP = wg_node(key(6))  # the third one


class Station:
    """One PC: its own database, its own GroupRuntime. The owner's has the group server; a member reaches it by HTTP."""

    def __init__(self, world, folder, node=''):
        self.world, self.folder, self.node = world, folder, node
        folder.mkdir(exist_ok=True)
        self.group = None
        self.boot()

    def boot(self):
        if self.group is not None:
            self.devices.flushSeen()
        db = self.folder / 'station.db'

        class OwnDevices(Devices):
            @contextmanager
            def _connect(self):
                with closing(sqlite3.connect(db)) as connection, connection:
                    yield connection

        self.devices = OwnDevices()
        account = AccountRuntime(self.folder / 'accounts.json')
        if self.node:
            if account.mode != 'member':
                assert account.createAccount('member', 'Орел', 'o@x.com', 'Ноут', CODE.lower()) == ''
                account.update_server(status='approved', serverNode='x')
            self.group = GroupRuntime(account, self.folder / 'g.json', serve=False, run_async=False)
            self.group._my_node = self.node
        else:
            vault = self.world.vault
            self.group = GroupRuntime(account, self.folder / 'g.json', serve=False, run_async=False, vault=vault)
            self.group.wireguard_hub = self.world.hub
        self.group.attach(self.devices, FakeConnections(), data_folder=self.folder / 'data')
        self.group._sync_timer.stop()
        self.devices.flown = self.group.flown_by
        if not self.node:
            self.group.start()
            if account.mode != 'owner':
                account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Група')
                self.group.setUp(account.lastCreatedId, 'sokil-pass')
            assert self.group.status == 'ready'
        self.group._sync_timer.stop()

    def add(self, did, name, prepared=100, state='ready'):
        """A camera as «Додати» leaves it."""
        record = {
            'id': did,
            'name': name,
            'host': '192.168.1.10',
            'identity': {'onboardingState': state, 'prepared': {'v': 1, 'at': prepared}},
            'streams': [],
        }
        assert self.devices.apply_group_record(record)

    def sync(self, times=1):
        self.world.asking = self.node
        for _ in range(times):
            self.group.syncNow()

    def names(self):
        return sorted(x['name'] for x in self.devices.homeItems)


class World:
    def __init__(self, tmp_path, monkeypatch):
        import group_server
        import test_wireguard_hub as twh
        from test_group_server import FakeVault

        monkeypatch.setattr(devices_module, 'DATA', tmp_path)
        self.vault, self.asking, self.online = FakeVault(), '', True
        self.hub = twh.hub(tmp_path, twh.FakeBackend())
        self.hub.checkReach()
        monkeypatch.setattr(group_server, 'WIREGUARD_HUB', self.hub)
        monkeypatch.setattr(group_runtime, 'http_json', self.http)
        self.owner = Station(self, tmp_path / 'owner')
        self.tmp = tmp_path
        for node, callsign, email in ((BIRD, 'Орел', 'o@x.com'), (LAPTOP, 'Грім', 'g@x.com')):
            self.state.data['members'][node] = {'nodeId': node, 'callsign': callsign, 'email': email, 'role': 'pilot'}
        self.bird = Station(self, tmp_path / 'bird', BIRD)

    @property
    def state(self):
        return self.owner.group._state

    def http(self, method, url, body=None, timeout=5):
        """What group_server's handler does with a member's request."""
        if not self.online:
            raise OSError('no route')
        path, state, me = '/' + url.split('/', 3)[3], self.state, self.asking
        if (method, path) == ('GET', '/v1/cameras'):
            return 200, {'cameras': state.cameras(), 'removed': state.removed_cameras()}
        calls = {
            '/v1/cameras': lambda: state.put_camera(me, body['camera']),
            '/v1/cameras/remove': lambda: state.remove_camera(me, body['camera']),
            '/v1/flight': lambda: state.flight(me, body['cameraId'], body['active']),
        }
        return calls[path]() if path in calls else (200, {})


@pytest.fixture
def world(tmp_path, monkeypatch):
    yield World(tmp_path, monkeypatch)
    gc.collect()


def test_a_deleted_camera_stays_deleted(world):
    owner, bird = world.owner, world.bird
    owner.add('c1', 'Дрін')
    owner.add('c2', 'Термал')
    owner.sync()
    bird.sync()
    assert owner.names() == bird.names() == ['Дрін', 'Термал']
    assert owner.devices.forgetDevice('c1')
    owner.sync(3)
    assert owner.names() == ['Термал'] and [c['id'] for c in world.state.cameras()] == ['c2']
    owner.boot()  # the station restarts
    owner.sync(2)
    assert owner.names() == ['Термал']
    bird.boot()  # nothing agreed yet: it sends everything it has, the deleted camera too
    bird.sync()
    owner.sync()
    assert owner.names() == ['Термал'] == bird.names(), 'the group has no such camera any more, on every station'
    bird.boot()
    bird.sync(2)
    owner.sync(2)
    assert owner.names() == ['Термал'] == bird.names()


def test_a_camera_from_the_archive_is_deleted_for_good_too(world):
    world.owner.add('c1', 'Дрін')
    world.owner.sync()
    assert world.owner.devices.archiveDevice('c1') and world.owner.devices.deleteArchived('c1')
    world.owner.sync(3)
    assert world.owner.devices.items == [] and world.state.cameras() == []


def test_deleted_without_a_connection_it_is_finished_later(world):
    bird = world.bird
    bird.add('c1', 'Дрін')
    bird.sync()
    world.online = False
    assert bird.devices.forgetDevice('c1')
    bird.sync(2)
    bird.boot()
    assert bird.group._sync.removed.ids(ASK) == ['c1']
    world.online = True
    bird.sync()
    assert world.state.cameras() == [] and bird.names() == []
    world.owner.sync()
    assert world.owner.names() == [], 'the station that added it removes it for the whole group'


def test_another_pilots_camera_goes_only_from_ones_own_list(world):
    owner, bird = world.owner, world.bird
    owner.add('c1', 'Орлан')
    owner.sync()
    bird.sync()
    assert bird.group.deleteScope('c1') == 'mine' and owner.group.deleteScope('c1') == 'all'
    assert bird.devices.forgetDevice('c1')
    bird.sync(2)
    bird.boot()
    bird.sync(2)
    assert bird.names() == [] and bird.group._sync.removed.ids(MINE) == ['c1']
    owner.sync()
    assert owner.names() == ['Орлан'] and [c['id'] for c in world.state.cameras()] == ['c1']
    bird.add('c1', 'Орлан')  # he adds it himself: it is back as before
    bird.sync(2)
    assert bird.names() == ['Орлан'] and bird.group._sync.removed.ids(MINE) == []


def test_the_owner_removes_a_pilots_camera_and_that_pilot_keeps_it_in_the_archive(world):
    owner, bird = world.owner, world.bird
    bird.add('c1', 'Орлан')
    bird.sync()
    owner.sync()
    forgotten = []
    bird.devices.deviceForgotten.connect(forgotten.append)
    assert owner.devices.forgetDevice('c1')
    owner.sync()
    bird.sync(2)
    assert bird.names() == [] and [x['id'] for x in bird.devices.archivedItems] == ['c1']
    assert forgotten == [], 'its password and presets stay: somebody else pressed «Видалити»'
    bird.boot()
    bird.sync(2)
    owner.sync()
    assert owner.names() == [] and world.state.cameras() == [], 'the archived copy does not travel'
    assert bird.devices.restoreDevice('c1')
    bird.sync()
    owner.sync()
    assert owner.names() == bird.names() == ['Орлан'], 'taken out of the archive by its pilot: in the group again'


def test_a_camera_added_or_prepared_anew_comes_back(world):
    owner, bird = world.owner, world.bird
    owner.add('c1', 'Дрін')
    owner.sync()
    bird.sync()
    owner.devices.forgetDevice('c1')
    owner.sync()
    bird.sync()
    owner.add('c1', 'Дрін', state='found')  # only seen by the search: not in the group yet
    owner.sync(2)
    assert world.state.cameras() == []
    owner.add('c1', 'Дрін-2')
    owner.sync()
    bird.sync()
    assert owner.names() == bird.names() == ['Дрін-2']
    owner.boot()
    owner.sync(2)
    assert owner.names() == ['Дрін-2'] and world.state.removed_cameras() == []
    # A station of an older version cannot say «anew»: its new preparation does, its old copy does not.
    owner.devices.forgetDevice('c1')
    owner.sync()
    old = {'id': 'c1', 'name': 'Дрін', 'identity': {'prepared': {'at': 100}}}
    assert world.state.put_camera(LAPTOP, old)[0] == 410
    assert world.state.put_camera(LAPTOP, dict(old, identity={'prepared': {'at': 101}}))[0] == 200
    owner.sync()
    assert owner.names() == ['Дрін'] and owner.group._sync.removed.ids(GONE) == []


def test_a_camera_that_is_flown_is_not_deleted_by_anyone(world):
    owner, bird = world.owner, world.bird
    owner.add('c1', 'Дрін')
    owner.sync()
    bird.sync()
    assert world.state.flight(BIRD, 'c1', True)[0] == 200
    assert not owner.devices.forgetDevice('c1'), 'known at once on the server PC, not at the next sync'
    owner.sync()
    assert owner.names() == ['Дрін'] and world.state.remove_camera(world.state.node_id, 'c1')[0] == 409
    # Deleted while the station did not know of the flight: asked again until the landing.
    assert world.state.flight(BIRD, 'c1', False)[0] == 200
    assert world.state.flight(LAPTOP, 'c1', True)[0] == 200
    assert bird.devices.forgetDevice('c1')
    world.state.data['cameras']['c1']['addedNode'] = BIRD
    bird.sync()
    assert bird.group._sync.removed.ids(ASK) == ['c1'] and len(world.state.cameras()) == 1
    # Removed from the group while this station flies it: its record waits for the landing.
    assert world.state.flight(LAPTOP, 'c1', False)[0] == 200
    bird.sync()
    assert world.state.cameras() == []
    owner.group._flights, owner.devices.flown = {}, lambda did: 'ви'
    owner.group._sync.flown = lambda did: True
    owner.sync()
    assert owner.names() == ['Дрін']
    owner.devices.flown = owner.group._sync.flown = lambda did: ''
    owner.sync()
    assert owner.names() == []


def test_a_deleted_cameras_password_stays_on_the_server(world):
    """It may be the only copy of what is on a camera that still works."""
    state, me = world.state, world.state.node_id
    world.owner.add('c1', 'Дрін')
    world.owner.sync()
    state.camera_password(me, propose={'c1': [{'p': 'onthecamera11', 'at': 5}], 'c2': [{'p': 'anotherone22', 'at': 5}]})
    world.owner.devices.forgetDevice('c1')
    world.owner.sync()
    for _ in range(12):  # «Вийти на всіх інших ПК», stations leaving: nobody puts these on a camera out of the group
        assert state.camera_password(me, rotate=True)[0] == 200
    cams = state.camera_password(me)[1]['cameras']
    assert [g['p'] for g in cams['c1']] == ['onthecamera11'] and len(cams['c2']) == 8
    world.owner.add('c1', 'Дрін')
    world.owner.sync()
    gens = [g['p'] for g in state.camera_password(me)[1]['cameras']['c1']]
    assert gens[0] == 'onthecamera11' and len(gens) == 2, 'back in the group: the change that waited is made'
