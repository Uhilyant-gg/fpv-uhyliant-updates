"""Crash reports the station collects by itself (owner, 2026-12-05)."""

import json
import threading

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
