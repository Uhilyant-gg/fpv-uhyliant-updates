"""The group's WireGuard hub on this PC: the group's only network (ZeroTier removed from the station 2026-12-08).

Owner's decisions (docs/OWN_FIRMWARE_PLAN_UA.md, section 5 and 9): our camera image has WireGuard only (10Б); the PC that made the group (or a station on its own) is the hub and the drone always dials out to it, so any
CGNAT on the drone's side (SIM, Starlink) is fine; there is no rented relay (9): a hub PC behind CGNAT without IPv6
cannot be reached from the internet, and the station says so plainly (local flights still work).

How it works:
- the camera makes its own WireGuard key on its first boot (the private key never leaves it); «Підготовка камери»
  reads its public key over SSH on the LAN, gives it an address here (10.47.x.y) and writes the hub's public key and
  addresses onto it (``uhwg set``); the camera keeps dialling the hub (keepalive), trying each address in turn;
- the hub is WireGuard for Windows (signed by WireGuard LLC, installed once: one «Так» from Windows). Its private
  key is made by Windows' own SYSTEM account and never reaches the station (nor any file the pilot can read): the
  station only writes the cameras' public keys and addresses, and a SYSTEM task (fixed script under Program Files)
  checks them and applies them to the tunnel without restarting it;
- «Втрачено» takes the camera's key off the hub at once;
- the camera is then reachable at its tunnel address like on the LAN (SSH, the agent, its video sent to the hub's
  tunnel address), so the rest of the station works unchanged («Зв’язок»: channel «WireGuard»).

A group member's station flies our cameras through the same hub (the group's server PC): it sets up WireGuard the
same way (its own key, made by SYSTEM) and joins the hub as a client (10.47.0.2…255, given when it joined through the
hub's lobby, group_client); its cameras get their addresses and the hub's key/addresses from the server; the hub
forwards between its peers, so camera ↔ member station goes camera → hub PC → member station, and station ↔ group
server goes over the same tunnel (10.47.0.1).

Direct tunnels (plan «прямі тунелі», PR 4): beside all that, the same tunnel on EVERY station (the group's PC or a
member's) has the station's own address on a second network (10.64.0.0/12, direct_address) and its cameras as its own
peers (direct_tunnels): camera ↔ station with nobody in between. The tunnel always listens on 51847. Which cameras are
in that list, and the use of the direct path for a flight, come with the camera's station list (PR 7).
"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import gui_offload
import job_faults
from PySide6.QtCore import Property, QMetaObject, QObject, Qt, QTimer, Signal, Slot
from json_store import read_json, write_json_atomic

NETWORK = ipaddress.ip_network("10.47.0.0/16")
HUB_IP = "10.47.0.1"
# The outside check's own peer on the hub (hub_probe): its key lives only on this station; the camera range stops
# below it. It is only ever used for one handshake from a TURN relay, never for traffic.
PROBE_IP = "10.47.255.254"
PROBE_KEY = "station/wg-probe-key"
TURN_REUSE_S = 480  # TURN credentials (10 min) asked again after this
NO_TURN_AGAIN_S = 600  # the rendezvous has no TURN key: asked again after this
# The relay (turn_relay.py, owner 2026-12-11 «А»): a camera that published its place but has not met the hub for
# RELAY_AFTER_S is reached through a Cloudflare TURN relay; while one is being decided the rendezvous is looked at
# every RELAY_LOOK_MS. A relay that carried nothing for RELAY_IDLE_S while its camera stays silent is renewed.
RELAY_AFTER_S = 10
RELAY_LOOK_MS = 5000
RELAY_IDLE_S = 60
TURN_HELP_URL = "https://github.com/Uhilyant-gg/fpv-uhyliant-updates/blob/main/tools/meet_worker/README_UA.md"
NO_TURN_TEXT = (
    "Прямого шляху до камери немає, а запасний сервер не налаштований. Один крок власника — «Налаштування"
    " сервера» → «Як поставити ключ»."
)
STATION_PREFIX = "station:"  # the hub's peers that are member stations (not cameras)
# A WireGuard group's lobby (owner, 2026-12-07): whoever has the invitation code enters the hub with the lobby's key
# (made from the code's secret, invite_code.lobby_keys) at this address, outside 10.47.0.0/16: the cameras and the
# member stations drop anything from it (their hub allows only 10.47.0.0/16), so it reaches only this PC, where the
# group server answers only the join request (group_server).
LOBBY_IP = "10.46.0.2"
PORT = 51847
TUNNEL = "uhhub"
SPARE_PORTS = 7  # another station behind the same router holds 51847 outside: 51848…51854 are asked for
KEEPALIVE_S = 15
NET_EVERY_MS = 1000  # this PC's network looked at (LAN address, IPv6, gateway): a change = it moved
LOST_LOOK_MS = 1000  # every camera's agent looked at (no packet): a camera that just went silent is looked for at once
HEARTBEAT_MS = 1000  # a small packet to each camera through the tunnel (uhwg: «lost» after 3 s without them)
HEARTBEAT_PORT = 9  # discard: nothing listens on the camera, the packet only counts as received
KEY = re.compile(r"^[A-Za-z0-9+/]{43}=$")
ENDPOINT = re.compile(r"(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:.]+\]):\d{1,5}")
REACH_EVERY_S = 600
TASK = "FPV Uhyliant WireGuard"
APPLY_WAIT_S = 30

# WireGuard for Windows: the official signed installer; anything not signed by WireGuard LLC is refused.
WG_VERSION = "0.5.3"
INSTALLER_URL = f"https://download.wireguard.com/windows-client/wireguard-amd64-{WG_VERSION}.msi"
SIGNER = "WIREGUARD LLC"


def request_mark(text: str) -> str:
    """The tunnel's own addresses a list asks for, as the task writes them (WindowsHub.mark)."""
    address, own = "10.47.0.1", ""
    for line in str(text).splitlines():
        parts = line.split()
        if parts[:1] == ["hub"] and len(parts) == 4:
            address = parts[3]
        elif parts[:1] == ["join"]:
            address = "10.46.0.2"
        elif parts[:1] == ["self"] and len(parts) == 2:
            own = parts[1]
    return f"{address} {own}".strip()


def valid_key(value) -> bool:
    return bool(KEY.fullmatch(str(value or "").strip()))


def _no_window():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


# --- the cameras' addresses on the hub (public data only) --------------------------------------------------------
class PeerBook:
    """camera id -> {key, ip}: the cameras' public keys and their tunnel addresses, kept in a small JSON file."""

    def __init__(self, path: Path | None):
        self._path = Path(path) if path else None
        self._peers: dict[str, dict] = {}
        self._lock = threading.Lock()
        if self._path is not None and self._path.is_file():
            data = read_json(self._path, {})
            for camera_id, peer in (data.get("peers") or {}).items() if isinstance(data, dict) else ():
                if isinstance(peer, dict) and valid_key(peer.get("key")) and self._ours(peer.get("ip")):
                    self._peers[str(camera_id)] = {"key": peer["key"], "ip": peer["ip"]}
                    if isinstance(peer.get("meet"), str):
                        self._peers[str(camera_id)]["meet"] = peer["meet"][:32]

    @staticmethod
    def _ours(ip) -> bool:
        try:
            address = ipaddress.ip_address(str(ip))
        except ValueError:
            return False
        return address in NETWORK and str(address) != HUB_IP and address != NETWORK.network_address

    def _save(self):
        if self._path is None:
            return
        write_json_atomic(self._path, {"peers": self._peers}, ensure_ascii=False, indent=1)

    def items(self) -> dict:
        with self._lock:
            return {k: dict(v) for k, v in self._peers.items()}

    def address_of(self, camera_id) -> str:
        with self._lock:
            return (self._peers.get(str(camera_id)) or {}).get("ip", "")

    def put(self, camera_id, key, station=False, meet=None) -> str:
        """The camera's tunnel address (a new one only the first time); its key replaces an older one. A key another
        camera already has is refused (ValueError): two records of one camera are sorted out elsewhere. Member
        stations get 10.47.0.2…255, cameras 10.47.1.0 on. ``meet``: the hub's rendezvous id seen in the camera's
        config just now ("" none; None = not looked at: the note stays)."""
        key = str(key or "").strip()
        if not valid_key(key):
            raise ValueError("bad key")
        camera_id = str(camera_id)
        with self._lock:
            for other, peer in self._peers.items():
                if other != camera_id and peer["key"] == key:
                    raise ValueError("key of another camera")
            peer = self._peers.get(camera_id)
            before = dict(peer) if peer else None
            if peer is None:
                used = {p["ip"] for p in self._peers.values()}
                span = range(2, 256) if station else range(256, NETWORK.num_addresses - 2)  # PROBE_IP kept free
                ip = next(
                    (str(NETWORK.network_address + n) for n in span if str(NETWORK.network_address + n) not in used), ""
                )
                if not ip:
                    raise ValueError("no free address")
                peer = self._peers[camera_id] = {"key": key, "ip": ip}
            if peer["key"] != key:
                peer.pop("meet", None)  # another key = a camera flashed anew: what it holds is not known
            peer["key"] = key
            if meet is not None:
                peer["meet"] = str(meet)[:32]
            if peer != before:
                self._save()
            return peer["ip"]

    def set(self, camera_id, key, ip):
        """A member station's note of its camera's address on the group's hub (the server gave it)."""
        if not valid_key(key) or not self._ours(ip):
            raise ValueError("bad peer")
        with self._lock:
            self._peers[str(camera_id)] = {"key": str(key).strip(), "ip": str(ip)}
            self._save()

    def remove(self, camera_id) -> bool:
        with self._lock:
            gone = self._peers.pop(str(camera_id), None) is not None
            if gone:
                self._save()
            return gone

    def put_back(self, peers):
        """Records removed just now (name -> record, as ``items`` gave them) as they were; a place taken since stays."""
        with self._lock:
            for name, peer in peers.items():
                taken = {v for p in self._peers.values() for v in (p["key"], p["ip"])}
                if name not in self._peers and not taken & {peer["key"], peer["ip"]}:
                    self._peers[name] = dict(peer)
            self._save()

    def request_text(self, lobby="", hints=None) -> str:
        """What the SYSTEM task reads: one «peer <public key> <address> [<endpoint>]» line per camera (and member
        station), and the group's lobby key (a WireGuard group) last. An endpoint (camera id -> address from the
        rendezvous, meet.py) makes the hub send toward a camera that does not answer, so both NATs open at once."""
        hints = hints or {}
        with self._lock:
            lines = []
            for camera_id, p in self._peers.items():
                hint = str(hints.get(camera_id) or "")
                lines.append(f"peer {p['key']} {p['ip']}" + (f" {hint}" if ENDPOINT.fullmatch(hint) else "") + "\n")
            text = "".join(lines)
            keys = {p["key"] for p in self._peers.values()}
        if valid_key(lobby) and lobby not in keys:
            text += f"lobby {lobby}\n"
        return text


# --- what the camera is told (uhwg set on our firmware) ----------------------------------------------------------
MEET_KEYS = ("listen=", "meet=", "meet_hub=")
# What a camera takes from the tunnel (audit 2026-12-18): the hub PC and the group's stations (10.47.0.1…255), never
# another camera (10.47.1.0 on). The hub lets every peer send only from its own address (APPLY_SCRIPT: /32), so a
# drone that fell into other hands, until it is marked «Втрачено», cannot knock on the other drones through the hub.
CAMERA_ALLOWED = "10.47.0.0/24"


def camera_config(address: str, hub_key: str, endpoints, meet_url: str = "", meet_hub: str = "") -> str:
    """The camera's uhwg config. Raises ValueError for anything that is not a plain address/key. With the rendezvous
    (meet.py) the camera gets its fixed port and where to look for the hub (uhwg in our firmware since v0.2.4; an
    older uhwg refuses these keys: ``plain_config`` is written there instead). ``meet_hub``: the hub's id there (its
    secret one, meet.hub_id_for; none given = the older public one)."""
    if not valid_key(hub_key):
        raise ValueError("bad hub key")
    if not PeerBook._ours(address):
        raise ValueError("bad address")
    lines = [f"address={address}/{NETWORK.prefixlen}", f"allowed={CAMERA_ALLOWED}", f"hub_key={hub_key}"]
    for endpoint in endpoints or ():
        if not ENDPOINT.fullmatch(str(endpoint)):
            raise ValueError("bad endpoint")
        lines.append(f"endpoint={endpoint}")
    if len(lines) == 3:
        raise ValueError("no endpoint")
    lines.append(f"keepalive={KEEPALIVE_S}")
    if meet_url:
        import meet

        if not meet.URL.fullmatch(meet_url) or (meet_hub and not meet.ID.fullmatch(meet_hub)):
            raise ValueError("bad meet")
        lines += [f"listen={meet.CAMERA_PORT}", f"meet={meet_url}", f"meet_hub={meet_hub or meet.id_for(hub_key)}"]
    return "\n".join(lines) + "\n"


def meet_hub_in(config) -> str:
    """The hub's rendezvous id a camera's config holds ("" none)."""
    for line in str(config or "").splitlines():
        if line.strip().startswith("meet_hub="):
            return line.strip()[len("meet_hub=") :][:32]
    return ""


def plain_config(config: str) -> str:
    """The same config without the rendezvous keys (for a camera whose uhwg does not know them)."""
    return "".join(line + "\n" for line in str(config).splitlines() if line and not line.startswith(MEET_KEYS))


def station_address(ip) -> bool:
    """A member station's address on the hub: 10.47.0.2…255."""
    try:
        address = ipaddress.ip_address(str(ip))
    except ValueError:
        return False
    return address in ipaddress.ip_network("10.47.0.0/24") and int(address) & 0xFF >= 2


def client_request(hub_key, endpoint, address) -> str:
    """A member station's request to its SYSTEM task: one «hub <hub key> <endpoint> <own address>» line."""
    if not valid_key(hub_key) or not ENDPOINT.fullmatch(str(endpoint)) or not station_address(address):
        raise ValueError("bad hub")
    return f"hub {hub_key} {endpoint} {address}\n"


def lobby_request(lobby_private, hub_key, endpoint) -> str:
    """A station entering a WireGuard group's lobby: one «join <lobby private key> <hub key> <endpoint>» line. The
    lobby's key is no secret beyond the invitation code (whoever has the code may enter the lobby)."""
    if not valid_key(lobby_private) or not valid_key(hub_key) or not ENDPOINT.fullmatch(str(endpoint)):
        raise ValueError("bad lobby")
    return f"join {lobby_private} {hub_key} {endpoint}\n"


# What uhwg reads from wg.conf at every try (endpoints(), value meet / meet_hub): a change of only these needs no
# restart of the link. Owner's drone 2026-12-11 (2.1.19, Starlink): the station rewrote the camera's config at every
# start (only its LAN address known before the first reach check, then the full list) and after a PC network change,
# and each `uhwg restart` dropped the tunnel the video goes over: 5–10 s without video and telemetry right after
# «Почати політ», once more in flight.
LIVE_KEYS = ("endpoint=", "meet=", "meet_hub=")
# «allowed» is taken at the link's start, but narrowing it (CAMERA_ALLOWED, audit 2026-12-18) is never worth dropping
# the link the video goes over: it is written and takes effect when the camera next starts its link by itself.
LAZY_KEYS = ("allowed=",)


def restart_needed(current: str, config: str) -> bool:
    """Does writing ``config`` over the camera's ``current`` one need the link restarted? Only when a key uhwg takes
    at the link's start (address, hub_key, keepalive, listen) differs, or there was no config."""

    def fixed(text):
        return sorted(
            x.strip()
            for x in str(text or "").splitlines()
            if x.strip() and not x.strip().startswith(LIVE_KEYS + LAZY_KEYS)
        )

    return not str(current or "").strip() or fixed(current) != fixed(config)


def set_command(config: str, restart: bool = True) -> str:
    """Camera command: keep the config and (``restart``) restart the link (each line is checked again on the
    camera). Without the restart uhwg uses the new hub addresses the next time it looks for the hub."""
    lines = [line for line in str(config).splitlines() if line]
    if not lines or any("'" in line or "\\" in line for line in lines):
        raise ValueError("bad config")
    quoted = " ".join(f"'{line}'" for line in lines)
    command = f"printf '%s\\n' {quoted} | /usr/bin/uhwg set"
    return command + " && /usr/bin/uhwg restart" if restart else command


PUBKEY_COMMAND = "/usr/bin/uhwg pubkey"
CAMERA_CONFIG = "/etc/uhyliant/wg.conf"
STATUS_COMMAND = "/usr/bin/uhwg status"


def parse_status(text) -> dict:
    """uhwg status: {pub, address, state: none/down/up, endpoint, handshake (s, -1 never), rx, tx}."""
    out = {}
    for line in str(text or "").splitlines():
        key, sep, value = line.partition("=")
        if sep and key in ("pub", "address", "state", "endpoint", "handshake", "rx", "tx"):
            out[key] = value.strip()
    for key in ("handshake", "rx", "tx"):
        try:
            out[key] = int(out[key])
        except (KeyError, ValueError):
            out.pop(key, None)
    return out


# --- can the drones reach this PC from the internet? -------------------------------------------------------------
# Owner, 2026-12-10: no guesses. The router's port is opened by the station itself (UPnP, then PCP, then NAT-PMP:
# station_reach.PortOpener) and then CHECKED FROM OUTSIDE (hub_probe: a TURN relay sends one real WireGuard handshake
# to this PC's public address; only the hub answers it). One short line in plain words; what to do (forwarding the
# port by hand) only where it can help — never behind a provider's shared address (Starlink/SIM).
REACH_TEXT = {
    "open": "Перевірено ззовні: дрони з’єднуються з цим ПК через інтернет.",
    "public": "ПК має білу адресу — дрони з’єднаються через інтернет (ззовні ще не перевірено).",
    "upnp": "Роутер сам відкрив порт — дрони з’єднаються через інтернет (ззовні ще не перевірено).",
    "closed": "Роутер не пропускає дрони з інтернету до цього ПК.",
    "closed-mapped": "Роутер відкрив порт, але ззовні він закритий: мабуть, перед ним ще один роутер (модем провайдера).",
    "closed-public": "З інтернету до цього ПК не доходить: його закриває брандмауер.",
    "manual": "Роутер не відкрив порт сам, а перевірити ззовні не вдалося.",
    "ipv6": "Дрони з’єднуються з цим ПК через IPv6.",
    "cgnat": "Інтернет Starlink чи SIM: з інтернету до цього ПК не дістатися.",
    "double-nat": "Два роутери один за одним (модем провайдера й ваш роутер): порт відкрито лише на ближньому.",
    "no-internet": "На цьому ПК немає інтернету.",
}
REACH_OK = ("open", "public", "upnp", "ipv6")
# States whose cure is forwarding the port by hand (never «cgnat»: a shared address cannot be forwarded).
FORWARD_HELP = ("closed", "closed-mapped", "manual", "double-nat")
CGNAT_HELP = (
    "Порт тут відкрити не можна: адресу ділять з іншими абонентами. Що допоможе: інтернет з білою IPv4 або з IPv6"
    " (спитайте провайдера), або зробити сервером групи інший ПК. Якщо на ПК увімкнено VPN — вимкніть його."
    " Польоти в локальній мережі працюють."
)
# With the rendezvous (meet.py) a CGNAT hub may still meet its cameras directly when both NATs let it (no relay yet).
CGNAT_MEET_TEXT = "Інтернет Starlink чи SIM: камери знаходять ПК самі, але пряме з’єднання вдається" " не завжди."
LEASE_S = 3600  # the router's mapping, renewed at every check (≤ 10 min apart)
CHECK_OK_S = 600  # an open port is checked again this often
CHECK_BAD_S = 45  # not open: looked at again soon, so a port forwarded by hand turns green by itself


def forward_steps(port, lan, gateway) -> list:
    """How to forward the hub's port by hand (station_reach.forward_steps: the same for the video port)."""
    import station_reach

    return station_reach.forward_steps(port, lan, gateway)


def reachability(port, opener, public_ip, lan_ip, ipv6=lambda: "", probe=None, gateway="") -> dict:
    """{state, ok, message, endpoints, verified, map, help…}: how a drone reaches this hub (endpoints in the order the
    camera tries them: public IPv4, IPv6, then the LAN address for flights at home).

    ``opener``: station_reach.PortOpener (UPnP / PCP / NAT-PMP) or None; ``probe(ip, port)``: True (the hub answered
    from outside), False (nothing came back), None (no way to check from outside)."""
    import station_reach

    seen, lan = public_ip() or "", lan_ip() or ""
    v6 = ""
    try:
        v6 = ipv6() or ""
    except OSError:
        v6 = ""
    v4, ext_port, mapped, verified, router = "", int(port), None, None, ""
    if not seen:
        state = "no-internet"
    elif lan and lan == seen:
        state, v4 = "public", seen
    else:
        router = opener.router_ip() if opener is not None else ""
        blocked = station_reach.router_state(router, seen)
        if blocked:
            state = "double-nat" if blocked == "double-nat" else "cgnat"
        else:
            result = opener.open(port, LEASE_S) if opener is not None and lan else {"ok": False}
            if result.get("ok"):
                mapped = {"method": result["method"], "externalPort": int(result.get("externalPort") or port)}
                ext_port = mapped["externalPort"]
            state, v4 = ("upnp" if mapped else "manual"), seen
    if v4 and probe is not None:
        try:
            verified = probe(v4, ext_port)
        except Exception:  # noqa: BLE001 - an outside check that broke is «not checked»
            verified = None
        if verified is True:
            state = "open"
        elif verified is False:
            state = "closed-public" if state == "public" else ("closed-mapped" if mapped else "closed")
    if state not in REACH_OK and v6:
        state = "ipv6"
    endpoints = []
    if v4:
        endpoints.append(f"{v4}:{ext_port}")
    if v6:
        endpoints.append(f"[{v6}]:{port}")
    if lan:
        endpoints.append(f"{lan}:{port}")
    steps = forward_steps(port, lan, gateway) if state in FORWARD_HELP else []
    if state == "double-nat":
        steps.insert(3, "На модемі провайдера теж перешліть цей порт на ваш роутер або переведіть модем у режим моста.")
    if state == "manual":
        steps.append("Якщо інтернет через Starlink або SIM — порт відкрити не вийде, потрібна біла адреса або IPv6.")
    return {
        "state": state,
        "ok": state in REACH_OK,
        "message": REACH_TEXT[state],
        "endpoints": endpoints,
        "verified": verified,
        "method": (mapped or {}).get("method", ""),
        "map": mapped,
        "port": int(port),
        "externalPort": ext_port,
        "publicIp": seen,
        "routerIp": router,
        "ipv6": v6,
        "lan": lan,
        "gateway": gateway,
        "steps": steps,
        "cgnatHelp": CGNAT_HELP if state == "cgnat" else "",
    }


# --- the hub itself -----------------------------------------------------------------------------------------------
ELEVATED_SCRIPT = r"""
param([string]$Msi, [string]$UserSid, [string]$Apply, [string]$ApplySha, [string]$Version, [string]$Renew)
$ErrorActionPreference = 'Stop'
# A local or domain account (S-1-5-21-…) or a work/school one (Microsoft Entra: S-1-12-1-…).
if ($UserSid -notmatch '^S-1-(5-21|12-1)-[0-9-]+$') { exit 14 }
# Looked at before anything is changed (Get-Look has no side effects: its tests run it). A link in the tunnel's
# folders stops the setup (17). The key's folder made by somebody who is not an administrator, with a key in it: that
# key cannot be relied on, and a new one means every camera of this PC is prepared again, so nothing is done (18) until
# the pilot asks for it again (-Renew 1). Everybody of this PC who was let in before stays let in (a second Windows
# account), when the list is one that administrators made.
#region look
function Get-Look([string]$Data, [string]$UserSid, [string]$Renew, [string[]]$Trusted) {
  $person = '^S-1-(5-21|12-1)-[0-9-]+$'
  $root = Join-Path $Data 'FPV-Uhyliant'
  $base = Join-Path $root 'wireguard'
  $hub = Join-Path $base 'hub'
  $req = Join-Path $base 'request'
  $look = @{ code = 0; fresh = $false; renewed = $false; users = @($UserSid) }
  foreach ($d in @($root, $base, $hub, (Join-Path $base 'state'), $req)) {
    if (Test-Path -LiteralPath $d) {
      $a = [System.IO.File]::GetAttributes($d)
      if (-not ($a -band [System.IO.FileAttributes]::Directory) -or ($a -band [System.IO.FileAttributes]::ReparsePoint)) { $look.code = 17; return $look }
    }
  }
  $owner = { param($p) [System.IO.Directory]::GetAccessControl($p, [System.Security.AccessControl.AccessControlSections]::Owner).GetOwner([System.Security.Principal.SecurityIdentifier]).Value }
  if ((Test-Path -LiteralPath $hub) -and ($Trusted -notcontains (& $owner $hub))) {
    $look.fresh = $true
    if (Test-Path -LiteralPath (Join-Path $hub 'hub.key')) {
      if ($Renew -ne '1') { $look.code = 18; return $look }
      $look.renewed = $true
    }
  }
  if ((Test-Path -LiteralPath $req) -and ($Trusted -contains (& $owner $req))) {
    $rules = [System.IO.Directory]::GetAccessControl($req, [System.Security.AccessControl.AccessControlSections]::Access).GetAccessRules($true, $false, [System.Security.Principal.SecurityIdentifier])
    foreach ($r in $rules) {
      $s = $r.IdentityReference.Value
      if ($r.AccessControlType -eq 'Allow' -and $s -match $person -and $look.users -notcontains $s -and $look.users.Count -lt 8) { $look.users += $s }
    }
  }
  return $look
}
#endregion look
$look = Get-Look $env:ProgramData $UserSid $Renew @('S-1-5-18', 'S-1-5-32-544')
if ($look.code) { exit $look.code }
$fresh = $look.fresh
$renewed = $look.renewed
$users = $look.users
$root = Join-Path $env:ProgramData 'FPV-Uhyliant'
$base = Join-Path $root 'wireguard'
$hub = Join-Path $base 'hub'
$st = Join-Path $base 'state'
$req = Join-Path $base 'request'
if ($Msi) {
  # Copied where only administrators can write and its WireGuard signature checked THERE: the file in the user's temp
  # could have been swapped after the station's own check.
  $safe = Join-Path $env:ProgramFiles 'FPV-Uhyliant WireGuard'
  New-Item -ItemType Directory -Force -Path $safe | Out-Null
  $local = Join-Path $safe 'wireguard-installer.msi'
  Copy-Item -LiteralPath $Msi -Destination $local -Force
  $sig = Get-AuthenticodeSignature -LiteralPath $local
  if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'WireGuard') { Remove-Item -LiteralPath $local -Force; exit 16 }
  $p = Start-Process msiexec -ArgumentList @('/i', "`"$local`"", '/qn', '/norestart', 'DO_NOT_LAUNCH=1') -Wait -PassThru
  Remove-Item -LiteralPath $local -Force -ErrorAction SilentlyContinue
  if ($p.ExitCode -ne 0 -and $p.ExitCode -ne 3010) { exit 10 }
}
$wg = Join-Path $env:ProgramFiles 'WireGuard\wg.exe'
if (-not (Test-Path -LiteralPath $wg)) { exit 11 }
# The tunnel's folders. «hub»: the private key, SYSTEM and administrators only. «state»: what the task says (the public
# key, its answer), written by SYSTEM, read by the pilot. «request»: the only one the pilot writes (public data only,
# every line checked by the task). Rights and the owner are set whole, never added to what was there.
function Set-Rights([string]$Path, [string]$Extra) {
  $acl = New-Object System.Security.AccessControl.DirectorySecurity
  $acl.SetSecurityDescriptorSddlForm('O:BAG:SYD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)' + $Extra, [System.Security.AccessControl.AccessControlSections]'Owner, Group, Access')
  [System.IO.Directory]::SetAccessControl($Path, $acl)
}
function Clear-Folder([string]$Path, [string[]]$Keep) {
  foreach ($e in [System.IO.Directory]::GetFileSystemEntries($Path)) {
    if ($Keep -contains [System.IO.Path]::GetFileName($e)) { continue }
    $a = [System.IO.File]::GetAttributes($e)
    if ($a -band [System.IO.FileAttributes]::Directory) {
      if (-not ($a -band [System.IO.FileAttributes]::ReparsePoint)) { Clear-Folder $e @() }
      [System.IO.Directory]::Delete($e)
    } else {
      [System.IO.File]::SetAttributes($e, [System.IO.FileAttributes]::Normal)
      [System.IO.File]::Delete($e)
    }
  }
}
$read = -join ($users | ForEach-Object { "(A;OICI;0x1200a9;;;$_)" })
$write = -join ($users | ForEach-Object { "(A;OICI;0x1301bf;;;$_)" })
foreach ($d in @($root, $base, $hub, $st, $req)) {
  if (Test-Path -LiteralPath $d) {
    $a = [System.IO.File]::GetAttributes($d)
    if (-not ($a -band [System.IO.FileAttributes]::Directory) -or ($a -band [System.IO.FileAttributes]::ReparsePoint)) { exit 17 }
  } else {
    New-Item -ItemType Directory -Path $d | Out-Null
  }
  if ($d -eq $hub) { Set-Rights $d '' }
  elseif ($d -eq $req) { Set-Rights $d $write }
  else { Set-Rights $d $read }
}
if ($fresh) { Clear-Folder $hub @() }
Clear-Folder $st @()
# «request» keeps only the pilot's list, and only as a plain file; what the task used to write there is gone.
Clear-Folder $req @('peers.txt')
$list = Join-Path $req 'peers.txt'
if ((Test-Path -LiteralPath $list) -and ([System.IO.File]::GetAttributes($list) -band ([System.IO.FileAttributes]::ReparsePoint -bor [System.IO.FileAttributes]::Directory))) { Clear-Folder $req @() }
# What is left inside takes the folder's rights and nothing else.
foreach ($d in @($hub, $req)) {
  foreach ($e in [System.IO.Directory]::GetFiles($d)) { & icacls $e /setowner '*S-1-5-32-544' /L /q | Out-Null; & icacls $e /reset /L /q | Out-Null }
}
$key = Join-Path $hub 'hub.key'
if (-not (Test-Path -LiteralPath $key)) { & $wg genkey | Set-Content -NoNewline -Encoding ascii -LiteralPath $key }
(Get-Content -Raw -LiteralPath $key).Trim() | & $wg pubkey | Set-Content -Encoding ascii -LiteralPath (Join-Path $st 'hub.pub')
# The task's script lives where only administrators can change it.
$prog = Join-Path $env:ProgramFiles 'FPV-Uhyliant WireGuard'
New-Item -ItemType Directory -Force -Path $prog | Out-Null
# The task's script is taken as bytes ONCE, checked against the hash the station sent in the elevated command itself.
$bytes = [IO.File]::ReadAllBytes($Apply)
if ((Get-FileHash -InputStream (New-Object IO.MemoryStream (,$bytes)) -Algorithm SHA256).Hash -ne $ApplySha) { exit 15 }
[IO.File]::WriteAllBytes((Join-Path $prog 'apply.ps1'), $bytes)
Get-NetFirewallRule -DisplayName 'FPV Uhyliant WireGuard' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName 'FPV Uhyliant WireGuard' -Direction Inbound -Protocol UDP -LocalPort 51847 -Action Allow -Profile Any | Out-Null
# The group server's own port (TCP 47600) is the task's to open and close: only while this PC is a group's hub.
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + (Join-Path $prog 'apply.ps1') + '"')
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
Register-ScheduledTask -TaskName 'FPV Uhyliant WireGuard' -Action $action -Settings $settings -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
# The pilot may start the task (nothing else): it only applies the public keys the station wrote.
$sched = New-Object -ComObject Schedule.Service
$sched.Connect()
$sched.GetFolder('\').GetTask('FPV Uhyliant WireGuard').SetSecurityDescriptor('D:(A;;FA;;;SY)(A;;FA;;;BA)' + (-join ($users | ForEach-Object { "(A;;GRGX;;;$_)" })), 0)
& powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $prog 'apply.ps1')
$state = Get-Content -Raw -LiteralPath (Join-Path $st 'state.txt') -ErrorAction SilentlyContinue
if ($state -notlike 'ok*') { exit 12 }
Set-Content -Encoding ascii -LiteralPath (Join-Path $st 'version.txt') -Value $Version
# 19: done, and this PC's key is a new one (asked for with -Renew).
if ($renewed) { exit 19 }
exit 0
"""

# Runs as SYSTEM (the task). Reads only the lines below from «request\peers.txt»; anything else stops it:
#   peer <key> <10.47.x.y> [<endpoint>]   the hub's peers (cameras, member stations)       } this PC is a hub
#   lobby <key>                           the group's lobby                                }
#   hub <key> <endpoint> <10.47.0.n>      a member station: a client of the group's hub
#   join <lobby private key> <hub key> <endpoint>   a station entering a group's lobby (nothing else with it)
#   self <10.64…71.x.y>                   this station's own address on the direct network (10.64.0.0/12)
#   cam <key> <10.72…79.x.y> [<endpoint>] a camera as this PC's own peer (direct tunnels), beside the hub's
#   id <16 hex>                           a number used once: it only makes this list unlike the one before
# The tunnel always listens on 51847. A changed own address (hub ↔ member, the direct one) re-creates the tunnel; the
# hub forwards between its peers (camera ↔ member station). The answer ends with the SHA-256 of the list it was
# made from, so the station knows the answer is to what it wrote. Get-Plan has no side effects (its tests run it).
APPLY_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
#region plan
function Get-Plan([string[]]$Lines, [string]$Key) {
  $peers = @()
  $cams = @()
  $seen = @{}
  $client = $null
  $lobby = $null
  $self = $null
  $join = $false
  foreach ($line in $Lines) {
    if (-not $line.Trim()) { continue }
    if ($line -match '^id [0-9a-f]{16}$') { continue }
    if ($line -match '^join (?<p>[A-Za-z0-9+/]{43}=) (?<k>[A-Za-z0-9+/]{43}=) (?<e>(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:]+\]):\d{1,5})$') {
      if ($client -or $peers.Count -or $lobby -or $self -or $cams.Count) { throw 'mixed lines' }
      $client = @($Matches['k'], $Matches['e'], '10.46.0.2')
      $Key = $Matches['p']
      $join = $true
      continue
    }
    if ($line -match '^lobby (?<k>[A-Za-z0-9+/]{43}=)$') {
      if ($client -or $lobby) { throw 'mixed lines' }
      $lobby = $Matches['k']
      continue
    }
    if ($line -match '^hub (?<k>[A-Za-z0-9+/]{43}=) (?<e>(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:]+\]):\d{1,5}) 10\.47\.0\.(?<c>\d{1,3})$') {
      if ($client -or $peers.Count -or $lobby) { throw 'mixed lines' }
      $c = [int]$Matches['c']
      if ($c -lt 2 -or $c -gt 255) { throw 'bad address' }
      if ($seen.ContainsKey($Matches['k'])) { throw 'same key twice' }
      $seen[$Matches['k']] = 1
      $client = @($Matches['k'], $Matches['e'], "10.47.0.$c")
      continue
    }
    if ($line -match '^self 10\.(?<a>\d{1,3})\.(?<b>\d{1,3})\.(?<c>\d{1,3})$') {
      if ($self -or $join) { throw 'mixed lines' }
      $a = [int]$Matches['a']; $b = [int]$Matches['b']; $c = [int]$Matches['c']
      if ($a -lt 64 -or $a -gt 71 -or $b -gt 255 -or $c -gt 255 -or ($a -eq 64 -and $b -eq 0 -and $c -eq 0)) { throw 'bad address' }
      $self = "10.$a.$b.$c"
      continue
    }
    if ($line -match '^cam (?<k>[A-Za-z0-9+/]{43}=) 10\.(?<a>\d{1,3})\.(?<b>\d{1,3})\.(?<c>\d{1,3})( (?<e>(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:]+\]):\d{1,5}))?$') {
      if ($join) { throw 'mixed lines' }
      $a = [int]$Matches['a']; $b = [int]$Matches['b']; $c = [int]$Matches['c']
      if ($a -lt 72 -or $a -gt 79 -or $b -gt 255 -or $c -gt 255 -or ($a -eq 79 -and $b -eq 255 -and $c -eq 255)) { throw 'bad address' }
      if ($seen.ContainsKey($Matches['k'])) { throw 'same key twice' }
      $seen[$Matches['k']] = 1
      $cams += , @($Matches['k'], "10.$a.$b.$c", $Matches['e'])
      continue
    }
    if ($client) { throw 'mixed lines' }
    if ($line -notmatch '^peer ([A-Za-z0-9+/]{43}=) 10\.47\.(\d{1,3})\.(\d{1,3})( (?<e>(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:]+\]):\d{1,5}))?$') { throw 'bad line' }
    $a = [int]$Matches[2]; $b = [int]$Matches[3]
    if ($a -gt 255 -or $b -gt 255 -or ($a -eq 0 -and $b -lt 2)) { throw 'bad address' }
    if ($seen.ContainsKey($Matches[1])) { throw 'same key twice' }
    $seen[$Matches[1]] = 1
    $peers += , @($Matches[1], "10.47.$a.$b", $Matches['e'])
  }
  if ($cams.Count -and -not $self) { throw 'cam without self' }
  $bits = 16
  $listen = "ListenPort = 51847`r`n"
  if ($client) {
    $address = $client[2]
    $allowed = '10.47.0.0/16'
    if ($join) { $allowed = '10.47.0.1/32'; $bits = 32; $listen = '' }
    $wgconf = "[Interface]`r`nPrivateKey = $Key`r`n$listen`r`n[Peer]`r`nPublicKey = $($client[0])`r`nEndpoint = $($client[1])`r`nAllowedIPs = $allowed`r`nPersistentKeepalive = 25`r`n"
  } else {
    $address = '10.47.0.1'
    $wgconf = "[Interface]`r`nPrivateKey = $Key`r`n$listen"
    foreach ($p in $peers) {
      $wgconf += "`r`n[Peer]`r`nPublicKey = $($p[0])`r`nAllowedIPs = $($p[1])/32`r`n"
      # The rendezvous' address of a camera that does not answer: the hub sends toward it (punching both NATs).
      if ($p[2]) { $wgconf += "Endpoint = $($p[2])`r`nPersistentKeepalive = 15`r`n" }
    }
    if ($lobby) {
      if ($seen.ContainsKey($lobby)) { throw 'same key twice' }
      $wgconf += "`r`n[Peer]`r`nPublicKey = $lobby`r`nAllowedIPs = 10.46.0.2/32`r`n"
    }
  }
  # This station's own cameras: each takes and sends only its own address.
  foreach ($p in $cams) {
    $wgconf += "`r`n[Peer]`r`nPublicKey = $($p[0])`r`nAllowedIPs = $($p[1])/32`r`n"
    if ($p[2]) { $wgconf += "Endpoint = $($p[2])`r`nPersistentKeepalive = 15`r`n" }
  }
  # The direct network is the interface's own prefix: syncconf changes peers but adds no Windows route.
  $addresses = "$address/$bits"
  if ($self) { $addresses += ", $self/12" }
  $full = $wgconf.Replace("PrivateKey = $Key`r`n", "PrivateKey = $Key`r`nAddress = $addresses`r`n")
  return @{ full = $full; strip = $wgconf; mark = ("$address $self").Trim(); hub = (-not $client); count = ($peers.Count + $cams.Count) }
}
#endregion plan
$base = Join-Path $env:ProgramData 'FPV-Uhyliant\wireguard'
$hub = Join-Path $base 'hub'
$st = Join-Path $base 'state'
$req = Join-Path $base 'request'
foreach ($d in @($base, $hub, $st, $req)) {
  if ([System.IO.File]::GetAttributes($d) -band [System.IO.FileAttributes]::ReparsePoint) { exit 1 }
}
$state = Join-Path $st 'state.txt'
$sum = ''
try {
  $key = (Get-Content -Raw -LiteralPath (Join-Path $hub 'hub.key')).Trim()
  $file = Join-Path $req 'peers.txt'
  $bytes = New-Object byte[] 0
  if (Test-Path -LiteralPath $file) {
    if ([System.IO.File]::GetAttributes($file) -band ([System.IO.FileAttributes]::ReparsePoint -bor [System.IO.FileAttributes]::Directory)) { throw 'bad list' }
    if ((Get-Item -LiteralPath $file).Length -gt 262144) { throw 'bad list' }
    $bytes = [System.IO.File]::ReadAllBytes($file)
  }
  $sum = ' ' + [System.BitConverter]::ToString([System.Security.Cryptography.SHA256]::Create().ComputeHash($bytes)).Replace('-', '').ToLower()
  $lines = @([System.Text.Encoding]::ASCII.GetString($bytes) -split "`r?`n" | Select-Object -First 2000)
  $plan = Get-Plan $lines $key
  $conf = Join-Path $hub 'uhhub.conf'
  $strip = Join-Path $hub 'uhhub.wg'
  Set-Content -Encoding ascii -LiteralPath $conf -Value $plan.full
  Set-Content -Encoding ascii -LiteralPath $strip -Value $plan.strip
  $exe = Join-Path $env:ProgramFiles 'WireGuard\wireguard.exe'
  $wg = Join-Path $env:ProgramFiles 'WireGuard\wg.exe'
  $mark = Join-Path $hub 'address.txt'
  $old = '10.47.0.1'
  if (Test-Path -LiteralPath $mark) { $old = (Get-Content -Raw -LiteralPath $mark).Trim() }
  $svc = Get-Service -Name 'WireGuardTunnel$uhhub' -ErrorAction SilentlyContinue
  if ($svc -and $old -ne $plan.mark) {
    & $exe /uninstalltunnelservice uhhub
    for ($i = 0; $i -lt 40; $i++) {
      if (-not (Get-Service -Name 'WireGuardTunnel$uhhub' -ErrorAction SilentlyContinue)) { break }
      Start-Sleep -Milliseconds 500
    }
    $svc = $null
  }
  if (-not $svc) {
    & $exe /installtunnelservice $conf
    for ($i = 0; $i -lt 40; $i++) {
      $s = Get-Service -Name 'WireGuardTunnel$uhhub' -ErrorAction SilentlyContinue
      if ($s -and $s.Status -eq 'Running') { break }
      Start-Sleep -Milliseconds 500
    }
  } else {
    if ($svc.Status -ne 'Running') { Start-Service -Name 'WireGuardTunnel$uhhub' }
    & $wg syncconf uhhub $strip
    if ($LASTEXITCODE -ne 0) { throw 'syncconf failed' }
  }
  Set-Content -Encoding ascii -LiteralPath $mark -Value $plan.mark
  # … and where the station can read it: it never asks, while a drone is flown, for a list that would change it.
  Set-Content -Encoding ascii -LiteralPath (Join-Path $st 'address.txt') -Value $plan.mark
  # A WireGuard group: its server answers the member stations (and the lobby) over the tunnel only, and only while
  # this PC is a hub. The firewall is asked (seconds) only when that changed since the last list.
  $kind = 'member'
  if ($plan.hub) { $kind = 'hub' }
  $kindFile = Join-Path $hub 'kind.txt'
  $was = ''
  if (Test-Path -LiteralPath $kindFile) { $was = (Get-Content -Raw -LiteralPath $kindFile).Trim() }
  if ($was -ne $kind) {
    $rule = Get-NetFirewallRule -DisplayName 'FPV Uhyliant WireGuard group' -ErrorAction SilentlyContinue
    if ($plan.hub) {
      if (-not $rule) { New-NetFirewallRule -DisplayName 'FPV Uhyliant WireGuard group' -Direction Inbound -Protocol TCP -LocalPort 47600 -RemoteAddress 10.46.0.0/15 -Action Allow -Profile Any | Out-Null }
    } elseif ($rule) {
      $rule | Remove-NetFirewallRule
    }
    Set-Content -Encoding ascii -LiteralPath $kindFile -Value $kind
  }
  if ($plan.hub) {
    for ($i = 0; $i -lt 20; $i++) {
      if (Get-NetIPInterface -InterfaceAlias uhhub -AddressFamily IPv4 -ErrorAction SilentlyContinue) { break }
      Start-Sleep -Milliseconds 500
    }
    Set-NetIPInterface -InterfaceAlias uhhub -AddressFamily IPv4 -Forwarding Enabled
  }
  "ok $($plan.count)$sum" | Set-Content -Encoding ascii -LiteralPath $state
} catch {
  ('error ' + ($_.Exception.Message -replace '\s+', ' ') + $sum) | Set-Content -Encoding ascii -LiteralPath $state
}
"""

# The installed scripts' version: an older install (before the group's lobby) is set up again (one «Так»).
SCRIPT_VERSION = hashlib.sha256((ELEVATED_SCRIPT + APPLY_SCRIPT).encode("utf-8")).hexdigest()[:16]

# Hubs set up by these versions work exactly as this one's (a change of the one-time installer's own checks alone goes
# here: counting such a hub «absent» showed «WireGuard ще не налаштовано» over a live tunnel, bench 2.1.51). A hub from
# before the direct tunnels is NOT one of them: its scripts know no end of this PC's own and answer in another folder,
# so it is set up again (one «Так»).
COMPATIBLE_VERSIONS = frozenset({SCRIPT_VERSION})

# The hub is one for the whole PC, and a station writes its list whole: a trial station beside the installed one, with its
# own (empty) book of cameras, took the peer of a flown drone off the tunnel. So a hub that a trial set up says whose it is
# after the version, «<version>-trial-<its data folder>», where only the elevated setup writes; one without it is the
# installed station's (whatever version set it up). Each uses only its own; any other is «of another station».
TRIAL_FOLDER = "FPV-Uhyliant-Trial"  # the data folder of a trial build
TRIAL_MARK = "-trial-"
# A station that flies over the hub says so to the PC's other stations (a file in «request», written every heartbeat):
# a setup from any of them would cut its drone off. Older than FLIGHT_FRESH_S = that station is gone (closed, crashed).
FLIGHT_SIGN = "flying-"
FLIGHT_FRESH_S = 15
FLIGHT_OLD_S = 3600  # … and its file is cleared away
HUB_GONE_S = 3  # not this station's hub for so long = another one took it
# A flight that was over the tunnel is taken for one on another way only when its camera answers there and was not heard
# in the tunnel for so long. Silence alone (a hill) never ends it: its drone would lose its place in the tunnel for good.
TUNNEL_LEFT_S = 30
# A drone flown past the tunnel that is not heard there for so long may be on its way into it: its place is made ready.
OUTSIDE_LOST_S = 5
LIST_AGAIN_S, LIST_RARE_S = 5, 60  # a list that waited and was not taken by the tunnel's task goes again, ever rarer
SETUP_ELSEWHERE_TEXT = (
    "Інша станція цього ПК саме зараз налаштовує WireGuard. Дочекайтеся, поки вона закінчить, і натисніть ще раз."
)

SERVER_SETUP_TEXT = (
    "На ПК сервера групи WireGuard ще не налаштовано. Якщо там є запит Windows, погодьте його («Так»), якщо немає —"
    " натисніть там «Налаштувати WireGuard». Далі дрони цієї станції літатимуть через інтернет самі."
)

KEY_UNSURE_TEXT = (
    "Ключ WireGuard цього ПК лежить у теці, яку створив не адміністратор, тому покладатися на нього не можна —"
    " нічого не змінено. Натисніть ще раз: буде створено новий ключ, і кожну камеру цього ПК доведеться підготувати"
    " знову."
)
KEY_NEW_TEXT = "Ключ WireGuard цього ПК створено заново: підготуйте кожну камеру цього ПК ще раз."

SYNCHRONIZE, ERROR_ACCESS_DENIED, ERROR_ALREADY_EXISTS = 0x00100000, 5, 183  # Windows' names (PcMark)
SETUP_ASKS = 60  # s, longer than group_runtime.FLIGHTS_HEARD_S
SETUP_RESULTS = {
    0: ("ready", "WireGuard налаштовано: дрони з прошивкою Uhiles можуть літати через інтернет."),
    -1: ("failed", "Windows не дала дозволу. Натисніть ще раз і погодьтеся («Так»)."),
    10: ("failed", "Встановлення WireGuard не завершилося. Спробуйте ще раз."),
    11: ("failed", "WireGuard не знайдено після встановлення. Спробуйте ще раз."),
    12: (
        "failed",
        "WireGuard встановлено, але хаб не запустився. Спробуйте ще раз; якщо не допоможе — перезапустіть ПК.",
    ),
    14: ("failed", "Не вдалося визначити користувача Windows."),
    15: ("failed", "Файл налаштування змінено під час запуску — нічого не встановлено. Спробуйте ще раз."),
    16: ("failed", "Інсталятор WireGuard не має підпису WireGuard — його не запущено."),
    17: (
        "failed",
        "Тека налаштувань WireGuard на цьому ПК має не той вигляд — нічого не змінено. Повідомте розробника.",
    ),
    18: ("failed", KEY_UNSURE_TEXT),
    19: ("ready", KEY_NEW_TEXT),
    None: ("failed", "Не вдалося налаштувати WireGuard. Спробуйте ще раз."),
}
HELD_TEXT = (
    "Через WireGuard цього ПК зараз летить інша станція (інший користувач Windows), тому зміни цієї станції чекають"
    " її посадки. Нові дрони поки не підключаться до мережі групи."
)
UNSEEN_TEXT = (
    "Windows завершила налаштування WireGuard, але станція не бачить його на цьому ПК. Спробуйте ще раз. Не допоможе —"
    " повідомте розробника."
)


def kept_text(button) -> str:
    return (
        "WireGuard на цьому ПК налаштувала для себе інша станція, тому ця його не чіпає. Якщо натиснути"
        f" «{button}», ця станція забере його собі, а інша втратить мережу групи та дрони в ній і сама їх уже не"
        " відновить. Якщо звідти зараз летять — спершу посадіть дрон."
    )


def is_trial() -> bool:
    """A trial (a build X.Y.Z-rcN or from the source) or «Станція (розробка)»: it lives beside the PC's installed station."""
    import version

    return bool(version.DEV_STATION) or "-rc" in version.VERSION or bool(trial_mark())


def in_tunnel(host) -> bool | None:
    """Is the drone at this address reached over the hub? None without an address."""
    try:
        address = ipaddress.ip_address(str(host or "").split("%", 1)[0])
    except ValueError:
        return None
    return address in NETWORK or address in DIRECT_NET


def trial_mark(base=None, env=None) -> str:
    """What a hub set up by this station says after its version: "" for the installed station and whoever works in its data
    folder («Станція (розробка)»: one book of cameras), «-trial-…» for a trial or a station started by hand with its data
    in any other folder than Windows' own for this user: another one for another folder."""
    if base is None:
        from app_paths import BASE as base
    parent = Path(base).parent
    folder = os.path.normcase(os.path.abspath(parent))
    if os.path.basename(folder) != os.path.normcase(TRIAL_FOLDER):
        usual = _known_folder(0x1C, "LOCALAPPDATA", parent, env)
        if folder == os.path.normcase(os.path.abspath(usual)):
            return ""
        try:
            if os.path.samefile(parent, usual):  # the same folder written another way (a short name, a link)
                return ""
        except OSError:
            pass
    return TRIAL_MARK + hashlib.sha256(folder.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _known_folder(csidl, name, default, env) -> Path:
    if env is None and sys.platform == "win32":
        import ctypes

        found = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, found) == 0 and found.value:
            return Path(found.value)
    return Path((os.environ if env is None else env).get(name) or default)


def program_files(env=None) -> Path:
    return _known_folder(0x26, "ProgramFiles", r"C:\Program Files", env)


def program_data(env=None) -> Path:
    """The folder of Windows for the data of all users, where the elevated setup and the SYSTEM task keep the hub.
    Windows itself is asked: the environment of this process may name another folder than theirs (a station started
    from a .cmd that sets its own ProgramData never saw the hub that was set up, 2026-12-28)."""
    return _known_folder(0x23, "ProgramData", r"C:\ProgramData", env)


PLAIN_AFTER_S = 60  # a run of the SYSTEM task asked for by now has long read its list (WindowsHub._make_plain)


def _later(work):
    timer = threading.Timer(PLAIN_AFTER_S, work)
    timer.daemon = True
    timer.start()


class PcMark:
    """A word between the stations of this PC, other Windows accounts too, that needs no folder: a named object Windows
    drops by itself with the program that holds it. Not on Windows (no hub there): only within this program."""

    _here: set[str] = set()

    def __init__(self, name):
        self._name, self._handle, self._lock = "Global\\FPV-Uhyliant-" + name, None, threading.Lock()

    @staticmethod
    def _api():
        import ctypes
        from ctypes import wintypes

        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateMutexW.restype = api.OpenMutexW.restype = wintypes.HANDLE
        api.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        api.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        return api, ctypes

    def put_up(self) -> bool:
        """False = another station has it up now (this one's own counts as well)."""
        with self._lock:
            if self._handle:
                return False
            if sys.platform != "win32":
                if self._name in self._here:
                    return False
                self._here.add(self._name)
                self._handle = True
                return True
            api, ctypes = self._api()
            handle = api.CreateMutexW(None, False, self._name)
            taken = ctypes.get_last_error() in (ERROR_ALREADY_EXISTS, ERROR_ACCESS_DENIED)
            if taken and handle:
                api.CloseHandle(handle)
            elif handle:
                self._handle = handle
            return not taken  # (Windows refused for another reason: nobody else has it, the station goes on)

    def take_down(self):
        with self._lock:
            handle, self._handle = self._handle, None
            if handle and sys.platform == "win32":
                self._api()[0].CloseHandle(handle)
            elif handle:
                self._here.discard(self._name)

    def held(self) -> bool:
        return bool(self._handle)

    def up(self) -> bool:
        """Some station has it up, this one's own counts too."""
        if sys.platform != "win32":
            return self._name in self._here
        api, ctypes = self._api()
        handle = api.OpenMutexW(SYNCHRONIZE, False, self._name)
        if handle:
            api.CloseHandle(handle)
            return True
        return ctypes.get_last_error() == ERROR_ACCESS_DENIED  # there, another Windows account's


class WindowsHub:
    """WireGuard for Windows as the hub (see the module's text)."""

    def __init__(self, env=None, run=subprocess.run, sleep=time.sleep, clock=time.monotonic, later=_later, mark=None):
        # Whose hub this station may use: only one that says this.
        self._own_mark = trial_mark(env=env) if mark is None else mark
        self._data, self._program = program_data(env), program_files(env)
        self._later, self._list_lock = later, threading.Lock()
        base = self._data / "FPV-Uhyliant" / "wireguard"
        # «request»: the only folder the pilot writes; «state»: what the SYSTEM task says, read only here.
        self._request, self._answers = base / "request", base / "state"
        self._run, self._sleep, self._clock = run, sleep, clock
        self._key = ""
        # What is said without the folder: a hub closed to another Windows account still tells it that somebody flies, and
        # a setup under way is seen although it clears the folder first and says whose hub it is last.
        place = hashlib.sha256(os.path.normcase(os.path.abspath(base)).encode("utf-8", "surrogatepass")).hexdigest()[
            :16
        ]
        self._flight_mark, self._setup_mark = PcMark("flight-" + place), PcMark("setup-" + place)
        # By the data folder: one running station has it (SingleInstance), and one that crashed in a flight and was
        # started again never waits for its own sign.
        from app_paths import BASE

        own = os.path.normcase(os.path.abspath(BASE)).encode("utf-8", "surrogatepass")
        self._sign = self._request / (FLIGHT_SIGN + hashlib.sha256(own).hexdigest()[:16])

    def installed(self) -> bool:
        try:
            there = (self._program / "WireGuard" / "wireguard.exe").is_file() and (self._answers / "hub.pub").is_file()
        except OSError:
            return False  # closed to this Windows account (is_file() raises then): not a hub this station can use
        return there and not self._set_up_by_older() and self._mine(self.version())

    def _mine(self, version) -> bool:
        """Set up by this very station (trial_mark), by a version whose scripts work as this one's."""
        return version in {known + self._own_mark for known in COMPATIBLE_VERSIONS}

    def version(self) -> str:
        try:
            return (self._answers / "version.txt").read_text(encoding="ascii", errors="ignore").strip()
        except OSError:
            return ""

    def _set_up_by_older(self) -> bool:
        """The last setup was an older station's: 2.1.53 and before answer in «request» and leave «state» as it was;
        this one's setup clears «request», and only «state» gets answers after it. ``hub.pub`` is there also when the
        older setup stopped half-way: it chokes on this one's list, with its own task in place already."""
        for name in ("hub.pub", "state.txt", "version.txt"):
            try:
                os.lstat(self._request / name)
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError:
                pass  # closed to this Windows account: another one's station set it up
            return True
        return False

    def of_another_station(self) -> bool:
        """A hub is set up on this PC that this station cannot use: by another station, or by a version too far from it."""
        if self._set_up_by_older():
            return True
        try:
            version = (self._answers / "version.txt").read_text(encoding="ascii", errors="ignore").strip()
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError:
            return True  # there, and not ours to read
        if self._own_mark and version.endswith(self._own_mark):
            return False  # this trial's own, only from an older version of it
        return bool(version) and not self._mine(version)

    def needs_a_yes(self) -> bool:
        """For a released station: the hub here is a trial station's, or another Windows account's that this one may not
        look at (so whether it is flown is not known either)."""
        try:
            os.listdir(self._request)
        except PermissionError:
            return True
        except OSError:
            pass
        version = self.version()
        return TRIAL_MARK in version and not self._mine(version) and not self._set_up_by_older()

    def claim_setup(self) -> bool:
        """This station sets the hub up now; False = another one of this PC is doing it. Until ``end_setup``."""
        return self._setup_mark.put_up()

    def end_setup(self):
        self._setup_mark.take_down()

    def setup_under_way(self) -> bool:
        return self._setup_mark.up()

    def say_flying(self, flying, since=0.0, tunnel=True):
        """For the PC's other stations: a drone is flown from here now (said again every second); ``tunnel``: over this
        hub, ``since`` then."""
        if flying:
            self._flight_mark.put_up()
        else:
            self._flight_mark.take_down()
        try:
            if flying:
                tmp = self._request / (self._sign.name.replace(FLIGHT_SIGN, "sign-") + ".tmp")
                tmp.write_text(f"{since!r} {'tunnel' if tunnel else 'other'}", encoding="ascii")
                os.replace(tmp, self._sign)
            else:
                self._sign.unlink(missing_ok=True)
        except OSError:
            pass  # held for a moment, or a setup is clearing the folder: the next second says it again

    def own_flight(self) -> float | None:
        """Since when this station flew over the hub before it crashed a moment ago: its fresh sign is there still."""
        try:
            since, way = self._sign.read_text(encoding="ascii").split()
            fresh = abs(time.time() - self._sign.stat().st_mtime) < FLIGHT_FRESH_S
            return float(since) if fresh and way == "tunnel" else None
        except (OSError, ValueError):
            return None

    def flight_name(self) -> str:
        """Decides between two flights that began at the very same time (Windows' clock moves in steps)."""
        return self._sign.name

    def flights(self) -> list[tuple[float, str, bool]]:
        """The PC's other running stations that fly now: (since when, its sign's name, over this hub?)."""
        found = []
        try:
            signs = [self._request / name for name in os.listdir(self._request) if name.startswith(FLIGHT_SIGN)]
        except PermissionError:  # closed to this Windows account: only that somebody flies is known
            return [(0.0, "", True)] if self._flight_mark.up() else []
        except OSError:
            return []
        for sign in signs:
            if sign == self._sign:
                continue
            try:
                age = abs(time.time() - sign.stat().st_mtime)
                if age > FLIGHT_OLD_S:
                    sign.unlink(missing_ok=True)
                if age >= FLIGHT_FRESH_S:
                    continue
            except OSError:
                continue
            try:
                since, way = sign.read_text(encoding="ascii").split()
                found.append((float(since), sign.name, way == "tunnel"))
            except (OSError, ValueError):
                found.append(
                    (0.0, sign.name, True)
                )  # there and fresh, only not readable now: taken as a flight over the hub
        if not found and not self._flight_mark.held() and self._flight_mark.up():
            found.append((0.0, "", True))  # its sign cannot be written (a full disk), or a setup has just cleared it
        return found

    def wireguard_present(self) -> bool:
        return (self._program / "WireGuard" / "wg.exe").is_file()

    def public_key(self) -> str:
        """This PC's key. It changes only with a setup (``setup`` forgets it): a file that cannot be read for a moment
        never makes the station think it has no key (its own address would leave the tunnel's list)."""
        try:
            key = (self._answers / "hub.pub").read_text(encoding="ascii").strip()
        except OSError:
            return self._key
        if valid_key(key):
            self._key = key
        return self._key

    def mark(self) -> str:
        """The tunnel's own addresses as the task set them last («<the hub's network> <the direct one>»), "" when
        unknown. A list that names other ones makes the task build the tunnel anew."""
        try:
            return " ".join((self._answers / "address.txt").read_text(encoding="ascii", errors="ignore").split())
        except OSError:
            return ""

    def apply(self, request_text: str) -> tuple[bool, str]:
        """Write the public keys and start the SYSTEM task; (ok, its answer). The answer counts only when it ends with
        the hash of exactly this list; a line with a number used once makes every list its own, so an older answer
        (the station cannot delete it) is never taken for this one."""
        state = self._answers / "state.txt"
        data = (request_text + f"id {os.urandom(8).hex()}\n").encode("ascii", "ignore")
        mark = " " + hashlib.sha256(data).hexdigest()
        try:
            with self._list_lock:
                tmp = self._request / "peers.tmp"
                tmp.write_bytes(data)
                os.replace(tmp, self._request / "peers.txt")
        except OSError as exc:
            return False, f"request: {exc}"
        try:
            done = self._run(
                ["schtasks", "/run", "/tn", TASK],
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=_no_window(),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"task: {exc}"
        if done.returncode != 0:
            return False, "task refused"
        end = self._clock() + APPLY_WAIT_S
        while self._clock() < end:
            try:
                text = state.read_text(encoding="ascii", errors="ignore").strip()
            except OSError:
                text = ""
            if text.endswith(mark):
                self._later(lambda: self._make_plain(data))
                return text.startswith("ok"), text[: -len(mark)]
            self._sleep(0.3)
        return False, "no answer"

    def _make_plain(self, data):
        """The list ``data`` that the task has read, left in the words of 2.1.53: its setup reads whatever list lies
        there and stops (12) at a line it does not know («self», «cam», «id»), so a PC that went back to such a station
        had no WireGuard. Never deleted: a setup, or a late run of the task, starts the tunnel from what lies here, and
        with nothing there it would be a bare hub, without the peers, the lobby and a member's place. A newer list (of
        another station too) is left alone; done a while after the answer, when no run can be on its way to this one."""
        path = self._request / "peers.txt"
        plain = b"".join(x for x in data.splitlines(keepends=True) if not x.startswith((b"self ", b"cam ", b"id ")))
        try:
            with self._list_lock:
                if plain != data and path.read_bytes() == data:
                    tmp = self._request / "peers-plain.tmp"
                    tmp.write_bytes(plain)
                    os.replace(tmp, path)
        except OSError:
            pass  # held by an antivirus for a moment: the next list goes the same way

    def tidy(self):
        """At the station's start: the list a station closed within that minute (or of a version before it) left there.
        Only one the task has answered for, so has read; any other is left alone."""
        try:
            if not self.installed():
                return
            data = (self._request / "peers.txt").read_bytes()
            answer = (self._answers / "state.txt").read_text(encoding="ascii", errors="ignore")
        except OSError:
            return  # no list, or closed for a moment: the next start or list does it
        if answer.strip().endswith(" " + hashlib.sha256(data).hexdigest()):
            self._later(lambda: self._make_plain(data))

    def setup(self, msi, run=None, renew=False) -> int:
        """One elevated step (Windows asks once): installs WireGuard (msi, may be None) and the hub. ``renew``: a key
        that cannot be relied on (result 18) may be made anew."""
        run = run or self._run
        self._key = ""
        sid = current_user_sid(run)
        folder = Path(tempfile.mkdtemp(prefix="FPV-Uhyliant-WG-"))
        script, apply = folder / "setup.ps1", folder / "apply.ps1"
        script.write_text(ELEVATED_SCRIPT, encoding="utf-8-sig")
        apply.write_text(APPLY_SCRIPT, encoding="utf-8-sig")
        args = elevated_arguments(script, apply, msi, sid, renew, self._own_mark)
        outer = (
            "$a = $env:FPV_WG_ARGS | ConvertFrom-Json; "
            "try { $p = Start-Process powershell -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList $a; "
            "exit $p.ExitCode } catch { exit -1 }"
        )
        quoted = ['"' + a.replace('"', "") + '"' if (" " in a or not a) else a for a in args]
        try:
            result = run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", outer],
                capture_output=True,
                text=True,
                timeout=900,
                # the setup keeps to the real folders too, when it inherits this environment (a station run as administrator)
                env=dict(
                    os.environ,
                    PROGRAMDATA=str(self._data),
                    PROGRAMFILES=str(self._program),
                    FPV_WG_ARGS=json.dumps(quoted),
                ),
                creationflags=_no_window(),
            )
            code = result.returncode
        except (OSError, subprocess.SubprocessError):
            code = -1
        finally:
            for path in (script, apply):
                path.unlink(missing_ok=True)
            try:
                folder.rmdir()
            except OSError:
                pass
        return code if code < 2**31 else code - 2**32


def _sha256_hex(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


# PowerShell closes a '…' string with any of these, not only the ASCII one: a Windows user «O’Brien» (the curly
# apostrophe Windows keyboards and phones type) broke the command and WireGuard was never set up (audit 2.1.48, U18).
PS_QUOTES = "'\u2018\u2019\u201a\u201b"
# A person's account: local or domain (S-1-5-21-…), or work/school (Microsoft Entra, S-1-12-1-…: U13 — «не вдалося
# визначити користувача Windows», no group on such a PC).
USER_SID = re.compile(r"(S-1-(?:5-21|12-1)-[0-9-]+)")


def _ps_quote(value) -> str:
    return "'" + "".join(c * 2 if c in PS_QUOTES else c for c in str(value)) + "'"


def elevated_arguments(script, apply, msi, sid, renew=False, mark="") -> list[str]:
    """The administrator's PowerShell is started with a command that itself holds the SHA-256 of both scripts (it is
    not a file a same-user process can swap): it reads setup.ps1 once, checks it, and runs exactly those bytes; the
    script then does the same with apply.ps1 (-ApplySha)."""
    bootstrap = (
        f"$b = [IO.File]::ReadAllBytes({_ps_quote(script)}); "
        f"if ((Get-FileHash -InputStream (New-Object IO.MemoryStream (,$b)) -Algorithm SHA256).Hash -ne {_ps_quote(_sha256_hex(script))}) "
        "{ exit 15 }; "
        "$t = [Text.Encoding]::UTF8.GetString($b).TrimStart([char]0xFEFF); "
        f"& ([scriptblock]::Create($t)) -Msi {_ps_quote(msi or '')} -UserSid {_ps_quote(sid)} -Apply {_ps_quote(apply)} "
        f"-ApplySha {_ps_quote(_sha256_hex(apply))} -Version {_ps_quote(SCRIPT_VERSION + mark)}"
        + (" -Renew '1'" if renew else "")
    )
    encoded = base64.b64encode(bootstrap.encode("utf-16-le")).decode("ascii")
    return ["-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]


def current_user_sid(run=subprocess.run) -> str:
    try:
        done = run(
            ["whoami", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_no_window(),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    match = USER_SID.search(done.stdout or "")
    return match.group(1) if match else ""


def signer_organisation(subject):
    """The O= part of a certificate subject as Windows writes it, in capitals ('' when there is none)."""
    match = re.search(r'(?:^|,)\s*O=("([^"]*)"|[^,]*)', subject or "")
    if not match:
        return ""
    value = match.group(2) if match.group(2) is not None else match.group(1)
    return " ".join(value.split()).upper()


def signed_by_wireguard(path, run=subprocess.run) -> bool:
    script = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:FPV_WG_MSI; "
        "if ($s.Status -eq 'Valid') { $s.SignerCertificate.Subject } else { 'INVALID' }"
    )
    try:
        result = run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=60,
            env=dict(os.environ, FPV_WG_MSI=str(path)),
            creationflags=_no_window(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    subject = (result.stdout or "").strip()
    return result.returncode == 0 and subject != "INVALID" and signer_organisation(subject) == SIGNER


# --- the station's runtime ----------------------------------------------------------------------------------------
class WireGuardHub(QObject):
    """What the rest of the station uses: the hub's state for «Зв’язок», camera configs for «Підготовка камери»,
    «Втрачено». state: "absent" (WireGuard not set up), "installing", "ready", "failed", "joining" (a group member's
    station with WireGuard set up, not yet a client of the group's hub), "unsupported". On a member's station «ready»
    means joined: the group's server PC is the hub (``server``: group_runtime's wireguard_* calls)."""

    changed = Signal()
    _done = Signal(str, str)
    _reached = Signal("QVariantMap")
    _groupReached = Signal("QVariantMap")
    _met = Signal(bool)
    _netLooked = Signal(object)
    # This PC changed network (another Wi-Fi / Starlink / SIM): the station's other parts follow it at once.
    networkChanged = Signal()
    wayChanged = Signal(str)  # a camera is talked to at its other WireGuard host from now (camera id)

    def __init__(
        self,
        peers_path=None,
        backend=None,
        member=lambda: False,
        download=None,
        verify=signed_by_wireguard,
        reach=None,
        run_async=True,
        timer=True,
        platform=None,
        server=None,
        meet_url=None,
        meet_client=None,
        vault=None,
        alive=None,
        gather=None,
        clock=time.monotonic,
        net_look=None,
        heartbeat_send=None,
        direct=None,
        trial=None,
    ):
        super().__init__()
        self._server = server
        self._trial = is_trial() if trial is None else trial
        self._told_kept = self._agreed = False
        # The rendezvous (meet.py): where this hub and its cameras are now, so a PC that changed network is found.
        import meet as _meet

        self._meet_url = _meet.base_url() if meet_url is None else meet_url
        client = meet_client or (_meet.Client(self._meet_url) if self._meet_url else None)
        self._meet_client = client
        self._vault = vault
        self._probe_private = ""
        self._probe_applied = ""
        self._turn: tuple[float, dict | None] = (-1e18, None)
        self.turn_status = 0  # the rendezvous' last TURN answer: 200 key there, 501 no key, 0 not asked/reached
        self._relays: dict = {}  # camera id -> turn_relay.Relay
        self._silent_since: dict[str, float] = {}
        self._relay_asked = -1e18  # credentials for a relay last asked (501: again after NO_TURN_AGAIN_S)
        self._relay_note: dict[str, str] = {}  # camera id -> "no-key" / "failed" / "no-ipv4"
        self._drop_relays = False
        self._relay_wanted = False
        self._relay_factory = None  # tests: (ice, camera_ip, camera_port, hub_port) -> Relay-like
        self._opener = None  # the router's port opener of the last check (its mapping given back at exit)
        self._mapped: dict | None = None
        token = _meet.HubToken(vault)  # one secret of this station: the hub's record and its mailbox id
        self._publisher = _meet.HubPublisher(client, token, gather or _gather, clock) if client else None
        self._finder = _meet.CameraFinder(client, clock) if client else None
        self._alive = alive or _alive
        self._hints: dict[str, str] = {}  # camera id -> the camera's address the hub sends toward (rendezvous)
        self._silent: set[str] = set()  # cameras that did not answer at the last look
        self._meet_busy = False
        self._meet_again = False  # this PC moved while a look ran: its new place is published right after it
        self._clock = clock
        # Fast return after this PC changed network (owner, 2026-12-08: video back in under 10 s): the PC's network
        # is looked at every NET_EVERY_MS; a change publishes the new place at once and looks for the cameras fast.
        self._gather_fn = gather or _gather
        self._net_look = net_look or (lambda: (*(gather or _gather)(), _gateway()))
        self._net_seen = None
        self._net_busy = False
        self._net_worker = gui_offload.Worker("wireguard-net")
        self._meet_worker = gui_offload.Worker("wireguard-meet")
        self._fast_until = -1e18
        # Right after the station starts the cameras have not answered yet: their records are read at the fast pace
        # for meet.FAST_S (2026-12-11 bench, PC and drone both on Starlink: at the minute's pace the first tunnel
        # took over a minute — the PC's IPv6 firewall lets the camera in only after the hub sent toward it).
        self._started = clock()
        self._reach_place = None
        self._agent_heard: dict[str, float] = {}  # camera id -> when its agent was last seen answering (hub's clock)
        # A small packet to every camera through the tunnel each second: the camera (uhwg) sees within 3 s that the
        # hub is gone when they stop, instead of the 2-minute handshake.
        self._heartbeat_send = heartbeat_send
        self._beat_sock = None
        # Direct tunnels: this station's own cameras (direct_tunnels) and its look into the cloud's mailbox.
        import direct_tunnels

        # Set by the station: a drone is flown now. Nothing that would build the tunnel anew is sent to it then.
        self.flying = lambda: False
        # Set by the station: who else of this PC's group flies over this hub ("" nobody, "?" not known yet).
        self.others_fly = lambda: ""
        self._pause = time.sleep
        # Set by the station: is that flight over the tunnel? None = not known now.
        self.over_tunnel = lambda: None
        # Set by the station: does its video go outside the tunnel («Адреса станції», IPv6)?
        self.video_outside = lambda: False
        # Set by the station: does its camera answer outside the tunnel just now (heard, not guessed from old checks)?
        self.heard_outside = lambda: False
        self._flight_since, self._over_tunnel = None, True  # since when it is flown over this hub (_say_flying)
        self._tunnel_at = -1e18  # when that flight was last seen to go over the tunnel
        self._held_for_other = self._told_held = False  # a list waits for the landing of another station of this PC
        self._held = False  # such a list waits for the landing
        self._outside_at = None  # when that flight was last heard past the tunnel (None: not, or it is over it)
        # When such a list may be sent again (the tunnel's task did not take it), and the pause after that.
        self._say_at, self._say_pause = -1e18, LIST_AGAIN_S
        # When the last flight's beginning let a list go at once; is the flight screen open.
        self._said_early, self._flight_open = -1e18, False
        self._say_list = False  # this flight came back to the tunnel: another account's list may be in it
        self._own_at, self._was_own = -1e18, None  # when this station's hub was seen last (_watch_owner)
        self._was_kept = False  # was the hub here another station's at the last heartbeat (_watch_owner)
        self._sign_up = self._sign_busy = False  # «flying» said to the PC's other stations (_say_flying)
        self._sign_worker = gui_offload.Worker("wireguard-flight")
        self._waited = ""  # what a setup that was put off for a flight said: true until the landing
        self._key_note = ""  # this PC's key was made anew: said until the station is closed
        self._renew = False  # the setup said the key cannot be relied on: the next press may make a new one
        self._direct_busy = False
        self._direct_worker = gui_offload.Worker("wireguard-direct")
        self._ways: dict[str, str] = {}  # camera id -> "direct" | "hub": the host it is talked to at now
        self._way_heard: set[str] = set()  # cameras whose agent was answering on the direct path a second ago
        self._way_down: dict[str, float] = {}  # camera id -> since when its present host is silent, in a flight
        self._way_clock = time.monotonic
        self._hub_knock: dict[str, bool] = {}  # a member's own knock at a camera's hub address (the direct one silent)
        self._agent_alive = _agent_alive
        self._net_note = ""  # this PC's own network sits on the drones' addresses (said in «Зв’язок»)
        self._clash_seen, self._clash_note = None, ""
        self._direct = direct
        if direct is None:
            self._direct = direct_tunnels.Direct(
                direct_tunnels.Book(Path(peers_path).with_name("direct-tunnels.json") if peers_path else None),
                client,
                token,
                self.own_key,
                gather or _gather,
                lambda camera_id, ip: _agent_alive(ip),
                lambda ip: self._alive(ip),
                self.outside_port,
                clock,
            )
        self._client_base = ""
        self._group_book = PeerBook(Path(peers_path).with_name("wireguard-group-peers.json") if peers_path else None)
        self._joined_path = Path(peers_path).with_name("wireguard-group.json") if peers_path else None
        self._joined = self._load_joined()
        self._lobby_path = Path(peers_path).with_name("wireguard-lobby.json") if peers_path else None
        self._lobby = self._load_lobby()
        self._group_reach: dict = {}
        self._group_reach_busy = False
        self._client_text = ""
        self._platform = platform or sys.platform
        self._backend = backend if backend is not None else (WindowsHub() if self._platform == "win32" else None)
        self._book = PeerBook(peers_path)
        self._member = member
        self._download = download or _http_download
        self._verify = verify
        self._reach_fn = reach or self._default_reach
        self._run_async = run_async
        self._busy = False
        self._state = ""
        self._message = ""
        self._reach: dict = {}
        self._reach_busy = False
        self._apply_lock = threading.Lock()
        self._done.connect(self._finish)
        self._reached.connect(self._reach_done)
        self._groupReached.connect(self._group_reach_done)
        self._met.connect(self._meet_done)
        self._netLooked.connect(self._net_done)
        self._net_timer = QTimer(self)
        self._net_timer.setInterval(NET_EVERY_MS)
        self._net_timer.timeout.connect(self.netLook)
        self._beat_timer = QTimer(self)
        self._beat_timer.setInterval(HEARTBEAT_MS)
        self._beat_timer.timeout.connect(self.heartbeat)
        self._timer = QTimer(self)
        self._timer.setInterval(REACH_EVERY_S * 1000)
        self._timer.timeout.connect(self.checkReach)
        self._meet_timer = QTimer(self)
        self._meet_timer.setInterval(_meet.EVERY_S * 1000)
        self._meet_timer.timeout.connect(self.meetTick)
        self._lost_timer = QTimer(self)
        self._lost_timer.setInterval(LOST_LOOK_MS)
        self._lost_timer.timeout.connect(self.lostLook)
        self._direct_timer = QTimer(self)
        self._direct_timer.setInterval(LOST_LOOK_MS)
        self._direct_timer.timeout.connect(self.directTick)
        if timer:
            if hasattr(self._backend, "tidy"):
                self._backend.tidy()
            self._timer.start()
            QTimer.singleShot(5000, self.checkReach)
            self._beat_timer.start()
            self._net_timer.start()
            if client is not None:
                self._direct_timer.start()
            if self._publisher is not None:
                self._meet_timer.start()
                self._lost_timer.start()
                QTimer.singleShot(15000, self.meetTick)

    # --- QML ---
    @Property(str, notify=changed)
    def state(self):
        if self._state in ("installing", "failed"):
            return self._state
        if self._backend is None:
            return "unsupported"
        if not self._backend.installed():
            return "absent"
        if self._member():
            return "ready" if self._joined.get("address") else "joining"
        return "ready"

    @Property(str, notify=changed)
    def message(self):
        if self._message:
            if (
                self._state != "installing" and self._kept()
            ):  # the press beside it is a yes: never without whose hub it is
                return f"{self._message} {kept_text('Налаштувати WireGuard')}"
            return self._message
        if self.state == "ready" and self._held_for_other:
            return HELD_TEXT
        if self.state == "ready" and (self._key_note or self._net_note):
            return self._key_note or self._net_note
        return {
            "joining": "Підключаюся до хаба WireGuard на ПК сервера групи…",
            "absent": kept_text("Налаштувати WireGuard")
            if self._kept()
            else "WireGuard ще не налаштовано: дрони з прошивкою Uhiles літають лише в локальній мережі.",
            "unsupported": "Хаб WireGuard працює лише на Windows.",
        }.get(self.state, "")

    @Property("QVariantMap", notify=changed)
    def reach(self):
        return dict(self._reach)

    @Property(bool, constant=True)
    def canInstall(self):
        return self._platform == "win32"

    @Slot(str, result=str)
    def addressFor(self, camera_id):
        return self.address_of(camera_id)

    # --- the station ---
    def ready(self) -> bool:
        return self.state == "ready"

    def settled(self) -> bool:
        """The hub's addresses are known for the cameras: a member's from its group server, our own after the first
        reach check (before it only the LAN address: cameras are not told that provisional list)."""
        if self._member():
            return bool(self._joined.get("endpoints"))
        return bool(self._reach) and self._reach.get("state") != "checking" and not self._id_unread()

    def _id_unread(self) -> bool:
        """This hub's id in the rendezvous is not known now (the key store could not be read): no camera is told a
        config without it, the next look asks again."""
        return bool(self._meet_url and not self._member() and self.hub_key() and not self.meet_id())

    def member_now(self) -> bool:
        """This PC is a member's station (the group's hub is another PC), not the group's server."""
        return bool(self._member())

    def own_address(self) -> str:
        """This station's tunnel address: where our cameras send their video over WireGuard."""
        if self._member():
            return self._joined.get("address", "")
        return HUB_IP

    def address_of(self, camera_id) -> str:
        return (self._group_book if self._member() else self._book).address_of(camera_id)

    def hub_key(self) -> str:
        if not self.ready():
            return ""
        if self._member():
            return self._joined.get("hubKey", "")
        return self._backend.public_key() if self._backend is not None else ""

    def endpoints(self) -> list:
        """The hub's addresses for the cameras; before the first reach check only this PC's LAN address."""
        if self._member():
            return list(self._joined.get("endpoints") or [])
        points = list(self._reach.get("endpoints") or [])
        if not points:
            import push_video as pv

            lan = pv.lan_address()
            points = [f"{lan}:{PORT}"] if lan else []
        return points

    def signature(self) -> str:
        """What a camera's config depends on (the hub's key and addresses): a change = cameras told again."""
        if self._member():
            return self._joined.get("sig", "") if self.ready() else ""
        if self._id_unread():
            return ""
        text = self.hub_key() + "|" + ",".join(self.endpoints())
        if self._meet_url:
            text += "|" + self._meet_url + "|" + self.meet_id() + "|" + CAMERA_ALLOWED
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    def meet_id(self) -> str:
        """This hub's id in the rendezvous, as its cameras are told it (the secret one, meet.hub_id_for; the older
        public one without a kept token); a member station: the group hub's, from the server. "" without one."""
        import meet as _meet

        if self._member():
            given = str(self._joined.get("meetHub") or "")
            key = str(self._joined.get("hubKey") or "")
            return given if _meet.ID.fullmatch(given) else (_meet.id_for(key) if key else "")
        key = self.hub_key()
        if not key:
            return ""
        return self._publisher.hub_id(key) if self._publisher is not None else _meet.id_for(key)

    def _legacy_meet(self) -> bool:
        """Does a camera of this hub still hold (or may hold) the older public id? Then the hub's place goes there
        too. A camera is known to be past it once its config was seen without it (camera_config ``has``)."""
        import meet as _meet

        old = _meet.id_for(self.hub_key())
        if self.meet_id() == old:
            return False  # the only id there is
        return any(peer.get("meet") is None or peer.get("meet") == old for _, peer in self._cameras())

    def camera_config(self, camera_id, camera_key, endpoints=None, has=None) -> str:
        """Add the camera to the hub (any thread; blocks until the hub took it) and return its uhwg config; "" when
        the hub is not ready or did not take it. ``has``: the hub's rendezvous id in the camera's config as it is now
        ("" none, None = not looked at) — the hub keeps publishing under the older id until no camera holds it."""
        if has is not None:
            has = re.sub(r"[^0-9a-f]", "", str(has))[:32]
        if self._member():
            return self._member_camera(camera_id, camera_key, has)
        hub = self.hub_key()
        points = list(endpoints if endpoints is not None else self.endpoints())
        if not hub or not points or self._id_unread():
            return ""
        try:
            address = self._book.put(camera_id, camera_key, meet=has)
            config = camera_config(address, hub, points, self._meet_url, self.meet_id())
        except ValueError:
            return ""
        ok, _ = self._apply()
        return config if ok else ""

    def remove(self, camera_id) -> bool:
        """«Втрачено» / a camera forgotten: its key off the hub (any thread; a member asks the group's server)."""
        direct = self._direct.remove(camera_id)  # its direct peer too, on any station
        if self._member():
            if direct:
                self._apply_later()
            known = self._group_book.remove(camera_id)
            if not known or self._server is None:
                return False
            return self._server.remove_camera_wireguard(camera_id) == "closed"
        self._hints.pop(str(camera_id), None)
        self._silent.discard(str(camera_id))
        relay = self._relays.pop(str(camera_id), None)
        if relay is not None:
            threading.Thread(target=relay.stop, name="turn-relay-stop", daemon=True).start()
        if not self._book.remove(camera_id):
            if direct:
                self._apply_later()
            return False
        if self._backend is not None and self._backend.installed():
            return self._apply()[0]
        return True

    def _apply(self):
        """The tunnel as this station has it now: a member's place on the group's hub (when it has one), else this
        PC's own hub; this station's direct cameras in both."""
        with self._apply_lock:
            if self._backend is None:
                return False, "no hub"
            if self._backend.installed() and not valid_key(self.own_key()):
                return False, "no key"  # never a list without this station's own address
            if self._member():
                # A member's list is always the member's: its place on the group's hub as it was told last (kept on
                # disk), never this PC's own hub (that list would build the tunnel anew, and again on the way back).
                base = self._client_base or self._joined_base()
                if not base:
                    return False, "not joined yet"
                text = base + self._direct_text()
                done = self._send(text)
                if done and done[0]:
                    self._client_text, self._client_base = text, base
                else:
                    self._client_text = ""
                return done
            self._client_text = self._client_base = ""
            text = self._book.request_text(self._lobby, dict(self._hints))
            probe = self._probe_public()
            if probe:
                text += f"peer {probe} {PROBE_IP}\n"
            text += self._direct_text({p["key"] for p in self._book.items().values()} | {probe, self._lobby})
            done = self._send(text)
            self._probe_applied = probe if done and done[0] else ""
            return done

    def _joined_base(self) -> str:
        """A member's place on its group's hub from what it kept of its last joining, "" when it never joined."""
        try:
            return client_request(self._joined["hubKey"], self._joined["endpoint"], self._joined["address"])
        except (KeyError, ValueError, TypeError):
            return ""

    def _in_use(self) -> bool:
        """A drone of this PC (of any of its stations) or of another one of the group is flown: the tunnel is not built
        anew."""
        return bool(self.flying()) or bool(self.others_fly()) or self._flown_by_another()

    def _flown_by_another(self) -> bool:
        return bool(getattr(self._backend, "flights", list)())

    def _setup_elsewhere(self) -> bool:
        return not self._busy and bool(getattr(self._backend, "setup_under_way", lambda: False)())

    def _must_yield(self) -> bool:
        """Another station of this PC flies over this hub and this one does not, or began later: no list goes now. Who
        flew first is never held back by who came after."""
        own = self._flight_since
        name = getattr(self._backend, "flight_name", str)()
        return any(
            tunnel and (own is None or (since, sign) < (own, name))
            for since, sign, tunnel in getattr(self._backend, "flights", list)()
        )

    def _list_waits_no_more(self):
        """A flight begins: a list that waits goes now, not after a long pause; flights that come and go in a moment
        never send it more often than every LIST_AGAIN_S."""
        now = self._clock()
        if now - self._said_early >= LIST_AGAIN_S:
            self._said_early = self._say_at = now
        else:
            self._say_at = min(self._say_at, self._said_early + LIST_AGAIN_S)
        self._say_pause = LIST_AGAIN_S

    def flight_opened(self, opened):
        """The flight screen of this station opened or closed (may be told again and again). Apart from _say_flying,
        which sees no new flight while another pilot of the group flies already or right after the one before."""
        before, self._flight_open = self._flight_open, bool(opened)
        if self._flight_open and not before:
            self._list_waits_no_more()

    def _say_flying(self):
        """Every heartbeat of a flight over this PC's hub: the sign for the other stations of this PC; taken off after it.
        On a thread of its own: a disk that is slow for a moment never holds the picture."""
        say = getattr(self._backend, "say_flying", None)
        if say is None or self._sign_busy:
            return
        member = self.others_fly() not in ("", "?")
        # A moment's miss of the hub (a file held by an antivirus) never ends the flight's sign, nor its first place.
        hub = self._backend.installed() or (self._sign_up and not self._lost_hub())
        flown = (member or bool(self.flying())) and hub
        if not flown:
            self._flight_since, self._over_tunnel, self._tunnel_at = None, True, -1e18
            self._outside_at = None
            if not self._sign_up:
                return
        else:
            way = True if member else self.over_tunnel()
            outside = not way and self.heard_outside()
            if outside:
                self._outside_at = self._clock()
            elif not way and not self._over_tunnel and self._outside_at is not None:
                # An answer in the tunnel cannot come first: another account's list may have taken the camera out of it.
                way = self._clock() - self._outside_at >= OUTSIDE_LOST_S or way
            if way:
                self._outside_at = None
                if not self._over_tunnel:  # a new need: at once, whatever an earlier refused list waits for
                    self._say_list, self._say_at, self._say_pause = True, -1e18, LIST_AGAIN_S
                self._over_tunnel, self._tunnel_at = True, self._clock()
            elif self._tunnel_at > -1e17:
                if self._clock() - self._tunnel_at >= TUNNEL_LEFT_S and outside:
                    self._over_tunnel = False
            elif way is False or self.video_outside():
                self._over_tunnel = False  # never heard in the tunnel in this flight, and its video does not need it
            if not self._over_tunnel:
                self._flight_since = None  # on another way now: first over the hub is who flies over it
            elif self._flight_since is None:
                self._flight_since = getattr(self._backend, "own_flight", lambda: None)() or time.time()
                self._list_waits_no_more()
        since, tunnel = self._flight_since or 0.0, self._over_tunnel
        self._sign_up, self._sign_busy = flown, True

        def work():
            try:
                say(flown, since, tunnel)
            finally:
                self._sign_busy = False

        def gave_up():
            self._sign_busy = False  # a write that hangs: the next one goes from a new thread

        if self._run_async:
            self._sign_worker.submit(work, gave_up)
        else:
            work()

    def _setup_must_wait(self) -> str:
        """Why the setup may not run now ("" = it may): it builds the tunnel anew. Right after the station's start it is
        not known yet who flies: waited for here (a worker thread)."""
        for _ in range(SETUP_ASKS):
            if self.others_fly() != "?":
                break
            self._done.emit("installing", "Перевіряю, чи ніхто з групи зараз не летить…")
            self._pause(1)
        who = self.others_fly()
        if who == "?":
            return "Ще не відомо, чи хтось із групи летить. Натисніть ще раз за хвилину."
        if who:
            return (
                f"Зараз летить {who}, а налаштування WireGuard на мить обриває зв’язок. Після посадки натисніть ще раз."
            )
        if self._flown_by_another():
            return (
                "Зараз летить дрон іншої станції цього ПК, а налаштування WireGuard може обірвати зв’язок із ним. Після посадки"
                " натисніть ще раз."
            )
        if self.flying():
            return "Налаштування WireGuard на мить обриває зв’язок. Після посадки натисніть ще раз."
        return ""

    def _send(self, text) -> tuple[bool, str]:
        """Every list goes to the tunnel through here (the caller holds the lock). A list is whole, so while another
        station of this PC flies over this hub (one in another Windows account) none is sent: its drone is not in ours.
        One that would change the tunnel's own addresses makes Windows build the tunnel anew, seconds without any link:
        never while a drone is flown, by this PC or by another one of the group over this hub. Both go later
        (directTick): the first when that station has landed, the second when nobody flies."""
        if not self._backend.installed():
            return False, "not set up"  # none, or another station's hub: its list is not ours
        now = getattr(self._backend, "mark", lambda: "")()
        if self._must_yield():
            self._held_for_other = True
            return False, "in flight"
        if now and request_mark(text) != now and self._in_use():
            self._held = True
            return False, "in flight"
        return self._backend.apply(text)

    # --- direct tunnels: this station's own cameras (direct_tunnels) -------------------------------------------------
    def _direct_text(self, skip_keys=()) -> str:
        """The «self» and «cam» lines of the request. A camera that is this PC's hub peer already (one key is one
        WireGuard peer) is left to the hub: camera ↔ hub PC is direct as it is."""
        return self._direct.lines(skip_keys) if valid_key(self.own_key()) else ""

    def direct_address(self) -> str:
        """This station's own address on the direct network ("" before WireGuard is set up)."""
        return self._direct.own_address() if valid_key(self.own_key()) else ""

    def direct_proof(self) -> str:
        """«<this station's place>.<its mailbox secret>»: how the cloud tells which PC of the account calls (the
        mailbox id this station said in its group is made of that secret and its key). "" without a key."""
        from group_server import wg_node

        key = self.own_key()
        return f"{wg_node(key)}.{self._direct.secret()}" if valid_key(key) and self._direct.box_id() else ""

    def direct_box(self) -> str:
        """This station's id in the cloud's mailbox: what a camera keeps beside this station's peer."""
        return self._direct.box_id()

    def direct_of(self, camera_id) -> str:
        """The camera's direct address when it is this station's own peer, else ""."""
        return self._direct.book.address_of(camera_id)

    def direct_camera(self, camera_id, camera_key, box=None, n=None) -> str:
        """The camera as this station's own peer (any thread; blocks until the tunnel took it): its direct address,
        "" when the tunnel is not set up, did not take it, or the address clashes with another camera of this station
        (that camera is then flown as before). ``box``: the camera's mailbox id (``uhwg status``); ``n``: the counter
        the cloud gave after a clash."""
        if self._backend is None or not self._backend.installed() or not valid_key(self.own_key()):
            return ""
        try:
            address = self._direct.book.put(camera_id, camera_key, box, n)
        except ValueError:
            return ""
        self._direct.hurry()
        return address if self._apply()[0] else ""

    def direct_own_n(self, n) -> bool:
        """The counter of this station's own direct address (the cloud gives another after a clash). A changed
        address re-creates the Windows tunnel, seconds without any link: refused while a drone is flown."""
        if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 64:
            return False
        if n == self._direct.own_n:
            return True
        if self._in_use():
            return False
        self._direct.own_n = n
        return self._apply()[0] if self._backend is not None and self._backend.installed() else True

    def outside_port(self) -> int:
        """The UDP port the internet reaches this tunnel at: the router's own, when it gave another one (a second
        station behind the same router), else 51847."""
        port = self._reach.get("externalPort") if self._reach.get("map") else 0
        return port if isinstance(port, int) and 0 < port < 65536 else PORT

    # --- «Через WireGuard»: one connection, two hosts (the camera's direct address and its place on the hub) --------
    def way_of(self, camera_id) -> str:
        """ "direct", "hub" or "" (the camera has no tunnel address here)."""
        camera_id = str(camera_id)
        if camera_id not in self._ways:
            self._pick_way(camera_id)
        return self._ways.get(camera_id, "")

    def camera_host(self, camera_id) -> str:
        """Where the camera is talked to over WireGuard now. "" while the tunnel here is another station's: the same
        address there may be another drone, one that is flown."""
        host = self.direct_of(camera_id) if self.way_of(camera_id) == "direct" else self.address_of(camera_id)
        return "" if host and self._lost_hub() and self._kept() else host

    def _lost_hub(self) -> bool:
        """Not only for a moment (a file held by an antivirus): a flown camera's address never blinks."""
        return self._clock() - self._own_at >= HUB_GONE_S

    def _watch_owner(self):
        """Every heartbeat: another station set the hub up for itself (or gave it back) — nothing else would say so."""
        if self._backend is None or self._state == "installing":
            return
        if self._held_for_other != self._told_held:
            self._told_held = self._held_for_other
            self.changed.emit()
        own = self._backend.installed()
        if own:
            self._own_at = self._clock()
        kept = not own and self._kept()
        if kept != self._was_kept:
            self._was_kept = kept
            if not self._was_own:  # a PC without a hub of ours: another station has just set one up, or took it away
                self.changed.emit()
        if own != self._was_own and (own or self._lost_hub()):
            told, self._was_own = self._was_own is not None, own
            if told:
                self.changed.emit()

    def own_address_for(self, camera_id) -> str:
        """This station's own address on the same network: where that camera sends its video."""
        if self.way_of(camera_id) == "direct":
            return self.direct_address()
        return self.own_address()

    def _pick_way(self, camera_id) -> bool:
        import direct_tunnels

        direct, hub = self.direct_of(camera_id) if self.direct_address() else "", self.address_of(camera_id)
        if hub and not self._member():
            direct = ""  # the hub PC's own camera: one key is one peer, its place on the hub is the direct line
        heard = bool(direct) and bool(self._agent_alive(direct))
        direct_alive = heard or (bool(direct) and self._direct.looked() and camera_id not in self._direct.silent)
        if self._member():
            hub_alive = bool(hub) and (bool(self._agent_alive(hub)) or self._hub_knock.get(camera_id, False))
        else:
            hub_alive = bool(hub) and (bool(self._agent_alive(hub)) or camera_id not in self._silent)
        if heard:
            self._way_heard.add(camera_id)
        elif camera_id in self._way_heard:
            # it was answering there a second ago: looked at now, not at the mailbox's calm pace
            self._way_heard.discard(camera_id)
            self._direct.hurry()
        was = self._ways.get(camera_id, "")
        flying = bool(self.flying())
        if flying and was in ("direct", "hub") and not (direct_alive if was == "direct" else hub_alive):
            # In a flight the host is left only when it has been silent for a while: a few lost packets on a poor
            # link are not a dead path, and every move costs the video a restart.
            since = self._way_down.setdefault(camera_id, self._way_clock())
            if self._way_clock() - since < direct_tunnels.WAY_HOLD_S:
                direct_alive, hub_alive = (True, hub_alive) if was == "direct" else (direct_alive, True)
        else:
            self._way_down.pop(camera_id, None)
        now = direct_tunnels.pick(was, bool(direct), direct_alive, bool(hub), hub_alive, flying)
        if now == was:
            return False
        if now:
            self._ways[camera_id] = now
        else:
            self._ways.pop(camera_id, None)
        return bool(was) or now == "direct"

    def waysTick(self):
        """Every second: the host of each camera (nothing is sent; what the looks already know)."""
        known = set(self._direct.book.items()) | {
            c for c in (self._group_book if self._member() else self._book).items() if not c.startswith(STATION_PREFIX)
        }
        for gone in set(self._ways) - known:
            self._ways.pop(gone, None)
        for camera_id in known:
            if self._pick_way(camera_id):
                self.wayChanged.emit(camera_id)

    def _knock_hub(self):
        """A member station: is a camera that is silent on the direct path there through the hub? (worker thread)"""
        if not self._member():
            self._hub_knock = {}
            return
        found = {}
        for camera_id in self._direct.silent:
            ip = self._group_book.address_of(camera_id)
            if ip:
                found[camera_id] = bool(self._alive(ip))
        self._hub_knock = found

    @Slot()
    def directTick(self):
        """Every second, nearly always nothing: a look into the mailbox when one is due (direct_tunnels' pace)."""
        self.waysTick()
        if self._waited and not self._in_use() and not self._setup_elsewhere():
            if self._message == self._waited:
                self._message = ""
            self._waited = ""
            self.changed.emit()
        if self._direct_busy or self._backend is None or self._state == "installing":
            return
        # A list that waited: for a landing, or only for another station of this PC.
        again = (self._held and not self._in_use()) or (
            (self._held_for_other or (self._say_list and self._clock() >= self._say_at)) and not self._must_yield()
        )
        if not again and not self._direct.due():
            return
        if not self._backend.installed():
            return
        self._direct_busy = True

        def work():
            try:
                if again:
                    self._held = self._held_for_other = False
                    self._say_list, self._say_at = True, self._clock() + self._say_pause
                    self._say_pause = min(2 * self._say_pause, LIST_RARE_S)
                    taken, why = self._apply()
                    self._say_list = not taken and why != "in flight"  # («in flight» waits by its own flag)
                    if not self._say_list:
                        self._say_at, self._say_pause = -1e18, LIST_AGAIN_S
                if self._direct.due():
                    moved = self._direct.tick()
                    self._knock_hub()
                    if moved:
                        self._apply()
            except Exception as error:  # noqa: BLE001 - looked at again at the next pace
                job_faults.note("direct-tunnels", error)
            finally:
                self._direct_busy = False

        if self._run_async:
            self._direct_worker.submit(work)  # its own thread: the hub's rendezvous never waits for a camera's knock
        else:
            work()

    @Slot(str, result=str)
    def directReason(self, camera_id):
        """Why a camera does not answer on the direct path, in plain words, or "" (it answers / nothing known)."""
        if camera_id not in self._direct.silent:
            return ""
        if self._direct.state == "refused":
            return "Хмара не прийняла адресу цієї станції. Повідомте розробника."
        note = self._direct.notes.get(camera_id, "")
        if note == "unreachable" or self._direct.state == "unreachable":
            return "Хмара недоступна: не знаю, де зараз камера. Перевірте інтернет на ПК."
        if note == "unknown":
            return "Камера ще не повідомила хмарі, де вона: на дроні немає інтернету або її ще не підготовлено."
        if note == "found":
            return "Камеру знайдено через хмару, з’єднуюся напряму…"
        return ""

    # --- the group's hub, answering its members (the group's server station; any thread) ---
    def info(self) -> dict:
        return {
            "hubKey": self.hub_key(),
            "endpoints": self.endpoints(),
            "sig": self.signature(),
            "meetHub": self.meet_id(),  # for the members' cameras (their config's meet_hub=)
            "reach": {k: self._reach.get(k) for k in ("state", "ok", "message") if k in self._reach},
        }

    def station_join(self, node, key) -> dict | None:
        """A member station joins this hub as a client: its address here (10.47.0.n) and the hub's details."""
        if self._member():
            return None
        if not self.ready():
            if self.state == "absent" and self.canInstall:  # a member needs the hub: one «Так» on this PC
                QMetaObject.invokeMethod(self, "setUpAlone", Qt.QueuedConnection)
            return None
        try:
            address = self._book.put(STATION_PREFIX + str(node), key, station=True)
        except ValueError:
            return None
        if not self._apply()[0]:
            return None
        return dict(self.info(), address=address)

    def camera_join(self, camera_id, key, has=None) -> dict | None:
        """A member station's camera: its address here and the hub's details for its config (``has``: the hub's
        rendezvous id that camera holds now; an older member station does not say)."""
        camera_id = str(camera_id or "")
        if self._member() or not camera_id or camera_id.startswith(STATION_PREFIX):
            return None
        if not self.camera_config(camera_id, key, has=has):
            return None
        return dict(self.info(), address=self._book.address_of(camera_id))

    def peer_key(self, camera_id) -> str:
        """The camera's public key on this hub now ('' when it has none): the group's server refuses to replace it
        while another station flies that camera (audit 2026-12-15, B1)."""
        return str((self._book.items().get(str(camera_id or "")) or {}).get("key", ""))

    # --- a WireGuard group on this PC (owner, 2026-12-07): its lobby and its member stations ---
    def _load_lobby(self) -> str:
        data = read_json(self._lobby_path, {})
        key = data.get("key") if isinstance(data, dict) else ""
        return key if valid_key(key) else ""

    def set_lobby(self, public_key) -> bool:
        """The group's lobby key on the hub ("" takes it off); the hub applies it (any thread, blocking)."""
        key = str(public_key or "").strip()
        if key and not valid_key(key):
            return False
        self._keep_lobby(key)
        if self._backend is None or not self._backend.installed() or self._member():
            return False
        return self._apply()[0]

    def _keep_lobby(self, key):
        self._lobby = key
        if self._lobby_path is not None:
            try:
                write_json_atomic(self._lobby_path, {"key": key})
            except OSError:
                pass

    def lobby(self) -> str:
        return self._lobby

    def add_station(self, node, key) -> str:
        """A member station of this PC's WireGuard group: its address here (10.47.0.n), the hub told in the background
        (the owner's «Погодити» never waits for the SYSTEM task). "" for a bad key."""
        try:
            address = self._book.put(STATION_PREFIX + str(node), key, station=True)
        except ValueError:
            return ""
        self._apply_later()
        return address

    def remove_station(self, node, apply=True) -> bool:
        """A member station off the hub; ``apply=False``: only from the book (the caller applies once, apply_peers)."""
        gone = self._book.remove(STATION_PREFIX + str(node))
        if gone and apply:
            self._apply_later()
        return gone

    def stations_kept(self, nodes) -> tuple:
        """These stations' places and the lobby as they are now, for ``stations_back``."""
        names = {STATION_PREFIX + str(n) for n in nodes}
        return {k: p for k, p in self._book.items().items() if k in names}, self._lobby

    def stations_back(self, kept, members):
        """The hub could not be told that they are gone: the same keys at the same addresses, and the same lobby. Only
        who is still of ``members``."""
        peers, lobby = kept
        peers = {k: p for k, p in peers.items() if k[len(STATION_PREFIX) :] in members}
        self._keep_lobby(lobby)
        self._book.put_back(peers)
        self._apply_later()  # it may have taken the list after all, later than was waited for

    def apply_peers(self) -> bool:
        """The hub's peers as the book has them now (a worker thread: waits for the SYSTEM task, up to ~60 s)."""
        if self._backend is None or not self._backend.installed() or self._member():
            return False
        return self._apply()[0]

    def station_of(self, address) -> str:
        """The member station (its node) at this tunnel address, or ""."""
        for name, peer in self._book.items().items():
            if name.startswith(STATION_PREFIX) and peer.get("ip") == str(address):
                return name[len(STATION_PREFIX) :]
        return ""

    def _apply_later(self):
        if self._backend is None or not self._backend.installed():
            return
        if self._run_async:
            threading.Thread(target=self._apply, name="wireguard-apply", daemon=True).start()
        else:
            self._apply()

    def ensure_ready(self, timeout=900, sleep=time.sleep, clock=time.monotonic) -> bool:
        """For a worker thread: the hub set up on this PC (one «Так» from Windows the first time). True when ready."""
        agreed, self._told_kept, self._agreed = self._agreed, False, False
        if self._backend is None:
            return False
        if self._backend.installed() and self._state != "installing":
            return True
        if self._kept() and not agreed and not self._busy:
            self._told_kept = True
            return False
        if not self._busy:
            QMetaObject.invokeMethod(self, "install", Qt.QueuedConnection) if self._run_async else self.install()
        start = clock()
        end = start + timeout
        started = self._busy or not self._run_async
        while clock() < end:
            started = started or self._busy
            if self._backend.installed() and self._state != "installing" and not self._busy:
                return True
            # a failure of this setup (not of an earlier one that the queued install has not replaced yet)
            ended = self._state == "failed" or self._waited  # («waited»: put off, somebody flies)
            if ended and not self._busy and (started or clock() - start > 10):
                return False
            # it ran and ended, and there is still no hub to be seen: said, never waited for to the end of the time
            if started and not self._busy:
                return self._backend.installed()  # (it may have ended between the look above and this one)
            sleep(0.5)
        return False

    def _kept(self) -> bool:
        """The hub here belongs to another station, and this one is a trial or the hub is a trial's (or closed to this
        Windows account): never set up anew
        without the person's own yes (it takes the network and the drones from that station; coordinator, 2026-12-28).
        Not between released versions: there the newer one goes on from the older one by itself."""
        backend = self._backend
        if self._trial:
            return bool(getattr(backend, "of_another_station", lambda: False)())
        return bool(getattr(backend, "needs_a_yes", lambda: False)())

    def agree(self, shown):
        """«Спробувати ще» pressed under the text ``shown``: a yes only when that text said whose hub it is. It is for
        that one attempt: ``agree("")`` ends it."""
        self._agreed = kept_text("Спробувати ще") in str(shown)

    @Property(bool, notify=changed)
    def kept(self):
        return self.state != "ready" and self._kept()

    @Slot(str, result=bool)
    def setUp(self, shown):
        """«Налаштувати WireGuard» pressed under the text ``shown``. The hub of another station is taken only when that
        text said so: it may have been set up after the text was drawn. Refused = the true text is shown now."""
        if self._kept() and kept_text("Налаштувати WireGuard") not in str(shown):
            self.changed.emit()
            return False
        self.install()
        return True

    @Slot()
    def setUpAlone(self):
        """``install`` started by the station and not by a press on «Налаштувати WireGuard»."""
        if not self._kept():
            self.install()

    def why_not_ready(self) -> str:
        """After ``ensure_ready`` said no: the true reason, for the person."""
        if self._backend is None:
            return "WireGuard для груп працює лише на Windows."
        if self._told_kept:
            return kept_text("Спробувати ще")
        if self._busy:
            return "Налаштування WireGuard ще триває. Якщо Windows питає дозволу, натисніть «Так» і спробуйте ще раз."
        return self._message or SETUP_RESULTS[None][1]

    @Property("QVariantMap", notify=changed)
    def groupReach(self):
        """Can a WireGuard group live on this PC (a drone or a member station reach it from the internet)?
        {state: checking/public/upnp/ipv6/manual/cgnat/no-internet/unsupported, ok, message}; {} before the check."""
        return dict(self._group_reach)

    @Slot()
    def checkGroupReach(self):
        """Checked for «Мережа групи» before anything is installed (the router's port opened by UPnP)."""
        if self._platform != "win32" or self._backend is None:
            self._group_reach = {
                "state": "unsupported",
                "ok": False,
                "message": "WireGuard-група можлива лише на Windows.",
            }
            self.changed.emit()
            return
        if self._group_reach_busy:
            return
        self._group_reach_busy = True
        self._group_reach = {"state": "checking", "ok": False, "message": "Перевіряю, чи досяжний цей ПК з інтернету…"}
        self.changed.emit()

        def work():
            try:
                result = self._reach_fn()
            except Exception:  # noqa: BLE001 - shown as «no internet»
                result = {"state": "no-internet", "ok": False, "message": REACH_TEXT["no-internet"], "endpoints": []}
            self._groupReached.emit(result)

        if self._run_async:
            threading.Thread(target=work, name="wireguard-group-reach", daemon=True).start()
        else:
            work()

    def _group_reach_done(self, result):
        self._group_reach_busy = False
        self._group_reach = dict(result)
        if not self._member() and result.get("endpoints"):
            self._reach = dict(result)  # the same answer for the hub's own cameras
        self.changed.emit()

    def enter_lobby(self, lobby_private, hub_key, endpoint) -> bool:
        """A station joining a WireGuard group: its tunnel points at the group's hub with the lobby key (blocking)."""
        if self._backend is None or not self._backend.installed():
            return False
        try:
            text = lobby_request(lobby_private, hub_key, endpoint)
        except ValueError:
            return False
        with self._apply_lock:
            ok = self._send(text)[0]
            if ok:
                self._client_text = self._client_base = ""
            return ok

    def own_key(self) -> str:
        """This PC's own WireGuard public key (made by SYSTEM), whatever it is used for."""
        return self._backend.public_key() if self._backend is not None else ""

    def connect_group(self, wg: dict) -> bool:
        """Approved in a WireGuard group: a client of its hub at the given address (blocking)."""
        try:
            text = client_request(wg["hubKey"], wg["endpoint"], wg["address"])
        except (KeyError, ValueError):
            return False
        with self._apply_lock:
            full = text + self._direct_text()
            ok = self._backend is not None and self._send(full)[0]
            self._client_text, self._client_base = (full, text) if ok else ("", "")
        if ok:
            self._joined = {
                "address": wg["address"],
                "hubKey": wg["hubKey"],
                "endpoints": list(wg.get("endpoints") or []),
                "sig": "",
                "endpoint": wg["endpoint"],
            }
            self._save_joined()
            QMetaObject.invokeMethod(
                self, "_emit_changed", Qt.QueuedConnection
            ) if self._run_async else self.changed.emit()
        return ok

    @Slot()
    def _emit_changed(self):
        self.changed.emit()

    def leave_group_tunnel(self):
        """This PC no longer a client of another PC's hub (a WireGuard group left): the hub is this PC's own again.
        Blocking (the SYSTEM task, up to ~60 s): a worker thread only, never the screen's (code audit 2.1.26, C1)."""
        self._joined = {}
        self._save_joined()
        with self._apply_lock:
            self._client_text = self._client_base = ""
        if self._backend is not None and self._backend.installed():
            self._apply()

    # --- a member station: a client of the group's hub ---
    def _load_joined(self) -> dict:
        data = read_json(self._joined_path, {})
        if not isinstance(data, dict) or not station_address(data.get("address")) or not valid_key(data.get("hubKey")):
            return {}
        return {k: data.get(k) for k in ("address", "hubKey", "endpoints", "sig", "endpoint", "meetHub")}

    def _save_joined(self):
        if self._joined_path is None:
            return
        try:
            write_json_atomic(self._joined_path, self._joined, ensure_ascii=False)
        except OSError:
            pass

    @staticmethod
    def _clean_info(info) -> dict:
        if not isinstance(info, dict) or not valid_key(info.get("hubKey")):
            return {}
        points = [str(p) for p in info.get("endpoints") or () if ENDPOINT.fullmatch(str(p))]
        reach = info.get("reach") if isinstance(info.get("reach"), dict) else {}
        given = str(info.get("meetHub") or "")
        return {
            "hubKey": info["hubKey"],
            "endpoints": points[:8],
            "sig": re.sub(r"[^0-9a-f]", "", str(info.get("sig") or ""))[:32],
            "reach": {
                "state": str(reach.get("state") or "")[:20],
                "ok": reach.get("ok") is True,
                "message": str(reach.get("message") or "")[:400],
            },
            "address": str(info.get("address") or ""),
            "meetHub": given if re.fullmatch(r"[0-9a-f]{32}", given) else "",
        }

    def _join(self) -> dict:
        """Ask the group's server for this station's place on its hub and point the tunnel there; the hub PC's own
        reach (CGNAT, port) is what «Зв’язок» shows here."""
        unreachable = {
            "state": "no-group",
            "ok": False,
            "message": "Сервер групи не відповідає — хаб WireGuard на ньому зараз недоступний.",
        }
        if self._server is None or self._backend is None:
            return unreachable
        key = self._backend.public_key()
        raw = self._server.wireguard_station(key) if valid_key(key) else None
        info = self._clean_info(raw)
        if info and "reach" not in raw:  # the hub did not answer over the tunnel: has it moved?
            self._look_for_hub(info["hubKey"])
        endpoint = self._server.wireguard_hub_endpoint()
        if isinstance(raw, dict) and raw.get("hub") in ("absent", "installing", "failed"):
            return dict(unreachable, state="server-setup", message=SERVER_SETUP_TEXT)
        if not info or not station_address(info["address"]) or not endpoint:
            return unreachable
        try:
            text = client_request(info["hubKey"], endpoint, info["address"])
        except ValueError:
            return unreachable
        with self._apply_lock:
            full = text + self._direct_text()
            ok = full == self._client_text or self._send(full)[0]
            self._client_text, self._client_base = (full, text) if ok else ("", "")
        if not ok:
            return dict(unreachable, message="Хаб WireGuard групи не вдалося підключити на цьому ПК. Спробую ще раз.")
        if not info["meetHub"] and self._joined.get("hubKey") == info["hubKey"]:
            info["meetHub"] = str(self._joined.get("meetHub") or "")  # the hub cannot say it now: the one it said
        self._joined = {k: info[k] for k in ("address", "hubKey", "endpoints", "sig", "meetHub")}
        self._joined["endpoint"] = endpoint
        self._save_joined()
        return dict(info["reach"], endpoints=info["endpoints"])

    def _look_for_hub(self, hub_key):
        """A member whose hub is silent: the hub's addresses as the rendezvous has them now (the hub publishes its
        place there at every move). New ones go to the group's runtime, which dials them first; until now a hub
        that moved to an address the member had never been told was lost to it for good (audit 2.1.48)."""
        import direct_tunnels
        import meet as _meet

        found = getattr(self._server, "wireguard_hub_found", None)
        if self._meet_client is None or found is None:
            return
        try:
            lan, v6 = self._gather_fn()
        except OSError:
            lan, v6 = "", ""
        kept = str(self._joined.get("meetHub") or "") if self._joined.get("hubKey") == hub_key else ""
        for hub_id in dict.fromkeys((kept, _meet.id_for(hub_key))):  # its secret id, then the older public one
            if not _meet.ID.fullmatch(hub_id):
                continue
            _status, answer = self._meet_client.get(hub_id)
            points = [p for p in direct_tunnels.endpoints_of(answer, bool(v6), lan) if ENDPOINT.fullmatch(p)]
            if points:
                found(points)
                return

    def _member_camera(self, camera_id, camera_key, has=None) -> str:
        if self._server is None or not self.ready():
            return ""
        info = self._clean_info(self._server.wireguard_camera(camera_id, camera_key, has))
        if not info or not info["endpoints"]:
            return ""
        try:
            # An older group server gives no id: the public one (it publishes only that).
            config = camera_config(info["address"], info["hubKey"], info["endpoints"], self._meet_url, info["meetHub"])
            self._group_book.set(camera_id, camera_key, info["address"])
        except ValueError:
            return ""
        return config

    @Slot()
    def install(self):
        """One «Так» from Windows: WireGuard for Windows (signed by WireGuard LLC) and the hub."""
        if self._busy or self._backend is None:
            return
        allowed = self._kept()  # asked before the press (setUp, agree); a hub set up since then was not
        self._busy, self._waited = True, ""
        self._state, self._message = "installing", "Завантажую WireGuard з офіційного сайту…"
        self.changed.emit()

        def work():
            target, claimed = None, False
            try:
                if not self._backend.wireguard_present():
                    target = Path(tempfile.gettempdir()) / f"FPV-Uhyliant-wireguard-{WG_VERSION}.msi"
                    try:
                        self._download(INSTALLER_URL, target)
                    except OSError:
                        self._done.emit("failed", "Не вдалося завантажити WireGuard. Перевірте інтернет.")
                        return
                    if not self._verify(target):
                        self._done.emit("failed", "Файл не підписаний WireGuard — його не запущено.")
                        return
                claimed = getattr(self._backend, "claim_setup", lambda: True)()
                wait = self._setup_must_wait() if claimed else SETUP_ELSEWHERE_TEXT
                if not wait and self._kept() and not allowed:
                    self._told_kept = True
                    self._done.emit("waits", "")  # another station's by now: whose it is stands beside the button
                    return
                if wait:
                    # Nothing was touched: a hub that worked goes on working, and the station may start it again itself.
                    self._done.emit("waits", wait)
                    return
                self._done.emit("installing", "Налаштовую хаб WireGuard. Windows попросить дозвіл — натисніть «Так».")
                code = self._backend.setup(target, renew=True) if self._renew else self._backend.setup(target)
                self._renew = code == 18  # the pilot was told what the next press does
                if code == 19:
                    self._key_note = KEY_NEW_TEXT
                with self._apply_lock:
                    self._client_text = ""  # the setup started the tunnel anew: told again
                # The list on the disk has no direct tunnels (WindowsHub._make_plain). A member's place on its group's hub
                # is told too: its own cameras need the tunnel also while that PC is off (not with a new key: the hub
                # knows the old one, so the member joins anew first).
                if code == 0 and self._member():
                    self._apply()
                elif (
                    code in (0, 19)
                    and not self._member()
                    and (self._book.items() or self._direct.book.items() or self._lobby)
                ):
                    self._apply()
                state, message = SETUP_RESULTS.get(code, SETUP_RESULTS[None])
                if state == "ready" and not self._backend.installed():
                    job_faults.note("wireguard-setup", RuntimeError(f"code {code}, but no hub here"))
                    state, message = "failed", UNSEEN_TEXT
                self._done.emit(state, message)
            except Exception as error:  # noqa: BLE001 - never left on «installing» for good (audit 2.1.48, S5)
                job_faults.note("wireguard-setup", error)
                self._done.emit(*SETUP_RESULTS[None])
            finally:
                if claimed:
                    getattr(self._backend, "end_setup", lambda: None)()
                if target is not None:
                    Path(target).unlink(missing_ok=True)

        if self._run_async:
            threading.Thread(target=work, name="wireguard-setup", daemon=True).start()
        else:
            work()

    def _finish(self, state, message):
        if state != "installing":
            self._busy = False
        self._state = "" if state in ("ready", "waits") else state
        self._waited = message if state == "waits" else ""
        self._message = "" if state == "ready" else message
        self.changed.emit()
        if state == "ready":
            self.checkReach()

    @Slot()
    def checkReach(self):
        """Is this hub reachable from the internet (and the router's port open)? Only once the hub is set up. On a
        member's station: join the group's hub (again), its reach is the hub PC's."""
        member = self._member()
        if self._reach_busy or self._backend is None or not self._backend.installed() or self._state == "installing":
            return
        self._reach_busy = True

        def work():
            try:
                if member:
                    result = self._join()
                else:
                    if self._joined:  # was a member: this PC is a hub again
                        self._joined = {}
                        self._save_joined()
                        with self._apply_lock:
                            self._client_text = self._client_base = ""
                        self._apply()
                    result = self._reach_fn()
            except Exception:  # noqa: BLE001 - shown as «no internet», checked again later
                result = {"state": "no-internet", "ok": False, "message": REACH_TEXT["no-internet"], "endpoints": []}
            self._reached.emit(result)

        if self._run_async:
            threading.Thread(target=work, name="wireguard-reach", daemon=True).start()
        else:
            work()

    def _reach_done(self, result):
        self._reach_busy = False
        self._reach = dict(result)
        self._reach_place = self._net_seen  # the network this answer is about (a move makes it old at once)
        if self._publisher is not None and self._reach.get("state") == "cgnat":
            self._reach["message"] = CGNAT_MEET_TEXT
        # Not open: looked at again soon, so a port forwarded by hand (or UPnP switched on) turns green by itself.
        self._timer.setInterval(int((CHECK_OK_S if self._reach.get("ok") else CHECK_BAD_S) * 1000))
        self.changed.emit()

    # --- the outside check (hub_probe) -----------------------------------------------------------------------------
    def _probe_key(self) -> str:
        """The outside check's private key: made once, kept in Windows Credential Manager (memory only without it)."""
        if self._probe_private:
            return self._probe_private
        import hub_probe

        stored = None
        if self._vault is not None:
            try:
                stored = self._vault.get(PROBE_KEY)
            except Exception:  # noqa: BLE001 - no vault: a key for this run only
                stored = None
        value = bytes(stored).decode("ascii", "ignore").strip() if stored else ""
        if not valid_key(value):
            value = hub_probe.new_key()
            if self._vault is not None:
                try:
                    self._vault.put(PROBE_KEY, value.encode("ascii"))
                except Exception:  # noqa: BLE001
                    pass
        self._probe_private = value
        return value

    def _probe_public(self) -> str:
        """The probe peer's public key on the hub, "" when this build has no rendezvous (no outside check)."""
        if self._publisher is None:
            return ""
        import hub_probe

        try:
            return hub_probe.public_of(self._probe_key())
        except (ValueError, TypeError):
            return ""

    def _ice(self, hub_key: str) -> dict | None:
        """TURN credentials from the rendezvous (reused for a few minutes); None when it has none."""
        at, ice = self._turn
        now = self._clock()
        if now - at < (TURN_REUSE_S if ice else NO_TURN_AGAIN_S):
            return ice
        token = self._publisher._token.get()
        if not token:
            return None  # the key store could not be read: asked again at the next check
        status, ice = self._meet_client.turn(self.meet_id(), token)
        if status in (403, 404):  # the hub's record is not there yet: publish it, then ask once more
            self._publisher.tick(hub_key, self.outside_port(), inside=PORT)
            status, ice = self._meet_client.turn(self.meet_id(), token)
        if status == 0:
            return None  # not reached: asked again at the next check
        self.turn_status = status
        self._turn = (now, ice)
        return ice

    def _probe(self, ip: str, port: int):
        """True / False / None (hub_probe.probe): one WireGuard handshake from a TURN relay to ``ip:port``."""
        import hub_probe

        hub_key = self.hub_key()
        if self._publisher is None or self._meet_client is None or not hub_key:
            return None
        probe = self._probe_public()
        if not probe:
            return None
        if self._probe_applied != probe:
            ok = self._apply()
            if not (ok and ok[0]):
                return None
        ice = self._ice(hub_key)
        if not ice:
            return None
        return hub_probe.probe(ip, port, hub_key, self._probe_key(), ice)

    def send_from_outside(self, ip: str, port: int, data: bytes):
        """«Адреса станції» (station_reach): ``data`` to ``ip:port`` from a TURN relay — True sent, None no relay
        (no hub on this PC, or the rendezvous has no TURN key). Never on the screen's thread."""
        import hub_probe

        hub_key = self.hub_key()
        if self._publisher is None or self._meet_client is None or not hub_key:
            return None
        ice = self._ice(hub_key)
        if not ice:
            return None
        return hub_probe.send_from_outside(ip, port, data, ice)

    def _default_reach(self) -> dict:
        import ipv6_check
        import push_video as pv
        import station_reach

        lan = pv.lan_address()
        gateway = station_reach.default_gateway()
        own = self.own_key()
        tag = hashlib.sha256(own.encode("ascii")).hexdigest()[:10] if valid_key(own) else ""
        opener = station_reach.PortOpener(pv.Upnp(), lan, gateway, tag=tag, spare=SPARE_PORTS) if lan else None
        result = reachability(
            PORT, opener, pv.public_ip_https, lambda: lan, ipv6_check.pc_address, self._probe, gateway
        )
        old = self._mapped
        if result.get("map"):
            self._opener, self._mapped = opener, dict(result["map"])
        elif old and self._opener is not None:  # the router took it back or this PC moved: nothing to give back
            self._mapped = None
        return result

    def close_port(self) -> bool:
        """At exit: the router's mapping the station made for the hub is given back (UPnP / PCP / NAT-PMP)."""
        mapped, opener = self._mapped, self._opener
        self._mapped = None
        if not mapped or opener is None:
            return False
        if getattr(self._backend, "of_another_station", lambda: False)() or self._flown_by_another():
            return False  # one hub, one port: the other station's drones come through it (it runs out by itself)
        try:
            outside = int(mapped.get("externalPort") or PORT)
            if outside == PORT:
                return bool(opener.close(PORT, mapped.get("method", "")))
            return bool(opener.close(PORT, mapped.get("method", ""), outside))
        except OSError:
            return False

    @Slot()
    def shutdown(self, wait_s=4.0):
        """Returns the thread that gives the router's port back (None: there is none), waited for wait_s at most."""
        self._timer.stop()
        for camera_id in list(self._relays):  # the relay addresses given back (Refresh 0)
            relay = self._relays.pop(camera_id)
            try:
                relay.stop()
            except OSError:
                pass
        if not self._mapped:
            return None
        worker = threading.Thread(target=self.close_port, name="wireguard-close-port", daemon=True)
        worker.start()
        worker.join(wait_s)
        return worker

    # --- the rendezvous (meet.py) ---------------------------------------------------------------------------------

    @Slot()
    def meetTick(self):
        """Once a minute: publish where this hub is (a change, else every 6 h) and, for each camera that does not
        answer, point the hub at the camera's place from the rendezvous. The hub only (a member's cameras use the
        group server PC's hub)."""
        self._meet_start(publish=True)

    def _meet_start(self, publish):
        if self._publisher is None or self._member() or not self.ready():
            return
        if self._meet_busy:
            self._meet_again = self._meet_again or publish
            return
        self._meet_busy = True

        def work():
            moved = False
            try:
                moved = self._meet_work(publish)
            except Exception:  # noqa: BLE001 - looked at again in a minute
                moved = False
            self._met.emit(moved)

        if self._run_async:
            # one long-lived thread (its HTTP may take 30 s: not the network look's)
            self._meet_worker.submit(work, gave_up=lambda: self._met.emit(False))
        else:
            work()

    def _fast(self) -> bool:
        return self._clock() < self._fast_until

    def _dialled_in(self) -> bool:
        """This PC is reachable from the internet in the network it is in now (a white IPv4 with the hub's port open,
        UPnP, or checked from outside): the camera dials in by itself and the hub's peer follows it (WireGuard roaming).
        Then the hub never points the peer at the camera's rendezvous address: that address (behind the drone's
        carrier NAT a dead port) written just after the camera came back overwrote the working one, and the tunnel
        stood until the camera's next keepalive (2026-12-11 bench, PC on a wired white IPv4: 18 s instead of 3)."""
        if self._reach.get("state") not in ("open", "public", "upnp") or self._reach_place != self._net_seen:
            return False
        # the same public IPv4 as the rendezvous sees now: a router that went over to its backup line (another
        # provider, a Starlink) keeps this PC's own addresses, only this changes
        points = self._reach.get("endpoints") or []
        checked = points[0].rsplit(":", 1)[0] if points and not points[0].startswith("[") else ""
        seen = self._publisher.public_ip if self._publisher is not None else ""
        return bool(checked) and checked == seen

    def _starting(self) -> bool:
        import meet as _meet

        return self._clock() - self._started < _meet.FAST_S

    def _agent_answers(self, camera_id, ip) -> bool:
        """The camera's agent answered just now (at its tunnel address or any other): it is there, no packet sent.
        Otherwise a camera is knocked on its SSH port (a TCP connect, no login) once per look — once a minute, every second
        only for a minute after this PC moved — and never while its agent just went silent (_just_lost: the agent is
        the sign). A camera whose agent answers at another of its addresses (the LAN) is never knocked (owner's camera,
        2026-12-09: one «Exit before auth» a minute); its own uhwg keeps the tunnel."""
        import camera_journal

        if camera_journal.agent_alive(ip) or camera_journal.device_agent_alive(camera_id):
            # when it really answered last, not now: an answer counts as fresh for AGENT_FRESH_S, so «now» would add
            # those seconds to the silence before the camera is looked for (2026-12-11 bench: 6 s instead of 3)
            at = max(camera_journal.agent_heard(ip), camera_journal.device_agent_heard(camera_id))
            self._agent_heard[camera_id] = self._clock() - max(0.0, time.monotonic() - at)
            return True
        return False

    def _just_lost(self, camera_id) -> bool:
        """Its agent answered within meet.LOST_FAST_S and has been silent at least meet.LOST_AFTER_S: the camera was
        flying and went silent (a Starlink handover of ~1 s or the agent's own restart does not count)."""
        import meet as _meet

        silent = self._clock() - self._agent_heard.get(camera_id, -1e18)
        return _meet.LOST_AFTER_S <= silent <= _meet.LOST_FAST_S

    def _cameras(self):
        return [(cid, peer) for cid, peer in self._book.items().items() if not cid.startswith(STATION_PREFIX)]

    @Slot()
    def lostLook(self):
        """Every second (owner 2026-12-11, Starlink proposal 4): a camera whose agent stopped answering is looked for in
        the rendezvous at once and then every second (meetTick), not at the next minute's look. Nothing is sent to the
        camera here: its agent's answers (camera_journal) are the only sign looked at."""
        if self._publisher is None or self._member():
            return
        lost = False
        for camera_id, peer in self._cameras():
            if not self._agent_answers(camera_id, peer.get("ip", "")) and self._just_lost(camera_id):
                lost = True
        if lost:
            self._meet_start(publish=False)  # the cameras' records only: this hub's own place on the minute's look

    def _meet_work(self, publish=True) -> bool:
        import meet as _meet

        # This hub's own place: on the minute's look (and every second after this PC moved); a look a lost camera made
        # early (lostLook) only reads the cameras' records.
        if self._drop_relays:  # this PC moved: its old allocations are dead; direct first again
            self._drop_relays = False
            for camera_id in list(self._relays):
                self._stop_relay(camera_id, "pc-moved")
            self._silent_since.clear()
        moved = (
            self._publisher.tick(
                self.hub_key(), self.outside_port(), self._relay_map(), self._legacy_meet(), inside=PORT
            )
            if publish or self._fast()
            else False
        )
        ipv6_here = bool(self._reach.get("ipv6")) or any(e.startswith("[") for e in self.endpoints())
        apply = False
        silent = set()
        for camera_id, peer in self._cameras():
            if self._agent_answers(camera_id, peer["ip"]):
                alive = True
            elif self._just_lost(camera_id):
                alive = False  # its agent just went silent: that is the sign, no knock on its SSH port every second
            else:
                alive = bool(self._alive(peer["ip"]))
            relay = self._relays.get(camera_id)
            if alive:
                self._silent_since.pop(camera_id, None)
                self._relay_note.pop(camera_id, None)
                if (
                    relay is not None
                    and not relay.carrying(RELAY_IDLE_S)
                    and self._clock() - relay.started >= RELAY_IDLE_S
                ):
                    self._stop_relay(camera_id, "direct")  # it answers, but not through the relay: direct again
                    relay = None
                    apply = True
                if relay is None:
                    self._hints.pop(camera_id, None)  # the camera's own handshakes keep its address on the hub
                self._finder.forget(camera_id)
                continue
            silent.add(camera_id)
            since = self._silent_since.setdefault(camera_id, self._clock())
            fast = self._fast() or self._just_lost(camera_id) or self._starting()
            every = _meet.FAST_EVERY_S if fast else _meet.CAMERA_EVERY_S
            point = self._finder.next_endpoint(camera_id, peer["key"], ipv6_here, every)
            if relay is not None and (not relay.alive() or not self._relay_still_good(camera_id, relay, since)):
                self._stop_relay(camera_id, relay.dead or "idle")
                relay = None
                apply = True
            if relay is not None:
                point = relay.endpoint  # through the relay: the hub keeps sending to the bridge
            elif self._finder.notes.get(camera_id) == "found" and self._clock() - since >= RELAY_AFTER_S:
                relay = self._start_relay(camera_id, peer["key"])
                if relay is not None:
                    point = relay.endpoint
                    moved = (
                        self._publisher.tick(
                            self.hub_key(), self.outside_port(), self._relay_map(), self._legacy_meet(), inside=PORT
                        )
                        or moved
                    )
            if point and relay is None and self._dialled_in():
                point = ""  # the camera reaches this PC itself: its own address on the hub is the right one
            if point and point != self._hints.get(camera_id):
                self._hints[camera_id] = point
                apply = True
        for gone in set(self._hints) - set(self._book.items()):
            self._hints.pop(gone, None)
        for gone in set(self._relays) - set(self._book.items()):
            self._stop_relay(gone, "removed")
        self._silent = silent
        self._relay_wanted = any(
            c not in self._relays and self._finder.notes.get(c) == "found" and not self._relay_note.get(c)
            for c in silent
        )
        if apply:
            self._apply()
        return moved

    # --- the relay (turn_relay.py) ---------------------------------------------------------------------------------
    def _relay_map(self) -> dict:
        """Camera id in the rendezvous -> relay address, for the hub's record."""
        import meet as _meet

        out = {}
        peers = self._book.items()
        for camera_id, relay in self._relays.items():
            peer = peers.get(camera_id)
            if peer and relay.address:
                out[_meet.id_for(peer["key"])] = relay.address
        return out

    def _relay_still_good(self, camera_id, relay, since) -> bool:
        """A relay is kept while it carries the camera, or while the camera was silent for less than RELAY_IDLE_S
        since it started; the camera at a new public address gets a new permission (a new relay)."""
        import meet as _meet

        seen = _meet.camera_ipv4(self._finder.seen.get(camera_id))
        if seen and seen != relay.camera_ip:
            return False
        if relay.carrying(RELAY_IDLE_S):
            return True
        return self._clock() - max(since, relay.started) < RELAY_IDLE_S

    def _start_relay(self, camera_id, camera_key):
        """A relay for a silent camera (in the rendezvous' thread: TURN's Allocate blocks a few hundred ms)."""
        import flight_recorder
        import meet as _meet
        import turn_relay

        answer = self._finder.seen.get(camera_id)
        camera_ip = _meet.camera_ipv4(answer)
        if not camera_ip:
            self._relay_note[camera_id] = "no-ipv4"
            return None
        now = self._clock()
        if self.turn_status == 501 and now - self._relay_asked < NO_TURN_AGAIN_S:
            self._relay_note[camera_id] = "no-key"
            return None
        self._relay_asked = now
        try:
            status, ice = self._meet_client.turn(
                self.meet_id(), self._publisher._token.get(), ttl=turn_relay.RELAY_TTL_S
            )
        except (AttributeError, TypeError, OSError):  # a client without relays (tests, an older build's stand-in)
            status, ice = 0, None
        if status:
            self.turn_status = status
        if not ice:
            if status == 501:
                self._relay_note[camera_id] = "no-key"
            else:  # refused; not reached = "later": asked again at the usual pace, nothing said
                self._relay_note[camera_id] = "failed" if status else "later"
            return None
        port = ((answer or {}).get("rec") or {}).get("port") or 0
        make = self._relay_factory or (lambda i, ip, p, h: turn_relay.start(i, ip, p, h))
        relay = make(ice, camera_ip, port if isinstance(port, int) else 0, PORT)
        if relay is None:
            self._relay_note[camera_id] = "failed"
            return None
        relay.started = now
        self._relays[camera_id] = relay
        self._relay_note.pop(camera_id, None)
        flight_recorder.event(
            "relay-on",
            "Камера йде через ретранслятор Cloudflare",
            camera=camera_id,
            relay=relay.address,
            ms=relay.rtt_ms,
        )
        return relay

    def _stop_relay(self, camera_id, why=""):
        import flight_recorder

        relay = self._relays.pop(camera_id, None)
        if relay is None:
            return
        if self._hints.get(camera_id) == relay.endpoint:
            self._hints.pop(camera_id, None)
        relay.stop()
        flight_recorder.event("relay-off", "Ретранслятор знято", camera=camera_id, why=why)

    @Slot(str, result="QVariantMap")
    def relayFor(self, camera_id):
        """«Зв’язок»: {on, ms} when this camera goes through the relay (ms: this PC ↔ the relay)."""
        relay = self._relays.get(str(camera_id))
        if relay is None:
            return {"on": False}
        return {"on": True, "ms": int(relay.rtt_ms), "carrying": bool(relay.carrying())}

    @Property(str, notify=changed)
    def turnKey(self):
        """The rendezvous' TURN key (the outside check and the relay): "missing", "ok" or "" (not known yet)."""
        return {501: "missing", 200: "ok"}.get(self.turn_status, "")

    @Property(str, constant=True)
    def turnHelpUrl(self):
        return TURN_HELP_URL

    def _meet_done(self, moved):
        import meet as _meet

        self._meet_busy = False
        if self._meet_again:  # this PC moved during that look (its publish may have gone out from the old network)
            self._meet_again = False
            QTimer.singleShot(0, self, self.meetTick)
        every = int((_meet.FAST_EVERY_S if self._fast() else _meet.EVERY_S) * 1000)
        if self._silent and self._starting():  # just started, a camera not there yet: looked for every second
            every = int(_meet.FAST_EVERY_S * 1000)
        if self._relay_wanted:  # a silent camera that may need the relay: decided within seconds, not a minute
            every = min(every, RELAY_LOOK_MS)
        if self._meet_timer.interval() != every:
            # Only when it changes: setInterval starts a running timer over, and the every-second look for a lost
            # camera kept putting off the minute's publish of this hub's own address (audit 2.1.48, S8).
            self._meet_timer.setInterval(every)
        if moved:  # this PC's place changed: the cameras' configs get the new addresses (camera_prepare resyncs)
            self.checkReach()
        self.changed.emit()

    # --- this PC changed network: follow it within seconds ----------------------------------------------------------
    @Slot()
    def netLook(self):
        """Every second: this PC's LAN address, IPv6 and gateway (no packet to the internet). A change = it moved."""
        if self._net_busy:
            return
        self._net_busy = True

        def work():
            try:
                seen = tuple(self._net_look())
            except Exception:  # noqa: BLE001 - looked at again in a second
                seen = None
            if seen is not None and seen != self._clash_seen:  # another network: does it sit on the drones' addresses?
                self._clash_seen = seen
                try:
                    self._clash_note = direct_net_clash(_own_networks())
                except Exception:  # noqa: BLE001 - not known: nothing is said
                    self._clash_note = ""
            self._netLooked.emit(seen)

        if self._run_async:
            # one long-lived thread: no Thread.start() on the screen every second
            self._net_worker.submit(work, gave_up=lambda: self._netLooked.emit(None))
        else:
            work()

    def _net_done(self, seen):
        self._net_busy = False
        if self._net_note != self._clash_note:
            self._net_note = self._clash_note
            self.changed.emit()
        if seen is None:
            return
        before, self._net_seen = self._net_seen, seen
        if before is None and self._reach_place is None:
            self._reach_place = seen  # a reach answer from before the first look is about this same network
        if before is not None and not same_place(before, seen):
            self.networkMoved()

    @Slot()
    def networkMoved(self):
        """This PC is in another network now: its new place goes to the rendezvous at once (a KV write only when
        it really changed), the silent cameras are looked for every second for a minute, and the rest of the station
        (connections_runtime: «Адреса станції», the LAN address) follows."""
        import meet as _meet

        self._fast_until = self._clock() + _meet.FAST_S
        self._direct.hurry()
        if self._relays:
            self._drop_relays = True
        self._meet_timer.setInterval(int(_meet.FAST_EVERY_S * 1000))
        self.meetTick()
        self.checkReach()  # the new network's router and port, checked from outside again at once
        self.networkChanged.emit()

    @Slot()
    def reconnect(self):
        """The camera ⚙ «Перепідключити тунель»: what the station does after this PC moved, without the move: this hub's
        place published again, the silent cameras looked for every second for a minute, the router's port (or a
        member's join) checked again and a heartbeat to every camera. Nothing is cut: a relay that carries stays."""
        import meet as _meet

        self._fast_until = self._clock() + _meet.FAST_S
        self._direct.hurry()
        self._meet_timer.setInterval(int(_meet.FAST_EVERY_S * 1000))
        self.meetTick()
        self.checkReach()
        self.heartbeat()

    @Slot()
    def heartbeat(self):
        """One small packet to each camera through the tunnel: the hub's cameras at their hub addresses (the hub only:
        a member's are on the group server PC's hub, which sends them) and, on every station, its own direct cameras
        at their direct addresses. Nothing answers it; uhwg counts the bytes received from each station."""
        self._watch_owner()
        self._say_flying()
        targets = []
        if not self._member() and self.ready():
            targets = [
                peer["ip"]
                for camera_id, peer in self._book.items().items()
                if not camera_id.startswith(STATION_PREFIX) and peer.get("ip")
            ]
        if self._backend is not None and self._state != "installing" and self._direct.book.items():
            keys = set() if self._member() else {p["key"] for p in self._book.items().values()}
            targets += [one["ip"] for one in self._direct.book.items().values() if one["key"] not in keys]
        for ip in targets:
            try:
                if self._heartbeat_send is not None:
                    self._heartbeat_send(ip)
                else:
                    self._beat(ip)
            except OSError:
                pass

    def _beat(self, ip):
        if self._beat_sock is None:
            self._beat_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._beat_sock.setblocking(False)
        self._beat_sock.sendto(b"uh", (ip, HEARTBEAT_PORT))

    @Slot(str, result=str)
    def meetReason(self, camera_id):
        """Why a camera over WireGuard does not answer, in plain words, or "" (nothing known / it answers)."""
        if self._publisher is None or self._member() or camera_id not in self._silent:
            return ""
        if self._publisher.state == "unreachable":
            return "Довідник недоступний: камера не дізнається нову адресу ПК. Перевірте інтернет на ПК."
        if self._publisher.state == "taken":
            return "Довідник не прийняв адресу ПК (інший ключ). Повідомте розробника."
        note = self._finder.notes.get(camera_id, "") if self._finder else ""
        if camera_id in self._relays:
            return "Камера йде через ретранслятор Cloudflare: чекаю, поки вона з’єднається…"
        relay_note = self._relay_note.get(camera_id, "")
        if note == "found" and relay_note == "no-key":
            return NO_TURN_TEXT
        if note == "v6only" or (note == "found" and relay_note == "no-ipv4"):
            return (
                "Камера повідомила довіднику лише IPv6, а прямого шляху немає: ретранслятору потрібна її IPv4."
                " Оновіть прошивку камери Uhiles."
            )
        if note == "found" and relay_note == "failed":
            return "Прямого шляху немає, ретранслятор Cloudflare зараз не відповідає: пробую ще."
        if note == "unknown":
            return "Камера не повідомила, де вона: на дроні немає інтернету або стара прошивка камери."
        if note == "unreachable":
            return "Немає зв’язку з сервером: не знаю, де зараз камера."
        if note == "found":
            if self._reach.get("ok") is False and self._reach.get("state") == "cgnat":
                return "Інтернет ПК не приймає з’єднань (Starlink/SIM): пряме з’єднання з камерою не вдалося."
            if self._reach.get("ok") is False and self._reach.get("state") in (*FORWARD_HELP, "closed-public"):
                return "Роутер ПК не пропускає камеру з інтернету: пряме з’єднання не вдалося (див. «Налаштування сервера»)."
            return "Камеру знайдено, з’єднуюся… (якщо довго — пряме з’єднання між ними не виходить)"
        return ""


DIRECT_NET = ipaddress.ip_network("10.64.0.0/12")
NET_CLASH_TEXT = (
    "Мережа цього ПК ({net}) має ті самі адреси, що й мережа дронів (10.64.0.0 – 10.79.255.255). Поки WireGuard"
    " станції працює, пристрої вашої мережі з такими адресами недоступні з цього ПК, а дрон з такою ж адресою може"
    " не відповідати. Повідомте розробника."
)


def _own_networks() -> list:
    """(interface, address, mask) of every IPv4 address of this PC; blocking, cheap."""
    import pc_adapters

    return [(a.name, address, mask) for a in pc_adapters.read() for address, mask in a.ipv4 if mask]


def direct_net_clash(networks) -> str:
    """A network of this PC itself (not the tunnel's) that overlaps the drones' network: what the pilot is told, ""
    when there is none. The tunnel's route is the narrower one, so Windows sends those addresses into the tunnel.
    Only the PC's own addresses are looked at: a route of a company VPN without an address in it is not seen."""
    for name, address, mask in networks:
        if str(name).lower() == TUNNEL.lower():
            continue
        try:
            net = ipaddress.ip_network(f"{address}/{mask}", strict=False)
        except ValueError:
            continue
        if net.version == 4 and net.prefixlen > 0 and net.overlaps(DIRECT_NET):
            return NET_CLASH_TEXT.format(net=str(net))
    return ""


def _gather():
    """(LAN IPv4, global IPv6) of this PC; blocking, cheap (no packet sent)."""
    import ipv6_check
    import push_video as pv

    try:
        v6 = ipv6_check.pc_address() or ""
    except OSError:
        v6 = ""
    return pv.lan_address() or "", v6


def _gateway() -> str:
    """This PC's way to the internet: «gateway/interface/gateway MAC» (Windows), "" elsewhere or when unknown. A new
    Wi-Fi often has the same addresses as the old one; its router's MAC differs."""
    if sys.platform != "win32":
        return ""
    import ctypes
    import struct
    from ctypes import wintypes

    class Row(ctypes.Structure):  # MIB_IPFORWARDROW
        _fields_ = [
            (name, wintypes.DWORD)
            for name in (
                "dest",
                "mask",
                "policy",
                "hop",
                "index",
                "type",
                "proto",
                "age",
                "hop_as",
                "m1",
                "m2",
                "m3",
                "m4",
                "m5",
            )
        ]

    try:
        api = ctypes.windll.iphlpapi
        row = Row()
        if api.GetBestRoute(struct.unpack("<I", socket.inet_aton("1.1.1.1"))[0], 0, ctypes.byref(row)) != 0:
            return ""
        mac, size = (ctypes.c_ubyte * 8)(), wintypes.ULONG(8)
        text = ""
        if row.hop and api.SendARP(row.hop, 0, mac, ctypes.byref(size)) == 0:
            text = ":".join(f"{b:02x}" for b in mac[: size.value])
        return f"{socket.inet_ntoa(struct.pack('<I', row.hop))}/{row.index}/{text}"
    except (OSError, AttributeError, ValueError):
        return ""


def same_place(before, seen) -> bool:
    """This PC is where it was: the same addresses and gateway. The gateway's MAC read now and then fails (SendARP):
    an empty MAC on either side is no move, or the hub would look for its cameras every second for ever."""
    before, seen = tuple(before or ()), tuple(seen or ())
    if before == seen:
        return True
    if len(before) != len(seen) or not before or before[:-1] != seen[:-1]:
        return False
    a, b = str(before[-1]).split("/"), str(seen[-1]).split("/")
    if len(a) != 3 or len(b) != 3 or a[:2] != b[:2]:
        return False
    return not a[2] or not b[2]


def _agent_alive(ip) -> bool:
    """The camera's agent answered at this very address just now (camera_journal; no packet sent)."""
    import camera_journal

    return camera_journal.agent_alive(ip)


def _alive(host, port=22, timeout=2.0) -> bool:
    """Does the camera answer over the tunnel? Its SSH port answering (or refusing) is enough; nothing is sent."""

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except ConnectionRefusedError:
        return True
    except OSError:
        return False


def _http_download(url, target):
    import urllib.request

    from version import VERSION

    request = urllib.request.Request(url, headers={"User-Agent": "FPV-Uhyliant/" + VERSION})
    with urllib.request.urlopen(request, timeout=120) as response, open(target, "wb") as out:
        while True:
            chunk = response.read(1 << 16)
            if not chunk:
                break
            out.write(chunk)
