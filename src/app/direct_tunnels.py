"""This station's own end of the direct tunnels (plan «прямі тунелі», PR 4): its cameras as WireGuard peers of this PC
itself, beside the group's hub.

Every station of a group, the group's PC or a member's, keeps one peer per camera: the camera's public key at the
camera's direct address (direct_address: worked out from the key, the same on every PC). The camera keeps one peer per
station the same way (firmware, ``uhwg``). Nothing here goes through the hub.

What this module holds (no Qt, no Windows: wireguard_hub wires it into the tunnel):

- ``Book``: camera id -> {key, ip, n, box}. ``box`` is the camera's id in the cloud's mailbox, which only the camera
  can work out (its own secret): the station reads it from ``uhwg status`` when it prepares the camera.
- ``request_lines``: the ``self`` and ``cam`` lines of the SYSTEM task's request (wireguard_hub.APPLY_SCRIPT).
- ``Direct``: one look into the mailbox per tick, whatever the number of cameras (tools/meet_worker/box.js). It leaves
  this station's record for its cameras and reads theirs; a camera that does not answer gets the next of its known
  addresses as the peer's endpoint, so both ends send toward each other at once. A camera that answers is never
  touched: WireGuard follows it by itself.

Pace of the looks (the same rule as the camera's, by state and never by the number of peers): every 3 s in the first
minute after a start, a move of this PC or a camera going silent, every 10 s up to 5 min, every 30 s up to 1 h, then
every 60 s; every 60 s while every camera answers. No camera in the book = no look at all.
"""

from __future__ import annotations

import ipaddress
import re
import threading
import time
from pathlib import Path

import direct_address
import meet
from json_store import read_json, write_json_atomic

KEY = direct_address.KEY
ENDPOINT = re.compile(r"(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:.]+\]):\d{1,5}")
MAX_CAMERAS = 32  # the mailbox takes 32 ids in `want`
ROTATE_S = 6  # a silent camera: its next address after this (a WireGuard handshake is tried again every 5 s)
KNOCK_WAIT_S = 3  # … and waited for this long at most (the knock's own time-out is shorter)
LISTEN_PORT = 51847  # the port every station's tunnel listens on itself (wireguard_hub.PORT)
WAY_HOLD_S = 2.0  # in a flight a camera's host is left only after it was silent this long on top of the 3 s unheard
KNOCK_S = 60  # a silent camera is knocked on (a TCP connect, no login) at most this often once the first minute is over
FAST_S = 60
PACE = ((FAST_S, 3), (300, 10), (3600, 30))
CALM_S = 60


def look_every(age_s: float, all_answer: bool) -> int:
    """Seconds between two looks: ``age_s`` since the start, a move or a loss; ``all_answer``: every camera is there."""
    if all_answer:
        return CALM_S
    for until, every in PACE:
        if age_s < until:
            return every
    return CALM_S


def near(address: str, lan: str) -> bool:
    """Does a camera's LAN address look like this PC's own network? The first two numbers are compared: a home /24 and
    an office /16 both fit. Alone it proves nothing (every home router gives 192.168.1.x): see ``endpoints_of``."""
    try:
        a, b = ipaddress.ip_address(str(address)), ipaddress.ip_address(str(lan))
    except ValueError:
        return False
    return a.version == 4 and b.version == 4 and a.packed[:2] == b.packed[:2]


def _public4(value) -> str:
    try:
        return str(ipaddress.IPv4Address(str(value)))
    except ValueError:
        return ""


def endpoints_of(letter, ipv6_here: bool, lan: str = "", public: str = "") -> list[str]:
    """Where a camera's letter says it is, in the order tried. Its LAN addresses come first only when the camera is
    behind the same router as this PC: both wrote to the cloud from the same public IPv4 (``public``: this PC's, as
    the cloud saw it) and the LAN addresses look alike. When that cannot be told (one of them wrote over IPv6) a
    look-alike LAN address is tried last; behind another router it is not tried at all. Then its IPv6 when this PC has
    IPv6 too, and the public address it wrote from. Anything that is not a plain address is dropped."""
    if not isinstance(letter, dict) or not isinstance(letter.get("rec"), dict):
        return []
    port = letter["rec"].get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
        return []
    mine, theirs = _public4(public), _public4(letter.get("ip"))
    local = []
    for value in letter["rec"].get("lan") or []:
        try:
            address = str(ipaddress.IPv4Address(str(value)))
        except ValueError:
            continue
        if lan and near(address, lan) and f"{address}:{port}" not in local:
            local.append(f"{address}:{port}")
    out = list(local) if mine and mine == theirs else []
    for point in meet.camera_endpoints(letter, ipv6_here):
        if point not in out:
            out.append(point)
    if not (mine and theirs):
        out += [point for point in local if point not in out]
    return out[:6]


def pick(way: str, direct: bool, direct_alive: bool, hub: bool, hub_alive: bool, flying: bool) -> str:
    """Which of its two hosts a camera is talked to at over WireGuard: "direct", "hub" or "" (neither).

    ``direct`` / ``hub``: the camera has that address at all; ``*_alive``: it answers there. On the ground the direct
    one whenever it answers. While a drone is flown the present host is left only when it is silent and the other one
    answers (the rule link_auto has for the video's path): nothing is moved under a flight that works."""
    if not direct or not hub:
        return "direct" if direct else ("hub" if hub else "")
    if flying and way in ("direct", "hub"):
        other = "hub" if way == "direct" else "direct"
        here, there = (direct_alive, hub_alive) if way == "direct" else (hub_alive, direct_alive)
        return other if not here and there else way
    return "direct" if direct_alive else "hub"


class Book:
    """camera id -> {key, ip, n, box}, kept in a small JSON file (public data only)."""

    def __init__(self, path: Path | None):
        self._path = Path(path) if path else None
        self._lock = threading.Lock()
        self._cameras: dict[str, dict] = {}
        data = read_json(self._path, {}) if self._path is not None else {}
        for camera_id, one in (data.get("cameras") or {}).items() if isinstance(data, dict) else ():
            if not isinstance(one, dict):
                continue
            n = one.get("n") if isinstance(one.get("n"), int) and not isinstance(one.get("n"), bool) else 0
            ip = direct_address.address(one.get("key"), "camera", n)
            if ip and len(self._cameras) < MAX_CAMERAS:
                box = str(one.get("box") or "")
                self._cameras[str(camera_id)] = {
                    "key": str(one["key"]).strip(),
                    "ip": ip,
                    "n": n,
                    "box": box if meet.ID.fullmatch(box) else "",
                }

    def _save(self):
        if self._path is not None:
            write_json_atomic(self._path, {"cameras": self._cameras}, ensure_ascii=False, indent=1)

    def items(self) -> dict:
        with self._lock:
            return {k: dict(v) for k, v in self._cameras.items()}

    def address_of(self, camera_id) -> str:
        with self._lock:
            return (self._cameras.get(str(camera_id)) or {}).get("ip", "")

    def put(self, camera_id, key, box=None, n=None) -> str:
        """The camera's direct address. ``box``: its mailbox id (None = not looked at: the note stays). ``n``: the
        counter the cloud gave it after a clash (None = as it was, 0 for a new camera or a new key). Raises ValueError
        for a bad key, a key or an address another camera of this station has (without the cloud's word the second
        camera gets no direct tunnel and is flown as before), or a full book."""
        key, camera_id = str(key or "").strip(), str(camera_id)
        if not KEY.fullmatch(key) or not camera_id:
            raise ValueError("bad key")
        with self._lock:
            before = self._cameras.get(camera_id)
            if n is None:
                n = before["n"] if before and before["key"] == key else 0
            ip = direct_address.address(key, "camera", n)
            if not ip:
                raise ValueError("bad n")
            for other, one in self._cameras.items():
                if other == camera_id:
                    continue
                if one["key"] == key:
                    raise ValueError("key of another camera")
                if one["ip"] == ip:
                    raise ValueError("address taken")
            if before is None and len(self._cameras) >= MAX_CAMERAS:
                raise ValueError("full")
            now = {"key": key, "ip": ip, "n": n, "box": before["box"] if before and before["key"] == key else ""}
            if box is not None:
                box = str(box)
                now["box"] = box if meet.ID.fullmatch(box) else ""
            if now != before:
                self._cameras[camera_id] = now
                self._save()
            return ip

    def remove(self, camera_id) -> bool:
        with self._lock:
            gone = self._cameras.pop(str(camera_id), None) is not None
            if gone:
                self._save()
            return gone


def request_lines(own: str, cameras: dict, hints=None, skip_keys=()) -> str:
    """The direct part of the SYSTEM task's request: «self <this station's direct address>» and one
    «cam <key> <address> [<endpoint>]» per camera. ``skip_keys``: keys the request already has as the hub's own peers
    (one key is one WireGuard peer). Nothing without an own address."""
    if direct_address.kind_of(own) != "station":
        return ""
    hints, skip = hints or {}, set(skip_keys)
    lines = [f"self {own}\n"]
    for camera_id, one in cameras.items():
        if one["key"] in skip or direct_address.kind_of(one["ip"]) != "camera":
            continue
        hint = str(hints.get(camera_id) or "")
        lines.append(f"cam {one['key']} {one['ip']}" + (f" {hint}" if ENDPOINT.fullmatch(hint) else "") + "\n")
    return "".join(lines)


class Direct:
    """The station's direct cameras and its look into the mailbox. ``tick`` blocks (HTTP): a worker thread only.

    ``client``: meet.Client (``look``); ``token``: meet.HubToken (this station's secret: its mailbox id is the hub's
    rule, meet.hub_id_for); ``own_key()``: this PC's WireGuard public key; ``gather()``: (LAN IPv4, global IPv6) of
    this PC; ``heard(camera id, ip)``: the camera answered just now (no packet sent); ``knock(ip)``: does it answer a
    TCP connect; ``port()``: the UDP port the internet reaches this PC's tunnel at (the router's, when it gave
    another one)."""

    def __init__(self, book: Book, client, token, own_key, gather, heard, knock, port, clock=time.monotonic):
        self.book = book
        self._client, self._token, self._own_key, self._gather = client, token, own_key, gather
        self._heard, self._knock, self._port, self._clock = heard, knock, port, clock
        self.own_n = 0
        self.hints: dict[str, str] = {}
        self.notes: dict[str, str] = {}  # camera id -> "found" / "unknown" (no letter) / "unreachable" / "no-box"
        self.silent: set[str] = set()
        self.state = ""  # "", "ok", "refused" (the cloud does not take this station's id), "unreachable"
        self.public_ip = ""
        self._since = clock()
        self._ever = False
        self._looked = -1e18
        self._calm = False
        self._knocked: dict[str, tuple[float, bool]] = {}
        self._turn: dict[str, tuple[list, int, float]] = {}  # camera id -> (its addresses, which one, since when)

    # --- what the tunnel is told ---
    def own_address(self) -> str:
        return direct_address.address(self._own_key(), "station", self.own_n)

    def secret(self) -> str:
        """This station's mailbox secret (it proves this PC to the cloud; never shown, never logged)."""
        return self._token.get()

    def box_id(self) -> str:
        """This station's id in the mailbox ("" without a key): what a camera keeps beside this station's peer."""
        key = self._own_key()
        token = self._token.get()  # "" = the key store could not be read now: no id either, never the public one
        return meet.hub_id_for(key, token) if token and KEY.fullmatch(str(key or "")) else ""

    def lines(self, skip_keys=(), own=None) -> str:
        return request_lines(self.own_address() if own is None else own, self.book.items(), self.hints, skip_keys)

    def remove(self, camera_id) -> bool:
        camera_id = str(camera_id)
        for book in (self.hints, self.notes, self._knocked, self._turn):
            book.pop(camera_id, None)
        self.silent.discard(camera_id)
        return self.book.remove(camera_id)

    # --- the pace ---
    def hurry(self):
        """This PC moved, a camera went silent or the pilot asked: the fast pace again, a look at once."""
        self._since = self._clock()
        self._looked = -1e18

    def looked(self) -> bool:
        """At least one look was made in this run: «silent» says something."""
        return self._ever

    def due(self) -> bool:
        if not self._client or not self.book.items():
            return False
        now = self._clock()
        return now - self._looked >= look_every(now - self._since, self._calm) - 0.01

    # --- one look ---
    def _silent(self, cameras, fast) -> set:
        """The cameras that do not answer on the direct path. One whose agent was not heard is knocked at (a TCP
        connect), all of them at the same time: a look never takes longer than one knock, however many are away."""
        now = self._clock()
        silent, ask = set(), []
        for camera_id, one in cameras.items():
            if self._heard(camera_id, one["ip"]):
                continue
            at, was = self._knocked.get(camera_id, (-1e18, False))
            if now - at < (ROTATE_S if fast else KNOCK_S) - 0.01:
                if not was:
                    silent.add(camera_id)
            else:
                ask.append((camera_id, one["ip"]))
        if ask:
            found = {}

            def knock(camera_id, ip):
                try:
                    found[camera_id] = bool(self._knock(ip))
                except Exception:  # noqa: BLE001 - a knock that broke is «not there»
                    found[camera_id] = False

            threads = [threading.Thread(target=knock, args=one, name="direct-knock", daemon=True) for one in ask[1:]]
            for thread in threads:
                thread.start()
            knock(*ask[0])
            for thread in threads:
                thread.join(KNOCK_WAIT_S)
            for camera_id, _ in ask:
                there = found.get(camera_id, False)
                self._knocked[camera_id] = (now, there)
                if not there:
                    silent.add(camera_id)
        return silent

    def tick(self) -> bool:
        """One look. True when a camera's endpoint changed: the tunnel is told again (the caller applies)."""
        cameras = self.book.items()
        key = self._own_key()
        if not cameras or not KEY.fullmatch(str(key or "")):
            return False
        now = self._clock()
        was_calm, fast = self._calm, now - self._since < FAST_S
        silent = self._silent(cameras, fast)
        if silent - self.silent and was_calm:
            self._since = now  # a camera that was there went silent: the fast pace from now
        self.silent, self._calm = silent, not silent
        self._looked = now
        self._ever = True
        box = self.box_id()
        if not box:  # the secret could not be read now: the knocks count, the cloud is asked at the next look
            self.state = "unreachable"
            for camera_id in silent:
                self.notes[camera_id] = "unreachable"
            return False
        lan, v6 = self._gather()
        want = sorted({one["box"] for one in cameras.values() if one["box"]})
        rec = meet.hub_record(self._port(), [v6] if v6 else [], [lan] if lan else [], inside=LISTEN_PORT)
        status, answer = self._client.look(box, self._token.get(), {"key": key, "rec": rec, "want": want})
        if status != 200 or not isinstance(answer, dict):
            self.state = "refused" if status in (401, 403) else "unreachable"
            for camera_id in silent:
                self.notes[camera_id] = "unreachable"
            return False
        self.state = "ok"
        self.public_ip = meet._address(answer.get("ip"))  # noqa: SLF001 - the same plain-address rule
        letters = {}
        for letter in answer.get("letters") or []:
            if isinstance(letter, dict) and meet.ID.fullmatch(str(letter.get("from") or "")):
                letters[letter["from"]] = letter
        changed = False
        for camera_id, one in cameras.items():
            if camera_id not in silent:
                self.hints.pop(camera_id, None)  # it answers: its own packets keep its address on this PC
                self.notes.pop(camera_id, None)
                self._turn.pop(camera_id, None)
                continue
            if not one["box"]:
                self.notes[camera_id] = "no-box"
                continue
            points = endpoints_of(letters.get(one["box"]), bool(v6), lan, self.public_ip)
            if not points:
                self.notes[camera_id] = "unknown"
                continue
            self.notes[camera_id] = "found"
            known, turn, since = self._turn.get(camera_id, ([], 0, now))
            if points != known:  # a new letter (the camera moved): its first address at once
                turn, since = 0, now
            elif now - since >= ROTATE_S - 0.01:
                turn, since = turn + 1, now
            self._turn[camera_id] = (points, turn, since)
            point = points[turn % len(points)]
            if point != self.hints.get(camera_id):
                self.hints[camera_id] = point
                changed = True
        for gone in set(self.hints) - set(cameras):
            self.hints.pop(gone, None)
        return changed
