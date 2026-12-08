"""The controller's OSD look (owner, 2026-12-08): the checks of osd_fonts_checks.py in a process of their own (they
need a QGuiApplication with the fonts registered; other tests make a QCoreApplication in this one)."""

import os
import subprocess
import sys
from pathlib import Path


def test_every_font_colour_and_outline_draws_every_osd_sign():
    here = Path(__file__).resolve().parent
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "osd_fonts_checks.py"],
        cwd=here,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
    assert " passed" in result.stdout and "failed" not in result.stdout, result.stdout[-2000:]
