"""The moment an update replaces app/current (audit 2.1.48: S14, L7).

Order: «pending» is written first, then current -> rollback/previous, then the new files -> current. A power cut at
any point is repaired by the launcher at the next start (launcher.restore_missing_current, launcher.wait_started).
A folder that Windows still holds (a program opened from the station, an Explorer window, an antivirus scan) is tried
again for a few seconds; if it stays held, everything is put back as it was and InUse is raised.
"""

import json
import os
import time
from pathlib import Path


class InUse(RuntimeError):
    """The station's folder is held by another program: the update was not installed, nothing changed."""


IN_USE_TEXT = (
    'Оновлення не встановлено: файли станції зайняті іншою програмою (відкрита тека станції, програма, запущена зі '
    'станції, або антивірус).\n\nСтанція працює на попередній версії. Закрийте зайві вікна або перезавантажте '
    'комп’ютер і натисніть «Перезапустити й оновити» ще раз — завантажувати оновлення знову не доведеться.'
)


def write_state(path, value):
    path = Path(path)
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        f.write(json.dumps(value))
        f.flush()
        os.fsync(f.fileno())  # on the disk before the rename: a power cut never leaves an empty state
    os.replace(tmp, path)


def read_state(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def rename(src, dst, tries, wait, sleep, replace):
    for left in range(tries - 1, -1, -1):
        try:
            replace(src, dst)
            return
        except OSError:
            if left == 0:
                raise
            sleep(wait)


def switch_current(cur, old, payload, state, pending, tries=20, wait=0.5, sleep=time.sleep, replace=os.replace):
    """Put ``payload`` in place of ``cur`` (kept as ``old``). Raises InUse, with everything as before, when it cannot."""
    cur, old, payload, state = Path(cur), Path(old), Path(payload), Path(state)
    before = read_state(state)
    write_state(state, pending)
    try:
        try:
            rename(cur, old, tries, wait, sleep, replace)
        except OSError as e:
            raise InUse('current is in use: ' + repr(e)) from e
        try:
            rename(payload, cur, tries, wait, sleep, replace)
        except OSError as e:
            rename(old, cur, tries, wait, sleep, replace)
            raise InUse('the new files could not be put in place: ' + repr(e)) from e
    except BaseException:
        if cur.exists():  # the version that was there is in place again: its state too
            try:
                if before is None:
                    state.unlink(missing_ok=True)
                else:
                    write_state(state, before)
            except OSError:
                pass
        raise
