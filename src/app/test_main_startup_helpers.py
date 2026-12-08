import ast
from pathlib import Path

import main
import startup_flight
from source_text import startup_text

MAIN = Path(__file__).with_name('main.py').read_text(encoding='utf-8')
SOURCE = startup_text()


def test_a_restore_that_cannot_be_applied_never_stops_the_start(capsys):
    def locked(*_):
        raise PermissionError('the file is in use')

    assert main.apply_restored_settings('a', 'b', apply=locked) == 0
    assert 'restored settings not applied' in capsys.readouterr().err
    assert main.apply_restored_settings('a', 'b', apply=lambda *_: 3) == 3
    assert 'apply_restored_settings(ACCOUNT_DATA, PERSONAL_DATA)' in SOURCE


def test_the_broadcast_shows_no_signal_when_pushed_video_stops():
    assert startup_flight.broadcast_video_available('playing', False)
    assert not startup_flight.broadcast_video_available('playing', True), 'a frozen frame is not live video'
    assert not startup_flight.broadcast_video_available('stopped', False)
    assert 'link_monitor.changed.connect(sync_broadcast_video)' in SOURCE


def test_the_restart_starts_the_new_process_only_after_this_one_shut_down():
    tree = ast.parse(MAIN)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'restart_for_account')
    assert 'startDetached' not in ast.unparse(fn), 'never two stations at once'
    body = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
    text = ast.unparse(body)
    assert text.index('startDetached(sys.executable, restart_args[0])') > text.index('code = app.exec()')
