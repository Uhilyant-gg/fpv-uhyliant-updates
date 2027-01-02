"""The rendezvous «uh-meet»: where the group's WireGuard hub (this PC) and our cameras are now.

Owner's decision (2026-12-07, «2 зараз, 1 потім»): when the hub PC changes network (home Wi-Fi → Starlink) the
camera knew only the old addresses and went offline. Now both sides publish where they are on a small Cloudflare
Worker of the owner's (tools/meet_worker/worker.js) and find each other there. Behind two strict NATs (Starlink/SIM
on the PC's side too) the direct link fails: then the hub reaches the camera through a Cloudflare TURN relay
(turn_relay.py, owner 2026-12-11), its address in the hub's record («relay»).

- the hub publishes ``id = sha256(its public key)[:32]`` → ``{v: 1, port: 51847, v6: [...], lan: [...]}``; the
  worker records the public address itself. Sent when it changed (this PC's network is looked at every second), else
  every hour; the worker writes an unchanged record only once a day (Durable Object since 2026-12-08: a new record
  is seen at once; the older KV worker showed it elsewhere only after ~60 s and works the same, only slower);
- each camera (uhwg in our firmware) publishes its own record the same way (its own port 51848);
- while a camera does not answer, the hub reads the camera's record and points the camera's peer at it, so the hub
  sends toward the camera while the camera sends toward the hub: both NATs open at once.

The write token is random, kept in Windows Credential Manager, never logged. WireGuard itself proves who is at the other
end, but a record says WHERE a station or a drone is (public and LAN addresses), and the worker gives it to anyone who
knows its id. So the hub's id is secret (audit 2026-12-18): ``hub_id_for`` makes it from the write token, the cameras
are told it in their config (``meet_hub=``; uhwg takes any id, no firmware change). The older id, sha256 of the hub's
public key (that key is in every invitation code, so whoever once saw a code could follow the hub for good), is still
published only while a camera of this hub may hold it (wireguard_hub: «legacy»). A camera's own id stays sha256 of its
public key: that key is known only to its hub. The worker's address is not in the source (it names the owner's account):
the release writes it into agent/meet.url from the repository variable MEET_URL; FPV_MEET_URL overrides it.
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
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
FAST_EVERY_S = 1
# A camera that was flying and went silent (owner 2026-12-11, Starlink proposal 4: «питати кожні 2 с, поки камера
# мовчить»): its agent answered within LOST_FAST_S, so its record is read every FAST_EVERY_S, not every 30 s — after the
# drone's dish restarts (1–2 min) the camera's new public address is taken within seconds of its publishing it. Only
# reads (no write, no knock on the camera: its silent agent is the sign), so a camera left off is asked fast for
# these minutes only, then at the old pace.
LOST_FAST_S = 300
LOST_AFTER_S = (
    3  # silent this long first (the agent answers 2×/s; camera_journal.AGENT_FRESH_S): a 1-s handover is no loss
)
# With several addresses for a camera (IPv4, IPv6) each is given this long before the next: pointing the hub's peer
# elsewhere is a run of the hub's SYSTEM task, never every second. A new record is tried at once.
ROTATE_S = 6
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


def hub_id_for(public_key: str, token: str) -> str:
    """The hub's secret id in the rendezvous: nobody without the hub's write token can work it out, and the token
    cannot be worked out from it. No token = the older public id."""
    token = str(token or "").strip()
    if not token:
        return id_for(public_key)
    text = "uh-meet-hub-2\n" + token + "\n" + str(public_key).strip()
    return hashlib.sha256(text.encode("ascii", "ignore")).hexdigest()[:32]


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


def hub_record(port: int, v6=(), lan=(), relay=None, inside: int = 0) -> dict:
    """What the hub publishes (the public IPv4 is added by the worker from the connection). ``relay``: camera id in
    the rendezvous -> the TURN relay address «ip:port» that camera reaches the hub through (turn_relay.py); a camera
    tries it after the hub's own addresses. ``port``: the one the internet reaches this PC at (its router's);
    ``inside``: the one the PC listens on itself, named («in») only when the router gave another: the PC's own
    addresses (its network, IPv6) are dialled at that one."""
    rec: dict = {"v": 1, "port": int(port)}
    if inside and int(inside) != int(port) and 0 < int(inside) < 65536:
        rec["in"] = int(inside)
    six = [a for a in (_address(x, 6) for x in v6 or ()) if a][:4]
    four = [a for a in (_address(x, 4) for x in lan or ()) if a][:4]
    if six:
        rec["v6"] = six
    if four:
        rec["lan"] = four
    relays = {}
    for camera, point in sorted((relay or {}).items()):
        host, _, port_text = str(point).rpartition(":")
        if ID.fullmatch(str(camera)) and _address(host, 4) and port_text.isdigit() and 0 < int(port_text) < 65536:
            relays[str(camera)] = f"{_address(host, 4)}:{int(port_text)}"
    if relays:
        rec["relay"] = dict(list(relays.items())[:16])
    return rec


def camera_ipv4(answer: dict | None) -> str:
    """The camera's public IPv4 as the rendezvous saw it (its relay permission), "" when it wrote over IPv6."""
    return _address((answer or {}).get("ip"), 4) if isinstance(answer, dict) else ""


def camera_endpoints(answer: dict | None, ipv6_here: bool = False) -> list[str]:
    """Where a camera's record says it is: its IPv6 first when this PC has IPv6 too (no NAT there: both ends send to
    each other's fixed ports and both firewalls open — Starlink↔Starlink, owner 2026-12-11), then the public address
    it wrote from. Anything that is not a plain address is dropped."""
    if not isinstance(answer, dict) or not isinstance(answer.get("rec"), dict):
        return []
    rec = answer["rec"]
    port = rec.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
        return []
    out = []
    if ipv6_here:
        for value in rec.get("v6") or []:
            address = _address(value, 6)
            if address and _endpoint(address, port) not in out:
                out.append(_endpoint(address, port))
    seen = _address(answer.get("ip"))
    if seen and (":" not in seen or ipv6_here) and _endpoint(seen, port) not in out:
        out.append(_endpoint(seen, port))
    return out[:4]


def _create_v4(address, timeout=socket.getdefaulttimeout(), source_address=None, **_):
    """socket.create_connection over IPv4 only."""
    host, port = address
    error = OSError(f"no IPv4 address for {host}")
    for family, kind, proto, _name, where in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM):
        sock = socket.socket(family, kind, proto)
        try:
            if timeout is not None:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(where)
            return sock
        except OSError as exc:
            error = exc
            sock.close()
    raise error


class _V4Http(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _create_v4


class _V4Https(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = _create_v4


class _V4HttpHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_V4Http, req)


class _V4HttpsHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_V4Https, req, context=self._context)


def ipv4_open():
    """urlopen over IPv4 only. The rendezvous records the address a request came from: a dual-stack PC asked over IPv6
    (the owner's Starlink, 2026-12-11: the hub's record held only its IPv6), so a camera without IPv6 never learnt the
    hub's IPv4 address. The IPv6 address goes in the record's own «v6» list anyway."""
    return urllib.request.build_opener(_V4HttpHandler(), _V4HttpsHandler()).open


class Client:
    """The worker's three calls (blocking; run them off the GUI thread). Over IPv4 first (see ipv4_open), any way when
    this PC has no IPv4 route to the worker."""

    def __init__(self, base: str, opener=None):
        self.base = base
        self._opens = [opener] if opener else [ipv4_open(), urllib.request.urlopen]

    def _open(self, request, timeout):
        error = OSError("no way to the rendezvous")
        for open_ in self._opens:
            try:
                return open_(request, timeout=timeout)
            except urllib.error.HTTPError:
                raise
            except OSError as exc:  # URLError too
                error = exc
        raise error

    def _call(self, method, path, body=None, token="", limit=8192):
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
                return response.status, json.loads(response.read(limit) or b"{}")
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

        text = {
            200: "uh-meet: запис камери прочитано",
            404: "uh-meet: запис ще не опубліковано",  # expected: this camera never wrote one there
            0: "uh-meet не відповів",
        }.get(status, "uh-meet відповів з помилкою")
        flight_recorder.event("meet", text, status=status)
        return status, (body if status == 200 and isinstance(body, dict) else None)

    def turn(self, record_id: str, token: str, ttl: int = 0) -> tuple[int, dict | None]:
        """(status, {urls, username, credential}): short-lived TURN credentials for the outside check of the hub's
        port (hub_probe) or, with a longer ``ttl``, for a relay (turn_relay); 501 = the worker has no TURN key, 0 =
        not reached. An older worker ignores ``ttl`` (10 min: the relay then gets a new address after that)."""
        if not ID.fullmatch(record_id):
            return 404, None
        status, body = self._call("POST", f"/v1/turn/{record_id}", {"ttl": int(ttl)} if ttl else {}, token)
        ice = body.get("iceServers") if status == 200 and isinstance(body, dict) else None
        return status, (ice if isinstance(ice, dict) else None)

    def look(self, box_id: str, secret: str, body: dict) -> tuple[int, dict | None]:
        """The mailbox of the direct tunnels (tools/meet_worker/box.js): this device's record left for the ids it
        wants, their letters read, in one call. (status, {ip, letters: [{from, rec, ip, at}]} or None); 403 = the id
        is not the one this secret and key give, 0 = the worker not reached."""
        if not ID.fullmatch(str(box_id or "")):
            return 404, None
        status, answer = self._call("POST", f"/v1/look/{box_id}", body, secret, limit=65536)
        return status, (answer if status == 200 and isinstance(answer, dict) else None)

    def put(self, record_id: str, token: str, record: dict) -> int:
        if not ID.fullmatch(record_id):
            return 404
        status, _ = self._call("PUT", f"/v1/where/{record_id}", record, token)
        return status


class HubToken:
    """The hub's write token: random, made once, kept in Windows Credential Manager (memory only without it). "" while
    the vault could not be read: a new one would take the kept one's place, and the station's id in the cloud with it
    (its group knows this PC by that id only). Nothing is written then, the next call reads again."""

    def __init__(self, vault=None):
        self._vault = vault
        self._value = ""
        self.kept = False  # the token is in the vault: the same at the next start (the hub's secret id hangs on it)
        self._lock = threading.Lock()

    def get(self) -> str:
        with self._lock:
            if self._value:
                return self._value
            stored = None
            if self._vault is not None and getattr(self._vault, "available", True):  # else: for this run only
                try:
                    stored = self._vault.get(TOKEN_KEY)
                except Exception:  # noqa: BLE001 - not known whether there is one: never answered with a new one
                    return ""
            if stored:
                self._value = bytes(stored).decode("ascii", "ignore")
                self.kept = True
            else:
                self._value = secrets.token_hex(24)
                if self._vault is not None:
                    try:
                        self._vault.put(TOKEN_KEY, self._value.encode("ascii"))
                        self.kept = True
                    except Exception:  # noqa: BLE001
                        pass
            return self._value


class HubPublisher:
    """Publishes the hub's place: on a change of its addresses, else every hour. ``tick`` blocks (a thread)."""

    def __init__(self, client: Client, token: HubToken, gather, clock=time.monotonic):
        self._client, self._token, self._gather, self._clock = client, token, gather, clock
        self._sent: dict[str, tuple] = {}  # record id -> (what was sent, when)
        self.state = ""  # "", "ok", "taken", "unreachable"
        self.public_ip = ""

    def hub_id(self, hub_key: str) -> str:
        """The id this hub publishes under: the secret one (hub_id_for) when its token is kept between starts, else
        the older public one (a token for this run only would give the cameras a dead id at the next start). "" while
        the token could not be read."""
        if not hub_key:
            return ""
        token = self._token.get()
        if not token:
            return ""
        return hub_id_for(hub_key, token) if self._token.kept else id_for(hub_key)

    def tick(self, hub_key: str, port: int, relay=None, legacy: bool = True, inside: int = 0) -> bool:
        """True when the hub's place changed (or was published for the first time). ``legacy``: a camera may still
        hold the older public id (its config not rewritten yet), so the same record goes there too."""
        hub_id, token = self.hub_id(hub_key), self._token.get()
        if not hub_id or not token:
            return False
        lan, v6 = self._gather()
        record = hub_record(port, [v6] if v6 else [], [lan] if lan else [], relay, inside)
        seen = self._client.my_ip()
        if not seen and not v6:
            self.state = "unreachable"
            return False
        self.public_ip = seen
        now = self._clock()
        key = (json.dumps(record, sort_keys=True), seen)
        ids = [hub_id]
        if legacy and id_for(hub_key) not in ids:
            ids.append(id_for(hub_key))
        changed = False
        for record_id in ids:
            sent, at = self._sent.get(record_id, (None, -1e18))
            if key == sent and now - at < REFRESH_S:
                continue
            status = self._client.put(record_id, token, record)
            if status == 200:
                self._sent[record_id] = (key, now)
                changed = changed or key != sent
            if record_id == ids[0]:
                self.state = "ok" if status == 200 else "taken" if status in (401, 403) else "unreachable"
        return changed


class CameraFinder:
    """For each camera that does not answer: its record, and which of its addresses the hub should try next."""

    def __init__(self, client: Client, clock=time.monotonic):
        self._client, self._clock = client, clock
        self._asked: dict[str, float] = {}
        self._turn: dict[str, int] = {}
        self._points: dict[str, list] = {}  # camera id -> the addresses its record gave last time
        self._since: dict[str, float] = {}  # camera id -> when its present address was first given
        self.notes: dict[str, str] = {}  # camera id -> "found" / "unknown" (never published) / "unreachable"
        self.seen: dict[str, dict] = {}  # camera id -> its last record answer (its public address for a relay)

    def forget(self, camera_id):
        for book in (self._asked, self._turn, self._points, self._since, self.notes, self.seen):
            book.pop(camera_id, None)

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
            if status == 200 and camera_endpoints(answer, True):  # it wrote over IPv6 only, and this PC has none
                self.notes[camera_id] = "v6only"
                self.seen[camera_id] = answer
                return ""
            self.notes[camera_id] = "unreachable" if status == 0 else "unknown"
            return ""
        self.notes[camera_id] = "found"
        self.seen[camera_id] = answer
        if points != self._points.get(camera_id):  # a new record (the camera moved): its first address at once
            self._points[camera_id], self._turn[camera_id], self._since[camera_id] = points, 0, now
        elif now - self._since.get(camera_id, -1e18) >= ROTATE_S - 0.01:
            self._turn[camera_id] = self._turn.get(camera_id, -1) + 1
            self._since[camera_id] = now
        return points[self._turn[camera_id] % len(points)]
