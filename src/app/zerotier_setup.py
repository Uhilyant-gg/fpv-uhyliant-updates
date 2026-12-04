"""Installing and setting up ZeroTier on this PC when a group server needs it (owner decision,
2026-12-01: the station does it by itself).

The official installer is downloaded over HTTPS from ZeroTier's own site and its Windows signature
is checked to be ZeroTier's. Then one elevated step (Windows asks the pilot once, "Так") installs it
without the installer's windows, starts the ZeroTier service, makes it start with Windows and gives
the station access to it (a copy of the service's key in the pilot's own profile). When ZeroTier is
there but stopped or closed to the station, the same step without the installer fixes it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

SERVICE = 'ZeroTierOneService'

# Runs elevated. The installer and the pilot's key path come through arguments, not the script text.
ELEVATED_SCRIPT = r"""
param([string]$Msi, [string]$Token, [string]$Replace)
$ErrorActionPreference = 'Stop'
if ($Msi -and $Replace -eq '1') {
  # A newer ZeroTier without the network controller: removed first (its identity and networks stay in ProgramData).
  $keys = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*'
  $old = Get-ItemProperty $keys -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -like 'ZeroTier One*' -and $_.PSChildName -like '{*}' }
  foreach ($k in $old) {
    $u = Start-Process msiexec -ArgumentList @('/x', $k.PSChildName, '/qn', '/norestart') -Wait -PassThru
    if ($u.ExitCode -ne 0 -and $u.ExitCode -ne 3010) { exit 13 }
  }
}
if ($Msi) {
  $p = Start-Process msiexec -ArgumentList @('/i', "`"$Msi`"", '/qn', '/norestart') -Wait -PassThru
  if ($p.ExitCode -ne 0 -and $p.ExitCode -ne 3010) { exit 10 }
}
$svc = Get-Service -Name 'ZeroTierOneService' -ErrorAction SilentlyContinue
if (-not $svc) { exit 11 }
Set-Service -Name 'ZeroTierOneService' -StartupType Automatic
if ($svc.Status -ne 'Running') { Start-Service -Name 'ZeroTierOneService' }
$src = Join-Path $env:ProgramData 'ZeroTier\One\authtoken.secret'
for ($i = 0; $i -lt 60 -and -not (Test-Path -LiteralPath $src); $i++) { Start-Sleep -Milliseconds 500 }
if (-not (Test-Path -LiteralPath $src)) { exit 12 }
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Token) | Out-Null
Copy-Item -LiteralPath $src -Destination $Token -Force
exit 0
"""


def token_target(env=None):
    """Where the station reads the service's key from in the pilot's own profile."""
    env = os.environ if env is None else env
    return str(Path(env.get('LOCALAPPDATA') or Path.home()) / 'ZeroTier' / 'authtoken.secret')


def run_elevated(msi, token, run=subprocess.run, replace=False):
    """Asks Windows once for administrator rights and runs ELEVATED_SCRIPT; returns its exit code
    (or -1 when the pilot said no or it could not start)."""
    script_path = Path(tempfile.gettempdir()) / 'FPV-Uhyliant-ZeroTier-setup.ps1'
    script_path.write_text(ELEVATED_SCRIPT, encoding='utf-8-sig')
    args = [
        '-NoProfile',
        '-ExecutionPolicy',
        'Bypass',
        '-File',
        str(script_path),
        '-Msi',
        str(msi or ''),
        '-Token',
        token,
        '-Replace',
        '1' if replace else '0',
    ]
    outer = (
        '$a = $env:FPV_ZT_ARGS | ConvertFrom-Json; '
        "try { $p = Start-Process powershell -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList $a; "
        'exit $p.ExitCode } catch { exit -1 }'
    )
    quoted = ['"' + a.replace('"', '') + '"' if (' ' in a or not a) else a for a in args]
    try:
        result = run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', outer],
            capture_output=True,
            text=True,
            timeout=600,
            env=dict(os.environ, FPV_ZT_ARGS=json.dumps(quoted)),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.SubprocessError):
        return -1
    finally:
        try:
            script_path.unlink()
        except OSError:
            pass
    code = result.returncode
    return code if code < 2**31 else code - 2**32


def service_registered(run=subprocess.run):
    """True when Windows knows the ZeroTier service (left-over files of a removed ZeroTier do not count)."""
    try:
        result = run(
            ['sc', 'query', SERVICE],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


# Pinned to 1.14.2 (owner, 2.0.45 tests): ZeroTier 1.16 and newer have no network controller, so a group server
# cannot create its networks with them; 1.14.2 joins networks just the same.
ZT_VERSION = '1.14.2'
INSTALLER_URL = f'https://download.zerotier.com/RELEASES/{ZT_VERSION}/dist/ZeroTier%20One.msi'
SITE_URL = 'https://www.zerotier.com/download/'
# The organisation in ZeroTier's code signing certificate; Windows gives it in capitals («ZEROTIER, INC.»,
# owner's 2.0.46 test: the real installer was refused as unsigned), so it is compared without case.
SIGNER = 'ZEROTIER, INC.'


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
    return result.returncode == 0 and subject != 'INVALID' and signer_organisation(subject) == SIGNER


def signer_organisation(subject):
    """The O= part of a certificate subject as Windows writes it, in capitals ('' when there is none)."""
    match = re.search(r'(?:^|,)\s*O=("([^"]*)"|[^,]*)', subject or '')
    if not match:
        return ''
    value = match.group(2) if match.group(2) is not None else match.group(1)
    return ' '.join(value.split()).upper()


RESULTS = {
    0: ('done', 'ZeroTier налаштовано. Чекаю, поки він вийде в мережу…'),
    -1: ('failed', 'Windows не дала дозволу. Натисніть «Налаштувати ZeroTier» і погодьтеся («Так»).'),
    10: ('failed', 'Встановлення ZeroTier не завершилося. Спробуйте ще раз.'),
    11: ('failed', 'Служби ZeroTier немає після встановлення. Спробуйте ще раз або відкрийте сайт ZeroTier.'),
    12: ('failed', 'ZeroTier запущено, але він не відповідає. Перезапустіть комп’ютер.'),
    13: ('failed', 'Не вдалося прибрати новіший ZeroTier. Видаліть його в «Програми» Windows і натисніть ще раз.'),
    None: ('failed', 'Не вдалося налаштувати ZeroTier. Спробуйте ще раз.'),
}


class ZeroTierSetup(QObject):
    changed = Signal()
    _done = Signal(str, str)

    def __init__(
        self, download=None, verify=signed_by_zerotier, elevate=None, platform=None, run_async=True, token=None
    ):
        super().__init__()
        self._download = download or self._http_download
        self._verify = verify
        self._elevate = elevate or run_elevated
        self._token = token or token_target()
        self._platform = platform or sys.platform
        self._run_async = run_async
        self._state = ''
        self._message = ''
        self._done.connect(self._finish)

    @staticmethod
    def _http_download(url, target):
        # ZeroTier's download server refuses Python's default User-Agent (403): the station says who it is.
        from version import VERSION

        request = urllib.request.Request(url, headers={'User-Agent': 'FPV-Uhyliant/' + VERSION})
        with urllib.request.urlopen(request, timeout=120) as response, open(target, 'wb') as out:
            while True:
                chunk = response.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)

    @Property(str, notify=changed)
    def state(self):
        return self._state

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(bool, constant=True)
    def canInstall(self):
        return self._platform == 'win32'

    @Slot(str)
    def fix(self, service):
        """Make ZeroTier work: install it when missing, then start it and open it to the station.
        service: the state the station sees ('missing', 'stopped', 'no-access')."""
        if self._state in ('downloading', 'installing'):
            return
        if self._platform != 'win32':
            self._finish('failed', 'Автоматичне налаштування працює лише на Windows. Відкрийте сайт ZeroTier.')
            return
        # 'no-controller': ZeroTier 1.16+ is there but cannot be a group server: replaced by 1.14.2.
        replace = service == 'no-controller'
        install = service == 'missing' or replace
        self._state = 'downloading' if install else 'installing'
        self._message = (
            f'ZeroTier 1.16 і новіші не вміють створювати мережу групи. Завантажую ZeroTier {ZT_VERSION}…'
            if replace
            else 'Завантажую ZeroTier з офіційного сайту…'
            if install
            else 'Запускаю ZeroTier. Windows попросить дозвіл — натисніть «Так».'
        )
        self.changed.emit()

        def work():
            target = None
            if install:
                target = Path(tempfile.gettempdir()) / 'FPV-Uhyliant-ZeroTier-One.msi'
                try:
                    self._download(INSTALLER_URL, target)
                except OSError:
                    self._done.emit('failed', 'Не вдалося завантажити ZeroTier. Перевірте інтернет і спробуйте ще раз.')
                    return
                if not self._verify(target):
                    try:
                        target.unlink()
                    except OSError:
                        pass
                    self._done.emit(
                        'failed', 'Файл не підписаний ZeroTier — його не запущено. Відкрийте сайт ZeroTier.'
                    )
                    return
                self._done.emit(
                    'installing', 'Встановлюю ZeroTier. Windows попросить дозвіл — натисніть «Так», далі все само.'
                )
            code = (
                self._elevate(target, self._token, replace=replace) if replace else self._elevate(target, self._token)
            )
            if target is not None:
                try:
                    target.unlink()
                except OSError:
                    pass
            self._done.emit(*RESULTS.get(code, RESULTS[None]))

        if self._run_async:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    @Slot()
    def install(self):
        self.fix('missing')

    def _finish(self, state, message):
        self._state, self._message = state, message
        self.changed.emit()

    @Slot()
    def openSite(self):
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl(SITE_URL))
