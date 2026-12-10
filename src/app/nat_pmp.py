"""NAT-PMP (RFC 6886) and PCP (RFC 6887): ask the router to forward a UDP port where UPnP is missing.

Apple's and many newer routers (and some firewalls) answer one of these on UDP 5351 of the gateway instead of UPnP.
Only the port of the camera's video is asked for, for a limited time (renewed by station_reach), and given back at
exit. Both are plain request/answer packets: the station sends, waits 250 ms, 500 ms, 1 s (RFC 6886 §3.1), and gives
up — a router that does not speak them stays silent.
"""

from __future__ import annotations

import ipaddress
import secrets
import socket
import struct
from typing import Callable

PORT = 5351
WAITS_S = (0.25, 0.5, 1.0)
UDP = 17

# Result codes said in plain words (RFC 6886 §3.5, RFC 6887 §7.4).
NATPMP_REFUSED = {2, 3, 4}  # not authorised, network failure, out of resources
PCP_UNSUPP_VERSION = 1
PCP_REFUSED = {2, 7, 8, 10, 11}  # not authorised, network failure, no resources, quota, cannot provide external


def udp_exchange(gateway: str, payload: bytes, port: int = PORT, waits=WAITS_S) -> bytes | None:
    """Send ``payload`` to the router and return its answer, or None when it never answered."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((gateway, port))
            for wait in waits:
                sock.send(payload)
                sock.settimeout(wait)
                try:
                    return sock.recv(1100)
                except OSError:
                    continue
    except OSError:
        return None
    return None


class NatPmp:
    """RFC 6886 client: the router's external address and a UDP port mapping."""

    def __init__(self, gateway: str, exchange: Callable[[str, bytes], bytes | None] | None = None):
        self.gateway = gateway
        self._exchange = exchange or udp_exchange

    def external_ip(self) -> str:
        answer = self._exchange(self.gateway, b"\x00\x00")
        if not answer or len(answer) < 12 or answer[0] != 0 or answer[1] != 128:
            return ""
        result = struct.unpack_from("!H", answer, 2)[0]
        return socket.inet_ntoa(answer[8:12]) if result == 0 else ""

    def map_udp(self, port: int, lifetime: int) -> dict:
        """{answered, ok, code, externalPort, lifetime}. Lifetime 0 with external port 0 removes the mapping."""
        external = int(port) if lifetime else 0
        answer = self._exchange(self.gateway, struct.pack("!BBHHHI", 0, 1, 0, int(port), external, int(lifetime)))
        if not answer or len(answer) < 16 or answer[0] != 0 or answer[1] != 129:
            return {"answered": False, "ok": False, "code": -1}
        result, _epoch, _internal, assigned, granted = struct.unpack_from("!HIHHI", answer, 2)
        return {
            "answered": True,
            "ok": result == 0,
            "code": int(result),
            "externalPort": int(assigned),
            "lifetime": int(granted),
        }

    def unmap(self, port: int) -> bool:
        return bool(self.map_udp(port, 0).get("ok"))


def _v4_mapped(address: str) -> bytes:
    try:
        return ipaddress.IPv6Address("::ffff:" + str(ipaddress.IPv4Address(address))).packed
    except ValueError:
        return ipaddress.IPv6Address("::ffff:0.0.0.0").packed


class Pcp:
    """RFC 6887 client, MAP opcode only (one UDP port of this PC). The same nonce renews or removes a mapping."""

    def __init__(
        self,
        gateway: str,
        client_ip: str,
        exchange: Callable[[str, bytes], bytes | None] | None = None,
        nonce: Callable[[int], bytes] | None = None,
    ):
        self.gateway = gateway
        self.client_ip = client_ip
        self._exchange = exchange or udp_exchange
        self._new_nonce = nonce or secrets.token_bytes
        self._nonces: dict[int, bytes] = {}

    def request(self, port: int, lifetime: int) -> bytes:
        nonce = self._nonces.setdefault(int(port), self._new_nonce(12))
        header = struct.pack("!BBHI", 2, 1, 0, int(lifetime)) + _v4_mapped(self.client_ip)
        body = nonce + struct.pack("!B3xHH", UDP, int(port), int(port) if lifetime else 0) + _v4_mapped("0.0.0.0")
        return header + body

    def map_udp(self, port: int, lifetime: int) -> dict:
        """{answered, ok, code, externalPort, externalIp, lifetime, version}."""
        answer = self._exchange(self.gateway, self.request(port, lifetime))
        if not answer or len(answer) < 4:
            return {"answered": False, "ok": False, "code": -1}
        if answer[0] != 2:
            # A NAT-PMP-only router answers a PCP request with its own «unsupported version» (RFC 6887 §9).
            return {"answered": True, "ok": False, "code": PCP_UNSUPP_VERSION, "version": answer[0]}
        if len(answer) < 24 or answer[1] != 0x81:
            return {"answered": True, "ok": False, "code": -1, "version": 2}
        result = answer[3]
        granted = struct.unpack_from("!I", answer, 4)[0]
        out = {"answered": True, "ok": result == 0, "code": int(result), "lifetime": int(granted), "version": 2}
        if result == 0 and len(answer) >= 60:
            assigned = struct.unpack_from("!H", answer, 42)[0]
            external = ipaddress.IPv6Address(answer[44:60])
            mapped = external.ipv4_mapped
            out.update(externalPort=int(assigned), externalIp=str(mapped) if mapped else str(external))
        return out

    def unmap(self, port: int) -> bool:
        return bool(self.map_udp(port, 0).get("ok"))
