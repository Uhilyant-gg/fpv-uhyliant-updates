"""The stations a camera lets in: the list a station writes onto it (plan «прямі тунелі», PR 7).

Every station of the camera's group is its own tunnel end on the camera: one WireGuard peer and one SSH key each, all of
them written at once with ``uhwg apply`` (fpv-uhyliant-firmware, ``api=2``), on the ground, over the camera's own link,
by any station that already has access. WHO is in the list is the cloud's word (``POST /v1/group/<id>/access``,
tools/meet_worker/group.js); the cloud can never put a station onto a camera itself, and the camera takes a removed
one off by itself (it asks the cloud, on the ground only).

This module is the part without a camera and without a cloud: what the camera says (``uhwg status``, ``peer list``),
what is wanted, whether they differ, and the one command. camera_prepare runs it (``_peers_step``).

Rules kept here:

* a station writes a list only when it is in it itself (the camera refuses another: ``by`` must be in what is written);
* the group server's PC is the hub's peer on the camera (one key = one WireGuard peer): never a station line, its SSH
  key all the same;
* nothing is written when nothing differs (no flash wear, no link restart);
* logins are only ADDED until the cloud says the group is whole (every PC of it said its own key), and nothing is
  dropped by a station whose own named key is not on the camera yet (``keys_to_write``): a camera has no password,
  a key dropped too early is a camera lost.
* a list its writer could not confirm (``kept``) is not done: looked at again within seconds, and now and then for as
  long as the camera is this station's.
"""

from __future__ import annotations

import re
import shlex

UHWG = "/usr/bin/uhwg"
STATUS_COMMAND = f"{UHWG} status 2>/dev/null"
PEER_LIST_COMMAND = f"{UHWG} peer list 2>/dev/null"
API = 2  # `uhwg status` says api=2: apply, kept, a line per station, the mailbox
CHECK_S = 1800  # a list that is in place is looked at again this often (a camera on the ground, nobody flying it)
UNKEPT_S = 20  # a list its writer could not confirm: looked at again this soon (the camera waits 120 s for it)
# the camera looks into its mailbox now and asks the cloud who goes (a firmware without it: nothing happens)
LOOK_NOW = "uhwg look >/dev/null 2>&1; true"
UNKEPT_TRIES = 2  # … so many times in a row, then at the calm pace: no writing in a loop
MAX_STATIONS = 32
KEY = re.compile(r"[A-Za-z0-9+/]{43}=")
NODE = re.compile(r"[0-9a-f]{10}")
BOX = re.compile(r"[0-9a-f]{32}")
WORD = re.compile(r"[0-9a-f]{32}")
ADDRESS = re.compile(r"10\.(6[4-9]|7[0-9])\.\d{1,3}\.\d{1,3}")
SSH_LINE = re.compile(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp256) [A-Za-z0-9+/]{40,800}={0,2}( uh-[0-9a-f]{10})?")
SSH_ANY = re.compile(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp256) [A-Za-z0-9+/]{40,800}={0,2}( [ -~]{0,100})?")
DIRECT_ADDRESS_LINE = re.compile(r"address=10\.(6[4-9]|7[0-9])\.\d{1,3}\.\d{1,3}/32")
# uhwg apply: only 0 is done, an unknown code = "failed". Named here: the camera holds what it held.
# 5: a firmware update or the trial of a new one runs. 1: a key that has to go could not be taken away.
REFUSED = {1: "key-stays", 2: "failed", 3: "armed", 4: "full", 5: "busy"}


def parse_status(text) -> dict:
    """``uhwg status`` → {api, box, pending, flying, renew, looked}; api 0 for a firmware before the direct tunnels.
    renew: somebody was taken off this camera, its mailbox secret is made anew with the next cloud's word; looked: how
    many seconds ago it last reached the cloud (-1: not in this run)."""
    fields = dict(line.split("=", 1) for line in str(text or "").splitlines() if "=" in line and " " not in line)
    try:
        api = int(fields.get("api", "0"))
    except ValueError:
        api = 0
    box = fields.get("box", "")
    return {
        "api": api,
        "box": box if BOX.fullmatch(box) else "",
        "pending": fields.get("pending") == "yes",
        "flying": fields.get("flying", "no") != "no",
        "renew": fields.get("renew") == "yes",
        "looked": int(fields["looked"]) if re.fullmatch(r"-?\d{1,9}", fields.get("looked", "")) else -1,
    }


def parse_peers(text) -> list[tuple]:
    """``uhwg peer list`` → [(key, address, box)] sorted."""
    found = []
    for line in str(text or "").splitlines():
        fields = dict(part.split("=", 1) for part in line.split() if "=" in part)
        key = fields.get("peer", "")
        if KEY.fullmatch(key):
            box = fields.get("meet", "-")
            found.append((key, fields.get("allowed", "").split("/")[0], box if BOX.fullmatch(box) else ""))
    return sorted(found)


def knows_direct(station) -> bool:
    """A station that knows the direct tunnels says where its mailbox is, its SSH key, and has its address."""
    return bool(station.get("meet") and station.get("ssh") and station.get("address"))


def ssh_line(line, node) -> str:
    """The key with the station's name as its comment (the camera takes a station's key away by that name)."""
    parts = str(line or "").split()
    out = f"{parts[0]} {parts[1]} uh-{node}" if len(parts) >= 2 and NODE.fullmatch(str(node)) else ""
    return out if SSH_LINE.fullmatch(out) else ""


OPEN_KEYS_COMMAND = "/usr/bin/uhkeys list 2>/dev/null"  # what may log in now (authorized_keys)
MAX_KEYS = 64  # uhwg apply
NAMED_KEY = re.compile(r"uh-[0-9a-f]{10}")  # a station's key, or its account's (the cloud names both)


def _key_lines(text) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if SSH_ANY.fullmatch(line.strip())]


def keys_to_write(want_keys, current_text, open_text, own_line, whole: bool) -> list[str]:
    """The SSH keys a list carries, so that nobody who is rightly in loses the login (review 3, S1 and S2).

    A camera has no password: a key dropped too early is a camera lost until a programmer. So a list DROPS a login the
    cloud does not name (a key with no name from before the tunnels, a station that left) only when both hold:

    * the cloud says the group is whole: every PC of it and its server said its own key, so every one of them is in
      ``want_keys`` by name. Until then a PC that is not updated yet logs in with a key that bears no name;
    * this station's own named key is on the camera already and may log in (``open_text``): the writer never cuts the
      login it came by. Its first list therefore only adds, the next one may drop.

    Otherwise the lines with NO station's name stay, after the wanted lines (at most MAX_KEYS in all). A line that
    bears a name (``uh-<place>``) and is not wanted is a PC that left the group, or a key of the account from before:
    it never stays by this, also on a camera that cannot ask the cloud itself."""
    want_keys = list(want_keys)
    named = {line.split()[1] for line in want_keys}
    extra = [
        line
        for line in _key_lines(current_text)
        if line.split()[1] not in named and not NAMED_KEY.fullmatch((line.split() + [''])[2])
    ]
    if not extra:
        return want_keys
    own = str(own_line or "").split()
    own_there = len(own) == 3 and any(line.split()[:3] == own for line in _key_lines(open_text))
    if whole and own_there:
        return want_keys
    kept = []
    for line in extra:
        if line.split()[1] not in {k.split()[1] for k in kept}:
            kept.append(line)
    return (want_keys + kept)[:MAX_KEYS] if len(want_keys) <= MAX_KEYS else want_keys


def wanted(access, own, hub_pc: bool) -> dict | None:
    """What the camera should hold, from the cloud's list. own: {node, key, ssh, box, address} of this station; hub_pc:
    this PC is the group's server (its key is the hub's peer: no station line of its own).

    → {peers: [(key, address, box)] sorted, keys: [ssh lines]}, or None when this station is not in the list (it
    writes nothing then: the camera would refuse it, and a station the group does not name gives nobody access)."""
    peers, keys, nodes = [], [], set()
    for station in (access or {}).get("stations") or []:
        key, node = str(station.get("wgKey") or ""), str(station.get("node") or "")
        address, box = str(station.get("address") or ""), str(station.get("meet") or "")
        line = ssh_line(station.get("ssh"), node)
        if not (KEY.fullmatch(key) and NODE.fullmatch(node) and ADDRESS.fullmatch(address) and BOX.fullmatch(box)):
            continue
        if not line or key in {p[0] for p in peers}:
            continue
        peers.append((key, address, box))
        keys.append(line)
        nodes.add(node)
    hub = (access or {}).get("hub") or {}
    hub_line = ssh_line(hub.get("ssh"), hub.get("node"))
    if hub_pc:
        hub_line = ssh_line(own.get("ssh"), own.get("node")) or hub_line  # its own login is never left out
        if not hub_line:
            return None
    elif own.get("node") not in nodes:
        return None
    # The server's line always under its own name, also when its key is somebody's already (two PCs of one account
    # once had one key): the camera wants the writer's own name in what it writes, and takes a station away by name.
    if hub_line and tuple(hub_line.split()[1:3]) not in {tuple(k.split()[1:3]) for k in keys}:
        keys.append(hub_line)
    # the way back of the camera's own account (its account's key, group.js wayBack)
    for line in (access or {}).get("own") or []:
        line = " ".join(str(line).split()[:3])
        if SSH_LINE.fullmatch(line) and len(line.split()) == 3 and line not in keys:
            keys.append(line)
    if len(peers) > MAX_STATIONS:
        return None
    return {"peers": sorted(peers), "keys": keys}


def alone(current_peers, own) -> dict | None:
    """A camera that is in no group (yet): what it has stays, this station is added. The SSH keys are not touched."""
    if not (KEY.fullmatch(str(own.get("key") or "")) and ADDRESS.fullmatch(str(own.get("address") or ""))):
        return None
    box = own.get("box") if BOX.fullmatch(str(own.get("box") or "")) else ""
    peers = [p for p in current_peers if p[0] != own["key"]] + [(own["key"], own["address"], box)]
    return {"peers": sorted(peers), "keys": []} if len(peers) <= MAX_STATIONS else None


def with_direct_address(config, address) -> str:
    """The camera's config with its own direct address as its second address line (exactly one such line)."""
    lines = [line for line in str(config or "").splitlines() if line and not DIRECT_ADDRESS_LINE.fullmatch(line)]
    if ADDRESS.fullmatch(str(address or "")):
        lines.append(f"address={address}/32")
    return "".join(line + "\n" for line in lines)


def keep_direct(config, current) -> str:
    """``config`` (the hub's part, as wireguard_hub makes it) with the direct address line the camera has now: the
    hub's part is compared and written without taking that line away."""
    kept = [line for line in str(current or "").splitlines() if DIRECT_ADDRESS_LINE.fullmatch(line.strip())]
    if not kept or not config:
        return config
    return with_direct_address(config, kept[0].strip()[len("address=") : -len("/32")])


def same_keys(current_text, keys) -> bool:
    """The camera's logins are exactly these keys AND each bears its station's name (the comment)."""
    current = {tuple(line.split()[1:3]) for line in str(current_text or "").splitlines() if len(line.split()) >= 2}
    return current == {tuple(line.split()[1:3]) for line in keys}


def differs(want, current_peers, current_keys_text, config, current_config) -> bool:
    if want["peers"] != sorted(current_peers):
        return True
    if want["keys"] and not same_keys(current_keys_text, want["keys"]):
        return True
    return str(config or "").strip() != str(current_config or "").strip()


def apply_command(config, want, by, word="") -> str:
    """Everything at once into ``uhwg apply`` (stdin; each line is checked again on the camera)."""
    lines = [line for line in str(config or "").splitlines() if line]
    lines += [f"peer={key} {address}/32 {box or '-'} -" for key, address, box in want["peers"]]
    lines += [f"sshkey={line}" for line in want["keys"]]
    if not NODE.fullmatch(str(by)) or (word and not WORD.fullmatch(str(word))):
        raise ValueError("bad writer or word")
    lines.append(f"by={by}")
    if word:
        lines.append(f"word={word}")
    if not lines or any("'" in line or "\\" in line or "\n" in line for line in lines):
        raise ValueError("bad list")
    return f"printf '%s' {shlex.quote(''.join(line + chr(10) for line in lines))} | {UHWG} apply"


def kept_command(node) -> str:
    """«It is me, I still reach you»: the station that wrote the list keeps it (a station that reaches the camera only
    through the hub gives the camera no handshake of its own to tell by)."""
    if not NODE.fullmatch(str(node)):
        raise ValueError("bad node")
    return f"{UHWG} kept {node}"


def added(want, current_peers) -> list[str]:
    """The keys of the stations that get access with this list."""
    had = {p[0] for p in current_peers}
    return [key for key, _address, _box in want["peers"] if key not in had]
