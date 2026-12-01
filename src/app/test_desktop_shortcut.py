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
