"""The tools' tests import the station's modules too: never with the real data of this computer (real_data_guard)."""

import gc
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


@pytest.fixture(autouse=True, scope="session")
def _no_automatic_gc_in_worker_threads():
    """As in src/app/conftest.py: what a test left in a reference cycle (test_trial_own_keys: agents with running timers)
    is freed on the main thread only. Freed by a later test's thread, its timers crash the next event loop (CI, 2027-01-02)."""
    gc.disable()
    yield
    gc.enable()


@pytest.fixture(autouse=True, scope="module")
def _free_qt_objects_on_the_main_thread():
    yield
    gc.collect()
