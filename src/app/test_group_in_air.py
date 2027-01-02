"""A group this station is not on goes from the PC only when nobody flies in it (owner: the flying station is untouchable)."""

import time
from contextlib import contextmanager

import group_in_air
import pytest
from account import AccountRuntime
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


def test_the_clouds_word_is_believed_for_an_hour_and_the_cameras_own_goes_first():
    now = int(time.time())
    assert 'Зараз летить камера «Хвіст»' in group_in_air.why_not(None, group_of(fly=True, at=now))
    assert (
        group_in_air.why_not(None, group_of(fly=True, at=now - 7200)) == ''
    ), 'switched off in the field: not for ever'
    assert group_in_air.why_not(None, group_of(fly=False, at=now)) == group_in_air.why_not(None, None) == ''
    state = type('State', (), {'flying_names': lambda _s: '', 'cameras': lambda _s: []})()
    flown = group_of(fly=True, at=now)
    assert group_in_air.why_not(state, flown, lambda _c: '', lambda _a: False) == '', 'landed since'
    assert 'летить' in group_in_air.why_not(state, flown, lambda _c: '', lambda _a: group_in_air.SILENT)
    assert group_in_air.why_not(state, group_of(), lambda _c: '', lambda _a: group_in_air.SILENT) == '', 'no trap'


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
    monkeypatch.setattr(GroupServerState, 'delete_group', lambda _s, lobby=True: gone.append(lobby))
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
    monkeypatch.setattr(GroupServerState, 'delete_group', lambda _s, lobby=True: gone.append(lobby))
    monkeypatch.setattr(group, '_path_for', lambda _s: account._path.parent / 'none.json')
    group.wireguard_hub.__class__.member_now = lambda _s: True  # its own hub is down: nobody flies over it
    assert group.removeServer(sid) and asked == [] and gone == [False]
