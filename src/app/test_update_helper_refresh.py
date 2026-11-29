from updater_engine import refresh_update_helper


def layout(tmp_path, installed=b'old helper', shipped=b'new helper'):
    (tmp_path / 'app' / 'current').mkdir(parents=True)
    (tmp_path / 'FPV-Uhyliant-Update.exe').write_bytes(installed)
    if shipped is not None:
        (tmp_path / 'app' / 'current' / 'FPV-Uhyliant-Update.exe').write_bytes(shipped)
    return tmp_path


def test_the_helper_shipped_with_this_version_replaces_the_installed_one(tmp_path):
    root = layout(tmp_path)
    assert refresh_update_helper(root)
    assert (root / 'FPV-Uhyliant-Update.exe').read_bytes() == b'new helper'
    assert not (root / 'FPV-Uhyliant-Update.exe.new').exists()
    assert not refresh_update_helper(root), 'nothing to do the second time'


def test_nothing_happens_without_a_shipped_helper_or_install_root(tmp_path):
    root = layout(tmp_path, shipped=None)
    assert not refresh_update_helper(root)
    assert (root / 'FPV-Uhyliant-Update.exe').read_bytes() == b'old helper'
    assert not refresh_update_helper(None)


def test_the_package_carries_the_update_helper():
    from pathlib import Path

    workflow = (Path(__file__).parents[2] / '.github' / 'workflows' / 'automated-ota.yml').read_text(encoding='utf-8')
    assert 'Copy-Item dist' + chr(92) + 'FPV-Uhyliant-Update.exe dist' + chr(92) + 'FPV-Uhyliant' + chr(92) in workflow
