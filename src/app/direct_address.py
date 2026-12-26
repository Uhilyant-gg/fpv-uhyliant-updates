"""The tunnel address of a station or a camera on the direct path (plan «прямі тунелі», section 3).

Computed from the device's own WireGuard public key, so no server and no list is needed, it works on a field without
internet and is the same on every PC. THE ONE RULE, kept in step with tools/meet_worker/address.js by the shared
vectors tools/meet_worker/address_vectors.json (both tests read that file):

    digest  = sha256("uh-addr\\n" + key + "\\n" + str(c))     key: the base64 text of the public key, c: 0, 1, 2…
    bits    = the first 19 bits of the digest
    station = 10.64.0.0 + bits   (10.64.0.0/13)
    camera  = 10.72.0.0 + bits   (10.72.0.0/13)

Both halves make 10.64.0.0/12, the prefix of the tunnel's interface: outside the hub's 10.46 and 10.47 and outside
Starlink's 100.64/10. The first and the last address of that /12 (10.64.0.0, 10.79.255.255) are never given: a counter
that lands on one is skipped. ``n`` picks the n-th address that is left: 0 normally, the next one when two devices of
one group clash (the cloud gives the later one ``n + 1``).
"""

from __future__ import annotations

import hashlib
import ipaddress
import re

NETWORK = ipaddress.ip_network("10.64.0.0/12")
BASE = {"station": int(ipaddress.ip_address("10.64.0.0")), "camera": int(ipaddress.ip_address("10.72.0.0"))}
KEY = re.compile(r"^[A-Za-z0-9+/]{43}=$")
MAX_N = 64
_RESERVED = {int(NETWORK.network_address), int(NETWORK.broadcast_address)}


def _candidate(key: str, kind: str, counter: int) -> int:
    digest = hashlib.sha256(f"uh-addr\n{key}\n{counter}".encode("ascii")).digest()
    return BASE[kind] + (int.from_bytes(digest[:3], "big") >> 5)


def address(key: str, kind: str, n: int = 0) -> str:
    """The n-th tunnel address of this key; "" for a key that is not a WireGuard public key or a bad kind or n."""
    key = str(key or "").strip()
    if kind not in BASE or not KEY.fullmatch(key) or not isinstance(n, int) or not 0 <= n <= MAX_N:
        return ""
    counter = 0
    while True:
        value = _candidate(key, kind, counter)
        counter += 1
        if value in _RESERVED:
            continue
        if n == 0:
            return str(ipaddress.ip_address(value))
        n -= 1


def kind_of(value: str) -> str:
    """ "station", "camera" or "" for an address outside the direct network."""
    try:
        ip = ipaddress.ip_address(str(value or "").strip())
    except ValueError:
        return ""
    if ip.version != 4 or ip not in NETWORK or int(ip) in _RESERVED:
        return ""
    return "camera" if int(ip) >= BASE["camera"] else "station"


def n_of(key: str, kind: str, value: str):
    """Which address of this key ``value`` is (its n), None when it is none of them."""
    value = str(value or "").strip()
    return next((n for n in range(MAX_N + 1) if value and address(key, kind, n) == value), None)


def first_free(key: str, kind: str, taken) -> tuple[str, int]:
    """The first address of this key that nobody in ``taken`` has, and its n; ("", -1) when there is none."""
    used = {str(one) for one in taken}
    for n in range(MAX_N + 1):
        found = address(key, kind, n)
        if found and found not in used:
            return found, n
    return "", -1
