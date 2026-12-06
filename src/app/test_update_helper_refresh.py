from pathlib import Path

import tool_refresh
from updater_engine import refresh_update_helper
from version import VERSION


def tool(folder: Path, name, text):
    exe, lib = name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / exe).write_bytes(text.encode())
    (folder / lib).mkdir(exist_ok=True)
    (folder / lib / 'python.dll').write_bytes(text.encode())


def layout(tmp_path, installed='old', shipped='new', launcher=True):
    current = tmp_path / 'app' / 'current'
    current.mkdir(parents=True)
    (tmp_path / 'FPV-Uhyliant-Update.exe').write_bytes(installed.encode())  # a one-file helper of before
    if launcher:
        (tmp_path / 'FPV-Uhyliant-Launcher.exe').write_bytes(installed.encode())
    if shipped is not None:
        tool(current, tool_refresh.HELPER, shipped)
        tool(current, tool_refresh.LAUNCHER, shipped)
    return tmp_path


def test_the_tools_shipped_with_this_version_replace_the_installed_ones(tmp_path):
    root = layout(tmp_path)
    assert refresh_update_helper(root)
    for exe, lib in (tool_refresh.HELPER, tool_refresh.LAUNCHER):
        assert (root / exe).read_bytes() == b'new'
        assert (root / lib / 'python.dll').read_bytes() == b'new'
        assert (root / lib / tool_refresh.STAMP).read_text(encoding='utf-8') == VERSION
        assert not (root / (exe + '.new')).exists() and not (root / (exe + '.old')).exists()
        assert not (root / (lib + '.old')).exists()
    assert not refresh_update_helper(root), 'nothing to do the second time'


def test_a_launcher_an_antivirus_took_away_comes_back(tmp_path):
    """Windows Defender's false alarm on 2.0.54 (owner, 2026-12-06): the launcher was gone after an update."""
    root = layout(tmp_path, launcher=False)
    assert refresh_update_helper(root)
    assert (root / 'FPV-Uhyliant-Launcher.exe').read_bytes() == b'new'


def test_a_failed_copy_puts_the_old_tool_back(tmp_path, monkeypatch):
    root = layout(tmp_path)
    real = tool_refresh.os.replace

    def replace(src, dst):
        if str(src).endswith('.exe.new'):
            raise PermissionError('in use')
        return real(src, dst)

    monkeypatch.setattr(tool_refresh.os, 'replace', replace)
    assert not tool_refresh.refresh_tool(root, tool_refresh.HELPER, VERSION)
    assert (root / 'FPV-Uhyliant-Update.exe').read_bytes() == b'old'
    assert not (root / '_update').exists() and not (root / '_update.new').exists()


def test_nothing_happens_without_shipped_tools_or_install_root(tmp_path):
    root = layout(tmp_path, shipped=None)
    assert not refresh_update_helper(root)
    assert (root / 'FPV-Uhyliant-Update.exe').read_bytes() == b'old'
    assert not refresh_update_helper(None)


def test_the_package_carries_the_launcher_and_the_update_helper():
    workflow = (Path(__file__).parents[2] / '.github' / 'workflows' / 'automated-ota.yml').read_text(encoding='utf-8')
    for name in ('FPV-Uhyliant-Launcher', 'FPV-Uhyliant-Update'):
        assert f'Copy-Item dist\\{name}\\* dist\\FPV-Uhyliant\\ -Recurse -Force' in workflow
    assert '--contents-directory _launcher' in workflow and '--contents-directory _update' in workflow
    assert '--onefile' not in workflow, 'one-file builds are what antiviruses guess at'


def test_an_old_launcher_left_aside_is_deleted_at_the_next_start(tmp_path):
    """«Тести 2.0.55»: Defender named FPV-Uhyliant-Launcher.exe.old (the 2.0.54 one-file build) a trojan."""
    root = layout(tmp_path)
    assert refresh_update_helper(root)
    (root / 'FPV-Uhyliant-Launcher.exe.old').write_bytes(b'old one-file')
    (root / '_launcher.old').mkdir()
    refresh_update_helper(root)
    assert not (root / 'FPV-Uhyliant-Launcher.exe.old').exists() and not (root / '_launcher.old').exists()
