"""Turn a hanging test into a failure that shows where it hung.

Without this a stuck test keeps CI "in progress" for hours with no log.
"""

import faulthandler
import gc
import sys

import pytest

HANG_LIMIT_SECONDS = 180


@pytest.fixture(autouse=True)
def _hang_watchdog(request):
    # A crash (segfault) shows every thread's stack: a test that turned faulthandler off or sent it to a file
    # (test_crash_report) must not hide the next crash.
    faulthandler.enable(file=sys.__stderr__, all_threads=True)
    faulthandler.dump_traceback_later(HANG_LIMIT_SECONDS, exit=True, file=sys.stderr)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


@pytest.fixture(autouse=True, scope="module")
def _free_qt_objects_on_the_main_thread():
    # Qt objects a test file left in reference cycles are freed here, on the main thread. Otherwise Python collects them
    # in whichever thread allocates next (a later test's worker), Qt cannot stop their running timers from there, and
    # the next event loop delivers a timer to a deleted object: a segfault on Linux (2026-12-07). Once per file: after
    # every test it would double the run time.
    yield
    gc.collect()


# Calls known to block (seconds on a bad network, a sleeping disk, a SYSTEM task): never on the screen's thread.
BLOCKING_CALLS = (
    ("subprocess", "run"),
    ("subprocess", "check_output"),
    ("urllib.request", "urlopen"),
    ("socket", "create_connection"),
    ("time", "sleep"),
    ("shutil", "disk_usage"),
    ("hashlib", "pbkdf2_hmac"),
)


@pytest.fixture
def gui_thread_guard(monkeypatch):
    """Code audit 2.1.26: ``with gui_thread_guard():`` fails the test when a known blocking call (BLOCKING_CALLS, or
    ``guard.blocking(name)`` from a fake) runs on the main thread — the station's screen thread — inside the block.
    Calls from worker threads go through untouched. The calls are recorded, not raised: slot code that catches every
    exception must not hide them."""
    import contextlib
    import importlib
    import threading

    seen = []

    def blocking(name):
        if threading.current_thread() is threading.main_thread():
            seen.append(name)

    @contextlib.contextmanager
    def guard():
        with monkeypatch.context() as patch:
            for module_name, attr in BLOCKING_CALLS:
                module = importlib.import_module(module_name)
                real = getattr(module, attr)

                def watched(*args, _real=real, _name=f"{module_name}.{attr}", **kwargs):
                    blocking(_name)
                    return _real(*args, **kwargs)

                patch.setattr(module, attr, watched)
            seen.clear()
            yield guard
        assert seen == [], f"blocking calls on the screen's thread: {seen}"

    guard.blocking = blocking
    return guard


@pytest.fixture(autouse=True)
def _forget_refused_camera_logins():
    # camera_setup keeps refused logins for a while (one per address and secret): a test's refusal must not refuse
    # the next test's login to the same local SSH server.
    yield
    camera_setup = sys.modules.get("camera_setup")
    if camera_setup is not None and hasattr(camera_setup, "forget_refusals"):
        camera_setup.forget_refusals()
    elif camera_setup is not None and hasattr(camera_setup, "_refused"):
        camera_setup._refused.clear()
