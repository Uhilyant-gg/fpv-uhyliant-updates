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
_device: dict[str, tuple[float, str]] = {}  # camera id -> (when its agent last answered, at which address)
_device_hosts: dict[str, set[str]] = {}  # camera id -> every address its agent answered at (LAN, WireGuard, IPv6)
# The station's own update or reboot of a camera (bench 2.1.32: «Камера зникла» twice while the station itself was
# updating it): camera id -> {"hosts", "started", "ended" (None while the operation runs), "gone"}.
_restarts: dict[str, dict] = {}
RESTART_MAX_S = 900.0  # an operation that never said it ended
RESTART_BACK_S = 240.0  # after it ended: this long for the camera to come back, then silence is a loss again
# An ordered restart is told calmly this long after the command («Камера перезавантажується»; 65 s measured on the bench
# 2.1.44); then the camera did not come back and the real alarm is said (the black box still waits RESTART_BACK_S).
RESTART_CALM_S = 120.0
GONE_S = 5.0  # silent this long = the camera went down (the agent answers 2×/s)
# The station's own restarts that just came back: camera id -> {"hosts", "started", "back"} (bench 2.1.36 row 16: the
# camera answered, the window above closed, and the black box read the boot after it — «unexpected», red summary).
_backs: dict[str, dict] = {}
BACK_KEPT_S = 180.0  # a restart that came back is still the station's own this long (its boot is read after it)
SHOWN_AFTER_BACK_S = 15.0  # «Камера перезавантажується» stays this long after the camera answers (the video follows)


_ZONE_TARGET = re.compile(r"/api/v1/zone\?(?:pt|x|y|vx|vy)=[-0-9]+(?:&(?:pt|x|y|vx|vy)=[-0-9]+)*")


def describe(command: str) -> str:
    """A command as the report shows it: one line, no secrets, ≤160 characters."""
    text = " ".join(str(command or "").split())
    if _ZONE_TARGET.search(text):
        # the capture's ROI place goes to the camera up to 5 times a second (camera_zone): one line, never 50 different
        text = _ZONE_TARGET.sub("/api/v1/zone?ціль", text)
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


def heard(host: str, agent: bool = False, state: dict | None = None, clock=time.monotonic, device: str = ""):
    """The camera answered (the agent's status, a login, a command); state: what the agent said about it; device:
    the camera's id (its agent answering at one address proves the whole camera is there, whatever other addresses
    — WireGuard, IPv6 — it has)."""
    host = str(host or "").strip()
    if not host:
        return
    now = clock()
    with _lock:
        _heard[host] = now
        if agent:
            _agent[host] = now
            if device:
                _device[str(device)] = (now, host)
                _device_hosts.setdefault(str(device), set()).add(host)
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


def device_agent_heard(device_id: str) -> float:
    """When the camera's agent last answered at any of its addresses (time.monotonic), 0.0 never."""
    with _lock:
        return _device.get(str(device_id or ""), (0.0, ""))[0]


def restart_begins(device: str, hosts=(), clock=time.monotonic):
    """The station starts an update, flash or reboot of this camera: its silence is expected until it is back."""
    with _lock:
        _restarts[str(device)] = {
            "hosts": {str(h).strip() for h in hosts if str(h or "").strip()},
            "started": clock(),
            "ended": None,
            "gone": False,
        }


def restart_ends(device: str, sent: bool = True, clock=time.monotonic):
    """The operation is over: the camera has RESTART_BACK_S to come back. sent=False: nothing reached the camera."""
    with _lock:
        if not sent:
            _restarts.pop(str(device), None)
        elif str(device) in _restarts:
            _restarts[str(device)]["ended"] = clock()


def _is_back(device: str, r: dict, now: float) -> bool:
    """Under _lock: this restarted camera went silent and, the operation over, answers again."""
    hosts = r["hosts"] | _device_hosts.get(device, set())
    heard_at = max((_heard.get(h, 0.0) for h in hosts), default=0.0)
    silent = now - max(heard_at, r["started"]) >= GONE_S
    if silent:
        r["gone"] = True
    return r["ended"] is not None and r["gone"] and not silent and heard_at > r["ended"]


def _within(r: dict, now: float, back_s: float) -> bool:
    """The operation still runs (RESTART_MAX_S at most), or it ended less than ``back_s`` ago."""
    return now - r["started"] < RESTART_MAX_S if r["ended"] is None else now - r["ended"] < back_s


def restart_pending(device: str, clock=time.monotonic) -> bool:
    """The station is restarting (updating) this camera and it is not back yet, within the time a restart takes: its
    silence is expected. False once it answers again, or when it should have been back long ago."""
    now = clock()
    with _lock:
        r = _restarts.get(str(device or ""))
        return r is not None and not _is_back(str(device), r, now) and _within(r, now, RESTART_CALM_S)


def restarting(clock=time.monotonic) -> tuple[set[str], set[str]]:
    """(the addresses of the cameras the station is restarting now, the addresses of those just back or given up).
    A camera is back when it went silent and, the operation over, answers again."""
    now = clock()
    expected: set[str] = set()
    over: set[str] = set()
    with _lock:
        for device, r in list(_restarts.items()):
            hosts = r["hosts"] | _device_hosts.get(device, set())
            back = _is_back(device, r, now)
            late = not _within(r, now, RESTART_BACK_S)
            if back or late:
                del _restarts[device]
                over |= hosts
                if back:
                    _backs[device] = {"hosts": set(hosts), "started": r["started"], "back": now}
            else:
                expected |= hosts
    return expected, over - expected


def back_after_restart(host: str) -> float:
    """When the camera at this address answered again after the station's last restart of it (clock()), 0.0 never. That
    restart is over: a later boot is not its doing (bench 2.1.47: a hang 16 s after it was told as «Очікувано»)."""
    host = str(host or "")
    with _lock:
        return max((b["back"] for b in _backs.values() if host in b["hosts"]), default=0.0)


def restarted_by_station(host: str, within: float = BACK_KEPT_S, clock=time.monotonic, boot: float = 0.0) -> bool:
    """The station itself restarted (updated, rebooted) the camera at this address and it came back within ``within``
    seconds, or it is restarting it now: a new boot of it is the station's own, never a failure. boot: when it began
    (clock()): one after the camera had answered again is another restart."""
    now = clock()
    host = str(host or "")
    with _lock:
        for device, r in _restarts.items():
            if host in (r["hosts"] | _device_hosts.get(device, set())):
                return True
        return any(host in b["hosts"] and now - b["back"] < within and boot <= b["back"] for b in _backs.values())


def station_restart(clock=time.monotonic, device: str = "") -> float | None:
    """Seconds since the station began restarting a camera (an update, «Перезавантажити камеру»), while it has not come
    back yet (RESTART_CALM_S at most) or came back less than SHOWN_AFTER_BACK_S ago; None when there is none. device:
    only this camera's (another one's restart never explains the flown camera's silence). The flight screen says «Камера
    перезавантажується» then, not a lost link with its causes (bench 2.1.36 row 16)."""
    now = clock()
    with _lock:
        started = [
            r["started"]
            for d, r in _restarts.items()
            if (not device or d == device) and _within(r, now, RESTART_CALM_S)
        ]
        started += [
            b["started"]
            for d, b in _backs.items()
            if (not device or d == device) and now - b["back"] < SHOWN_AFTER_BACK_S
        ]
    return now - min(started) if started else None


def agent_heard_all() -> dict[str, float]:
    with _lock:
        return dict(_agent)


AGENT_FRESH_S = 3.0  # the agent answers 2×/s: an answer this fresh means the camera is there, no knock needed
KNOCK_KEEP_S = 30.0  # a camera that answered a knock (agent elsewhere) is knocked again only this often
OTHER_RETRY_S = 15.0  # … at home, one that did not answer its last knock (the tunnel is up after the LAN): this soon
OTHER_KNOCK_S = 300.0  # another address of a camera whose agent answers (WireGuard / IPv6 beside the LAN)


def agent_alive(host: str, within: float = AGENT_FRESH_S, clock=time.monotonic) -> bool:
    """The camera's agent answered at this address just now: it is alive, nothing has to touch its SSH port (each
    TCP connection there is a whole «Exit before auth» on the single-core camera: ~90 a minute on the owner's camera,
    2026-12-08)."""
    at = agent_heard(host)
    return bool(at) and clock() - at <= within


def device_agent_alive(device_id: str, within: float = AGENT_FRESH_S, clock=time.monotonic) -> bool:
    """The camera's agent answered just now at any of its addresses: the camera is there."""
    with _lock:
        at, _host = _device.get(str(device_id or ""), (0.0, ""))
    return bool(at) and clock() - at <= within


def device_up_for(device_id: str, seconds: float, clock=time.monotonic) -> bool:
    """The camera's agent answers now and has run at least this long (its own uptime): the camera has not restarted,
    been reset or reflashed in that time (each of those restarts it)."""
    with _lock:
        at, host = _device.get(str(device_id or ""), (0.0, ""))
        up = (_state.get(host) or {}).get("uptimeS")
    if not at or clock() - at > AGENT_FRESH_S or not isinstance(up, (int, float)):
        return False
    return up >= seconds


class Knocks:
    """When to knock on a camera's SSH port (no login): never while its agent answers at that address; at once when
    the agent just went silent there (the camera may be gone); otherwise a camera that answered the last knock is
    knocked again only every KNOCK_KEEP_S (one that did not answer: every time, it is not in the camera's log).
    Another address of a camera whose agent answers elsewhere (its WireGuard or IPv6 address while the agent talks
    over the LAN): only every OTHER_KNOCK_S once it answered (owner's camera, 2026-12-09: these were the ~2 «Exit before auth» a
    minute left with the agent answering)."""

    def __init__(self, keep_s: float = KNOCK_KEEP_S, clock=time.monotonic, other_s: float = None):
        self._keep_s, self._clock = keep_s, clock
        self._other_s = OTHER_KNOCK_S if other_s is None else other_s
        self._ok: dict[str, float] = {}  # host -> when it last answered a knock
        self._at: dict[str, float] = {}  # host -> when it was last knocked
        self.sent = 0  # knocks that went out (tests, measurements)

    def needed(self, host: str, device_id: str = "", flying: bool = False) -> bool:
        if agent_alive(host):
            return False
        if agent_alive(host, within=self._keep_s):
            return True  # the agent went quiet just now: is the camera still there?
        if device_id and device_agent_alive(device_id):
            # At home only an address that answered rests that long: after a camera restart the tunnel is up some
            # seconds after the LAN, and one failed knock kept its icon grey for 5 minutes (bench 2.1.45, bug 9). One
            # that did not answer leaves nothing in the camera's log. In flight nobody is bothered: every 5 minutes.
            wait = self._other_s if flying or host in self._ok else min(OTHER_RETRY_S, self._other_s)
            return self._clock() - self._at.get(host, -1e18) >= wait
        return self._clock() - self._ok.get(host, -1e18) >= self._keep_s

    def done(self, host: str, answered: bool):
        self.sent += 1
        self._at[host] = self._clock()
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
        _device.clear()
        _device_hosts.clear()
        _restarts.clear()
        _backs.clear()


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
