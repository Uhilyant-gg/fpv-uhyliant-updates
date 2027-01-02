"""A station of the group flies: neither it is taken off the hub nor the group deleted until it lands (audit 2.1.48 F8)."""

import threading
from contextlib import ExitStack, contextmanager
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

import cloud_groups
import group_server
import test_wireguard_hub as twh
import who_flies
from account import AccountRuntime
from group_client import http_json
from group_runtime import FLIGHTS_HEARD_S, SERVER_LATE_S, WHO_FLIES_WAIT_S
from group_server import GroupServerState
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


@contextmanager
def over_http(state, who):
    """The group's server as its stations reach it: -> post(path, body), asked by ``who``."""
    handler = group_server.make_handler(state, lambda _address: who)
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield lambda path, body: http_json('POST', f'http://127.0.0.1:{server.server_port}{path}', body)[0]
    finally:
        server.shutdown()
        server.server_close()


def kept_on_the_hub(state, orel):
    plan = cloud_groups.hub_plan({}, state.station_nodes(), state.flying_nodes(), silent=state.silent_nodes())
    return (
        not state.remove(orel) and not state.remove_pilot('o@x.com') and plan['wait'] == [orel] and not plan['remove']
    )


def test_on_a_weak_link_requests_without_the_flight_word_are_no_landing(tmp_path, monkeypatch):
    """Third review of PR 1098: 50 s of them, and the pilot was taken off the hub in the air."""
    now, mono = [5000.0], [100.0]
    monkeypatch.setattr(group_server.time, 'monotonic', lambda: mono[0])
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    orel = orel_flies(state)
    with over_http(state, orel) as post:
        for _ in range(0, who_flies.FLIGHT_S - 30, 30):  # the last word is FLIGHT_HOLD old when its lock ends
            now[0], mono[0] = now[0] + 30, mono[0] + 30
            assert post('/v1/me/station', {'stationName': 'Поле'}) == 200 and orel in state.stations_alive()
            assert state.flying_nodes() == {orel} or state.silent_nodes() == {orel}
        assert kept_on_the_hub(state, orel)
    now[0] += 60
    assert state.silent_nodes() == set() and state.remove(orel), 'not for ever'


@pytest.mark.parametrize('gap', [10, 40, 120])
def test_a_station_started_anew_in_the_air_is_not_a_landed_one(tmp_path, monkeypatch, gap):
    now, mono = [5000.0], [100.0]
    monkeypatch.setattr(group_server.time, 'monotonic', lambda: mono[0])
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    orel = orel_flies(state)
    with over_http(state, orel) as post:
        assert post('/v1/me/station', {'stationName': 'Поле'}) == 200
        now[0], mono[0] = now[0] + gap, mono[0] + gap
        for _ in range(0, 300, 5):  # back, and five minutes without its camera
            assert post('/v1/me/station', {'stationName': 'Поле'}) == 200
            now[0], mono[0] = now[0] + 5, mono[0] + 5
        assert state.flying_nodes() == set() and state.silent_nodes() == {orel} and kept_on_the_hub(state, orel)
        assert post('/v1/flight', {'cameraId': 'cam', 'active': True}) == 200 and state.flying_nodes() == {orel}


@pytest.mark.parametrize('silence', [5, 300])
def test_his_own_word_that_the_flight_ended_ends_it_at_once(tmp_path, monkeypatch, silence):
    now = [5000.0]
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    orel = orel_flies(state)
    now[0] += silence
    with over_http(state, 'somebody') as post:
        post('/v1/flight', {'cameraId': 'cam', 'active': False})
    assert kept_on_the_hub(state, orel), 'only his own'
    with over_http(state, orel) as post:
        assert post('/v1/flight', {'cameraId': 'cam', 'active': False}) == 200
    assert state.flying_nodes() == state.silent_nodes() == set() and state.remove(orel)


@pytest.fixture
def owner_with_orel(tmp_path, monkeypatch):
    """The group's server with one member station on its hub."""
    account = AccountRuntime(tmp_path / 'accounts.json')
    group, hub = wg_runtime(tmp_path, monkeypatch, account)
    group.start()
    assert account.createAccount('owner', 'Сокіл', 's@x.com', '', 'Схід') == ''
    group.setUp(account.lastCreatedId, 'sokil-pass')
    orel = orel_flies(group._state)
    group._state.flight(orel, 'cam', False)
    assert hub.station_of('10.47.0.2') == orel
    return group, account, hub, orel


def test_a_hub_that_did_not_let_the_stations_go_is_said_and_the_account_stays(owner_with_orel):
    """Third review of PR 1098: the error was swallowed, the account went and its stations stayed on the hub."""
    group, account, hub, orel = owner_with_orel
    hub._backend.ok, sent = False, hub._backend.requests
    assert group.leaveAllServers() and group.leaveError == group_server.NOT_CLEARED and account.servers
    hub._backend.ok = True
    sent.clear()
    assert group.leaveAllServers() and group.leaveError == '' and account.servers == []
    assert sent and twh.key(5) not in sent[-1], 'the second press went on with the hub'


def test_a_hub_that_never_answers_keeps_nobody_for_ever(owner_with_orel, monkeypatch):
    group, account, hub, _orel = owner_with_orel

    def broken(*_a, **_k):
        raise OSError('disk')

    monkeypatch.setattr(hub, 'set_lobby', broken)
    assert group.leaveAllServers() and group.leaveError == group_server.NOT_CLEARED and account.servers
    assert group.leaveAllServers() and group.leaveError == '' and account.servers == []


def test_a_flight_that_begins_while_the_groups_go_stops_it_there(owner_with_orel, monkeypatch):
    group, account, hub, orel = owner_with_orel
    assert account.setPassword('', 'sokil-pass') == '' and account.createServer('owner', 'Захід') == ''
    west = next(s['id'] for s in account.servers if s['id'] != account.activeId)
    east = account.activeId
    done, real = [], GroupServerState.delete_group

    def delete(state, **kw):
        why = real(state, **kw)
        done.append(why)
        if len(done) == 1:
            group._state.flight(orel, 'cam', True)  # he takes off while the first group leaves the hub
        return why

    monkeypatch.setattr(GroupServerState, 'delete_group', delete)
    server = group._server = SimpleNamespace(shutdown=lambda: done.append('server'))
    assert group.leaveAllServers() and 'летить Орел' in group.leaveError
    assert done == ['', group.leaveError] and group._server is server, 'he can still say that he has landed'
    assert (
        hub.station_of('10.47.0.2') == orel
        and group._state.ready
        and {s['id'] for s in account.servers} == {east, west}
    )
    group._state.flight(orel, 'cam', False)
    assert group.leaveAllServers() and group.leaveError == '' and done[-1] == 'server' and account.servers == []


# --- the word that a flight has ended (old paths found in the review of PR 1098) ---------------------------------


class Pilot:
    """A member's station as startup wires it, in the group of ``state``; the words go over its HTTP server."""

    def __init__(self, tmp_path, monkeypatch, state, who):
        import armed_memory
        import group_runtime
        from test_group_runtime import CODE

        self.now, self.lost, self.words, self.state = [1000.0], False, [], state
        self.account = AccountRuntime(tmp_path / 'pilot.json')
        self.account.createAccount('member', 'Орел', 'o@x.com', '', CODE)
        self.group = group_runtime.GroupRuntime(self.account, tmp_path / 'p.json', serve=False, run_async=False)
        self.group._clock = lambda: self.now[0]
        monkeypatch.setattr(self.group, '_in_group', lambda: True)
        monkeypatch.setattr(self.group, '_server_url', lambda path: path)
        monkeypatch.setattr(self.group, '_gather_outgoing', lambda: (None, []))
        monkeypatch.setattr(self.group, '_own_ssh_key', lambda: '')
        monkeypatch.setattr(self.group, '_camera_proposals', lambda: {})
        self.group._sync = SimpleNamespace(
            changes=lambda: [],
            removed=SimpleNamespace(ids=lambda _s: []),
            apply=lambda *a, **k: None,
            drop=lambda *a, **k: None,
        )
        self.devices = self.group._devices = SimpleNamespace(activeId='', items=[])
        self.telemetry = SimpleNamespace(telemetry={})
        self.drone = armed_memory.of_station(
            self.telemetry, self.account, self.devices, self.group, clock=lambda: self.now[0]
        )
        self.group.flight_over = getattr(self.drone, 'over', None)

        def asked(method, path, body=None, timeout=5):
            if path != '/v1/flight':
                return 0, {}
            self.words.append(dict(body))
            if self.lost:
                return 0, {}
            with over_http(state, who) as post:
                return post(path, body), {}

        monkeypatch.setattr(group_runtime, 'http_json', asked)

    def says(self, armed):
        self.telemetry.telemetry = {'armed': armed, 'armedAt': self.now[0] if armed is not None else None}
        self.drone.note()

    def sync(self):
        self.now[0] += 5
        self.group.syncNow()

    def opens(self, camera='cam'):
        self.devices.activeId = camera
        self.account.setInFlight(True)
        self.sync()

    def leaves(self):
        self.account.setInFlight(False)
        self.devices.activeId = ''
        self.sync()
        self.says(None)


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    now = [5000.0]
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    orel = orel_flies(state)
    state.flight(orel, 'cam', False)
    out = Pilot(tmp_path, monkeypatch, state, orel)
    out.orel, out.server_now = orel, now
    return out


@pytest.mark.parametrize('last', [True, None])
def test_leaving_a_drone_that_is_not_known_disarmed_is_no_end_of_the_flight(pilot, last):
    """Armed, or nothing was ever heard of its motors: «Вийти» said «ended» and the pilot could be taken off the hub."""
    pilot.opens()
    pilot.says(last)
    pilot.leaves()
    pilot.sync()
    assert pilot.state.flying_nodes() == {pilot.orel}
    pilot.server_now[0] += 300
    assert kept_on_the_hub(pilot.state, pilot.orel)
    assert [w['active'] for w in pilot.words] == [True]
    pilot.opens()
    pilot.says(False)  # it has landed: seen when the camera is opened again
    pilot.leaves()
    assert pilot.state.flying_nodes() == pilot.state.silent_nodes() == set()


@pytest.mark.parametrize('battery_off', [False, True])
def test_landing_and_leaving_ends_it_at_once(pilot, battery_off):
    pilot.says(False)
    pilot.opens()
    pilot.says(True)
    pilot.sync()
    pilot.says(False)
    if battery_off:
        pilot.now[0] += 60
        pilot.says(None)
    pilot.leaves()
    assert pilot.state.flying_nodes() == pilot.state.silent_nodes() == set() and pilot.state.remove(pilot.orel)


def test_a_word_from_before_this_flight_is_no_landing(pilot):
    pilot.devices.activeId = 'cam'
    pilot.says(False)  # the survey of the home screen, an hour ago
    pilot.devices.activeId = ''
    pilot.says(None)
    pilot.now[0] += 3600
    pilot.opens()
    pilot.leaves()
    assert pilot.state.flying_nodes() == {pilot.orel}


def test_who_gave_the_drone_away_has_ended_his_flight(pilot, monkeypatch):
    pilot.opens()
    pilot.says(True)
    pilot.drone.elsewhere.only_watches = lambda camera: camera == 'cam'
    pilot.says(True)
    pilot.leaves()
    assert pilot.state.flying_nodes() == set()


def test_the_owners_station_closed_over_an_armed_drone_does_not_call_it_landed(owner_with_orel):
    group, account, _hub, _orel = owner_with_orel
    group._sync = object()
    me, over = group._state.node_id, []
    group.flight_over = lambda camera, since: bool(over)
    group._note_flight('cam')
    group._state.flight(me, 'cam', True, group._flight[0])
    group.shutdown()
    assert group._state.flying_nodes() == {me}
    over.append(1)
    group._note_flight('cam')
    group._state.flight(me, 'cam', True, group._flight[0])
    group.shutdown()
    assert group._state.flying_nodes() == set()


def test_the_end_is_said_until_the_server_has_it(pilot):
    pilot.opens()
    pilot.says(False)
    pilot.lost = True
    pilot.leaves()
    pilot.sync()
    assert pilot.state.flying_nodes() == {pilot.orel}, 'nothing of it came'
    pilot.lost = False
    pilot.sync()
    assert pilot.state.flying_nodes() == set()
    said = len(pilot.words)
    pilot.sync()
    assert len(pilot.words) == said, 'confirmed: not said again'


def test_an_end_that_was_not_heard_is_never_said_in_the_next_flight(pilot):
    pilot.opens()
    pilot.says(False)
    pilot.lost = True
    pilot.leaves()
    pilot.lost = False
    pilot.opens()
    pilot.sync()
    old, new = pilot.words[0]['flight'], pilot.words[-1]['flight']
    assert old != new and [w['active'] for w in pilot.words] == [True, False, True, True]
    assert pilot.state.flying_nodes() == {pilot.orel}


def test_a_late_word_of_an_old_flight_changes_nothing_in_the_new_one(tmp_path, monkeypatch):
    now = [5000.0]
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    orel = orel_flies(state)
    with over_http(state, orel) as post:

        def word(active, **mark):
            assert post('/v1/flight', {'cameraId': 'cam', 'active': active, **mark}) == 200
            return state.flying_nodes() == {orel}

        assert word(True, flight='one') and word(True, flight='two')
        assert word(False, flight='one'), 'the end of the flight before'
        now[0] += 300
        assert state.silent_nodes() == {orel}
        assert word(False, flight='one') is False and state.silent_nodes() == {orel}, 'nor of a silent one'
        assert word(True, flight='two') and not word(False, flight='two')
        assert not word(True, flight='two'), 'its start, late: it has ended'
        # A station before the mark, and the word of one after it to a flight that has none.
        assert word(True) and not word(False)
        assert word(True) and not word(False, flight='three')
        assert word(True, flight='four') and not word(False)


def test_a_hub_that_failed_still_has_its_stations_and_hears_that_they_fly(owner_with_orel):
    """NOT_CLEARED took the station off the list: its word was refused, and a later update of the hub cut it in the air."""
    group, account, hub, orel = owner_with_orel
    lobby, code = hub.lobby(), group.inviteCode
    hub._backend.ok = False
    assert group.leaveAllServers() and group.leaveError == group_server.NOT_CLEARED
    assert hub.station_of('10.47.0.2') == orel and group._state.ready
    assert lobby and hub.lobby() == lobby and group.inviteCode == code
    hub._backend.ok = True
    assert group._state.flight(orel, 'cam', True)[0] == 200 and kept_on_the_hub(group._state, orel)
    hub.apply_peers()
    assert twh.key(5) in hub._backend.requests[-1]
    assert group.leaveAllServers() and 'летить Орел' in group.leaveError and account.servers
    group._state.flight(orel, 'cam', False)
    assert group.leaveAllServers() and group.leaveError == '' and account.servers == []
    assert twh.key(5) not in hub._backend.requests[-1]


@pytest.mark.parametrize('how', ['current', 'other'])
def test_a_hub_that_kept_the_stations_is_said_wherever_a_group_is_deleted(owner_with_orel, monkeypatch, how):
    group, account, hub, orel = owner_with_orel
    sid, stopped = account.activeId, []
    if how == 'other':
        assert account.setPassword('', 'sokil-pass') == '' and account.createServer('owner', 'Захід') == ''
        west = next(s['id'] for s in account.servers if s['id'] != sid)
        path = group._state.path
        monkeypatch.setattr(group, '_path_for', lambda _id: path)
        account._active = west
    server = group._server = SimpleNamespace(shutdown=lambda: stopped.append(1))
    press = (lambda: group._leave_current('delete')) if how == 'current' else (lambda: group.removeServer(sid))
    hub._backend.ok = False
    assert press() and group.leaveError == group_server.NOT_CLEARED and not group.leaving
    assert sid in {s['id'] for s in account.servers} and hub.station_of('10.47.0.2') == orel
    assert group._server is server and stopped == [], 'its stations can still say that they fly'
    assert press() and group.leaveError == '', 'a hub that never answers keeps nobody for ever'
    assert sid not in {s['id'] for s in account.servers} and hub.station_of('10.47.0.2') == ''


@pytest.mark.parametrize('mark', ['', 'one'])
def test_a_viewer_never_takes_the_place_of_a_pilot_who_fell_silent(tmp_path, monkeypatch, mark):
    """Review of PR 1101: 46 s of silence, a viewer opened the camera, and the pilot who came back could be removed."""
    from test_group_server import FakeVault

    now, vault = [5000.0], FakeVault()
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0], vault=vault)
    orel = orel_flies(state)
    state.flight(orel, 'cam', True, mark)
    state.data['cameras'] = {'cam': {'id': 'cam', 'addedNode': state.node_id}}
    now[0] += 46
    assert state.flight(state.node_id, 'cam', True, 'viewer')[0] == 200
    assert state.silent_nodes() == {orel} and kept_on_the_hub(state, orel)
    again = GroupServerState(tmp_path / 'g.json', vault=vault, clock=lambda: now[0])
    assert again.silent_nodes() == {orel}, 'kept over a restart of the server'
    for _ in range(60):  # back and flying, for five minutes
        now[0] += 5
        state.flight(state.node_id, 'cam', True, 'viewer')
        assert state.flight(orel, 'cam', True, mark)[0] == 409
    assert state.flying_nodes() == {state.node_id, orel} and state.others_flying() == state.flying_names() == 'Орел'
    assert kept_on_the_hub(state, orel)
    assert state.remove_camera(state.node_id, 'cam')[0] == 409
    assert state.cameras(state.node_id)[0]['flyingNode'] == orel, 'nor does the viewer hear that only he has it'
    assert state.cameras(orel)[0]['flyingNode'] == state.cameras()[0]['flyingNode'] == state.node_id
    assert state.flown_by('cam', but=state.node_id) == 'Орел', 'and this PC flashes or restarts nothing of his'
    monkeypatch.setattr(group_server, 'WIREGUARD_REMOVE', lambda _camera: pytest.fail('taken off the hub'))
    assert state.remove_camera_wireguard(state.node_id, 'cam')[0] == 409, 'nor is his camera taken off the hub'
    assert state.flight(orel, 'cam', False, 'older' if mark else '')[0] == 409
    assert (orel in state.flying_nodes()) == bool(mark), 'the end of another flight of his is not this one'
    assert state.flight(orel, 'cam', False, mark)[0] == 409
    state.flight(orel, 'cam', True, mark) if mark else None  # late
    assert state.flying_nodes() == {state.node_id} and state.silent_nodes() == set() and state.remove(orel)


def test_a_pilot_kept_aside_is_not_kept_for_ever_and_takes_his_place_again(tmp_path, monkeypatch):
    now = [5000.0]
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0])
    orel = orel_flies(state)
    now[0] += 46
    state.flight(state.node_id, 'cam', True, 'viewer')
    state.flight(state.node_id, 'cam', False, 'viewer')
    assert state.silent_nodes() == {orel}, 'the viewer has left, that is no landing of his'
    assert state.flight(orel, 'cam', True)[0] == 200 and state.flown_by('cam') == 'Орел'
    assert state.flight(orel, 'cam', False)[0] == 200 and state.silent_nodes() == state.flying_nodes() == set()
    state.flight(orel, 'cam', True)
    now[0] += 46
    state.flight(state.node_id, 'cam', True, 'viewer')
    now[0] += who_flies.FLIGHT_S
    assert state.silent_nodes() == set() and state.remove(orel)


def test_who_was_removed_while_the_hub_was_asked_never_comes_back(tmp_path, monkeypatch):
    """Review of PR 1101: the stations were put back from a list up to 60 s old."""
    state, hub, _backend = wg_group(tmp_path, monkeypatch)
    orel = orel_flies(state)
    state.flight(orel, 'cam', False)
    code, body = ask(state, 6, callsign='Крук', email='k@x.com', password='kruk-pass-1')
    state.decide(body['requestId'], True)

    def waits(_key):
        assert state.remove(orel)
        return False

    monkeypatch.setattr(hub, 'set_lobby', waits)
    assert state.delete_group() == group_server.NOT_CLEARED and state.ready
    on_hub = {hub.station_of(f'10.47.0.{n}') for n in range(2, 6)} - {''}
    assert on_hub == {node(6)} and state.member(orel) is None


@pytest.mark.parametrize('sign', ['the camera answers', 'the ARM switch is on', ''])
def test_data_lost_in_flight_are_no_landing_while_the_battery_is_on(pilot, sign):
    """Review of PR 1101: disarmed, the data lost, armed unheard, «Вийти» said «ended»."""
    pilot.opens()
    pilot.says(False)
    pilot.now[0] += 3
    answered = pilot.now[0] - 3  # as the last data: one battery
    pilot.drone.alive_at = lambda camera: pilot.now[0] if sign == 'the camera answers' else answered
    pilot.drone.arm_on = lambda camera: sign == 'the ARM switch is on' and bool(pilot.devices.activeId)
    pilot.says(None)
    pilot.sync()
    pilot.leaves()
    assert pilot.state.flying_nodes() == ({pilot.orel} if sign else set())


def test_a_camera_left_on_after_a_landing_still_ends_the_flight(pilot):
    """Its agent goes on answering and the radio's switch may be up (an autopilot disarms by itself): data come, so known."""
    pilot.opens()
    pilot.drone.alive_at = lambda camera: pilot.now[0]
    pilot.drone.arm_on = lambda camera: True
    pilot.says(None)
    pilot.sync()
    pilot.says(False)
    pilot.lost = True  # the word itself does not come at first, and the data end after «Вийти»
    pilot.leaves()
    pilot.sync()
    pilot.lost = False
    pilot.sync()
    assert pilot.state.flying_nodes() == set()


def test_a_new_battery_after_leaving_takes_no_landing_back(pilot):
    """Landed, the battery pulled, «Вийти» with the word lost; the home screen then reads the camera with a new one."""
    pilot.opens()
    pilot.says(False)
    pilot.drone.alive_at = lambda camera: 0.0
    pilot.now[0] += 3
    pilot.says(None)
    pilot.sync()
    pilot.lost = True
    pilot.leaves()
    pilot.drone.alive_at = lambda camera: pilot.now[0]
    pilot.lost = False
    pilot.sync()
    assert pilot.state.flying_nodes() == set()


def test_startup_gives_the_memory_the_cameras_own_signs():
    source = startup_text()
    assert 'armed_drone.alive_at = ' in source and 'armed_drone.arm_on = ' in source


# --- who holds the controls, by the camera's agent, has the camera (fault of 2027-01-02: an ordinary handover) ------
@pytest.fixture
def two(tmp_path, monkeypatch):
    """Orel opened the camera first and holds its controls; Kruk opened it after him and only looks."""
    from test_group_server import FakeVault

    now, vault, posts = [5000.0], FakeVault(), {}
    state, *_ = wg_group(tmp_path, monkeypatch, clock=lambda: now[0], vault=vault)
    orel = orel_flies(state)
    state.flight(orel, 'cam', False)
    code, body = ask(state, 6, callsign='Крук', email='k@x.com', password='kruk-pass-1')
    state.decide(body['requestId'], True)
    out = SimpleNamespace(state=state, now=now, orel=orel, kruk=node(6))

    def sync(orel, kruk, seconds=5):
        """Every 5 s both stations' words: True, False, None = as an older one; 'gone' = nothing comes."""
        answers = []
        for _ in range(seconds // 5):
            now[0] += 5
            answers = [out.says(who, word) for who, word in ((out.orel, orel), (out.kruk, kruk))]
        return answers

    def says(who, word):
        """Over the server's own HTTP, which leaves aside what it does not know: an older one shows the fault itself."""
        if word == 'gone':
            return None
        body = {'cameraId': 'cam', 'active': True, 'flight': 'mark-' + who}
        if (out.state, who) not in posts:
            posts[out.state, who] = servers.enter_context(over_http(out.state, who))
        return posts[out.state, who]('/v1/flight', body if word is None else {**body, 'controls': word})

    def restart():
        out.state = GroupServerState(tmp_path / 'g.json', vault=vault, clock=lambda: now[0])

    out.sync, out.restart, out.says = sync, restart, says
    with ExitStack() as servers:
        assert sync(True, False) == [200, 409]
        yield out


def test_an_ordinary_handover_and_back(two):
    """The first pilot goes on looking: the second, flying, got 409 at every sync and could be removed in flight."""
    assert two.sync(False, True) == [200, 200], 'at once, not after 45 s'
    assert two.sync(False, True, 300) == [409, 200]
    assert two.state.flying_nodes() == {two.kruk} and two.state.flown_by('cam') == 'Крук'
    assert not two.state.remove(two.kruk) and not two.state.remove_pilot('k@x.com'), 'who flies now'
    assert two.sync(True, False) == [200, 409]
    assert two.sync(True, False, 60) == [200, 409] and two.state.flying_nodes() == {two.orel}
    assert two.state.remove(two.kruk), 'who only looks is no pilot'


def test_taken_over_after_the_pilots_silence(two):
    two.now[0] += 20
    assert two.sync('gone', True) == [None, 200]
    assert two.state.flying_nodes() == {two.orel, two.kruk}, 'the silent one may still fly: not known is not nobody'
    two.sync('gone', True, 60)
    assert two.state.silent_nodes() == {two.orel} and two.state.flying_nodes() == {two.kruk}
    two.sync(False, True)
    assert two.state.silent_nodes() == set(), 'he is back and only looks: free at once'
    assert two.state.remove(two.orel) and not two.state.remove(two.kruk)


def test_who_only_looks_never_takes_a_silent_pilots_place(two):
    assert two.sync('gone', False, 300) == [None, 409]
    assert two.state.data['flights']['cam']['node'] == two.orel and two.state.silent_nodes() == {two.orel}
    assert not two.state.remove(two.orel)
    two.now[0] += who_flies.FLIGHT_S
    assert two.sync('gone', False) == [None, 200], 'not for ever'


def test_a_split_network_leaves_both_who_may_fly(two):
    two.sync(True, True)
    entry, kept, writes = two.state.data['flights']['cam']['node'], two.state._keep_flights, []
    two.state._keep_flights = lambda: writes.append(1) or kept()
    assert two.sync(True, True, 300) == [200, 200] and two.state.data['flights']['cam']['node'] == entry
    assert len(writes) <= 6, 'the file is not written at every word'
    assert two.state.flying_nodes() == {two.orel, two.kruk}
    assert not two.state.remove(two.orel) and not two.state.remove(two.kruk)
    two.sync(False, True, 10)
    assert two.state.flying_nodes() == {two.kruk}


def test_a_handover_over_a_restart_of_the_server(two):
    two.sync(False, True)
    two.restart()
    assert two.state.flying_nodes() == {two.kruk}
    assert two.sync(False, True) == [409, 200]
    two.restart()
    assert two.sync(True, 'gone') == [200, None]
    two.restart()
    assert two.state.flying_nodes() == {two.orel, two.kruk}, 'the silent one is kept too'


def test_an_older_station_in_the_handover(two):
    # The second is an older one: the first says himself that he only looks now.
    assert two.sync(False, None) == [200, 200] and two.sync(False, None, 300) == [409, 200]
    assert two.state.flying_nodes() == {two.orel, two.kruk}, 'nobody has said that he holds the controls'
    # The first is an older one: nobody knows that he only looks, so he keeps his place beside the second's.
    assert two.sync(None, True, 300) == [409, 200] and two.sync(None, False, 10) == [200, 409]
    assert two.sync(None, True, 300) == [409, 200]
    assert not two.state.remove(two.orel) and not two.state.remove(two.kruk)


@pytest.mark.parametrize('viewer', [None, False])
def test_a_late_word_that_the_pilot_only_looks_takes_no_protection_from_him(two, viewer):
    """Review of PR 1106: his old «no» came after his «yes», then his words were lost and a viewer took the entry."""
    two.sync(False, viewer)
    two.sync('gone', viewer, 300)
    assert two.state.data['flights']['cam']['node'] == two.kruk
    assert two.orel in two.state.silent_nodes() and not two.state.remove(two.orel)
    two.restart()
    assert two.orel in two.state.silent_nodes(), 'kept over a restart of the server'
    two.sync('gone', True)
    assert two.state.silent_nodes() == set(), 'known again who flies'


def test_the_new_pilots_word_lost_leaves_him_protected(two):
    """Review of PR 1106: the first one said «I only look», the other's «yes» never came: removed after 60 s."""
    two.sync(False, 'gone', 60)
    assert two.kruk in two.state.silent_nodes() and not two.state.remove(two.kruk)
    assert two.state.flown_by('cam', but=two.orel) == '', 'who may only look is not named as the pilot'
    two.sync(False, 'gone', who_flies.FLIGHT_S)
    assert two.kruk not in two.state.silent_nodes() and two.state.remove(two.kruk), 'not for ever'


def test_a_clean_end_of_everybody_frees_the_group_at_once(two):
    two.sync(False, False, 10)
    assert two.state.flying_nodes() == {two.orel, two.kruk}
    for who in (two.kruk, two.orel):
        two.state.flight(who, 'cam', False, 'mark-' + who)
    assert two.state.flying_nodes() == two.state.silent_nodes() == set()
    assert two.state.others_flying() == '' and two.state.remove(two.orel) and two.state.remove(two.kruk)


def test_a_lone_viewer_holds_the_group_no_longer_than_any_open_flight(two):
    """The pilot has ended, the viewer's screen stays open: as ever. His end frees it at once, his silence after 20 min."""
    two.state.flight(two.orel, 'cam', False, 'mark-' + two.orel)
    two.sync('gone', False, 60)
    assert two.state.flying_nodes() == {two.kruk}
    two.now[0] += who_flies.FLIGHT_S
    assert two.state.flying_nodes() == two.state.silent_nodes() == set()
    two.sync('gone', False)
    two.state.flight(two.kruk, 'cam', False, 'mark-' + two.kruk)
    assert two.state.flying_nodes() == two.state.silent_nodes() == set()


def test_two_older_stations_go_on_as_before(two):
    two.sync(None, None)
    assert two.sync(None, None, 300) == [200, 409] and two.state.flying_nodes() == {two.orel}


def test_a_late_word_of_an_ended_flight_takes_nothing(two):
    two.state.flight(two.kruk, 'cam', False, 'mark-' + two.kruk)
    two.sync(True, True)
    assert two.state.flying_nodes() == {two.orel}


def test_the_word_goes_over_http_and_only_as_a_plain_yes_or_no(two):
    with over_http(two.state, two.kruk) as post:
        for odd in ('true', 1, None, {}):
            assert post('/v1/flight', {'cameraId': 'cam', 'active': True, 'controls': odd}) == 409
        assert post('/v1/flight', {'cameraId': 'cam', 'active': True, 'controls': True}) == 200
    assert two.state.data['flights']['cam']['node'] == two.kruk


def test_the_station_says_what_its_agent_says(pilot):
    said = [None]
    pilot.group.holds_controls = lambda camera: said[0]
    pilot.opens()
    assert 'controls' not in pilot.words[-1], 'not known: as an older station'
    for said[0] in (True, False):
        pilot.sync()
        assert pilot.words[-1]['controls'] is said[0]
    started = []
    pilot.group._sync_soon = SimpleNamespace(start=lambda: started.append(1))
    pilot.group.controlsChanged()
    assert started == [], 'nothing new'
    said[0] = True
    pilot.group.controlsChanged()
    assert started == [1], 'the group hears of a handover at once'
    pilot.group.holds_controls = lambda camera: 1 / 0
    pilot.sync()
    assert 'controls' not in pilot.words[-1]


def test_an_older_server_hears_the_word_as_it_always_did(pilot, monkeypatch):
    flight = pilot.state.flight
    monkeypatch.setattr(
        pilot.state, 'flight', lambda node, camera, active, mark='', _unread=None: flight(node, camera, active, mark)
    )
    pilot.group.holds_controls = lambda camera: False
    pilot.opens()
    assert pilot.words[-1]['controls'] is False and pilot.state.flying_nodes() == {pilot.orel}
    pilot.says(False)
    pilot.leaves()
    assert pilot.state.flying_nodes() == set()


def test_the_owners_own_station_says_it_too(tmp_path, monkeypatch):
    account = AccountRuntime(tmp_path / 'accounts.json')
    group, _hub = wg_runtime(tmp_path, monkeypatch, account)
    state, *_ = wg_group(tmp_path / 'g', monkeypatch)
    orel_flies(state)
    monkeypatch.setattr(group, '_state', state)
    monkeypatch.setattr(type(account), 'mode', 'owner')
    monkeypatch.setattr(group, '_in_group', lambda: True)
    monkeypatch.setattr(group, '_gather_outgoing', lambda: (None, []))
    monkeypatch.setattr(group, '_own_ssh_key', lambda: '')
    monkeypatch.setattr(group, '_camera_proposals', lambda: {})
    words = SimpleNamespace(ids=lambda _s: [], get=lambda _c: None)
    group._sync = SimpleNamespace(
        changes=lambda: [], removed=words, apply=lambda *a, **k: None, drop=lambda *a, **k: None, sent=lambda *a: None
    )
    group._devices = SimpleNamespace(activeId='cam', items=[])
    group.holds_controls = lambda camera: True
    group.syncNow()
    assert state.data['flights']['cam']['node'] == state.node_id


def test_startup_gives_the_group_the_agents_word():
    source = startup_text()
    assert 'group.holds_controls = ' in source and 'camera_agent.changed.connect(group.controlsChanged)' in source
