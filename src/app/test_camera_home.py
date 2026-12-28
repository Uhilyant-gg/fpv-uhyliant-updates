"""The first sign-in opens the group with the account's cameras, and a camera that is already somebody's is not «нова»
(camera_home), over the real worker on this PC; the cloud of 2.1.53 is stood in for by its answers."""

import cloud_api
import pytest
from camera_add import CameraAdd
from camera_home import CameraHome, choose_server, group_cameras, learnt, match_groups, summary
from cloud_groups import GroupClient
from group_server import wg_node
from licences import camera_hashes
from test_camera_add import Prepare, Reflash
from test_camera_identity import found, station  # noqa: F401 - fixture
from test_cloud_runtime import EMAIL, PASSWORD, app, first_pc, pcs  # noqa: F401 - fixtures

KEY = 'A' * 43 + '='
CHIP, MAC = '0123456789abcdef', 'aa:bb:cc:dd:ee:01'
IN_GROUP = {'openipcIdentity': {'chip': CHIP, 'mac': MAC}}
CODES = ('UH-2222-2222-2222', 'UH-3333-3333-3333')


class OldCloud:
    """A Worker of 2.1.53 (dea56106) before the real one: ``mine`` tells no cameras, a group is read by its account
    alone. (Checked against that very Worker, run on this PC, on 2026-12-28.)"""

    def __init__(self, url):
        self.real, self.reads, self.fail = cloud_api.http, [], ''

    def __call__(self, method, url, body=None, token='', timeout=10, headers=None):
        path = url.split('/v1/', 1)[-1]
        if self.fail and self.fail in path:
            raise cloud_api.Offline()
        if path.startswith('group/') and method == 'GET':
            self.reads.append(path)
            status, answer = self.real(method, url.split('/v1/')[0] + '/v1/group/mine', None, token)
            if path == 'group/mine':
                return status, {'groups': [{k: g[k] for k in ('id', 'name', 'role')} for g in answer['groups']]}
            found, me = next(g for g in answer['groups'] if g['id'] in path), token.split('.')[0]
            cameras = [{'id': c, 'owner': me, 'name': 'Ніс'} for c in found['cameras']] + [
                {'id': 'f' * 64, 'owner': 'x'}
            ]
            return status, {'version': 1, 'group': dict(found, me=me, code='', members=[], cameras=cameras)}
        return self.real(method, url, body, token, timeout, headers)


def with_group(pcs, name='Альфа', cameras=1, sid='z1'):  # noqa: F811
    """The first PC: a local server with a camera (first_pc) and a cloud group with the account's cameras. sid: the
    group's place on the station; without the choice the first id in the alphabet was opened («main» before «z1»)."""
    one = first_pc(pcs)
    client, session = GroupClient(pcs.cloud.url), one.cloud.current_session()
    client.station = lambda: wg_node(KEY) + '.' + 'x' * 24
    made = client.create(session, name, 'Сокіл')
    client.act(session, made['id'], 'station', {'node': wg_node(KEY), 'wgKey': KEY, 'name': 'ПК 1'})
    hashes = camera_hashes(IN_GROUP)
    for n in range(cameras):
        key = [hashes[0], *('%064x' % x for x in range(1, 9))][n]
        client.act(
            session, made['id'], 'camera', {'camera': key, 'aliases': hashes[1:] if not n else [], 'name': 'Ніс'}
        )
    assert one.account.createServer('member', made['code']) == ''
    one.account._person()['servers'][-1]['id'] = sid
    one.account.update_server_for(sid, name=name)
    one.sync()
    return one, sid


def signed_in(pcs, name='two', transport=None):  # noqa: F811
    two = pcs.make(name)
    if transport is not None:
        two.cloud._client = cloud_api.CloudClient(pcs.cloud.url, transport)
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    assert two.cloud.message == ''
    return two


def opened(pc):
    pc.boot()
    return pc.account.activeId


@pytest.mark.parametrize('old', [False, True], ids=['new cloud', '2.1.53 cloud'])
def test_the_first_sign_in_opens_the_group_with_the_account_s_cameras(pcs, old):  # noqa: F811
    _, sid = with_group(pcs)
    cloud = OldCloud(pcs.cloud.url) if old else None
    two = signed_in(pcs, transport=cloud)
    assert {s['mode'] for s in two.account.servers} == {'local', 'member'}
    assert opened(two) == sid, 'not «Локально», though it has a camera too'
    if old:
        assert len(cloud.reads) == 2, 'the list and the one group'
    # The pilot's own choice stays, through restarts and syncs.
    assert two.account.switchTo('main')
    assert opened(two) == 'main'
    two.sync()
    assert opened(two) == 'main'


def test_a_group_with_no_camera_of_the_account_leaves_the_local_server(pcs):  # noqa: F811
    with_group(pcs, cameras=0, sid='a1')
    assert opened(signed_in(pcs)) == 'main'


def test_no_answer_about_the_groups_never_breaks_the_sign_in(pcs):  # noqa: F811
    with_group(pcs, sid='a1')
    cloud = OldCloud(pcs.cloud.url)
    cloud.fail = 'group/'
    two = signed_in(pcs, transport=cloud)
    assert opened(two) == 'main', 'the local server has a camera: nothing is guessed'
    two.sync()
    assert two.account.callsign == 'Сокіл' and two.names() == ['Ніс']


def test_a_pc_with_cameras_of_its_own_stays_on_them(pcs):  # noqa: F811
    with_group(pcs)
    two = pcs.make('two')
    two.camera('Крило', '192.168.1.12')
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    assert opened(two) == 'main' and two.names() == ['Крило']


def test_a_camera_the_search_only_heard_does_not_hold_the_pc_on_its_local_server(pcs):  # noqa: F811
    """The owner's second PC stands beside the camera: the search hears it before anybody signs in."""
    _, sid = with_group(pcs)
    two = pcs.make('two')
    two.use()
    seen = {'verified': True, 'seenMac': MAC}
    assert two.devices.saveDiscoveredCamera('', '192.168.1.10', seen, [], 'found')
    assert two.account.deviceCount == 1
    two.cloud.signIn(EMAIL, PASSWORD)
    assert opened(two) == sid


def group(gid, name, cameras, code=''):
    cams = None if cameras is None else [{'id': str(n), 'by': '', 'me': True} for n in range(cameras)]
    return {'id': gid, 'name': name, 'code': code, 'cameras': cams}


def document(local_cameras=0, **groups):
    items = {'server:main': {'v': {'mode': 'local', 'created': 1}}}
    for n, (sid, (name, code)) in enumerate(groups.items()):
        items['server:' + sid] = {'v': {'mode': 'member', 'created': 10 + n, 'name': name, 'code': code}}
    for n in range(local_cameras):
        items['device:main:c%d' % n] = {'v': {'identity': {'mac': 'aa:bb:cc:dd:ee:%02x' % n}}}
    return items


def test_which_server_is_opened():
    two = document(1, a=('Альфа', CODES[0]), b=('Бета', CODES[1]))
    groups = [group('1', 'Альфа', 1), group('2', 'Бета', 3)]
    assert choose_server(two, {'groups': groups}) == 'b', 'the most of the account'
    assert choose_server(two, None) == 'main', 'not told, and the local server has a camera'
    assert choose_server(document(0, a=('Альфа', CODES[0]), b=('Бета', CODES[1])), None) == 'b', 'the newest group'
    # a camera deleted or archived locally does not hold the PC there
    gone = document(1, a=('Альфа', CODES[0]))
    gone['device:main:c0']['v']['archived'] = True
    gone['device:main:c9'] = {'v': None}
    assert choose_server(gone, None) == 'a'
    # nor does one a search only heard there, and it is not the account's own either
    heard = document(1, a=('Альфа', CODES[0]))
    heard['device:main:c0']['v']['identity']['onboardingState'] = 'found'
    assert choose_server(heard, None) == 'a' and summary(heard, None)['devices'] == {}
    # a group the account is not in any more is not opened; one from before the cloud's groups may be
    assert choose_server(document(0, a=('Альфа', CODES[0])), {'groups': []}) == 'main'
    assert choose_server(document(0, a=('Альфа', 'a long code of the station')), {'groups': []}) == 'a'
    assert choose_server(document(0, a=('Альфа', '')), None) == 'main', 'no code: it could not join by itself'
    assert choose_server({}, None) == ''
    # two groups of one name (an unnamed one is always «Моя група»): by whose it is, else the newest of the two
    same = document(1, a=('Моя група', CODES[0]), b=('Моя група', CODES[1]))
    mine, friends = group('1', 'Моя група', 1), group('2', 'Моя група', 0)
    assert choose_server(same, {'groups': [mine, friends]}) == 'b'
    same['server:a']['v']['mode'] = 'owner'
    assert choose_server(same, {'groups': [dict(mine, role='owner'), dict(friends, role='pilot')]}) == 'a'
    unnamed = document(1, a=('', CODES[0]))
    assert choose_server(unnamed, {'groups': [dict(mine, role='pilot')]}) == 'a', 'its name is not there yet'


def test_a_server_and_its_group_are_matched_by_code_or_name_never_by_guess():
    servers = {
        'a': {'mode': 'member', 'name': 'Одна', 'code': CODES[0]},
        'b': {'mode': 'owner', 'name': 'Одна', 'code': CODES[1]},
    }
    by_code = match_groups(servers, [group('1', 'Одна', 0, CODES[1]), group('2', 'Одна', 0, CODES[0])])
    assert {k: g['id'] for k, g in by_code.items()} == {'a': '2', 'b': '1'}
    assert match_groups(servers, [group('1', 'Одна', 0), group('2', 'Одна', 0)]) == {}, 'nothing is guessed'
    assert match_groups({'a': servers['a']}, [group('1', 'Інша', 0)]) == {}, 'maybe of a group the account has left'


class Account:
    personId, activeId = 'me', 'main'
    servers = [
        {'id': 'main', 'name': 'Локально — лише ця станція'},
        {'id': 's2', 'name': 'Поле'},
        {'id': 'a', 'name': 'Альфа'},
    ]


def test_where_a_found_camera_belongs():
    account, view, homes = Account(), {}, {}
    home = CameraHome(account, lambda: homes, lambda: view)
    seen = {'host': '192.168.1.5', 'chip': CHIP, 'mac': MAC}  # as the search says it
    assert home.place(seen) == {} and home.place({'host': '192.168.1.5'}) == {}
    chip, mac = camera_hashes(IN_GROUP)
    # in another group of the account
    homes['groups'] = [{'name': 'Альфа', 'server': 'a', 'cameras': [{'id': chip, 'by': '', 'me': True}]}]
    place = home.place(seen)
    assert place['mine'] and '«Альфа»' in place['text'] and 'Перепрошивати її не треба' in place['text']
    assert 'Сервери' in place['why'] and place['title'] == 'Знайдено вашу камеру'
    assert home.place(IN_GROUP) == place, 'a saved record is the same camera'
    # the open group, read just now: another pilot's camera; the group's word beats what was kept before
    account.activeId = 'a'
    view.update(me='1', name='Альфа', members=[{'id': '2', 'callsign': 'Грім'}], cameras=[{'id': chip, 'owner': '2'}])
    place = home.place(seen)
    assert (
        not place['mine']
        and 'пілота Грім' in place['text']
        and 'Доступ до неї' in place['access']
        and 'через адаптер' in place['why']
    )
    view['cameras'] = []
    assert home.place(seen) == {}, 'taken out of the group: it may be flashed'
    # on another local server of the account, never the open one
    homes = {'devices': {mac: ['s2']}}
    assert '«Поле»' in home.place(seen)['text']
    account.activeId = 's2'
    assert home.place(seen) == {}
    homes = {'owned': [mac]}
    place = home.place(seen)
    assert 'у вашому акаунті' in place['text'] and place['title'] == 'Знайдено вашу камеру'
    assert place['why'] == '', 'deleted everywhere or taken out of the group, as the words advise: it may be flashed'


@pytest.mark.parametrize('here', [True, False], ids=['the open group', 'another group'])
def test_a_group_camera_added_from_the_search_is_never_flashed_over(station, here):  # noqa: F811
    """The whole way with the real parts: the group knows a camera by its chip, and the saved record must too."""
    account, homes = Account(), {}
    view = {'id': 'g1', 'name': 'Альфа', 'me': '1', 'members': [], 'cameras': [{'id': camera_hashes(IN_GROUP)[0]}]}
    homes['groups'] = [{'id': 'g1', 'name': 'Альфа', 'server': 'a', 'cameras': group_cameras(view)}]
    account.activeId = 'a' if here else 'main'
    home = CameraHome(account, lambda: homes, lambda: view if here else {})
    prepare, reflash = Prepare(), Reflash()
    add = CameraAdd(station, prepare, reflash, clock=lambda: 0.0, timer=False)
    add.belongs = home.place
    station._on_done([dict(found('192.168.1.10', MAC), chip=CHIP)], False, '')
    item = station.items[0]
    assert 'chip' not in item['openipcIdentity'], 'the search is no proof of the chip'
    assert home.place(item)['title'] == 'Знайдено камеру групи', 'its card, once it is saved'
    station._on_done([found('192.168.1.10', MAC)], False, '')  # a search that did not hear the chip
    prepare.code = 'foreign'
    add.start(item['id'])
    prepare.say(item['id'], 'needs-flash')
    assert add.phase == 'failed' and '«Альфа»' in add.text and reflash.started == []
    station.note_camera_identity(item['id'], MAC, [MAC], chip=CHIP)
    identity = station.items[0]['openipcIdentity']
    assert identity['chip'] == CHIP and 'seenChip' not in identity


def test_a_group_camera_saved_by_an_earlier_version_is_recognised_at_the_next_search(station):  # noqa: F811
    """2.1.53 kept no chip of a search, and preparation gave the record the camera's own id."""
    account, chip = Account(), camera_hashes(IN_GROUP)[0]
    homes = {'groups': [{'id': 'g1', 'name': 'Альфа', 'server': 'a', 'cameras': [{'id': chip, 'by': '', 'me': True}]}]}
    home = CameraHome(account, lambda: homes, lambda: {})
    station._on_done([found('192.168.1.10', MAC)], False, '')
    assert station.adopt_id(station.items[0]['id'], 'abcdef123456')
    item = station.items[0]
    assert home.place(item) == {}
    station._on_done([dict(found('192.168.1.10', MAC), chip=CHIP, ours=True, cameraId=item['id'])], False, '')
    assert home.place(station.items[0])['mine'] and 'chip' not in station.items[0]['openipcIdentity']


def test_what_is_kept_follows_the_document_and_the_groups():
    items = document(1, a=('Альфа', CODES[0]))
    answer = {'groups': [group('1', 'Альфа', 1), group('2', 'Пусто', 0)], 'owned': ['x']}
    kept = summary(items, answer)
    assert list(kept['devices'].values()) == [['main']]
    assert [(g['name'], g['server']) for g in kept['groups']] == [('Альфа', 'a')]
    later = summary({}, None, kept)
    assert later['groups'] == kept['groups'] and later['devices'] == {}, 'the camera was deleted on another PC'
    assert summary({}, answer, kept, whole=False)['devices'] == kept['devices']
    # the link broke at one group (the old cloud): what was known of it stays
    silent = {'groups': [group('1', 'Альфа', None)], 'owned': []}
    assert summary(items, silent, kept)['groups'] == kept['groups']


def test_the_other_pilots_cameras_stay_known_when_another_server_is_open():
    """The new cloud's list names the account's own cameras only; the others are known from the group itself."""
    items, answer = document(1, a=('Альфа', CODES[0])), {'groups': [group('1', 'Альфа', 1)], 'owned': []}
    view = {'id': '1', 'name': 'Альфа', 'me': 'x', 'members': [{'id': 'y', 'callsign': 'Грім'}]}
    view['cameras'] = [{'id': '0', 'owner': 'x'}, {'id': 'theirs', 'owner': 'y'}]
    homes = learnt(summary(items, answer), view, 'a')
    assert [(c['id'], c['by']) for c in summary(items, answer, homes)['groups'][0]['cameras']] == [
        ('0', ''),
        ('theirs', 'Грім'),
    ]
    # whatever the group's own order, the same cameras are not a change
    turned = learnt(homes, dict(view, cameras=view['cameras'][::-1]), 'a')
    assert turned == homes and summary(items, answer, homes)['groups'] == homes['groups']
    assert learnt(homes, dict(view, cameras=[]), 'a')['groups'] == [], 'taken out of the group'
    assert summary(items, {'groups': [], 'owned': []}, homes)['groups'] == [], 'the account left it'
    whole = {'groups': [dict(group('1', 'Альфа', 1), whole=True)], 'owned': []}
    assert len(summary(items, whole, homes)['groups'][0]['cameras']) == 1, 'the old cloud tells all of them'
    assert learnt({}, view, 'a') == {}, 'nothing is known yet: the first sync brings all of it'


def test_a_station_from_before_learns_it_at_its_next_sync(pcs):  # noqa: F811
    one, sid = with_group(pcs)
    link = one.cloud._link()
    link.pop('homes', None)
    one.cloud._save_link(link)
    one.boot()
    told = []
    one.cloud.homesChanged.connect(lambda: told.append(1))
    one.sync()
    homes = one.cloud.homes()
    assert homes['groups'][0]['server'] == sid and camera_hashes(IN_GROUP)[1] in homes['owned'] and told
    home = CameraHome(one.account, one.cloud.homes, lambda: {})
    assert home.place({'chip': CHIP})['mine']
    told.clear()
    one.cloud.syncNow()
    assert not told, 'nothing changed: nothing is written'
    gid = homes['groups'][0]['id']
    view = {'id': gid, 'name': 'Альфа', 'me': 'x', 'members': [], 'cameras': [{'id': 'theirs', 'owner': 'y'}]}
    # the group is read while a sync is on its way
    ask = one.cloud._groups
    one.cloud._groups = lambda session: (one.cloud.keep_group(view), ask(session))[1]
    one.cloud._homes_at = None
    one.sync()
    assert 'theirs' in [c['id'] for c in one.cloud.homes()['groups'][0]['cameras']] and told, 'kept through a sync'
