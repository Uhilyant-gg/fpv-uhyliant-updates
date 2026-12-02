from desktop_shortcut import NAME, ensure


def install(tmp_path):
    (tmp_path / 'app' / 'current').mkdir(parents=True)
    (tmp_path / 'FPV-Uhyliant-Launcher.exe').write_bytes(b'x')
    (tmp_path / 'app' / 'current' / 'FPV-Uhyliant.exe').write_bytes(b'x')
    return tmp_path


class Run:
    def __init__(self, code=0):
        self.calls, self.code = [], code

    def __call__(self, args, **kw):
        self.calls.append(kw['env'])
        return type('R', (), {'returncode': self.code})()


def test_made_once_on_windows_with_the_program_icon(tmp_path):
    root, run = install(tmp_path / 'root'), Run()
    marker = tmp_path / 'm.json'
    assert ensure(root, marker, 'win32', run)
    env = run.calls[0]
    assert env['FPV_LNK'] == NAME and env['FPV_TARGET'].endswith('FPV-Uhyliant-Launcher.exe')
    assert env['FPV_ICON'].endswith('FPV-Uhyliant.exe')
    assert not ensure(root, marker, 'win32', run) and len(run.calls) == 1, 'not made again (the pilot may delete it)'


def test_nothing_outside_an_installed_windows_station(tmp_path):
    run = Run()
    assert not ensure(None, tmp_path / 'm', 'win32', run)
    assert not ensure(tmp_path, tmp_path / 'm', 'win32', run), 'no launcher here'
    assert not ensure(install(tmp_path / 'r'), tmp_path / 'm', 'linux', run)
    assert run.calls == []


def test_a_failure_is_tried_again_next_time(tmp_path):
    root, marker = install(tmp_path / 'root'), tmp_path / 'm.json'
    assert not ensure(root, marker, 'win32', Run(1)) and not marker.exists()


def test_the_shortcut_takes_a_fresh_named_copy_of_the_icon(tmp_path):
    from desktop_shortcut import ICON_NAME

    root, run = install(tmp_path / 'root'), Run()
    internal = root / 'app' / 'current' / '_internal'
    internal.mkdir()
    (internal / 'fpv-uhyliant.ico').write_bytes(b'ICON')
    assert ensure(root, tmp_path / 'm.json', 'win32', run)
    assert run.calls[0]['FPV_ICON'] == str(root / ICON_NAME), 'a new name: Windows cannot show the cached old icon'
    assert (root / ICON_NAME).read_bytes() == b'ICON'


def test_the_shortcuts_carry_the_station_name_for_windows(tmp_path):
    import base64

    from desktop_shortcut import APP_ID, SCRIPT
    from windows_icon import APP_ID as WINDOW_APP_ID

    root, run = install(tmp_path / 'root'), Run()
    args = []
    run_args = run

    def capture(a, **kw):
        args.append(a)
        return run_args(a, **kw)

    assert ensure(root, tmp_path / 'm.json', 'win32', capture)
    env = run.calls[0]
    assert APP_ID == WINDOW_APP_ID == env['FPV_APP_ID'], 'the window and the shortcuts share one name: one taskbar icon'
    assert 'FpvAumid' in env['FPV_AUMID_CS'] and env['FPV_PROGRAM'].endswith('FPV-Uhyliant.exe')
    command = args[0]
    assert command[-2] == '-EncodedCommand'
    assert base64.b64decode(command[-1]).decode('utf-16-le') == SCRIPT
    for place in ("'Programs'", 'User Pinned', '[FpvAumid]::Set', 'ie4uinit'):
        assert place in SCRIPT, place


def test_older_icon_copies_are_removed_and_the_result_is_kept(tmp_path):
    import json

    from desktop_shortcut import ICON_NAME

    root = install(tmp_path / 'root')
    internal = root / 'app' / 'current' / '_internal'
    internal.mkdir()
    (internal / 'fpv-uhyliant.ico').write_bytes(b'ICON')
    (root / 'FPV-Uhyliant-icon-3.ico').write_bytes(b'OLD')

    def run(args, **kw):
        return type('R', (), {'returncode': 0, 'stdout': 'noise\n{"aumid":true,"shortcuts":["ok: x"]}\n'})()

    marker = tmp_path / 'm.json'
    assert ensure(root, marker, 'win32', run)
    assert not (root / 'FPV-Uhyliant-icon-3.ico').exists() and (root / ICON_NAME).exists()
    assert json.loads(marker.read_text(encoding='utf-8'))['result'] == {'aumid': True, 'shortcuts': ['ok: x']}
