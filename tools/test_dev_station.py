import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'dev_station'))
import launch  # noqa: E402


def files(tmp_path, text='a'):
    lock, plain = tmp_path / 'lock', tmp_path / 'plain'
    lock.write_text(text)
    plain.write_text('b')
    return (lock, plain)


def test_pip_runs_only_when_the_lists_changed(tmp_path):
    calls = []

    def run(args, timeout=0):
        calls.append(args)
        return 0, ''

    mark = tmp_path / 'mark'
    for _ in range(2):
        assert launch.install_requirements(run, files(tmp_path), mark)
    assert len(calls) == 1
    assert launch.install_requirements(run, files(tmp_path, 'changed'), mark)
    assert len(calls) == 2


def test_failed_pip_is_tried_again_next_time(tmp_path):
    mark = tmp_path / 'mark'
    assert not launch.install_requirements(lambda args, timeout=0: (1, 'no internet'), files(tmp_path), mark)
    assert not mark.exists()


def test_no_internet_starts_the_code_here(monkeypatch):
    monkeypatch.setattr(launch, 'note', lambda text: None)
    done = []

    def run(args, timeout=0):
        done.append(args[1])
        return (1, 'offline') if args[1] == 'fetch' else (0, 'abc')

    launch.update(run, install=lambda: True)
    assert done == ['rev-parse', 'fetch']


def test_failed_packages_put_the_previous_code_back():
    done = []

    def run(args, timeout=0):
        done.append(args[1:])
        return 0, 'abc'

    launch.update(run, install=lambda: False)
    assert ['reset', '--hard', '--quiet', 'abc'] in done


def test_only_the_installed_station_is_listed():
    out = '"FPV-Uhyliant.exe","11876","Console","1","137 080 K"\r\n'
    assert launch.installed_pids(lambda args, timeout=0: (0, out)) == [11876]
    assert launch.installed_pids(lambda args, timeout=0: (0, 'INFO: No tasks are running')) == []


def test_released_agent_and_ffmpeg_are_taken_from_the_installed_station(tmp_path):
    internal = tmp_path / 'installed' / 'app' / 'current' / '_internal'
    (internal / 'agent').mkdir(parents=True)
    (internal / 'ffmpeg').mkdir()
    (internal / 'agent' / 'uhagent-armv7').write_bytes(b'released')
    (internal / 'ffmpeg' / 'ffmpeg.exe').write_bytes(b'x')
    launch.copy_released(tmp_path / 'installed', tmp_path / 'clone')
    assert (tmp_path / 'clone' / 'src' / 'app' / 'agent' / 'uhagent-armv7').read_bytes() == b'released'
    env = launch.station_env(tmp_path / 'installed', 'abc 17.12')
    assert env['FPV_DEV_STATION'] == 'abc 17.12'
    assert env['FPV_FFMPEG'] == str(internal / 'ffmpeg' / 'ffmpeg.exe')


def test_dev_station_never_touches_the_installed_firewall_rules(monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'app'))
    import firewall_rule

    monkeypatch.setenv('FPV_DEV_STATION', 'abc 17.12')
    asked = []

    def run(args, **kwargs):
        asked.append(args[5])

        class Result:
            returncode = 1
            stdout = ''

        return Result()

    assert firewall_rule.video_rule_state(run=run, platform='win32') == 'missing'
    assert asked == [f'name={firewall_rule.VIDEO_RULE} (dev)']
