"""camera_prepare writes the stations a camera lets in (camera_peers; plan «прямі тунелі», PR 7): once, whole, on the
ground, confirmed in the same session; a camera or a group that is not ready keeps the way before."""

import camera_peers
import camera_prepare
import pytest
import station_ssh_key
import wireguard_hub
from group_server import wg_node
from test_camera_peers import key, ssh, station
from test_camera_prepare import Camera, Passwords, camera_item, make

CAMERA_KEY = 'Z' * 43 + '='
BOX = 'b' * 32
HUB_CONFIG = 'address=10.47.1.0/16\nallowed=10.47.0.0/16\nhub_key=' + 'H' * 43 + '=\nendpoint=192.168.1.2:51847\n'


class Hub:
    """wireguard_hub.WireGuardHub as camera_prepare uses it; n: which station of the tests this PC is."""

    def __init__(self, n=1, member=True):
        self.n, self.member, self.direct = n, member, []
        self.own_n, self.camera_n, self.refuse_n = 0, [], False

    def ready(self):
        return True

    def settled(self):
        return True

    def signature(self):
        return 'sig'

    def address_of(self, camera_id):
        return '10.47.1.0'

    def camera_config(self, camera_id, camera_key, has=None):
        return HUB_CONFIG

    def own_key(self):
        return key(self.n)

    def direct_address(self):
        return f'10.64.{self.own_n}.{self.n + 2}'

    def direct_own_n(self, n):
        if self.refuse_n:
            return False
        self.own_n = n
        return True

    def direct_box(self):
        return f'{self.n:032x}'

    def member_now(self):
        return self.member

    def direct_camera(self, camera_id, camera_key, box=None, n=None):
        self.direct.append((camera_id, camera_key, box))
        self.camera_n.append(n)
        return '10.72.0.9'


class KeyStore(Passwords):
    def __init__(self, n=1):
        super().__init__()
        self.ssh_key = type('K', (), {'public_line': lambda _self: ssh(n) + ' uhyliant-station'})()


class Uhwg(Camera):
    """A camera with the direct tunnels (``api``: what its uhwg says)."""

    def __init__(self, api=2, armed=False, **kw):
        super().__init__(**kw)
        self.api, self.armed = api, armed
        # kept_lost: its writer's «it is me» does not arrive (the session went with the link); takes_back: the camera
        # then puts back what it had; renew / looked / box: what its status says
        self.kept_lost, self.takes_back, self.renew, self.looked, self.box, self.before = 0, False, False, -1, BOX, None
        self.conf, self.peers, self.keys, self.pending, self.applied, self.kept, self.refuse_code = (
            '',
            [],
            '',
            '',
            [],
            [],
            0,
        )

    def shell(self, host, user, password):
        session = super().shell(host, user, password)
        camera, run = self, session.run
        if camera.takes_back and camera.pending and camera.before:
            # nobody said «it is me» in 120 s: what it had comes back by itself
            camera.conf, camera.peers, camera.keys = camera.before
            camera.pending, camera.before = '', None

        def answer(command):
            if command == camera_peers.STATUS_COMMAND:
                api = f'api={camera.api}\nbox={camera.box}\n' if camera.api else ''
                more = f'renew={"yes" if camera.renew else "no"}\nlooked={camera.looked}\n'
                return (
                    0,
                    f'pub={CAMERA_KEY}\n{api}pending={"yes" if camera.pending else "no"}\nflying=no\n{more}state=up\n',
                )
            if command == wireguard_hub.PUBKEY_COMMAND:
                return 0, CAMERA_KEY + '\n'
            if command == camera_peers.PEER_LIST_COMMAND:
                return 0, ''.join(
                    f'peer={k} allowed={a}/32 meet={b or "-"} endpoint=- handshake=-1\n' for k, a, b in camera.peers
                )
            if command == f'cat {wireguard_hub.CAMERA_CONFIG} 2>/dev/null':
                return 0, camera.conf
            if command in (station_ssh_key.READ_CAMERA_KEYS, camera_peers.OPEN_KEYS_COMMAND):
                return 0, camera.keys
            if command.endswith('| /usr/bin/uhwg apply'):
                if camera.refuse_code:
                    return camera.refuse_code, ''
                text = command[len("printf '%s' '") : -len("' | /usr/bin/uhwg apply")]
                lines = text.splitlines()
                camera.before = camera.before or (camera.conf, camera.peers, camera.keys)
                if camera.renew and any(x.startswith('word=') for x in lines):
                    camera.renew, camera.box = False, 'e' * 32  # a new secret: a new mailbox id
                camera.applied.append(lines)
                camera.conf = ''.join(
                    x + '\n' for x in lines if x.split('=')[0] in ('address', 'allowed', 'hub_key', 'endpoint')
                )
                camera.peers = sorted(
                    (p[0], p[1].split('/')[0], '' if p[2] == '-' else p[2])
                    for p in (x[len('peer=') :].split() for x in lines if x.startswith('peer='))
                )
                if any(x.startswith('sshkey=') for x in lines):
                    camera.keys = ''.join(x[len('sshkey=') :] + '\n' for x in lines if x.startswith('sshkey='))
                camera.pending = next(x[3:] for x in lines if x.startswith('by='))
                return 0, ''
            if command.startswith('/usr/bin/uhwg kept '):
                node = command.split()[-1]
                if camera.kept_lost:
                    camera.kept_lost -= 1
                    return 255, ''
                camera.kept.append(node)
                if camera.pending != node:
                    return 2, ''
                camera.pending, camera.before = '', None
                return 0, ''
            if command == camera_peers.LOOK_NOW:
                camera.asked_now = getattr(camera, 'asked_now', 0) + 1
                return 0, ''
            if '| /usr/bin/uhwg set' in command:
                camera.conf = ''.join(x + '\n' for x in command.split("'")[3::2] if '=' in x)
                return 0, ''
            if 'uhagent.armed' in command or 'armed' in command and camera.armed:
                return 0, 'armed=1'
            return run(command)

        session.run = answer
        return session


def group_access(*stations, word='', hub=None, names=None, whole=True, own=()):
    """whole: every PC of the group said its own key (cloud); own: the way back of the camera's own account."""
    return lambda device_id, camera_key, box: {
        'state': 'ok',
        'stations': [station(n) for n in stations],
        'hub': hub,
        'word': word,
        'address': '',
        'names': names or {},
        'whole': whole,
        'own': list(own),
    }


def prepared(devices):
    """The camera is on the home screen as it was just prepared."""
    item = devices.items[0]
    item['openipcIdentity'] = {'prepared': devices.prepared['c1']}
    item['onboardingState'] = 'ready'
    return item


def test_the_group_s_stations_are_written_once_whole_and_confirmed():
    camera, hub = Uhwg(), Hub(1)
    names = {wg_node(key(2)): 'Грім · ПК 2'}
    prep, devices = make(
        camera, passwords=KeyStore(1), wireguard=hub, access=group_access(1, 2, names=names), access_sig=lambda d: 's1'
    )
    said = []
    prep.stationAdded.connect(lambda device_id, who: said.append((device_id, who)))
    prep.check()
    noted = dict(devices.prepared['c1']['peers'])
    assert abs(noted.pop('at') - __import__('time').time()) < 60, 'when it was looked at'
    assert noted == {'state': 'ok', 'stations': 2, 'kept': True, 'word': False, 'sig': 's1'}
    assert len(camera.applied) == 1 and camera.kept == [wg_node(key(1))], 'kept in the same session'
    lines = camera.applied[0]
    assert lines[-1] == f'by={wg_node(key(1))}' and sum(x.startswith('peer=') for x in lines) == 2
    assert [x for x in lines if x.startswith('address=')][-1].startswith('address=10.7'), 'its direct address too'
    assert camera.keys.splitlines() == [f'{ssh(n)} uh-{wg_node(key(n))}' for n in (1, 2)]
    assert hub.direct == [('c1', CAMERA_KEY, BOX)], 'the camera is this station\'s own peer from now'
    assert said == [('c1', 'Грім · ПК 2')] and 'Грім · ПК 2' in prep.access_notes()[0], 'the pilot is told who got in'
    assert devices.prepared['c1']['cloudPass'] == {'state': 'direct'}, 'the pass of the way before is not put there'
    # nothing changed: looked at when due, nothing written, no flash wear
    prepared(devices)
    prep._wg_next.clear()
    prep.check()
    assert len(camera.applied) == 1 and camera.kept == [wg_node(key(1))]
    # the group got a third station: the list changes → written again, whole
    prep._access, prep._access_sig = group_access(1, 2, 3), lambda d: 's2'
    prep.check()
    assert len(camera.applied) == 2 and len(camera.peers) == 3 and devices.prepared['c1']['peers']['sig'] == 's2'
    # a station taken out: it is not in what is written
    prepared(devices)
    prep._access, prep._access_sig = group_access(1, 3), lambda d: 's3'
    prep._wg_next.clear()
    prep.check()
    assert [p[0] for p in camera.peers] == sorted([key(1), key(3)])
    assert f'uh-{wg_node(key(2))}' not in camera.keys


def test_only_a_firmware_before_it_keeps_the_way_before():
    """A camera whose firmware has no station lists is prepared as ever (it must stay reachable to be updated). One
    that has them is never written the way before, also when the cloud is silent: it keeps what it holds."""
    for camera, access, state in (
        (Uhwg(api=0), group_access(1, 2), 'old'),
        (Uhwg(), lambda *a: {'state': 'wait'}, 'wait'),
    ):
        prep, devices = make(camera, passwords=KeyStore(1), wireguard=Hub(1), access=access, access_sig=lambda d: 's')
        prep.check()
        assert camera.applied == [] and camera.kept == []
        assert devices.prepared['c1']['peers']['state'] == state
        assert (devices.prepared['c1']['cloudPass'].get('state') == 'direct') == (state == 'wait')


def test_a_station_outside_the_list_writes_nothing():
    camera = Uhwg()
    prep, devices = make(
        camera, passwords=KeyStore(4), wireguard=Hub(4), access=group_access(1, 2), access_sig=lambda d: 's'
    )
    prep.check()
    assert camera.applied == [] and devices.prepared['c1']['peers']['state'] == 'not-listed'


def test_the_group_server_s_pc_writes_the_list_and_is_never_in_it():
    camera, hub = Uhwg(), Hub(9, member=False)
    prep, devices = make(
        camera, passwords=KeyStore(9), wireguard=hub, access=group_access(1, 2), access_sig=lambda d: 's'
    )
    prep.check()
    assert [p[0] for p in camera.peers] == sorted([key(1), key(2)]), 'its key is the hub\'s peer already'
    assert camera.keys.splitlines()[-1] == f'{ssh(9)} uh-{wg_node(key(9))}' and camera.kept == [wg_node(key(9))]
    assert hub.direct == [], 'it talks to the camera through its hub'
    # a PC that is the hub of its own cameras, in no group: nothing to write
    camera, hub = Uhwg(), Hub(9, member=False)
    prep, devices = make(
        camera, passwords=KeyStore(9), wireguard=hub, access=lambda *a: {'state': 'alone'}, access_sig=lambda d: 'alone'
    )
    prep.check()
    assert camera.applied == [] and devices.prepared['c1']['peers']['state'] == 'hub'


def test_a_camera_in_no_group_gets_this_station_beside_what_it_has():
    camera, hub = Uhwg(), Hub(1)
    camera.peers = [(key(5), '10.64.0.7', '')]
    prep, devices = make(
        camera, passwords=KeyStore(1), wireguard=hub, access=lambda *a: {'state': 'alone'}, access_sig=lambda d: 'alone'
    )
    prep.check()
    assert [p[0] for p in camera.peers] == sorted([key(1), key(5)]) and camera.keys == '', 'the logins are not touched'
    assert hub.direct == [('c1', CAMERA_KEY, BOX)]


def test_the_cloud_s_word_goes_with_the_list_and_what_was_not_confirmed_is_confirmed_first():
    camera = Uhwg()
    camera.pending = wg_node(key(1))  # written before, the link went away before «kept»
    prep, devices = make(
        camera, passwords=KeyStore(1), wireguard=Hub(1), access=group_access(1, word='c' * 32), access_sig=lambda d: 's'
    )
    prep.check()
    assert camera.kept == [wg_node(key(1))] * 2, 'the earlier one first'
    assert 'word=' + 'c' * 32 in camera.applied[0] and devices.prepared['c1']['peers']['word'] is True
    prepared(devices)
    assert prep._peers_due('c1', devices.prepared['c1']), 'looked at again until the camera said the word itself'


def test_the_camera_refuses_and_nothing_is_said_done():
    for code, state in ((3, 'armed'), (4, 'full'), (2, 'failed')):
        camera = Uhwg()
        camera.refuse_code = code
        hub = Hub(1)
        prep, devices = make(
            camera, passwords=KeyStore(1), wireguard=hub, access=group_access(1, 2), access_sig=lambda d: 's'
        )
        prep.check()
        assert devices.prepared['c1']['peers']['state'] == state and camera.kept == [] and hub.direct == []
        prepared(devices)
        assert prep._peers_due('c1', devices.prepared['c1']), 'tried again'
    assert camera_item()  # fixtures of test_camera_prepare stay as they are


def _refused(code):
    """A camera that has one station and refuses the list with the second: nothing on it changed."""
    camera, group = Uhwg(), [1]
    hub = Hub(1)
    prep, devices = make(
        camera,
        passwords=KeyStore(1),
        wireguard=hub,
        access=lambda *a: group_access(*group)(*a),
        access_sig=lambda d: str(group),
    )
    prep.check()
    look_again(prep, devices)
    assert devices.prepared['c1']['peers']['state'] in ('ok', 'same')
    group.append(2)
    camera.refuse_code = code
    camera.applied.clear()
    camera.kept.clear()
    said = []
    prep.stationAdded.connect(lambda device_id, who: said.append(who))
    look_again(prep, devices)
    noted = devices.prepared['c1']['peers']
    assert noted['state'] not in ('ok', 'same', 'full') and camera.applied == [] and camera.kept == [] and said == []
    assert prep._peers_due('c1', devices.prepared['c1']), 'not done: it stays owed'
    assert prep._wg_next['c1'] <= prep._clock() + camera_prepare.RECHECK_S, 'by itself, in minutes'
    note = prep.preparedFor('c1')['note']
    camera.refuse_code = 0
    look_again(prep, devices)
    assert devices.prepared['c1']['peers']['state'] in ('ok', 'same') and len(camera.applied) == 1 and len(said) == 1
    assert 'note' not in prep.preparedFor('c1'), 'the words go with the refusal'
    return noted['state'], note


def test_a_camera_that_updates_its_firmware_is_asked_again_by_itself():
    """`uhwg apply` 5: an update or a trial of a new firmware runs, nothing was written."""
    state, note = _refused(5)
    assert state == 'busy' and 'оновлює прошивку' in note and 'місця' not in note


def test_a_key_the_camera_could_not_take_away_is_said_as_it_is():
    """`uhwg apply` 1: a key of the old list could not be taken away, nothing was written."""
    state, note = _refused(1)
    assert state == 'key-stays' and 'не змогла забрати' in note and 'місця' not in note


def test_only_zero_is_done():
    for code in (6, 127, 255, -1):
        camera = Uhwg()
        camera.refuse_code = code
        prep, devices = make(
            camera, passwords=KeyStore(1), wireguard=Hub(1), access=group_access(1, 2), access_sig=lambda d: 's'
        )
        prep.check()
        assert devices.prepared['c1']['peers']['state'] == 'failed' and camera.kept == []


def _at_home(**noted):
    """A camera on the home screen with nothing due (its list just looked at, its pass not needed) but what `noted` says."""
    prep, devices = make(
        Uhwg(), passwords=KeyStore(1), wireguard=Hub(1), access=group_access(1, 2), access_sig=lambda d: 's'
    )
    prep.check()
    item = prepared(devices)
    item['openipcIdentity']['prepared'] = dict(item['openipcIdentity']['prepared'], id=True, **noted)
    prep._checked['c1'] = prep._clock()
    prep._wg_next.clear()
    looked = []
    prep._start = lambda step, *args: looked.append(step.__name__)
    return prep, devices, looked


def test_each_thing_owed_to_a_camera_is_enough_to_look_at_it():
    """The older way's keys the camera had not finished with, and the stations' list: either one alone."""
    for noted, due in (({}, False), ({'keysLater': True}, True), ({'peers': {}}, True)):
        prep, _devices, looked = _at_home(**noted)
        prep.check()
        assert ('_wg_sync' in looked) == due, noted


def test_a_look_that_left_something_owed_waits_five_minutes():
    """Else the camera would be asked again and again with no pause: its next look is dropped only when nothing is owed."""
    ok = {'state': 'done', 'wireguard': {'state': 'ok', 'sig': 'sig'}, 'cloudPass': {'state': 'direct'}}
    for more, waits in (
        ({'keys': 'direct'}, False),
        ({'keys': 'later'}, True),
        ({'keys': 'direct', 'peers': {'state': 'failed', 'sig': 's'}}, True),
    ):
        prep, devices, _looked = _at_home()
        devices.mark_prepared = lambda device_id, value, d=devices: d.items[0].update(
            openipcIdentity={'prepared': dict(value)}
        )
        prep._wg_next['c1'] = 77
        prep._wg_done('c1', dict(ok, **more))
        assert ('c1' in prep._wg_next) == waits, more
        assert bool(devices.items[0]['openipcIdentity']['prepared'].get('keysLater')) == (more['keys'] == 'later')


def _real_devices(tmp_path, monkeypatch, prepared):
    import devices as devices_module
    from devices_routeaware import Devices

    monkeypatch.setattr(devices_module, 'DATA', tmp_path)
    monkeypatch.setattr(devices_module, 'DB', tmp_path / 'station.db')
    devices = Devices()
    did = devices.addDevice('Camera', 'Camera', '192.168.1.41', 80, 'Network', '')
    devices.mark_prepared(did, prepared)
    told = []
    devices.changed.connect(lambda: told.append('changed'))
    devices.streamsChanged.connect(lambda: told.append('streams'))
    return devices, did, told


def _record(devices, did):
    return next(x for x in devices.items if x['id'] == did)['openipcIdentity']['prepared']


@pytest.mark.parametrize('state', ['hub', 'same', 'no-hub'])
def test_looks_that_find_the_same_tell_the_screen_nothing(tmp_path, monkeypatch, state):
    """The whole screen thinks again when a camera's record is told: an open flight stood still for it every 5 minutes
    (2026-12-30). With the station's own tunnel each answer also says when it was looked at."""
    prep, _fake, _looked = _at_home()
    tunnel = state != 'no-hub'
    if tunnel:
        prep._peers_work = lambda *_: {'state': state}
    else:
        prep._wireguard = None
    devices, did, told = _real_devices(tmp_path, monkeypatch, {'v': 3, 'ours': True})
    prep._devices = devices
    clock = [1_800_000_000]
    monkeypatch.setattr(camera_prepare.time, 'time', lambda: clock[0])

    def look():
        peers = prep._peers_step(None, did)
        cloud = {'state': 'ok', 'hash': 'h', 'cloud': False}
        prep._wg_done(did, {'state': 'done', 'keys': 'no-group', 'peers': peers, 'cloudPass': cloud})

    look()
    assert told == ['changed', 'streams'], 'the list and the pass together'
    assert ('at' in _record(devices, did)['peers']) == tunnel
    told.clear()
    for _ in range(3):
        clock[0] += 300
        look()
        assert _record(devices, did)['peers'].get('at', clock[0]) == clock[0], 'when it was looked at is kept'
    assert told == []
    kept = _record(devices, did)
    devices._load()
    assert _record(devices, did) == kept, 'and written down'


def test_the_same_answer_still_brings_a_camera_home_with_its_stream(tmp_path, monkeypatch):
    record = {'v': 3, 'ours': True, 'cloudPass': {'state': 'ok', 'hash': 'h', 'cloud': False}}
    prep, _fake, _looked = _at_home()
    devices, did, _told = _real_devices(tmp_path, monkeypatch, record)
    prep._devices = devices
    devices.set_onboarding(did, 'adding')
    with devices._connect() as d:
        d.execute('DELETE FROM streams')
    prep._wg_done(did, {'state': 'done', 'cloudPass': record['cloudPass']})
    item = next(x for x in devices.items if x['id'] == did)
    assert item['onboardingState'] == 'ready'
    assert [s['device_id'] for s in devices.streams] == [did]


def test_a_busy_camera_s_pass_is_not_written_down_as_an_answer():
    """An update runs on it: what is known about its pass stays, and it is asked again after the update."""
    prep, devices, _looked = _at_home(cloudPass={'state': 'ok', 'hash': 'h', 'cloud': True})
    marked = []
    devices.mark_prepared = lambda device_id, value: marked.append(dict(value))
    prep._wg_done('c1', {'state': 'done', 'keys': 'same', 'cloudPass': {'state': 'busy'}})
    assert all(m['cloudPass']['state'] == 'ok' for m in marked)
    assert 'оновлює прошивку' in prep._refusals['c1'], 'the pilot is told why'


def test_a_first_preparation_keeps_what_both_steps_said():
    """A camera with no station lists that has not finished with its keys: both notes are in its record."""
    prep, devices = make(Uhwg(), passwords=KeyStore(1), wireguard=Hub(1), access_sig=lambda d: 's')
    prep._link_steps = lambda session, device_id: {
        'wireguard': {'state': 'ok'},
        'keys': 'later',
        'cloudPass': {'state': 'ok'},
        'peers': {'state': 'old', 'sig': 's'},
    }
    prep.check()
    noted = devices.prepared['c1']
    assert noted['keysLater'] is True and noted['peers'] == {'state': 'old', 'sig': 's'}


def look_again(prep, devices):
    """The next look at a camera that is on the home screen (the first check after a preparation only writes its id)."""
    prepared(devices)
    prep._wg_next.clear()
    prep.check()
    if not prep._wg_next:
        prep.check()
    return prepared(devices)


def test_a_list_its_writer_could_not_confirm_is_not_done_and_is_confirmed_within_seconds():
    """The first list goes over the link it changes: the session may go before «it is me» arrives."""
    camera, hub = Uhwg(), Hub(1)
    camera.kept_lost = 1
    prep, devices = make(
        camera, passwords=KeyStore(1), wireguard=hub, access=group_access(1, 2), access_sig=lambda d: 's'
    )
    said = []
    prep.stationAdded.connect(lambda device_id, who: said.append(who))
    prep.check()
    noted = devices.prepared['c1']['peers']
    assert noted['state'] == 'unkept' and noted['kept'] is False and noted['tries'] == 1 and said == []
    assert camera.pending, 'the camera still waits for its writer'
    assert devices.prepared['c1']['cloudPass'] == {'state': 'direct'}, 'the way before is not written over it'
    soon = prep._wg_next.get('c1', 0)
    assert soon <= prep._clock() + camera_peers.UNKEPT_S, 'looked at again before the camera takes it back (120 s)'
    prepared(devices)
    assert prep._peers_due('c1', devices.prepared['c1'])
    look_again(prep, devices)
    noted = devices.prepared['c1']['peers']
    assert noted['state'] == 'same' and 'tries' not in noted and not camera.pending
    assert len(camera.applied) == 1, 'said «it is me», nothing written again'


def test_a_list_nobody_can_confirm_is_not_written_in_a_loop():
    camera = Uhwg()
    camera.kept_lost, camera.takes_back = 99, True
    prep, devices = make(
        camera, passwords=KeyStore(1), wireguard=Hub(1), access=group_access(1, 2), access_sig=lambda d: 's'
    )
    prep.check()
    for expected in (1, 2, 3):
        assert devices.prepared['c1']['peers']['tries'] == expected
        if expected < 3:
            look_again(prep, devices)
    assert len(camera.applied) == 3
    wait = prep._wg_next['c1'] - prep._clock()
    assert wait > camera_peers.CHECK_S - 5, 'after a few, only now and then'


def test_a_list_in_place_is_looked_at_again_now_and_then():
    camera = Uhwg()
    prep, devices = make(
        camera, passwords=KeyStore(1), wireguard=Hub(1), access=group_access(1, 2), access_sig=lambda d: 's'
    )
    prep.check()
    item = prepared(devices)
    noted = item['openipcIdentity']['prepared']['peers']
    assert not prep._peers_due('c1', item['openipcIdentity']['prepared']), 'just looked at'
    # somebody else wrote over it meanwhile (a station of an older kind, a camera reset by hand)
    camera.peers = camera.peers[:1]
    noted['at'] -= camera_peers.CHECK_S + 1
    assert prep._peers_due('c1', item['openipcIdentity']['prepared'])
    prep._wg_next.clear()
    prep.check()
    if not prep._wg_next:
        prep.check()
    assert len(camera.applied) == 2 and len(camera.peers) == 2 and devices.prepared['c1']['peers']['state'] == 'ok'
    # a note from before the checks (no time in it) is looked at once
    del noted['at']
    assert prep._peers_due('c1', {'peers': noted})


def test_a_station_left_the_group_and_the_camera_is_told_to_ask_the_cloud_now():
    """CloudGroup.left: every camera this station reaches asks the cloud at once who goes, then its list is looked
    at; the camera obeys only the cloud's answer."""
    camera = Uhwg()
    prep, devices = make(
        camera, passwords=KeyStore(1), wireguard=Hub(1), access=group_access(1, 2), access_sig=lambda d: 's'
    )
    prep.check()
    prepared(devices)
    prep.check()
    assert getattr(camera, 'asked_now', 0) == 0 and not prep._peers_due(
        'c1', prepared(devices)['openipcIdentity']['prepared']
    )
    prep.hurry()
    assert camera.asked_now == 1, 'at once, not at the five-minute pace'
    assert devices.prepared['c1']['peers']['state'] in ('ok', 'same')
    prep._wg_next.clear()
    prep.check()
    assert camera.asked_now == 1, 'once per removal'


def test_a_mailbox_secret_made_anew_takes_a_word_and_its_new_id_is_used_at_once():
    camera, hub, asked = Uhwg(), Hub(1), []
    camera.renew = True

    def access(device_id, camera_key, box, **more):
        asked.append(more)
        return group_access(1, 2, word='c' * 32 if more.get('renew') else '')(device_id, camera_key, box)

    prep, devices = make(camera, passwords=KeyStore(1), wireguard=hub, access=access, access_sig=lambda d: 's')
    prep.check()
    assert asked == [{'renew': True}]
    assert hub.direct == [('c1', CAMERA_KEY, 'e' * 32)], 'the camera is looked for under its new id, not the old one'
    # the word was given and the camera has not reached the cloud since: no new one at every look
    look_again(prep, devices)
    assert asked[-1] == {'new_word': False}
    camera.looked = 40
    look_again(prep, devices)
    assert asked[-1] == {}


def test_the_address_the_group_gave_after_a_clash_is_used():
    import direct_address

    camera, hub = Uhwg(), Hub(1)
    third = direct_address.address(CAMERA_KEY, 'camera', 2)

    def access(device_id, camera_key, box):
        return dict(group_access(1, 2)(device_id, camera_key, box), ownN=3, address=third)

    prep, devices = make(camera, passwords=KeyStore(1), wireguard=hub, access=access, access_sig=lambda d: 's')
    prep.check()
    assert hub.own_n == 3 and hub.camera_n == [2]
    assert f'address={third}/32' in camera.applied[0]
    # this station's address cannot change now (a drone is flown): nothing is written
    camera, hub = Uhwg(), Hub(1)
    hub.refuse_n = True
    prep, devices = make(camera, passwords=KeyStore(1), wireguard=hub, access=access, access_sig=lambda d: 's')
    prep.check()
    assert devices.prepared['c1']['peers']['state'] == 'wait' and camera.applied == []


def test_a_station_whose_secret_could_not_be_read_leaves_the_camera_s_lists_alone():
    """Review of PR 1058: it was taken for «no tunnel», and the older way wrote two unnamed keys over the named list."""
    camera, hub = Uhwg(), Hub(1)
    camera.keys = ''.join(f'{ssh(n)} uh-{wg_node(key(n))}\n' for n in (1, 2, 3))
    held, box = camera.keys, hub.direct_box
    hub.direct_box = lambda: ''
    prep, devices = make(
        camera, passwords=KeyStore(1), wireguard=hub, access=group_access(1, 2, 3), access_sig=lambda d: 's'
    )
    prep.check()
    noted = devices.prepared['c1']
    assert noted['peers']['state'] == 'wait'
    assert camera.keys == held and camera.applied == [] and noted['cloudPass'] == {'state': 'direct'}
    hub.direct_box = box
    prepared(devices)
    prep._wg_next.clear()
    prep.check()
    assert devices.prepared['c1']['peers']['state'] == 'ok' and len(camera.applied) == 1, 'by itself, once it is read'
    old = Uhwg(api=0)
    hub.direct_box = lambda: ''
    prep, devices = make(old, passwords=KeyStore(1), wireguard=hub, access_sig=lambda d: 's')
    prep.check()
    assert devices.prepared['c1']['peers']['state'] == 'old', 'a firmware without lists: as ever'
