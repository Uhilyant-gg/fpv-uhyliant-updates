"""The relay for CGNAT on both ends (turn_relay.py + wireguard_hub): a real UDP exchange through a small TURN server,
and when the hub decides to use it."""

import hashlib
import hmac
import select
import socket
import struct
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication

import hub_probe as hp
import meet
import turn_relay
import wireguard_hub as wh
from test_meet import Clock, TurnMeet, make_hub
from test_wireguard_hub import HUB, key

app = QCoreApplication.instance() or QCoreApplication([])


class TurnServer:
    """RFC 5766 over UDP on 127.0.0.1, long-term credentials (401 first, then integrity), stale nonce once,
    permissions by IP, ChannelBind/ChannelData. One allocation per client address."""

    def __init__(self, user="u", credential="p", stale_once=False):
        self.user, self.credential = user, credential
        self.realm, self.nonce = b"example.test", b"n1"
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.address = self.sock.getsockname()
        self.allocs = {}  # client -> {"relay": sock, "perms": set, "chan": {num: peer}, "peer_chan": {peer: num}}
        self.stale_once = stale_once
        self.counts = {}
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def close(self):
        self._stop = True
        self._thread.join(2)
        for a in self.allocs.values():
            a["relay"].close()
        self.sock.close()

    def _key(self):
        return hashlib.md5(
            self.user.encode() + b":" + self.realm + b":" + self.credential.encode(), usedforsecurity=False
        ).digest()

    def _reply(self, kind, txid, attrs, client, signed=True):
        self.sock.sendto(hp.message(kind, attrs, txid, self._key() if signed else b""), client)

    def _error(self, kind, txid, code, client):
        attrs = hp._attr(hp.A_ERROR, struct.pack(">HBB", 0, code // 100, code % 100))
        attrs += hp._attr(hp.A_REALM, self.realm) + hp._attr(hp.A_NONCE, self.nonce)
        self._reply(kind | 0x0110, txid, attrs, client, signed=False)

    def _verify(self, packet):
        at = packet.find(struct.pack(">HH", hp.A_MI, 20))
        if at < 0:
            return False
        head = bytearray(packet[:at])
        struct.pack_into(">H", head, 2, at - 20 + 24)
        return hmac.compare_digest(hmac.new(self._key(), bytes(head), hashlib.sha1).digest(), packet[at + 4 : at + 24])

    def _run(self):
        while not self._stop:
            socks = [self.sock] + [a["relay"] for a in self.allocs.values()]
            try:
                ready, _, _ = select.select(socks, [], [], 0.1)
            except (OSError, ValueError):
                continue
            for s in ready:
                try:
                    packet, source = s.recvfrom(4096)
                except OSError:
                    continue
                if s is self.sock:
                    self._from_client(packet, source)
                else:
                    self._from_peer(s, packet, source)

    def _from_peer(self, relay, packet, peer):
        for client, a in self.allocs.items():
            if a["relay"] is relay:
                if peer[0] not in a["perms"]:
                    self.counts["dropped"] = self.counts.get("dropped", 0) + 1
                    return
                num = a["peer_chan"].get(peer)
                if num:
                    self.sock.sendto(struct.pack(">HH", num, len(packet)) + packet, client)
                else:
                    attrs = hp._attr(hp.A_PEER, hp.xor_address(*peer)) + hp._attr(hp.A_DATA, packet)
                    self.sock.sendto(hp.message(hp.DATA_IND, attrs, b"\0" * 12), client)

    def _from_client(self, packet, client):
        if 0x40 <= packet[0] <= 0x7F:
            num, size = struct.unpack_from(">HH", packet)
            a = self.allocs.get(client)
            if a and num in a["chan"]:
                self.counts["chandata"] = self.counts.get("chandata", 0) + 1
                a["relay"].sendto(packet[4 : 4 + size], a["chan"][num])
            return
        got = hp.parse(packet)
        if not got:
            return
        kind, txid, attrs = got
        self.counts[kind] = self.counts.get(kind, 0) + 1
        a = self.allocs.get(client)
        if kind == hp.SEND:
            ip, port = hp.read_xor_address(attrs.get(hp.A_PEER, b""))
            if a and ip in a["perms"]:
                a["relay"].sendto(attrs[hp.A_DATA], (ip, port))
            return
        if hp.A_MI not in attrs or not self._verify(packet):
            self._error(kind, txid, 401, client)
            return
        if self.stale_once and kind == hp.REFRESH:
            self.stale_once = False
            self.nonce = b"n2"
            self._error(kind, txid, 438, client)
            return
        if attrs.get(hp.A_NONCE) != self.nonce:
            self._error(kind, txid, 438, client)
            return
        if kind == hp.ALLOCATE:
            relay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            relay.bind(("127.0.0.1", 0))
            self.allocs[client] = {"relay": relay, "perms": set(), "chan": {}, "peer_chan": {}}
            self._reply(kind | 0x0100, txid, hp._attr(hp.A_RELAYED, hp.xor_address(*relay.getsockname())), client)
        elif kind == hp.PERMISSION and a:
            a["perms"].add(hp.read_xor_address(attrs[hp.A_PEER])[0])
            self._reply(kind | 0x0100, txid, b"", client)
        elif kind == turn_relay.CHANNEL_BIND and a:
            num = struct.unpack_from(">H", attrs[turn_relay.A_CHANNEL])[0]
            peer = hp.read_xor_address(attrs[hp.A_PEER])
            a["chan"][num] = peer
            a["peer_chan"][peer] = num
            self._reply(kind | 0x0100, txid, b"", client)
        elif kind == hp.REFRESH:
            lifetime = struct.unpack(">I", attrs.get(hp.A_LIFETIME, b"\0\0\2\x58"))[0]
            if lifetime == 0 and a:
                a["relay"].close()
                self.allocs.pop(client)
            self._reply(kind | 0x0100, txid, b"", client)


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def server():
    s = TurnServer()
    yield s
    s.close()


def ice(server):
    return {"urls": [f"turn:127.0.0.1:{server.address[1]}?transport=udp"], "username": "u", "credential": "p"}


def test_wireguard_packets_cross_the_relay_both_ways(server):
    hub = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # the hub's WireGuard (UDP 51847 in life)
    hub.bind(("127.0.0.1", 0))
    hub.settimeout(2)
    camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)  # the camera's kernel WireGuard behind its NAT
    camera.bind(("127.0.0.1", 0))
    camera.settimeout(2)
    relay = turn_relay.start(ice(server), "127.0.0.1", 0, hub.getsockname()[1], turn_factory=hp.Turn)
    assert relay is not None and relay.address and relay.endpoint.startswith("127.0.0.1:")
    try:
        # the camera sends first (it read R from the hub's record): the hub gets it from the bridge
        camera.sendto(b"\x01handshake", relay.relay)
        data, source = hub.recvfrom(2048)
        assert data == b"\x01handshake" and source == ("127.0.0.1", relay.local_port)
        assert wait_for(lambda: relay.bound)
        # the hub answers to the bridge: the camera gets it from R, as from any hub address
        hub.sendto(b"\x02response", ("127.0.0.1", relay.local_port))
        data, source = camera.recvfrom(2048)
        assert data == b"\x02response" and source == relay.relay
        # video-sized packets, many: ChannelData once bound
        for i in range(200):
            camera.sendto(bytes([4]) + bytes(1300), relay.relay)
            hub.recvfrom(2048)
            hub.sendto(bytes([4]) + struct.pack(">I", i), ("127.0.0.1", relay.local_port))
            assert camera.recvfrom(2048)[0][1:] == struct.pack(">I", i)
        assert server.counts.get("chandata", 0) >= 150 and relay.carrying()
        # a stranger at another address is not let through (permission is the camera's IP only)
        assert relay.camera_ip == "127.0.0.1"
    finally:
        relay.stop()
        hub.close()
        camera.close()
    assert wait_for(lambda: not server.allocs)  # the relay address was given back


def test_a_new_port_of_the_cameras_nat_is_followed(server):
    hub = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    hub.bind(("127.0.0.1", 0))
    hub.settimeout(2)
    relay = turn_relay.start(ice(server), "127.0.0.1", 0, hub.getsockname()[1], turn_factory=hp.Turn)
    try:
        for _ in range(2):  # the camera's NAT mapping changed (a new socket = a new source port)
            camera = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            camera.bind(("127.0.0.1", 0))
            camera.settimeout(2)
            camera.sendto(b"\x01hi", relay.relay)
            assert hub.recvfrom(2048)[0] == b"\x01hi"
            assert wait_for(lambda: relay.peer == camera.getsockname() and relay.bound)
            hub.sendto(b"\x02back", ("127.0.0.1", relay.local_port))
            assert camera.recvfrom(2048)[0] == b"\x02back"
            camera.close()
    finally:
        relay.stop()
        hub.close()


def test_refresh_survives_a_stale_nonce_and_a_dead_server_is_seen(server):
    clock = Clock()
    server.stale_once = True
    turn = hp.Turn(server.address, "u", "p")
    relay = turn_relay.Relay(server.address, "u", "p", "127.0.0.1", 0, 9, turn=turn, clock=clock)
    relay.start()
    try:
        clock.now += turn_relay.REFRESH_S
        assert wait_for(lambda: server.counts.get(hp.REFRESH, 0) >= 2)  # 438, then again with the new nonce
        assert wait_for(lambda: not relay._pending) and not relay.dead
        server._stop = True
        clock.now += turn_relay.REFRESH_S + turn_relay.DEAD_S + 1
        assert wait_for(lambda: relay.dead != "")
    finally:
        relay.stop()


def test_no_relay_without_an_ipv4_camera_address_or_turn_url():
    assert turn_relay.start({"urls": ["turns:x.test:443?transport=tcp"]}, "203.0.113.9") is None
    assert turn_relay.start({"urls": ["turn:x.test:3478"]}, "2001:db8::9") is None


def test_records_carry_a_relay_per_camera_only_as_a_plain_address():
    cam = meet.id_for(key(3))
    rec = meet.hub_record(
        51847, [], ["192.168.1.10"], {cam: "141.101.90.1:40000", "bad": "1.2.3.4:5", cam[:-1] + "x": "x"}
    )
    assert rec["relay"] == {cam: "141.101.90.1:40000"}
    assert "relay" not in meet.hub_record(51847, relay={cam: "[2001:db8::1]:5"})
    assert meet.camera_ipv4({"ip": "100.64.1.2"}) == "100.64.1.2" and meet.camera_ipv4({"ip": "2001:db8::1"}) == ""


class FakeRelay:
    def __init__(self, camera_ip, n):
        self.camera_ip, self.relay = camera_ip, ("141.101.90.1", 40000 + n)
        self.local_port, self.rtt_ms, self.dead, self.stopped, self.rx_at = 50000 + n, 23, "", False, None
        self.clock = None

    endpoint = property(lambda self: f"127.0.0.1:{self.local_port}")
    address = property(lambda self: f"{self.relay[0]}:{self.relay[1]}")

    def alive(self):
        return not self.dead

    def carrying(self, within_s=10.0):
        return self.rx_at is not None and self.clock() - self.rx_at < within_s

    def stop(self):
        self.stopped = True


class RelayMeet(TurnMeet):
    def turn(self, record_id, token, ttl=0):
        self.ttl = ttl
        return super().turn(record_id, token)


def relay_hub(tmp_path, has_turn=True, camera_ip="100.64.20.3"):
    server, clock = RelayMeet(has_turn), Clock()
    alive = {"on": False}
    h, backend = make_hub(
        tmp_path,
        server,
        alive=lambda ip: alive["on"],
        clock=clock,
        reach=lambda: {"state": "cgnat", "ok": False, "message": "", "endpoints": []},
    )
    made = []

    def factory(ice, ip, port, hub_port):
        r = FakeRelay(ip, len(made))
        r.clock = clock
        made.append((r, ice, port, hub_port))
        return r

    h._relay_factory = factory
    camera_key = key(7)
    h._book.put("cam-1", camera_key)
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, camera_ip)
    return h, backend, server, clock, alive, made, camera_key


def test_both_behind_cgnat_the_hub_uses_the_relay_by_itself(tmp_path):
    h, backend, server, clock, alive, made, camera_key = relay_hub(tmp_path)
    h.meetTick()  # the camera published, the hub tries it directly first
    assert not made and h._relay_wanted
    clock.now += wh.RELAY_AFTER_S
    h.meetTick()
    assert len(made) == 1
    relay, creds, port, hub_port = made[0]
    assert relay.camera_ip == "100.64.20.3" and port == 51848 and hub_port == wh.PORT
    assert server.ttl == turn_relay.RELAY_TTL_S
    # the camera reads R from the hub's record; the hub sends to the bridge
    hub_rec = server.records[meet.id_for(HUB)][0]
    assert hub_rec["relay"] == {meet.id_for(camera_key): "141.101.90.1:40000"}
    assert f"peer {camera_key} {h.address_of('cam-1')} 127.0.0.1:50000" in backend.requests[-1]
    assert "ретранслятор" in h.meetReason("cam-1") and h.relayFor("cam-1")["on"] is True
    # the camera came through it: kept while it carries, also when the rendezvous says the same place
    alive["on"] = True
    relay.rx_at = clock.now
    clock.now += 30
    h.meetTick()
    assert h.relayFor("cam-1")["on"] and not relay.stopped and h.meetReason("cam-1") == ""
    assert "127.0.0.1:50000" in backend.requests[-1]
    # the PC changed network: the allocation is dropped, direct first again
    h.networkMoved()
    assert relay.stopped and not h.relayFor("cam-1")["on"]
    assert "relay" not in server.records[meet.id_for(HUB)][0]


def test_without_a_turn_key_the_station_says_so_and_how(tmp_path):
    h, backend, server, clock, alive, made, _ = relay_hub(tmp_path, has_turn=False)
    h.meetTick()
    clock.now += wh.RELAY_AFTER_S
    h.meetTick()
    assert not made and h.meetReason("cam-1") == wh.NO_TURN_TEXT and h.turnKey == "missing"
    asked = server.turns
    clock.now += 60
    h.meetTick()
    assert server.turns == asked  # asked again only after 10 min
    assert h.turnHelpUrl.endswith("tools/meet_worker/README_UA.md")


def test_a_camera_that_wrote_over_ipv6_only_cannot_get_a_relay(tmp_path):
    h, backend, server, clock, alive, made, _ = relay_hub(tmp_path, camera_ip="2001:db8::9")
    h.meetTick()
    clock.now += wh.RELAY_AFTER_S
    h.meetTick()
    assert not made and "лише IPv6" in h.meetReason("cam-1")


def test_a_relay_that_carries_nothing_or_died_is_renewed(tmp_path):
    h, backend, server, clock, alive, made, camera_key = relay_hub(tmp_path)
    h.meetTick()
    clock.now += wh.RELAY_AFTER_S
    h.meetTick()
    first = made[0][0]
    clock.now += wh.RELAY_IDLE_S
    h.meetTick()  # a minute through the relay and nothing came: a new one
    assert first.stopped and len(made) == 2
    made[1][0].dead = "refresh 401"  # credentials expired
    h.meetTick()
    assert made[1][0].stopped and len(made) == 3
    # the camera moved to another network (new public address): a new permission = a new relay
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, "100.64.99.9")
    clock.now += 31
    h.meetTick()
    assert made[2][0].stopped and made[-1][0].camera_ip == "100.64.99.9"
    h.remove("cam-1")
    assert wait_for(lambda: made[-1][0].stopped)


def test_a_camera_back_directly_leaves_the_relay(tmp_path):
    h, backend, server, clock, alive, made, _ = relay_hub(tmp_path)
    h.meetTick()
    clock.now += wh.RELAY_AFTER_S
    h.meetTick()
    alive["on"] = True  # answers, but nothing through the relay (it came back directly, e.g. the LAN)
    clock.now += wh.RELAY_IDLE_S
    h.meetTick()
    assert made[0][0].stopped and not h.relayFor("cam-1")["on"]
    h.shutdown()
