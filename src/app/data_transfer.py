"""«Перенесення даних»: the station's data in one file and back, with no separate password.

A copy is encrypted with the account's backup key (made from its e-mail and password with its own
salt, the same on every PC, never sent to any server), so the pilot remembers nothing new. Saving picks the place by itself (a flash drive when one is
plugged in, otherwise Documents) and checks the file it wrote. Restoring shows what the file holds,
keeps the current state first (so it can be put back for 7 days) and restarts the station.
Automatic copies are made by themselves: once a day, before an update and before a restore; the
last 7 are kept.
"""

from __future__ import annotations

import json
import os
import string
import sys
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

import account as account_module
from station_backup import PERSONAL_FILES, SERVER_FILES, read_meta

KEEP = 7
DAY = 24 * 3600
UNDO_DAYS = 7
SUFFIX = '.fub'
FILE_LABELS = {
    'video-presets.json': 'Відеопресети камер',
    'connections.json': 'Зв’язок пристроїв',
    'camera-audio.json': 'Звук камер',
    'fc-link.json': 'Порт польотного контролера',
    'osd-presets.json': 'Пресети OSD',
    'extra-windows.json': 'Розташування вікон',
    'controller-profiles.json': 'Пульт',
    'controller-actions.json': 'Кнопки пульта',
    'map-marks.json': 'Мітки на карті',
}
NO_KEY_HINT = 'Перевірте місце на диску; якщо пише про ключ — введіть пароль акаунта ще раз (👤 → ⚙).'
NO_KEY = 'Немає ключа акаунта. Відкрийте 👤 → ⚙ біля акаунта і введіть пароль ще раз.'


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
        self._path = ''
        self._locked_email = ''
        self._locked = False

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
        """The copy needs a password: of another account, made before a password change, or an
        older copy made with its own password."""
        return self._locked

    @Property(str, notify=changed)
    def lockedEmail(self):
        """The copy is of another account: its password is asked (its e-mail is shown)."""
        return self._locked_email

    @Property('QVariantList', notify=changed)
    def summary(self):
        items = getattr(self._devices, 'items', None) or []
        cameras = sum(1 for x in items if not x.get('archived'))
        try:
            presets = len((self._presets.load() or {}).get('presets') or []) if self._presets is not None else 0
        except Exception:
            presets = 0
        out = ['Пристрої: %d' % cameras, 'Пресети дрона: %d' % presets, 'OSD і попередження']
        for folder, names in ((self._server_dir, SERVER_FILES), (self._personal_dir, PERSONAL_FILES)):
            out += [FILE_LABELS[n] for n in names if (folder / n).is_file()]
        return out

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
    def suggestedFolder(self):
        return str(self._target_folder())

    @Property(str, notify=changed)
    def suggestedFolderUrl(self):
        folder = self._target_folder()
        return QUrl.fromLocalFile(str(folder if folder.is_dir() else folder.parent)).toString()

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

    def make_automatic(self, kind):
        """An automatic copy ('daily', 'update', 'restore'); the last KEEP stay. True when made."""
        key = self._account.backup_key()
        if not key:
            return False
        stamp = int(self._clock())
        path = self._auto_dir / ('auto-%d-%s%s' % (stamp, kind, SUFFIX))
        try:
            self._auto_dir.mkdir(parents=True, exist_ok=True)
            made = self._backup.exportEncrypted(str(path), key, self._meta())
        except OSError:
            made = False
        # The last KEEP stay; the copy «Повернути як було» needs is kept for its 7 days anyway.
        undo = self._undo_copy()
        extra = [c for c in self._copies() if c[2] != undo][KEEP - (1 if undo else 0) :]
        for _s, _k, old in extra:
            try:
                old.unlink()
            except OSError:
                pass
        self.changed.emit()
        return bool(made)

    @Slot()
    def dailyCheck(self):
        copies = self._copies()
        if not copies or self._clock() - copies[0][0] >= DAY:
            self.make_automatic('daily')

    def before_update(self):
        """True when the update may go on: a fresh copy is there or was just made. Without the
        account's key (not typed on this PC yet) no copy can be made and the update is not held."""
        if not self._account.backup_key():
            return True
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
            self._say(False, NO_KEY)
            return
        folder = self._target_folder()
        name = 'FPV-Uhyliant-%s-%s%s' % (
            _safe(self._account.stationName) or 'станція',
            time.strftime('%Y-%m-%d-%H%M', time.localtime(self._clock())),
            SUFFIX,
        )
        path = folder / name
        if not self._backup.exportEncrypted(str(path), key, self._meta()):
            self._say(False, 'Не вдалося зберегти у «%s». Перевірте флешку чи місце на диску.' % folder)
            return
        # The file is read back before the pilot is told it is there.
        check = self._backup.inspectEncryptedImport(str(path), key)
        self._backup.cancelRestore()
        if not check.get('execution'):
            self._say(False, 'Файл записано, але він не читається. Спробуйте ще раз або іншу флешку.')
            return
        self._saved = str(path)
        self._say(True, '✓ Збережено: %s' % path)

    @Slot()
    def openFolder(self):
        from PySide6.QtGui import QDesktopServices

        if self._saved:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self._saved).parent)))

    # --- restoring ---------------------------------------------------------------------------
    def _inspect(self, path, key, source):
        plan = self._backup.inspectEncryptedImport(str(path), key) if key else {}
        if not plan.get('execution'):
            return False
        meta = read_meta(path)
        created = meta.get('created')
        items = ['Пристрої: %d' % plan.get('deviceCount', 0)]
        if plan.get('presetCount'):
            items.append('Пресети дрона: %d' % plan['presetCount'])
        if plan.get('includesSettings'):
            items.append('OSD і попередження')
        items += [FILE_LABELS[n] for n in plan.get('files') or [] if n in FILE_LABELS]
        title = 'Копія'
        if isinstance(created, int):
            title += ' від ' + when_text(created, self._clock())
        if meta.get('station'):
            title += ' · станція «%s»' % meta['station']
        self._plan = {'title': title, 'items': items, 'source': source}
        self._locked_email, self._locked = '', False
        self._message = ''
        self.changed.emit()
        return True

    @Slot(str)
    def chooseFile(self, path):
        """A file the pilot picked: opened with this account's key, or its own account's password."""
        self.cancel()
        if path.startswith('file:'):
            path = QUrl(path).toLocalFile()
        self._path = path
        if self._inspect(path, self._account.backup_key(), 'file'):
            return
        try:
            wrapper = json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError, UnicodeError):
            wrapper = None
        if not isinstance(wrapper, dict) or wrapper.get('schema') != 'fpv-uhyliant-station-backup':
            self._say(False, 'Не вдалося відкрити файл. Це не копія FPV Uhyliant або вона пошкоджена.')
            return
        # Another account's copy, one made before a password change, or an older copy made with
        # its own password: the password is asked.
        self._locked, self._locked_email = True, read_meta(path).get('account', '')
        self._say(False, '')

    @Slot(str)
    def unlock(self, password):
        if not self._locked or not password:
            return
        keys = [account_module.backup_key(password, self._locked_email)] if self._locked_email else [password]
        if not any(self._inspect(self._path, key, 'file') for key in keys):
            self._say(False, 'Пароль не підходить до цієї копії.')

    @Slot()
    def chooseLastAuto(self):
        self.cancel()
        copies = self._copies()
        if not copies or not self._inspect(copies[0][2], self._account.backup_key(), 'auto'):
            self._say(False, 'Автоматичну копію не вдалося відкрити.')

    @Slot()
    def chooseUndo(self):
        self.cancel()
        path = self._undo_copy()
        if path is None or not self._inspect(path, self._account.backup_key(), 'undo'):
            self._say(False, 'Немає стану, до якого можна повернутися.')

    @Slot()
    def restore(self):
        if not self._plan:
            return
        if self._account.inFlight:
            self._say(False, 'Під час польоту недоступно.')
            return
        # What is here now is kept first, so it can be put back; without it nothing is restored.
        if not self.make_automatic('restore'):
            self._say(
                False, 'Не вдалося зберегти теперішній стан перед відновленням. Нічого не змінено. ' + NO_KEY_HINT
            )
            return
        self._plan = {}
        if not self._backup.restoreInspected(True):
            self._say(False, self._backup.result.get('reason') or 'Не вдалося відновити.')
            return
        self._say(True, '✓ Відновлено. Станція перезапускається…')
        QTimer.singleShot(self._restart_delay, self._account.restartRequested.emit)

    @Slot()
    def cancel(self):
        if self._plan:
            self._backup.cancelRestore()
        self._plan, self._locked_email, self._locked, self._message = {}, '', False, ''
        self.changed.emit()


def remove_stale_temp(folder):
    """Left-over temporary files of an interrupted save."""
    for path in Path(folder).glob('*' + SUFFIX + '.tmp'):
        try:
            os.remove(path)
        except OSError:
            pass
