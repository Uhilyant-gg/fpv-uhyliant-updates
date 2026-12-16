"""Makes «Станція (розробка)» in this clone: its .venv with every runtime package, an icon of its own and the
desktop shortcut. Run once with Python 3.11 from a clone that is used for nothing else:

    python tools/dev_station/setup.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch  # noqa: E402

SHORTCUT = 'Станція (розробка).lnk'
ICON = launch.ROOT / '.venv' / 'station-dev.ico'

# The station's own logo with an orange «DEV» strip, so the two shortcuts are never confused.
DRAW = """
import sys
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
app = QGuiApplication(sys.argv)
image = QImage(sys.argv[1]).scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)
image = image.convertToFormat(QImage.Format_ARGB32)
p = QPainter(image)
strip = QRect(0, 150, 256, 106)
p.fillRect(strip, QColor('#ff8c00'))
font = QFont('Segoe UI')
font.setPixelSize(86)
font.setBold(True)
p.setFont(font)
p.setPen(QColor('#000000'))
p.drawText(strip, Qt.AlignCenter, 'DEV')
p.end()
sys.exit(0 if image.save(sys.argv[2], 'ICO') else 1)
"""

MAKE_LNK = (
    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut("
    "(Join-Path ([Environment]::GetFolderPath('Desktop')) $env:FPV_LNK)); "
    "$s.TargetPath=$env:FPV_TARGET; $s.Arguments=$env:FPV_ARGS; $s.WorkingDirectory=$env:FPV_DIR; "
    "$s.IconLocation=$env:FPV_ICON + ',0'; $s.Description='FPV Uhyliant (dev)'; $s.Save()"
)


def shortcut_env(root=launch.ROOT, icon=ICON):
    return dict(
        os.environ,
        FPV_LNK=SHORTCUT,
        FPV_TARGET=str(root / '.venv' / 'Scripts' / 'pythonw.exe'),
        FPV_ARGS=f'"{root / "tools" / "dev_station" / "launch.py"}"',
        FPV_DIR=str(root),
        FPV_ICON=str(icon),
    )


def main():
    if not launch.PYTHON.is_file():
        subprocess.run([sys.executable, '-m', 'venv', str(launch.ROOT / '.venv')], check=True)
    if not launch.install_requirements():
        raise SystemExit(f'packages not installed, see {launch.LOG}')
    logo = str(launch.ROOT / 'src' / 'app' / 'fpv-uhyliant.png')
    subprocess.run([str(launch.PYTHON), '-c', DRAW, logo, str(ICON)], check=True)
    subprocess.run(
        ['powershell', '-NoProfile', '-NonInteractive', '-Command', MAKE_LNK], env=shortcut_env(), check=True
    )
    print('done: ' + SHORTCUT)


if __name__ == '__main__':
    main()
