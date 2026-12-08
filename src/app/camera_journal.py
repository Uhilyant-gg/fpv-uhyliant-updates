"""«Чорна скринька» камери (owner, 2026-12-07, «А + Б»): the owner's SSC30KQ hung three times on 2026-12-07 (no ping
until the power was pulled), the cause not proven, the camera's own log (RAM only) gone at power-off.

- Every action the station does on a camera goes into a small ring per camera (RING actions): an SSH login, each
  command (UART probes with port and speed, stty, the agent's start, «Підготовка» steps, reboot), files written,
  live video settings through the agent. A repeated action keeps one line (its last time, result and how many
  times), so the 5-second polls never push a rare action out. No secrets: a command that carries a password or a
  key is noted by its first word only, file contents never.
- camera_blackbox.CameraBlackBox: a camera whose agent answered (2×/s) goes silent for SILENT_S → the station knocks on its SSH port
  (no login); no answer either → «Камера зникла» in «Польотні логи» → «Звіти»: the last REPORT_LAST actions with the
  seconds from each to the loss, the camera's last known state (temperature, load, uptime, bitrate, control). When it
  answers again the same report gets «повернулась через N с», its uptime (restarted or not) and the camera's own
  log: /tmp/uh-lastboot.log of our firmware after a restart (what happened before it: reset reason, kernel crash,
  last log lines, fpv-uhyliant-firmware S03uhlastboot), else the camera's log since the gap (logread).
"""

from __future__ import annotations

import re
import socket
import threading
import time
from collections import OrderedDict

from diagnostics_bundle import _sanitize_string

RING = 50  # actions kept per camera
REPORT_LAST = 20  # actions in a report
SILENT_S = 10.0  # the agent answers 2×/s: this long without any answer = knock on the camera
PROBE_EVERY_S = 5.0  # while it is gone: how often the station knocks
PROBE_TIMEOUT_S = 2.0
GIVE_UP_S = 3600.0  # still gone after an hour: the report says so and the station stops knocking
LASTBOOT = "/tmp/uh-lastboot.log"  # our firmware: what happened before this boot (S03uhlastboot)
LOG_BYTES = 16000  # the camera's log taken into a report, at most

_SECRET = re.compile(
    r"(?i)chpasswd|passwd|password|passphrase|private|secret|token|psk|uh_keys|authorized_keys|preshared|"
    r"BEGIN [A-Z ]*KEY|wg set|ssh-(rsa|ed25519)|ecdsa-sha2"
)

_lock = threading.Lock()
_rings: dict[str, OrderedDict] = {}
_heard: dict[str, float] = {}  # host -> when anything last answered (monotonic)
_agent: dict[str, float] = {}  # host -> when the agent last answered
_state: dict[str, dict] = {}  # host -> the camera's last known state (from the agent)


def describe(command: str) -> str:
    """A command as the report shows it: one line, no secrets, ≤160 characters."""
    text = " ".join(str(command or "").split())
    if _SECRET.search(text):
        return (text.split(" ", 1)[0] or "команда") + " … (містить пароль або ключ — приховано)"
    text = _sanitize_string(text)
    return text if len(text) <= 160 else text[:157] + "…"


def note(host: str, action: str, result: str = "", answered: bool = False, wall=time.time, clock=time.monotonic):
    """One action of the station on this camera. answered=True: the camera answered it (it is alive)."""
    host = str(host or "").strip()
    if not host:
        return
    now = clock()
    with _lock:
        ring = _rings.setdefault(host, OrderedDict())
        entry = ring.pop(action, None) or {"action": action, "count": 0}
        entry.update(result=str(result or "")[:120], at=now, wall=wall(), count=entry["count"] + 1)
        ring[action] = entry
        while len(ring) > RING:
            ring.popitem(last=False)
        if len(_rings) > 64:  # a station sees few cameras; never grows without end
            _rings.pop(next(iter(_rings)))
        if answered:
            _heard[host] = now
    import flight_recorder

    flight_recorder.event("camera-action", describe(action), host=host, result=str(result or "")[:120])


def heard(host: str, agent: bool = False, state: dict | None = None, clock=time.monotonic):
    """The camera answered (the agent's status, a login, a command); state: what the agent said about it."""
    host = str(host or "").strip()
    if not host:
        return
    now = clock()
    with _lock:
        _heard[host] = now
        if agent:
            _agent[host] = now
        if state:
            _state[host] = dict(state, at=now)


def recent(host: str, n: int = REPORT_LAST) -> list[dict]:
    with _lock:
        return [dict(e) for e in list(_rings.get(host, {}).values())[-n:]]


def last_heard(host: str) -> float:
    with _lock:
        return _heard.get(host, 0.0)


def agent_heard(host: str) -> float:
    with _lock:
        return _agent.get(host, 0.0)


def agent_heard_all() -> dict[str, float]:
    with _lock:
        return dict(_agent)


AGENT_FRESH_S = 3.0  # the agent answers 2×/s: an answer this fresh means the camera is there, no knock needed
KNOCK_KEEP_S = 30.0  # a camera that answered a knock (agent elsewhere) is knocked again only this often


def agent_alive(host: str, within: float = AGENT_FRESH_S, clock=time.monotonic) -> bool:
    """The camera's agent answered at this address just now: it is alive, nothing has to touch its SSH port (each
    TCP connection there is a whole «Exit before auth» on the single-core camera: ~90 a minute on the owner's camera,
    2026-12-08)."""
    at = agent_heard(host)
    return bool(at) and clock() - at <= within


class Knocks:
    """When to knock on a camera's SSH port (no login): never while its agent answers at that address; at once when
    the agent just went silent there (the camera may be gone); otherwise a camera that answered the last knock is
    knocked again only every KNOCK_KEEP_S (one that did not answer: every time, it is not in the camera's log)."""

    def __init__(self, keep_s: float = KNOCK_KEEP_S, clock=time.monotonic):
        self._keep_s, self._clock = keep_s, clock
        self._ok: dict[str, float] = {}  # host -> when it last answered a knock
        self.sent = 0  # knocks that went out (tests, measurements)

    def needed(self, host: str) -> bool:
        if agent_alive(host):
            return False
        if agent_alive(host, within=self._keep_s):
            return True  # the agent went quiet just now: is the camera still there?
        return self._clock() - self._ok.get(host, -1e18) >= self._keep_s

    def done(self, host: str, answered: bool):
        self.sent += 1
        if answered:
            self._ok[host] = self._clock()
        else:
            self._ok.pop(host, None)


def last_state(host: str) -> dict:
    with _lock:
        return dict(_state.get(host) or {})


def clear():
    """Tests only."""
    with _lock:
        _rings.clear()
        _heard.clear()
        _agent.clear()
        _state.clear()


def knock(host: str, port: int = 22, timeout: float = PROBE_TIMEOUT_S) -> bool:
    """Does anything answer at the camera's SSH port? A TCP connect only, no login (costs the camera nothing)."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def parse_lastboot(text: str) -> dict:
    """/tmp/uh-lastboot.log: «key=value» lines, «---», then the log text."""
    head, sep, body = str(text or "").partition("\n---\n")
    if not sep:
        return {"text": str(text or "").strip()}
    info = {}
    for line in head.splitlines():
        key, eq, value = line.partition("=")
        if eq:
            info[key.strip()] = value.strip()
    info["text"] = body.strip()
    return info
