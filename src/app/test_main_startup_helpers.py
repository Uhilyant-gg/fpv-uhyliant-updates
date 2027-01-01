import ast
import json
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import camera_only
import flight_log
import flight_recorder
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


def test_the_start_answer_is_written_as_soon_as_the_file_can_be(monkeypatch, tmp_path):
    """One failed write made the launcher close a working station after an update (audit 2026-12-31, U2)."""
    monkeypatch.setattr(main, 'DATA', tmp_path)
    answer = tmp_path / 'startup-ok.json'
    answer.mkdir()  # the write is refused, as with a file held by another program
    waiting = []
    main.keep_signalling('t1', lambda ms, call: waiting.append((ms, call)))
    assert [ms for ms, _ in waiting] == [1000]
    waiting.pop()[1]()
    assert len(waiting) == 1, 'still refused: asked again, for as long as it takes'
    answer.rmdir()
    waiting.pop()[1]()
    assert waiting == [] and json.loads(answer.read_text(encoding='utf-8'))['token'] == 't1'


def test_a_second_start_answers_the_launcher_too_but_never_stays(monkeypatch, tmp_path):
    monkeypatch.setattr(main, 'DATA', tmp_path)
    answer = tmp_path / 'startup-ok.json'
    answer.mkdir()
    naps = []
    main.signal_and_go('t2', tries=3, sleep=naps.append)
    assert len(naps) == 2 and answer.is_dir()
    main.signal_and_go('t2', tries=3, sleep=lambda s: answer.rmdir())
    assert json.loads(answer.read_text(encoding='utf-8'))['token'] == 't2'


def test_a_station_closed_between_two_tries_still_answers(monkeypatch, tmp_path):
    monkeypatch.setattr(main, 'DATA', tmp_path)
    monkeypatch.setattr(main, 'UNANSWERED', set())
    answer = tmp_path / 'startup-ok.json'
    answer.mkdir()
    main.keep_signalling('t3', lambda ms, call: None)  # the window is closed: the next try never comes
    assert main.UNANSWERED == {'t3'}
    answer.rmdir()
    main.signal_and_go('t3')
    assert main.UNANSWERED == set() and answer.is_file()
    after = MAIN.split('    code = app.exec()', 1)[1]
    assert 'if x.startup_token in UNANSWERED:' in after and 'signal_and_go(x.startup_token, tries=6)' in after


def test_both_starts_answer_until_it_is_written():
    assert 'QTimer.singleShot(1200, lambda: keep_signalling(x.startup_token, QTimer.singleShot))' in MAIN
    second = MAIN.split("harness.mark('already-running')", 1)[1]
    assert second.lstrip().startswith('signal_and_go(x.startup_token)')


def test_without_a_waiting_launcher_nothing_is_written(monkeypatch, tmp_path):
    monkeypatch.setattr(main, 'DATA', tmp_path)
    main.keep_signalling(None, lambda *_: pytest.fail('nobody waits'))
    main.signal_and_go(None, sleep=lambda s: pytest.fail('nobody waits'))
    assert list(tmp_path.iterdir()) == []


def test_the_broadcast_shows_no_signal_when_pushed_video_stops():
    assert startup_flight.broadcast_video_available('playing', False)
    assert not startup_flight.broadcast_video_available('playing', True), 'a frozen frame is not live video'
    assert not startup_flight.broadcast_video_available('stopped', False)
    assert 'link_monitor.changed.connect(sync_broadcast_video)' in SOURCE


def test_the_black_box_keeps_the_loss_auto_decided_by(monkeypatch, tmp_path):
    """Fourth review of PR 965: «Авто» goes by both cameras' loss; with camera 1's alone in the record its steps down
    could not be explained."""

    class EnoughBuilt(Exception):
        pass

    black_box = MagicMock()
    rt = MagicMock()
    rt.d.activeId = 'cam'
    rt.connections.selected, rt.connections.statuses = {'cam': 'lan'}, {}
    rt.telemetry.telemetry, rt.extra_windows.windows, rt.flight_alerts.alerts = {}, [], []
    rt.starlink_dish.available, rt.starlink_dish.ground = False, {}
    rt.group.serverPingMs, rt.controller_actions.channelsAge.return_value = 0, None
    rt.link_doctor.details = {'lossPct': 0.0, 'cutPackets': 40, 'packets': 15}
    rt.camera_thermal.lossPct, rt.camera_thermal.packets_sent = 10.0, 285
    with monkeypatch.context() as build, pytest.raises(EnoughBuilt):
        build.setattr(threading, 'Thread', MagicMock())  # its reader of the PC's load never ends
        build.setattr(camera_only, 'MAKER', MagicMock())
        build.setattr(flight_log, 'BlackBoxRuntime', black_box)
        for name in ('video_library.VideoLibrary', 'map_marks.MapMarksRuntime', 'flight_track.FlightTrackRuntime'):
            build.setattr(name, MagicMock())
        build.setattr('wind.WindRuntime', MagicMock(return_value=MagicMock(available=False)))
        build.setattr('landing_zone.LandingZoneRuntime', MagicMock(side_effect=EnoughBuilt))
        startup_flight.build(rt)
    sample, recorder_sample = black_box.call_args.args[0], black_box.call_args.kwargs['recorder_sample']
    made_later = recorder_sample.__code__.co_freevars.index('arm_block')
    recorder_sample.__closure__[made_later].cell_contents = MagicMock()
    assert 'linkLossPct' not in sample(), 'nothing given yet'
    feed_auto = rt.link_doctor.changed.connect.call_args.args[0]
    feed_auto()
    given = rt.video_preset_runtime.observe.call_args.args[0]
    rt.camera_thermal.lossPct = 0.0  # the next second already: the record keeps what was given
    for row in (sample(), recorder_sample(True)):
        assert row['cutPackets'] == 40, 'the summary must know of a short break of the link'
        assert (row['lossPct'], row['linkLossPct']) == (0.0, 9.5) == (given['lossPct'], given['linkLossPct'])
    assert 'linkLossPct' in flight_recorder.FIELDS and 'linkLossPct' in flight_log._SLOW_KEYS
    recorder = flight_recorder.Recorder(tmp_path, clock=lambda: 5.0)  # a record of an older station, without it
    recorder.sample({'fps': 30, 'lossPct': 1.5})
    recorder.close()
    assert flight_recorder.load(tmp_path / flight_recorder.FILE)[1] == [{'t': 0.0, 'fps': 30, 'lossPct': 1.5}]


def test_the_restart_starts_the_new_process_only_after_this_one_shut_down():
    tree = ast.parse(MAIN)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'watch_restart')
    assert 'startDetached' not in ast.unparse(fn), 'never two stations at once'
    body = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
    text = ast.unparse(body)
    assert 'start_again' not in ast.unparse(fn)
    began = text.index('station_exit.start_again(restart_args[0], harness)')
    assert text.index('code = app.exec()') < began < text.index('one_station.release()'), 'it keeps the data to its end'


def test_the_installed_station_leaves_its_program_folder(tmp_path):
    """Audit 2.1.48, S14: a program opened from the station inherited app/current as its working folder, and the next
    update could not rename it."""
    went = []
    assert main.leave_program_folder(frozen=True, chdir=went.append, target=tmp_path)
    assert went == [str(tmp_path)]
    assert not main.leave_program_folder(frozen=False, chdir=went.append), 'from the source tree nothing changes'

    def refused(path):
        raise OSError('gone')

    assert not main.leave_program_folder(frozen=True, chdir=refused, target=tmp_path), 'never stops the start'
    assert len(went) == 1
    text = Path(main.__file__).read_text(encoding='utf-8')
    assert text.index('code = run_check_mode(') < text.index('    leave_program_folder()') < text.index('fine_timer')
