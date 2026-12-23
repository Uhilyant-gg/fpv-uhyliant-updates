"""A station of the group flies: neither it is taken off the hub nor the group deleted until it lands (audit 2.1.48 F8)."""

import pytest

from account import AccountRuntime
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
