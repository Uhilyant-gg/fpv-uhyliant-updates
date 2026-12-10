"""The rendezvous «uh-meet»: where the group's WireGuard hub (this PC) and our cameras are now.

Owner's decision (2026-12-07, «2 зараз, 1 потім»): when the hub PC changes network (home Wi-Fi → Starlink) the
camera knew only the old addresses and went offline. Now both sides publish where they are on a small Cloudflare
Worker of the owner's (tools/meet_worker/worker.js) and find each other there; no relay yet (option 1, later), so
behind two strict NATs (Starlink/SIM on the PC's side too) the direct link may still fail, and «Зв’язок» says so.

- the hub publishes ``id = sha256(its public key)[:32]`` → ``{v: 1, port: 51847, v6: [...], lan: [...]}``; the
  worker records the public address itself. Sent when it changed (this PC's network is looked at every 2 s), else
  every hour; the worker writes an unchanged record only once a day (Durable Object since 2026-12-08: a new record
  is seen at once; the older KV worker showed it elsewhere only after ~60 s and works the same, only slower);
- each camera (uhwg in our firmware) publishes its own record the same way (its own port 51848);
- while a camera does not answer, the hub reads the camera's record and points the camera's peer at it, so the hub
  sends toward the camera while the camera sends toward the hub: both NATs open at once.

The write token is random, kept in Windows Credential Manager, never logged. Nothing in a record is secret: WireGuard
itself proves who is at the other end. The worker's address is not in the source (it names the owner's account):
the release writes it into agent/meet.url from the repository variable MEET_URL; FPV_MEET_URL overrides it.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

URL_FILE = Path(__file__).resolve().parent / "agent" / "meet.url"
URL = re.compile(r"https?://[A-Za-z0-9][A-Za-z0-9.-]*(:\d{1,5})?")
ID = re.compile(r"[0-9a-f]{32}")
REFRESH_S = 3600  # an unchanged record sent again (the worker writes it only when it changed: no cost)
EVERY_S = 60  # the hub looks at its own addresses this often (a request to the worker's /v1/ip: no KV write)
CAMERA_EVERY_S = 30  # a camera that does not answer: its record read this often
# After this PC changed network (owner, 2026-12-08: video back in under 10 s): for FAST_S the hub looks at its own
# place and at its silent cameras' records every FAST_EVERY_S (reads and /v1/ip only: a KV write only on a change).
FAST_S = 60
FAST_EVERY_S = 2
TOKEN_KEY = "station/meet-hub-token"
CAMERA_PORT = 51848  # the camera's fixed WireGuard port (uhwg listen=)
TIMEOUT_S = 8


def base_url(env=None, path: Path = URL_FILE) -> str:
    """The worker's address, or "" (the rendezvous is off: this build has none)."""
    env = os.environ if env is None else env
    value = (env.get("FPV_MEET_URL") or "").strip()
    if not value:
        try:
            value = path.read_text(encoding="ascii").strip()
        except (OSError, UnicodeDecodeError):
            value = ""
    value = value.rstrip("/")
    return value if URL.fullmatch(value) else ""


def id_for(public_key: str) -> str:
    """The id of a WireGuard public key in the rendezvous (uhwg: `wg pubkey | tr -d '\\n' | sha256sum | cut -c1-32`)."""
    return hashlib.sha256(str(public_key).strip().encode("ascii")).hexdigest()[:32]


def _address(value, family=None) -> str:
    try:
        address = ipaddress.ip_address(str(value).strip().strip("[]"))
    except ValueError:
        return ""
    if family and address.version != family:
        return ""
    return str(address)


def _endpoint(address: str, port: int) -> str:
    return f"[{address}]:{port}" if ":" in address else f"{address}:{port}"


def hub_record(port: int, v6=(), lan=()) -> dict:
    """What the hub publishes (the public IPv4 is added by the worker from the connection)."""
    rec: dict = {"v": 1, "port": int(port)}
    six = [a for a in (_address(x, 6) for x in v6 or ()) if a][:4]
    four = [a for a in (_address(x, 4) for x in lan or ()) if a][:4]
    if six:
        rec["v6"] = six
    if four:
        rec["lan"] = four
    return rec


def camera_endpoints(answer: dict | None, ipv6_here: bool = False) -> list[str]:
    """Where a camera's record says it is: its public address and port first, then its IPv6 (only when this PC has
    IPv6). Anything that is not a plain address is dropped."""
    if not isinstance(answer, dict) or not isinstance(answer.get("rec"), dict):
        return []
    rec = answer["rec"]
    port = rec.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
        return []
    out = []
    seen = _address(answer.get("ip"))
    if seen and (":" not in seen or ipv6_here):
        out.append(_endpoint(seen, port))
    if ipv6_here:
        for value in rec.get("v6") or []:
            address = _address(value, 6)
            if address and _endpoint(address, port) not in out:
                out.append(_endpoint(address, port))
    return out[:4]


class Client:
    """The worker's three calls (blocking; run them off the GUI thread)."""

    def __init__(self, base: str, opener=None):
        self.base = base
        self._open = opener or urllib.request.urlopen

    def _call(self, method, path, body=None, token=""):
        from version import VERSION

        headers = {"User-Agent": "FPV-Uhyliant/" + VERSION, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode()
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = "Bearer " + token
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self._open(request, timeout=TIMEOUT_S) as response:
                return response.status, json.loads(response.read(8192) or b"{}")
        except urllib.error.HTTPError as error:
            return error.code, {}
        except (OSError, ValueError):
            return 0, {}

    def my_ip(self) -> str:
        status, body = self._call("GET", "/v1/ip")
        return _address(body.get("ip")) if status == 200 and isinstance(body, dict) else ""

    def get(self, record_id: str) -> tuple[int, dict | None]:
        """(status, {rec, ip, at} or None): 200 found, 404 never published, 0 the worker not reached."""
        if not ID.fullmatch(record_id):
            return 404, None
        status, body = self._call("GET", f"/v1/where/{record_id}")
        import flight_recorder

        flight_recorder.event("meet", "uh-meet: запис камери прочитано" if status == 200 else "uh-meet", status=status)
        return status, (body if status == 200 and isinstance(body, dict) else None)

    def turn(self, record_id: str, token: str) -> tuple[int, dict | None]:
        """(status, {urls, username, credential}): short-lived TURN credentials for the outside check of the hub's
        port (hub_probe); 501 = the worker has no TURN key, 0 = not reached."""
        if not ID.fullmatch(record_id):
            return 404, None
        status, body = self._call("POST", f"/v1/turn/{record_id}", {}, token)
        ice = body.get("iceServers") if status == 200 and isinstance(body, dict) else None
        return status, (ice if isinstance(ice, dict) else None)

    def put(self, record_id: str, token: str, record: dict) -> int:
        if not ID.fullmatch(record_id):
            return 404
        status, _ = self._call("PUT", f"/v1/where/{record_id}", record, token)
        return status


class HubToken:
    """The hub's write token: random, made once, kept in Windows Credential Manager (memory only without it)."""

    def __init__(self, vault=None):
        self._vault = vault
        self._value = ""
        self._lock = threading.Lock()

    def get(self) -> str:
        with self._lock:
            if self._value:
                return self._value
            stored = None
            if self._vault is not None:
                try:
                    stored = self._vault.get(TOKEN_KEY)
                except Exception:  # noqa: BLE001 - no vault: a token for this run only
                    stored = None
            if stored:
                self._value = bytes(stored).decode("ascii", "ignore")
            else:
                self._value = secrets.token_hex(24)
                if self._vault is not None:
                    try:
                        self._vault.put(TOKEN_KEY, self._value.encode("ascii"))
                    except Exception:  # noqa: BLE001
                        pass
            return self._value


class HubPublisher:
    """Publishes the hub's place: on a change of its addresses, else every 6 h. ``tick`` blocks (a thread)."""

    def __init__(self, client: Client, token: HubToken, gather, clock=time.monotonic):
        self._client, self._token, self._gather, self._clock = client, token, gather, clock
        self._sent: tuple | None = None
        self._at = -1e18
        self.state = ""  # "", "ok", "taken", "unreachable"
        self.public_ip = ""

    def tick(self, hub_key: str, port: int) -> bool:
        """True when the hub's place changed (or was published for the first time)."""
        if not hub_key:
            return False
        lan, v6 = self._gather()
        record = hub_record(port, [v6] if v6 else [], [lan] if lan else [])
        seen = self._client.my_ip()
        if not seen and not v6:
            self.state = "unreachable"
            return False
        self.public_ip = seen
        now = self._clock()
        key = (json.dumps(record, sort_keys=True), seen)
        if key == self._sent and now - self._at < REFRESH_S:
            return False
        status = self._client.put(id_for(hub_key), self._token.get(), record)
        if status == 200:
            changed = key != self._sent
            self._sent, self._at, self.state = key, now, "ok"
            return changed
        self.state = "taken" if status in (401, 403) else "unreachable"
        return False


class CameraFinder:
    """For each camera that does not answer: its record, and which of its addresses the hub should try next."""

    def __init__(self, client: Client, clock=time.monotonic):
        self._client, self._clock = client, clock
        self._asked: dict[str, float] = {}
        self._turn: dict[str, int] = {}
        self.notes: dict[str, str] = {}  # camera id -> "found" / "unknown" (never published) / "unreachable"

    def forget(self, camera_id):
        self._asked.pop(camera_id, None)
        self._turn.pop(camera_id, None)
        self.notes.pop(camera_id, None)

    def next_endpoint(self, camera_id: str, camera_key: str, ipv6_here: bool, every: float = CAMERA_EVERY_S):
        """An address to point the camera's peer at now, "" for none, or None when it is not time to ask yet."""
        now = self._clock()
        if now - self._asked.get(camera_id, -1e18) < every - 0.01:
            return None
        self._asked[camera_id] = now
        status, answer = self._client.get(id_for(camera_key))
        if status == 404:
            self.notes[camera_id] = "unknown"
            return ""
        points = camera_endpoints(answer, ipv6_here)
        if not points:
            self.notes[camera_id] = "unreachable" if status == 0 else "unknown"
            return ""
        self.notes[camera_id] = "found"
        turn = self._turn.get(camera_id, -1) + 1
        self._turn[camera_id] = turn
        return points[turn % len(points)]
