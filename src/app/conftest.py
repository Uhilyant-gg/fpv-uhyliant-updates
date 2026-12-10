"""Every test's leftovers are collected on the main thread.

A Qt object (with its timers) that Python's cycle collector happened to destroy inside a worker thread left Qt broken,
and the next test that ran Qt's event loop crashed the whole run (access violation on the Windows release runner,
2.1.10: test_camera_agent, then test_camera_audio, then test_low_latency_player, by what came before). Collecting after
every test, here on the main thread, leaves the worker threads nothing of Qt to destroy.
"""

import gc

import pytest


@pytest.fixture(autouse=True)
def _collect_on_the_main_thread():
    yield
    gc.collect()
