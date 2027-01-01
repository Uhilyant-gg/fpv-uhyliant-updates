"""The camera's own pass to the cloud and the stations it knows directly (plan «акаунти і групи», step 4).

Uhiles' ``uhwg`` (fpv-uhyliant-firmware, since the release after 2.1.44) keeps, besides the group's hub, one WireGuard
peer per station of the camera's group (``uhwg peer list|add|del|set``) and the camera's own pass to the cloud
(``uhwg token set|hash``). With that pass the camera asks uh-meet every 2 minutes, on the ground only, which stations
were removed from its group (``GET /v1/cam/<id>/removed``, tools/meet_worker/camera.js) and drops them itself; the
cloud can take a station away from a camera, never give one.

What the station does here (camera_prepare, on the ground, over the camera's own link):

* the pass: made once per camera by its owner's station and kept with the camera's hidden password
  (camera_passwords, ``secret:camera-on:<id>`` in the account, so every PC of the account has the same one), put on the
  camera only when it has none or still has this account's previous one (rotation), then pinned in the cloud
  (``PUT /v1/cam/<id>/pass``). A camera holding a pass this account never had (another person's camera in a group) is
  left alone.
* the stations: ``peers_command`` sends the whole list at once (step 5 gives it its contents; until then the list is
  empty and nothing is sent).

FLIGHT SAFETY (the plan's main rule): nothing here runs while the drone is armed — camera_prepare never starts on an
armed drone, and the camera itself refuses ``peer``/``token`` while the station's fresh note says armed=1 (exit 3).
Universality: an older firmware (no ``uhwg token``) is detected by its answer and skipped, nothing else changes.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shlex
import urllib.error
import urllib.request

import meet

UHWG = "/usr/bin/uhwg"
HASH_COMMAND = f"{UHWG} token hash 2>/dev/null"
PEER_LIST_COMMAND = f"{UHWG} peer list 2>/dev/null"
ARMED_EXIT = 3  # uhwg: a station's fresh note says the drone is armed
FULL_EXIT = 4  # … no room on the camera: nothing was written, the old settings stay
BUSY_EXIT = 5  # … a firmware update runs: asked again after it (firmware 2.1.54; `uhkeys` answers so too)
REFUSED = {ARMED_EXIT: "armed", FULL_EXIT: "full", BUSY_EXIT: "busy"}  # `uhwg set|restart|peer|token` (firmware 2.1.49)
MAX_PEERS = 32
PASS = re.compile(r"[A-Za-z0-9_-]{32,128}")
HASH = re.compile(r"[0-9a-f]{64}")
KEY = re.compile(r"[A-Za-z0-9+/]{43}=")
ADDRESS = re.compile(r"(\d{1,3}\.){3}\d{1,3}/32")
MEET_ID = re.compile(r"[0-9a-f]{32}")
ENDPOINT = re.compile(r"((\d{1,3}\.){3}\d{1,3}|\[[0-9A-Fa-f:.]+\]):\d{1,5}")
TIMEOUT_S = 8


def new_pass() -> str:
    """A fresh pass: 43 url-safe characters (256 bits)."""
    return secrets.token_urlsafe(32)


def valid(value) -> bool:
    return isinstance(value, str) and bool(PASS.fullmatch(value))


def pass_hash(value: str) -> str:
    """What ``uhwg token hash`` prints for this pass (and what the cloud pins)."""
    return hashlib.sha256(str(value).encode("ascii")).hexdigest()


def parse_hash(out) -> str | None:
    """``uhwg token hash`` → the hash, "none" (no pass yet) or None (an older firmware: no such command)."""
    lines = str(out or "").strip().splitlines()
    last = lines[-1].strip() if lines else ""
    if last == "none" or HASH.fullmatch(last):
        return last
    return None


def set_command(value: str) -> str:
    """Put the pass on the camera (stdin, never on its command line in a process list)."""
    if not valid(value):
        raise ValueError("not a pass")
    return f"printf '%s\\n' {shlex.quote(value)} | {UHWG} token set"


def decide(camera_hash: str | None, current: str, previous=()) -> str:
    """What to do with the camera's pass: «old» (firmware without it), «same», «set» (none, or this account's
    previous one: rotation), «other» (a pass this account never had: someone else's camera, left alone)."""
    if camera_hash is None:
        return "old"
    if valid(current) and camera_hash == pass_hash(current):
        return "same"
    if camera_hash == "none" or any(valid(p) and camera_hash == pass_hash(p) for p in previous or ()):
        return "set"
    return "other"


# --- the stations the camera knows directly ----------------------------------------------------------------------
def peer_line(key: str, address: str, meet_id: str = "", endpoint: str = "") -> str:
    """One station for ``uhwg peer set``. Raises ValueError for anything that is not a plain key/address."""
    meet_id, endpoint = meet_id or "-", endpoint or "-"
    if not KEY.fullmatch(str(key)) or not ADDRESS.fullmatch(str(address)):
        raise ValueError("not a station")
    if meet_id != "-" and not MEET_ID.fullmatch(meet_id):
        raise ValueError("not a rendezvous id")
    if endpoint != "-" and not ENDPOINT.fullmatch(endpoint):
        raise ValueError("not an address")
    return f"peer={key} {address} {meet_id} {endpoint}"


def peers_command(lines) -> str:
    """The whole list of stations at once (the camera adds, changes and drops each at once, without a restart)."""
    lines = list(lines)
    if len(lines) > MAX_PEERS or len({line.split()[0] for line in lines}) != len(lines):
        raise ValueError("too many stations or one twice")
    body = "".join(line + "\n" for line in lines)
    return f"printf '%s' {shlex.quote(body)} | {UHWG} peer set"


def parse_peers(out) -> list[dict]:
    """``uhwg peer list`` → [{key, allowed, meet, endpoint, handshake}] (handshake: s ago, -1 never)."""
    found = []
    for line in str(out or "").splitlines():
        fields = dict(part.split("=", 1) for part in line.split() if "=" in part)
        if not KEY.fullmatch(fields.get("peer", "") or ""):
            continue
        try:
            handshake = int(fields.get("handshake", "-1"))
        except ValueError:
            handshake = -1
        found.append(
            {
                "key": fields["peer"],
                "allowed": fields.get("allowed", ""),
                "meet": "" if fields.get("meet") in (None, "-") else fields["meet"],
                "endpoint": "" if fields.get("endpoint") in (None, "-") else fields["endpoint"],
                "handshake": handshake,
            }
        )
    return found


# --- the cloud ----------------------------------------------------------------------------------------------------
def _put(url: str, value: str, body: dict, opener=None) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="PUT",
        headers={"authorization": "Bearer " + value, "content-type": "application/json"},
    )
    try:
        with (opener or urllib.request.urlopen)(request, timeout=TIMEOUT_S) as answer:
            return {"ok": True, "status": answer.status, **json.loads(answer.read() or b"{}")}
    except urllib.error.HTTPError as err:
        return {"ok": False, "status": err.code}
    except Exception:  # noqa: BLE001 - offline: tried again at the next preparation
        return {"ok": False, "status": 0}


def register(camera_public_key: str, value: str, old: str = "", base: str = "", opener=None) -> bool:
    """Pin the camera's pass in the cloud (``old``: the pass before, for a rotation). False offline or refused."""
    base = base or meet.base_url()
    if not base or not valid(value):
        return False
    body = {"old": old} if valid(old) else {}
    url = f"{base}/v1/cam/{meet.id_for(camera_public_key)}/pass"
    return bool(_put(url, value, body, opener).get("ok"))


def write_removed(camera_public_key: str, value: str, keys, base: str = "", opener=None) -> bool:
    """The stations removed from the camera's group, written by a station holding its pass (step 5: the group)."""
    base = base or meet.base_url()
    keys = sorted({k for k in keys or () if KEY.fullmatch(str(k))})
    if not base or not valid(value) or len(keys) > 64:
        return False
    url = f"{base}/v1/cam/{meet.id_for(camera_public_key)}/removed"
    return bool(_put(url, value, {"removed": keys}, opener).get("ok"))
