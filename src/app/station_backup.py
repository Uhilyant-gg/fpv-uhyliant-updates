"""Encrypted, versioned station backups with explicit transactional restore."""

import base64, json, os, secrets, sys
from pathlib import Path
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from PySide6.QtCore import QObject, Property, Signal, Slot

from settings_presets import PresetError, validate_state
from station_settings import validate_station_settings

SCHEMA = 'fpv-uhyliant-station-backup'
VERSION = 6
# Version 3 files (devices only) remain importable; version 4 adds presets and station settings;
# version 5 adds the other settings files and an open 'meta' (account e-mail, time, station name).
# Version 6 (owner decision, 2026-12-01) has two parts: the settings, open, and the locked part
# (devices, their links, the account's servers), encrypted with the account's backup key. Automatic
# copies, kept next to the data itself, leave the locked part open.
ENCRYPTED_VERSION = 5
SUPPORTED_VERSIONS = (3, 4, 5, 6)
LOCKED_SERVER_FILES = ('connections.json',)
# Settings files that go into a copy whole: of the server (shared) and of the pilot (personal).
SERVER_FILES = ('video-presets.json', 'connections.json', 'camera-audio.json', 'fc-link.json')
PERSONAL_FILES = (
    'osd-presets.json',
    'extra-windows.json',
    'controller-profiles.json',
    'controller-actions.json',
    'map-marks.json',
)
PENDING = 'pending-restore'
MAX_FILE = 4 * 1024 * 1024
KDF = 'scrypt'
CIPHER = 'aes-256-gcm'
N = 16384
R = 8
P = 1


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def _b64(value):
    return base64.b64encode(value).decode('ascii')


def _unb64(value):
    return base64.b64decode(value.encode('ascii'), validate=True)


def _derive(password, salt):
    return Scrypt(salt=salt, length=32, n=N, r=R, p=P).derive(password.encode('utf-8'))


def _aad(header):
    return _json(header)


def _seal(payload, password, meta=None):
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    header = {
        'schema': SCHEMA,
        'version': ENCRYPTED_VERSION,
        'kdf': KDF,
        'cipher': CIPHER,
        'scrypt': {'n': N, 'r': R, 'p': P},
        'salt': _b64(salt),
        'nonce': _b64(nonce),
    }
    if meta is not None:
        header['meta'] = dict(meta)
    cipher = AESGCM(_derive(password, salt)).encrypt(nonce, _json(payload), _aad(header))
    return {**header, 'ciphertext': _b64(cipher)}


def read_meta(path):
    """The open part of a copy (account e-mail, time, station), without the password; {} when none."""
    try:
        wrapper = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return {}
    meta = wrapper.get('meta') if isinstance(wrapper, dict) and wrapper.get('schema') == SCHEMA else None
    return dict(meta) if isinstance(meta, dict) else {}


# The top-level shape each module reads; a copy whose file does not fit is refused as a whole.
SHAPES = {'map-marks.json': list}


def _log(text):
    print('[station_backup] ' + text, file=sys.stderr, flush=True)


def _read_files(folder, names):
    """Present, readable files. One that is damaged (e.g. cut short by a power loss) or of a shape
    its module cannot read is left out of the copy and logged: it would be refused on restore, and
    it must not stop backups, restore or updates. A file the copy leaves out is not covered by it."""
    out = {}
    for name in names:
        path = Path(folder) / name
        if not path.exists():
            continue
        try:
            if path.stat().st_size > MAX_FILE:
                raise ValueError('too large')
            value = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError, UnicodeError) as error:
            _log(f'{name} skipped: {error}')
            continue
        if not _valid_file(name, value):
            _log(f'{name} skipped: wrong shape')
            continue
        out[name] = value
    return out


def _valid_file(name, value):
    if not isinstance(value, SHAPES.get(name, dict)):
        return False
    if name == 'osd-presets.json':
        from osd_presets import valid_file

        return valid_file(value)
    if name == 'controller-profiles.json':
        import tempfile

        from controller_profile_store import ControllerProfileStoreInvalid, JsonControllerProfileStore

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / name
            path.write_text(json.dumps(value), encoding='utf-8')
            try:
                JsonControllerProfileStore(path).load()
            except (ControllerProfileStoreInvalid, ValueError, TypeError, KeyError):
                return False
    return True


def _valid_files(value):
    if value is None:
        return {'server': {}, 'personal': {}}
    if not isinstance(value, dict) or set(value) - {'server', 'personal'}:
        raise ValueError('invalid files')
    out = {}
    for group, names in (('server', SERVER_FILES), ('personal', PERSONAL_FILES)):
        part = value.get(group) or {}
        if not isinstance(part, dict) or set(part) - set(names):
            raise ValueError('invalid files')
        if any(len(_json(v)) > MAX_FILE for v in part.values()):
            raise ValueError('file too large')
        if not all(_valid_file(name, v) for name, v in part.items()):
            raise ValueError('settings file of a wrong shape')
        out[group] = dict(part)
    return out


def _valid_covered(value):
    """The covered names a copy states, limited to known files; None when it states none."""
    if not isinstance(value, list):
        return None
    known = set(SERVER_FILES) | set(PERSONAL_FILES)
    return [n for n in value if isinstance(n, str) and n in known]


def stage_files(files, server_dir, covered=None):
    """Restored settings files wait in the server folder; the station puts them in place at its next start."""
    root = Path(server_dir) / PENDING
    temp = Path(server_dir) / (PENDING + '.tmp')
    if temp.exists():
        import shutil

        shutil.rmtree(temp)
    for group in ('server', 'personal'):
        (temp / group).mkdir(parents=True, exist_ok=True)
        for name, value in files.get(group, {}).items():
            (temp / group / name).write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding='utf-8')
    # The files the copy speaks for: one of them it does not have is removed too. The list of
    # files to remove is fixed here, so a restore cut short and finished at the next start never
    # removes a file it has already put in place. A copy that does not say what it covers
    # removes nothing.
    delete = {}
    for group, names in (('server', SERVER_FILES), ('personal', PERSONAL_FILES)):
        have = files.get(group, {})
        delete[group] = [n for n in names if n in set(covered or ()) and n not in have]
    (temp / 'complete').write_text(json.dumps({'delete': delete}), encoding='utf-8')
    if root.exists():
        import shutil

        shutil.rmtree(root)
    os.replace(temp, root)


def apply_pending(server_dir, personal_dir):
    """At start, before anything reads them: put restored settings files in place. Returns how many."""
    root = Path(server_dir) / PENDING
    if not root.is_dir():
        return 0
    try:
        plan = json.loads((root / 'complete').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        plan = {}
    # Older stations wrote a plain list; it cannot tell a file already put in place from one the
    # copy did not have, so nothing is removed for it.
    delete = plan.get('delete') if isinstance(plan, dict) else None
    delete = delete if isinstance(delete, dict) else {}
    count = 0
    failed = False
    for group, folder, names in (
        ('server', Path(server_dir), SERVER_FILES),
        ('personal', Path(personal_dir), PERSONAL_FILES),
    ):
        remove = delete.get(group) if isinstance(delete.get(group), list) else []
        for name in names:
            source = root / group / name
            try:
                if source.is_file():
                    folder.mkdir(parents=True, exist_ok=True)
                    os.replace(source, folder / name)
                    count += 1
                elif name in remove and (folder / name).is_file():
                    (folder / name).unlink()
            except OSError as error:
                # A locked file: the rest is put in place; this one is tried again at the next start.
                _log(f'restore of {name} postponed: {error}')
                failed = True
    if not failed:
        import shutil

        shutil.rmtree(root, ignore_errors=True)
    return count


def _open(wrapper, password):
    if (
        not isinstance(wrapper, dict)
        or wrapper.get('schema') != SCHEMA
        or wrapper.get('version') not in SUPPORTED_VERSIONS
        or wrapper.get('kdf') != KDF
        or wrapper.get('cipher') != CIPHER
        or wrapper.get('scrypt') != {'n': N, 'r': R, 'p': P}
    ):
        raise ValueError('unsupported backup envelope')
    header = {k: wrapper[k] for k in ('schema', 'version', 'kdf', 'cipher', 'scrypt', 'salt', 'nonce')}
    if 'meta' in wrapper:
        if not isinstance(wrapper['meta'], dict):
            raise ValueError('invalid backup meta')
        header['meta'] = wrapper['meta']
    salt, nonce, cipher = _unb64(header['salt']), _unb64(header['nonce']), _unb64(wrapper['ciphertext'])
    if len(salt) != 16 or len(nonce) != 12:
        raise ValueError('invalid backup parameters')
    plain = AESGCM(_derive(password, salt)).decrypt(nonce, cipher, _aad(header))
    return json.loads(plain.decode('utf-8'))


class StationBackup(QObject):
    changed = Signal()
    automaticFailure = Signal(str)
    restored = Signal()

    def __init__(self, devices, automatic=None, station=None, presets=None, server_dir=None, personal_dir=None):
        super().__init__()
        self.server_dir = Path(server_dir) if server_dir else None
        self.personal_dir = Path(personal_dir) if personal_dir else None
        self.devices = devices
        self.automatic = automatic
        self.station = station
        self.presets = presets
        self._result = {'ready': False, 'reason': 'Резервну копію ще не створено.', 'manifest': {}}
        self._pending = None
        # Every camera's own password (camera_passwords): only in the encrypted part of a copy.
        self.camera_secrets = None
        if automatic is not None:
            devices.setBackupGuard(self._protect_change)

    def _protect_change(self):
        if self.automatic.create():
            return True
        self.automaticFailure.emit(self.automatic.error)
        return False

    @Property('QVariantMap', notify=changed)
    def result(self):
        return dict(self._result)

    def _payload(self):
        payload = {'schema': SCHEMA, 'version': VERSION, 'devices': self.devices.exportSnapshot()}
        if self.station is not None:
            payload['stationSettings'] = self.station.exportSettings()
        if self.presets is not None:
            payload['presets'] = self.presets.load()
        if self.server_dir is not None and self.personal_dir is not None:
            payload['files'] = {
                'server': _read_files(self.server_dir, SERVER_FILES),
                'personal': _read_files(self.personal_dir, PERSONAL_FILES),
            }
            # The files this copy speaks for (a restore removes those of them it does not hold);
            # a damaged file left out is not among them, so a restore keeps whatever is there.
            skipped = {
                n
                for n in SERVER_FILES + PERSONAL_FILES
                if n not in payload['files']['server']
                and n not in payload['files']['personal']
                and ((self.server_dir / n).exists() if n in SERVER_FILES else (self.personal_dir / n).exists())
            }
            payload['covered'] = [n for n in SERVER_FILES + PERSONAL_FILES if n not in skipped]
        return payload

    def _pending_from(self, payload):
        """Validate every part of a decrypted payload before anything is restored."""
        if payload.get('schema') != SCHEMA or payload.get('version') not in SUPPORTED_VERSIONS:
            return None
        settings_only = payload.get('version') == VERSION and payload.get('devices') is None
        if not settings_only and not self.devices.validateSnapshot(payload.get('devices')):
            return None
        pending = {
            'devices': payload.get('devices'),
            'settings': None,
            'presets': None,
            'files': None,
            'servers': payload.get('servers') or [],
            'covered': _valid_covered(payload.get('covered')),
        }
        if not isinstance(pending['servers'], list) or not all(
            isinstance(x, dict) and isinstance(x.get('code'), str) for x in pending['servers']
        ):
            return None
        try:
            if 'files' in payload:
                pending['files'] = _valid_files(payload['files'])
            if 'stationSettings' in payload:
                pending['settings'] = validate_station_settings(payload['stationSettings'])
            if 'presets' in payload:
                pending['presets'] = validate_state(payload['presets'])
        except (ValueError, PresetError, TypeError):
            return None
        return pending

    # --- version 6: settings open, the locked part with the account's key ----------------------
    def write_file(self, path, meta, key=None, servers=()):
        """A two-part copy. key: the account's backup key for the locked part; None leaves it open
        (automatic copies, kept next to the data). True when written."""
        try:
            payload = self._payload()
            files = payload.get('files') or {'server': {}, 'personal': {}}
            settings = {k: payload[k] for k in ('stationSettings', 'presets') if k in payload}
            # What the copy speaks for; the locked part names its own files, so the open part says
            # nothing about them.
            covered = payload.get('covered') or []
            settings['covered'] = [n for n in covered if n not in LOCKED_SERVER_FILES]
            settings['files'] = {
                'server': {n: v for n, v in files['server'].items() if n not in LOCKED_SERVER_FILES},
                'personal': files['personal'],
            }
            locked = {
                'devices': payload['devices'],
                'files': {'server': {n: v for n, v in files['server'].items() if n in LOCKED_SERVER_FILES}},
                'servers': [dict(x) for x in servers],
                'covered': [n for n in covered if n in LOCKED_SERVER_FILES],
            }
            if key and self.camera_secrets is not None:
                locked['cameraPasswords'] = self.camera_secrets.export()
            wrapper = {
                'schema': SCHEMA,
                'version': VERSION,
                'meta': dict(meta or {}),
                'settings': settings,
                'lockedEncrypted': bool(key),
                'locked': _seal(locked, key, meta) if key else locked,
            }
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix(target.suffix + '.tmp')
            temp.write_text(json.dumps(wrapper, ensure_ascii=False, indent=1), encoding='utf-8')
            os.replace(temp, target)
            return True
        except (OSError, TypeError, ValueError, KeyError, PresetError):
            return False

    def inspect_file(self, path, key=''):
        """What a two-part copy holds. {} when it is not one; 'lock' is 'open' or 'closed' (the
        locked part did not open with this key). The open parts are prepared for restoreInspected."""
        self._pending = None
        try:
            wrapper = json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError, UnicodeError):
            return {}
        if not isinstance(wrapper, dict) or wrapper.get('schema') != SCHEMA or wrapper.get('version') != VERSION:
            return {}
        settings, locked = wrapper.get('settings'), wrapper.get('locked')
        if not isinstance(settings, dict):
            return {}
        if wrapper.get('lockedEncrypted'):
            try:
                locked = _open(locked, key) if key else None
            except (TypeError, ValueError, KeyError, InvalidTag, UnicodeError):
                locked = None
        if locked is not None and not isinstance(locked, dict):
            return {}
        sfiles = settings.get('files') or {}
        lfiles = (locked or {}).get('files') or {}
        if not isinstance(sfiles, dict) or not isinstance(lfiles, dict):
            return {}
        payload = {
            'schema': SCHEMA,
            'version': VERSION,
            'devices': (locked or {}).get('devices'),
            'files': {
                'server': {**(sfiles.get('server') or {}), **(lfiles.get('server') or {})},
                'personal': sfiles.get('personal') or {},
            },
            'servers': (locked or {}).get('servers') or [],
            # What the copy itself said it covers (an older copy: only the files it holds), never
            # today's lists, so a file the copy never knew is not removed.
            'covered': [n for n in (_valid_covered(settings.get('covered')) or ()) if n not in LOCKED_SERVER_FILES]
            + [n for n in (_valid_covered((locked or {}).get('covered')) or ()) if n in LOCKED_SERVER_FILES],
        }
        for k in ('stationSettings', 'presets'):
            if k in settings:
                payload[k] = settings[k]
        pending = self._pending_from(payload)
        if pending is None or (locked is not None and pending['devices'] is None):
            return {}
        passwords = (locked or {}).get('cameraPasswords')
        if isinstance(passwords, dict):
            # The cameras' one password (camera_passwords, «Б»): the station's passwords and which one each camera
            # has; checked again by camera_passwords.restore.
            pending['cameraPasswords'] = {
                k: passwords[k] for k in ('station', 'cameras') if isinstance(passwords.get(k), (list, dict))
            }
        self._pending = pending
        files = pending['files'] or {}
        return {
            'lock': 'open' if locked is not None else 'closed',
            'deviceCount': len(pending['devices']['devices']) if pending['devices'] else 0,
            'servers': [str(x.get('name') or x['code']) for x in pending['servers']],
            'presetCount': len(pending['presets']['presets']) if pending['presets'] is not None else 0,
            'includesSettings': pending['settings'] is not None,
            'files': sorted(list(files.get('server', {})) + list(files.get('personal', {}))),
            'execution': 'explicit-confirmation-required',
        }

    def pending_servers(self):
        return list((self._pending or {}).get('servers') or [])

    def _set(self, ready, reason, manifest=None):
        self._result = {'ready': bool(ready), 'reason': reason, 'manifest': dict(manifest or {})}
        self.changed.emit()

    @Slot(str, str, result=bool)
    def exportEncrypted(self, path, password, meta=None):
        if len(password) < 8:
            self._set(False, 'Пароль має містити щонайменше 8 символів.')
            return False
        try:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            wrapper = _seal(self._payload(), password, meta)
            temp = target.with_suffix(target.suffix + '.tmp')
            temp.write_text(json.dumps(wrapper, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(temp, target)
            self._set(
                True,
                'Створено зашифровану резервну копію.',
                {'schema': SCHEMA, 'version': VERSION, 'encrypted': True, 'cipher': CIPHER},
            )
            return True
        except (OSError, TypeError, ValueError, PresetError):
            self._set(
                False,
                'Не вдалося створити резервну копію. Перевірте доступ до вибраної папки та наявність вільного місця.',
            )
            return False

    @Slot(str, str, result='QVariantMap')
    def inspectEncryptedImport(self, path, password):
        self._pending = None
        try:
            payload = _open(json.loads(Path(path).read_text(encoding='utf-8')), password)
            pending = self._pending_from(payload)
            if pending is None:
                self._set(False, 'Не вдалося перевірити резервну копію. Перевірте пароль, файл і його сумісність.')
                return {}
            self._pending = pending
            plan = {
                'schema': SCHEMA,
                'version': payload['version'],
                'encrypted': True,
                'cipher': CIPHER,
                'deviceCount': len(pending['devices']['devices']),
                'presetCount': len(pending['presets']['presets']) if pending['presets'] is not None else 0,
                'includesSettings': pending['settings'] is not None,
                'files': sorted(
                    list((pending['files'] or {}).get('server', {}))
                    + list((pending['files'] or {}).get('personal', {}))
                ),
                'execution': 'explicit-confirmation-required',
            }
            self._set(True, 'Копію перевірено. Поточні дані не змінено.', plan)
            return dict(plan)
        except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError, InvalidTag):
            self._set(False, 'Не вдалося перевірити резервну копію. Перевірте пароль, файл і його сумісність.')
            return {}

    @Slot(result='QVariantMap')
    def inspectAutomatic(self):
        self._pending = None
        if self.automatic is None:
            self._set(False, 'Автоматичні резервні копії недоступні.')
            return {}
        payload = self.automatic.latest()
        if payload is None:
            self.automaticFailure.emit(self.automatic.error)
            self._set(False, self.automatic.error)
            return {}
        self._pending = {'devices': payload['devices'], 'settings': None, 'presets': None, 'files': None}
        plan = {
            'schema': SCHEMA,
            'version': VERSION,
            'encrypted': True,
            'deviceCount': len(payload['devices']['devices']),
            'execution': 'explicit-confirmation-required',
            'automatic': True,
        }
        self._set(True, 'Копію перевірено. Поточні дані не змінено.', plan)
        return dict(plan)

    @Slot(bool, result=bool)
    def restoreInspected(self, confirmed):
        if not confirmed or self._pending is None:
            self._set(False, 'Для відновлення підтвердьте перевірену резервну копію.')
            return False
        pending = self._pending
        self._pending = None
        if pending['devices'] is not None and not self.devices.restoreSnapshot(pending['devices']):
            self._set(
                False,
                (
                    self.automatic.error
                    if self.automatic and self.automatic.error
                    else 'Не вдалося відновити копію. Поточні дані не змінено.'
                ),
            )
            return False
        if pending.get('cameraPasswords') and self.camera_secrets is not None:
            # Kept beside the station's own passwords, never in their place.
            self.camera_secrets.restore(pending['cameraPasswords'])
        try:
            if pending['presets'] is not None and self.presets is not None:
                self.presets.replace_state(pending['presets'])
        except (OSError, PresetError):
            self._set(False, 'Пристрої відновлено, але не вдалося відновити пресети. Перевірте доступ до папки даних.')
            self.restored.emit()
            return False
        if (
            pending['settings'] is not None
            and self.station is not None
            and not self.station.applySettings(pending['settings'])
        ):
            self._set(False, 'Пристрої та пресети відновлено, але не вдалося застосувати налаштування станції.')
            self.restored.emit()
            return False
        if pending.get('files') and self.server_dir is not None:
            try:
                stage_files(pending['files'], self.server_dir, pending.get('covered'))
            except OSError:
                self._set(False, 'Пристрої та пресети відновлено, але не вдалося підготувати інші налаштування.')
                self.restored.emit()
                return False
        restored_presets = pending['presets'] is not None and self.presets is not None
        self._set(
            True,
            'Пристрої, відеопотоки, пресети та налаштування відновлено.'
            if restored_presets
            else 'Пристрої та відеопотоки відновлено.',
            {'schema': SCHEMA, 'version': VERSION, 'restored': True},
        )
        self.restored.emit()
        return True

    @Slot()
    def cancelRestore(self):
        self._pending = None
        self._set(False, 'Відновлення скасовано.')
