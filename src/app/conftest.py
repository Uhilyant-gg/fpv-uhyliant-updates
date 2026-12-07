"""Turn a hanging test into a failure that shows where it hung.

Without this a stuck test keeps CI "in progress" for hours with no log.
"""

import faulthandler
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
