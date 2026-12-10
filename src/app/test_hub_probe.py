"""The outside check of the group hub's port (hub_probe): a WireGuard handshake sent through a TURN relay.

A small TURN relay here (real UDP sockets on 127.0.0.1, long-term credentials checked like Cloudflare's) carries the
probe; the hub is either a stand-in that checks the initiation's mac1 or, with UH_REAL_WG=1 on Linux as root (CI job
virtual-camera-e2e), a REAL WireGuard interface in its own network namespace."""

import base64
import hashlib
import hmac
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import hub_probe as hp

USER, PASSWORD, REALM = "user1", "secret-pass", b"example.test"


class FakeTurn:
    """One-allocation TURN relay (RFC 5766 over UDP): 401 first, then MESSAGE-INTEGRITY checked on every request."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.address = self.sock.getsockname()
        self.relay = None
        self.client = None
        self.permitted = set()
        self.refreshed_to_zero = False
        self.bad_integrity = 0
        self.stop = False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def key(self):
        return hashlib.md5(f"{USER}:".encode() + REALM + f":{PASSWORD}".encode()).digest()

    def signed(self, packet):
        at = packet.rfind(struct.pack(">HH", hp.A_MI, 20))
        if at < 0:
            return False
        head = bytearray(packet[:at])
        struct.pack_into(">H", head, 2, at - 20 + 24)
        return hmac.compare_digest(hmac.new(self.key(), bytes(head), hashlib.sha1).digest(), packet[at + 4 : at + 24])

    def answer(self, kind, txid, attrs=b""):
        self.sock.sendto(hp.message(kind, attrs, txid), self.client)

    def run(self):
        while not self.stop:
            if self.relay is not None:
                try:
                    data, peer = self.relay.recvfrom(2048)
                    if peer[0] in self.permitted:
                        attrs = hp._attr(hp.A_PEER, hp.xor_address(*peer)) + hp._attr(hp.A_DATA, data)
                        self.sock.sendto(hp.message(hp.DATA_IND, attrs, os.urandom(12)), self.client)
                except (socket.timeout, BlockingIOError):
                    pass
            try:
                packet, self.client = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            kind, txid, attrs = hp.parse(packet)
            if kind == hp.SEND:
                ip, port = hp.read_xor_address(attrs[hp.A_PEER])
                if ip in self.permitted:
                    self.relay.sendto(attrs[hp.A_DATA], (ip, port))
                continue
            if hp.A_MI not in attrs:
                err = (
                    hp._attr(hp.A_ERROR, b"\x00\x00\x04\x01")
                    + hp._attr(hp.A_REALM, REALM)
                    + hp._attr(hp.A_NONCE, b"n1")
                )
                self.answer(kind | 0x0110, txid, err)
                continue
            if not self.signed(packet) or attrs.get(hp.A_USERNAME) != USER.encode():
                self.bad_integrity += 1
                self.answer(kind | 0x0110, txid, hp._attr(hp.A_ERROR, b"\x00\x00\x04\x01"))
                continue
            if kind == hp.ALLOCATE:
                self.relay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.relay.bind(("127.0.0.1", 0))
                self.relay.settimeout(0.02)
                self.answer(
                    hp.ALLOCATE | 0x0100, txid, hp._attr(hp.A_RELAYED, hp.xor_address(*self.relay.getsockname()))
                )
            elif kind == hp.PERMISSION:
                self.permitted.add(hp.read_xor_address(attrs[hp.A_PEER])[0])
                self.answer(hp.PERMISSION | 0x0100, txid)
            elif kind == hp.REFRESH:
                self.refreshed_to_zero = attrs.get(hp.A_LIFETIME) == b"\x00\x00\x00\x00"
                self.answer(hp.REFRESH | 0x0100, txid)

    def close(self):
        self.stop = True
        self.thread.join(2)
        self.sock.close()


class StandInHub:
    """Answers a valid initiation (mac1 by its key) with a 92-byte response, like the hub's WireGuard."""

    def __init__(self, hub_key_b64, answer=True):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.key = base64.b64decode(hub_key_b64)
        self.answer, self.seen, self.stop = answer, [], False
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while not self.stop:
            try:
                packet, peer = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            mac1 = hp._mac(hp._hash(hp.LABEL_MAC1, self.key), packet[:116])
            ok = len(packet) == 148 and packet[0] == 1 and mac1 == packet[116:132]
            self.seen.append(ok)
            if ok and self.answer:
                sender = struct.unpack_from("<I", packet, 4)[0]
                self.sock.sendto(struct.pack("<B3xII", 2, 77, sender) + b"\x00" * 80, peer)


ICE = {"urls": ["turn:127.0.0.1:0?transport=udp"], "username": USER, "credential": PASSWORD}


def run_probe(turn, port, hub_key, private, **kw):
    ice = dict(ICE, urls=[f"turn:127.0.0.1:{turn.address[1]}?transport=udp"])
    return hp.probe("127.0.0.1", port, hub_key, private, ice, wait_s=0.6, **kw)


def test_initiation_is_a_wireguard_handshake():
    hub_priv = hp.new_key()
    hub = hp.public_of(hub_priv)
    packet = hp.initiation(hp.new_key(), hub, 0x01020304)
    assert len(packet) == hp.INITIATION_SIZE and packet[0] == 1 and packet[4:8] == b"\x04\x03\x02\x01"
    assert packet[116:132] == hp._mac(hp._hash(hp.LABEL_MAC1, base64.b64decode(hub)), packet[:116])
    assert packet[132:] == b"\x00" * 16
    assert hp.is_answer(struct.pack("<B3xII", 2, 9, 0x01020304) + b"\x00" * 80, 0x01020304)
    assert not hp.is_answer(struct.pack("<B3xII", 2, 9, 5) + b"\x00" * 80, 0x01020304)
    assert hp.is_answer(struct.pack("<B3xI", 3, 0x01020304) + b"\x00" * 56, 0x01020304)  # a cookie reply


def test_turn_urls():
    assert hp.udp_server(["turn:turn.cloudflare.com:3478?transport=udp", "turns:x:5349"]) == (
        "turn.cloudflare.com",
        3478,
    )
    assert hp.udp_server("turn:t.test") == ("t.test", 3478)
    assert hp.udp_server(["turns:t.test:443?transport=tcp", "turn:t.test:80?transport=tcp"]) is None


def test_open_port_answers_through_the_relay():
    turn, hub_priv = FakeTurn(), hp.new_key()
    hub = StandInHub(hp.public_of(hub_priv))
    try:
        assert run_probe(turn, hub.port, hp.public_of(hub_priv), hp.new_key()) is True
        assert hub.seen == [True] and turn.bad_integrity == 0 and turn.refreshed_to_zero
    finally:
        hub.stop = True
        turn.close()


def test_closed_port_and_no_relay():
    turn, hub_priv = FakeTurn(), hp.new_key()
    silent = StandInHub(hp.public_of(hub_priv), answer=False)
    try:
        assert run_probe(turn, silent.port, hp.public_of(hub_priv), hp.new_key()) is False
        assert silent.seen == [True, True]  # tried twice
    finally:
        silent.stop = True
        turn.close()
    dead = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dead.bind(("127.0.0.1", 0))
    ice = dict(ICE, urls=[f"turn:127.0.0.1:{dead.getsockname()[1]}"])
    try:
        assert hp.probe("127.0.0.1", 9, hp.public_of(hub_priv), hp.new_key(), ice, wait_s=0.2) is None
    finally:
        dead.close()
    assert hp.probe("127.0.0.1", 9, "", hp.new_key(), ICE) is None
    assert hp.probe("127.0.0.1", 9, hp.public_of(hub_priv), hp.new_key(), {"urls": ["turns:x:443"]}) is None


REAL = r"""
import sys
sys.path.insert(0, sys.argv[1])
import test_hub_probe as t, hub_probe as hp
turn = t.FakeTurn()
ok = t.run_probe(turn, 51847, sys.argv[2], sys.argv[3])
turn.close()
print("answered" if ok else "silent:" + repr(ok))
"""


@pytest.mark.skipif(
    not (os.environ.get("UH_REAL_WG") and sys.platform == "linux" and shutil.which("wg") and os.geteuid() == 0),
    reason="a real WireGuard needs Linux, root and wireguard-tools (CI: UH_REAL_WG=1)",
)
def test_a_real_wireguard_hub_answers_the_probe(tmp_path):
    def sh(*args, **kw):
        done = subprocess.run(args, capture_output=True, text=True, **kw)
        assert done.returncode == 0, f"{' '.join(args[:6])}…: {done.returncode} {done.stdout} {done.stderr}"
        return done

    ns = "uhprobe"
    subprocess.run(["ip", "netns", "del", ns], capture_output=True)
    sh("ip", "netns", "add", ns)
    try:
        sh("ip", "-n", ns, "link", "set", "lo", "up")
        sh("ip", "-n", ns, "link", "add", "uhhub", "type", "wireguard")
        hub_priv, probe_priv = hp.new_key(), hp.new_key()
        # Only there AppArmor lets `wg` read a key on Ubuntu (CI refused /tmp and /dev/stdin), as wg_video.py.
        key_file = Path("/etc/wireguard") / f"{ns}-hub.key"
        key_file.parent.mkdir(mode=0o700, exist_ok=True)
        key_file.touch(mode=0o600)
        key_file.write_text(hub_priv + "\n")
        sh(
            "ip",
            "netns",
            "exec",
            ns,
            "wg",
            "set",
            "uhhub",
            "private-key",
            str(key_file),
            "listen-port",
            "51847",
            "peer",
            hp.public_of(probe_priv),
            "allowed-ips",
            "10.47.255.254/32",
        )
        sh("ip", "-n", ns, "link", "set", "uhhub", "up")
        here = str(Path(__file__).resolve().parent)
        out = sh(
            "ip", "netns", "exec", ns, sys.executable, "-c", REAL, here, hp.public_of(hub_priv), probe_priv, cwd=here
        )
        assert out.stdout.strip() == "answered", out.stdout + out.stderr
        # A probe signed with a key the hub does not know gets no answer: only the hub's own peer is let in.
        out = sh(
            "ip", "netns", "exec", ns, sys.executable, "-c", REAL, here, hp.public_of(hub_priv), hp.new_key(), cwd=here
        )
        assert out.stdout.strip() == "silent:False", out.stdout + out.stderr
    finally:
        subprocess.run(["ip", "netns", "del", ns], capture_output=True)
        (Path("/etc/wireguard") / f"{ns}-hub.key").unlink(missing_ok=True)


def test_the_video_ports_packet_goes_out_through_the_relay():
    # «Адреса станції» (station_reach): the relay only sends; the station's own listener looks whether it came.
    turn = FakeTurn()
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listener.bind(("127.0.0.1", 0))
    listener.settimeout(2)
    try:
        ice = dict(ICE, urls=[f"turn:127.0.0.1:{turn.address[1]}?transport=udp"])
        assert hp.send_from_outside("127.0.0.1", listener.getsockname()[1], b"UHUDPabc", ice, turn_factory=hp.Turn)
        assert listener.recvfrom(64)[0] == b"UHUDPabc"
        assert turn.refreshed_to_zero, "the allocation is given back"
        assert hp.send_from_outside("127.0.0.1", 9, b"x", {"urls": []}) is None, "no relay"
    finally:
        listener.close()
        turn.close()
