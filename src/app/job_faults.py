"""Unexpected errors of the station's background jobs (audit 2.1.48, S4–S7).

A job that died of an error nobody expected used to leave its «busy» flag set, so the job never ran again until the
station was restarted, and nothing said why. Now every such job catches everything, frees itself, and tells the
reason here: into the black box of the flight (flight_recorder, event «job-fault») and into ``job-faults.log`` in the
station's data folder (kept small), so it can be found after a flight on the ground too.

``note()`` may be called from any thread and never raises. The same fault of the same job is written at most once
in REPEAT_S (a job that runs every 5 s must not fill the black box).
"""

from __future__ import annotations

import os
import threading
import time
import traceback
from pathlib import Path

REPEAT_S = 60.0
LOG_LIMIT = 256 * 1024
LOG = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'FPV-Uhyliant' / 'job-faults.log'

_lock = threading.Lock()
_last: dict = {}
recent: list = []  # the newest 50, for tests and the diagnostics bundle


def _write(line, stack):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        try:
            if LOG.stat().st_size > LOG_LIMIT:
                os.replace(LOG, LOG.with_suffix('.old.log'))
        except OSError:
            pass
        with LOG.open('a', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + line + '\n' + stack)
    except OSError:
        pass


def note(job: str, error: BaseException, clock=time.monotonic) -> bool:
    """Record that ``job`` failed with ``error``. True when it was written (False: the same one, said a moment ago)."""
    try:
        text = f'{type(error).__name__}: {error}'[:300]
        key, now = (str(job), text), clock()
        with _lock:
            if now - _last.get(key, -1e9) < REPEAT_S:
                return False
            _last[key] = now
            recent.append({'job': str(job), 'error': text})
            del recent[:-50]
        stack = ''.join(traceback.format_exception(type(error), error, error.__traceback__))
        _write(f'{job}: {text}', stack)
        import flight_recorder

        flight_recorder.event('job-fault', f'{job}: {text}', job=str(job))
        return True
    except Exception:  # noqa: BLE001 - telling about a fault must never be one
        return False
