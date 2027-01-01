"""Crash reports the station collects by itself (owner, 2026-12-05)."""

import ast
import json
import os
import subprocess
import sys
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication

import crash_report as cr


def reports(folder):
    return sorted(p for p in folder.glob('*.json') if p.name != cr.RUNNING)


def test_an_error_is_written_without_passwords(tmp_path):
    rep = cr.CrashReporter(tmp_path, '2.0.48')
    rep.note('login password=12345 to the camera')
    path = rep.write('error', 'Traceback ... password=hunter2')
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['kind'] == 'error' and data['version'] == '2.0.48'
    assert 'hunter2' not in path.read_text(encoding='utf-8') and '12345' not in path.read_text(encoding='utf-8')


def test_a_run_that_did_not_exit_normally_is_reported_at_the_next_start(tmp_path):
    first = cr.CrashReporter(tmp_path, '2.0.48')
    first.start()  # no finish(): the process died
    if first._fatal is not None:
        import faulthandler

        faulthandler.disable()
        first._fatal.close()
    second = cr.CrashReporter(tmp_path, '2.0.48')
    second.start()
    assert [json.loads(p.read_text(encoding='utf-8'))['kind'] for p in reports(tmp_path)] == ['abnormal-exit']
    second.finish()
    third = cr.CrashReporter(tmp_path, '2.0.48')
    third.start()
    third.finish()
    assert len(reports(tmp_path)) == 1, 'a normal exit leaves nothing to report'


def test_a_hard_crash_brings_its_stacks(tmp_path):
    (tmp_path / cr.FATAL).write_text('Fatal Python error: Segmentation fault\nThread 0x1 ...', encoding='utf-8')
    rep = cr.CrashReporter(tmp_path, '2.0.48')
    rep.start()
    rep.finish()
    data = json.loads(reports(tmp_path)[0].read_text(encoding='utf-8'))
    assert data['kind'] == 'crash' and 'Segmentation fault' in data['text']


def test_a_crash_outside_python_threads_says_the_screens_line_is_not_the_cause():
    # 2.1.34, 2026-12-17: the fault was in faulthandler's own C thread; «camera_audio.py 745» was only where the
    # screen's thread stood.
    stacks = (
        'Windows fatal exception: access violation\n\nThread 0x00003b5c (most recent call first):\n'
        '  File "paramiko\\packet.py", line 322 in read_all\n\n'
        'Thread 0x00003978 (most recent call first):\n  File "camera_audio.py", line 745 in _take\n'
    )
    line = cr.fatal_summary(stacks)
    assert line.startswith('Аварія (access violation) не в потоці Python'), line
    assert 'не причина' in line


def test_a_crash_in_a_python_thread_names_it():
    stacks = (
        'Fatal Python error: Segmentation fault\n\nThread 0x2 (most recent call first):\n  File "a.py", line 1 in f\n\n'
        'Current thread 0x0000abcd (most recent call first):\n  File "b.py", line 7 in g\n  File "c.py", line 9 in h\n'
    )
    assert cr.fatal_summary(stacks) == (
        'Аварія (Segmentation fault) у потоці Python 0x0000abcd: File "b.py", line 7 in g'
    )


def test_a_screen_error_is_written_once(tmp_path):
    rep = cr.CrashReporter(tmp_path, '2.0.48')
    msg = 'file:///x/FlightBar.qml:443: TypeError: Cannot read property of null'
    for _ in range(5):
        rep.qt_message('warning', None, msg)
    rep.qt_message('warning', None, 'QFont: harmless note')
    assert [json.loads(p.read_text(encoding='utf-8'))['kind'] for p in reports(tmp_path)] == ['screen-error']


def test_a_frozen_screen_is_reported_once_per_freeze(tmp_path):
    now = [0.0]
    rep = cr.CrashReporter(tmp_path, '2.0.48', clock=lambda: now[0])
    rep.beat()
    now[0] = 3.0
    assert not rep.check_freeze()
    now[0] = 6.0
    assert rep.check_freeze(threading.main_thread().ident)
    assert not rep.check_freeze(), 'one report per freeze'
    text = json.loads(reports(tmp_path)[0].read_text(encoding='utf-8'))['text']
    assert 'Екран не відповідає' in text and '(екран)' in text
    rep.beat()
    now[0] = 12.0
    assert rep.check_freeze(), 'a new freeze after the screen answered again'


def test_only_the_newest_reports_stay(tmp_path):
    rep = cr.CrashReporter(tmp_path, '2.0.48')
    for i in range(cr.KEEP + 7):
        rep.write('error', f'e{i}')
    assert len(reports(tmp_path)) == cr.KEEP


def test_a_background_thread_error_is_caught(tmp_path):
    rep = cr.CrashReporter(tmp_path, '2.0.48')
    saved = (threading.excepthook, __import__('sys').excepthook)
    try:
        rep.install_hooks()
        t = threading.Thread(target=lambda: 1 / 0, name='video-preset')
        t.start()
        t.join()
    finally:
        threading.excepthook, __import__('sys').excepthook = saved
    data = json.loads(reports(tmp_path)[0].read_text(encoding='utf-8'))
    assert data['kind'] == 'thread-error' and 'video-preset' in data['text'] and 'ZeroDivisionError' in data['text']


def test_loading_the_screen_before_its_first_beat_is_not_a_freeze(tmp_path):
    now = [0.0]
    rep = cr.CrashReporter(tmp_path, '9.9.9', clock=lambda: now[0])
    now[0] = 30.0
    assert not rep.check_freeze(), 'the screen is still loading: nothing to report'
    rep.beat()
    now[0] = 36.0
    assert rep.check_freeze()


# 2.1.51, owner's drone, 2026-12-24 19:09: a program that reads the screen asked Qt's window for its accessibility
# object; Windows raised 0x8001010d inside itself and handled it, faulthandler still printed the stacks of ALL threads,
# read a frame a running thread had just freed, and that second fault ended the station in the middle of the control.
HARMLESS_RUN = r"""
import ctypes, sys, threading, time
import crash_report

k = ctypes.WinDLL("kernel32")
k.SetErrorMode(0x8003)
rep = crash_report.CrashReporter(sys.argv[1], "test")
rep.start()

def deep(n):
    return n and deep(n - 1)

def marker_of_another_thread():
    while True:
        deep(400)

for _ in range(4):
    threading.Thread(target=marker_of_another_thread, daemon=True).start()
bad = 0
end = time.monotonic() + 1.5
while time.monotonic() < end:
    try:
        k.RaiseException(0x8001010D, 0, 0, None)
    except OSError as e:  # ctypes catches any fault: the dump's own one comes back as an access violation
        bad += "access violation" in str(e)
print("faults in the dump:", bad, flush=True)
if sys.argv[2] == "die":
    import faulthandler
    faulthandler._sigsegv()
import os
os._exit(0)
"""


def run_child(folder, how):
    here = os.path.dirname(os.path.abspath(cr.__file__))
    return subprocess.run(
        [sys.executable, '-c', HARMLESS_RUN, str(folder), how], cwd=here, capture_output=True, text=True, timeout=60
    )


windows_only = pytest.mark.skipif(sys.platform != 'win32', reason='Windows exceptions')


@windows_only
def test_a_harmless_windows_exception_never_reads_other_threads(tmp_path):
    out = run_child(tmp_path, 'live')
    assert out.returncode == 0 and 'faults in the dump: 0' in out.stdout, out.stdout + out.stderr
    log = (tmp_path / cr.FATAL).read_text(encoding='utf-8')
    assert 'code 0x8001010d' in log, 'the exception did reach faulthandler'
    assert 'marker_of_another_thread' not in log and 'access violation' not in log


@windows_only
def test_a_real_crash_after_a_harmless_exception_names_the_place(tmp_path):
    assert run_child(tmp_path, 'die').returncode != 0
    rep = cr.CrashReporter(tmp_path, 'next', windows_crash=lambda previous: '')
    rep.start()
    rep.finish()
    data = json.loads(reports(tmp_path)[0].read_text(encoding='utf-8'))
    assert data['kind'] == 'crash'
    first = data['text'].splitlines()[0]
    assert '0x8001010d' not in first and 'у потоці екрана' in first and 'File "<string>"' in first, first


HARMLESS = (
    'Windows fatal exception: code 0x8001010d\n\nStack (most recent call first):\n  File "main.py", line 9 in main\n\n'
)


def start_after(folder, fatal, running=True, windows=''):
    (folder / cr.FATAL).write_text(fatal, encoding='utf-8')
    if running:
        (folder / cr.RUNNING).write_text('{"pid": 7}', encoding='utf-8')
    rep = cr.CrashReporter(folder, '2.1.52', windows_crash=lambda previous: windows)
    rep.start()
    rep.finish()
    return [json.loads(p.read_text(encoding='utf-8')) for p in reports(folder)]


def test_a_harmless_exception_alone_is_not_called_a_crash(tmp_path):
    (data,) = start_after(tmp_path, HARMLESS)
    assert data['kind'] == 'abnormal-exit' and '0x8001010d' in data['text']


def test_a_harmless_exception_before_a_normal_exit_reports_nothing(tmp_path):
    assert start_after(tmp_path, HARMLESS, running=False) == []


def test_the_windows_record_names_the_library_even_without_stacks(tmp_path):
    (data,) = start_after(tmp_path, '', windows='Windows: аварія c0000409 у Qt6Core.dll+0x1234')
    assert data['kind'] == 'crash' and 'Qt6Core.dll+0x1234' in data['text']


def test_the_report_is_about_the_last_real_fault(tmp_path):
    # the log of 2026-12-24 word for word at its end: the second fault begins in the middle of a line
    (data,) = start_after(tmp_path, HARMLESS + '  File Windows fatal exception: access violation\n\n')
    assert data['kind'] == 'crash' and data['text'].startswith('Аварія (access violation)')


EVENT = (
    "<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><TimeCreated "
    "SystemTime='{time}'/></System><EventData><Data Name='ModuleName'>python311.dll</Data>"
    "<Data Name='ExceptionCode'>c0000005</Data><Data Name='FaultingOffset'>0000000000259cf3</Data>"
    "<Data Name='ProcessId'>{pid}</Data></EventData></Event>"
)


def test_the_windows_record_of_the_last_run_is_found_by_its_number_and_time():
    started = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(1_800_000_000))
    previous = {'pid': 20968, 'started': started}

    def utc(seconds):
        return time.strftime('%Y-%m-%dT%H:%M:%S.8049445Z', time.gmtime(seconds))

    other = EVENT.format(time=utc(1_800_000_200), pid='0x51e9')
    old = EVENT.format(time=utc(1_799_000_000), pid='0x51e8')  # the same number of a process long ago
    mine = EVENT.format(time=utc(1_800_000_100), pid='0x51e8')
    assert cr.windows_crash_line(other + '\n' + mine + old, previous) == (
        'Windows: аварія c0000005 у python311.dll+0x259cf3'
    )
    assert cr.windows_crash_line(other + old, previous) == ''
    assert cr.windows_crash_line('not xml', previous) == '' and cr.windows_crash_line(mine, {}) == ''


def test_the_station_never_asks_faulthandler_for_all_threads():
    # the default of enable() is all threads: every use in the station's modules must say all_threads=False
    folder = os.path.dirname(os.path.abspath(cr.__file__))
    seen = 0
    for name in sorted(os.listdir(folder)):
        if not name.endswith('.py') or name.startswith('test_') or name == 'conftest.py':
            continue
        if name == 'recorder_helper.py':
            continue  # not the station but its spare recorder's process: test_gui_stall says what it may do
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.module != 'faulthandler', name
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if getattr(node.func.value, 'id', '') != 'faulthandler' or node.func.attr in ('disable', 'is_enabled'):
                continue
            seen += 1
            flags = [w.value for w in node.keywords if w.arg == 'all_threads']
            ok = len(flags) == 1 and isinstance(flags[0], ast.Constant) and flags[0].value is False
            assert node.func.attr == 'enable' and ok, f'{name}:{node.lineno}'
    assert seen == 1


def test_a_crash_report_says_which_threads_ran_and_what_was_said_last(tmp_path):
    first = cr.CrashReporter(tmp_path, '2.1.54')
    first.start()
    leave = threading.Event()
    thread = threading.Thread(target=leave.wait, name='video-decoder', daemon=True)
    thread.start()
    first.note('login password=12345 to the camera')
    first.follow()
    size = (tmp_path / cr.TRAIL).stat().st_size
    first.follow()
    assert (tmp_path / cr.TRAIL).stat().st_size == size, 'nothing new, nothing written'
    leave.set()
    thread.join()
    first.follow()
    import faulthandler

    faulthandler.disable()
    first._fatal.close()
    first._trail.close()  # the process died: no finish()

    second = cr.CrashReporter(tmp_path, '2.1.54')
    second.start()
    trail = json.loads(reports(tmp_path)[0].read_text(encoding='utf-8'))['trail']
    assert any('+video-decoder' in line for line in trail) and '-video-decoder' in trail[-1]
    assert not any('12345' in line for line in trail) and any('login' in line for line in trail)
    second.finish()
    second.follow()  # the watching thread's last look after the exit
    assert not (tmp_path / cr.TRAIL).exists()


def test_the_trail_does_not_grow_without_end(tmp_path, monkeypatch):
    monkeypatch.setattr(cr, 'TRAIL_BYTES', 500)
    rep = cr.CrashReporter(tmp_path, '2.1.54')
    rep.start()
    for number in range(100):
        rep.note(f'line {number}')
        rep.follow()
    text = (tmp_path / cr.TRAIL).read_text(encoding='utf-8')
    assert len(text) < 3000 and 'line 99' in text and 'line 60' in text, 'the newest lines outlive the cut'
    rep.finish()


def test_an_error_during_a_flight_reaches_the_flight_recorder_with_what_went_wrong_first(tmp_path):
    # «kind» was given twice, the TypeError was swallowed: no station error was ever in a flight's record.
    import flight_chart
    import flight_recorder as fr

    rep = cr.CrashReporter(tmp_path / 'reports', '2.1.54')
    fr.start(tmp_path)
    try:
        rep.write(
            'thread-error',
            'Потік «x»:\nTraceback (most recent call last):\n' + '  File "a.py"\n' * 40 + 'ValueError: ж',
        )
        rep.write('freeze', 'Екран не відповідає 9 с.\nстеки')
        rep.write('stall', 'Екран стояв')  # gui_stall tells the recorder itself
    finally:
        fr.stop()
    events = [e for e in fr.load(tmp_path / fr.FILE)[2] if e['ev'] == 'error']
    assert [e['report'] for e in events] == ['thread-error', 'freeze']
    assert events[0]['text'] == 'ValueError: ж' and events[1]['text'].startswith('Екран не відповідає')
    assert flight_chart.EVENT_WORDS['error'] == 'Помилка станції'


def test_a_password_at_the_edge_of_a_cut_never_reaches_the_recorder(tmp_path):
    import gzip

    import flight_recorder as fr

    rep = cr.CrashReporter(tmp_path / 'reports', '2.1.54')
    fr.start(tmp_path)
    try:
        for tail in range(370, 400):  # the 400-character edge falls into every letter of «password=»
            rep.write('screen-error', 'a' * 50 + ' password=hunter2secret ' + 'z' * (tail - 14))
    finally:
        fr.stop()
    assert 'hunter2secret' not in gzip.open(tmp_path / fr.FILE, 'rt', encoding='utf-8').read()


def test_a_disk_that_hangs_stops_neither_the_freeze_watch_nor_the_exit(tmp_path, monkeypatch):
    app = QCoreApplication.instance() or QCoreApplication([])
    rep = cr.CrashReporter(tmp_path, '2.1.54')
    rep.start()
    hangs, go_on, looked = threading.Event(), threading.Event(), threading.Event()

    class Disk:
        def tell(self):
            hangs.set()
            go_on.wait(20)
            return 0

        def write(self, _text):
            pass

        flush = close = lambda self: None

    rep._trail.close()
    rep._trail = Disk()
    timer = None
    try:
        monkeypatch.setattr(rep, 'check_freeze', lambda _main: hangs.is_set() and looked.set())
        rep.note('something')
        timer = rep.watch(app)
        assert hangs.wait(10) and looked.wait(10), 'the freeze watch goes on'
        began = time.monotonic()
        rep.finish()
        assert time.monotonic() - began < 5
    finally:
        go_on.set()
        rep._stop.set()
        if timer is not None:
            timer.stop()


def test_an_odd_message_does_not_end_the_trail(tmp_path):
    rep = cr.CrashReporter(tmp_path, '2.1.54')
    rep.start()
    rep.note('bad \ud83d')
    rep.follow()
    rep.note('after it')
    rep.follow()
    assert 'after it' in (tmp_path / cr.TRAIL).read_text(encoding='utf-8')
    rep.finish()
