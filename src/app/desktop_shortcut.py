"""A desktop shortcut to the station, made once by the program itself (Windows).

The installer offers one; stations installed earlier without it, or with the old icon, get it the
first time this version runs. The shortcut starts the launcher and takes its icon from the
program, so later updates change the icon too. A shortcut the pilot deleted is not made again.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

VERSION = 3
# The icon file the shortcut points at: a new name for each shortcut VERSION, so Windows cannot show the
# icon it keeps in its cache for the old path (the old glasses stayed on the desktop otherwise).
ICON_NAME = 'FPV-Uhyliant-icon-3.ico'
NAME = 'FPV Uhyliant.lnk'

SCRIPT = (
    "$d=[Environment]::GetFolderPath('Desktop'); "
    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d $env:FPV_LNK)); "
    "$s.TargetPath=$env:FPV_TARGET; $s.WorkingDirectory=$env:FPV_DIR; "
    "$s.IconLocation=$env:FPV_ICON + ',0'; $s.Description='FPV Uhyliant'; $s.Save(); "
    # Windows redraws the desktop icons from the new file at once.
    "try { & ie4uinit.exe -show } catch {}"
)


def icon_file(root: Path, program: Path) -> Path:
    """The icon for the shortcut: the program's .ico copied under a fresh name; the program itself
    when the .ico is not there."""
    source = program.parent / '_internal' / 'fpv-uhyliant.ico'
    target = root / ICON_NAME
    try:
        if source.is_file():
            if not target.is_file() or target.read_bytes() != source.read_bytes():
                target.write_bytes(source.read_bytes())
            return target
    except OSError:
        pass
    return program


def ensure(install_root, marker, platform=None, run=subprocess.run):
    """Make the shortcut once per shortcut VERSION; returns True when it was made."""
    platform = platform or sys.platform
    if platform != 'win32' or not install_root:
        return False
    root = Path(install_root)
    launcher = root / 'FPV-Uhyliant-Launcher.exe'
    program = root / 'app' / 'current' / 'FPV-Uhyliant.exe'
    if not launcher.is_file() or not program.is_file():
        return False
    marker = Path(marker)
    try:
        if json.loads(marker.read_text(encoding='utf-8')).get('version', 0) >= VERSION:
            return False
    except (OSError, ValueError, AttributeError):
        pass
    icon = icon_file(root, program)
    env = dict(os.environ, FPV_LNK=NAME, FPV_TARGET=str(launcher), FPV_DIR=str(root), FPV_ICON=str(icon))
    try:
        result = run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', SCRIPT],
            env=env,
            capture_output=True,
            timeout=30,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if result.returncode != 0:
        return False
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({'version': VERSION}), encoding='utf-8')
    except OSError:
        pass
    return True
