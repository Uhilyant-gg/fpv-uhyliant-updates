"""A relay for flights when the PC and the drone are both behind a shared (CGNAT) address (owner 2026-12-11, «А»).

Live test 2026-12-11: drone on Starlink, PC on a phone's mobile internet: both behind carrier NAT, no IPv6 on the
phone → no direct path, the camera never met the hub. Now the station (the group's WireGuard hub) takes a relay
address on Cloudflare's TURN service and bridges it to its own WireGuard:

    camera's WireGuard ──UDP──► R (Cloudflare relay) ──TURN──► this bridge (127.0.0.1:<port>) ──► hub's WireGuard

- the camera needs no TURN client: R is an ordinary public address. Its WireGuard just sends there (outbound UDP works
  from behind any NAT, symmetric too); it reads R from the hub's record in the rendezvous uh-meet («relay»);
- the hub's WireGuard has the camera's endpoint = this bridge's 127.0.0.1 port; WireGuard's own roaming keeps it there,
  everything inside the tunnel (video, telemetry, controls) is unchanged and stays encrypted end to end;
- only the camera's own public IPv4 (its uh-meet record) is permitted on R: Cloudflare drops anything else;
- TURN credentials come from the rendezvous (POST /v1/turn/<hub id>, only the record's owner), live RELAY_TTL_S and
  are never written down.

The bridge runs in its own thread (select on two sockets: no packet waits for the screen). RFC 5766 over UDP:
Allocate (done blocking by hub_probe.Turn), then CreatePermission, ChannelBind and Refresh are sent from the loop and
their answers read there (a stale nonce = sent again with the new one); data go as ChannelData (4-byte header) once the
channel is bound, before that as Send / Data indications.
"""

from __future__ import annotations

import secrets
import select
import socket
import struct
import threading
import time

import hub_probe as hp

RELAY_TTL_S = 12 * 3600  # credentials of a relay: one R for a whole flying day (a new R = the camera follows in s)
LIFETIME_S = 600  # the allocation's lifetime, refreshed every REFRESH_S
REFRESH_S = 240  # allocation, permission (5 min) and channel (10 min) refreshed this often
CHANNEL = 0x4000
CHANNEL_BIND = 0x0009
A_CHANNEL = 0x000C
DEAD_S = 30  # no answer from the TURN server for this long (refresh unanswered): the relay is gone


class Relay:
    """One camera through one TURN allocation. ``start`` blocks (Allocate); the rest runs in a thread."""

    def __init__(
        self,
        server: tuple[str, int],
        username: str,
        password: str,
        camera_ip: str,
        camera_port: int = 0,
        hub_port: int = 51847,
        turn=None,
        clock=time.monotonic,
    ):
        self.camera_ip = camera_ip
        self.camera_port = int(camera_port or 0)
        self.hub_port = hub_port
        self._turn = turn or hp.Turn(server, username, password)
        self._clock = clock
        self._local = None
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.relay = ("", 0)
        self.local_port = 0
        self.peer: tuple[str, int] | None = None  # the camera's address as the relay sees it (its NAT's mapping)
        self.bound = False
        self.rtt_ms = -1  # this PC ↔ the TURN server, measured at each request
        self.rx = self.tx = 0
        self.last_rx = -1e18
        self._pending: dict[bytes, tuple[int, bytes, float]] = {}
        self._answered = clock()
        self._refreshed = clock()
        self.dead = ""
        self.started = clock()

    # --- start / stop --------------------------------------------------------------------------------------------
    def start(self) -> tuple[str, int]:
        """Allocate on the TURN server and start the bridge; the relay address R. Raises OSError when refused."""
        began = self._clock()
        self.relay = self._turn.allocate()
        self.rtt_ms = int((self._clock() - began) * 1000 / 2)  # 401 + allocate: two round trips
        if not self.relay[0]:
            raise hp.TurnError("no relay address")
        self._turn.permit(self.camera_ip)
        self._local = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._local.bind(("127.0.0.1", 0))
        self._local.setblocking(False)
        self.local_port = self._local.getsockname()[1]
        self._turn.sock.setblocking(False)
        self._answered = self._refreshed = self._clock()
        self._thread = threading.Thread(target=self._run, name="turn-relay", daemon=True)
        self._thread.start()
        return self.relay

    def stop(self):
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(2.0)
        try:
            self._turn.sock.setblocking(True)
            self._turn.sock.settimeout(1.0)
            self._turn.close()  # Refresh lifetime 0: the relay address is given back at once
        except OSError:
            pass
        if self._local is not None:
            try:
                self._local.close()
            except OSError:
                pass

    @property
    def endpoint(self) -> str:
        """The hub's endpoint for the camera: this bridge."""
        return f"127.0.0.1:{self.local_port}" if self.local_port else ""

    @property
    def address(self) -> str:
        return f"{self.relay[0]}:{self.relay[1]}" if self.relay[0] else ""

    def alive(self) -> bool:
        return not self.dead and (self._thread is None or self._thread.is_alive())

    def carrying(self, within_s: float = 10.0) -> bool:
        """The camera's packets came through the relay just now."""
        return self._clock() - self.last_rx < within_s

    # --- requests from the loop (answers read there) ---------------------------------------------------------------
    def _request(self, kind: int, attrs: bytes):
        txid = secrets.token_bytes(12)
        t = self._turn
        packet = hp.message(kind, attrs + t._auth(), txid, t._key())
        self._pending[txid] = (kind, attrs, self._clock())
        try:
            t.sock.sendto(packet, t.server)
        except OSError:
            pass

    def _bind(self):
        ip, port = self.peer
        attrs = hp._attr(A_CHANNEL, struct.pack(">HH", CHANNEL, 0)) + hp._attr(hp.A_PEER, hp.xor_address(ip, port))
        self._request(CHANNEL_BIND, attrs)

    def _refresh(self):
        self._refreshed = self._clock()
        self._request(hp.REFRESH, hp._attr(hp.A_LIFETIME, struct.pack(">I", LIFETIME_S)))
        self._request(hp.PERMISSION, hp._attr(hp.A_PEER, hp.xor_address(self.camera_ip, 0)))
        if self.peer is not None:
            self._bind()

    def _answer(self, kind: int, txid: bytes, attrs: dict):
        sent = self._pending.pop(txid, None)
        if sent is None:
            return
        what, body, at = sent
        self._answered = self._clock()
        self.rtt_ms = int((self._answered - at) * 1000)
        if kind == what | 0x0100:
            if what == CHANNEL_BIND:
                self.bound = True
            return
        code = hp.error_code(attrs)
        if code == 438 and hp.A_NONCE in attrs:  # a stale nonce: once more with the new one
            self._turn.nonce = attrs[hp.A_NONCE]
            self._turn.realm = attrs.get(hp.A_REALM, self._turn.realm)
            self._request(what, body)
            return
        if what == hp.REFRESH:  # the allocation is gone (credentials expired, server restarted)
            self.dead = f"refresh {code}"
        elif what == CHANNEL_BIND:
            self.bound = False

    # --- the loop ------------------------------------------------------------------------------------------------
    def _from_relay(self, packet: bytes):
        if len(packet) >= 4 and 0x40 <= packet[0] <= 0x7F:  # ChannelData
            channel, size = struct.unpack_from(">HH", packet)
            if channel == CHANNEL and self.peer is not None:
                self._to_hub(packet[4 : 4 + size])
            return
        got = hp.parse(packet)
        if not got:
            return
        kind, txid, attrs = got
        if kind == hp.DATA_IND and hp.A_DATA in attrs:
            ip, port = hp.read_xor_address(attrs.get(hp.A_PEER, b""))
            if ip != self.camera_ip:
                return
            if self.peer != (ip, port):  # first packet, or the camera's NAT gave it a new port: bind to it
                self.peer, self.bound = (ip, port), False
                self._bind()
            self._to_hub(attrs[hp.A_DATA])
            return
        self._answer(kind, txid, attrs)

    def _to_hub(self, data: bytes):
        if not data:
            return
        self.rx += 1
        self.last_rx = self._clock()
        try:
            self._local.sendto(data, ("127.0.0.1", self.hub_port))
        except OSError:
            pass

    def _from_hub(self, data: bytes):
        t = self._turn
        if self.peer is None:
            if not self.camera_port:
                return
            ip, port = self.camera_ip, self.camera_port  # the camera's own port from its record (before it spoke)
        else:
            ip, port = self.peer
        if self.bound and self.peer is not None:
            packet = struct.pack(">HH", CHANNEL, len(data)) + data
        else:
            attrs = hp._attr(hp.A_PEER, hp.xor_address(ip, port)) + hp._attr(hp.A_DATA, data)
            packet = hp.message(hp.SEND, attrs, secrets.token_bytes(12))
        try:
            t.sock.sendto(packet, t.server)
            self.tx += 1
        except OSError:
            pass

    def _run(self):
        turn_sock, local = self._turn.sock, self._local
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select([turn_sock, local], [], [], 0.5)
            except (OSError, ValueError):
                break
            for sock in ready:
                for _ in range(64):  # drain, but let the other socket have its turn
                    try:
                        packet, source = sock.recvfrom(2048)
                    except (BlockingIOError, InterruptedError):
                        break
                    except OSError:  # Windows: an ICMP «port unreachable» from an earlier send
                        continue
                    if sock is local:
                        if source[0] == "127.0.0.1" and source[1] == self.hub_port:
                            self._from_hub(packet)
                    elif source == self._turn.server:
                        self._from_relay(packet)
            now = self._clock()
            if now - self._refreshed >= REFRESH_S:
                self._refresh()
            for txid, (_, _, at) in list(self._pending.items()):
                if now - at > 10:
                    self._pending.pop(txid, None)
            if now - self._answered > REFRESH_S + DEAD_S:
                self.dead = "no answer"
            if self.dead:
                break


def start(ice: dict, camera_ip: str, camera_port: int = 0, hub_port: int = 51847, turn_factory=None) -> Relay | None:
    """A started relay for ``camera_ip`` from rendezvous credentials ``ice``; None when it cannot be had."""
    server = hp.udp_server((ice or {}).get("urls"))
    if not server or not camera_ip or ":" in camera_ip:
        return None  # Cloudflare's relay addresses are IPv4: an IPv4 camera address is needed for its permission
    try:
        address = socket.gethostbyname(server[0]) if turn_factory is None else server[0]
    except OSError:
        return None
    turn = (turn_factory or hp.Turn)(
        (address, server[1]), str(ice.get("username") or ""), str(ice.get("credential") or "")
    )
    relay = Relay((address, server[1]), "", "", camera_ip, camera_port, hub_port, turn=turn)
    try:
        relay.start()
    except OSError:
        relay.stop()
        return None
    return relay
