"""A free UDP port for tests that start a process which binds it a moment later (agent, relay).

Bind-close-reuse has an inherent gap; this narrows it: a port is never handed out twice in one run (the OS likes to
give the just-closed one back to the next caller). Audit E12.
"""

import socket
import threading

_handed_out: set[int] = set()
_lock = threading.Lock()


def free_udp_port(host: str = "127.0.0.1") -> int:
    for _ in range(50):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.bind((host, 0))
            port = probe.getsockname()[1]
        finally:
            probe.close()
        with _lock:
            if port not in _handed_out:
                _handed_out.add(port)
                return port
    raise RuntimeError("no fresh free UDP port")
