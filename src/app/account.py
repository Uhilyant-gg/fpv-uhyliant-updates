"""Accounts of this station and the servers of each account.

An account is a pilot: call sign, recovery e-mail, password and personal settings. Each account has
its own list of servers: working locally (this PC only), its own group server, or a joined group
server. Switching to another account asks for that account's password and restarts the station with
its settings and servers; switching server within the account restarts with that server's cameras.
The program opens the last account without asking (the password guards switching).

One password per account: the station keeps only a salted hash of it, and a key derived from it (the
same on every PC for the same e-mail and password) that the group servers know the pilot by, so a
pilot signs in to their groups on another PC without the owner's approval. Servers have no password
of their own: a new station enters a group with the invitation code and the owner's approval.
"""

import hashlib
import json
import hmac
import os
import re
import secrets
import time
import uuid
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import app_paths
from plain_names import plain_name

MAX_LEN = 40
MIN_PASSWORD = 8
ITERATIONS = 200_000
EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s.]{2,63}$')
MODES = {'local': 'Локально', 'owner': 'Власний сервер', 'member': 'Сервер групи'}


def _clean(value):
    return plain_name(value, MAX_LEN)


def norm_email(value):
    """An e-mail as the station keeps it: no spaces around, lower case (owner, 2026-12-10: the field said
    «Pasha_…@ukr.net», the group's list «pasha_…@ukr.net»). Compared the same way everywhere."""
    return str(value or '').strip().lower()


def valid_email(value):
    value = str(value or '').strip()
    return value == '' or bool(EMAIL_RE.fullmatch(value))


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', str(password).encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return {'salt': salt, 'hash': digest, 'iterations': ITERATIONS}


def check_password(password, stored):
    if not isinstance(stored, dict) or not stored.get('salt') or not stored.get('hash'):
        return False
    try:
        digest = hashlib.pbkdf2_hmac(
            'sha256', str(password).encode(), bytes.fromhex(stored['salt']), int(stored.get('iterations') or ITERATIONS)
        ).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, stored['hash'])


def backup_key(password, email):
    """What copies of the station's data are encrypted with: made from the same e-mail and password
    with its own salt, so it is never what the group servers see (server_key)."""
    salt = ('fpv-uhyliant-backup:' + str(email or '').strip().casefold()).encode()
    return hashlib.pbkdf2_hmac('sha256', str(password).encode(), salt, ITERATIONS).hex()


def server_key(password, email):
    """What the group servers know the pilot by: the same on every PC for the same e-mail and password."""
    salt = ('fpv-uhyliant-server:' + str(email or '').strip().casefold()).encode()
    return hashlib.pbkdf2_hmac('sha256', str(password).encode(), salt, ITERATIONS).hex()[:32]


class AccountRuntime(QObject):
    changed = Signal()
    restartRequested = Signal()
    keyChanged = Signal(str, str)

    def __init__(self, registry_path=None, devices=None, active=None, wizard=True, vault=None, parent=None):
        super().__init__(parent)
        self._path = Path(registry_path or app_paths.REGISTRY)
        self._devices = devices
        self._wizard = wizard
        self._vault = vault
        self._keys = {}
        self._backup_keys = {}
        self._dismissed = False
        self._last_created = ''
        self._in_flight = False
        self.let_go = (
            None  # (what follows) -> '' or why not: this PC's own groups come off its hub first (group_runtime)
        )
        self.othersFly = lambda: ''  # who else flies over this PC, its group's server ('?' = not known yet)
        self.droneArmed = lambda: False  # known armed, also when left at home with «Вийти» (startup_cameras)
        self.droneSilent = lambda: ''  # of them, last seen armed and heard no more: what to do (armed_memory)
        self.this_hub_key = lambda: ''  # this PC's WireGuard public key (set by main)
        self._registry = self._load()
        self._active = active or app_paths.active_id(self._registry)
        self._purge_removed()
        if devices is not None and getattr(devices, 'changed', None) is not None:
            devices.changed.connect(self._devices_changed)

    # --- storage ---------------------------------------------------------------
    def _load(self):
        registry = app_paths.read_registry(self._path)
        registry['accounts'] = [a for a in registry.get('accounts') or [] if isinstance(a, dict) and a.get('id')]
        for person in registry['accounts']:
            person.setdefault('servers', [])
            if isinstance(person.get('email'), str) and person['email'] != norm_email(person['email']):
                person['email'] = norm_email(person['email'])  # older records: kept as typed
        return registry

    def _save(self):
        try:
            app_paths.write_registry(self._registry, self._path)
            return True
        except OSError:
            return False

    def _purge_removed(self):
        """Data of servers the pilot left is put aside (not deleted) once it is no longer open."""
        removed = [i for i in self._registry.get('removed') or [] if i != self._active]
        if not removed:
            return
        base = self._path.parent
        for account_id in removed:
            source = app_paths.account_data(account_id, base)
            if account_id != app_paths.MAIN and source.exists():
                target = base / 'removed' / f'{account_id}-{int(time.time())}'
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(source, target)
                except OSError:
                    continue
        self._registry['removed'] = [i for i in self._registry.get('removed') or [] if i not in removed]
        self._save()

    # --- who and where ----------------------------------------------------------------
    def _people(self):
        return self._registry['accounts']

    def _person(self, person_id=None):
        if person_id:
            return next((p for p in self._people() if p['id'] == person_id), None)
        return next((p for p in self._people() if any(s['id'] == self._active for s in p['servers'])), None) or next(
            (p for p in self._people() if p['id'] in (self._active, self._registry.get('active'))), None
        )

    def _server(self, server_id=None):
        server_id = server_id or self._active
        for p in self._people():
            for s in p['servers']:
                if s['id'] == server_id:
                    return s
        return None

    def _owner_of(self, server_id):
        return next((p for p in self._people() if any(s['id'] == server_id for s in p['servers'])), None)

    def _devices_changed(self):
        # Each server remembers how many cameras it had, so the list shows them for the others too.
        s = self._server()
        if s is not None and s.get('deviceCount') != self.deviceCount:
            s['deviceCount'] = self.deviceCount
            self._save()
        self.changed.emit()

    # --- what QML sees -----------------------------------------------------------
    @Property(bool, notify=changed)
    def needsSetup(self):
        return self._wizard and not self._dismissed and not self._people()

    @Property('QVariantList', notify=changed)
    def accounts(self):
        """The pilots of this station."""
        me = self._person()
        return [
            {
                'id': p['id'],
                'callsign': p.get('callsign', ''),
                'email': p.get('email', ''),
                'kind': p.get('kind', 'local'),
                'serverCount': len(p['servers']),
                'hasPassword': bool(p.get('password')),
                'active': me is not None and p['id'] == me['id'],
            }
            for p in self._people()
        ]

    @Property(str, notify=changed)
    def personId(self):
        p = self._person()
        return p['id'] if p else ''

    @Property(bool, notify=changed)
    def hasPassword(self):
        p = self._person()
        return bool(p and p.get('password'))

    @Property('QVariantList', notify=changed)
    def servers(self):
        """The servers of the current account: name, owner and cameras."""
        person = self._person()
        out = []
        for s in person['servers'] if person else []:
            mode = s.get('mode', 'local')
            server = s.get('server') or {}
            active = s['id'] == self._active
            if mode == 'local':
                name, owner = 'Локально — лише ця станція', person.get('callsign', '')
            elif mode == 'owner':
                name, owner = server.get('name') or 'Моя група', person.get('callsign', '')
            else:
                name, owner = server.get('name') or 'Сервер групи', server.get('owner', '')
            status = server.get('status', '') if mode == 'member' else ''
            out.append(
                {
                    'id': s['id'],
                    'name': name,
                    'owner': owner,
                    'mine': mode != 'member',
                    'mode': mode,
                    'status': status,
                    'statusLabel': {
                        # «asked»: the group's owner was really asked; an own group on a new PC needs nobody's word
                        'pending': 'чекає схвалення власника'
                        if server.get('asked')
                        else 'ще не під’єднано на цьому ПК',
                        'declined': 'запит відхилено',
                    }.get(status, ''),
                    'callsign': person.get('callsign', ''),
                    'deviceCount': self.deviceCount if active else int(s.get('deviceCount') or 0),
                    'active': active,
                }
            )
        return out

    @Property(str, notify=changed)
    def activeId(self):
        """The server the station works on now (or the account's own folder when it has none)."""
        return self._active

    @Property(bool, notify=changed)
    def hasServer(self):
        return self._server() is not None

    @Property(bool, notify=changed)
    def inFlight(self):
        return self._in_flight

    @Slot(bool)
    def setInFlight(self, value):
        if bool(value) != self._in_flight:
            self._in_flight = bool(value)
            self.changed.emit()

    @Property(str, notify=changed)
    def callsign(self):
        p = self._person()
        return p.get('callsign', '') if p else ''

    @Property(str, notify=changed)
    def email(self):
        p = self._person()
        return p.get('email', '') if p else ''

    @Property(str, notify=changed)
    def mode(self):
        s = self._server()
        return s.get('mode', 'local') if s else 'local'

    @Property(str, notify=changed)
    def stationName(self):
        return self._registry.get('stationName', '')

    @Property(str, notify=changed)
    def displayName(self):
        return self.callsign or 'Пілот'

    @Property(int, notify=changed)
    def deviceCount(self):
        items = getattr(self._devices, 'items', None) or []
        return sum(1 for x in items if not x.get('archived'))

    def has_own_cameras(self):
        """A camera somebody added here: one a search only heard («found») is in the network, not this PC's."""
        items = getattr(self._devices, 'items', None) or []
        return any(
            not x.get('archived') and (x.get('onboardingState') or 'ready') in ('ready', 'adding') for x in items
        )

    @Property('QVariantMap', notify=changed)
    def localSummary(self):
        """What the current server keeps on this station: cameras, drone presets and the folder."""
        items = getattr(self._devices, 'items', None) or []
        folder = app_paths.account_data(self._active, self._path.parent)
        try:
            presets = json.loads((folder / 'presets.json').read_text(encoding='utf-8')).get('presets') or []
        except (OSError, ValueError, AttributeError):
            presets = []
        return {
            'cameras': self.deviceCount,
            'archived': sum(1 for x in items if x.get('archived')),
            'dronePresets': len(presets) if isinstance(presets, list) else 0,
            'folder': str(folder),
        }

    @Property(str, notify=changed)
    def lastCreatedId(self):
        return self._last_created

    # --- the password and the key the servers know the pilot by -------------------------------
    def _remember_key(self, person, password):
        key = server_key(password, person.get('email', ''))
        self._keys[person['id']] = key
        # The key is made from the e-mail too: after the e-mail changes it is asked for again.
        person['keyEmail'] = person.get('email', '').strip().casefold()
        backup = backup_key(password, person.get('email', ''))
        self._backup_keys[person['id']] = backup
        if self._vault is not None and getattr(self._vault, 'available', True):
            try:
                self._vault.put('group/pilot-' + person['id'], key.encode())
                self._vault.put('backup/pilot-' + person['id'], backup.encode())
            except Exception:
                pass

    def backup_key(self, person_id=None):
        """The key of this account's copies; never sent anywhere. '' until the password is typed
        on this PC (or after the e-mail changed)."""
        person = self._person(person_id)
        if person is None:
            return ''
        made_for = person.get('keyEmail')
        if made_for is not None and made_for != person.get('email', '').strip().casefold():
            return ''
        key = self._backup_keys.get(person['id'], '')
        if not key and self._vault is not None:
            try:
                value = self._vault.get('backup/pilot-' + person['id'])
                key = value.decode() if value else ''
            except Exception:
                key = ''
        return key

    def server_key(self, person_id=None, any_email=False):
        person = self._person(person_id)
        if person is None:
            return ''
        made_for = person.get('keyEmail')
        if not any_email and made_for is not None and made_for != person.get('email', '').strip().casefold():
            return ''
        key = self._keys.get(person['id'], '')
        if not key and self._vault is not None:
            try:
                value = self._vault.get('group/pilot-' + person['id'])
                key = value.decode() if value else ''
            except Exception:
                key = ''
        return key

    def email_changed_since_password(self):
        """The e-mail was changed after the password was set: a letter to it does not prove whose the account is."""
        person = self._person() or {}
        made_for = person.get('keyEmail')
        return made_for is not None and made_for != person.get('email', '').strip().casefold()

    @Slot(str, result=bool)
    def rememberPassword(self, password):
        """The current account's password typed once on this PC: its keys are kept (Windows vault)."""
        person = self._person()
        if person is None or not check_password(password, person.get('password')):
            return False
        self._remember_key(person, password)
        self._save()
        return True

    @Slot(str, str, result=str)
    def setPassword(self, old, new):
        """Set or change the current account's password; returns '' or a plain reason."""
        person = self._person()
        if person is None:
            return 'Немає акаунта.'
        if person.get('password') and not check_password(old, person['password']):
            return 'Поточний пароль неправильний.'
        if len(new) < MIN_PASSWORD:
            return 'Пароль має бути щонайменше з 8 символів.'
        old_key = self.server_key(any_email=True)
        person['password'] = hash_password(new)
        self._remember_key(person, new)
        if not self._save():
            return 'Не вдалося зберегти пароль.'
        self.keyChanged.emit(old_key, self.server_key())
        self.changed.emit()
        return ''

    # --- accounts ----------------------------------------------------------------------
    def _new_person(self, callsign, email):
        person = {
            'id': uuid.uuid4().hex[:12],
            'callsign': callsign,
            'email': email,
            'kind': 'local',
            'servers': [],
            'activeServer': '',
            'created': int(time.time()),
        }
        self._people().append(person)
        return person

    def person_problem(self, callsign, email, password):
        """Why such an account cannot be made on this station, '' when it can (nothing is made)."""
        callsign, email = _clean(callsign), norm_email(email)
        if not callsign:
            return 'Вкажіть позивний.'
        if not valid_email(email):
            return 'Пошта виглядає неправильно.'
        if len(password) < MIN_PASSWORD:
            return 'Пароль має бути щонайменше з 8 символів.'
        if any(p.get('callsign', '').casefold() == callsign.casefold() for p in self._people()):
            return 'Акаунт з таким позивним уже є на цій станції.'
        return ''

    @Slot(str, str, str, result=str)
    def createPerson(self, callsign, email, password):
        """A new account (no server yet); returns '' or a plain reason. lastCreatedId is its id.

        The very first account of a station takes the data the station already had as its local
        server, so a station that worked before keeps its cameras."""
        reason = self.person_problem(callsign, email, password)
        if reason:
            return reason
        callsign, email = _clean(callsign), norm_email(email)
        first = not self._people()
        person = self._new_person(callsign, email)
        person['password'] = hash_password(password)
        self._remember_key(person, password)
        if first:
            self._registry['active'] = person['id']
            if not self._registry.get('retiredMain'):
                person['servers'].append({'id': app_paths.MAIN, 'mode': 'local', 'created': int(time.time())})
                person['activeServer'] = app_paths.MAIN
                self._active = app_paths.MAIN
        if not self._save():
            self._people().remove(person)
            return 'Не вдалося зберегти акаунт.'
        self._last_created = person['id']
        self.changed.emit()
        return ''

    @Slot(result=str)
    def whyNotSwitch(self):
        """Why another account or server cannot be opened now ('' = it can): the station starts anew for it."""
        if self._in_flight:
            return 'Спершу завершіть політ.'
        silent = self.droneSilent()
        if silent:
            return silent + '.'
        if self.droneArmed():
            return 'Мотори увімкнено. Спершу посадіть його й вимкніть мотори.'
        who = self.othersFly()
        if who == '?':
            return 'Ще не відомо, чи хтось із групи летить через цей ПК. Спробуйте за хвилину.'
        if who.endswith('.'):
            return who  # a sentence already (group_runtime.why_others)
        return f'Зараз через цей ПК летить {who}. Спробуйте після посадки.' if who else ''

    @Slot(str, str, result=str)
    def switchAccount(self, person_id, password):
        """Move to another account (its password is asked); restarts. Returns '' or a reason."""
        person = self._person(person_id)
        me = self._person()
        if person is None:
            return 'Немає такого акаунта.'
        busy = self.whyNotSwitch()
        if busy:
            return busy
        if me is not None and person['id'] == me['id']:
            return ''
        if person.get('password') and not check_password(password, person['password']):
            return 'Пароль неправильний.'
        if person.get('password'):
            self._remember_key(person, password)
        self._registry['active'] = person['id']
        if not self._save():
            return 'Не вдалося перейти.'
        self.restartRequested.emit()
        return ''

    @Slot(str, str, str, result=bool)
    def save(self, callsign, email, station_name):
        p = self._person()
        if p is None or not _clean(callsign) or not valid_email(email):
            return False
        p['callsign'], p['email'] = _clean(callsign), norm_email(email)
        if station_name:
            self._registry['stationName'] = _clean(station_name)
        ok = self._save()
        self.changed.emit()
        return ok

    @Slot(str, result=bool)
    def saveStationName(self, name):
        self._registry['stationName'] = _clean(name)
        ok = self._save()
        self.changed.emit()
        return ok

    @Slot(str, str, result=str)
    def removePerson(self, person_id, password):
        """Delete an account from this station (asked with its password). Its servers' data is put
        aside. Removing the current one restarts on another account or in the wizard."""
        person = self._person(person_id)
        if person is None:
            return 'Немає такого акаунта.'
        busy = self.whyNotSwitch()
        if busy:
            return busy
        if person.get('password') and not check_password(password, person['password']):
            return 'Пароль неправильний.'
        if (
            self.let_go is not None
            and person_id == self.personId
            and any(s['mode'] == 'owner' for s in person['servers'])
        ):
            return self.let_go(lambda: self.remove_now(person_id))
        return self.remove_now(person_id)

    def remove_now(self, person_id):
        """removePerson when its groups are off this PC's hub. '' or a reason."""
        person = self._person(person_id)
        busy = self.whyNotSwitch()
        if person is None or busy:
            return busy or 'Немає такого акаунта.'
        current = self._person()
        self._people().remove(person)
        for s in person['servers']:
            self._retire(s['id'])
        if current is not None and current['id'] == person['id']:
            others = self._people()
            self._registry['active'] = others[0]['id'] if others else ''
            if not self._save():
                return 'Не вдалося видалити акаунт.'
            self.restartRequested.emit()
            return ''
        if not self._save():
            return 'Не вдалося видалити акаунт.'
        self.changed.emit()
        return ''

    def _retire(self, server_id):
        self._registry.setdefault('removed', []).append(server_id)
        if server_id == app_paths.MAIN:
            # The station's first data folder is not reused for a new server.
            self._registry['retiredMain'] = True

    # --- servers of the current account -------------------------------------------------------
    def entry(self, server_id):
        """A server with the pilot it belongs to (call sign, e-mail)."""
        s = self._server(server_id)
        if s is None:
            return {}
        person = self._owner_of(server_id) or {}
        return dict(s, callsign=person.get('callsign', ''), email=person.get('email', ''))

    def update_server_for(self, server_id, mode=None, **values):
        s = self._server(server_id)
        if s is None:
            return False
        s.setdefault('server', {}).update(values)
        if mode in MODES:
            s['mode'] = mode
        ok = self._save()
        self.changed.emit()
        return ok

    def _code_reason(self, mode, code):
        import invite_code

        if mode != 'member':
            return ''
        try:
            return self.own_wireguard_reason(invite_code.parse_wireguard(code)['hubKey'])
        except ValueError:
            return ''

    def own_wireguard_reason(self, hub_key):
        """'' or why a WireGuard group's code makes no sense here: this PC is that group's hub (its server)."""
        for s in self.all_servers():
            wg = (s.get('server') or {}).get('wg') or {}
            if s.get('mode') == 'member' and wg.get('hubKey') == hub_key:
                name = (s.get('server') or {}).get('name') or ''
                return 'Ця станція вже в цій групі' + (' «' + name + '»' if name else '') + '.'
        try:
            own = str(self.this_hub_key() or '')
        except Exception:
            own = ''
        if own and own == hub_key:
            return 'Цей комп’ютер — сервер цієї групи. Код запрошення потрібен іншим станціям.'
        return ''

    def all_servers(self):
        """Every server saved on this station, of every account."""
        return [x for p in self._people() for x in p.get('servers') or [] if isinstance(x, dict)]

    def server_info(self):
        s = self._server()
        return dict(s.get('server') or {}) if s else {}

    def update_server(self, **values):
        return self.update_server_for(self._active, **values)

    def _server_entry(self, mode, extra):
        import invite_code

        if mode not in MODES:
            return None, 'Невідомий вид сервера.'
        server = {}
        if mode == 'owner':
            server = {'name': _clean(extra) or 'Моя група', 'network': 'wireguard'}
        elif mode == 'member':
            import cloud_groups

            # A group in the cloud (plan step 3): a short code «UH-XXXX-XXXX-XXXX», checked by the cloud.
            cloud_code = cloud_groups.norm_code(extra)
            if cloud_code:
                server = {'code': cloud_code, 'status': 'pending', 'network': 'wireguard'}
                entry = {'id': uuid.uuid4().hex[:12], 'mode': mode, 'created': int(time.time()), 'server': server}
                return entry, ''
            # An older group of a PC hub: the long code, pasted, kept without spaces.
            try:
                hub_key = invite_code.parse_wireguard(extra)['hubKey']
            except ValueError:
                return None, 'Код запрошення неправильний. Перевірте його.'
            reason = self.own_wireguard_reason(hub_key)
            if reason:
                return None, reason
            code = ''.join(str(extra).split()).upper()
            server = {'code': code, 'status': 'pending', 'network': 'wireguard'}
        entry = {'id': uuid.uuid4().hex[:12], 'mode': mode, 'created': int(time.time())}
        if server:
            entry['server'] = server
        return entry, ''

    @Slot(str, str, result=str)
    def createServer(self, mode, extra):
        """Add a server to the current account; returns '' or a plain reason. lastCreatedId is its id.

        mode: 'local'; 'owner' (extra: the group's name); 'member' (extra: the invitation code).
        """
        person = self._person()
        if person is None:
            return 'Спершу створіть акаунт.'
        reason = self._code_reason(mode, extra)
        if reason:
            return reason
        if mode in ('owner', 'member'):
            if not person.get('email'):
                return 'Для сервера групи вкажіть в акаунті пошту — для відновлення пароля.'
            if not self.server_key():
                return 'Для сервера групи задайте пароль акаунта (⚙ біля акаунта).'
        entry, error = self._server_entry(mode, extra)
        if error:
            return error
        person['servers'].append(entry)
        if not self._save():
            person['servers'].pop()
            return 'Не вдалося зберегти сервер.'
        self._last_created = entry['id']
        self.changed.emit()
        return ''

    @Slot(str, result=str)
    def makeGroup(self, name):
        """The local server becomes this account's group server in place: its cameras and presets
        stay where they are. Returns '' or a plain reason; the group itself is set up by groupServer."""
        person, s = self._person(), self._server()
        if person is None or s is None or s.get('mode', 'local') != 'local':
            return 'Це не локальний сервер.'
        if self._in_flight:
            return 'Під час польоту недоступно.'
        if not person.get('email'):
            return 'Для сервера групи вкажіть в акаунті пошту — для відновлення пароля.'
        if not self.server_key():
            return 'Для сервера групи задайте пароль акаунта (⚙ біля акаунта).'
        s['mode'] = 'owner'
        s['server'] = {'name': _clean(name) or 'Моя група'}
        if not self._save():
            s['mode'] = 'local'
            s.pop('server', None)
            return 'Не вдалося зберегти сервер.'
        self.changed.emit()
        return ''

    @Slot(str, str, str, str, str, result=str)
    def createAccount(self, mode, callsign, email, station_name, extra):
        """A server for the pilot with this call sign and e-mail; the account is made when it is not
        there yet (without a password). The first server of a station keeps the station's data."""
        callsign, email = _clean(callsign), norm_email(email)
        if mode not in MODES:
            return 'Невідомий вид акаунта.'
        if not callsign:
            return 'Вкажіть позивний.'
        if not valid_email(email):
            return 'Пошта виглядає неправильно.'
        if mode != 'local' and not email:
            return 'Для сервера групи потрібна пошта — для відновлення пароля.'
        entry, error = self._server_entry(mode, extra)
        if error:
            return error
        person = next(
            (
                p
                for p in self._people()
                if p.get('callsign', '').casefold() == callsign.casefold()
                and p.get('email', '').casefold() == email.casefold()
            ),
            None,
        )
        new_person = person is None
        if new_person:
            person = self._new_person(callsign, email)
        first = not any(p['servers'] for p in self._people()) and not self._registry.get('retiredMain')
        if first:
            entry['id'] = app_paths.MAIN
        person['servers'].append(entry)
        if _clean(station_name):
            self._registry['stationName'] = _clean(station_name)
        if first:
            person['activeServer'] = entry['id']
            self._registry['active'] = person['id']
            self._active = entry['id']
        if not self._save():
            person['servers'].pop()
            if new_person:
                self._people().remove(person)
            return 'Не вдалося зберегти акаунт.'
        self._last_created = entry['id']
        self.changed.emit()
        return ''

    @Slot(str, str, str, result=str)
    def createLocal(self, callsign, email, station_name):
        return self.createAccount('local', callsign, email, station_name, '')

    @Slot(str, result=bool)
    def switchTo(self, server_id):
        """Move to another server; restarts. A server of another account with a password is reached
        with switchAccount (its password) instead."""
        if server_id == self._active or self.whyNotSwitch():
            return False
        owner = self._owner_of(server_id)
        if owner is None:
            return False
        me = self._person()
        if me is not None and owner['id'] != me['id'] and owner.get('password'):
            return False
        owner['activeServer'] = server_id
        self._registry['active'] = owner['id']
        if not self._save():
            return False
        self.restartRequested.emit()
        return True

    @Slot(result=bool)
    def leaveCurrent(self):
        """Remove the current server from the account and restart on its next server (or none)."""
        person = self._person()
        s = self._server()
        if person is None or s is None or self._in_flight:
            return False
        person['servers'] = [x for x in person['servers'] if x['id'] != s['id']]
        self._retire(s['id'])
        person['activeServer'] = person['servers'][0]['id'] if person['servers'] else ''
        if not self._save():
            return False
        self.restartRequested.emit()
        return True

    def remove_other(self, server_id):
        """Remove a server of the current account that the station is not on (owner, 2026-12-06: deleting a
        server without moving to it first). No restart: the station stays where it is; the server's data are
        put aside at the next start."""
        person = self._person()
        if person is None or self._in_flight or not server_id or server_id == self._active:
            return False
        if not any(x['id'] == server_id for x in person['servers']):
            return False
        person['servers'] = [x for x in person['servers'] if x['id'] != server_id]
        self._retire(server_id)
        if person.get('activeServer') == server_id:
            person['activeServer'] = self._active
        if not self._save():
            return False
        self.changed.emit()
        return True

    def leave_all(self):
        """Remove every server of the current account (the account stays); restarts."""
        person = self._person()
        if person is None or self._in_flight or not person['servers']:
            return False
        for s in person['servers']:
            self._retire(s['id'])
        person['servers'] = []
        person['activeServer'] = ''
        if not self._save():
            return False
        self.restartRequested.emit()
        return True

    # --- the cloud account (cloud_runtime, cloud_station) --------------------------------------------
    def password_ok(self, password):
        person = self._person()
        return bool(person and check_password(password, person.get('password')))

    def adopt_password(self, password):
        """The account's password as the cloud knows it (changed on another PC)."""
        person = self._person()
        if person is None:
            return False
        old_key = self.server_key(any_email=True)
        person['password'] = hash_password(password)
        self._remember_key(person, password)
        if not self._save():
            return False
        self.keyChanged.emit(old_key, self.server_key())
        self.changed.emit()
        return True

    def createSyncedPerson(self, callsign, email, password, keep_local):
        """An account that came from the cloud onto a station with none. keep_local: the station already has
        cameras, so they stay as its local server."""
        email = norm_email(email)
        person = self._new_person(_clean(callsign) or email.split('@')[0], email)
        person['password'] = hash_password(password)
        self._remember_key(person, password)
        self._registry['active'] = person['id']
        if keep_local and not self._registry.get('retiredMain'):
            person['servers'].append({'id': app_paths.MAIN, 'mode': 'local', 'created': int(time.time())})
            person['activeServer'] = app_paths.MAIN
        self._active = person['activeServer'] or person['id']
        if not self._save():
            self._people().remove(person)
            return False
        self.changed.emit()
        return True

    def cloud_entries(self):
        """The current account's servers, as kept (copies)."""
        person = self._person()
        return json.loads(json.dumps(person['servers'])) if person else []

    def cloud_callsign(self, callsign):
        person = self._person()
        callsign = _clean(callsign)
        if person is None or not callsign:
            return False
        person['callsign'] = callsign
        ok = self._save()
        self.changed.emit()
        return ok

    def cloud_server(self, entry):
        """A server of this account as another PC has it. A server kept here keeps its kind and its joining."""
        person = self._person()
        if person is None or not app_paths.ID_RE.fullmatch(str(entry.get('id', ''))) or entry.get('mode') not in MODES:
            return False
        old = next((s for s in person['servers'] if s['id'] == entry['id']), None)
        if old is None:
            new = dict(entry)
            if new['mode'] == 'member':
                new['server'] = dict(new.get('server') or {}, status='pending', network='wireguard')
            person['servers'].append(new)
        elif old.get('mode') != entry['mode']:
            if old.get('mode') == 'local' and 'cloud' in entry:  # another PC made it a group: join it as a station
                old.update(mode='member', cloud=entry['cloud'])
                old['server'] = dict(entry.get('server') or {}, status='pending', network='wireguard')
            elif 'cloud' in old and entry['mode'] == 'local':  # the group was dissolved
                old['mode'] = 'local'
                old.pop('server', None)
                old.pop('cloud', None)
            else:
                return False  # not the same kind of server: nothing is changed, nothing is agreed
        else:
            if entry.get('server'):
                old.setdefault('server', {}).update({k: v for k, v in entry['server'].items() if v})
            if 'cloud' in entry:
                old['cloud'] = entry['cloud']
        ids = [s['id'] for s in person['servers']]
        if person.get('activeServer') not in ids:
            person['activeServer'] = app_paths.MAIN if app_paths.MAIN in ids else ids[0]
        ok = self._save()
        self.changed.emit()
        return ok

    def open_first(self, server_id):
        """The server a PC opens after its first sign-in (camera_home.choose_server); the caller restarts. Any later
        choice is the pilot's (switchTo)."""
        person = self._person()
        if person is None or not any(s['id'] == server_id for s in person['servers']):
            return False
        person['activeServer'] = server_id
        return self._save()

    def cloud_remove(self, server_id):
        """A server removed on another PC (its data here is put aside, not deleted)."""
        person = self._person()
        if person is None or not any(s['id'] == server_id for s in person['servers']):
            return True
        person['servers'] = [s for s in person['servers'] if s['id'] != server_id]
        self._retire(server_id)
        if person.get('activeServer') == server_id:
            person['activeServer'] = person['servers'][0]['id'] if person['servers'] else ''
        ok = self._save()
        self.changed.emit()
        return ok

    @Slot()
    def dismissSetup(self):
        self._dismissed = True
        self.changed.emit()
