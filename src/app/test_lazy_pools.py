"""A thread pool must work after Qt is loaded: on Python 3.15 the names in concurrent.futures are lazy, and Qt's import hook
leaves them unresolved."""

import re
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("module", ["route_discovery", "camera_refind", "camera_follow"])
def test_the_pool_is_a_real_class_after_qt(module):
    code = f"import PySide6.QtCore, {module} as m\nwith m.ThreadPoolExecutor(1) as pool: assert pool.submit(int, '7').result() == 7"
    run = subprocess.run(
        [sys.executable, "-c", code], cwd=Path(__file__).parent, capture_output=True, text=True, timeout=60
    )
    assert run.returncode == 0, run.stderr[-600:]


def test_no_station_module_takes_a_lazy_pool_name():
    """CI runs Python 3.11, where the lazy names work; so the text is checked too."""
    lazy = re.compile(
        r"concurrent\.futures\.(Thread|Process|Interpreter)Pool|from concurrent\.futures import [^\n]*(PoolExecutor|\()"
    )
    files = [p for p in Path(__file__).parent.glob("*.py") if not p.name.startswith("test_")]
    assert len(files) > 50
    assert [p.name for p in files if lazy.search(p.read_text(encoding="utf-8"))] == []
