"""Leaving a cloud group and deleting it are two things (2026-12-22): two and three real stations (account, hub, cloud
group) over the real worker on this PC (conftest.local_cloud). Nobody deletes a group for everyone by «Вийти»."""

from types import SimpleNamespace

import cloud_api
import cloud_groups
import pytest
import test_wireguard_hub as twh
from account import AccountRuntime
from cloud_groups import CloudGroup, CloudJoin, GroupClient
from PySide6.QtCore import QCoreApplication, QTimer
from test_cloud_api import PASSWORD, new_account
from test_group_runtime import wg_runtime


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QCoreApplication.instance() or QCoreApplication([])


class MemberHub:
    """WireGuard of a PC that is only a client of the group's hub."""

    def __init__(self, n):
        self.key, self.left = twh.key(n), 0

    def ensure_ready(self):
        return True

    def own_key(self):
        return self.key

    def direct_box(self):
        import meet

        return meet.hub_id_for(self.key, 'm' * 40)

    def direct_proof(self):
        from group_server import wg_node

        return f'{wg_node(self.key)}.' + 'm' * 40  # which PC calls: its place and its mailbox secret

    joined = False

    def connect_group(self, wg):
        self.joined = True
        return True

    def member_now(self):
        return self.joined

    def leave_group_tunnel(self):
        self.left += 1
        self.joined = False


class Station:
    """One PC of an account: its accounts file, its group and its copy of the cloud's group."""

    def __init__(self, world, name, session, n=0):
        self.world, self.session, self.online, self.sent = world, session, True, []
        folder = world.folder / name
        folder.mkdir()
        self.account = AccountRuntime(folder / 'accounts.json')
        self.restarts = 0
        self.account.restartRequested.connect(self._restarted)
        self.group, self.hub = wg_runtime(folder, world.monkeypatch, self.account)
        if n:
            self.hub = self.group.wireguard_hub = MemberHub(n)
        # the PC's own SSH key: with its mailbox it is what the station says of itself to its group; and its account's
        letter = chr(ord('a') + sum(name.encode()) % 26)
        self.group.pc_key = SimpleNamespace(public_line=lambda: 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI' + letter * 43)
        self.group.ssh_key = SimpleNamespace(public_line=lambda: 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI' + 'K' * 43)
        self.group.cloud = CloudGroup(
            '',
            lambda: self.session,
            folder / 'cloud-group.json',
            run_async=False,
            client=GroupClient(world.url, self._transport),
        )
        self.group.start()
        world.stations.append(self)

    def switch_off(self):
        """After the test: a station left running asked the stopped worker again from a later test's event loop, on its
        main thread (run_async=False), 2 s each on Windows (11 stations stood test_encoder_queue still for 18 s)."""
        self.online = False
        for part in (self.group, self.group.cloud):
            for timer in part.findChildren(QTimer):
                timer.stop()

    def _restarted(self):
        self.restarts += 1

    def _transport(self, method, url, body=None, token='', timeout=10, headers=None):
        if not self.online:
            raise cloud_api.Offline()
        if method == 'POST':
            self.sent.append(url.rsplit('/', 1)[1])
        return cloud_api.http(method, url, body, token, timeout, headers)

    @property
    def me(self):
        return self.session.token.split('.')[0]

    @property
    def gid(self):
        return self.account.server_info().get('cloudGroup', '')

    def look(self):
        self.group.cloud.refresh()

    def leave(self):
        """«Вийти з сервера» / «Видалити сервер групи» pressed and confirmed; what the station then sent."""
        self.look()
        self.sent.clear()
        assert self.group.leaveServer()
        return [a for a in self.sent if a in ('leave', 'delete', 'owner')]


@pytest.fixture
def world(local_cloud, tmp_path, monkeypatch):
    client = GroupClient(local_cloud.url)
    client.station = lambda: '0000000000.' + 'x' * 24  # a PC of the new kind (what it may read, the group decides)
    w = SimpleNamespace(url=local_cloud.url, folder=tmp_path, monkeypatch=monkeypatch, client=client, stations=[])

    def owner(name='a', callsign='Сокіл'):
        s = Station(w, name, new_account(client, local_cloud, name + '@example.com'))
        assert s.account.createAccount('owner', callsign, name + '@example.com', '', 'Альфа') == ''
        s.group.setUp(s.account.lastCreatedId, PASSWORD)
        assert s.group.cloudRole == 'owner' and s.gid
        return s

    def member(a, name, callsign, n):
        s = Station(w, name, new_account(client, local_cloud, name + '@example.com'), n)
        a.look()

        def approve(_seconds):
            a.look()
            for request in a.group.requests:
                a.group.approve(request['requestId'])
            a.look()

        s.group.cloud.joiner = lambda hub: CloudJoin(
            hub, s.group.cloud._client, lambda: s.session, approve, station=s.group.cloud.this_station
        )
        assert s.account.createAccount('member', callsign, name + '@example.com', '', a.group.inviteCode) == ''
        s.group.setUp(s.account.lastCreatedId, PASSWORD)
        assert s.account.server_info()['status'] == 'approved' and s.group.cloudRole == 'pilot'
        a.look()
        return s

    def group_of(station, gid):
        """The group as this account sees it now, None when it is not in it."""
        try:
            return station.group.cloud._client.read(station.session, gid)[1]  # as this PC: it says which one it is
        except cloud_api.CloudError as error:
            assert error.code == 'not found'
            return None

    w.owner, w.member, w.group_of = owner, member, group_of
    yield w
    for station in w.stations:
        station.switch_off()


def roles(group):
    return {m['callsign']: m['role'] for m in group['members']}


def handed_over(world):
    """A made the group (his PC is its server), B and C joined, A gave the group to B."""
    a = world.owner()
    b, c = world.member(a, 'b', 'Орел', 3), world.member(a, 'c', 'Грім', 4)
    a.group.handOver(b.me)
    for station in (a, b, c):
        station.look()
    return a, b, c, a.gid


def test_the_new_owner_leaving_does_not_delete_the_group(world):
    a, b, c, gid = handed_over(world)
    world.client.act(b.session, gid, 'camera', {'camera': 'b' * 64, 'name': 'Хвіст'})
    world.client.act(c.session, gid, 'camera', {'camera': 'c' * 64, 'name': 'Ніс'})
    b.look()
    assert b.account.mode == 'member' and b.group.cloudRole == 'owner'
    view = b.group.leaveView
    assert (view['action'], view['title']) == ('leave', 'Вийти з сервера')
    assert 'лишиться, її власником стане Сокіл. ' in view['text'] and 'Ваші камери вийдуть' in view['text']
    assert 'зникне для всіх (крім вас, у ній пілотів: 2)' in view['everyone'], 'deleting is another button'
    assert b.leave() == ['leave'] and b.restarts == 1 and b.hub.left == 1 and not b.account.servers
    left = world.group_of(a, gid)
    assert roles(left) == {'Сокіл': 'owner', 'Грім': 'pilot'}, 'as the question said'
    assert [x['name'] for x in left['cameras']] == ['Ніс'], 'only his cameras went with him'
    with pytest.raises(cloud_api.CloudError) as owned:
        world.client.act(a.session, gid, 'camera', {'camera': 'b' * 64})
    assert owned.value.code == 'owned', 'and stay his account\'s'
    a.look()
    assert a.group.cloudRole == 'owner' and a.group.leaveView['title'] == 'Видалити сервер групи'


def test_the_station_names_the_heir_the_cloud_chooses(world):
    a, b, c, gid = handed_over(world)
    b.look()
    assert 'її власником стане Сокіл. ' in b.group.leaveView['text'], 'the member who is in it the longest'
    assert b.leave() == ['leave'] and roles(world.group_of(c, gid)) == {'Сокіл': 'owner', 'Грім': 'pilot'}
    c.look()
    assert c.leave() == ['leave'] and roles(world.group_of(a, gid)) == {'Сокіл': 'owner'}
    a.look()
    view = a.group.leaveView
    assert view['action'] == 'delete' and 'лише ви: вона зникне' in view['text']
    assert a.leave() == ['delete'] and world.group_of(a, gid) is None


def test_the_new_owner_deletes_the_group_only_by_the_separate_choice(world):
    a, b, c, gid = handed_over(world)
    assert not a.group.deleteGroupForAll() and not c.group.deleteGroupForAll(), 'not theirs to choose'
    b.sent.clear()
    assert b.group.deleteGroupForAll() and b.sent == ['delete'] and b.restarts == 1
    assert world.group_of(a, gid) is world.group_of(c, gid) is None
    a.look()
    view = a.group.leaveView
    assert view['action'] == 'leave' and 'Вас уже немає в цій групі' in view['text']
    assert a.leave() == ['leave'] and a.restarts == 1, 'the rest of it on his PC goes without the cloud\'s group'


def test_the_former_owner_whose_pc_is_the_server_cannot_leave_while_others_are_in_the_group(world):
    """The group's network is his PC: gone from the list, he would still hold all of it (review 3). So no way out is
    offered, and the cloud refuses whatever a station sends; the owner deletes the group for everyone."""
    a, b, c, gid = handed_over(world)
    assert a.account.mode == 'owner' and a.group.cloudRole == 'pilot'
    view = a.group.leaveView
    assert (view['action'], view['title'], view['everyone']) == ('', 'Вийти з сервера', '')
    assert 'працює на цьому ПК, тому вийти з неї не можна' in view['text'] and 'її власник — Орел' in view['text']
    assert a.group.cloud.leave_job(gid, 'leave')() == 'server mine'
    with pytest.raises(cloud_api.CloudError) as refused:
        b.group.cloud._client.act(b.session, gid, 'remove', {'account': a.me})
    assert refused.value.code == 'server'
    assert roles(world.group_of(b, gid)) == {'Сокіл': 'pilot', 'Орел': 'owner', 'Грім': 'pilot'}
    assert 'created' in a.group._state.data and a.restarts == 0, 'nothing changed on his PC'


def test_the_owners_other_pc_never_calls_it_leaving(world):
    """His second PC joined his own group as a station: «Вийти з сервера» there deleted the group too."""
    a = world.owner()
    b = world.member(a, 'b', 'Орел', 3)
    gid = a.gid
    second = Station(world, 'a2', a.session, 5)
    second.group.cloud.joiner = lambda hub: CloudJoin(
        hub,
        second.group.cloud._client,
        lambda: a.session,
        lambda _seconds: a.look(),
        station=second.group.cloud.this_station,
    )
    assert second.account.createAccount('member', 'Сокіл', 'a@example.com', '', a.group.inviteCode) == ''
    second.group.setUp(second.account.lastCreatedId, PASSWORD)
    assert second.account.mode == 'member' and second.group.cloudRole == 'owner'
    view = second.group.leaveView
    assert (view['action'], view['title']) == ('delete', 'Видалити сервер групи')
    assert 'зникне для всіх' in view['text'] and 'на вашому іншому ПК теж прибереться' in view['text']
    # The group handed over: now he only leaves it, there too.
    a.group.handOver(b.me)
    second.look()
    view = second.group.leaveView
    assert view['action'] == '' and 'працює на вашому іншому ПК, тому вийти з неї не можна' in view['text']
    assert second.group.cloud.leave_job(gid, 'leave')() == 'server mine'
    assert roles(world.group_of(b, gid)) == {'Сокіл': 'pilot', 'Орел': 'owner'}


def test_the_owner_deletes_his_group_and_the_question_names_everyone(world):
    a = world.owner()
    assert 'лише ви: вона зникне' in a.group.leaveView['text']
    b = world.member(a, 'b', 'Орел', 3)
    gid = a.gid
    view = a.group.leaveView
    assert view['title'] == 'Видалити сервер групи' and 'зникне для всіх (крім вас, у ній пілотів: 1)' in view['text']
    # Handed over on his other PC a moment ago: this one still asks about deleting. Refused, nothing changes here.
    world.client.act(a.session, gid, 'owner', {'account': b.me})
    a.sent.clear()
    assert a.group.leaveServer() and 'delete' in a.sent
    assert a.group.leaveError.startswith('Нічого не змінено: у групи вже інший власник') and a.restarts == 0
    assert roles(world.group_of(b, gid)) == {'Орел': 'owner', 'Сокіл': 'pilot'}
    assert a.group._state.data['created'] and a.group.leaveView['title'] == 'Вийти з сервера', 'the question is new'


@pytest.mark.parametrize('why', ['offline', 'signed out'])
def test_without_the_clouds_answer_nothing_changes(world, why):
    a, b, c, gid = handed_over(world)
    session = b.session
    # (A's PC is the group's server and others are in the group: no way out is offered to him at all)
    assert a.group.leaveView['action'] == '' and not a.group.leaveServer() and a.restarts == 0
    for station in (b,):
        if why == 'offline':
            station.online = False
        else:
            station.session = None
        servers = station.account.servers
        assert station.group.leaveServer() and not station.group.leaving
        assert station.group.leaveError.startswith('Нем' if why == 'offline' else 'Нічого не змінено: спершу увійдіть')
        assert station.restarts == 0 and station.account.servers == servers
    assert b.hub.left == 0 and a.group._state.data['created'], 'the network of the group works on, flying as before'
    assert roles(world.group_of(c, gid)) == {'Сокіл': 'pilot', 'Орел': 'owner', 'Грім': 'pilot'}
    b.online, b.session = True, session
    b.group.askLeave('')
    assert b.group.leaveError == '' and b.leave() == ['leave']


def test_while_nobody_said_whose_the_group_is_nothing_is_offered(world):
    a = world.owner()
    b = world.member(a, 'b', 'Орел', 3)
    b.online = False
    b.group.cloud._cache = {}  # the copy on this PC is lost
    assert b.group.leaveView['action'] == '' and 'вийти поки не можна' in b.group.leaveView['text']
    assert not b.group.leaveServer() and b.restarts == 0
    b.online = True
    b.group.askLeave('')
    assert b.group.leaveView['action'] == 'leave'


def test_a_silent_drone_is_told_before_and_after_the_cloud(world):
    """Fourth review of PR 1088, N4: last seen armed and heard no more. The pilot is told how to go on."""
    import armed_memory

    a, b, c, gid = handed_over(world)
    b.sent.clear()
    b.account.droneArmed = b.account.droneSilent = lambda: True
    for leave in (b.group.leaveServer, b.group.deleteGroupForAll, b.group.leaveAllServers):
        b.group._leave_error = ''
        assert leave() and b.group.leaveError == armed_memory.SILENT + '.'
    b.group._leave_error = ''
    assert b.group.removeServer('another') and b.group.leaveError == armed_memory.SILENT + '.'
    assert b.sent == [] and b.restarts == 0 and not b.group.leaving
    b.account.droneArmed = b.account.droneSilent = lambda: False
    act = b.group.cloud._client.act

    def then_silent(*args):
        b.account.droneArmed = b.account.droneSilent = lambda: True
        return act(*args)

    b.group.cloud._client.act = then_silent
    assert b.group.leaveServer() and b.hub.left == 0 and b.restarts == 0
    assert b.group.leaveError == armed_memory.SILENT + '.'


def test_nothing_of_it_runs_in_flight(world):
    a, b, c, gid = handed_over(world)
    b.sent.clear()
    b.account.setInFlight(True)
    assert (
        not b.group.leaveServer() and not b.group.deleteGroupForAll() and not b.group.removeServer(b.account.activeId)
    )
    assert b.sent == []
    # The flight begins while the cloud answers: the network and the list on this PC wait for the landing.
    b.account.setInFlight(False)
    act = b.group.cloud._client.act

    def then_flies(*args):
        b.account.setInFlight(True)
        return act(*args)

    b.group.cloud._client.act = then_flies
    assert b.group.leaveServer() and b.hub.left == 0 and b.restarts == 0
    assert b.group.leaveError.startswith('Почався політ')
    b.account.setInFlight(False)
    b.group.cloud._client.act = act
    assert b.leave() == ['leave'] and b.hub.left == 1 and b.restarts == 1, 'already out in the cloud: only here now'
    assert roles(world.group_of(a, gid)) == {'Сокіл': 'owner', 'Грім': 'pilot'}


def test_a_pc_the_owner_took_off_leaves_the_group_by_itself_on_the_ground(world):
    """The cloud's word is enough: its tunnel to the group goes down and the group's list leaves this PC; nothing is
    said to the cloud (the account stays in the group). Never while it flies."""
    from group_server import wg_node

    a = world.owner()
    b = world.member(a, 'b', 'Орел', 3)
    gid, node = a.gid, wg_node(twh.key(3))
    b.look()
    assert b.hub.left == 0 and b.restarts == 0
    # taken off while it flies: nothing on this PC changes until it has landed
    b.account.setInFlight(True)
    b.group.cloud._read_at = -1e9
    world.client.act(a.session, gid, 'unstation', {'node': node, 'bar': True})
    b.sent.clear()
    b.look()
    assert b.hub.left == 0 and b.hub.joined and b.group.cloud.group.get('members'), 'in flight: as it was'
    assert 'забрав доступ у цього ПК' in b.group.cloud.message
    b.account.setInFlight(False)
    b.look()
    assert b.hub.left == 1 and not b.hub.joined and b.restarts == 0, 'at the first read after the landing'
    assert not b.group.cloud.group.get('members') and 'leave' not in b.sent
    assert roles(world.group_of(a, gid)) == {'Сокіл': 'owner', 'Орел': 'pilot'}, 'the person is still a member'


def test_a_removed_person_s_pc_leaves_by_itself_too(world):
    a = world.owner()
    b = world.member(a, 'b', 'Орел', 3)
    gid = a.gid
    b.look()
    a.group.cloud.act('remove', {'account': b.me})
    b.look()
    assert b.hub.left == 1 and b.restarts == 1 and b.account.server_info().get('cloudGroup') != gid


def on_a_local_server(station):
    """The station works on another server of the account now; the group's one is only in the list."""
    sid = station.account.activeId
    assert station.account.createServer('local', '') == ''
    station.account._active = station.account.lastCreatedId
    station.group._account_changed()
    station.sent.clear()
    return sid


def test_removing_the_server_from_the_list_is_the_same_leaving(world):
    a, b, c, gid = handed_over(world)
    sid = on_a_local_server(b)
    assert b.group.leaveInfo(sid)['action'] == '', 'not on it: whose the group is, only the cloud says'
    assert not b.group.removeServer(sid)
    b.group.askLeave(sid)
    view = b.group.leaveInfo(sid)
    assert view['action'] == 'leave' and 'її власником стане Сокіл' in view['text']
    b.online = False
    assert b.group.removeServer(sid) and b.group.leaveError.startswith('Немає зв’язку з хмарою')
    assert sid in [s['id'] for s in b.account.servers]
    b.online = True
    b.sent.clear()
    assert b.group.removeServer(sid) and b.group.leaveError == '' and b.sent == ['leave']
    assert [s['mode'] for s in b.account.servers] == ['local'] and b.restarts == 0
    assert roles(world.group_of(a, gid)) == {'Сокіл': 'owner', 'Грім': 'pilot'}
    # The group's server itself, its owner's again: gone for everyone, and the question says it.
    sid = on_a_local_server(a)
    a.group.askLeave(sid)
    assert a.group.leaveInfo(sid)['action'] == 'delete' and 'зникне для всіх' in a.group.leaveInfo(sid)['text']
    assert a.group.removeServer(sid) and a.sent == ['delete'] and world.group_of(c, gid) is None


def test_the_account_deleted_for_good_hands_the_group_over(world):
    a, b, c, gid = handed_over(world)
    world.client.delete_account(b.session, PASSWORD)
    assert roles(world.group_of(c, gid)) == {'Сокіл': 'owner', 'Грім': 'pilot'}
    a.group.handOver(c.me)
    # the account whose PC is the group's server is not deleted while others are in the group
    with pytest.raises(cloud_api.CloudError) as refused:
        world.client.delete_account(a.session, PASSWORD)
    assert refused.value.code == 'server mine'
    assert roles(world.group_of(c, gid)) == {'Сокіл': 'pilot', 'Грім': 'owner'}
    world.client.delete_account(c.session, PASSWORD)
    world.client.delete_account(a.session, PASSWORD)  # alone in it now: the group goes with him
    a.group.leave_all_job()()


def test_a_server_without_a_cloud_group_is_as_before():
    assert [cloud_groups.leave_view(m)['title'] for m in ('owner', 'member', 'local')] == [
        'Видалити сервер групи',
        'Вийти з сервера',
        'Видалити локальний сервер',
    ]


def test_the_owner_takes_a_pcs_access_away_and_gives_it_back_with_nothing_typed_there(world):
    from group_server import wg_node

    a = world.owner()
    b = world.member(a, 'b', 'Орел', 3)
    node = wg_node(b.hub.key)
    a.look()
    a.group.removeMember(node)
    a.look()
    group = world.group_of(a, a.gid)
    assert [x['node'] for x in group['barred']] == [node], 'another person\'s PC: taken off for good'
    assert [(r['node'], r['barred']) for r in a.group.accessTaken] == [(node, True)]
    assert b.hub.joined and b.group.cloud.group.get('members')
    b.look()
    assert b.group.cloud.message.startswith('Власник групи забрав доступ у цього ПК')
    # … and it left by itself: its tunnel to the group is down, the group's list is off this PC; no new start, and
    # the group stays among its servers (the owner may give the access back)
    assert (b.hub.left, b.hub.joined, b.restarts) == (1, False, 0) and not b.group.cloud.group.get('members')
    assert b.account.server_info().get('cloudGroup') == a.gid
    b.look()
    assert b.hub.left == 1, 'once'
    sent = len(b.sent)
    # that PC's program is started again: it says the same and asks nothing
    again = CloudGroup(
        '',
        lambda: b.session,
        b.world.folder / 'b' / 'cloud-group.json',
        run_async=False,
        client=GroupClient(world.url, b._transport),
    )
    again.this_station, again.proof = b.group._this_station, b.group.cloud.proof
    again.link(b.gid)
    assert again.message.startswith('Власник групи забрав доступ у цього ПК') and len(b.sent) == sent
    # «Повернути доступ»: back in the group as it was, nothing typed on that PC
    a.group.allowStation(node, True)
    a.look()
    b.look()
    again.refresh()
    assert b.group.cloud.message == '' and again.message == '' and len(b.sent) == sent
    assert b.hub.joined and b.group.cloud.group.get('members'), 'the tunnel and the list are back by themselves'
    group = world.group_of(a, a.gid)
    assert group['barred'] == [] and node in [s['node'] for m in group['members'] for s in m['stations']]
    assert a.group.accessTaken == []
    # a member disconnecting a PC of his own only leaves: nothing for the owner to give back
    b.group.removeMember(node)
    a.look()
    group = world.group_of(a, a.gid)
    assert group['barred'] == [] and node not in [s['node'] for m in group['members'] for s in m['stations']]
