"""A test that hangs must say where: the stack used to go down with the process (four silent CI runs, 2026-12-23)."""

import os
import subprocess
import sys
from pathlib import Path


def test_a_hanging_test_leaves_its_stack(tmp_path):
    (tmp_path / 'test_stands.py').write_text(
        'import threading\n\n\ndef test_it_stands():\n    threading.Event().wait(60)\n', encoding='utf-8'
    )
    here = Path(__file__).resolve().parent
    out = subprocess.run(
        [sys.executable, '-m', 'pytest', '-q', '-p', 'conftest', '-p', 'no:cacheprovider', 'test_stands.py'],
        cwd=tmp_path,
        env={**os.environ, 'UH_HANG_LIMIT': '2', 'PYTHONPATH': str(here)},
        capture_output=True,
        text=True,
        timeout=50,
    )
    assert out.returncode != 0
    assert 'Timeout' in out.stderr and 'test_it_stands' in out.stderr, out.stderr[-2000:]
