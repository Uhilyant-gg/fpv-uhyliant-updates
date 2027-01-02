"""Two ways to one camera, the LAN and the tunnel, in a made-up time: delays, losses, outages, and the calls the agent
makes when it hears nobody (roam_tick in uhagent.c). Which way the station's commands go, and how soon."""

import heapq
import itertools
import random
import struct
from types import SimpleNamespace

import pytest

import camera_agent as ca
import connections_runtime as cr
from test_agent_start import answer, station

LAN, TUNNEL = "10.1.1.2", "10.47.0.5"
ASK_S = ca.STATUS_MS / 1000
CALL_AFTER_S, CALL_EVERY_S, KEEP_EVERY_S = 2.0, 1.0, 10.0  # uhagent.c: CALL_AFTER_MS, CALL_EVERY_MS, KEEP_EVERY_MS
ONE_WAY_S = {LAN: (0.001, 0.004), TUNNEL: (0.03, 0.05)}
ALWAYS = lambda host, t: True  # noqa: E731


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    perf_counter = monotonic

    def time(self):
        return 1.8e9 + self.now


class World:
    """The camera's agent, both ways to it and the station's socket. ``up``: a packet to the camera gets through this way
    at this moment; ``down``: one from it (the same when not said)."""

    def __init__(self, tmp_path, patch, seed, up=ALWAYS, down=None, loss=None, selected="local"):
        tmp_path.mkdir()
        self.agent, _box = station(tmp_path)
        self.clock = Clock()
        patch.setattr(ca, "time", self.clock)
        patch.setattr(cr, "time", self.clock)
        self.agent._started_at = self.agent._status_at = self.t0 = self.clock.now
        self.rng, self.loss = random.Random(seed), loss or {}
        self.up, self.down = up, down or up
        self.key, self.start, self.last = self.agent._key, "ab" * 16, 0
        self.events, self.turns, self.inbox = [], itertools.count(), []
        self.roam, self.heard = {LAN: self.t0, TUNNEL: self.t0}, self.t0
        self.called = self.kept = -1e9
        self.calls = 0
        self.reached, self.used = [], [(0.0, self.agent._host)]  # when a command came / since when which way
        self.agent._socket_factory = lambda host: self
        self.agent._sock = self
        self._connections(selected)

    def _connections(self, selected):
        """The station's own rules for the camera's address (ConnectionsRuntime), without its screens and threads."""
        rules = cr.ConnectionsRuntime
        self.book = book = SimpleNamespace(
            _statuses={"cam": {}}, _selected={"cam": selected}, _agent_path={}, _agent_answered={}
        )
        book._host = lambda device, kind: {"local": LAN, "cloud": TUNNEL}.get(kind, "")
        book.agent_path_allowed = lambda device, host: rules.agent_path_allowed(book, device, host)
        self.agent._connections = SimpleNamespace(
            control_host=lambda device: rules.control_host(book, device),
            agent_paths=lambda device: rules.agent_paths(book, device),
            agent_path_allowed=book.agent_path_allowed,
            note_agent_path=lambda device, host: rules.note_agent_path(book, device, host),
        )

    def _at(self, when, what):
        heapq.heappush(self.events, (when, next(self.turns), what))

    def _go(self, host, way, what):
        if way(host, self.clock.now - self.t0) and self.rng.random() >= self.loss.get(host, 0):
            self._at(self.clock.now + self.rng.uniform(*ONE_WAY_S[host]), what)

    # --- the station's socket
    def sendto(self, data, addr):
        if data[3] == 2:
            self._go(addr[0], self.up, lambda: self._request(data, addr[0]))

    def recvfrom(self, n):
        if not self.inbox:
            raise BlockingIOError
        data, host = self.inbox.pop(0)
        return data, (host, ca.UDP_PORT)

    def close(self):
        pass

    # --- the camera
    def _request(self, data, host):
        seq, mine = struct.unpack_from("<I", data, 4)[0], ca.start_key(self.key, self.start)
        if data[-ca.MAC_LEN :] != ca.mac(mine, data[: -ca.MAC_LEN]):
            self._say(answer(seq, self.key, self.start), host)  # a «hello» of the station: changes nothing
        elif seq > self.last:
            self.last = seq
            self.roam[host] = self.heard = self.clock.now
            self._say(answer(seq, mine, self.start), host)

    def _say(self, data, host):
        def come():
            self.inbox.append((data, host))
            self.agent._read_answers()

        self._go(host, self.down, come)

    def _call(self, host):
        self.calls += 1
        quiet = round((self.clock.now - self.heard) * 1000)
        self._say(ca.build_hello(self.calls, 30, quiet, 0, False, ca.start_key(self.key, self.start)), host)

    def _camera(self):
        now = self.clock.now
        if now - self.heard >= CALL_AFTER_S:
            if now - self.called >= CALL_EVERY_S:
                self.called = now
                for host in self.roam:
                    self._call(host)
        else:
            self.called = -1e9
            if now - self.kept >= KEEP_EVERY_S:
                self.kept = now
                for host in [h for h, at in self.roam.items() if now - at >= KEEP_EVERY_S]:
                    self._call(host)
        self._at(now + 0.02, self._camera)

    # --- the station
    def _ask(self):
        self.agent._ask_status()
        self._at(self.clock.now + ASK_S, self._ask)

    def _command(self):
        now = self.clock.now - self.t0
        if self.up(self.agent._host, now):
            self.reached.append(now)
        self._at(self.clock.now + 0.02, self._command)

    def _look(self):
        for kind, host in (("local", LAN), ("cloud", TUNNEL)):
            now = self.clock.now - self.t0
            works = self.up(host, now) and self.down(host, now)
            self.book._statuses["cam"][kind] = {"state": "available" if works else "unavailable"}
        self._at(self.clock.now + 5, self._look)

    def run(self, seconds):
        for what in (self._look, self._ask, self._camera, self._command):
            self._at(self.clock.now, what)
        while self.events[0][0] <= self.t0 + seconds:
            when, _turn, what = heapq.heappop(self.events)
            self.clock.now = when
            what()
            if self.agent._host != self.used[-1][1]:
                self.used.append((round(when - self.t0, 3), self.agent._host))
        return self

    def silence(self, since):
        """The longest time without a command on the camera, from this moment on."""
        came = [since] + [t for t in self.reached if t >= since] + [self.clock.now - self.t0]
        return max(b - a for a, b in zip(came, came[1:]))


def out(since, until):
    return lambda host, t: not since <= t < until


def only_lan_out(since, until=1e9):
    return lambda host, t: host != LAN or not since <= t < until


@pytest.mark.parametrize("selected", ["local", "cloud"])
def test_after_a_cut_of_both_ways_the_commands_do_not_go_to_and_fro(tmp_path, monkeypatch, selected):
    """Both ways are back, the camera calls on both: the tunnel's call comes 40 ms after the LAN's and took the commands
    away from a LAN that works, for 5 s or to and fro within 40 ms."""
    for seed in range(12):
        back = 40 + random.Random(seed).random()
        world = World(tmp_path / str(seed), monkeypatch, seed, up=out(20, back), selected=selected).run(60)
        after = [at for at, host in world.used if at >= back]
        assert world.agent._host == LAN
        assert len(after) <= (0 if selected == "local" else 2), (seed, back, world.used)
        assert all(b - a > 0.1 for a, b in zip(after, after[1:])), (seed, back, world.used)


def test_a_way_that_only_calls_is_never_taken_for_the_quicker_one(tmp_path, monkeypatch):
    """The camera is heard through the LAN and does not hear the station there. Its call (every 10 s on a way not in use)
    made the LAN «fresh», with the delays measured before it died: every 10 s the commands went there for 1.5 s, lost."""
    for seed in range(6):
        cut = 20 + random.Random(seed).random()
        world = World(tmp_path / str(seed), monkeypatch, seed, up=only_lan_out(cut), down=ALWAYS).run(60)
        assert [host for _at, host in world.used] == [LAN, TUNNEL], (seed, world.used)
        assert world.silence(cut + ca.PATH_SWITCH_S + ASK_S + 0.1) < 0.1, "no command is lost after the one move"


def test_of_two_other_ways_the_one_that_answers_comes_first(tmp_path, monkeypatch):
    """The way in use fell silent: one that only called, with a small delay of long ago, is not better than one that
    answers now."""
    world = World(tmp_path / "x", monkeypatch, 1)
    agent, now = world.agent, world.clock.now
    agent._status_at = agent._started_at = now - ca.PATH_SWITCH_S - 0.1
    agent._path("10.1.1.9").update(rtt=[3, 3, 3], at=now - 30, hello=now)
    agent._path(TUNNEL).update(rtt=[80, 80, 80], at=now)
    agent._choose_path()
    assert agent._host == TUNNEL


# --- a way that dies is left as soon as ever ---------------------------------------------------------------------
@pytest.mark.parametrize("loss, most", [(0, 1.96), (0.1, 2.07)])
def test_a_dead_way_is_left_as_soon_as_ever(tmp_path, monkeypatch, loss, most):
    """``most``: the longest time without a command before this repair, measured with the same seeds."""
    longest = []
    for seed in range(12):
        cut = 20 + random.Random(seed).random()
        world = World(tmp_path / str(seed), monkeypatch, seed, up=only_lan_out(cut), loss={TUNNEL: loss}).run(40)
        assert world.agent._host == TUNNEL
        longest.append(world.silence(cut))
    assert max(longest) <= most, longest


@pytest.mark.parametrize("heard, most, mean", [(False, 0.9, 0.56), (True, 1.99, 1.68)])
def test_only_the_tunnel_comes_back(tmp_path, monkeypatch, heard, most, mean):
    """After a cut of both ways only the tunnel works again. ``heard``: the camera's calls still come through the LAN.
    ``most``, ``mean``: without a command before this repair, measured with the same seeds."""
    longest = []
    for seed in range(12):
        cut, back = 20, 40 + random.Random(seed).random()

        def up(host, t, back=back):
            return t < cut or (host == TUNNEL and t >= back)

        def down(host, t, back=back):
            return t < cut or t >= back and (host == TUNNEL or heard)

        world = World(tmp_path / str(seed), monkeypatch, seed, up=up, down=down).run(60)
        assert world.agent._host == TUNNEL, world.used
        longest.append(world.silence(back))
    assert max(longest) <= most and sum(longest) / len(longest) <= mean, longest
