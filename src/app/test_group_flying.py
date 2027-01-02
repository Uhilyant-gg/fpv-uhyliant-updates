"""A station of the group flies: neither it is taken off the hub nor the group deleted until it lands (audit 2.1.48 F8)."""

import threading

import pytest

import group_server
import who_flies
from account import AccountRuntime
from group_runtime import FLIGHTS_HEARD_S, SERVER_LATE_S, WHO_FLIES_WAIT_S
from source_text import startup_text
from test_group_runtime import wg_runtime
from test_group_server import ask, node, wg_group


def orel_flies(state):
    code, body = ask(state, 5, callsign='Орел', email='o@x.com', password='orel-pass-1')
    state.decide(body['requestId'], True)
    assert state.flight(node(5), 'cam', True)[0] == 200
    return node(5)


def test_a_flying_station_keeps_its_place_until_it_lands(tmp_path, monkeypatch):
    state, *_ = wg_group(tmp_path, monkeypatch)
    orel = orel_flies(state)
    assert state.flying_names() == 'Орел'
    assert not state.remove(orel) and not state.remove_pilot('o@x.com') and state.member(orel)
    assert 'o@x.com' in state.data['pilots'], 'nothing of the pilot is changed either'
    state.flight(orel, 'cam', False)
    assert state.flying_names() == '' and state.remove_pilot('o@x.com') and state.member(orel) is None


def test_the_owners_own_flight_is_not_somebody_elses(tmp_path, monkeypatch):
    state, *_ = wg_group(tmp_path, monkeypatch)
    state.flight(state.node_id, 'cam', True)
    assert state.flying_names() == ''


@pytest.mark.parametrize('what', ['removeMember', 'removePilot', '_leave_current', 'leaveAllServers'])
def test_the_owner_is_told_who_flies_and_nothing_changes(tmp_path, monkeypatch, what):
    account = AccountRuntime(tmp_path / 'accounts.json')
    group, _hub = wg_runtime(tmp_path, monkeypatch, account)
    state, *_ = wg_group(tmp_path / 'g', monkeypatch)
    orel = orel_flies(state)
    monkeypatch.setattr(group, '_state', state)
    monkeypatch.setattr(type(account), 'mode', 'owner')
    monkeypatch.setattr(type(account), 'servers', [{'id': 'x', 'mode': 'owner'}])
    monkeypatch.setattr(type(account), 'activeId', 'x')
    deleted = []
    monkeypatch.setattr(state, 'delete_group', lambda **kw: deleted.append(kw))
    args = {'removeMember': (orel,), 'removePilot': ('o@x.com',), '_leave_current': ('delete',)}.get(what, ())
    assert getattr(group, what)(*args) in (None, True), 'done with: leaveError says the rest'
    assert group.leaveError == 'Зараз летить Орел, тому нічого не змінено. Після посадки натисніть ще раз.'
    assert not group.leaving and deleted == [] and state.member(orel)
    if what.startswith('remove'):
        state.flight(orel, 'cam', False)
        getattr(group, what)(*args)
        assert group.leaveError == '' and state.member(orel) is None


def test_right_after_a_start_the_group_is_not_deleted_before_its_stations_have_said_who_flies(tmp_path, monkeypatch):
    account = AccountRuntime(tmp_path / 'accounts.json')
    group, _hub = wg_runtime(tmp_path, monkeypatch, account)
    state, *_ = wg_group(tmp_path / 'g', monkeypatch)
    orel = orel_flies(state)
    state.flight(orel, 'cam', False)
    monkeypatch.setattr(group, '_state', state)
    monkeypatch.setattr(type(account), 'mode', 'owner')
    now = [1000.0]
    group._clock, group._listening_from = lambda: now[0], 1000.0
    group.removeMember(orel)
    assert group.leaveError.startswith('Ще не відомо') and state.member(orel)
    now[0] += FLIGHTS_HEARD_S
    group.removeMember(orel)
    assert group.leaveError == '' and state.member(orel) is None


def test_after_a_start_nobody_has_said_is_not_nobody_flies(tmp_path, monkeypatch):
    """Bench 2.1.54-rc14: the home screen logged in to the camera another station flew before the group told who flies."""
    account = AccountRuntime(tmp_path / 'accounts.json')
    group, _hub = wg_runtime(tmp_path, monkeypatch, account)
    state, *_ = wg_group(tmp_path / 'g', monkeypatch)
    monkeypatch.setattr(group, '_state', state)
    mode, now = ['owner'], [1000.0]
    monkeypatch.setattr(type(account), 'mode', property(lambda self: mode[0]))
    group._clock, group._listening_from = lambda: now[0], 1000.0
    assert not group.flyer_unknown(), 'no group on this PC yet'
    group._sync = object()
    assert not group.flyer_unknown(), 'alone in the group: nobody else can fly'
    orel_flies(state)
    assert group.flyer_unknown()
    now[0] += WHO_FLIES_WAIT_S
    assert not group.flyer_unknown(), 'never longer: the other PCs may be off'
    now[0], mode[0] = 1000.0, 'member'
    monkeypatch.setattr(type(account), 'server_info', lambda self: {'status': 'approved'})
    assert group.flyer_unknown()
    group._flights_at = 5.0
    assert not group.flyer_unknown(), 'the server has told'


def test_the_hub_knows_who_of_the_group_flies_and_when_it_cannot_know_yet(tmp_path, monkeypatch):
    """Audit 2026-12-31, U1: the server PC built its tunnel anew under the flight of another PC."""
    account = AccountRuntime(tmp_path / 'accounts.json')
    group, _hub = wg_runtime(tmp_path, monkeypatch, account)
    state, *_ = wg_group(tmp_path / 'g', monkeypatch)
    monkeypatch.setattr(group, '_state', state)
    mode, now = ['owner'], [1000.0]
    monkeypatch.setattr(type(account), 'mode', property(lambda self: mode[0]))
    group._clock, group._listening_from = lambda: now[0], 1000.0
    assert group.others_fly() == '', 'nobody else is in the group: nothing to wait for'
    orel = orel_flies(state)
    assert group.others_fly() == 'Орел'
    state.flight(orel, 'cam', False)
    assert group.others_fly() == '?', 'just started: a flight is not known until its station says it again'
    now[0] += FLIGHTS_HEARD_S
    assert group.others_fly() == ''
    group._serve = True  # its server did not open: nobody could have said anything
    assert group.others_fly() == '?'
    created = state.data.pop('created')
    assert group.others_fly() == '', 'deleted here: its server is closed on purpose, the account can go'
    state.flight(orel, 'cam', True)
    assert group.others_fly() == '', 'also with a flight reported while it was being deleted'
    state.flight(orel, 'cam', False)
    state.data['created'] = created
    now[0] += SERVER_LATE_S
    assert group.others_fly() == '', 'and never for ever'
    state.flight(state.node_id, 'cam', True)
    assert group.others_fly() == '', "this PC's own flight is asked elsewhere"
    state.flight(state.node_id, 'cam', False)
    state.flight(orel, 'cam', True)
    mode[0] = 'member'
    assert group.others_fly() == '', 'a member is no hub'


def test_a_pilot_who_fell_silent_in_the_air_is_not_nobody_and_not_for_ever(tmp_path, monkeypatch):
    """Review of PR 1098: 45 s after the last word of a flying station its group was deleted, its place taken away."""
    account = AccountRuntime(tmp_path / 'accounts.json')
    group, _hub = wg_runtime(tmp_path, monkeypatch, account)
    state, *_ = wg_group(tmp_path / 'g', monkeypatch)
    now = [5000.0]
    state.clock = lambda: now[0]
    orel = orel_flies(state)
    monkeypatch.setattr(group, '_state', state)
    monkeypatch.setattr(type(account), 'mode', 'owner')
    now[0] += 120
    said = 'Орел летить або вже сів: зв’язку з ним немає. Натисніть ще раз після посадки або за 19 хв.'
    assert group._others_text() == group.why_others() == said
    assert group.others_fly() == '', 'the repair of the hub may be what brings him back'
    account.othersFly = group.why_others
    assert account.whyNotSwitch() == said
    group.removeMember(orel)
    assert group.leaveError == said and state.member(orel)
    assert not state.remove(orel) and not state.remove_pilot('o@x.com') and state.silent_nodes() == {orel}
    assert group._others_text(node=node(6)) == '', 'another station is not held by him'
    state.flight(state.node_id, 'cam', False)
    assert state.silent_nodes() == {orel}, 'only he himself says that he has landed'
    state.flight(orel, 'cam', True)
    now[0] += 120
    state.flight(orel, 'cam', False)
    assert group.why_others() == '' and state.silent_nodes() == set(), 'landed'
    state.flight(orel, 'cam', True)
    now[0] += who_flies.FLIGHT_S
    assert group.why_others() == '' and state.remove(orel), 'not for ever'


def test_the_cloud_does_not_take_a_silent_pilots_place_either():
    from cloud_groups import hub_plan

    on_hub = {'n1': {'wgKey': 'k', 'email': 'o@x.com'}}
    assert hub_plan({}, on_hub)['remove'] == ['n1']
    plan = hub_plan({}, on_hub, silent={'n1'})
    assert plan['remove'] == [] and plan['wait'] == ['n1']


def test_who_flies_is_said_while_the_group_is_being_changed(tmp_path, monkeypatch):
    """The group calls the hub under its lock and the hub asks this under its own: never the two waiting for each other."""
    state, *_ = wg_group(tmp_path, monkeypatch)
    orel_flies(state)
    said = []
    with state.lock:
        asker = threading.Thread(target=lambda: said.append((state.others_flying(), state.has_stations())), daemon=True)
        asker.start()
        asker.join(5)
    assert said == [('Орел', True)]


def test_the_station_asks_the_group_before_an_update_and_before_the_tunnel():
    source = startup_text()
    assert 'wireguard_hub.others_fly = group.others_fly' in source
    assert 'group.why_others)' in source.split('addUpdateBlocker', 1)[1]


def test_a_flight_kept_over_a_restart_never_holds_longer_than_a_fresh_one(tmp_path, monkeypatch):
    from group_server import FLIGHT_HOLD, GroupServerState
    from test_group_server import FakeVault

    now, vault = [5000.0], FakeVault()
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0], vault=vault)
    orel_flies(state)
    state.save()
    now[0] = 1000.0  # the PC's clock was ahead and has been set right
    again = GroupServerState(tmp_path / 'g.json', vault=vault, clock=lambda: now[0])
    assert again.others_flying() == 'Орел'
    now[0] += FLIGHT_HOLD + 1
    assert again.others_flying() == ''
    now[0] += who_flies.FLIGHT_S - 60
    last = GroupServerState(tmp_path / 'g.json', vault=vault, clock=lambda: now[0])
    assert last.others_flying() == '' and last.silent_nodes(), 'cut once: a later load does not start it anew'
    now[0] += 60
    assert GroupServerState(tmp_path / 'g.json', vault=vault, clock=lambda: now[0]).silent_nodes() == set()


def test_the_last_word_of_a_flight_outlives_the_server(tmp_path, monkeypatch):
    """Second review of PR 1098: it was only in memory, so a group this station is not on never had it."""
    from group_server import GroupServerState
    from test_group_server import FakeVault

    now, vault, writes = [5000.0], FakeVault(), []
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0], vault=vault)
    write = group_server.write_json_atomic
    monkeypatch.setattr(group_server, 'write_json_atomic', lambda *a, **k: writes.append(1) or write(*a, **k))
    load = lambda: GroupServerState(tmp_path / 'g.json', vault=vault, clock=lambda: now[0])  # noqa: E731
    orel = orel_flies(state)
    writes.clear()
    for _ in range(120):  # ten minutes in the air
        now[0] += 5
        state.flight(orel, 'cam', True)
    assert 9 <= len(writes) <= 10, 'not at every word'
    now[0] += 120
    assert load().silent_nodes() == {orel}
    state.flight(orel, 'cam', True)
    state.flight(orel, 'cam', False)
    assert load().silent_nodes() == set(), 'landed'

    def full(*_a, **_k):
        raise OSError('disk full')

    monkeypatch.setattr(group_server, 'write_json_atomic', full)
    assert state.flight(orel, 'cam', True)[0] == 200, 'a full disk refuses nobody his camera'


def test_a_pilot_heard_again_without_a_flight_is_not_waited_for(tmp_path, monkeypatch):
    """Second review of PR 1098: his station restarted on the ground, and its 20 minutes went on."""
    now, mono = [5000.0], [100.0]
    monkeypatch.setattr(group_server.time, 'monotonic', lambda: mono[0])
    state, *_ = wg_group(tmp_path, monkeypatch)
    state.clock = lambda: now[0]
    orel = orel_flies(state)

    def wait(seconds, heard=True):
        for _ in range(0, seconds, 5):
            now[0], mono[0] = now[0] + 5, mono[0] + 5
            if heard:
                state.hear(orel)

    state.hear(orel)
    wait(120, heard=False)
    assert state.silent_nodes() == {orel}
    wait(10)
    assert state.silent_nodes() == {orel}, 'started anew in the air, he has not opened his camera yet'
    wait(45)
    assert state.silent_nodes() == set()
    state.flight(orel, 'cam', True)
    wait(60, heard=False)
    assert state.silent_nodes() == {orel}, 'a new flight, silent anew'
