"""«Зв’язок» → «Перевірити інтернет»: a quick ping of well-known public DNS servers (owner, 2026-12-02).

Each server is asked three times by opening a TCP connection to its DNS port (53): this works without
administrator rights and where ICMP ping is blocked. The best of the three is the answer; a server
that never answers within 2 s is said so. Nothing is guessed: no answer is "не відповідає".
"""

from __future__ import annotations

import socket
import threading
import time

from PySide6.QtCore import Property, QObject, Signal, Slot
from simulation import NOT_SIMULATED, Simulated

SERVERS = (
    ("Cloudflare", "1.1.1.1"),
    ("Google", "8.8.8.8"),
    ("Quad9", "9.9.9.9"),
)
TRIES = 3
TIMEOUT_S = 2.0


def tcp_ping(host: str, port: int = 53, timeout: float = TIMEOUT_S) -> float | None:
    """Milliseconds to open a TCP connection, or None when it does not open."""
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return (time.perf_counter() - start) * 1000
    except OSError:
        return None


def measure(servers=SERVERS, ping=tcp_ping, tries: int = TRIES) -> list[dict]:
    """[{name, host, ms (best, or None), answered (of tries)}] for each server."""
    out = []
    for name, host in servers:
        times = [t for t in (ping(host) for _ in range(tries)) if t is not None]
        out.append(
            {
                "name": name,
                "host": host,
                "ms": round(min(times)) if times else None,
                "answered": len(times),
                "tries": tries,
            }
        )
    return out


def summary(results: list[dict]) -> str:
    """One line in plain words."""
    if not results:
        return ""
    answered = [r for r in results if r["ms"] is not None]
    if not answered:
        return "Інтернету немає: жоден сервер не відповів. Перевірте роутер або провайдера."
    best = min(r["ms"] for r in answered)
    if len(answered) < len(results):
        return f"Інтернет є, але не всі сервери відповідають · найкраще {best} мс"
    if best > 150:
        return f"Інтернет є, але повільний · найкраще {best} мс"
    return f"Інтернет працює · найкраще {best} мс"


class DnsPingRuntime(Simulated, QObject):
    changed = Signal()
    _done = Signal(list)

    def __init__(self, measure_fn=measure):
        super().__init__()
        self._measure = measure_fn
        self._running = False
        self._results: list[dict] = []
        self._at = ""
        self._done.connect(self._finish)

    @Property(bool, notify=changed)
    def running(self):
        if (v := self.simulated('running')) is not NOT_SIMULATED:
            return v
        return self._running

    @Property("QVariantList", notify=changed)
    def results(self):
        if (v := self.simulated('results')) is not NOT_SIMULATED:
            return v
        return self._results

    @Property(str, notify=changed)
    def summary(self):
        if (v := self.simulated('summary')) is not NOT_SIMULATED:
            return v
        return summary(self._results)

    @Property(str, notify=changed)
    def checkedAt(self):
        if (v := self.simulated('checkedAt')) is not NOT_SIMULATED:
            return v
        return self._at

    @Slot()
    def run(self):
        if self._running or self.simulating:  # the simulation reaches no server: its answer is shown
            return
        self._running = True
        self.changed.emit()
        threading.Thread(target=lambda: self._done.emit(self._measure()), name="dns-ping", daemon=True).start()

    def _finish(self, results):
        self._results = list(results)
        self._at = time.strftime("%H:%M:%S")
        self._running = False
        self.changed.emit()
