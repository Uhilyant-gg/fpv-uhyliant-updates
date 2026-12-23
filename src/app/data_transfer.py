"""«Перенесення даних»: the station's data in one file and back, with no separate password.

A copy has two parts (owner decision, 2026-12-01): the settings, open on any PC, and «🔒 Акаунт,
сервери й пристрої», encrypted with the account's backup key (its e-mail and password with its own
salt, never sent anywhere). On this account the locked part opens by itself; on another the
account's password opens it, or only the settings are restored. Saving picks the place by itself (a flash drive when one is
plugged in, otherwise Documents) and checks the file it wrote. Restoring shows what the file holds,
keeps the current state first (so it can be put back for 7 days) and restarts the station.
Automatic copies are made by themselves: once a day, before an update and before a restore; the
last 7 are kept.
"""

from __future__ import annotations

import json
import string
import sys
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

import account as account_module
import gui_offload
from station_backup import PERSONAL_FILES, SERVER_FILES, read_meta
from json_store import read_json_dict, write_json_atomic

KEEP = 7
CLOCK_SLACK_S = 3600  # a copy this far «ahead» of the clock is still today's (a time zone or summer time change)
DAY = 24 * 3600
UNDO_DAYS = 7
SUFFIX = '.fub'
FILE_LABELS = {
    'video-presets.json': 'Відеопресети станції',
    'connections.json': 'Зв’язок пристроїв',
    'camera-audio.json': 'Звук камер',
    'fc-link.json': 'Порт польотного контролера',
    'osd-logo.json': 'Логотип на відео',
    'osd-presets.json': 'Пресети OSD',
    'extra-windows.json': 'Розташування вікон',
    'controller-profiles.json': 'Пульт',
    'controller-actions.json': 'Кнопки пульта',
    'map-marks.json': 'Мітки на мапі',
}
NO_COPY = 'Не вдалося зберегти теперішній стан перед відновленням. Нічого не змінено. Перевірте місце на диску.'
LOCKED_FILES = ('connections.json',)


def removable_drives():
    """Plugged-in flash drives (Windows), as folders."""
    if sys.platform != 'win32':
        return []
    import ctypes

    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    out = []
    for i, letter in enumerate(string.ascii_uppercase):
        if mask & (1 << i) and letter not in 'AB':
            root = letter + ':\\'
            if kernel.GetDriveTypeW(root) == 2:  # DRIVE_REMOVABLE
                out.append(Path(root))
    return out


def documents_folder():
    from PySide6.QtCore import QStandardPaths

    return Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or Path.home())


def when_text(ts, now=None):
    now = time.time() if now is None else now
    t, n = time.localtime(ts), time.localtime(now)
    clock = time.strftime('%H:%M', t)
    if t.tm_yday == n.tm_yday and t.tm_year == n.tm_year:
        return 'сьогодні ' + clock
    if now - ts < 2 * DAY and time.localtime(now - DAY).tm_yday == t.tm_yday:
        return 'вчора ' + clock
    return time.strftime('%d.%m.%Y ', t) + clock


def devices_text(n):
    m10, m100 = n % 10, n % 100
    word = (
        'пристрій'
        if m10 == 1 and m100 != 11
        else ('пристрої' if 2 <= m10 <= 4 and not 12 <= m100 <= 14 else 'пристроїв')
    )
    return '%d %s' % (n, word)


def what_text(devices, servers, settings=True):
    """«3 пристрої, група «Схід» і налаштування» — what a copy holds, in one line."""
    parts = []
    if devices is not None:
        parts.append(devices_text(devices))
    if servers:
        parts.append(('група ' if len(servers) == 1 else 'групи ') + ', '.join('«%s»' % s for s in servers))
    if settings:
        parts.append('налаштування')
    if len(parts) > 1:
        return ', '.join(parts[:-1]) + ' і ' + parts[-1]
    return parts[0] if parts else 'нічого'


def _safe(name):
    keep = ''.join(c if c.isalnum() or c in '-_' else '-' for c in (name or '').strip())
    return keep.strip('-')[:30]


class DataTransfer(QObject):
    changed = Signal()

    def __init__(
        self,
        backup,
        account,
        devices,
        presets,
        server_dir,
        personal_dir,
        drives=removable_drives,
        documents=documents_folder,
        clock=time.time,
        restart_delay_ms=1500,
    ):
        super().__init__()
        self._backup = backup
        self._account = account
        self._devices = devices
        self._presets = presets
        self._server_dir = Path(server_dir)
        self._personal_dir = Path(personal_dir)
        self._auto_dir = self._server_dir / 'automatic-backups' / 'full'
        self._drives = drives
        self._documents = documents
        self._clock = clock
        self._restart_delay = restart_delay_ms
        self._message, self._ok, self._saved = '', False, ''
        self._plan = {}
        self._path, self._source = '', ''
        self._locked_email = ''
        self._locked = False
        self._needs_password = False
        # Every camera's own password (camera_passwords.CameraPasswords), set by main.
        self.camera_passwords = None

    # --- what QML sees -----------------------------------------------------------------------
    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(bool, notify=changed)
    def ok(self):
        return self._ok

    @Property(str, notify=changed)
    def savedFolder(self):
        return str(Path(self._saved).parent) if self._saved else ''

    @Property('QVariantMap', notify=changed)
    def plan(self):
        return dict(self._plan)

    @Property(bool, notify=changed)
    def locked(self):
        """An older copy made with its own password: the whole copy needs it."""
        return self._locked

    @Property(bool, notify=changed)
    def needsPassword(self):
        """Saving needs the account's password once on this PC (to lock the 🔒 part)."""
        return self._needs_password

    @Property('QVariantList', notify=changed)
    def summary(self):
        """The open part: settings."""
        try:
            presets = len((self._presets.load() or {}).get('presets') or []) if self._presets is not None else 0
        except Exception:
            presets = 0
        out = ['Пресети дрона: %d' % presets, 'OSD і попередження']
        for folder, names in ((self._server_dir, SERVER_FILES), (self._personal_dir, PERSONAL_FILES)):
            out += [FILE_LABELS[n] for n in names if n not in LOCKED_FILES and (folder / n).is_file()]
        return out

    @Property('QVariantList', notify=changed)
    def lockedSummary(self):
        """The 🔒 part: the account, its servers and the devices."""
        items = getattr(self._devices, 'items', None) or []
        out = ['🔒 Пристрої: %d' % sum(1 for x in items if not x.get('archived'))]
        names = [x['name'] for x in self._servers_for_copy()]
        if names:
            out.append('🔒 Сервери: ' + ', '.join(names))
        passwords = self.camera_passwords.count if self.camera_passwords is not None else 0
        if passwords:
            out.append('🔒 Паролі камер: %d' % passwords)
        return out

    # --- camera passwords: a copy outside this PC --------------------------------------------
    def _state_path(self):
        return self._server_dir / 'copy-state.json'

    def _locked_saved_at(self):
        try:
            return int(read_json_dict(self._state_path()).get('lockedSavedAt') or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            return 0

    def _note_locked_copy(self):
        try:
            write_json_atomic(self._state_path(), {'lockedSavedAt': int(self._clock())})
        except OSError:
            pass

    @Property(bool, notify=changed)
    def passwordsUnsaved(self):
        """A camera has a password no encrypted copy holds yet: the home screen reminds to save one."""
        cp = self.camera_passwords
        if cp is None:
            return False
        return cp.newest_change() > self._locked_saved_at()

    def passwords_changed(self):
        """A camera got a new password: an encrypted copy is made by itself where «Зберегти у файл» puts it (a
        flash drive when one is plugged in, otherwise Documents), one file kept up to date. Without the account's
        key on this PC the home screen asks for a copy instead."""
        self._write_locked_copy()
        self.changed.emit()

    def _write_locked_copy(self) -> str:
        """'' when the encrypted copy (with the 🔒 part: cameras' passwords) was written, else why not."""
        key = self._account.backup_key()
        if not key:
            return 'Спершу введіть пароль акаунта на цьому ПК — ним шифрується копія.'
        name = 'FPV-Uhyliant-%s-автокопія%s' % (_safe(self._account.stationName) or 'станція', SUFFIX)
        path = self._target_folder() / name
        if not self._backup.write_file(str(path), self._meta(), key, self._servers_for_copy()):
            return 'Не вдалося записати копію в %s.' % path.parent
        self._note_locked_copy()
        return ''

    @Slot(result=str)
    def saveLockedCopy(self):
        """«Акаунт» → «Зробити копію»: the same encrypted copy, now; '' or the reason in plain words."""
        error = self._write_locked_copy()
        self.changed.emit()
        return error

    @Property('QVariantMap', notify=changed)
    def lockedCopy(self):
        """«Акаунт»: {at, when: «сьогодні 14:05» or '', needed: a password no copy holds yet}."""
        at = self._locked_saved_at()
        cp = self.camera_passwords
        never = at == 0 and cp is not None and cp.count > 0
        return {'at': at, 'when': when_text(at, self._clock()) if at else '', 'needed': self.passwordsUnsaved or never}

    @Property(str, notify=changed)
    def overview(self):
        """What «Зберегти» saves, in one line."""
        items = getattr(self._devices, 'items', None) or []
        return what_text(sum(1 for x in items if not x.get('archived')), [x['name'] for x in self._servers_for_copy()])

    @Property('QVariantMap', notify=changed)
    def lastAuto(self):
        copies = self._copies()
        if not copies:
            return {}
        stamp, _kind, path = copies[0]
        return {'when': when_text(stamp, self._clock()), 'path': str(path)}

    @Property(bool, notify=changed)
    def undoAvailable(self):
        return self._undo_copy() is not None

    @Property(str, notify=changed)
    def suggestedFolderUrl(self):
        folder = self._target_folder()
        return QUrl.fromLocalFile(str(folder if folder.is_dir() else folder.parent)).toString()

    # --- the account's servers that go into the 🔒 part --------------------------------------
    def _servers_for_copy(self):
        """Joined group servers (by their invitation code); an own group server is moved with
        «Передати сервер», not with a copy."""
        out = []
        for s in getattr(self._account, 'servers', None) or []:
            if s.get('mode') != 'member':
                continue
            server = (self._account.entry(s['id']).get('server') or {}) if hasattr(self._account, 'entry') else {}
            if server.get('code'):
                out.append({'code': server['code'], 'name': s.get('name') or server.get('name') or ''})
        return out

    # --- automatic copies --------------------------------------------------------------------
    def _copies(self):
        """(time, kind, path), newest first."""
        out = []
        for path in self._auto_dir.glob('auto-*' + SUFFIX) if self._auto_dir.is_dir() else []:
            parts = path.stem.split('-')
            if len(parts) == 3 and parts[1].isdigit():
                out.append((int(parts[1]), parts[2], path))
        return sorted(out, reverse=True)

    def _undo_copy(self):
        now = self._clock()
        for stamp, kind, path in self._copies():
            if kind == 'restore' and now - stamp < UNDO_DAYS * DAY:
                return path
        return None

    def _meta(self):
        return {
            'account': (self._account.email or '').strip().casefold(),
            'created': int(self._clock()),
            'station': self._account.stationName or '',
        }

    # The daily copy is written in a thread (main.py sets this): it reads every data file and may take 0.5 s, maybe
    # in flight (audit after the bench run 2026-12-10). The copy before an update / a restore stays on the spot.
    background = False

    def make_automatic(self, kind):
        """An automatic copy ('daily', 'update', 'restore'), kept next to the data itself, so its
        🔒 part stays open; the last KEEP stay. True when made."""
        return self._write_automatic(kind, self._meta(), self._servers_for_copy())

    def _write_automatic(self, kind, meta, servers):
        stamp = int(self._clock())
        path = self._auto_dir / ('auto-%d-%s%s' % (stamp, kind, SUFFIX))
        try:
            self._auto_dir.mkdir(parents=True, exist_ok=True)
            made = self._backup.write_file(str(path), meta, None, servers)
        except OSError:
            made = False
        # The copy «Повернути як було» needs is kept for its 7 days anyway.
        undo = self._undo_copy()
        # Newest first; copies dated after now (a clock set back) count as the oldest, so they never push out a new one.
        ordered = sorted(self._copies(), key=lambda c: (c[0] <= stamp + CLOCK_SLACK_S, c[0]), reverse=True)
        extra = [c for c in ordered if c[2] != undo][KEEP - (1 if undo else 0) :]
        for _s, _k, old in extra:
            try:
                old.unlink()
            except OSError:
                pass
        self.changed.emit()
        return bool(made)

    @Slot()
    def dailyCheck(self):
        # A copy «from the future» (the PC's clock was set back) does not count: it used to stop the daily copies
        # until the clock caught up with it (audit 2.1.48, L11).
        now = self._clock()
        copies = [c for c in self._copies() if c[0] <= now + CLOCK_SLACK_S]
        if copies and now - copies[0][0] < DAY:
            return
        if not self.background:
            self.make_automatic('daily')
            return
        meta, servers = self._meta(), self._servers_for_copy()

        def job():
            self._write_automatic('daily', meta, servers)

        if not hasattr(self, '_daily_worker'):
            self._daily_worker = gui_offload.Worker('daily-copy')
        self._daily_worker.submit(job)

    def before_update(self):
        """True when the update may go on: a fresh copy is there or was just made."""
        copies = self._copies()
        if copies and self._clock() - copies[0][0] <= 600:
            return True
        return self.make_automatic('update')

    # --- saving ------------------------------------------------------------------------------
    def _target_folder(self):
        drives = self._drives()
        base = drives[0] if drives else self._documents()
        return Path(base) / 'FPV-Uhyliant'

    def _say(self, ok, message):
        self._ok, self._message = ok, message
        self.changed.emit()

    @Slot()
    def save(self):
        self.cancel()
        key = self._account.backup_key()
        if not key:
            # Once on this PC: the account's password locks the 🔒 part.
            self._needs_password = True
            self._say(False, '')
            return
        folder = self._target_folder()
        name = 'FPV-Uhyliant-%s-%s%s' % (
            _safe(self._account.stationName) or 'станція',
            time.strftime('%Y-%m-%d-%H%M', time.localtime(self._clock())),
            SUFFIX,
        )
        path = folder / name
        if not self._backup.write_file(str(path), self._meta(), key, self._servers_for_copy()):
            self._say(False, 'Не вдалося зберегти у «%s». Перевірте флешку чи місце на диску.' % folder)
            return
        # The file is read back (both parts) before the pilot is told it is there.
        check = self._backup.inspect_file(str(path), key)
        self._backup.cancelRestore()
        if check.get('lock') != 'open':
            self._say(False, 'Файл записано, але він не читається. Спробуйте ще раз або іншу флешку.')
            return
        self._saved = str(path)
        self._note_locked_copy()
        self._say(True, '✓ Збережено: %s' % path)

    @Slot(str)
    def saveWithPassword(self, password):
        if not self._account.rememberPassword(password):
            self._say(False, 'Пароль акаунта неправильний.')
            return
        self._needs_password = False
        self.save()

    @Slot()
    def openFolder(self):
        from PySide6.QtGui import QDesktopServices

        if self._saved:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self._saved).parent)))

    # --- restoring ---------------------------------------------------------------------------
    def _title(self, path):
        meta = read_meta(path)
        created = meta.get('created')
        title = 'Копія'
        if isinstance(created, int):
            title += ' від ' + when_text(created, self._clock())
        if meta.get('station'):
            title += ' · станція «%s»' % meta['station']
        return title

    def _settings_items(self, plan):
        items = []
        if plan.get('presetCount'):
            items.append('Пресети дрона: %d' % plan['presetCount'])
        if plan.get('includesSettings'):
            items.append('OSD і попередження')
        items += [FILE_LABELS[n] for n in plan.get('files') or [] if n in FILE_LABELS and n not in LOCKED_FILES]
        return items

    def _inspect(self, path, key, source):
        """A two-part copy: shown even when its 🔒 part stays closed."""
        plan = self._backup.inspect_file(str(path), key or '')
        if not plan.get('execution'):
            return False
        email = read_meta(path).get('account', '')
        locked_items = []
        if plan['lock'] == 'open':
            locked_items = ['🔒 Пристрої: %d' % plan.get('deviceCount', 0)]
            if plan.get('servers'):
                locked_items.append('🔒 Сервери: ' + ', '.join(plan['servers']))
        self._plan = {
            'title': self._title(path),
            'text': what_text(plan.get('deviceCount', 0), plan.get('servers'))
            if plan['lock'] == 'open'
            else 'налаштування',
            'items': self._settings_items(plan),
            'lockedItems': locked_items,
            'lock': plan['lock'],
            'email': email,
            'source': source,
        }
        self._locked_email, self._locked, self._message = '', False, ''
        self.changed.emit()
        return True

    def _inspect_old(self, path, key):
        """An older copy (one encrypted part, versions 3-5)."""
        plan = self._backup.inspectEncryptedImport(str(path), key) if key else {}
        if not plan.get('execution'):
            return False
        items = ['Пристрої: %d' % plan.get('deviceCount', 0)] + self._settings_items(plan)
        items += [FILE_LABELS[n] for n in plan.get('files') or [] if n in LOCKED_FILES]
        self._plan = {
            'title': self._title(path),
            'text': what_text(plan.get('deviceCount', 0), []),
            'items': items,
            'lockedItems': [],
            'lock': 'none',
            'source': 'file',
        }
        self._locked_email, self._locked, self._message = '', False, ''
        self.changed.emit()
        return True

    @Slot(str)
    def chooseFile(self, path):
        self.cancel()
        if path.startswith('file:'):
            path = QUrl(path).toLocalFile()
        self._path, self._source = path, 'file'
        if self._inspect(path, self._account.backup_key(), 'file'):
            return
        if self._inspect_old(path, self._account.backup_key()):
            return
        try:
            wrapper = json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError, UnicodeError):
            wrapper = None
        if not isinstance(wrapper, dict) or wrapper.get('schema') != 'fpv-uhyliant-station-backup':
            self._say(False, 'Не вдалося відкрити файл. Це не копія FPV Uhyliant або вона пошкоджена.')
            return
        # An older copy: of another account (its e-mail is shown) or made with its own password.
        self._locked, self._locked_email = True, read_meta(path).get('account', '')
        self._say(False, '')

    @Slot(str)
    def unlock(self, password):
        """The account's password for the 🔒 part (or for an older copy as a whole)."""
        if not password or not self._path:
            return
        if self._plan.get('lock') == 'closed':
            key = account_module.backup_key(password, self._plan.get('email', ''))
            if not (self._inspect(self._path, key, self._source) and self._plan.get('lock') == 'open'):
                self._inspect(self._path, '', self._source)
                self._say(False, 'Пароль не підходить до цієї копії.')
            return
        if not self._locked:
            return
        keys = [account_module.backup_key(password, self._locked_email)] if self._locked_email else [password]
        if not any(self._inspect_old(self._path, key) for key in keys):
            self._say(False, 'Пароль не підходить до цієї копії.')

    @Slot()
    def chooseLastAuto(self):
        self.cancel()
        copies = self._copies()
        if copies:
            self._path, self._source = str(copies[0][2]), 'auto'
        if not copies or not self._inspect(copies[0][2], '', 'auto'):
            self._say(False, 'Автоматичну копію не вдалося відкрити.')

    @Slot()
    def chooseUndo(self):
        self.cancel()
        path = self._undo_copy()
        if path is not None:
            self._path, self._source = str(path), 'undo'
        if path is None or not self._inspect(path, '', 'undo'):
            self._say(False, 'Немає стану, до якого можна повернутися.')

    def _add_servers(self, servers, email):
        """Joined servers of the 🔒 part come back to the same account (by their invitation code);
        the station joins each one when the pilot opens it."""
        if not servers or email != (self._account.email or '').strip().casefold():
            return 0
        have = {(self._account.entry(s['id']).get('server') or {}).get('code') for s in self._account.servers}
        added = 0
        for server in servers:
            if server['code'] not in have and self._account.createServer('member', server['code']) == '':
                added += 1
        return added

    @Slot()
    def restore(self):
        if not self._plan:
            return
        if self._account.inFlight:
            self._say(False, 'Під час польоту недоступно.')
            return
        # What is here now is kept first, so it can be put back; without it nothing is restored.
        if not self.make_automatic('restore'):
            self._say(False, NO_COPY)
            return
        email = self._plan.get('email', '')
        self._plan = {}
        servers = self._backup.pending_servers()
        if not self._backup.restoreInspected(True):
            self._say(False, self._backup.result.get('reason') or 'Не вдалося відновити.')
            return
        self._add_servers(servers, email)
        self._say(True, '✓ Відновлено. Станція перезапускається…')
        QTimer.singleShot(self._restart_delay, self._account.restartRequested.emit)

    @Slot()
    def cancel(self):
        if self._plan:
            self._backup.cancelRestore()
        self._plan, self._locked_email, self._locked, self._message = {}, '', False, ''
        self._needs_password = False
        self.changed.emit()
