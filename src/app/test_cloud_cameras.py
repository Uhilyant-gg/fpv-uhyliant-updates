"""The station registers its account's cameras in the cloud group by itself (cloud_cameras), over the real worker on
this PC (conftest.local_cloud): two accounts, two groups, no Cloudflare."""

from types import SimpleNamespace

import cloud_api
import pytest
from camera_release import TEXT, CameraRelease, ReleaseClient
from cloud_cameras import REFUSED_EVERY_S, CloudCameras
from cloud_groups import CloudGroup, GroupClient
from group_server import wg_node
from licences import camera_hashes
from PySide6.QtCore import QCoreApplication
from test_cloud_api import new_account

WG = {'owner': 'A' * 43 + '=', 'pilot': 'B' * 42 + 'A='}
NODES = {who: wg_node(key) for who, key in WG.items()}


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QCoreApplication.instance() or QCoreApplication([])


def camera(did, mac, name='', chip='', **more):
    """A camera of the station as devices.items gives it: prepared and trusted unless said otherwise."""
    identity = {'mac': mac, 'prepared': {'v': 1, 'at': 100, 'flash': {'trust': 'own'}}}
    if chip:
        identity['chip'] = chip
    identity.update(more.pop('identity', {}))
    return dict(
        {
            'id': did,
            'displayName': name or did,
            'deviceGroup': '01',
            'archived': False,
            'onboardingState': 'ready',
            'openipcIdentity': identity,
        },
        **more,
    )


def mac(n):
    return 'aa:bb:cc:dd:ee:%02x' % n


class Side:
    """One station of an account: its cameras, its copy of the group and its queue on the disk."""

    def __init__(self, url, who, session, gid, folder):
        self.url, self.who, self.session, self.gid, self.folder = url, who, session, gid, folder
        self.items, self.adders, self.idle, self.online, self.now = [], {}, True, True, 1000.0
        self.sent = []
        folder.mkdir(exist_ok=True)
        self.boot()

    def boot(self):
        """A (re)start of the program: everything from the disk again."""

        def transport(method, url, body=None, token='', timeout=10, headers=None):
            if not self.online:
                raise cloud_api.Offline()
            action = url.rsplit('/', 1)[1]
            if action in ('camera', 'uncamera', 'release'):
                self.sent.append((action, body))
            return cloud_api.http(method, url, body, token, timeout, headers)

        self.group = CloudGroup(
            '',
            lambda: self.session,
            self.folder / 'group.json',
            run_async=False,
            client=GroupClient(self.url, transport),
        )
        self.release = CameraRelease(
            '',
            lambda: self.session,
            self,
            self.folder / 'release.json',
            group=lambda: self.group.group,
            client=ReleaseClient(self.url, transport),
        )
        self.cameras = self.release.cameras = CloudCameras(
            self.group,
            self,
            self.folder / 'cameras.json',
            idle=lambda: self.idle,
            adders=lambda: (self.adders, NODES[self.who]),
            releasing=self.release.waiting,
            clock=lambda: self.now,
        )
        self.group.changed.connect(self.cameras.look)
        says(
            self, {'owner': 1, 'pilot': 2}.get(self.who, 3)
        )  # which PC it is: the cloud gives a group only to its stations
        self.group.link(self.gid)

    def look(self):
        self.group.refresh()

    def shown(self):
        """{name: the owner's call sign} as this station shows the group's cameras."""
        return {c['name']: c['callsign'] for c in self.group.cameras()}

    def take_sent(self):
        out, self.sent = self.sent, []
        return [a for a, _ in out]


@pytest.fixture
def world(local_cloud, tmp_path):
    client = GroupClient(local_cloud.url)
    client.station = lambda: '0000000000.' + 'x' * 24  # some PC of the new kind: what it may do, its account decides
    owner = new_account(client, local_cloud, 'owner@example.com')
    pilot = new_account(client, local_cloud, 'pilot@example.com')
    made = client.create(owner, 'Альфа', 'Сокіл')
    gid = made['id']
    client.act(owner, gid, 'station', {'node': NODES['owner'], 'wgKey': WG['owner'], 'name': 'ПК 1'})
    client.join(pilot, made['code'], 'Грім', {'node': NODES['pilot'], 'wgKey': WG['pilot'], 'name': 'ПК 2'})
    client.act(owner, gid, 'decide', {'account': pilot.token.split('.')[0], 'approve': True})

    def side(who, group=gid, folder=None):
        session = {'owner': owner, 'pilot': pilot}[who]
        return Side(local_cloud.url, who, session, group, tmp_path / (folder or who))

    return SimpleNamespace(client=client, owner=owner, pilot=pilot, gid=gid, side=side, url=local_cloud.url)


def test_the_station_registers_its_prepared_cameras_by_itself(world):
    one = world.side('owner')
    one.items = [
        camera('c1', mac(1), 'Ніс', chip='0123456789abcdef'),
        camera('c2', mac(2), 'Хвіст'),
        camera('c3', mac(3), 'Знайдена', onboardingState='found'),
        camera('c4', mac(4), 'Без мітки', identity={'prepared': {'v': 1, 'at': 1}}),
        camera('c5', mac(5), 'В архіві', archived=True),
        camera('c6', mac(6), 'USB', deviceGroup='02'),
    ]
    one.look()
    assert one.shown() == {'Ніс': 'Сокіл', 'Хвіст': 'Сокіл'}
    first = one.sent[0][1]
    assert [first['camera'], *first['aliases']] == camera_hashes(one.items[0]), 'the chip first, every key said'
    assert one.take_sent() == ['camera', 'camera']
    one.look()
    one.cameras.look()
    assert one.take_sent() == [], 'nothing is missing: nothing is sent'
    one.items[2]['onboardingState'] = 'ready'  # «Додати» done: the next look takes it
    one.look()
    assert one.take_sent() == ['camera'] and 'Знайдена' in one.shown()


def test_a_member_sees_the_group_s_cameras_and_never_takes_another_s_for_his(world):
    one, two = world.side('owner'), world.side('pilot')
    one.items = [camera('c1', mac(1), 'Ніс')]
    # The same camera on the pilot's station (the group server gave it), before its owner registered it.
    two.items = [camera('c1', mac(1), 'Ніс', identity={'groupAddedBy': 'Сокіл'}), camera('p1', mac(9), 'Своя')]
    two.look()
    assert two.take_sent() == ['camera'] and two.shown() == {'Своя': 'Грім'}, 'the server not heard yet: only his own'
    two.adders = {'c1': (NODES['owner'], 'Сокіл'), 'p1': (NODES['pilot'], 'Грім')}
    two.look()
    assert two.take_sent() == [] and 'Ніс' not in two.shown()
    one.adders = dict(two.adders)
    one.items.append(camera('p1', mac(9), 'Своя', identity={'groupAddedBy': 'Грім'}))
    one.look()
    two.look()
    assert one.take_sent() == ['camera']
    assert one.shown() == two.shown() == {'Ніс': 'Сокіл', 'Своя': 'Грім'}
    assert [c['name'] for c in two.group.cameras() if c['me']] == ['Своя']


def test_a_record_that_came_back_from_the_server_is_still_the_account_s_own(world):
    one = world.side('owner')
    one.items = [camera('c1', mac(1), 'Ніс', identity={'groupAddedBy': 'Сокіл'})]
    one.look()
    assert one.take_sent() == [], 'whose it is comes from the group server'
    one.adders = {'c1': ('0' * 10, 'Сокіл')}  # added by a station the cloud does not know: by the call sign
    one.look()
    assert one.take_sent() == ['camera']


def test_offline_or_signed_out_it_goes_later_also_after_a_restart(world):
    one = world.side('owner')
    one.look()
    one.online = False
    one.items = [camera('c1', mac(1), 'Ніс')]
    one.look()
    assert one.shown() == {} and one.sent == []
    one.boot()
    one.look()
    session, one.session, one.online = one.session, None, True
    one.look()
    one.cameras.look()
    assert one.sent == [], 'signed out'
    one.session = session
    one.look()
    assert one.shown() == {'Ніс': 'Сокіл'}

    # Taken away and deleted with no internet: it leaves the group later, though the station has forgotten it.
    one.online = False
    one.items.clear()
    one.cameras.forgotten('c1')
    one.look()
    one.boot()
    one.online = True
    one.look()
    assert one.shown() == {}
    one.take_sent()
    one.look()
    assert one.take_sent() == []


def test_nothing_is_sent_in_flight(world):
    one = world.side('owner')
    one.items = [camera('c%d' % n, mac(n), 'К%d' % n) for n in range(3)]
    one.idle = False
    one.look()
    assert one.sent == []
    one.idle = True
    call = one.group.camera_call

    def then_flies(*args):
        one.idle = False
        call(*args)

    one.group.camera_call = then_flies
    one.look()
    assert one.take_sent() == ['camera'], 'a flight that starts stops the rest'
    one.group.camera_call = call
    one.idle = True
    one.look()
    assert len(one.shown()) == 3


def test_the_refusals_are_said_plainly_and_asked_again_only_later(world):
    one, two = world.side('owner'), world.side('pilot')
    one.items = [camera('c1', mac(1), 'Ніс')]
    one.look()
    two.items = [camera('x1', mac(1), 'Куплена'), camera('x2', mac(2), 'Друга')]
    two.look()
    assert two.take_sent() == ['camera'], 'another account\'s in the same group is seen without asking'
    beta = world.client.create(world.pilot, 'Бета', 'Грім')['id']
    world.client.act(world.pilot, beta, 'station', {'node': NODES['pilot'], 'wgKey': WG['pilot'], 'name': 'ПК 2'})
    other = world.side('pilot', beta, 'beta')
    other.items = two.items
    other.look()
    assert other.take_sent() == ['camera', 'camera'] and other.shown() == {}, 'one refusal does not stop the other'
    owned, elsewhere = other.cameras.notes()
    assert owned.startswith('«Куплена» у хмарі належить іншому акаунту') and 'Літати можна як завжди' in owned
    assert elsewhere.startswith('«Друга» уже в іншій вашій групі') and 'Прибрати пристрій' in elsewhere
    other.look()
    assert other.take_sent() == []
    # Both reasons go away: the station finds out by itself.
    one.release.stock_written('c1')
    two.items = [camera('x2', mac(2), 'Друга', archived=True)]
    two.look()
    other.items = [camera('x1', mac(1), 'Куплена'), camera('x2', mac(2), 'Друга')]
    other.now += REFUSED_EVERY_S + 1
    other.look()
    assert other.shown() == {'Друга': 'Грім', 'Куплена': 'Грім'} and other.cameras.notes() == []


def test_a_full_group_is_said_and_a_busy_cloud_waits(world):
    one = world.side('owner')
    one.items = [camera('c1', mac(1), 'Ніс'), camera('c2', mac(2), 'Хвіст')]
    call, answers = one.group.camera_call, ['full', 'too many']
    asked = []

    def refuse(gid, action, body, done):
        asked.append(body['name'])
        done(answers.pop(0), {})

    one.group.camera_call = refuse
    one.look()
    assert asked == ['Ніс', 'Хвіст'] and 'вже 100 камер' in one.cameras.notes()[0] and len(one.cameras.notes()) == 1
    one.look()
    assert asked == ['Ніс', 'Хвіст'], 'the cloud asked to wait'
    one.group.camera_call = call
    one.now += REFUSED_EVERY_S + 1
    one.look()
    assert len(one.shown()) == 2


def test_taken_away_it_leaves_the_group_and_restored_it_comes_back(world):
    one, two = world.side('owner'), world.side('pilot')
    one.items = [camera('c1', mac(1), 'Ніс')]
    one.look()
    one.items[0]['archived'] = True  # «Прибрати пристрій», «Втрачено»
    one.look()
    assert one.shown() == {}
    one.take_sent()
    one.look()
    assert one.take_sent() == []
    # It stays its account's: nobody else can take it.
    two.items = [camera('x', mac(1), 'Чужа')]
    two.look()
    assert two.shown() == {} and 'іншому акаунту' in two.cameras.notes()[0]
    one.items[0]['archived'] = False
    one.look()
    assert one.shown() == {'Ніс': 'Сокіл'}


def test_an_old_record_of_a_camera_in_use_does_not_take_it_out(world):
    one = world.side('owner')
    one.items = [camera('old', mac(1), 'Стара', archived=True), camera('new', mac(1), 'Ніс')]
    one.look()
    one.look()
    assert one.shown() == {'Ніс': 'Сокіл'} and one.take_sent() == ['camera']
    one.items.pop(0)
    one.cameras.forgotten('old')
    one.look()
    assert one.shown() == {'Ніс': 'Сокіл'} and one.take_sent() == []


def test_only_the_owner_or_a_manager_takes_a_camera_out(world):
    one, two = world.side('owner'), world.side('pilot')
    two.items = [camera('p1', mac(9), 'Своя')]
    two.look()
    one.items = [camera('c1', mac(1), 'Ніс')]
    one.look()
    two.items.append(camera('c1', mac(1), 'Ніс', archived=True, identity={'groupAddedBy': 'Сокіл'}))
    two.take_sent()
    two.look()
    assert two.take_sent() == [], 'a pilot does not take out another\'s camera: its owner\'s station does'
    one.adders = {'p1': (NODES['pilot'], 'Грім')}
    one.items.append(camera('p1', mac(9), 'Своя', archived=True, identity={'groupAddedBy': 'Грім'}))
    one.look()
    assert one.shown() == {'Ніс': 'Сокіл'}, 'the group\'s owner took the camera out'
    two.look()
    two.look()
    assert 'Своя' not in two.shown() and two.take_sent() == [], 'its station does not put it back against him'
    two.items[0]['openipcIdentity']['prepared']['at'] = 200  # prepared anew: meant to be used
    two.look()
    assert 'Своя' in two.shown()


def test_renamed_here_it_is_renamed_there_and_two_pcs_never_argue(world):
    one, second = world.side('owner'), world.side('owner', folder='owner-2')
    one.items = [camera('c1', mac(1), 'Ніс')]
    second.items = [camera('c1', mac(1), 'Ніс')]
    one.look()
    second.look()
    assert second.take_sent() == [], 'the same account\'s other PC finds it there'
    one.items[0]['displayName'] = 'Крило'
    one.look()
    second.look()
    assert second.take_sent() == [] and second.shown() == {'Крило': 'Сокіл'}, 'the old name is not put back'
    second.items[0]['displayName'] = 'Крило'
    second.look()
    one.take_sent()
    one.look()
    assert one.take_sent() == second.take_sent() == []


def test_the_stock_firmware_frees_it_and_it_is_not_registered_again(world):
    one, second = world.side('owner'), world.side('owner', folder='owner-2')
    for side in (one, second):
        side.items = [camera('c1', mac(1), 'Ніс')]
        side.look()
    assert one.release.note_for('c1') == TEXT['leaves']
    assert one.release.stock_written('c1') == ''
    one.look()
    second.look()
    one.look()
    assert one.shown() == second.shown() == {}, 'neither PC puts it back while its record still says «prepared»'
    two = world.side('pilot')
    two.items = [camera('x', mac(1), 'Нова')]
    two.look()
    assert two.shown() == {'Нова': 'Грім'}, 'free for a new owner'


def test_the_stock_firmware_with_no_internet_frees_it_later(world):
    one = world.side('owner')
    one.look()
    one.online = False
    one.items = [camera('c1', mac(1), 'Ніс')]
    assert one.release.stock_written('c1') == '' and one.release.waiting()
    one.boot()
    one.online = True
    one.look()
    assert one.take_sent() == [], 'a camera already on the stock firmware is not registered'
    one.release.flush()
    one.look()
    assert not one.release.waiting() and one.shown() == {}
    one.items[0]['openipcIdentity']['prepared']['at'] = 200  # Uhiles again
    one.look()
    assert one.shown() == {'Ніс': 'Сокіл'}


def test_the_confirmation_says_what_the_cloud_really_does(world):
    one, two = world.side('owner'), world.side('pilot')
    one.items = [camera('c1', mac(1), 'Ніс'), camera('local', mac(5), 'Не в групі', onboardingState='found')]
    two.items = [camera('c1', mac(1), 'Ніс', identity={'groupAddedBy': 'Сокіл'})]
    two.look()
    assert two.release.note_for('c1') == '', 'not in the cloud: nothing is promised'
    one.look()
    two.look()
    assert one.release.note_for('c1') == TEXT['leaves'] and one.release.note_for('local') == ''
    assert two.release.note_for('c1') == TEXT['before'].format(who=' (Сокіл)')
    assert two.release.stock_written('c1') == TEXT['not-owner']
    two.look()
    assert two.shown() == {'Ніс': 'Сокіл'}, 'it stays the owner\'s, as said'
    one.session = None  # signed out: still the owner's own camera
    assert one.release.note_for('c1') == TEXT['leaves']
    # Refused as another account's, in a group that does not show whose it is.
    beta = world.client.create(world.pilot, 'Бета', 'Грім')['id']
    world.client.act(world.pilot, beta, 'station', {'node': NODES['pilot'], 'wgKey': WG['pilot'], 'name': 'ПК 2'})
    other = world.side('pilot', beta, 'beta')
    other.items = [camera('x1', mac(1), 'Куплена')]
    other.look()
    assert other.release.note_for('x1') == TEXT['before'].format(who='')
    # Taken out of the group, still the account's.
    three = world.side('owner', folder='owner-3')
    three.items = [camera('c7', mac(7), 'Сьома')]
    three.look()
    three.items[0]['archived'] = True
    three.look()
    assert three.release.note_for('c7') == TEXT['frees']


def test_a_broken_file_starts_anew(world):
    one = world.side('owner')
    (one.folder / 'cameras.json').write_text('{"cameras": [1], "leave": {"a": 1}, "refused": 5}', encoding='utf-8')
    one.boot()
    one.items = [camera('c1', mac(1), 'Ніс')]
    one.look()
    assert one.shown() == {'Ніс': 'Сокіл'}


def test_a_deleted_camera_leaves_the_cloud_once_and_is_not_registered_again(world):
    one, two = world.side('owner'), world.side('pilot')
    one.items = [camera('c1', mac(1), 'Ніс'), camera('c2', mac(2), 'Два')]
    one.look()
    one.take_sent()
    one.items = [x for x in one.items if x['id'] != 'c1']
    one.cameras.forgotten('c1')
    for _ in range(4):
        one.look()
    assert one.take_sent() == ['uncamera'] and one.shown() == {'Два': 'Сокіл'}
    # The group's owner removed a pilot's camera: out of the cloud's list too, while that pilot's station is off.
    two.items = [camera('p1', mac(3), 'Чужа')]
    two.look()
    one.items.append(camera('p1', mac(3), 'Чужа', identity={'groupAddedBy': 'Грім'}))
    one.look()
    one.items = [x for x in one.items if x['id'] != 'p1']
    one.cameras.forgotten('p1')
    one.look()
    assert one.shown() == {'Два': 'Сокіл', 'Чужа': 'Грім'}, 'only from this list so far'
    one.cameras.removed_for_all('p1')
    for _ in range(3):
        one.look()
    assert one.shown() == {'Два': 'Сокіл'} and one.take_sent() == ['uncamera']
    two.look()
    assert two.shown() == {'Два': 'Сокіл'} and two.take_sent() == ['camera'], 'nor does its own station put it back'


# --- the stations a camera lets in (direct tunnels, PR 7) -------------------------------------------------------
def says(side, n):
    """This PC's station as group_runtime gives it once WireGuard and the SSH key are there."""
    who = {'owner': 'A', 'pilot': 'B'}.get(side.who, 'C')
    ssh = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI' + who * 43
    station = {'node': NODES[side.who], 'wgKey': WG[side.who], 'name': f'ПК {n}', 'v': '2.2.0', 'ssh': ssh}
    secret = f'{n:048x}'  # its mailbox secret: the cloud tells by it which PC of the account calls
    side.group.this_station = lambda: dict(station, meet=__import__('meet').hub_id_for(WG[side.who], secret))
    side.group.proof = lambda: f'{NODES[side.who]}.{secret}'
    return ssh


def camera_says(url, secret, wg, word):
    """The camera's own look into its mailbox with the one-time word (uhwg, fpv-uhyliant-firmware)."""
    import meet

    box = meet.hub_id_for(wg, secret)
    status, answer = cloud_api.http('POST', f'{url}/v1/look/{box}', {'key': wg, 'word': word}, secret)
    assert status == 200, answer
    return box


def test_the_stations_of_a_camera_come_from_the_cloud(world):
    """Every PC that reads the group said which one it is (its first read does it by itself), so the list is whole."""
    one = world.side('owner')
    one.items = [camera('c1', mac(1), 'Ніс')]
    one.look()
    wg, secret = 'C' * 43 + '=', 's' * 40
    alone = one.cameras.access_for('c1', wg, 'd' * 32)
    assert alone['state'] == 'ok' and [s['node'] for s in alone['stations']] == [NODES['owner']]
    first_sig = one.cameras.access_sig('c1')
    two = world.side('pilot')
    ssh_one, ssh_two = says(one, 1), says(two, 2)
    two.look()
    one.look()
    assert one.cameras.access_sig('c1') != first_sig, 'the cameras are looked at again'
    # the cloud has not heard from the camera itself: a one-time word goes onto it with the list
    box = __import__('meet').hub_id_for(wg, secret)
    got = one.cameras.access_for('c1', wg, box)
    assert got['state'] == 'ok' and len(got['word']) == 32 and got['address'] == ''
    assert {s['node']: s['ssh'] for s in got['stations']} == {
        NODES['owner']: f'{ssh_one} uh-{NODES["owner"]}',
        NODES['pilot']: f'{ssh_two} uh-{NODES["pilot"]}',
    }
    assert got['names'][NODES['pilot']] == 'Грім · ПК 2'
    # another member's station gets the same list and never a word for a camera that is not its account's
    two.items = [camera('c1', mac(1), 'Ніс', identity={'groupAddedBy': 'x'})]
    theirs = two.cameras.access_for('c1', wg, box)
    assert theirs['state'] == 'ok' and theirs['word'] == '' and len(theirs['stations']) == 2
    # the camera said the word itself: its key and mailbox are in the group, no word any more, its address is the group's
    assert camera_says(world.url, secret, wg, got['word']) == box
    one.look()
    again = one.cameras.access_for('c1', wg, box)
    assert again['word'] == '' and again['address'].startswith('10.7') and again['ownN'] is None
    # somebody was taken off the camera: its mailbox secret is made anew, which takes a new word
    assert len(one.cameras.access_for('c1', wg, box, renew=True)['word']) == 32
    # … and none is asked for a camera that has not reached the cloud since the last one (the list all the same)
    quiet = one.cameras.access_for('c1', wg, 'e' * 32, new_word=False)
    assert quiet['state'] == 'ok' and quiet['word'] == '' and len(quiet['stations']) == 2
    assert one.cameras.access_sig('c1') != first_sig
    # offline: nothing is given, nothing is written
    one.online = False
    assert one.cameras.access_for('c1', wg, box)['state'] == 'wait'


def test_an_updated_pc_gets_back_into_its_group_by_itself(world):
    """The cloud gives a group only to a PC that says which one it is. A PC that was in the group before that rule
    says itself at its first read, with nothing typed; in a flight nothing is said."""
    old = GroupClient(world.url)  # a station of the kind before: no word of which PC it is
    with pytest.raises(cloud_api.CloudError) as refused:
        old.read(world.pilot, world.gid)
    assert refused.value.code == 'update'
    assert old.mine(world.pilot), 'its account still sees that it is in the group'
    two = world.side('pilot')
    assert two.group.group.get('members'), 'read at its first look'
    mine = next(s for m in two.group.group['members'] for s in m['stations'] if s['node'] == NODES['pilot'])
    assert mine['meet'] and mine['ssh'], 'the cloud knows its mailbox and SSH key now'
    # the same place said with another secret is another PC: nothing for it, and nothing changes
    other = GroupClient(world.url)
    other.station = lambda: f'{NODES["pilot"]}.' + 'z' * 40
    with pytest.raises(cloud_api.CloudError) as refused:
        other.read(world.pilot, world.gid)
    assert (refused.value.code, refused.value.answer.get('state')) == ('station', 'other')
    # … and a PC of the account that is not in the group is not put into it by a read
    world.client.act(world.owner, world.gid, 'unstation', {'node': NODES['pilot']})
    with pytest.raises(cloud_api.CloudError) as refused:
        two.group._client.read(world.pilot, world.gid)
    assert refused.value.code in ('station', 'barred')


def test_a_station_that_left_the_group_is_said_once_to_every_pc_that_stays(world):
    one, two = world.side('owner'), world.side('pilot')
    third = {'node': wg_node('D' * 43 + '='), 'wgKey': 'D' * 43 + '=', 'name': 'ПК 3'}
    world.client.act(world.pilot, world.gid, 'station', third)
    one.look()
    two.look()
    left = {'one': [], 'two': []}
    one.group.left.connect(lambda: left['one'].append(1))
    two.group.left.connect(lambda: left['two'].append(1))
    one.look()
    two.look()
    assert left == {'one': [], 'two': []}
    world.client.act(world.owner, world.gid, 'unstation', {'node': third['node'], 'bar': True})
    one.look()
    two.look()
    assert left == {'one': [1], 'two': [1]}, 'the cameras each PC reaches are told now, a member\'s PC too'
    one.look()
    two.look()
    assert left == {'one': [1], 'two': [1]}


def test_a_station_in_no_group_is_alone_on_its_camera(world, tmp_path):
    lone = world.side('owner', group='', folder='lone')
    lone.items = [camera('c1', mac(1), 'Ніс')]
    assert lone.cameras.access_for('c1', 'C' * 43 + '=', 'd' * 32) == {'state': 'alone'}
    assert lone.cameras.access_sig('c1') == 'alone'
