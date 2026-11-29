"""Accounts of this station.

An account is local (this PC only) or bound to a group server (own server or joined; the server
part comes in the next step). Several accounts can live on one station; one is active, and its
cameras and settings are used (app_paths). The first account takes the data the station already
had. Switching to another account restarts the program with that account's data.
"""

import json
import os
import re
import time
import uuid
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import app_paths

MAX_LEN = 40
EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s.]{2,63}$')
MODES = {'local': 'Локально', 'owner': 'Власний сервер', 'member': 'Сервер групи'}


def _clean(value):
    return ' '.join(str(value or '').split())[:MAX_LEN]


def valid_email(value):
    value = str(value or '').strip()
    return value == '' or bool(EMAIL_RE.fullmatch(value))


class AccountRuntime(QObject):
    changed = Signal()
    restartRequested = Signal()

    def __init__(self, registry_path=None, devices=None, legacy_path=None, active=None, wizard=True, parent=None):
        super().__init__(parent)
        self._path = Path(registry_path or app_paths.REGISTRY)
        self._devices = devices
        self._wizard = wizard
        self._dismissed = False
        self._last_created = ''
        self._in_flight = False
        self._registry = self._load(legacy_path)
        self._active = active or app_paths.active_id(self._registry)
        self._purge_removed()
        if devices is not None and getattr(devices, 'changed', None) is not None:
            devices.changed.connect(self._devices_changed)

    # --- storage ---------------------------------------------------------------
    def _load(self, legacy_path):
        registry = app_paths.read_registry(self._path)
        accounts = [a for a in registry.get('accounts') or [] if isinstance(a, dict) and a.get('id')]
        registry['accounts'] = accounts
        if not accounts and legacy_path is not None:
            # The single-account file of 2.0.24 development builds: keep its names.
            try:
                old = json.loads(Path(legacy_path).read_text(encoding='utf-8'))
                registry.setdefault('stationName', _clean(old.get('stationName')))
                registry['_legacyCallsign'] = _clean(old.get('callsign'))
            except (OSError, ValueError, AttributeError):
                pass
        return registry

    def _save(self):
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            data = {k: v for k, v in self._registry.items() if not k.startswith('_')}
            tmp = self._path.with_name(self._path.name + '.tmp')
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
            os.replace(tmp, self._path)
            return True
        except OSError:
            return False

    def _purge_removed(self):
        """Data of accounts the pilot left is put aside (not deleted) once it is no longer open."""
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

    def _account(self, account_id=None):
        account_id = account_id or self._active
        return next((a for a in self._registry['accounts'] if a['id'] == account_id), None)

    def _devices_changed(self):
        # Each server remembers how many cameras it had, so the list shows them for the others too.
        a = self._account()
        if a is not None and a.get('deviceCount') != self.deviceCount:
            a['deviceCount'] = self.deviceCount
            self._save()
        self.changed.emit()

    # --- what QML sees -----------------------------------------------------------
    @Property(bool, notify=changed)
    def needsSetup(self):
        return self._wizard and not self._dismissed and not self._registry['accounts']

    @Property('QVariantList', notify=changed)
    def accounts(self):
        return [
            {
                'id': a['id'],
                'callsign': a.get('callsign', ''),
                'email': a.get('email', ''),
                'mode': a.get('mode', 'local'),
                'modeLabel': MODES.get(a.get('mode', 'local'), ''),
                'active': a['id'] == self._active,
            }
            for a in self._registry['accounts']
        ]

    @Property('QVariantList', notify=changed)
    def servers(self):
        """The servers this station works with (one per account): name, owner and cameras."""
        out = []
        for a in self._registry['accounts']:
            mode = a.get('mode', 'local')
            server = a.get('server') or {}
            active = a['id'] == self._active
            if mode == 'local':
                name, owner = 'Локально — лише ця станція', a.get('callsign', '')
            elif mode == 'owner':
                name, owner = server.get('name') or 'Моя група', a.get('callsign', '')
            else:
                name, owner = server.get('name') or 'Сервер групи', server.get('owner', '')
            status = server.get('status', '') if mode == 'member' else ''
            out.append(
                {
                    'id': a['id'],
                    'name': name,
                    'owner': owner,
                    'mine': mode != 'member',
                    'mode': mode,
                    'modeLabel': MODES.get(mode, ''),
                    'status': status,
                    'statusLabel': {'pending': 'чекає схвалення власника', 'declined': 'запит відхилено'}.get(
                        status, ''
                    ),
                    'callsign': a.get('callsign', ''),
                    'deviceCount': self.deviceCount if active else int(a.get('deviceCount') or 0),
                    'active': active,
                }
            )
        return out

    @Property(bool, notify=changed)
    def inFlight(self):
        return self._in_flight

    @Slot(bool)
    def setInFlight(self, value):
        if bool(value) != self._in_flight:
            self._in_flight = bool(value)
            self.changed.emit()

    @Slot(result=bool)
    def leaveCurrent(self):
        """Remove the current account from this station and restart on another one (or the wizard)."""
        a = self._account()
        if a is None or self._in_flight:
            return False
        self._registry['accounts'] = [x for x in self._registry['accounts'] if x['id'] != a['id']]
        self._registry.setdefault('removed', []).append(a['id'])
        if a['id'] == app_paths.MAIN:
            # The station's first data folder is not reused for a new account.
            self._registry['retiredMain'] = True
        others = self._registry['accounts']
        self._registry['active'] = others[0]['id'] if others else app_paths.MAIN
        if not self._save():
            return False
        self.restartRequested.emit()
        return True

    @Property(str, notify=changed)
    def activeId(self):
        return self._active

    @Property(str, notify=changed)
    def callsign(self):
        a = self._account()
        return a.get('callsign', '') if a else self._registry.get('_legacyCallsign', '')

    @Property(str, notify=changed)
    def email(self):
        a = self._account()
        return a.get('email', '') if a else ''

    @Property(str, notify=changed)
    def mode(self):
        a = self._account()
        return a.get('mode', 'local') if a else 'local'

    @Property(str, notify=changed)
    def modeLabel(self):
        return MODES.get(self.mode, '')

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

    @Property(bool, constant=True)
    def serverAvailable(self):
        return True

    # --- actions -------------------------------------------------------------------
    @Slot(str, result=bool)
    def validEmail(self, value):
        return valid_email(value)

    @Slot(str, str, str, result=str)
    def createLocal(self, callsign, email, station_name):
        return self.createAccount('local', callsign, email, station_name, '')

    @Property(str, notify=changed)
    def lastCreatedId(self):
        return self._last_created

    def entry(self, account_id):
        a = self._account(account_id)
        return dict(a) if a else {}

    def update_server_for(self, account_id, mode=None, **values):
        a = self._account(account_id)
        if a is None:
            return False
        a.setdefault('server', {}).update(values)
        if mode in MODES:
            a['mode'] = mode
        ok = self._save()
        self.changed.emit()
        return ok

    @Slot(str, str, str, str, str, result=str)
    def createAccount(self, mode, callsign, email, station_name, extra):
        """Create an account; returns '' or a plain reason. The first one keeps this station's data.

        mode: 'local'; 'owner' (extra: the group's name); 'member' (extra: the invitation code).
        """
        import invite_code

        callsign, email = _clean(callsign), str(email or '').strip()
        if mode not in MODES:
            return 'Невідомий вид акаунта.'
        if not callsign:
            return 'Вкажіть позивний.'
        if not valid_email(email):
            return 'Пошта виглядає неправильно.'
        if mode != 'local' and not email:
            return 'Для сервера групи потрібна пошта — для відновлення пароля.'
        server = {}
        if mode == 'owner':
            server = {'name': _clean(extra) or 'Моя група'}
        elif mode == 'member':
            try:
                invite_code.parse(extra)
            except ValueError:
                return 'Код запрошення неправильний. Перевірте його.'
            server = {'code': str(extra).strip().upper(), 'status': 'pending'}
        first = not self._registry['accounts'] and not self._registry.get('retiredMain')
        account_id = app_paths.MAIN if first else uuid.uuid4().hex[:12]
        entry = {'id': account_id, 'callsign': callsign, 'email': email, 'mode': mode, 'created': int(time.time())}
        if server:
            entry['server'] = server
        self._registry['accounts'].append(entry)
        if _clean(station_name):
            self._registry['stationName'] = _clean(station_name)
        self._registry['active'] = account_id
        if not self._save():
            self._registry['accounts'].pop()
            return 'Не вдалося зберегти акаунт.'
        self._last_created = account_id
        if first:
            self._active = account_id
        else:
            # Stay on the current account until the new one is set up; switchTo() restarts.
            self._registry['active'] = self._active
            self._save()
        self.changed.emit()
        return ''

    def server_info(self):
        a = self._account()
        return dict(a.get('server') or {}) if a else {}

    def update_server(self, **values):
        a = self._account()
        if a is None:
            return False
        a.setdefault('server', {}).update(values)
        ok = self._save()
        self.changed.emit()
        return ok

    @Slot(str, str, str, result=bool)
    def save(self, callsign, email, station_name):
        a = self._account()
        if a is None or not _clean(callsign) or not valid_email(email):
            return False
        a['callsign'], a['email'] = _clean(callsign), str(email or '').strip()
        self._registry['stationName'] = _clean(station_name)
        ok = self._save()
        self.changed.emit()
        return ok

    @Slot(str, result=bool)
    def switchTo(self, account_id):
        if self._in_flight or account_id == self._active or self._account(account_id) is None:
            return False
        self._registry['active'] = account_id
        if not self._save():
            return False
        self.restartRequested.emit()
        return True

    @Slot()
    def dismissSetup(self):
        self._dismissed = True
        self.changed.emit()
