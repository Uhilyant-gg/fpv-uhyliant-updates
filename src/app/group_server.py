"""Group server on the owner's station: its ZeroTier networks, join requests and members.

The server is the network controller of two ZeroTier networks:
- the main network of the group: approved stations and the group's cameras;
- the lobby: anyone with the invitation code may enter it, and in it reach only this server, to
  ask to join. Cameras never join the lobby.

A joining station sends its call sign, e-mail and station name to this server over the lobby.
Its ZeroTier address is not taken from the request but from where the request came from: with
RFC4193 addressing the sender's IPv6 address contains its node ID, and ZeroTier guarantees it.
The owner approves or declines; an approved station is authorised in the main network.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import invite_code
import zerotier_local as zt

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
)


# The station's WireGuard hub (wireguard_hub.WireGuardHub.remove), set by main: a member's «Втрачено» takes the
# lost camera's key off the hub on this PC.
WIREGUARD_REMOVE = None
# The group's WireGuard hub on this PC (wireguard_hub.WireGuardHub, set by the station): members' stations and their
# cameras with our firmware join it (station_join / camera_join / info).
WIREGUARD_HUB = None

# The group's network (owner, 2026-12-07): ZeroTier (as before) or WireGuard (no ZeroTier: this PC is the hub, the
# member stations are its clients, invite_code carries the hub's key and addresses).
ZEROTIER = 'zerotier'
WIREGUARD = 'wireguard'
NETWORKS = (ZEROTIER, WIREGUARD)
STATION_PREFIX = 'station:'  # wireguard_hub's peers that are member stations
LOBBY = 'lobby'  # the sender of a join request in a WireGuard group's lobby (no station yet)


def wg_node(key):
    """A member station's id in a WireGuard group, from its WireGuard public key (10 hex digits, like a ZeroTier
    node id: the rest of the group's data is kept by it)."""
    import wireguard_hub

    key = str(key or '').strip()
    if not wireguard_hub.valid_key(key):
        return ''
    node = hashlib.sha256(key.encode('ascii')).hexdigest()[:10]
    return node if node != '0' * 10 else '0000000001'


PBKDF2_ROUNDS = 200_000
MIN_PASSWORD = 8


# ZeroTier 1.16 and newer are built without the network controller a group server needs; 1.14.2 is the last
# official build with it. The station installs that one by itself (zerotier_setup, «no-controller»).
NO_CONTROLLER = 'Цей ZeroTier (1.16 і новіші) не вміє створювати мережу групи: потрібна версія 1.14.2.'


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


CREATE_TIMEOUT = 15  # s: see GroupServerState._slow
CREATE_TRIES = 3


def network_body(name):
    return {
        'name': name[:60],
        'private': True,
        'v6AssignMode': {'rfc4193': True, '6plane': False, 'zt': False},
        'v4AssignMode': {'zt': False},
        'rules': [{'type': 'ACTION_ACCEPT'}],
    }


def sender_node(address, network_id):
    """Node ID of a sender inside the network's RFC4193 range, or ''."""
    try:
        packed = ipaddress.IPv6Address(str(address).split('%')[0]).packed
    except ValueError:
        return ''
    prefix = bytes.fromhex('fd' + network_id + '9993')
    return packed[11:].hex() if packed[:11] == prefix else ''


def clean(value, limit=60):
    return ' '.join(str(value or '').split())[:limit]


class SealedKeys:
    """The invitation secret and the pilots' password hashes, never in a plain file.

    They are encrypted (AES-GCM) into <state>.keys with a random key that lives in the Windows
    Credential Manager of this user (vault). Without a vault they stay in memory only.
    """

    def __init__(self, path, vault):
        self.path = Path(path)
        self.vault = vault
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
            if create:
                raise OSError('the key vault did not answer') from None
            return None
        if key is None and create:
            key = os.urandom(32)
            self.vault.put(self.name, key)
        return key

    def load(self):
        if not self.persistent:
            return {}
        try:
            sealed = self.path.read_bytes()
            key = self._key(False)
            if not key or len(sealed) < 13:
                return {}
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            return json.loads(AESGCM(bytes(key)).decrypt(sealed[:12], sealed[12:], None).decode('utf-8'))
        except Exception:
            return {}

    def save(self, keys):
        if not self.persistent:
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
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + '.tmp')
        tmp.write_bytes(sealed)
        os.replace(tmp, self.path)
        return True


class GroupServerState:
    """The server's networks, members, requests and cameras (JSON); its secrets sealed apart."""

    def __init__(self, path, controller, clock=time.time, vault=None, sleep=time.sleep):
        self.path = Path(path)
        self.zt = controller
        self.clock = clock
        self.sleep = sleep
        self.last_problem = ''  # the real reason of the last failed creation, for «Звіти»
        self.lock = threading.RLock()
        try:
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault('members', {})
        self.data.setdefault('requests', {})
        self.sealed = SealedKeys(self.path.with_name(self.path.name + '.keys'), vault)
        self.keys = self.sealed.load()
        self.keys.setdefault('secret', '')
        self.keys.setdefault('pilots', {})
        self.keys.setdefault('requests', {})
        self.failures = {}  # e-mail or node -> (wrong tries, not before)
        self.checks = threading.BoundedSemaphore(PARALLEL_CHECKS)

    # --- storage --------------------------------------------------------------
    def save(self):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + '.tmp')
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding='utf-8')
            os.replace(tmp, self.path)
            self.sealed.save(self.keys)

    def password_of(self, email):
        salt, digest = (self.keys['pilots'].get(email) or ['', ''])[:2]
        return salt, digest

    def set_password(self, email, salt, digest):
        self.keys['pilots'][email] = [salt, digest]

    @property
    def network(self):
        return WIREGUARD if self.data.get('network') == WIREGUARD else ZEROTIER

    @property
    def wireguard(self):
        return self.network == WIREGUARD

    @property
    def ready(self):
        if self.wireguard:
            return bool(self.data.get('nodeId') and self.data.get('created') and self.keys.get('wgSecret'))
        return bool(self.data.get('mainNetwork') and self.data.get('lobbyNetwork'))

    @property
    def node_id(self):
        return self.data.get('nodeId', '')

    def invite(self):
        if self.wireguard:
            return self._wireguard_invite()
        if not self.ready or not self.keys['secret']:
            return ''
        return invite_code.make(self.data['lobbyNetwork'], self.keys['secret'])

    def _wireguard_invite(self):
        hub = WIREGUARD_HUB
        if not self.ready or hub is None:
            return ''
        try:
            return invite_code.make_wireguard(self.keys['wgSecret'], hub.hub_key(), hub.endpoints())
        except (ValueError, TypeError):
            return ''

    def wireguard_answer(self, node):
        """What an approved station of a WireGuard group needs: its address on the hub and the hub's details."""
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
    def create(self, name, owner, password='', imported=None):
        """Create both networks, join them and authorise this station. Returns '' or a reason.

        imported: the whole state of a group moving here from another station (see transfer)."""
        with self.lock:
            if self.ready:
                return ''
            if self.wireguard or self.data.get('creating') == WIREGUARD:
                return self._create_wireguard(name, owner, password)
            try:
                status = self.zt.call('GET', '/status') or {}
                node = zt.validate_node_id(status.get('address'))
            except (OSError, ValueError):
                return 'ZeroTier не працює на цьому комп’ютері. Встановіть і запустіть ZeroTier.'
            try:
                self.zt.call('GET', '/controller')
            except (OSError, ValueError):
                # ZeroTier 1.16+ builds have no network controller (owner, 2.0.45 tests).
                return NO_CONTROLLER
            self.last_problem = ''
            step = 'networks'
            try:
                main_id, lobby_id = self._group_networks(node, name)
                for network in (main_id, lobby_id):
                    step = f'authorize {network}'
                    self._slow('POST', f'/controller/network/{network}/member/{node}', {'authorized': True})
                    step = f'join {network}'
                    self._slow('POST', f'/network/{network}', {})
            except (OSError, ValueError, AttributeError) as error:
                self.last_problem = f'{step}: {error!r}'
                return 'ZeroTier не дав створити мережу групи. Спробуйте ще раз.'
            self.data.pop('pending', None)
            self.keys['secret'] = invite_code.new_secret()
            self.data.update(
                name=clean(name) or 'FPV Uhyliant',
                nodeId=node,
                mainNetwork=main_id,
                lobbyNetwork=lobby_id,
                created=int(self.clock()),
            )
            email = norm_email(owner.get('email'))
            if imported:
                for key in ('pilots', 'members', 'cameras', 'groupSettings', 'flashKeys', 'flashMarks'):
                    if isinstance(imported.get(key), dict):
                        self.data[key] = imported[key]
                for mail, pair in (imported.get('passwords') or {}).items():
                    if isinstance(pair, list) and len(pair) == 2:
                        self.set_password(norm_email(mail), str(pair[0]), str(pair[1]))
                self.data['name'] = clean(imported.get('name')) or self.data['name']
                for member in list(self.data['members'].values()):
                    member['role'] = 'pilot'
                # Everybody who was in the group, and every camera, is let in at once.
                for known in list(self.data['members']) + list(imported.get('cameraNodes') or []):
                    try:
                        self.zt.call(
                            'POST',
                            f'/controller/network/{main_id}/member/{zt.validate_node_id(known)}',
                            {'authorized': True},
                        )
                    except (OSError, ValueError):
                        continue
            pilots = self.data.setdefault('pilots', {})
            if email and email not in pilots:
                pilots[email] = {'callsign': clean(owner.get('callsign'), 40), 'email': email}
                if password:
                    self.set_password(email, *hash_password(password))
            self.data['members'][node] = dict(owner, email=email, nodeId=node, role='owner', since=int(self.clock()))
            self.save()
            return ''

    def create_wireguard(self, name, owner, password=''):
        """A WireGuard group (owner, 2026-12-07): nothing of ZeroTier; the hub on this PC must be set up (the runtime
        does that first). Returns '' or a reason."""
        with self.lock:
            if self.ready:
                return ''
            self.data['creating'] = WIREGUARD
            return self._create_wireguard(name, owner, password)

    def _create_wireguard(self, name, owner, password):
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
        self.data.pop('creating', None)
        self.data.update(
            name=clean(name) or 'FPV Uhyliant',
            nodeId=node,
            network=WIREGUARD,
            created=int(self.clock()),
            createdOn=WIREGUARD,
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

    def _slow(self, method, path, body=None):
        """A controller or join request that may wait: while Windows makes the network adapter for a network just
        joined, the service answers late (owner, «Тести 2.0.49»: the 2 s limit broke every creation). 3 tries."""
        for attempt in range(CREATE_TRIES):
            try:
                return self.zt.call(method, path, body, timeout=CREATE_TIMEOUT)
            except (OSError, ValueError):
                if attempt == CREATE_TRIES - 1:
                    raise
                self.sleep(1 + attempt)
        return None

    def _group_networks(self, node, name):
        """(main, lobby) of this creation: the pair a failed try already made, else a new pair, made after the
        empty pairs of earlier failed tries are taken away. Every new network is remembered at once."""
        names = {
            'main': network_body(name or 'FPV Uhyliant')['name'],
            'lobby': network_body((name or 'FPV') + ' лобі')['name'],
        }
        pending = self.data.get('pending') if isinstance(self.data.get('pending'), dict) else {}
        kept = {}
        for role in ('main', 'lobby'):
            try:
                network = zt.validate_network_id(pending.get(role))
                info = self._slow('GET', f'/controller/network/{network}') or {}
            except (OSError, ValueError):
                continue
            if info.get('name') == names[role]:
                kept[role] = network
        self._remove_failed_tries(node, names, set(kept.values()))
        for role in ('main', 'lobby'):
            if role not in kept:
                made = self._slow('POST', f'/controller/network/{node}______', network_body(names[role]))
                kept[role] = zt.validate_network_id((made or {}).get('id'))
                self.data['pending'] = dict(kept)
                self.save()
        return kept['main'], kept['lobby']

    def _remove_failed_tries(self, node, names, keep):
        """Delete this controller's networks named like this group with nobody but this PC in them (left by
        failed tries; owner chose to take them away, 2026-12-05). A network of another saved group stays."""
        wanted = {n.casefold() for n in names.values()}
        keep = set(keep) | self._networks_of_saved_groups()
        try:
            networks = self._slow('GET', '/controller/network') or []
        except (OSError, ValueError):
            return
        for network in networks if isinstance(networks, list) else []:
            try:
                network = zt.validate_network_id(network)
                if network in keep or not network.startswith(node):
                    continue
                info = self._slow('GET', f'/controller/network/{network}') or {}
                if str(info.get('name') or '').casefold() not in wanted:
                    continue
                members = self._slow('GET', f'/controller/network/{network}/member') or {}
                if set(members) - {node}:
                    continue
                try:
                    self.zt.call('DELETE', f'/network/{network}', timeout=CREATE_TIMEOUT)  # this PC leaves it
                except (OSError, ValueError):
                    pass
                self._slow('DELETE', f'/controller/network/{network}')
            except (OSError, ValueError):
                continue

    def delete_networks(self):
        """The owner deleted the group (owner, 2026-12-05): its networks go from this PC's ZeroTier as well
        (this PC leaves them, the controller deletes them), also a pair of an unfinished creation. A WireGuard group:
        its lobby and its member stations come off the hub (this PC's own cameras stay)."""
        with self.lock:
            if self.wireguard or self.data.get('wgOld'):
                self._drop_wireguard()
            if self.wireguard:
                for key in ('created', 'network', 'creating'):
                    self.data.pop(key, None)
            gone = self._drop_zerotier()
            self.save()
            return gone

    def _drop_wireguard(self):
        """The group's lobby and its member stations off the hub (this PC's own cameras stay)."""
        hub = WIREGUARD_HUB
        if hub is not None:
            for node in list(self.data['members']):
                hub.remove_station(node)
            hub.set_lobby('')
        self.keys.pop('wgSecret', None)
        self.data.pop('wgOld', None)

    def _drop_zerotier(self):
        with self.lock:
            node = self.zt_server_node()
            pending = self.data.get('pending') if isinstance(self.data.get('pending'), dict) else {}
            networks = [self.data.get('mainNetwork'), self.data.get('lobbyNetwork'), *pending.values()]
            gone = []
            for network in networks:
                try:
                    network = zt.validate_network_id(network)
                except ValueError:
                    continue
                for path in (f'/network/{network}', f'/controller/network/{network}'):
                    if path.startswith('/controller') and node and not network.startswith(node):
                        continue  # never another controller's network
                    try:
                        self.zt.call('DELETE', path)
                    except (OSError, ValueError):
                        pass
                gone.append(network)
            for key in ('mainNetwork', 'lobbyNetwork', 'pending', 'ztOld'):
                self.data.pop(key, None)
            return gone

    # --- switching the network of a group that exists (owner, 2026-12-07, point 5) -------------
    def zt_server_node(self):
        """This PC's ZeroTier node as the group's server (a group made on WireGuard keeps its own id apart)."""
        return self.data.get('ztNode') or (
            '' if self.data.get('createdOn') == WIREGUARD else self.data.get('nodeId', '')
        )

    def switch_to_wireguard(self):
        """A ZeroTier group moves to WireGuard: the hub on this PC takes the group (a new lobby and code); its ZeroTier
        networks stay until every station of the group has moved (switch_cleanup). '' or a reason."""
        with self.lock:
            if not self.ready:
                return 'Групу ще не створено.'
            if self.wireguard:
                return ''
            hub = WIREGUARD_HUB
            key = hub.hub_key() if hub is not None else ''
            if not key:
                return 'Хаб WireGuard на цьому ПК не працює. Спробуйте ще раз.'
            secret = invite_code.new_wireguard_secret()
            if not hub.set_lobby(invite_code.lobby_keys(secret)[1]):
                return 'Хаб WireGuard не прийняв мережу групи. Спробуйте ще раз.'
            import wireguard_hub

            self.keys['wgSecret'] = secret
            self.data['network'] = WIREGUARD
            self.data['ztOld'] = True
            self.data.setdefault('created', int(self.clock()))
            owner = self.data['members'].get(self.node_id)
            if owner is not None:
                owner['wgAddress'] = wireguard_hub.HUB_IP
            self.save()
            return ''

    def switch_to_zerotier(self):
        """A WireGuard group moves to ZeroTier: its two networks made on this PC (ZeroTier must work here); the hub
        keeps the stations until each one is in the ZeroTier network (switch_cleanup). '' or a reason."""
        with self.lock:
            if not self.ready:
                return 'Групу ще не створено.'
            if not self.wireguard:
                return ''
            try:
                status = self.zt.call('GET', '/status') or {}
                node = zt.validate_node_id(status.get('address'))
            except (OSError, ValueError):
                return 'ZeroTier не працює на цьому комп’ютері. Встановіть і запустіть ZeroTier.'
            try:
                self.zt.call('GET', '/controller')
            except (OSError, ValueError):
                return NO_CONTROLLER
            step = 'networks'
            try:
                main_id, lobby_id = self._group_networks(node, self.data.get('name', ''))
                for network in (main_id, lobby_id):
                    step = f'authorize {network}'
                    self._slow('POST', f'/controller/network/{network}/member/{node}', {'authorized': True})
                    step = f'join {network}'
                    self._slow('POST', f'/network/{network}', {})
            except (OSError, ValueError, AttributeError) as error:
                self.last_problem = f'{step}: {error!r}'
                return 'ZeroTier не дав створити мережу групи. Спробуйте ще раз.'
            self.data.pop('pending', None)
            self.keys['secret'] = invite_code.new_secret()
            if self.data.get('nodeId') != node:
                self.data.setdefault('createdOn', WIREGUARD)
            self.data.update(mainNetwork=main_id, lobbyNetwork=lobby_id, ztNode=node, network=ZEROTIER, wgOld=True)
            for member_node, member in self.data['members'].items():
                member.pop('ztNode', None)  # every station tells its node again (zt_member): the networks are new
            owner = self.data['members'].get(self.node_id)
            if owner is not None:
                owner['ztNode'] = node
            self.save()
            return ''

    def unmoved(self):
        """The stations of the group not yet on its current network (the owner's station never counts)."""
        hub = WIREGUARD_HUB
        out = []
        for node, member in self.data['members'].items():
            if member.get('role') == 'owner':
                continue
            if self.wireguard:
                if not (hub is not None and hub.address_of(STATION_PREFIX + node)):
                    out.append(node)
            elif not member.get('ztNode'):
                out.append(node)
        return out

    def switch_cleanup(self):
        """Every station moved: the old network goes (owner: «no ZeroTier at all» for a WireGuard group)."""
        with self.lock:
            if not self.ready or self.unmoved():
                return False
            if self.wireguard and self.data.get('ztOld'):
                self._drop_zerotier()
                self.save()
                return True
            if not self.wireguard and self.data.get('wgOld'):
                self._drop_wireguard()
                self.save()
                return True
            return False

    def zt_member(self, node, zt_node):
        """A station of a group moving to ZeroTier tells its ZeroTier node (asked over the hub): let it in."""
        with self.lock:
            member = self.member(node)
            if member is None or self.wireguard or not self.data.get('mainNetwork'):
                return 403, {'error': 'member'}
            try:
                zt_node = zt.validate_node_id(zt_node)
                self.zt.call(
                    'POST',
                    f"/controller/network/{self.data['mainNetwork']}/member/{zt_node}",
                    {'authorized': True, 'name': member.get('callsign', '')},
                )
            except (OSError, ValueError):
                return 400, {'error': 'node'}
            member['ztNode'] = zt_node
            self.save()
            return 200, {'mainNetwork': self.data['mainNetwork'], 'serverNode': self.zt_server_node()}

    def by_zt_node(self, zt_node):
        """The member known by this ZeroTier node: itself, or a station of a group made on WireGuard."""
        if zt_node in self.data['members']:
            return zt_node
        return next((n for n, m in self.data['members'].items() if m.get('ztNode') == zt_node), '')

    def network_answer(self):
        """What GET /v1/cameras tells every station about the group's network (a switch reaches them this way)."""
        if self.wireguard:
            hub = WIREGUARD_HUB
            return {'network': WIREGUARD, 'wg': hub.info() if hub is not None else {}}
        return {
            'network': ZEROTIER,
            'mainNetwork': self.data.get('mainNetwork', ''),
            'serverNode': self.zt_server_node(),
        }

    def _networks_of_saved_groups(self):
        found = set()
        for path in self.path.parent.glob('*.json'):
            if path == self.path:
                continue
            try:
                other = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(other, dict):
                found |= {str(other.get(k) or '').lower() for k in ('mainNetwork', 'lobbyNetwork')} - {''}
        return found

    def new_code(self):
        with self.lock:
            if self.wireguard:
                # A new lobby key too: the old code no longer even reaches the lobby.
                self.keys['wgSecret'] = invite_code.new_wireguard_secret()
                lobby = invite_code.lobby_keys(self.keys['wgSecret'])[1]
                hub = WIREGUARD_HUB
                if hub is not None:
                    threading.Thread(target=hub.set_lobby, args=(lobby,), daemon=True).start()
            else:
                self.keys['secret'] = invite_code.new_secret()
            self.save()

    # --- the lobby ----------------------------------------------------------------
    def admit_lobby(self):
        """Let everybody waiting in the lobby in; the lobby reaches nothing but this server."""
        if not self.ready or self.wireguard:
            return 0
        lobby = self.data['lobbyNetwork']
        try:
            members = self.zt.call('GET', f'/controller/network/{lobby}/member') or {}
        except (OSError, ValueError):
            return 0
        admitted = 0
        for member in members:
            try:
                info = self.zt.call('GET', f'/controller/network/{lobby}/member/{member}') or {}
                if not info.get('authorized'):
                    self.zt.call('POST', f'/controller/network/{lobby}/member/{member}', {'authorized': True})
                    admitted += 1
            except (OSError, ValueError):
                continue
        return admitted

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
            secret = self.keys.get('wgSecret', '') if self.wireguard else self.keys['secret']
            if not secret or not hmac.compare_digest(str(body.get('secret', '')), secret):
                self._failed('node:' + node)
                return 403, {'error': 'code'}
            if self.wireguard:
                # The station is known by its own WireGuard key (the lobby's sender is anyone with the code).
                wg_key = clean(body.get('wgKey'), 64)
                node = wg_node(wg_key)
                if not node:
                    return 400, {'error': 'key'}
            if node in self.data['members']:
                if self.wireguard:
                    member = self.data['members'][node]
                    if member.get('role') != 'owner' and not self._admit(node, member, '', wg_key):
                        return 503, {'error': 'hub'}
                    return 200, dict(self.wireguard_answer(node), requestId='')
                return 200, {'requestId': '', 'status': 'approved', 'mainNetwork': self.data['mainNetwork']}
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
                    return 503, {'error': 'hub' if self.wireguard else 'zerotier'}
                if self.wireguard:
                    return 200, dict(self.wireguard_answer(node), requestId='')
                return 200, {
                    'requestId': '',
                    'status': 'approved',
                    'mainNetwork': self.data['mainNetwork'],
                    'serverName': self.data.get('name', ''),
                    'serverOwner': self.owner_callsign(),
                }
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
            # A WireGuard group's lobby is shared by everyone with the code: the request's id (random) is the proof.
            if req is None or (req['nodeId'] != node and not (self.wireguard and node == LOBBY)):
                return 404, {'error': 'unknown'}
            answer = {
                'requestId': rid,
                'status': req['status'],
                'serverName': self.data.get('name', ''),
                'serverOwner': self.owner_callsign(),
            }
            if req['status'] == 'approved' and self.wireguard:
                answer.update(self.wireguard_answer(req['nodeId']))
            elif req['status'] == 'approved':
                answer['mainNetwork'] = self.data['mainNetwork']
            return 200, answer

    def _admit(self, node, pilot, station_name, wg_key=''):
        extra = {}
        if self.wireguard:
            hub = WIREGUARD_HUB
            address = hub.add_station(node, wg_key) if hub is not None else ''
            if not address:
                return False
            extra = {'wgAddress': address, 'wgKey': wg_key}
        else:
            try:
                self.zt.call(
                    'POST',
                    f"/controller/network/{self.data['mainNetwork']}/member/{node}",
                    {'authorized': True, 'name': pilot.get('callsign', '')},
                )
            except (OSError, ValueError):
                return False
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

    def reset_password(self, email):
        """A temporary password the owner tells the pilot (no mail is sent from a station)."""
        import secrets as _secrets

        with self.lock:
            pilot = self.data.setdefault('pilots', {}).get(norm_email(email))
            if pilot is None:
                return ''
            temporary = '-'.join(_secrets.token_hex(2) for _ in range(3))
            self.set_password(pilot['email'], *hash_password(temporary))
            self.save()
            return temporary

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

    # --- moving the server to another station of the group ------------------------------
    def offer_transfer(self, node):
        with self.lock:
            member = self.member(node)
            if member is None or member.get('role') == 'owner' or self.wireguard:
                return False
            self.data['transfer'] = {'to': node, 'state': 'offered', 'callsign': member.get('callsign', '')}
            self.save()
            return True

    def cancel_transfer(self):
        with self.lock:
            if self.data.get('transfer', {}).get('state') == 'offered':
                self.data.pop('transfer')
                self.save()

    def transfer_state(self, node):
        """Everything the new owner needs, only for the station the transfer was offered to."""
        with self.lock:
            transfer = self.data.get('transfer') or {}
            if transfer.get('to') != node or transfer.get('state') != 'offered':
                return 403, {'error': 'transfer'}
            camera_nodes = [
                (c.get('links') or {}).get('ztNode')
                for c in self.data.get('cameras', {}).values()
                if (c.get('links') or {}).get('ztNode')
            ]
            return 200, {
                'name': self.data.get('name', ''),
                'pilots': self.data.get('pilots', {}),
                'members': self.data.get('members', {}),
                'cameras': self.data.get('cameras', {}),
                'groupSettings': self.data.get('groupSettings', {}),
                'flashKeys': self.data.get('flashKeys', {}),
                'flashMarks': self.data.get('flashMarks', {}),
                'cameraNodes': camera_nodes,
                'passwords': dict(self.keys['pilots']),
            }

    def transfer_done(self, node, body):
        with self.lock:
            transfer = self.data.get('transfer') or {}
            if transfer.get('to') != node or transfer.get('state') != 'offered':
                return 403, {'error': 'transfer'}
            try:
                moved = {
                    'mainNetwork': zt.validate_network_id(body.get('mainNetwork')),
                    'serverNode': zt.validate_node_id(body.get('serverNode')),
                    'serverName': self.data.get('name', ''),
                    'serverOwner': self.owner_callsign(),
                }
            except ValueError:
                return 400, {'error': 'transfer'}
            transfer['state'] = 'done'
            self.data['movedTo'] = moved
            self.save()
            return 200, {'ok': True}

    def moved_to(self):
        return dict(self.data.get('movedTo') or {})

    def remove(self, node):
        """Take a station out of the group: it loses the main network at once."""
        with self.lock:
            member = self.data['members'].get(node)
            if member is None or member.get('role') == 'owner':
                return False
            if self.wireguard:
                hub = WIREGUARD_HUB
                if hub is not None:
                    hub.remove_station(node)
            else:
                try:
                    self.zt.call(
                        'POST',
                        f"/controller/network/{self.data['mainNetwork']}/member/{member.get('ztNode') or node}",
                        {'authorized': False},
                    )
                except (OSError, ValueError):
                    return False
            if self.data.get('wgOld') or self.data.get('ztOld'):
                hub = WIREGUARD_HUB
                if hub is not None:
                    hub.remove_station(node)  # still on the old network while the group moves
            del self.data['members'][node]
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
            keys = self.data.setdefault('flashKeys', {})
            pub = str(body.get('pub') or '')
            if 40 <= len(pub) <= 64 and all(c.isalnum() or c in '-_' for c in pub):
                if (keys.get(node) or {}).get('pub') != pub:
                    keys[node] = {'pub': pub, 'since': int(self.clock())}
            mine = (keys.get(node) or {}).get('pub', '')
            marks = self.data.setdefault('flashMarks', {})
            for mark in (body.get('marks') or [])[:50] if isinstance(body.get('marks'), list) else []:
                if isinstance(mark, dict) and mine and mark.get('pub') == mine and flash_mark.signature_ok(mark):
                    marks.setdefault(flash_mark.digest(mark), {'node': node, 'at': int(self.clock())})
            if len(marks) > 20000:
                for old in sorted(marks, key=lambda d: marks[d].get('at', 0))[: len(marks) - 20000]:
                    del marks[old]
            self.save()
        return 200, self.flash_trust()

    # --- the group's one camera password (owner, 2026-12-06: option «Б») ------------------
    def camera_password(self, node, rotate=False, password=''):
        """The group's camera passwords (newest last) for a station of the group; sealed with the other secrets,
        made on first use. rotate: «Втрачено» on any station of the group — a new one at once."""
        import camera_passwords as cp

        with self.lock:
            if self.member(node) is None:
                return 403, {'error': 'member'}
            gens = cp.clean_gens((self.keys.get('cameraPassword') or {}).get('gens'))
            if password and cp.valid(password) and (not gens or gens[-1]['p'] != password):
                # The owner's own password (camera_passwords, set on the server's own station only).
                gens = [g for g in gens if g['p'] != password] + [{'p': password, 'at': int(self.clock())}]
                gens = gens[-cp.KEEP :]
                self.keys['cameraPassword'] = {'gens': gens}
                if not self.sealed.save(self.keys) and self.sealed.persistent:
                    return 503, {'error': 'vault'}
            elif rotate or not gens:
                gens = (gens + [{'p': cp.new_password(), 'at': int(self.clock())}])[-cp.KEEP :]
                self.keys['cameraPassword'] = {'gens': gens}
                if not self.sealed.save(self.keys) and self.sealed.persistent:
                    return 503, {'error': 'vault'}  # never a password that is lost at the next start
            return 200, {'gens': gens}

    # --- the group's cameras and who flies them ----------------------------------------
    def member(self, node):
        return self.data['members'].get(node)

    def cameras(self):
        with self.lock:
            now = self.clock()
            flights = {cid: f for cid, f in self.data.setdefault('flights', {}).items() if f.get('until', 0) > now}
            out = []
            for record in self.data.setdefault('cameras', {}).values():
                item = dict(record)
                flight = flights.get(record['id'])
                item['flyingBy'] = flight['callsign'] if flight else ''
                item['flyingNode'] = flight['node'] if flight else ''
                out.append(item)
            return out

    def put_camera(self, node, record):
        """A member adds or changes a camera of the group; the newer change wins."""
        with self.lock:
            member = self.member(node)
            if member is None or not isinstance(record, dict):
                return 403, {'error': 'member'}
            cid = clean(record.get('id'), 64)
            if not cid or not clean(record.get('name')):
                return 400, {'error': 'camera'}
            cameras = self.data.setdefault('cameras', {})
            old = cameras.get(cid)
            if old is not None and int(record.get('updatedAt') or 0) < int(old.get('updatedAt') or 0):
                return 200, {'camera': old, 'kept': 'newer'}
            stored = {k: record[k] for k in CAMERA_KEYS if k in record}
            stored['id'] = cid
            stored['addedBy'] = old['addedBy'] if old else member.get('callsign', '')
            stored['updatedAt'] = int(record.get('updatedAt') or self.clock())
            stored['changedBy'] = member.get('callsign', '')
            cameras[cid] = stored
            self.save()
            return 200, {'camera': stored}

    def flight(self, node, camera_id, active):
        """Take (or keep) a camera for a flight, or give it back. The lock lasts FLIGHT_HOLD s."""
        with self.lock:
            member = self.member(node)
            if member is None:
                return 403, {'error': 'member'}
            flights = self.data.setdefault('flights', {})
            now = self.clock()
            current = flights.get(camera_id)
            if current and current.get('until', 0) > now and current['node'] != node:
                return 409, {'error': 'busy', 'flyingBy': current['callsign']}
            if active:
                flights[camera_id] = {'node': node, 'callsign': member.get('callsign', ''), 'until': now + FLIGHT_HOLD}
            else:
                flights.pop(camera_id, None)
            return 200, {'ok': True}

    def authorize_camera(self, node, camera_node):
        """A member put a camera into the group's network: let it in."""
        with self.lock:
            if self.member(node) is None:
                return 403, {'error': 'member'}
            if self.wireguard:
                return 400, {'error': 'network'}  # cameras of a WireGuard group use the hub (camera-wg)
            try:
                camera_node = zt.validate_node_id(camera_node)
                self.zt.call(
                    'POST',
                    f"/controller/network/{self.data['mainNetwork']}/member/{camera_node}",
                    {'authorized': True, 'name': 'camera'},
                )
            except (OSError, ValueError):
                return 400, {'error': 'camera'}
            return 200, {'ok': True}

    def remove_camera(self, node, camera_node):
        """«Втрачено» (owner, 2026-12-05): a member takes a lost camera out of the group's network at once."""
        with self.lock:
            if self.member(node) is None:
                return 403, {'error': 'member'}
            if self.wireguard:
                return 400, {'error': 'network'}  # cameras of a WireGuard group use the hub (camera-wg)
            try:
                camera_node = zt.validate_node_id(camera_node)
                self.zt.call(
                    'POST',
                    f"/controller/network/{self.data['mainNetwork']}/member/{camera_node}",
                    {'authorized': False, 'name': 'camera (lost)'},
                )
            except (OSError, ValueError):
                return 400, {'error': 'camera'}
            return 200, {'ok': True}

    def remove_camera_wireguard(self, node, camera_id):
        """«Втрачено» from a member's station: a lost camera with our firmware leaves the group's WireGuard hub (this
        PC) at once. The hub is set by the station (WIREGUARD_REMOVE)."""
        if self.member(node) is None:
            return 403, {'error': 'member'}
        camera_id = clean(camera_id, 64)
        if not camera_id or WIREGUARD_REMOVE is None:
            return 400, {'error': 'camera'}
        try:
            WIREGUARD_REMOVE(camera_id)
        except (OSError, ValueError):
            return 500, {'error': 'hub'}
        return 200, {'ok': True}

    def wireguard_station(self, node, key):
        """A member's station joins the group's WireGuard hub (this PC) as a client: its address there and the hub's
        key and public addresses. Blocks until the hub took it (the SYSTEM task, up to ~30 s)."""
        if self.member(node) is None:
            return 403, {'error': 'member'}
        if WIREGUARD_HUB is None:
            return 503, {'error': 'hub'}
        try:
            answer = WIREGUARD_HUB.station_join(node, clean(key, 64))
        except (OSError, ValueError):
            answer = None
        return (200, answer) if answer else (503, {'error': 'hub', 'hub': str(getattr(WIREGUARD_HUB, 'state', ''))})

    def wireguard_camera(self, node, camera_id, key):
        """A member's camera with our firmware: its key onto the hub, its address and the hub's details back."""
        if self.member(node) is None:
            return 403, {'error': 'member'}
        camera_id = clean(camera_id, 64)
        if not camera_id:
            return 400, {'error': 'camera'}
        if WIREGUARD_HUB is None:
            return 503, {'error': 'hub'}
        try:
            answer = WIREGUARD_HUB.camera_join(camera_id, clean(key, 64))
        except (OSError, ValueError):
            answer = None
        return (200, answer) if answer else (503, {'error': 'hub'})

    def pending(self):
        return [dict(r, requestId=k) for k, r in self.data['requests'].items() if r['status'] == 'pending']

    def members(self):
        return sorted(self.data['members'].values(), key=lambda m: (m.get('role') != 'owner', m.get('callsign', '')))


def make_handler(state, node_of, member_of=None):
    """HTTP handler; node_of(address) gives the sender's node ID or '' when it is not ours;
    member_of(address) gives it only for an approved station on the group's main network. A WireGuard group's lobby
    (node_of = LOBBY) reaches only the join request."""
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
            if self.path == '/v1/flash':
                return self._answer(*state.put_flash(member, body))
            if self.path == '/v1/flight':
                return self._answer(*state.flight(member, clean(body.get('cameraId'), 64), bool(body.get('active'))))
            if self.path == '/v1/camera-node':
                return self._answer(*state.authorize_camera(member, body.get('node')))
            if self.path == '/v1/camera-node/remove':
                return self._answer(*state.remove_camera(member, body.get('node')))
            if self.path == '/v1/wg/station':
                return self._answer(*state.wireguard_station(member, body.get('key')))
            if self.path == '/v1/camera-wg':
                return self._answer(*state.wireguard_camera(member, body.get('camera'), body.get('key')))
            if self.path == '/v1/zt/member':
                return self._answer(*state.zt_member(member, body.get('node')))
            if self.path == '/v1/camera-wg/remove':
                return self._answer(*state.remove_camera_wireguard(member, body.get('camera')))
            if self.path in ('/v1/me/settings', '/v1/group/settings'):
                scope = 'group' if self.path.startswith('/v1/group') else 'me'
                return self._answer(*state.put_settings(member, scope, body))
            if self.path == '/v1/me/password':
                return self._answer(*state.change_password(member, body.get('old'), body.get('new')))
            if self.path == '/v1/transfer/done':
                return self._answer(*state.transfer_done(member, body))
            if self.path == '/v1/camera-password/rotate':
                return self._answer(*state.camera_password(member, rotate=True))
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
                transfer = state.data.get('transfer') or {}
                return self._answer(
                    200,
                    {
                        'cameras': state.cameras(),
                        'movedTo': state.moved_to(),
                        'transferOffered': transfer.get('state') == 'offered' and transfer.get('to') == member,
                        'serverName': state.data.get('name', ''),
                        'serverOwner': state.owner_callsign(),
                        **state.network_answer(),
                    },
                )
            if parts in (['v1', 'me', 'settings'], ['v1', 'group', 'settings'], ['v1', 'transfer', 'state']):
                member = member_of(self.client_address[0])
                if not member:
                    return self._answer(403, {'error': 'member'})
                if parts[1] == 'transfer':
                    return self._answer(*state.transfer_state(member))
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


class DualStackServer(ThreadingHTTPServer):
    address_family = __import__('socket').AF_INET6
    daemon_threads = True

    def server_bind(self):
        import socket

        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        except (AttributeError, OSError):
            pass
        super().server_bind()


def _wireguard_node(state, address):
    """The sender over this PC's WireGuard hub: LOBBY, a member station's node, or ''."""
    import wireguard_hub

    address = str(address or '').split('%')[0]
    if address.startswith('::ffff:'):
        address = address[7:]
    if not (state.wireguard or state.data.get('wgOld')) or WIREGUARD_HUB is None:
        return ''
    if address == wireguard_hub.LOBBY_IP:
        return LOBBY if state.wireguard else ''
    return WIREGUARD_HUB.station_of(address) if address.startswith('10.47.') else ''


def node_resolver(state):
    def node_of(address):
        wg = _wireguard_node(state, address)
        if wg:
            return wg
        for network in (state.data.get('lobbyNetwork'), state.data.get('mainNetwork')):
            if network:
                node = sender_node(address, network)
                if node:
                    return state.by_zt_node(node) or node
        return ''

    return node_of


def member_resolver(state):
    def member_of(address):
        wg = _wireguard_node(state, address)
        if wg:
            return wg if wg != LOBBY and state.member(wg) else ''
        network = state.data.get('mainNetwork')
        node = sender_node(address, network) if network else ''
        node = state.by_zt_node(node) if node else ''
        return node if node and state.member(node) else ''

    return member_of


class _Servers:
    def __init__(self, servers):
        self.servers = servers

    def shutdown(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()


def start_http(state, port=PORT, host='::', node_of=None, wireguard_host='0.0.0.0'):
    """Serve the group API on the ZeroTier networks of the group (senders elsewhere are refused) and, for a WireGuard
    group, over its hub (IPv4: only connections that came in at the hub's own address 10.47.0.1).
    The lobby reaches only the join requests; the group's data only approved stations of the group."""
    handler = make_handler(state, node_of or node_resolver(state), member_resolver(state))
    servers = [DualStackServer((host, port), handler)]
    if (state.wireguard or state.data.get('wgOld')) and wireguard_host:
        try:
            v4 = ThreadingHTTPServer((wireguard_host, port), handler)
            v4.daemon_threads = True
            servers.append(v4)
        except OSError:
            pass
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return _Servers(servers)
