"""The camera's test UDP packets on their way to this PC («Адреса станції», station_reach).

Whoever holds the camera's video port sees them: the pre-flight listener (connections_runtime) or the flight's relay
(rtp_relay, its own thread). Such a packet is noted and never treated as video. No Qt here: the relay imports it.
"""

from __future__ import annotations

import threading

PROBE_PREFIX = b"UHUDP"


class ProbeBook:
    """Nonces of test packets on their way; thread-safe (the relay reads in its own thread)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._expected: set[bytes] = set()
        self._arrived: set[bytes] = set()

    def expect(self, nonce: str):
        with self._lock:
            self._expected.add(nonce.encode())

    def note(self, data: bytes) -> bool:
        """True when ``data`` is a test packet (never video): it is noted if one was expected."""
        if not data.startswith(PROBE_PREFIX):
            return False
        nonce = bytes(data[len(PROBE_PREFIX) :]).strip()
        with self._lock:
            if nonce in self._expected:
                self._arrived.add(nonce)
        return True

    def arrived(self, nonce: str) -> bool:
        with self._lock:
            return nonce.encode() in self._arrived

    def forget(self, nonce: str):
        with self._lock:
            self._expected.discard(nonce.encode())
            self._arrived.discard(nonce.encode())


PROBES = ProbeBook()


def note_probe(data) -> bool:
    return PROBES.note(bytes(data[:64]))
