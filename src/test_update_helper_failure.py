"""O19: an update that did not happen says why in one window, gives the disk back and starts the station that was there.
The real update_helper.py on made-up folders; no program is really started."""

import ctypes
import errno
import hashlib
import os
import runpy
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

SRC = Path(__file__).resolve().parent
NEW = '2.1.54'
pytestmark = pytest.mark.skipif(os.name != 'nt', reason='the update helper is a Windows program')


def _update(tmp_path, answer=None, extract=None, free=10**12, slow=False, leftovers=()):
    """One run of the helper: {code, started, shown, staging, current, timeout of the self-test}."""
    inst = tmp_path / 'inst'
    cur = inst / 'app' / 'current'
    cur.mkdir(parents=True)
    (inst / 'updates').mkdir()
    (cur / 'FPV-Uhyliant.exe').write_text('old')
    for left in leftovers:
        (inst / 'app' / left).mkdir(parents=True)
        (inst / 'app' / left / 'FPV-Uhyliant.exe').write_text('left')
    (inst / 'FPV-Uhyliant-Launcher.exe').write_text('x')
    pkg = inst / 'updates' / f'FPV-Uhyliant-{NEW}-windows-x64.zip'
    with zipfile.ZipFile(pkg, 'w') as z:
        z.writestr('FPV-Uhyliant.exe', 'new')
        z.writestr('big.bin', b'0' * 200_000)
    out = {'started': [], 'shown': [], 'waiting': []}
    seen, closed = threading.Event(), threading.Event()

    def box(owner, text, title, kind):
        if 'оновлення' not in title:  # the last word of the update; the other one says that it goes on
            out['shown'].append(text)
            return
        out['waiting'].append((title, text))
        seen.set()
        closed.wait(20)

    def post(window, what, *a):
        if (window, what) == (7, 0x10):  # WM_CLOSE
            closed.set()

    def start(args, **k):
        out['started'].append(args)
        out['closed before the start'] = closed.is_set()

    def run(args, **k):
        if 'current' in Path(args[0]).parts:
            return subprocess.CompletedProcess(args, 0, '{"version": "2.1.53"}', '')
        out['timeout'] = k['timeout']
        if slow:
            out['told while it works'] = seen.wait(20)
        if answer is not None:
            raise answer
        return subprocess.CompletedProcess(args, 0, '{"version": "%s"}' % NEW, '')

    import app.update_package as package

    sha = hashlib.sha256(pkg.read_bytes()).hexdigest()
    argv = ['helper', '--root', str(inst), '--package', str(pkg), '--version', NEW, '--sha256', sha]
    with (
        mock.patch.object(sys, 'argv', [*argv, '--wait-pid', '999999']),
        mock.patch.dict(os.environ, LOCALAPPDATA=str(tmp_path / 'data')),
        mock.patch('subprocess.run', run),
        mock.patch('subprocess.Popen', start),
        mock.patch('shutil.disk_usage', lambda p: SimpleNamespace(free=free(inst / 'app') if callable(free) else free)),
        mock.patch.object(ctypes.windll.user32, 'MessageBoxW', box),
        mock.patch.object(
            ctypes.windll.user32,
            'FindWindowW',
            lambda _, title: 7 if (title,) in [w[:1] for w in out['waiting']] else 0,
        ),
        mock.patch.object(ctypes.windll.user32, 'PostMessageW', post),
        mock.patch('process_wait.wait_exit', lambda *a, **k: True),
        mock.patch('process_wait.alive', lambda pid: False),
        mock.patch.object(package, 'extract_verified_zip', extract or package.extract_verified_zip),
    ):
        try:
            runpy.run_path(str(SRC / 'update_helper.py'), run_name='__main__')
            out['code'] = 0
        except SystemExit as e:
            out['code'] = e.code
    staging = inst / 'app' / 'staging'
    out['staging'] = [p.name for p in staging.rglob('*')] if staging.exists() else []
    previous = inst / 'app' / 'rollback' / 'previous' / 'FPV-Uhyliant.exe'
    out['previous'] = previous.read_text() if previous.exists() else ''
    out['current'] = (cur / 'FPV-Uhyliant.exe').read_text()
    return out


def _full_disk(pkg, stage, sha):
    (stage / 'half.bin').write_bytes(b'0' * 1000)
    raise OSError(errno.ENOSPC, 'No space left on device')


def _blocked():
    error = OSError(errno.EACCES, 'virus')
    error.winerror = 225
    return error


@pytest.mark.parametrize(
    'case, why',
    [
        ({'answer': subprocess.TimeoutExpired('x', 1)}, 'не запустилася'),
        ({'answer': subprocess.CalledProcessError(3, 'x')}, 'не запустилася'),
        ({'answer': _blocked()}, 'Антивірус'),
        ({'extract': _full_disk}, 'мало місця'),
        ({'free': 1000}, 'мало місця'),
        ({'extract': mock.Mock(side_effect=ValueError('bad member'))}, 'пошкоджений'),
    ],
)
def test_a_failed_update_says_why_once_and_leaves_nothing(tmp_path, case, why):
    out = _update(tmp_path, **case)
    assert out['code'] == 1 and out['current'] == 'old' and len(out['started']) == 1
    assert out['staging'] == []
    assert len(out['shown']) == 1
    assert NEW in out['shown'][0] and why in out['shown'][0] and 'попередня версія' in out['shown'][0]


LEFTOVERS = ('staging/2.1.52', 'staging/failed', 'rollback/previous')


def test_what_earlier_updates_left_makes_room_and_the_previous_version_stays(tmp_path):
    """Their files are counted as free: the update goes on by itself instead of asking the pilot for the room."""

    def free(app):
        return 10**12 if not list((app / 'staging').glob('*')) else 1000

    out = _update(tmp_path, free=free, leftovers=LEFTOVERS)
    assert out['code'] == 0 and out['current'] == 'new' and out['shown'] == []
    assert out['previous'] == 'old', 'the version that was there is the way back now'


def test_no_room_even_so_keeps_the_way_back(tmp_path):
    out = _update(tmp_path, free=1000, leftovers=LEFTOVERS)
    assert out['code'] == 1 and out['staging'] == [] and out['previous'] == 'left' and out['current'] == 'old'


@pytest.mark.parametrize('extract', [None, _full_disk])
def test_no_room_names_what_is_missing_not_the_whole_need(tmp_path, extract):
    """About 200 MB are needed and 150 MB are free: 51 MB are to be freed."""
    told = iter([10**12] if extract else [])  # enough at the count, taken by somebody while it unpacks
    out = _update(tmp_path, extract=extract, free=lambda app: next(told, 150 * 1024 * 1024))
    assert out['code'] == 1 and ' 51 МБ' in out['shown'][0]


def test_a_slow_pc_gets_two_minutes_for_the_first_start(tmp_path):
    """The first start of a new program is read by the antivirus whole: 30 s were not enough on a slow disk."""
    out = _update(tmp_path)
    assert out['code'] == 0 and out['current'] == 'new' and out['shown'] == []
    assert out['timeout'] >= 120


@pytest.mark.parametrize('answer', [None, subprocess.TimeoutExpired('x', 1)])
def test_a_long_update_is_seen_on_the_screen(tmp_path, answer):
    """The station is closed already: two minutes of nothing on the screen look like a station that is gone."""
    out = _update(tmp_path, answer, slow=True)
    assert out['told while it works'] and len(out['waiting']) == 1
    assert NEW in out['waiting'][0][1] and 'сама' in out['waiting'][0][1]
    assert out['closed before the start'], 'the window goes before the station comes'
    assert len(out['started']) == 1 and len(out['shown']) == (answer is not None)
