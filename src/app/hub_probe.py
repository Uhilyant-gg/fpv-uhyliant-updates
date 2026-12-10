"""Is the group's WireGuard hub really reachable from the internet? A check from outside (owner, 2026-12-10).

Before this, «Роутер не відкрив порт сам» was a guess (also when no router answered at all). Now an outside party
sends one real WireGuard handshake to this PC's public address and port, and the station looks whether the hub
answered:

- nothing of ours outside can send UDP (the rendezvous uh-meet is a Cloudflare Worker: TCP only), so the probe goes
  through a TURN relay: Cloudflare's own TURN service (turn.cloudflare.com). The rendezvous hands out short-lived TURN
  credentials only to a hub that owns its rendezvous record (POST /v1/turn with the hub's token): the owner adds a
  TURN key to the worker once (tools/meet_worker/README_UA.md). Without it the check says «не перевірено ззовні»;
- the station allocates a relay address there, allows its own public address as the peer, and sends a WireGuard
  handshake initiation (Noise IK, the WireGuard whitepaper §5.4.2) from the relay to <public IP>:51847, signed with
  the «probe» key: a peer of the hub (wireguard_hub.PROBE_IP) whose private key only this station has;
- only the hub's WireGuard, reached through the router, answers it (a handshake response, or a cookie reply under
  load) — that answer comes back through the relay: «відкрито ✓ (перевірено ззовні)». No answer in a few seconds
  (tried twice): «закрито». The relay cannot be reached: «не перевірено».

Nothing here is secret beyond the probe's own key; the TURN credentials live 10 minutes and are never written down.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import socket
import struct
import time

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, PublicFormat, NoEncryption

# --- WireGuard's handshake initiation (whitepaper §5.4.2) ------------------------------------------------------------
CONSTRUCTION = b"Noise_IKpsk2_25519_ChaChaPoly_BLAKE2s"
IDENTIFIER = b"WireGuard v1 zx2c4 Jason@zx2c4.com"
LABEL_MAC1 = b"mac1----"
INITIATION_SIZE = 148
RESPONSE_SIZE = 92
COOKIE_SIZE = 64


def _hash(*parts: bytes) -> bytes:
    h = hashlib.blake2s()
    for part in parts:
        h.update(part)
    return h.digest()


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.blake2s).digest()


def _mac(key: bytes, data: bytes) -> bytes:
    return hashlib.blake2s(data, digest_size=16, key=key).digest()


def _aead(key: bytes, plain: bytes, auth: bytes) -> bytes:
    return ChaCha20Poly1305(key).encrypt(b"\x00" * 12, plain, auth)


def _raw(public) -> bytes:
    return public.public_bytes(Encoding.Raw, PublicFormat.Raw)


def tai64n(now: float | None = None) -> bytes:
    now = time.time() if now is None else now
    seconds = int(now)
    return struct.pack(">QI", 0x400000000000000A + seconds, int((now - seconds) * 1e9))


def new_key() -> str:
    """A new WireGuard private key (base64, as `wg genkey`)."""
    raw = X25519PrivateKey.generate().private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    return base64.b64encode(raw).decode("ascii")


def public_of(private_b64: str) -> str:
    private = X25519PrivateKey.from_private_bytes(base64.b64decode(private_b64))
    return base64.b64encode(_raw(private.public_key())).decode("ascii")


def initiation(private_b64: str, responder_b64: str, sender: int, now: float | None = None, ephemeral=None) -> bytes:
    """A handshake initiation from ``private_b64`` to the responder (148 bytes, mac2 zero)."""
    static = X25519PrivateKey.from_private_bytes(base64.b64decode(private_b64))
    responder_raw = base64.b64decode(responder_b64)
    responder = X25519PublicKey.from_public_bytes(responder_raw)
    eph = ephemeral or X25519PrivateKey.generate()
    eph_pub = _raw(eph.public_key())
    chaining = _hash(CONSTRUCTION)
    h = _hash(_hash(chaining, IDENTIFIER), responder_raw)
    h = _hash(h, eph_pub)
    temp = _hmac(chaining, eph_pub)
    chaining = _hmac(temp, b"\x01")
    temp = _hmac(chaining, eph.exchange(responder))
    chaining = _hmac(temp, b"\x01")
    key = _hmac(temp, chaining + b"\x02")
    encrypted_static = _aead(key, _raw(static.public_key()), h)
    h = _hash(h, encrypted_static)
    temp = _hmac(chaining, static.exchange(responder))
    chaining = _hmac(temp, b"\x01")
    key = _hmac(temp, chaining + b"\x02")
    encrypted_time = _aead(key, tai64n(now), h)
    body = struct.pack("<B3xI", 1, sender) + eph_pub + encrypted_static + encrypted_time
    mac1 = _mac(_hash(LABEL_MAC1, responder_raw), body)
    return body + mac1 + b"\x00" * 16


def is_answer(packet: bytes, sender: int) -> bool:
    """The hub's handshake response (or its cookie reply) to our initiation ``sender``."""
    if len(packet) == RESPONSE_SIZE and packet[0] == 2:
        return struct.unpack_from("<I", packet, 8)[0] == sender
    if len(packet) == COOKIE_SIZE and packet[0] == 3:
        return struct.unpack_from("<I", packet, 4)[0] == sender
    return False


# --- a small TURN client (RFC 5766 over UDP, long-term credentials) ----------------------------------------------------
MAGIC = 0x2112A442
ALLOCATE, REFRESH, SEND, DATA_IND, PERMISSION = 0x0003, 0x0004, 0x0016, 0x0017, 0x0008
A_USERNAME, A_MI, A_ERROR, A_REALM, A_NONCE = 0x0006, 0x0008, 0x0009, 0x0014, 0x0015
A_PEER, A_DATA, A_RELAYED, A_TRANSPORT, A_LIFETIME = 0x0012, 0x0013, 0x0016, 0x0019, 0x000D


def _attr(kind: int, value: bytes) -> bytes:
    return struct.pack(">HH", kind, len(value)) + value + b"\x00" * (-len(value) % 4)


def xor_address(ip: str, port: int) -> bytes:
    raw = ipaddress.IPv4Address(ip).packed
    xored = bytes(a ^ b for a, b in zip(raw, struct.pack(">I", MAGIC)))
    return struct.pack(">BBH", 0, 1, port ^ (MAGIC >> 16)) + xored


def read_xor_address(value: bytes) -> tuple[str, int]:
    if len(value) < 8 or value[1] != 1:
        return "", 0
    port = struct.unpack_from(">H", value, 2)[0] ^ (MAGIC >> 16)
    raw = bytes(a ^ b for a, b in zip(value[4:8], struct.pack(">I", MAGIC)))
    return str(ipaddress.IPv4Address(raw)), port


def message(kind: int, attrs: bytes, txid: bytes, key: bytes = b"") -> bytes:
    """A STUN message; with ``key`` a MESSAGE-INTEGRITY attribute closes it."""
    if not key:
        return struct.pack(">HHI", kind, len(attrs), MAGIC) + txid + attrs
    head = struct.pack(">HHI", kind, len(attrs) + 24, MAGIC) + txid
    digest = hmac.new(key, head + attrs, hashlib.sha1).digest()
    return head + attrs + _attr(A_MI, digest)


def parse(packet: bytes):
    """(type, txid, {attr: value}) or None for anything that is not STUN."""
    if len(packet) < 20:
        return None
    kind, length, magic = struct.unpack_from(">HHI", packet)
    if magic != MAGIC or length + 20 > len(packet):
        return None
    attrs, at = {}, 20
    while at + 4 <= 20 + length:
        a, size = struct.unpack_from(">HH", packet, at)
        attrs.setdefault(a, packet[at + 4 : at + 4 + size])
        at += 4 + size + (-size % 4)
    return kind, packet[8:20], attrs


def error_code(attrs) -> int:
    value = attrs.get(A_ERROR, b"")
    return value[2] * 100 + value[3] if len(value) >= 4 else 0


class TurnError(OSError):
    pass


class Turn:
    """One allocation on a TURN server (UDP); ``sock`` may be replaced in tests."""

    def __init__(self, server: tuple[str, int], username: str, password: str, sock=None, wait_s: float = 2.0):
        self.server = server
        self.username, self.password = username, password
        self.sock = sock or socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(wait_s)
        self.realm = b""
        self.nonce = b""
        self.relay = ("", 0)

    def _key(self) -> bytes:
        return hashlib.md5(self.username.encode() + b":" + self.realm + b":" + self.password.encode()).digest()

    def _auth(self) -> bytes:
        return _attr(A_USERNAME, self.username.encode()) + _attr(A_REALM, self.realm) + _attr(A_NONCE, self.nonce)

    def _ask(self, kind: int, attrs: bytes, signed: bool = True):
        for _ in range(3):  # a stale nonce (438) or the first unauthenticated try (401): once more with the new one
            txid = secrets.token_bytes(12)
            packet = message(
                kind,
                attrs + (self._auth() if signed and self.realm else b""),
                txid,
                self._key() if signed and self.realm else b"",
            )
            self.sock.sendto(packet, self.server)
            answer = self._wait(txid)
            if answer is None:
                raise TurnError("no answer")
            kind_back, attrs_back = answer
            if kind_back == kind | 0x0100:
                return attrs_back
            code = error_code(attrs_back)
            if code in (401, 438) and A_NONCE in attrs_back:
                self.realm = attrs_back.get(A_REALM, self.realm)
                self.nonce = attrs_back[A_NONCE]
                continue
            raise TurnError(f"error {code}")
        raise TurnError("refused")

    def _wait(self, txid: bytes):
        end = time.monotonic() + (self.sock.gettimeout() or 2.0)
        while time.monotonic() < end:
            try:
                packet, _ = self.sock.recvfrom(2048)
            except socket.timeout:
                return None
            got = parse(packet)
            if got and got[1] == txid:
                return got[0], got[2]
        return None

    def allocate(self):
        attrs = self._ask(ALLOCATE, _attr(A_TRANSPORT, b"\x11\x00\x00\x00"))
        self.relay = read_xor_address(attrs.get(A_RELAYED, b""))
        return self.relay

    def permit(self, ip: str):
        self._ask(PERMISSION, _attr(A_PEER, xor_address(ip, 0)))

    def send(self, ip: str, port: int, data: bytes):
        attrs = _attr(A_PEER, xor_address(ip, port)) + _attr(A_DATA, data)
        self.sock.sendto(message(SEND, attrs, secrets.token_bytes(12)), self.server)

    def receive(self, wait_s: float):
        """Yields (peer ip, port, data) of the Data indications arriving in ``wait_s`` seconds."""
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            self.sock.settimeout(max(0.05, end - time.monotonic()))
            try:
                packet, _ = self.sock.recvfrom(2048)
            except socket.timeout:
                return
            got = parse(packet)
            if got and got[0] == DATA_IND and A_DATA in got[2]:
                ip, port = read_xor_address(got[2].get(A_PEER, b""))
                yield ip, port, got[2][A_DATA]

    def close(self):
        try:
            self._ask(REFRESH, _attr(A_LIFETIME, b"\x00\x00\x00\x00"))
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


TURN_URL = re.compile(r"turns?:([A-Za-z0-9.-]+)(?::(\d{1,5}))?(\?transport=(udp|tcp))?")


def udp_server(urls) -> tuple[str, int] | None:
    """The first plain UDP TURN address of an iceServers «urls» list."""
    for url in urls if isinstance(urls, list) else [urls]:
        match = TURN_URL.fullmatch(str(url or ""))
        if match and url.startswith("turn:") and match.group(4) in (None, "udp"):
            return match.group(1), int(match.group(2) or 3478)
    return None


def probe(
    public_ip: str,
    port: int,
    hub_key: str,
    probe_private: str,
    ice: dict,
    turn_factory=None,
    tries: int = 2,
    wait_s: float = 2.5,
) -> bool | None:
    """True: the hub answered from outside; False: nothing came back; None: no relay to check from."""
    server = udp_server((ice or {}).get("urls"))
    if not server or not public_ip or not hub_key or not probe_private:
        return None
    try:
        address = socket.gethostbyname(server[0]) if turn_factory is None else server[0]
    except OSError:
        return None
    make = turn_factory or Turn
    turn = make((address, server[1]), str(ice.get("username") or ""), str(ice.get("credential") or ""))
    try:
        try:
            turn.allocate()
            turn.permit(public_ip)
        except OSError:
            return None
        for _ in range(tries):
            sender = struct.unpack("<I", os.urandom(4))[0]
            turn.send(public_ip, port, initiation(probe_private, hub_key, sender))
            for ip, from_port, data in turn.receive(wait_s):
                if ip == public_ip and from_port == port and is_answer(data, sender):
                    return True
        return False
    finally:
        turn.close()


def send_from_outside(public_ip: str, port: int, data: bytes, ice: dict, turn_factory=None, copies: int = 2):
    """«Адреса станції»'s check from outside: ``data`` sent from a TURN relay to ``public_ip:port`` (the station's own
    listener on the video port looks whether it came). True: sent; None: no relay to send from."""
    server = udp_server((ice or {}).get("urls"))
    if not server or not public_ip:
        return None
    try:
        address = socket.gethostbyname(server[0]) if turn_factory is None else server[0]
    except OSError:
        return None
    make = turn_factory or Turn
    turn = make((address, server[1]), str(ice.get("username") or ""), str(ice.get("credential") or ""))
    try:
        try:
            turn.allocate()
            turn.permit(public_ip)
            for _ in range(max(1, copies)):
                turn.send(public_ip, port, data)
        except OSError:
            return None
        return True
    finally:
        turn.close()
