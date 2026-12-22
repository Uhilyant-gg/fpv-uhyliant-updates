"""A free UDP port for tests that start a process which binds it a moment later (agent, relay).

Bind-close-reuse has an inherent gap; this narrows it: a port is never handed out twice in one run (the OS likes to
give the just-closed one back to the next caller). Audit E12.
"""

import socket
import threading
import time
from pathlib import Path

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


def wait_listening(port: int, process, seconds: float = 10.0) -> None:
    """Until a just started process has the port (Linux). A request sent before that is lost, and the first start on a
    cold machine takes longer than any short sleep (CI 2026-12-22: 0.3 s was not enough once)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        assert process.poll() is None, f"it ended with {process.returncode} before it took port {port}"
        for table in ("/proc/net/udp", "/proc/net/udp6"):
            rows = Path(table).read_text().splitlines()[1:] if Path(table).exists() else []
            if any(int(row.split()[1].rsplit(":", 1)[1], 16) == port for row in rows):
                return
        time.sleep(0.005)
    raise AssertionError(f"nobody listens on UDP port {port} after {seconds:g} s")
