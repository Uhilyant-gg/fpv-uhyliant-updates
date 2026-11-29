"""Installing ZeroTier on this PC when a group server needs it.

The official installer is downloaded over HTTPS from ZeroTier's own site, its Windows signature
is checked to be ZeroTier's, and only then it is started; Windows asks the pilot for permission
(administrator rights). The station never installs anything silently.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

INSTALLER_URL = 'https://download.zerotier.com/dist/ZeroTier%20One.msi'
SITE_URL = 'https://www.zerotier.com/download/'
SIGNER = 'ZeroTier'


def signed_by_zerotier(path, run=subprocess.run):
    """True when Windows says the file carries a valid signature of ZeroTier."""
    script = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:FPV_ZT_MSI; "
        "if ($s.Status -eq 'Valid') { $s.SignerCertificate.Subject } else { 'INVALID' }"
    )
    try:
        result = run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
            capture_output=True,
            text=True,
            timeout=60,
            env=dict(os.environ, FPV_ZT_MSI=str(path)),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    subject = (result.stdout or '').strip()
    return result.returncode == 0 and subject != 'INVALID' and f'O={SIGNER}' in subject.replace('"', '')


class ZeroTierSetup(QObject):
    changed = Signal()
    _done = Signal(str, str)

    def __init__(self, download=None, verify=signed_by_zerotier, launch=None, platform=None, run_async=True):
        super().__init__()
        self._download = download or self._http_download
        self._verify = verify
        self._launch = launch or self._msiexec
        self._platform = platform or sys.platform
        self._run_async = run_async
        self._state = ''
        self._message = ''
        self._done.connect(self._finish)

    @staticmethod
    def _http_download(url, target):
        with urllib.request.urlopen(url, timeout=60) as response, open(target, 'wb') as out:
            while True:
                chunk = response.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)

    @staticmethod
    def _msiexec(path):
        subprocess.Popen(['msiexec', '/i', str(path)])

    @Property(str, notify=changed)
    def state(self):
        return self._state

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(bool, constant=True)
    def canInstall(self):
        return self._platform == 'win32'

    @Slot()
    def install(self):
        if self._state in ('downloading', 'installing'):
            return
        if self._platform != 'win32':
            self._finish('failed', 'Автоматичне встановлення працює лише на Windows. Відкрийте сайт ZeroTier.')
            return
        self._state, self._message = 'downloading', 'Завантажую ZeroTier з офіційного сайту…'
        self.changed.emit()

        def work():
            target = Path(tempfile.gettempdir()) / 'FPV-Uhyliant-ZeroTier-One.msi'
            try:
                self._download(INSTALLER_URL, target)
            except OSError:
                self._done.emit('failed', 'Не вдалося завантажити ZeroTier. Перевірте інтернет або відкрийте сайт.')
                return
            if not self._verify(target):
                try:
                    target.unlink()
                except OSError:
                    pass
                self._done.emit('failed', 'Файл не підписаний ZeroTier — його не запущено. Відкрийте сайт ZeroTier.')
                return
            try:
                self._launch(target)
            except OSError:
                self._done.emit('failed', 'Не вдалося запустити встановлення ZeroTier.')
                return
            self._done.emit(
                'installing', 'Windows попросить дозвіл — натисніть «Так» і завершіть встановлення ZeroTier.'
            )

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def _finish(self, state, message):
        self._state, self._message = state, message
        self.changed.emit()

    @Slot()
    def openSite(self):
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl(SITE_URL))
