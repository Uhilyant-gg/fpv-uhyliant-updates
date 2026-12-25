"""The tools' tests import the station's modules too: never with the real data of this computer (real_data_guard)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "app"))
import real_data_guard

sys.path.pop(0)
real_data_guard.start()


@pytest.fixture(autouse=True)
def _the_real_data_is_never_touched():
    yield
    real_data_guard.check()
