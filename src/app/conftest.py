"""Turn a hanging test into a failure that shows where it hung.

Without this a stuck test keeps CI "in progress" for hours with no log.
"""

import contextlib
import faulthandler
import gc
import os
import sys
import threading

import real_data_guard

real_data_guard.start()  # before any module of the station: they read LOCALAPPDATA when imported

import pytest
from _pytest.faulthandler import fault_handler_stderr_fd_key

HANG_LIMIT_SECONDS = float(os.environ.get("UH_HANG_LIMIT", 180))  # shorter only in the test of this watchdog


@pytest.fixture(autouse=True)
def _hang_watchdog(request):
    # A crash (segfault) shows every thread's stack: a test that turned faulthandler off or sent it to a file
    # (test_crash_report) must not hide the next crash. To the real stderr pytest kept for that: while a test runs, fd 2 is
    # its capture file, and the stack went down with the process (CI 2026-12-22: exit code 139 and not a line).
    # The hang's stack goes there too: written to sys.stderr it was lost the same way (four silent CI runs, 2026-12-23).
    real_stderr = request.config.stash.get(fault_handler_stderr_fd_key, sys.__stderr__)
    faulthandler.enable(file=real_stderr, all_threads=True)
    faulthandler.dump_traceback_later(HANG_LIMIT_SECONDS, exit=True, file=real_stderr)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


@pytest.fixture(autouse=True)
def _the_real_data_is_never_touched():
    yield
    real_data_guard.check()


@pytest.fixture(autouse=True)
def _settings_copies_only_where_asked(request, monkeypatch):
    # The second copy of a settings file is made a moment later in a worker thread (json_store): it could appear in a
    # temporary folder while a test removes it. Only a test file with SETTINGS_COPIES = True gets them (and settles).
    import json_store

    if not getattr(request.module, "SETTINGS_COPIES", False):
        monkeypatch.setattr(json_store, "_copy_later", lambda path, data: None)
    yield
    json_store.forget_session()  # a damaged file of this test is never told in the next one (CI: test_station_db)


@pytest.fixture(autouse=True)
def _the_video_port_is_free(request, monkeypatch):
    # A station or a virtual camera of another session may hold 5600 on this PC: a camera's first port must not depend
    # on it. Only a test file with REAL_PORTS = True asks Windows.
    import push_video

    if not getattr(request.module, "REAL_PORTS", False):
        monkeypatch.setattr(push_video, "video_port_free", lambda port: True, raising=False)


@pytest.fixture(autouse=True, scope="session")
def _no_automatic_gc_in_worker_threads():
    # Automatic collection runs in whichever thread allocates next; a Qt object freed there (a timer of a past test in a
    # reference cycle) crashes the next event loop. With it off, cycles are freed only by the gc.collect() below, once
    # per file on the main thread (a segfault in CI that moved with the allocation pattern, 2026-12-16).
    gc.disable()
    yield
    gc.enable()


@pytest.fixture(autouse=True)
def _automatic_gc_stays_off():
    # A test that ends with a plain gc.enable() takes the protection above from every test after it: a runtime with a
    # running timer can then be freed in a worker, and a later processEvents crashes (test_wireguard_hub, 2026-12-25).
    yield
    if gc.isenabled():
        gc.disable()
        pytest.fail("this test left Python's automatic garbage collection on: put it back as it was")


@pytest.fixture(autouse=True, scope="module")
def _free_qt_objects_on_the_main_thread():
    # Qt objects a test file left in reference cycles are freed here, on the main thread. Otherwise Python collects them
    # in whichever thread allocates next (a later test's worker), Qt cannot stop their running timers from there, and
    # the next event loop delivers a timer to a deleted object: a segfault on Linux (2026-12-07). Once per file: after
    # every test it would double the run time.
    yield
    gc.collect()


# What the threads of the tests ran, a Timer and a class with its own run() too: [(thread, target, args, kwargs)].
_ran_in_threads = []
_thread_start = threading.Thread.start


def _keep_what_it_runs_and_start(self):
    _ran_in_threads.append((self, self._target, self._args, self._kwargs))
    _thread_start(self)


threading.Thread.start = _keep_what_it_runs_and_start


@pytest.fixture(autouse=True)
def _what_a_thread_ran_is_let_go_on_the_main_thread():
    # A thread that ends lets go of its target (the last line of Thread.run). When that was the last reference to a Qt
    # object, the thread destroys it: it has Qt's lock and waits for Python's, while the main thread connects a signal with
    # Python's lock and waits for Qt's. Both stop for good: test_zone_tracker (run 51802489368) and test_osd_displayport
    # (180 s) in CI; with Python 3.11 and PySide6 6.8.3 a small copy hung 12 times of 12, with this 0 of 12 (run
    # 52379530005). So what a thread ran is kept until the test is over and is freed here.
    yield
    for _ in range(len(_ran_in_threads)):
        item = _ran_in_threads.pop(0)
        if item[0].is_alive():
            _ran_in_threads.append(item)  # it runs on into the next test
        del item


@pytest.fixture
def threads_let_go_themselves(monkeypatch):
    """Without the guard above: for a test whose subject is in which thread the station's own object dies."""
    monkeypatch.setattr(threading.Thread, "start", _thread_start)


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


@pytest.fixture(autouse=True)
def _forget_station_camera_restarts():
    # camera_journal keeps the station's own camera restarts (module state, real clock): a test that rebooted a camera
    # must not make the next test's screen say «Камера перезавантажується» or hide its «Телеметрію втрачено».
    yield
    journal = sys.modules.get("camera_journal")
    if journal is not None:
        with journal._lock:
            journal._restarts.clear()
            getattr(journal, "_backs", {}).clear()


# --- the real camera agent (uhagent.c, a Linux program) -------------------------------------------------------------
# Audit 2.1.26 E2: its RC / failsafe / handover tests were skipped on Windows without a word. Now a skip is named at the
# end of the run, and on Linux CI a missing compiler fails instead of skipping (the tests would silently not run).
AGENT_SKIPS = []
AGENT_SKIP_WHY = "РЕАЛЬНИЙ АГЕНТ НЕ ЗІБРАНО (Windows або немає C-компілятора): тести uhagent.c НЕ виконано"


@pytest.fixture(scope="session")
def agent_cc():
    """The C compiler the real agent is built with; skipped loudly where it cannot run (Windows)."""
    import os
    import shutil

    cc = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
    if cc and os.name != "nt":
        return cc
    if os.environ.get("GITHUB_ACTIONS") and os.name != "nt":
        pytest.fail("Linux CI without a C compiler: the real agent's tests must run here")
    AGENT_SKIPS.append(1)
    pytest.skip(AGENT_SKIP_WHY)


def pytest_terminal_summary(terminalreporter):
    skipped = [r for r in terminalreporter.stats.get("skipped", []) if AGENT_SKIP_WHY in str(r.longrepr)]
    if skipped:
        terminalreporter.write_sep("!", f"{len(skipped)} тест(ів) {AGENT_SKIP_WHY}", red=True, bold=True)
        terminalreporter.write_line("Запустіть їх у Linux / WSL (CI робить це сам): RC, failsafe, передача керування.")


@contextlib.contextmanager
def start_local_cloud(*flags):
    """The real worker (tools/meet_worker/serve_local.mjs) on this PC, empty, with its letters kept (flags: its own,
    e.g. --licences, --developers=a@b.com)."""
    import json
    import shutil
    import subprocess
    import urllib.request
    from pathlib import Path
    from types import SimpleNamespace

    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js is not installed')
    script = Path(__file__).resolve().parents[2] / 'tools' / 'meet_worker' / 'serve_local.mjs'
    process = subprocess.Popen([node, str(script), *flags], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        url = 'http://127.0.0.1:%d' % int(process.stdout.readline())

        def mail_code():
            with urllib.request.urlopen(url + '/__mail', timeout=10) as response:
                return json.load(response)[-1]['text'].split(': ')[1].split('\n')[0]

        def later(seconds):
            """The cloud's clock goes on: a session grows old without the test waiting."""
            urllib.request.urlopen(url + '/__later?s=%d' % seconds, timeout=10).close()

        yield SimpleNamespace(url=url, mail_code=mail_code, later=later)
    finally:
        process.stdin.close()
        process.wait(10)
        process.stdout.close()


@pytest.fixture
def local_cloud(monkeypatch):
    """The real worker (tools/meet_worker) on this PC with its letters kept, for the cloud account's tests."""
    import cloud_api

    monkeypatch.setattr(cloud_api, 'SCRYPT_N', 2**4)  # the real cost is checked once, in test_cloud_api
    with start_local_cloud() as cloud:
        yield cloud
