"""A group this station is not on goes from the PC only when nobody flies in it (owner: the flying station is untouchable)."""

import math
import re
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import cloud_groups
import group_in_air
import pytest
from account import AccountRuntime
from cloud_api import CloudError
from group_runtime import GroupRuntime
from group_server import GroupServerState
from test_group_runtime import wg_runtime

OURS = 'w_now=900\nw_ours=1\nw_at=899\n'
FLOWN = OURS + 'w_pilot=feedbeef\nw_armed=1\nw_fly=1\n'
LANDED = OURS + 'w_pilot=\nw_armed=0\nw_fly=0\n'
OLD_AGENT = OURS
OTHER_FIRMWARE = 'w_now=900\n'
JUST_UP = 'w_now=20\nw_ours=1\nw_at=19\nw_pilot=\nw_armed=0\n'


class Camera:
    def __init__(self, *texts, there=lambda now: True):
        self.texts, self.there, self.now, self.logins = list(texts), there, 0.0, 0

    @contextmanager
    def shell(self, _address):
        self.logins += 1
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        if text is None:
            raise OSError('no way in')
        yield type('S', (), {'run': lambda _s, _c: (0, text)})()

    def ask(self):
        def sleep(seconds):
            self.now += seconds

        return group_in_air.ask_camera('a', self.shell, 'me', lambda _a: self.there(self.now), sleep, lambda: self.now)


def test_what_a_camera_says():
    flown = Camera(FLOWN)
    assert flown.ask() is True and flown.logins == 1
    assert Camera(LANDED).ask() is False
    for cannot_say in (OLD_AGENT, OTHER_FIRMWARE, None):
        assert Camera(cannot_say).ask() is None, 'there, and not known: never «nobody»'
    assert Camera(JUST_UP).ask() is None, 'its pilot may not have put his agent back yet'
    silent = Camera(FLOWN, there=lambda now: False)
    assert (
        silent.ask() == group_in_air.SILENT and silent.now >= group_in_air.ANSWER_S and silent.logins == 0
    ), 'not over this hub'
    assert Camera(FLOWN, there=lambda now: now > 10).ask() is True, 'a link that breaks for a moment'
    assert Camera(None, FLOWN).ask() is True


def group_of(**said):
    return {'cameras': [{'id': 'c1', 'name': 'Хвіст', 'said': said, 'address': '10.47.0.9'}]}


class Server:
    """The group's server on this PC as ``why_not`` sees it."""

    def __init__(self, flying='', silent=None, cameras=('c1',)):
        self.flying_names = lambda: flying
        self.silent_flights = lambda: silent or {}
        self.cameras = lambda: [{'id': c, 'name': 'Хвіст'} for c in cameras]


NOW = 1_800_000_000  # the cloud's clock
HOUR = 3600
MUTE, HUB = group_in_air.SILENT, {'c1': ('Орел', 600)}
GO = ''
# (server here, the camera's answer, the cloud's word, the cloud's clock, why the cloud gave no answer) -> what is said
TABLE = [
    (Server(flying='Орел'), False, None, NOW, '', 'Зараз летить Орел'),
    (Server(), True, None, NOW, '', 'Зараз летить камера «Хвіст»'),
    (Server(silent=HUB), False, {'fly': True, 'at': NOW}, NOW, '', GO),
    (Server(), None, None, NOW, '', 'не каже, чи летить'),
    (Server(), None, {'fly': False, 'at': NOW}, NOW, '', 'не каже, чи летить'),
    (Server(silent=HUB), MUTE, None, NOW, '', 'Орел летить або вже сів'),
    (Server(silent=HUB), MUTE, {'fly': False, 'at': NOW}, NOW, '', 'або за 11 хв.'),
    (Server(), MUTE, {'fly': True, 'at': NOW - 60}, NOW, '', 'перейдіть на сервер цієї групи'),
    (Server(), MUTE, {'fly': True, 'at': NOW - 2 * HOUR}, NOW, '', 'За даними хмари'),  # a long flight
    (Server(), MUTE, {'fly': True, 'at': NOW - 24 * HOUR}, NOW, '', 'За даними хмари'),  # not written again yet
    (None, MUTE, {'fly': True, 'at': NOW - 2 * HOUR}, NOW, '', 'можливо за добу'),  # the server is another PC
    (Server(), MUTE, {'fly': True, 'at': NOW + 9 * HOUR}, NOW, '', 'За даними хмари'),
    (Server(), MUTE, {'fly': True, 'at': NOW - 99 * HOUR}, None, '', 'За даними хмари'),
    (Server(), MUTE, {'fly': True, 'at': NOW - 26 * HOUR}, NOW, '', GO),  # switched off in the field: not for ever
    (Server(), MUTE, {'fly': False, 'at': NOW}, NOW, '', GO),
    (Server(), MUTE, {}, NOW, '', GO),
    (Server(), False, None, None, 'offline', GO),
    (Server(), MUTE, None, None, 'offline', 'Немає зв’язку з хмарою'),
    (Server(cameras=()), MUTE, None, None, 'offline', 'Немає зв’язку з хмарою'),
    (None, MUTE, None, None, 'offline', 'Немає зв’язку з хмарою'),
    (Server(), MUTE, None, NOW, 'station', 'Цей ПК не в групі «Луна»'),
    (None, MUTE, None, NOW, 'barred', 'натисніть ще раз протягом хвилини'),
    (Server(), False, None, NOW, 'station', GO),
    (Server(), True, None, NOW, 'station', 'Зараз летить камера «Хвіст»'),  # known to fly: no second press
    (Server(silent=HUB), MUTE, None, NOW, 'station', 'Орел летить або вже сів'),
    (None, MUTE, None, NOW, 'update', 'Оновіть станцію'),
    (Server(), MUTE, None, None, '', GO),  # no cloud group: the cloud is not asked
    (None, MUTE, None, None, '', GO),
]


@pytest.mark.parametrize('row', range(len(TABLE)))
def test_the_whole_table(row, monkeypatch):
    server, camera, cloud, now, unread, said = TABLE[row]
    monkeypatch.setattr(group_in_air.time, 'time', lambda: NOW + 50 * HOUR)  # this PC's clock is off: not looked at
    group = None if cloud is None else group_of(**cloud)
    why = group_in_air.why_not(server, group, lambda _c: '10.47.0.9', lambda _a: camera, now, unread, 'Луна')
    assert (said in why and why.endswith('.')) if said else why == ''


def test_the_clouds_word_is_held_longer_than_the_cloud_takes_to_write_it_again():
    worker = Path(__file__).resolve().parents[2] / 'tools' / 'meet_worker' / 'group.js'
    again = re.search(r'SAID_AGAIN_S = ([\d *]+)', worker.read_text(encoding='utf-8')).group(1)
    assert group_in_air.CLOUD_WORD_S >= math.prod(int(n) for n in again.split('*')) + HOUR


@pytest.fixture
def two_groups(tmp_path, monkeypatch):
    """The station works on a local server; its own group, whose server is this PC, is only in the list."""
    import app_paths

    monkeypatch.setattr(app_paths, 'BASE', tmp_path)
    account = AccountRuntime(tmp_path / 'accounts.json')
    group, hub = wg_runtime(tmp_path, monkeypatch, account)
    group.start()
    account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Протидія')
    sid = account.lastCreatedId
    group.setUp(sid, 'sokil-pass')
    account.createServer('local', '')
    account._active = account.lastCreatedId
    other = GroupRuntime(account, None, serve=False, run_async=False)
    other.wireguard_hub = type('Hub', (), {'member_now': lambda _s: False, 'address_of': lambda _s, _c: '10.47.0.9'})()
    monkeypatch.setattr(GroupServerState, 'cameras', lambda _s: [{'id': 'c1', 'name': 'Хвіст'}])
    gone = []
    monkeypatch.setattr(GroupServerState, 'delete_group', lambda _s, lobby=True, flies=None: gone.append(lobby))
    return other, account, sid, gone


@pytest.mark.parametrize('how', ['removeServer', 'leaveAllServers'])
def test_an_own_group_in_the_list_stays_while_somebody_flies_in_it(two_groups, how):
    group, account, sid, gone = two_groups
    press = lambda: getattr(group, how)(*([sid] if how == 'removeServer' else []))  # noqa: E731
    group.ask_camera = lambda _a: True
    assert press() and gone == [] and sid in [s['id'] for s in account.servers]
    assert group.leaveError == 'Зараз летить камера «Хвіст», тому нічого не змінено. Після посадки натисніть ще раз.'
    group.ask_camera = lambda _a: None
    assert press() and gone == [] and 'перейдіть на сервер цієї групи' in group.leaveError and not group.leaving

    def broken(_address):
        raise RuntimeError

    group.ask_camera = broken
    assert press() and gone == [] and group.leaveError, 'a question that failed is no «nobody»'
    group.ask_camera = lambda _a: False
    assert press() and gone == [False] and group.leaveError == ''
    assert sid not in [s['id'] for s in account.servers]


def test_a_flight_its_server_still_holds_counts_and_a_member_pc_asks_no_camera(two_groups, monkeypatch):
    group, account, sid, gone = two_groups
    asked = []
    group.ask_camera = lambda a: asked.append(a) or True
    monkeypatch.setattr(GroupServerState, 'flying_names', lambda _s, **_k: 'Орел')
    assert group.removeServer(sid) and 'летить Орел' in group.leaveError and asked == [] and gone == []
    monkeypatch.undo()
    monkeypatch.setattr(GroupServerState, 'cameras', lambda _s: [{'id': 'c1', 'name': 'Хвіст'}])
    monkeypatch.setattr(GroupServerState, 'delete_group', lambda _s, lobby=True, flies=None: gone.append(lobby))
    monkeypatch.setattr(group, '_path_for', lambda _s: account._path.parent / 'none.json')
    group.wireguard_hub.__class__.member_now = lambda _s: True  # its own hub is down: nobody flies over it
    assert group.removeServer(sid) and asked == [] and gone == [False]


class Cloud:
    """The account's groups in the cloud: {id: record, or an error}; what was asked of it, in order."""

    available = True

    def __init__(self, groups, did=None):
        self.groups, self.did, self.left = groups, did if did is not None else [], ''
        self.roles = {}  # of the groups that are not read
        self.refresh = lambda: None
        self.known = lambda _gid: ({'me': 'me', 'role': 'owner', 'members': []}, None)

    read_now = cloud_groups.CloudGroup.read_now
    own_now = cloud_groups.CloudGroup.own_now
    _session = staticmethod(lambda: 'session')

    @property
    def _client(self):
        def read(_session, gid):
            if isinstance(self.groups[gid], Exception):
                raise self.groups[gid]
            return 1, self.groups[gid]

        def mine(_session):
            rows = {gid: group if isinstance(group, dict) else {} for gid, group in self.groups.items()}
            return [{'id': i, 'name': i, 'role': self.roles.get(i) or g.get('role', 'owner')} for i, g in rows.items()]

        return SimpleNamespace(clock=NOW, read=read, mine=mine)

    def leave_job(self, _gid, action):
        return lambda: self.did.append(action) or self.left


def record(fly, role='owner', account='me'):
    hub = {'node': 'b' * 10, 'account': account}
    return dict(group_of(fly=fly, at=NOW - 2 * HOUR), me='me', role=role, hub=hub)


def test_the_cloud_is_read_or_it_is_not_and_gone_is_no_error():
    cloud = Cloud(
        {'a': record(True), 'gone': CloudError('not found'), 'off': CloudError('offline'), 'bug': ValueError()}
    )
    assert cloud.read_now('a') == (record(True), NOW, '') and cloud.read_now('gone') == ({}, NOW, '')
    assert cloud.read_now('off') == cloud.read_now('bug') == (None, NOW, 'offline')
    cloud._session = lambda: None
    assert cloud.read_now('a')[0] is None and cloud.own_now() is None, 'signed out: not known'


def test_a_group_whose_cloud_gives_no_answer_stays(two_groups, monkeypatch):
    group, account, sid, gone = two_groups
    account._server(sid).setdefault('server', {})['cloudGroup'] = 'g'
    group.cloud = Cloud({'g': CloudError('offline')})
    group.ask_camera = lambda _a: group_in_air.SILENT
    group.leaveInfo = lambda _sid: {'action': 'delete'}
    for press in (lambda: group.removeServer(sid), group.leaveAllServers):
        assert press() and group.leaveError == group_in_air.UNREAD and gone == [] and group.cloud.did == []
    group.cloud.groups['g'] = CloudError('not found')  # deleted there already
    assert group.removeServer(sid) and gone == [False] and group.leaveError == ''


def test_with_the_account_go_the_groups_on_its_other_pcs_too(two_groups):
    """Review of PR 1098: only the groups with this PC's own server were asked."""
    group, account, sid, _gone = two_groups
    account._server(sid).setdefault('server', {})['cloudGroup'] = 'here'
    group.ask_camera = lambda _a: False
    group.cloud = Cloud({'here': record(True), 'pc2': record(False)})
    assert group.account_flies() == '', 'the camera here has landed since'
    for theirs in (record(True), record(True, role='pilot')):  # its owner; or the server is a PC of this account
        group.cloud.groups['pc2'] = theirs
        assert 'За даними хмари камера «Хвіст» летить' in group.account_flies()
    group.cloud.groups['pc2'] = record(True, role='pilot', account='other')
    assert group.account_flies() == '', 'a group that goes on without this account'
    group.cloud.groups['pc2'] = CloudError('offline')
    assert group.account_flies() == group_in_air.UNREAD


@pytest.mark.parametrize('code', ['station', 'barred'])
def test_a_pc_that_is_not_in_the_group_is_told_so_and_a_second_press_goes_on(two_groups, code):
    """Second review of PR 1098: the cloud's 403 was «no internet» for ever."""
    group, *_ = two_groups
    now = [1000.0]
    group._clock = lambda: now[0]
    group.ask_camera = lambda _a: group_in_air.SILENT
    group.cloud = Cloud({'pc2': CloudError(code)})
    group.cloud.roles['pc2'] = 'pilot'
    assert group.account_flies() == '', 'somebody else owns it: it goes on without this account'
    group.cloud.roles['pc2'] = 'owner'
    said = group.account_flies()
    assert said == group_in_air.not_in_text('pc2') and 'Немає зв’язку' not in said
    now[0] += 61
    assert group.account_flies() == said, 'too late: a first press again'
    now[0] += 30
    group._others_text = lambda: group_in_air.flies_text('Орел')
    assert 'летить Орел' in group.account_flies(), 'known to fly: no press passes it'
    group._others_text = lambda: ''
    group.cloud.groups['third'] = CloudError('offline')
    assert group.account_flies() == group_in_air.UNREAD == group.account_flies(), 'nor the network'
    group.cloud.groups['third'] = CloudError('update')
    assert group.account_flies() == group_in_air.too_old_text('third') == group.account_flies()
    group.cloud.groups['third'] = CloudError(code)
    assert group.account_flies() == group_in_air.not_in_text('third'), 'each group is said'
    assert group.account_flies() == ''


def test_the_second_press_is_of_the_same_button(two_groups):
    group, account, sid, gone = two_groups
    now = [1000.0]
    group._clock = lambda: now[0]
    account._server(sid).setdefault('server', {})['cloudGroup'] = 'g'
    group.cloud = Cloud({'g': CloudError('station')})
    group.leaveInfo = lambda _sid: {'action': 'delete'}
    answer = [group_in_air.SILENT]

    def ask(_address):
        now[0] += 21  # the question itself takes its time
        return answer[0]

    group.ask_camera = ask
    assert group.removeServer(sid) and 'Цей ПК не в групі' in group.leaveError
    assert group.leaveAllServers() and 'Цей ПК не в групі' in group.leaveError and gone == []
    answer[0] = True
    now[0] += 15
    assert group.leaveAllServers() and 'летить камера' in group.leaveError and gone == []
    answer[0] = group_in_air.SILENT
    assert group.leaveAllServers() and group.leaveError == '' and gone == [False]


def test_an_account_taken_off_this_pc_takes_its_stations_off_the_hub_without_the_cloud(two_groups):
    """Second review of PR 1098: after a deletion cut by a flight nobody was left to take them off."""
    group, account, sid, gone = two_groups
    account.let_go = group.let_go
    assert account.setPassword('', 'sokil-pass') == ''
    account._server(sid).setdefault('server', {})['cloudGroup'] = 'g'
    group.cloud = Cloud({'g': CloudError('session')})  # the cloud has no such account any more
    person, restarts = account.personId, []
    account.restartRequested.connect(lambda: restarts.append(1))
    remove = lambda: account.removePerson(person, 'sokil-pass')  # noqa: E731
    assert account.removePerson(person, 'wrong') == 'Пароль неправильний.' and not group.leaving
    group._others_text = lambda: group_in_air.flies_text('Орел')
    assert 'летить Орел' in remove() and gone == []
    group._others_text = lambda: ''
    group.ask_camera = lambda _a: True
    assert remove() == '' and 'летить камера' in group.leaveError and gone == [] and account.personId == person
    group.ask_camera = lambda _a: group_in_air.SILENT
    jobs, work = [], group._work
    group._work = jobs.append
    assert remove() == '' and group.leaving and remove().startswith('Зачекайте') and account.personId == person
    jobs[0]()
    assert gone == [False] and restarts == [1] and group.leaveError == '' and account.personId != person
    group._work = work


def test_the_account_is_looked_at_again_after_the_long_questions(two_groups):
    group, account, _sid, _gone = two_groups

    def takes_off(_address):
        account.setInFlight(True)
        return False

    group.ask_camera = takes_off
    assert group.account_flies() == 'Почався політ. Після посадки натисніть ще раз.'
    account.setInFlight(False)
    group._others_text = lambda: group_in_air.flies_text('Орел')  # over this PC's hub
    group.ask_camera = lambda _a: False
    assert group.account_flies() == group.flies_now() == 'Зараз летить Орел. Після посадки натисніть ще раз.'


@pytest.mark.parametrize('when', ['the question', 'the cloud'])
def test_who_takes_off_while_it_is_asked_keeps_the_hub(two_groups, when):
    group, *_ = two_groups
    flying, did = [], []
    group._others_text = lambda: group_in_air.flies_text('Орел') if flying else ''

    def step(name):
        did.append(name)
        if name == when:
            flying.append(1)
        return ''

    steps = {'cloud': lambda: step('the cloud'), 'ask': lambda: step('the question')}
    group._leave_in_worker('all', lambda: did.append('gone'), **steps)
    assert did == ['the question', 'the cloud'][: 1 if when == 'the question' else 2]
    assert group.leaveError == 'Зараз летить Орел. Після посадки натисніть ще раз.' and not group.leaving


def test_a_question_that_breaks_off_ends_the_waiting(two_groups):
    group, *_ = two_groups
    did = []

    def broken():
        raise RuntimeError

    group._leave_in_worker('all', lambda: did.append('gone'), broken)
    assert not group.leaving and did == [] and group.leaveError.startswith('Нічого не змінено.')


def test_the_groups_files_are_read_off_the_screens_thread(two_groups, monkeypatch):
    group, account, sid, gone = two_groups
    import group_runtime

    jobs, made = [], []
    monkeypatch.setattr(group_runtime, 'GroupServerState', lambda *a, **k: made.append(1) or GroupServerState(*a, **k))
    group._work = jobs.append
    group.ask_camera = lambda _a: False
    assert group.removeServer(sid) and made == [] and group.leaving
    jobs[0]()
    assert made == [1] and gone == [False] and not group.leaving


def test_main_gives_the_account_both_looks():
    source = (Path(__file__).parent / 'startup_cameras.py').read_text(encoding='utf-8')
    assert 'cloud.before_delete, cloud.before_leave = group.account_flies, group.flies_now' in source
    assert 'cloud.on_delete, account.let_go = group.leave_all_job, group.let_go' in source
    assert 'account.othersFly = group.why_others' in source and 'or group.why_others()' in source
