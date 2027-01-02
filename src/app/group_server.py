"""Group server on the owner's station: join requests, members, the group's cameras and settings.

The group's network is WireGuard only (owner, 2026-12-08: ZeroTier removed from the station). This PC is the hub
(wireguard_hub): approved stations of the group are its clients at 10.47.0.n, the server itself at 10.47.0.1. Anyone
with the invitation code may enter the hub's lobby (a key made from the code's secret), which reaches only the join
request. A joining station sends its call sign, e-mail, station name and its own WireGuard key over the lobby; the
owner approves or declines; an approved station gets its own address on the hub.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import invite_code
import json_store
import who_flies
from json_store import read_json, write_bytes_atomic, write_json_atomic
from plain_names import plain_name

PORT = 47600
MAX_PENDING = 20
MAX_BODY = 65536  # a join request and the other small calls
# Settings are sent whole: up to SETTINGS_FILES files of up to SETTINGS_FILE characters each (a file
# over that is refused, never cut). JSON may escape every character as \uXXXX (6 bytes).
SETTINGS_FILES = 20
SETTINGS_FILE = 200_000
MAX_SETTINGS_BODY = 4 * 1024 * 1024
# Wrong passwords: after FREE_TRIES, each next try waits twice as long (up to MAX_WAIT seconds),
# counted per e-mail and per sender; only a few password checks run at once.
FREE_TRIES = 5
FIRST_WAIT = 30
MAX_WAIT = 900
PARALLEL_CHECKS = 2
FLIGHT_HOLD = 45
FLIGHT_KEEP_S = 60  # a flight that goes on is written this often
NOT_CLEARED = 'Станції групи ще не зняті з сервера на цьому ПК. Натисніть ще раз.'
REMOVED_KEPT = 200  # the cameras deleted from the group the server remembers, so that no old copy brings one back
KEY_JOURNAL = 200  # the hub-key changes the server remembers (audit B1)
CAMERA_KEYS = (
    'id',
    'name',
    'type',
    'host',
    'port',
    'connection',
    'identity',
    'streams',
    'links',
    'archived',
    'updatedAt',
)  # addedBy / addedNode / changedBy are the server's own


def prepared_at(record) -> int:
    """When a station prepared this camera (its record's own mark); 0 = never."""
    identity = record.get('identity') if isinstance(record.get('identity'), dict) else {}
    prepared = identity.get('prepared') if isinstance(identity.get('prepared'), dict) else {}
    try:
        return int(prepared.get('at') or 0)
    except (TypeError, ValueError):
        return 0


# The station's WireGuard hub (wireguard_hub.WireGuardHub.remove), set by main: a member's «Втрачено» takes the
# lost camera's key off the hub on this PC.
WIREGUARD_REMOVE = None
# The group's WireGuard hub on this PC (wireguard_hub.WireGuardHub, set by the station): members' stations and their
# cameras with our firmware join it (station_join / camera_join / info).
WIREGUARD_HUB = None

# The group's network: WireGuard only (this PC is the hub, the member stations are its clients, invite_code carries
# the hub's key and addresses).
WIREGUARD = 'wireguard'
STATION_PREFIX = 'station:'  # wireguard_hub's peers that are member stations
LOBBY = 'lobby'  # the sender of a join request in a WireGuard group's lobby (no station yet)


ALIVE_S = 90  # a member station is «at work on the hub» this long after it last asked the server (it asks every 15 s)


def wg_node(key):
    """A member station's id in the group, from its WireGuard public key (10 hex digits: the rest of the group's data
    is kept by it)."""
    import wireguard_hub

    key = str(key or '').strip()
    if not wireguard_hub.valid_key(key):
        return ''
    node = hashlib.sha256(key.encode('ascii')).hexdigest()[:10]
    return node if node != '0' * 10 else '0000000001'


PBKDF2_ROUNDS = 200_000
MIN_PASSWORD = 8


def hash_password(password, salt=None):
    """(salt, hash) of a pilot's password; the password itself is never kept."""
    import hashlib
    import secrets as _secrets

    salt = salt or _secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', str(password).encode('utf-8'), bytes.fromhex(salt), PBKDF2_ROUNDS)
    return salt, digest.hex()


def check_password(password, salt, expected):
    return bool(salt and expected) and hmac.compare_digest(hash_password(password, salt)[1], expected)


def norm_email(value):
    return str(value or '').strip().lower()[:120]


def clean(value, limit=60):
    return plain_name(value, limit)


class SealedKeys:
    """The invitation secret and the pilots' password hashes, never in a plain file.

    They are encrypted (AES-GCM) into <state>.keys with a random key that lives in the Windows
    Credential Manager of this user (vault). Without a vault they stay in memory only.

    ``unread``: the file is there but could not be opened NOW (Credential Manager did not answer, the file is locked).
    «No keys» and «not read yet» are two things (audit 2.1.48, S18): nothing is saved over an unread file.
    """

    READ_AGAIN_S = 3.0

    def __init__(self, path, vault):
        self.path = Path(path)
        self.vault = vault
        self.unread = False
        self._retry_at = 0.0
        self.name = 'group/' + hashlib.sha256(str(self.path.resolve()).encode('utf-8')).hexdigest()[:24]

    @property
    def persistent(self):
        return bool(self.vault is not None and getattr(self.vault, 'available', True))

    def _key(self, create):
        """The stored key. A new one only when the vault surely has none: a vault that fails to
        answer must never lead to a new key overwriting the stored one (the secrets would be lost)."""
        try:
            key = self.vault.get(self.name)
        except Exception:
            raise OSError('the key vault did not answer') from None
        if key is None and create:
            key = os.urandom(32)
            self.vault.put(self.name, key)
        return key

    def load(self):
        if not self.persistent:
            return {}
        self.unread = False
        try:
            sealed = self.path.read_bytes()
            key = self._key(False)
        except FileNotFoundError:
            return {}
        except OSError:
            self.unread, self._retry_at = True, time.monotonic() + self.READ_AGAIN_S
            return {}
        keys = self._open(sealed, key)
        if keys is not None:
            return keys
        # Damaged, or its key is gone from the vault: nothing opens it any more. Kept aside, never written over.
        copy = self._second_copy()
        keys = self._open(copy, key)
        if not json_store.set_aside(self.path):
            self.unread, self._retry_at = True, time.monotonic() + self.READ_AGAIN_S
            return {}
        if keys is not None:
            try:
                write_bytes_atomic(self.path, copy)
            except OSError:
                pass  # the next save writes them
        json_store.tell(self.path, keys is not None)
        return keys or {}

    def _second_copy(self):
        try:
            return json_store.copy_path(self.path).read_bytes()
        except OSError:
            return b''

    @staticmethod
    def _open(sealed, key):
        if not key or len(sealed) < 13:
            return None
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        try:
            keys = json.loads(AESGCM(bytes(key)).decrypt(sealed[:12], sealed[12:], None).decode('utf-8'))
        except Exception:  # noqa: BLE001 - cut, zeroed or sealed with another key
            return None
        return keys if isinstance(keys, dict) else None

    def due(self):
        """An unread file: is it time to read it again?"""
        return self.unread and time.monotonic() >= self._retry_at

    def save(self, keys):
        if not self.persistent or self.unread:
            return False
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        try:
            key = self._key(True)
        except OSError:
            return False
        if not key:
            return False
        nonce = os.urandom(12)
        sealed = nonce + AESGCM(bytes(key)).encrypt(nonce, json.dumps(keys).encode('utf-8'), None)
        write_bytes_atomic(self.path, sealed)
        return True


class GroupServerState:
    """The server's members, requests and cameras (JSON); its secrets sealed apart."""

    def __init__(self, path, clock=time.time, vault=None):
        self.path = Path(path)
        self.clock = clock
        self.last_problem = ''  # the real reason of the last failed creation, for «Звіти»
        self.lock = threading.RLock()
        self.data = read_json(self.path, {})
        if not isinstance(self.data, dict):
            self.data = {}
        # A flight kept from before a restart holds no longer than a fresh one, also when the PC's clock was set back.
        latest, cut = self.clock() + FLIGHT_HOLD, False
        aside = [f for kept in (self.data.get('flightsAside') or {}).values() for f in kept.values()]
        for flight in [*(self.data.get('flights') or {}).values(), *aside]:
            if isinstance(flight, dict) and flight.get('until', 0) > latest:
                flight['until'], cut = latest, True
        self.data.setdefault('members', {})
        self.data.setdefault('requests', {})
        self._norm_emails()
        self.sealed = SealedKeys(self.path.with_name(self.path.name + '.keys'), vault)
        self.keys = self.sealed.load()
        self.keys.setdefault('pilots', {})
        self.keys.setdefault('requests', {})
        self.keys['pilots'] = {norm_email(k): v for k, v in self.keys['pilots'].items()}
        self.failures = {}  # e-mail or node -> (wrong tries, not before)
        self.heard = {}  # node -> when its station last asked this server anything (memory only)
        self._flights_kept = -1e9  # when the flights were last written
        self._ended = {}  # (node, camera) -> the mark of its last flight that ended (memory only)
        if cut:
            self._keep_flights()  # cut once: the next load does not start the time anew
        self.checks = threading.BoundedSemaphore(PARALLEL_CHECKS)

    def _norm_emails(self):
        """Older records may keep an e-mail as typed (capitals): one lower-case form everywhere."""
        for member in self.data['members'].values():
            if isinstance(member, dict) and member.get('email'):
                member['email'] = norm_email(member['email'])
        pilots = self.data.get('pilots')
        if isinstance(pilots, dict):
            self.data['pilots'] = {
                norm_email(k): dict(v, email=norm_email(v.get('email') or k))
                for k, v in pilots.items()
                if isinstance(v, dict)
            }
        for req in self.data['requests'].values():
            if isinstance(req, dict) and req.get('email'):
                req['email'] = norm_email(req['email'])

    # --- storage --------------------------------------------------------------
    def _keep_flights(self):
        """The flights' last word outlives this program (``silent_flights``). The secrets are not touched, and a full disk
        refuses nobody his camera."""
        try:
            write_json_atomic(self.path, self.data, ensure_ascii=False, indent=1)
            self._flights_kept = self.clock()
        except OSError:
            pass

    def save(self):
        with self.lock:
            write_json_atomic(self.path, self.data, ensure_ascii=False, indent=1)
            self._keys_read()
            self.sealed.save(self.keys)

    def _keys_read(self):
        """True when the secrets are the stored ones. Read again after a failure (audit 2.1.48, S18): what was changed
        meanwhile stays changed, what was removed stays removed, the rest comes back from the file."""
        if not self.sealed.unread:
            return True
        with self.lock:
            if not self.sealed.due():
                return not self.sealed.unread
            stored = self.sealed.load()
            if self.sealed.unread:
                return False
            for kind in ('pilots', 'requests'):
                known = self.data.get(kind) or {}
                old = {norm_email(k) if kind == 'pilots' else k: v for k, v in (stored.get(kind) or {}).items()}
                self.keys[kind] = {**{k: v for k, v in old.items() if k in known}, **self.keys[kind]}
            if self.data.get('created') and stored.get('wgSecret'):
                self.keys.setdefault('wgSecret', stored['wgSecret'])
            if stored.get('cameraPassword'):
                self.keys['cameraPassword'] = stored['cameraPassword']
            return True

    def password_of(self, email):
        salt, digest = (self.keys['pilots'].get(email) or ['', ''])[:2]
        return salt, digest

    def set_password(self, email, salt, digest):
        self.keys['pilots'][email] = [salt, digest]

    @property
    def network(self):
        return WIREGUARD

    @property
    def ready(self):
        self._keys_read()
        # A group made by an older build on ZeroTier has no WireGuard secret: not ready, made again (dev only).
        return bool(self.data.get('nodeId') and self.data.get('created') and self.keys.get('wgSecret'))

    @property
    def node_id(self):
        return self.data.get('nodeId', '')

    def invite(self):
        hub = WIREGUARD_HUB
        if not self.ready or hub is None:
            return ''
        try:
            return invite_code.make_wireguard(self.keys['wgSecret'], hub.hub_key(), hub.endpoints())
        except (ValueError, TypeError):
            return ''

    def wireguard_answer(self, node):
        """What an approved station needs: its address on the hub and the hub's details."""
        hub = WIREGUARD_HUB
        member = self.data['members'].get(node) or {}
        info = hub.info() if hub is not None else {}
        return {
            'status': 'approved',
            'network': WIREGUARD,
            'wgAddress': member.get('wgAddress', ''),
            'hubKey': info.get('hubKey', ''),
            'endpoints': info.get('endpoints') or [],
            'serverNode': self.node_id,
            'serverName': self.data.get('name', ''),
            'serverOwner': self.owner_callsign(),
        }

    # --- creation ---------------------------------------------------------------
    def create(self, name, owner, password=''):
        """The group on this PC's WireGuard hub (the runtime sets the hub up first). Returns '' or a reason."""
        with self.lock:
            if self.ready:
                return ''
            if self.sealed.unread:
                self.last_problem = 'keys: Credential Manager did not answer'
                return 'Windows ще не віддала ключі групи. Спробуйте ще раз за кілька секунд.'
            hub = WIREGUARD_HUB
            key = hub.hub_key() if hub is not None else ''
            node = wg_node(key)
            if not node:
                return 'Хаб WireGuard на цьому ПК не працює. Спробуйте ще раз.'
            secret = self.keys.get('wgSecret') or invite_code.new_wireguard_secret()
            if not hub.set_lobby(invite_code.lobby_keys(secret)[1]):
                self.last_problem = 'lobby: the hub did not take the lobby key'
                return 'Хаб WireGuard не прийняв мережу групи. Спробуйте ще раз.'
            import wireguard_hub

            self.keys['wgSecret'] = secret
            self.data.update(
                name=clean(name) or 'FPV Uhyliant',
                nodeId=node,
                network=WIREGUARD,
                created=int(self.clock()),
            )
            email = norm_email(owner.get('email'))
            pilots = self.data.setdefault('pilots', {})
            if email and email not in pilots:
                pilots[email] = {'callsign': clean(owner.get('callsign'), 40), 'email': email}
                if password:
                    self.set_password(email, *hash_password(password))
            self.data['members'][node] = dict(
                owner, email=email, nodeId=node, role='owner', since=int(self.clock()), wgAddress=wireguard_hub.HUB_IP
            )
            self.save()
            return ''

    def delete_group(self, lobby=True, flies=lambda: '', last=False) -> str:
        """The owner deleted the group: its member stations come off the hub, and its lobby when it is the active
        group's (the hub has one lobby); this PC's own cameras stay. flies: who flies now, asked under the lock, so that
        no station can take a camera between the answer and its leaving the hub's list. '' = done, NOT_CLEARED = the
        hub did not take the new list, else what ``flies`` said; both times nothing is changed. A station whose tunnel
        may still work must stay a member, or its word of a flight is refused and the next list cuts it in the air.
        last: the hub failed before and the person goes on: they are off the list whatever it says now."""
        hub = WIREGUARD_HUB
        with self.lock:
            why = flies()
            if why:
                return why
            stations = [n for n, m in self.data['members'].items() if m.get('role') != 'owner']
            on_hub = hub.stations_kept(stations) if hub is not None else None
            secret = self.keys.pop('wgSecret', None)
            group = {key: self.data.pop(key) for key in ('created', 'network') if key in self.data}
            self.save()
            for node in stations if hub is not None else ():
                hub.remove_station(node, apply=False)
        # The hub is told once, outside the lock (code audit 2.1.26, C1): its SYSTEM task waits up to ~60 s, and the
        # group's server must not stand meanwhile. Blocking: a worker thread only.
        if hub is None or not (lobby or stations):
            return ''
        try:
            done = hub.set_lobby('') if lobby else hub.apply_peers()
            # Not set up here, or this PC is another group's member: nobody is on its own hub.
            done = done or not hub.ready() or hub.member_now()
        except Exception:  # noqa: BLE001 - its stations may still be on the hub: not silently
            done = False
        if done:
            return ''
        if not last:
            with self.lock:
                if not self.data.get('created'):  # else a new group was made here meanwhile
                    hub.stations_back(on_hub, set(self.data['members']))  # not who was removed meanwhile
                    self.data.update(group)
                    if secret:
                        self.keys['wgSecret'] = secret
                    self.save()
        return NOT_CLEARED

    def new_code(self):
        with self.lock:
            # A new lobby key too: the old code no longer even reaches the lobby.
            self.keys['wgSecret'] = invite_code.new_wireguard_secret()
            lobby = invite_code.lobby_keys(self.keys['wgSecret'])[1]
            hub = WIREGUARD_HUB
            if hub is not None:
                threading.Thread(target=hub.set_lobby, args=(lobby,), daemon=True).start()
            self.save()

    # --- requests -------------------------------------------------------------------
    def _waiting(self, *who):
        now = self.clock()
        return any(self.failures.get(k, (0, 0))[1] > now for k in who if k)

    def _failed(self, *who):
        now = self.clock()
        for k in who:
            if not k:
                continue
            count = self.failures.get(k, (0, 0))[0] + 1
            wait = 0 if count < FREE_TRIES else min(MAX_WAIT, FIRST_WAIT * 2 ** (count - FREE_TRIES))
            self.failures[k] = (count, now + wait)
        if len(self.failures) > 1000:  # forget the oldest
            for k in sorted(self.failures, key=lambda k: self.failures[k][1])[:500]:
                self.failures.pop(k, None)

    def request(self, node, body):
        """A join request from a station in the lobby. Returns (http status, answer).

        The password is checked (and hashed) outside the lock: it takes a noticeable time, and the
        owner's station takes the same lock every few seconds."""
        email = norm_email(body.get('email'))
        password = str(body.get('password') or '')
        wg_key = ''
        with self.lock:
            if not self.ready:
                return 503, {'error': 'not-ready'}
            secret = self.keys.get('wgSecret', '')
            if not secret or not hmac.compare_digest(str(body.get('secret', '')), secret):
                self._failed('node:' + node)
                return 403, {'error': 'code'}
            # The station is known by its own WireGuard key (the lobby's sender is anyone with the code).
            wg_key = clean(body.get('wgKey'), 64)
            node = wg_node(wg_key)
            if not node:
                return 400, {'error': 'key'}
            if node in self.data['members']:
                member = self.data['members'][node]
                if member.get('role') != 'owner' and not self._admit(node, member, '', wg_key):
                    return 503, {'error': 'hub'}
                return 200, dict(self.wireguard_answer(node), requestId='')
            for rid, req in self.data['requests'].items():
                if req['nodeId'] == node and req['status'] == 'pending':
                    return 200, {'requestId': rid, 'status': 'pending'}
            pending = sum(1 for r in self.data['requests'].values() if r['status'] == 'pending')
            if pending >= MAX_PENDING:
                return 429, {'error': 'busy'}
            if self._waiting('mail:' + email, 'node:' + node):
                return 429, {'error': 'wait'}
            pilot = self.data.setdefault('pilots', {}).get(email)
            salt, digest = self.password_of(email) if pilot is not None else ('', '')
            if pilot is None:
                callsign = clean(body.get('callsign'), 40)
                if not callsign:
                    return 400, {'error': 'callsign'}
                if len(password) < MIN_PASSWORD:
                    return 400, {'error': 'password-short'}
        if not self.checks.acquire(blocking=False):
            return 429, {'error': 'busy'}
        try:
            if pilot is not None:
                ok = check_password(password, salt, digest)
            else:
                salt, digest = hash_password(password)
        finally:
            self.checks.release()
        with self.lock:
            if pilot is not None:
                # A pilot of the group signs in on another PC: no approval needed, the password is enough.
                if not ok:
                    self._failed('mail:' + email, 'node:' + node)
                    return 403, {'error': 'password'}
                self.failures.pop('mail:' + email, None)
                self.failures.pop('node:' + node, None)
                if not self._admit(node, pilot, clean(body.get('stationName'), 40), wg_key):
                    return 503, {'error': 'hub'}
                return 200, dict(self.wireguard_answer(node), requestId='')
            # The state may have changed while the password was hashed.
            for rid, req in self.data['requests'].items():
                if req['nodeId'] == node and req['status'] == 'pending':
                    return 200, {'requestId': rid, 'status': 'pending'}
            if sum(1 for r in self.data['requests'].values() if r['status'] == 'pending') >= MAX_PENDING:
                return 429, {'error': 'busy'}
            rid = uuid.uuid4().hex[:12]
            self.data['requests'][rid] = {
                'nodeId': node,
                **({'wgKey': wg_key} if wg_key else {}),
                'callsign': callsign,
                'email': email,
                'stationName': clean(body.get('stationName'), 40),
                'status': 'pending',
                'at': int(self.clock()),
            }
            self.keys['requests'][rid] = [salt, digest]
            self.save()
            return 200, {'requestId': rid, 'status': 'pending'}

    def request_status(self, node, rid):
        with self.lock:
            req = self.data['requests'].get(rid)
            # The lobby is shared by everyone with the code: the request's id (random) is the proof.
            if req is None or (req['nodeId'] != node and node != LOBBY):
                return 404, {'error': 'unknown'}
            answer = {
                'requestId': rid,
                'status': req['status'],
                'serverName': self.data.get('name', ''),
                'serverOwner': self.owner_callsign(),
            }
            if req['status'] == 'approved':
                answer.update(self.wireguard_answer(req['nodeId']))
            return 200, answer

    def _admit(self, node, pilot, station_name, wg_key=''):
        hub = WIREGUARD_HUB
        address = hub.add_station(node, wg_key) if hub is not None else ''
        if not address:
            return False
        extra = {'wgAddress': address, 'wgKey': wg_key}
        old = self.data['members'].get(node, {})
        self.data['members'][node] = {
            'nodeId': node,
            'callsign': pilot.get('callsign', ''),
            'email': pilot.get('email', ''),
            'stationName': station_name or old.get('stationName', ''),
            'role': old.get('role', 'pilot'),
            'since': old.get('since', int(self.clock())),
            **extra,
        }
        self.save()
        return True

    def decide(self, rid, approve):
        with self.lock:
            req = self.data['requests'].get(rid)
            if req is None or req['status'] != 'pending':
                return False
            if approve:
                pilots = self.data.setdefault('pilots', {})
                pilot = pilots.get(req['email']) or {'callsign': req['callsign'], 'email': req['email']}
                if not self._admit(req['nodeId'], pilot, req['stationName'], req.get('wgKey', '')):
                    return False
                if req['email']:
                    if req['email'] not in pilots:
                        self.set_password(req['email'], *(self.keys['requests'].get(rid) or ['', '']))
                    pilots[req['email']] = pilot
            req['status'] = 'approved' if approve else 'declined'
            self.keys['requests'].pop(rid, None)
            self.save()
            return True

    # --- pilots: passwords, settings ---------------------------------------------------
    def pilot_of(self, node):
        member = self.member(node)
        return self.data.setdefault('pilots', {}).get(member.get('email', '')) if member else None

    def owner_callsign(self):
        return next((m.get('callsign', '') for m in self.data['members'].values() if m.get('role') == 'owner'), '')

    def pilots(self):
        stations = {}
        for member in self.data['members'].values():
            stations.setdefault(member.get('email', ''), []).append(member)
        owner = next((m.get('email') for m in self.data['members'].values() if m.get('role') == 'owner'), '')
        return [
            {
                'email': p['email'],
                'callsign': p.get('callsign', ''),
                'owner': p['email'] == owner,
                'stations': len(stations.get(p['email'], [])),
            }
            for p in sorted(self.data.setdefault('pilots', {}).values(), key=lambda p: p.get('callsign', ''))
        ]

    def change_password(self, node, old, new):
        with self.lock:
            pilot = self.pilot_of(node)
            if pilot is None:
                return 403, {'error': 'member'}
            if self._waiting('node:' + node):
                return 429, {'error': 'wait'}
            email = pilot['email']
            salt, digest = self.password_of(email)
            if len(str(new or '')) < MIN_PASSWORD:
                return 400, {'error': 'password-short'}
        if not self.checks.acquire(blocking=False):
            return 429, {'error': 'busy'}
        try:
            ok = not digest or check_password(old, salt, digest)
            fresh = hash_password(new) if ok else None
        finally:
            self.checks.release()
        with self.lock:
            if not ok:
                self._failed('node:' + node)
                return 403, {'error': 'password'}
            if self.password_of(email) != (salt, digest):
                return 409, {'error': 'changed'}
            self.set_password(email, *fresh)
            self.save()
            return 200, {'ok': True}

    def remove_pilot(self, email):
        """Take a pilot out of the group: every station of the pilot loses the network."""
        with self.lock:
            email = norm_email(email)
            nodes = [n for n, m in self.data['members'].items() if m.get('email') == email and m.get('role') != 'owner']
            if any(m.get('email') == email and m.get('role') == 'owner' for m in self.data['members'].values()):
                return False
            if (self.flying_nodes() | self.silent_nodes()).intersection(nodes):
                return False
            for node in nodes:
                self.remove(node)
            self.data.setdefault('pilots', {}).pop(email, None)
            self.keys['pilots'].pop(email, None)
            self.save()
            return True

    def settings(self, node, scope):
        """('me'|'group') settings blob kept on the server."""
        with self.lock:
            if scope == 'group':
                return 200, dict(self.data.get('groupSettings') or {'files': {}, 'at': 0})
            pilot = self.pilot_of(node)
            if pilot is None:
                return 403, {'error': 'member'}
            return 200, dict(pilot.get('settings') or {'files': {}, 'at': 0})

    def put_settings(self, node, scope, body):
        with self.lock:
            files = body.get('files')
            try:
                at = int(body.get('at') or 0)
            except (TypeError, ValueError):
                return 400, {'error': 'settings'}
            member = self.member(node)
            if not isinstance(files, dict) or member is None:
                return 400, {'error': 'settings'}
            # Files are taken whole or refused: a cut file would break every station it reaches.
            if len(files) > SETTINGS_FILES or any(
                not isinstance(k, str) or len(k) > 60 or not isinstance(v, str) or len(v) > SETTINGS_FILE
                for k, v in files.items()
            ):
                return 413, {'error': 'too-large'}
            files = dict(files)
            if scope == 'group':
                # The group's settings reach every station (which restarts with them): only the owner.
                if member.get('role') != 'owner':
                    return 403, {'error': 'owner'}
                current = self.data.get('groupSettings') or {'files': {}, 'at': 0}
                target = self.data
                key = 'groupSettings'
            else:
                target = self.pilot_of(node)
                if target is None:
                    return 403, {'error': 'member'}
                current = target.get('settings') or {'files': {}, 'at': 0}
                key = 'settings'
            if at <= int(current.get('at') or 0):
                return 200, dict(current, kept='newer')
            target[key] = {'files': files, 'at': at}
            self.save()
            return 200, target[key]

    def remove(self, node):
        """Take a station out of the group: it loses its place on the hub at once. Never while it flies (its drone's
        link goes over this hub; audit 2.1.48 F8): False, nothing changed."""
        with self.lock:
            member = self.data['members'].get(node)
            if member is None or member.get('role') == 'owner' or node in self.flying_nodes() | self.silent_nodes():
                return False
            hub = WIREGUARD_HUB
            if hub is not None:
                hub.remove_station(node)
            del self.data['members'][node]
            # It knew every group camera's password: each gets a new one, put on it on the ground (camera_prepare).
            self._rotate_cameras()
            self.save()
            return True

    # --- who may vouch for a camera (flash_mark) ---------------------------------------
    def flash_trust(self):
        """The current members' public flash keys and every mark a member registered. A removed station's key
        is left out (its new marks are refused), the marks it registered stay (owner, 2026-12-05: the cameras it
        flashed stay in the group)."""
        with self.lock:
            members = self.data.get('members', {})
            keys = [v['pub'] for n, v in self.data.get('flashKeys', {}).items() if n in members and v.get('pub')]
            return {'keys': sorted(keys), 'marks': sorted(self.data.get('flashMarks', {}))}

    def put_flash(self, node, body):
        """A member's station sends its public key and the marks it wrote onto cameras."""
        import flash_mark

        with self.lock:
            if self.member(node) is None or not isinstance(body, dict):
                return 403, {'error': 'member'}
            changed = 'flashKeys' not in self.data or 'flashMarks' not in self.data
            keys = self.data.setdefault('flashKeys', {})
            pub = str(body.get('pub') or '')
            if 40 <= len(pub) <= 64 and all(c.isalnum() or c in '-_' for c in pub):
                if (keys.get(node) or {}).get('pub') != pub:
                    keys[node] = {'pub': pub, 'since': int(self.clock())}
                    changed = True
            mine = (keys.get(node) or {}).get('pub', '')
            marks = self.data.setdefault('flashMarks', {})
            for mark in (body.get('marks') or [])[:50] if isinstance(body.get('marks'), list) else []:
                if isinstance(mark, dict) and mine and mark.get('pub') == mine and flash_mark.signature_ok(mark):
                    digest = flash_mark.digest(mark)
                    if digest not in marks:
                        marks[digest] = {'node': node, 'at': int(self.clock())}
                        changed = True
            if len(marks) > 20000:
                for old in sorted(marks, key=lambda d: marks[d].get('at', 0))[: len(marks) - 20000]:
                    del marks[old]
            if changed:  # every 5 s from every station: saved (JSON + sealed keys) only when something is new
                self.save()
        return 200, self.flash_trust()

    # --- the group cameras' hidden passwords (owner, 2026-12-21: one per camera; was one for all) ------------
    def camera_password(self, node, rotate=False, camera='', propose=None):
        """The group cameras' passwords for a station of the group: {gens: the old shared ones (logins only),
        cameras: {id: gens, newest last}}; sealed with the other secrets. propose: {id: gens} of a station's cameras
        the server has none for yet (the first one heard is kept). rotate: «Втрачено» of `camera` on any station of
        the group (a new one for that camera), or «Вийти на всіх інших ПК» of the owner (camera '': every camera)."""
        import camera_passwords as cp

        with self.lock:
            member = self.member(node)
            if member is None:
                return 403, {'error': 'member'}
            if not self._keys_read():
                return 503, {'error': 'vault'}  # the server has passwords it cannot read now: never «none yet»
            record = self.keys.get('cameraPassword') or {}
            gens = cp.clean_gens(record.get('gens'))
            cams = cp.clean_cameras(record.get('cams'))
            changed = False
            for device_id, offered in cp.clean_cameras(propose).items():
                if device_id not in cams and len(cams) < cp.MAX_CAMERAS:
                    cams[device_id] = offered[-1:]
                    changed = True
            if rotate and camera:
                if not cp.valid_id(camera):
                    return 400, {'error': 'camera'}
                cams[camera] = (cams.get(camera, []) + [cp.new_gen(self.clock, cams.get(camera, []))])[-cp.KEEP :]
                changed = True
            elif rotate:
                if member.get('role') != 'owner':
                    return 403, {'error': 'owner'}
                changed = self._rotate_cameras(cams) or changed
            if changed:
                self.keys['cameraPassword'] = {'gens': gens, 'cams': cams}
                if not self.sealed.save(self.keys) and self.sealed.persistent:
                    return 503, {'error': 'vault'}  # never a password that is lost at the next start
            return 200, {'gens': gens, 'cameras': cams}

    def _rotate_cameras(self, cams=None):
        """Every group camera a new password (a station that knew them left the group). Under the lock; True when any
        changed. cams: the dict to change (else the stored one, saved by the caller)."""
        import camera_passwords as cp

        own = cams is None
        if own:
            record = self.keys.get('cameraPassword') or {}
            cams = cp.clean_cameras(record.get('cams'))
        removed = self.data.setdefault('removed', {})
        for device_id in list(cams):
            if device_id in removed:
                # Nobody puts a new password on a camera that left the group: its own must stay known, however many
                # times the others change. It gets a new one when it is added again.
                removed[device_id]['rotate'] = True
                continue
            cams[device_id] = (cams[device_id] + [cp.new_gen(self.clock, cams[device_id])])[-cp.KEEP :]
        if own and cams:
            self.keys['cameraPassword'] = {'gens': cp.clean_gens(record.get('gens')), 'cams': cams}
        return bool(cams)

    # --- the group's cameras and who flies them ----------------------------------------
    def member(self, node):
        return self.data['members'].get(node)

    def set_station_name(self, node, name):
        """A station renamed itself (its own «Назва цієї станції»): the group's list shows the new name at once."""
        name = clean(name, 40)
        with self.lock:
            member = self.data['members'].get(node)
            if member is None:
                return 403, {'error': 'member'}
            if member.get('stationName', '') != name:
                member['stationName'] = name
                self.save()
            return 200, {'stationName': name}

    def cameras(self, node=''):
        """``node``: who asks. A camera that another station flies too is never told as flown by him alone (_set_aside)."""
        with self.lock:
            now = self.clock()
            flights = {}
            for cid, f in self._all_flights(unsure=False):
                if f.get('until', 0) > now and (cid not in flights or flights[cid]['node'] == node):
                    flights[cid] = f
            out = []
            for record in self.data.setdefault('cameras', {}).values():
                item = dict(record)
                flight = flights.get(record['id'])
                item['flyingBy'] = flight['callsign'] if flight else ''
                item['flyingNode'] = flight['node'] if flight else ''
                out.append(item)
            return out

    # Where a camera is and how the stations reach it (audit 2026-12-15, B2): only the station that added it, or the
    # owner's, may change these. Anyone else rewriting them could point every station of the group at a rogue SSH
    # that then gets the group's camera passwords (TOFU by address).
    ADDRESS_KEYS = ('host', 'port', 'connection', 'streams')
    ADDRESS_IDENTITY = ('mac', 'macs')  # the station's LAN search re-points a camera to whoever shows this MAC

    def _adder(self, record):
        """The node that added a camera; older records named it by call sign only (taken from the member list)."""
        node = record.get('addedNode') or ''
        if node:
            return node
        callsign = record.get('addedBy') or ''
        members = self.data['members']
        return next((n for n, m in members.items() if callsign and m.get('callsign') == callsign), '')

    def put_camera(self, node, record):
        """A member adds or changes a camera of the group; the later change (server time) wins. Its address, streams and
        LAN identity change only by the station that added it or the owner's (audit B2)."""
        with self.lock:
            member = self.member(node)
            if member is None or not isinstance(record, dict):
                return 403, {'error': 'member'}
            cid = clean(record.get('id'), 64)
            if not cid or not clean(record.get('name')):
                return 400, {'error': 'camera'}
            note = self.data.setdefault('removed', {}).get(cid)
            if note is not None:
                # Deleted from the group: an old copy never brings it back, only a camera added or prepared anew (a
                # station before 2.1.47 cannot say «anew»: its new preparation does).
                if not record.get('anew') and prepared_at(record) <= int(note.get('prepared') or 0):
                    return 410, {'error': 'removed'}
                del self.data['removed'][cid]
                if note.get('rotate'):
                    self._rotate_one(cid)
            cameras = self.data.setdefault('cameras', {})
            old = cameras.get(cid)
            stored = {k: record[k] for k in CAMERA_KEYS if k in record}
            stored['id'], stored['name'] = cid, clean(record.get('name'))
            if old is not None:
                adder = self._adder(old)
                if node != adder and member.get('role') != 'owner':
                    for key in self.ADDRESS_KEYS:
                        if key in old:
                            stored[key] = old[key]
                        else:
                            stored.pop(key, None)
                    identity = dict(stored.get('identity') or {}) if isinstance(stored.get('identity'), dict) else {}
                    before = old.get('identity') if isinstance(old.get('identity'), dict) else {}
                    for key in self.ADDRESS_IDENTITY:
                        if key in before:
                            identity[key] = before[key]
                        else:
                            identity.pop(key, None)
                    stored['identity'] = identity
                stored['addedBy'] = old.get('addedBy', '')
                stored['addedNode'] = adder
            else:
                stored['addedBy'] = member.get('callsign', '')
                stored['addedNode'] = node
            # The server's own clock: a station's clock (or a forged «updatedAt») never decides which change wins.
            stored['updatedAt'] = max(int(self.clock()), int((old or {}).get('updatedAt') or 0))
            stored['changedBy'] = member.get('callsign', '')
            cameras[cid] = stored
            self.save()
            return 200, {'camera': stored}

    def remove_camera(self, node, camera_id):
        """«Видалити»: the camera leaves the group for everyone. The station that added it (or another PC of the same
        pilot) or the group's owner; never while anybody flies it. Its passwords stay here (camera_password): they may be
        the only copy of what is on a camera that still works."""
        with self.lock:
            member = self.member(node)
            if member is None:
                return 403, {'error': 'member'}
            cid = clean(camera_id, 64)
            if not cid:
                return 400, {'error': 'camera'}
            old = self.data.setdefault('cameras', {}).get(cid)
            if old is None:
                return 200, {'ok': True}
            adder = self._adder(old)
            pilot = (self.member(adder) or {}).get('email', '')
            if node != adder and member.get('role') != 'owner' and not (pilot and pilot == member.get('email')):
                return 403, {'error': 'camera-owner'}
            flying = self._flown_by_other('', cid)
            if flying:
                return 409, {'error': 'busy', 'flyingBy': flying}
            del self.data['cameras'][cid]
            removed = self.data.setdefault('removed', {})
            removed.pop(cid, None)
            removed[cid] = {
                'at': int(self.clock()),
                'by': member.get('callsign', ''),
                'addedNode': adder,
                'prepared': prepared_at(old),
            }
            while len(removed) > REMOVED_KEPT:
                removed.pop(next(iter(removed)))
            self.save()
            return 200, {'ok': True}

    def removed_cameras(self):
        """The cameras deleted from the group, for the stations that still have them."""
        with self.lock:
            return [
                {'id': k, 'addedNode': v.get('addedNode', ''), 'by': v.get('by', '')}
                for k, v in self.data.setdefault('removed', {}).items()
            ]

    def flown_by(self, camera_id, but=''):
        """Who holds the camera for a flight now (a call sign), '' nobody; ``but``: a station not counted."""
        return self._flown_by_other(but, camera_id, unsure=False)

    def _rotate_one(self, camera_id):
        """A camera back in the group whose password waited for its turn (_rotate_cameras). Under the lock."""
        import camera_passwords as cp

        record = self.keys.get('cameraPassword') or {}
        cams = cp.clean_cameras(record.get('cams'))
        if camera_id in cams:
            cams[camera_id] = (cams[camera_id] + [cp.new_gen(self.clock, cams[camera_id])])[-cp.KEEP :]
            self.keys['cameraPassword'] = {'gens': cp.clean_gens(record.get('gens')), 'cams': cams}
            self.sealed.save(self.keys)

    def flight(self, node, camera_id, active, mark='', holds=None):
        """Take (or keep) a camera for a flight, or give it back. The lock lasts FLIGHT_HOLD s. mark: the station's name
        for this very flight, in all its words, so that a late one of an old flight neither ends nor replaces the new
        one; '' = a station before it: its word counts as it always did. holds: does the station hold the controls, as the
        camera's agent says (who_flies.holds): True takes the camera at once, False only looks and takes it from nobody
        who may fly; None = not known, or an older station: who opened it first has it."""
        with self.lock:
            member = self.member(node)
            if member is None:
                return 403, {'error': 'member'}
            flights = self.data.setdefault('flights', {})
            now = self.clock()
            current = flights.get(camera_id)
            if mark and not active:
                self._ended[(node, camera_id)] = mark
            ended = bool(mark) and self._ended.get((node, camera_id)) == mark
            other = bool(current) and current['node'] != node
            looks = other and bool(current.get('looks'))
            # To who only looks, a pilot who fell silent is still there.
            hold = who_flies.FLIGHT_S - FLIGHT_HOLD if holds is False and not looks else 0
            takes = active and not ended and (holds is True or (looks and holds is None))
            if other and current.get('until', 0) + hold > now and not takes:
                self._word_aside(member, node, camera_id, active, mark, holds)
                return 409, {'error': 'busy', 'flyingBy': current['callsign']}
            if active and ended:
                return 200, {'ok': True}  # it has ended: this word was on its way longer than the one of its end
            mine = (self.data.get('flightsAside') or {}).get(camera_id, {}).get(node) or {}
            live = bool(current) and current.get('until', 0) > now
            if other and live and active and holds is True and current.get('said') is True and mine.get('said') is True:
                self._word_aside(
                    member, node, camera_id, active, mark, holds
                )  # two hold it: the later one keeps the entry
                return 200, {'ok': True}
            if not active:
                self._word_aside(member, node, camera_id, active, mark)
            if active:
                if other:
                    self._set_aside(camera_id, current['node'], current)
                self._set_aside(camera_id, node, None)
                taken = not live or other or current.get('said') != holds
                flights[camera_id] = self._flight_entry(member, node, mark, holds, holds is False)
                if taken or not 0 <= now - self._flights_kept < FLIGHT_KEEP_S:
                    self._keep_flights()
            elif current and current.get('node') == node:  # another station's word is no landing of a silent one
                if not mark or current.get('mark', '') in ('', mark):
                    flights.pop(camera_id)
                    self._keep_flights()
            return 200, {'ok': True}

    # Every station that has the camera open beside the one of the entry is kept aside until it says that its flight ended
    # or FLIGHT_S is over. Who may fly counts always: an older station that only looks takes a silent pilot's entry, and two
    # may both believe they steer (review of PR 1101). Who only ``looks`` counts while it is not known who flies
    # (_pilot_unknown): a late «I only look», or the new pilot's word lost on a weak link, leaves nobody unprotected.
    def _flight_entry(self, member, node, mark, holds, looks):
        until = self.clock() + FLIGHT_HOLD
        callsign = member.get('callsign', '')
        return {'node': node, 'callsign': callsign, 'until': until, 'mark': mark, 'said': holds, 'looks': looks}

    def _set_aside(self, camera_id, node, flight):
        """``flight`` None: no longer. Replaced, never changed inside: read without the lock too."""
        aside = self.data.setdefault('flightsAside', {})
        oldest = self.clock() + FLIGHT_HOLD - who_flies.FLIGHT_S
        kept = {n: f for n, f in (aside.get(camera_id) or {}).items() if n != node and f.get('until', 0) > oldest}
        if flight is not None:
            kept[node] = flight
        if kept:
            aside[camera_id] = kept
        else:
            aside.pop(camera_id, None)

    def _word_aside(self, member, node, camera_id, active, mark, holds=None):
        """A word of a station beside the one of the entry: «active» holds its place on, its own end ends it."""
        flight = (self.data.get('flightsAside') or {}).get(camera_id, {}).get(node)
        now = self.clock()
        if active:
            if mark and self._ended.get((node, camera_id)) == mark:
                return
            # Without the agent's word, who was refused from the start only looks, as far as is known.
            looks = holds is False or (holds is None and (flight is None or bool(flight.get('looks'))))
            self._set_aside(camera_id, node, self._flight_entry(member, node, mark, holds, looks))
            same = flight is not None and flight.get('said') == holds
            if same and 0 <= now - self._flights_kept < FLIGHT_KEEP_S:
                return
        elif flight is not None and (not mark or flight.get('mark', '') in ('', mark)):
            self._set_aside(camera_id, node, None)
        else:
            return
        self._keep_flights()

    def _pilot_unknown(self, camera, kept) -> bool:
        """A station said that it only looks, and none that is heard now says that it holds the controls."""
        now = self.clock()
        words = [f for f in ((self.data.get('flights') or {}).get(camera), *kept.values()) if f]
        if any(f.get('said') is True and f.get('until', 0) > now for f in words):
            return False
        return any(f.get('said') is False and f.get('until', 0) - FLIGHT_HOLD + who_flies.FLIGHT_S > now for f in words)

    def _all_flights(self, unsure=True) -> list:
        """[(camera, flight)]: the entries and those kept aside. unsure: also who only looks while it is not known who
        flies. No lock."""
        out = list(dict(self.data.get('flights') or {}).items())
        for camera, kept in dict(self.data.get('flightsAside') or {}).items():
            kept = dict(kept)
            all_of_them = unsure and self._pilot_unknown(camera, kept)
            out += [(camera, flight) for flight in kept.values() if all_of_them or not flight.get('looks')]
        return out

    # --- who may log in to the group's cameras (audit 2026-12-15, №5) -------------------
    def ssh_keys(self, node, key=''):
        """Every station of the group publishes its SSH public key here; the list of the CURRENT members' keys goes back.
        The stations put exactly this list on the group's cameras with our firmware (camera_prepare, on the ground), so
        a station taken out of the group (remove) loses its login to every camera the next time each is prepared:
        revoked from one place, the group's member list."""
        import station_ssh_key

        key = str(key or '').strip()
        with self.lock:
            member = self.member(node)
            if member is None:
                return 403, {'error': 'member'}
            if key and station_ssh_key.PUBLIC_LINE.fullmatch(key) and member.get('sshKey') != key:
                member['sshKey'] = key
                self.save()
            keys = [
                m['sshKey']
                for m in self.members()
                if isinstance(m.get('sshKey'), str) and station_ssh_key.PUBLIC_LINE.fullmatch(m['sshKey'])
            ]
            return 200, {'keys': keys}

    # --- a camera's key on the group's hub (audit 2026-12-15, B1; owner: any member may, never while it flies) ------
    def _flown_by_other(self, node, camera_id, unsure=True):
        """The call sign of another station that holds this camera's flight lock now, else ''."""
        flight = self.data.setdefault('flights', {}).get(camera_id)
        if flight and flight.get('until', 0) > self.clock() and flight.get('node') != node:
            return flight.get('callsign', '') or '?'
        # ... or flies it while a viewer has the entry (_set_aside).
        for camera, f in self._all_flights(unsure):
            if camera == camera_id and f.get('node') != node and f.get('until', 0) > self.clock():
                return f.get('callsign') or '?'
        return ''

    def _key_journal(self, node, camera_id, action, result):
        """Every change of a camera's hub key, kept on the server (the last KEY_JOURNAL)."""
        member = self.member(node) or {}
        journal = self.data.setdefault('cameraKeyLog', [])
        journal.append(
            {
                'at': int(self.clock()),
                'camera': camera_id,
                'action': action,
                'node': node,
                'callsign': member.get('callsign', ''),
                'result': result,
            }
        )
        del journal[: max(0, len(journal) - KEY_JOURNAL)]
        try:
            self.save()
        except OSError:
            pass

    def remove_camera_wireguard(self, node, camera_id):
        """«Втрачено» from a member's station: a lost camera with our firmware leaves the group's WireGuard hub (this
        PC) at once. The hub is set by the station (WIREGUARD_REMOVE). Refused while another station flies it."""
        if self.member(node) is None:
            return 403, {'error': 'member'}
        camera_id = clean(camera_id, 64)
        if not camera_id or WIREGUARD_REMOVE is None:
            return 400, {'error': 'camera'}
        with self.lock:
            flying = self._flown_by_other(node, camera_id)
            if flying:
                self._key_journal(node, camera_id, 'remove', 'busy')
                return 409, {'error': 'busy', 'flyingBy': flying}
        try:
            WIREGUARD_REMOVE(camera_id)
        except (OSError, ValueError):
            with self.lock:
                self._key_journal(node, camera_id, 'remove', 'failed')
            return 500, {'error': 'hub'}
        with self.lock:
            self._key_journal(node, camera_id, 'remove', 'ok')
        return 200, {'ok': True}

    def wireguard_station(self, node, key):
        """A member's station joins the group's WireGuard hub (this PC) as a client: its address there and the hub's
        key and public addresses. Blocks until the hub took it (the SYSTEM task, up to ~30 s)."""
        if self.member(node) is None:
            return 403, {'error': 'member'}
        if wg_node(clean(key, 64)) != node:  # a station's place belongs to its key
            return 403, {'error': 'key'}
        if WIREGUARD_HUB is None:
            return 503, {'error': 'hub'}
        try:
            answer = WIREGUARD_HUB.station_join(node, clean(key, 64))
        except (OSError, ValueError):
            answer = None
        return (200, answer) if answer else (503, {'error': 'hub', 'hub': str(getattr(WIREGUARD_HUB, 'state', ''))})

    def wireguard_camera(self, node, camera_id, key, has=None):
        """A member's camera with our firmware: its key onto the hub, its address and the hub's details back. A key that
        replaces another one is refused while another station flies that camera (audit B1)."""
        if self.member(node) is None:
            return 403, {'error': 'member'}
        camera_id = clean(camera_id, 64)
        if not camera_id:
            return 400, {'error': 'camera'}
        if WIREGUARD_HUB is None:
            return 503, {'error': 'hub'}
        key = clean(key, 64)
        with self.lock:
            flying = self._flown_by_other(node, camera_id)
            known = self._hub_key_of(camera_id)
            if flying and known != key:
                self._key_journal(node, camera_id, 'key', 'busy')
                return 409, {'error': 'busy', 'flyingBy': flying}
        try:
            # ``has``: the rendezvous id that camera holds now (only a newer member station says it).
            answer = WIREGUARD_HUB.camera_join(camera_id, key, has=has if isinstance(has, str) else None)
        except (OSError, ValueError):
            answer = None
        if known != key:
            with self.lock:
                self._key_journal(node, camera_id, 'key' if known else 'add', 'ok' if answer else 'failed')
        return (200, answer) if answer else (503, {'error': 'hub'})

    @staticmethod
    def _hub_key_of(camera_id):
        """The camera's key on the hub now ('' when it has none)."""
        hub = WIREGUARD_HUB
        book = getattr(hub, 'peer_key', None)
        try:
            return str(book(camera_id) or '') if book is not None else ''
        except (OSError, ValueError):
            return ''

    # --- the group in the cloud (cloud_groups, plan step 3): this hub follows the cloud's membership --------------
    def admit_station(self, node, pilot, station_name, wg_key):
        """A station the cloud's group has approved: its place on the hub. Its address, or '' (a key that is not this
        place's, no hub, another key for a station in flight: that waits until it lands)."""
        if wg_node(wg_key) != node:
            return ''
        with self.lock:
            if not self.ready or self.data['members'].get(node, {}).get('role') == 'owner':
                return ''
            old = self.data['members'].get(node)
            if old and old.get('wgKey') == wg_key and old.get('wgAddress'):
                if pilot.get('callsign') and old.get('callsign') != pilot.get('callsign'):
                    old['callsign'] = pilot['callsign']
                    self.save()
                return old['wgAddress']
            if old and old.get('wgKey') != wg_key and node in self.flying_nodes():
                return ''
            if not self._admit(node, pilot, station_name, wg_key):
                return ''
            return self.data['members'][node].get('wgAddress', '')

    def station_nodes(self):
        """The member stations on this hub (not the hub's own)."""
        with self.lock:
            return {n: dict(m) for n, m in self.data['members'].items() if m.get('role') != 'owner'}

    def stations_alive(self, within=ALIVE_S):
        """The member stations that are at work on this hub now: they asked this server something lately (a station
        asks every few seconds while it runs)."""
        with self.lock:
            now = time.monotonic()
            return {n for n, at in self.heard.items() if now - at < within and n in self.data['members']}

    def flying_nodes(self):
        """The stations that hold a camera for a flight now: nothing of theirs is changed until they land."""
        with self.lock:
            now = self.clock()
            return {f.get('node') for _camera, f in self._all_flights() if f.get('until', 0) > now}

    def silent_flights(self, email=None, node=None) -> dict:
        """{camera: (who, seconds)}: a station of the group flew it and has not said that the flight ended (this PC
        itself left out). Only that word ends it at once (``flight``, active False): a station that asks other things is
        not a landed one, on a weak link its word of the flight is what gets lost (third review of PR 1098). Not known
        is not «nobody», and not for ever: as of every silent pilot (who_flies.FLIGHT_S).
        No lock, as ``others_flying``: the screen's thread asks it too."""
        out, members = {}, dict(self.data.get('members') or {})
        for camera, n, left in self._silent():
            m = members.get(n) or {}
            if (node is None or n == node) and (email is None or m.get('email') == norm_email(email)):
                if left > out.get(camera, ('', 0))[1]:
                    out[camera] = (m.get('callsign') or m.get('stationName') or 'інша станція', left)
        return out

    def _silent(self) -> list:
        """[(camera, station, seconds)] of ``silent_flights``: a camera may have two, one of them kept aside."""
        out, now = [], self.clock()
        for camera, flight in self._all_flights() if self.data.get('created') else ():
            n, until = flight.get('node'), flight.get('until', 0)
            left = until - FLIGHT_HOLD + who_flies.FLIGHT_S - now
            if n not in (self.node_id, None) and until <= now and left > 0:
                out.append((camera, n, left))
        return out

    def silent_nodes(self) -> set:
        """The stations of ``silent_flights``: not taken off the hub until then either."""
        with self.lock:
            return {n for _camera, n, _left in self._silent()}

    def flying_names(self, email=None, node=None) -> str:
        """Who of the group flies now, except this PC itself ('' = nobody): all, one pilot's stations or one station."""
        with self.lock:
            names = []
            for n in sorted((self.flying_nodes() or set()) - {self.node_id, None}):
                m = self.data['members'].get(n) or {}
                if (node is None or n == node) and (email is None or m.get('email') == norm_email(email)):
                    names.append(m.get('callsign') or m.get('stationName') or 'інша станція')
            return ', '.join(dict.fromkeys(names))

    def others_flying(self) -> str:
        """``flying_names()`` for the hub, WITHOUT this lock: the hub asks while it holds its own list's lock, and this
        class calls the hub while it holds this one. Entries are only replaced, never changed inside. A deleted group has nobody."""
        if not self.data.get('created'):
            return ''
        now, members = self.clock(), dict(self.data.get('members') or {})
        names = []
        for _camera, flight in self._all_flights():
            if flight.get('until', 0) > now and flight.get('node') not in (self.node_id, None):
                m = members.get(flight['node']) or {}
                names.append(m.get('callsign') or m.get('stationName') or 'інша станція')
        return ', '.join(sorted(set(names)))

    def has_stations(self) -> bool:
        """Somebody besides this PC is in the group (no lock, as above); a deleted group has nobody."""
        return bool(self.data.get('created')) and any(
            m.get('role') != 'owner' for m in dict(self.data.get('members') or {}).values()
        )

    def rotate_cameras(self):
        with self.lock:
            self._rotate_cameras()
            self.save()

    def pending(self):
        return [dict(r, requestId=k) for k, r in self.data['requests'].items() if r['status'] == 'pending']

    def members(self):
        return sorted(self.data['members'].values(), key=lambda m: (m.get('role') != 'owner', m.get('callsign', '')))


def make_handler(state, node_of, member_of=None):
    """HTTP handler; node_of(address) gives the sender's node ID or '' when it is not ours;
    member_of(address) gives it only for an approved station of the group. The hub's lobby (node_of = LOBBY) reaches
    only the join request."""
    member_of = member_of or (
        lambda address: node_of(address) if node_of(address) != LOBBY and state.member(node_of(address)) else ''
    )

    class Handler(BaseHTTPRequestHandler):
        server_version = 'FPV-Uhyliant-Group'

        def log_message(self, *args):
            pass

        def _answer(self, code, payload):
            data = json.dumps(payload).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _node(self):
            node = node_of(self.client_address[0])
            if node and str(self.client_address[0]).removeprefix('::ffff:').startswith(('10.46.', '10.47.')):
                # IPv4 = the WireGuard tunnel only: the connection must have come in at the hub's own address.
                import wireguard_hub

                try:
                    local = self.connection.getsockname()[0]
                except OSError:
                    local = ''
                if local != wireguard_hub.HUB_IP:
                    node = ''
            if not node:
                self._answer(403, {'error': 'network'})
            elif node != state.node_id:
                state.heard[node] = time.monotonic()
            return node

        def _body(self, limit=MAX_BODY):
            try:
                length = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                return None
            if length <= 0 or length > limit:
                return None
            try:
                body = json.loads(self.rfile.read(length).decode('utf-8'))
            except ValueError:
                return None
            return body if isinstance(body, dict) else None

        def do_POST(self):
            node = self._node()
            if not node:
                return
            if self.path == '/v1/join':
                body = self._body()
                return (
                    self._answer(*state.request(node, body))
                    if body is not None
                    else self._answer(400, {'error': 'body'})
                )
            member = member_of(self.client_address[0]) if node != LOBBY else ''
            if not member:
                return self._answer(403, {'error': 'member'})
            settings = self.path in ('/v1/me/settings', '/v1/group/settings')
            body = self._body(MAX_SETTINGS_BODY if settings else MAX_BODY)
            if body is None:
                return self._answer(400, {'error': 'body'})
            if self.path == '/v1/cameras':
                return self._answer(*state.put_camera(member, body.get('camera')))
            if self.path == '/v1/cameras/remove':
                return self._answer(*state.remove_camera(member, body.get('camera')))
            if self.path == '/v1/flash':
                return self._answer(*state.put_flash(member, body))
            if self.path == '/v1/flight':
                camera, mark = clean(body.get('cameraId'), 64), clean(body.get('flight'), 32)
                holds = body['controls'] if isinstance(body.get('controls'), bool) else None
                return self._answer(*state.flight(member, camera, bool(body.get('active')), mark, holds))
            if self.path == '/v1/wg/station':
                return self._answer(*state.wireguard_station(member, body.get('key')))
            if self.path == '/v1/camera-wg':
                return self._answer(
                    *state.wireguard_camera(member, body.get('camera'), body.get('key'), body.get('meetHas'))
                )
            if self.path == '/v1/camera-wg/remove':
                return self._answer(*state.remove_camera_wireguard(member, body.get('camera')))
            if self.path in ('/v1/me/settings', '/v1/group/settings'):
                scope = 'group' if self.path.startswith('/v1/group') else 'me'
                return self._answer(*state.put_settings(member, scope, body))
            if self.path == '/v1/me/station':
                return self._answer(*state.set_station_name(member, body.get('stationName')))
            if self.path == '/v1/me/password':
                return self._answer(*state.change_password(member, body.get('old'), body.get('new')))
            if self.path == '/v1/ssh-keys':
                return self._answer(*state.ssh_keys(member, body.get('key')))
            if self.path == '/v1/camera-password/rotate':
                return self._answer(*state.camera_password(member, rotate=True, camera=str(body.get('camera') or '')))
            if self.path == '/v1/camera-password':
                return self._answer(*state.camera_password(member, propose=body.get('propose')))
            self._answer(404, {'error': 'path'})

        def do_GET(self):
            node = self._node()
            if not node:
                return
            parts = self.path.strip('/').split('/')
            if len(parts) == 3 and parts[:2] == ['v1', 'join']:
                return self._answer(*state.request_status(node, parts[2]))
            if parts == ['v1', 'cameras']:
                member = member_of(self.client_address[0])
                if not member:
                    return self._answer(403, {'error': 'member'})
                return self._answer(
                    200,
                    {
                        'cameras': state.cameras(member),
                        'removed': state.removed_cameras(),
                        'serverName': state.data.get('name', ''),
                        'serverOwner': state.owner_callsign(),
                    },
                )
            if parts in (['v1', 'me', 'settings'], ['v1', 'group', 'settings']):
                member = member_of(self.client_address[0])
                if not member:
                    return self._answer(403, {'error': 'member'})
                return self._answer(*state.settings(member, 'group' if parts[1] == 'group' else 'me'))
            if parts == ['v1', 'camera-password']:
                member = member_of(self.client_address[0])
                if not member:
                    return self._answer(403, {'error': 'member'})
                return self._answer(*state.camera_password(member))
            if parts == ['v1', 'wg', 'info']:
                member = member_of(self.client_address[0]) if node != LOBBY else ''
                if not member:
                    return self._answer(403, {'error': 'member'})
                hub = WIREGUARD_HUB
                return self._answer(200, hub.info() if hub is not None else {})
            if parts == ['v1', 'hello']:
                return self._answer(200, {'name': state.data.get('name', ''), 'server': state.node_id})
            self._answer(404, {'error': 'path'})

    return Handler


def _wireguard_node(state, address):
    """The sender over this PC's WireGuard hub: LOBBY, a member station's node, or ''."""
    import wireguard_hub

    address = str(address or '').split('%')[0]
    if address.startswith('::ffff:'):
        address = address[7:]
    if WIREGUARD_HUB is None:
        return ''
    if address == wireguard_hub.LOBBY_IP:
        return LOBBY
    return WIREGUARD_HUB.station_of(address) if address.startswith('10.47.') else ''


def node_resolver(state):
    def node_of(address):
        return _wireguard_node(state, address)

    return node_of


def member_resolver(state):
    def member_of(address):
        wg = _wireguard_node(state, address)
        return wg if wg and wg != LOBBY and state.member(wg) else ''

    return member_of


class _Servers:
    def __init__(self, servers):
        self.servers = servers

    def shutdown(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()


def start_http(state, port=PORT, host='0.0.0.0', node_of=None):
    """Serve the group API over the hub (only connections that came in at the hub's own address 10.47.0.1 count, see
    Handler._node). The lobby reaches only the join requests; the group's data only approved stations of the group."""
    handler = make_handler(state, node_of or node_resolver(state), member_resolver(state))
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return _Servers([server])
