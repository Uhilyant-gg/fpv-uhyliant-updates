"""What a release may publish (tools/release_channels.py release-check, tools/build_release.py): a withdrawn version
never comes back, and a release that failed half way can be run again (audit 2.1.48, R1 and R2). Fake repositories and
a throw-away key."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import release_channels as rc
from test_release_channels import PUB, build, put, repo_with, sign_prepared

TOOLS = Path(__file__).resolve().parent


def release(repo, version, tmp_path, key_file):
    """What the pipeline does for a new version: build_release.py with the releases repository, sign, publish."""
    work = tmp_path / f'work-{version}'
    (work / 'tools').mkdir(parents=True)
    for name in ('build_release.py', 'release_policy.py', 'release_channels.py'):
        shutil.copy2(TOOLS / name, work / 'tools' / name)
    package = work / f'FPV-Uhyliant-v{version}-test-UA-Windows.zip'
    package.write_bytes(b'zip ' + version.encode())
    command = [sys.executable, str(work / 'tools' / 'build_release.py'), '--channel', 'test', '--version', version]
    command += ['--build', version.replace('.', ''), '--package', str(package), '--base-url', 'https://example.com/r']
    command += ['--releases-repo', str(repo), '--public-key', str(key_file), '--no-copy']
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        raise ValueError(done.stderr)
    manifest = rc.read(work / 'test' / 'release.unsigned.json')
    sign_prepared([put_and_return(repo / 'test' / 'release.json', manifest)])
    put(repo / 'releases' / version / 'release.json', rc.read(repo / 'test' / 'release.json'))
    return rc.read(repo / 'test' / 'release.json')


def put_and_return(path, manifest):
    put(path, manifest)
    return path


def withdraw(repo, version):
    sign_prepared(rc.cmd_withdraw(repo, version, PUB))
    rc.cmd_seal(repo, PUB)


@pytest.fixture
def key_file(tmp_path):
    path = tmp_path / 'pub.pem'
    path.write_bytes(PUB)
    return path


def test_the_withdrawn_list_survives_the_next_release(tmp_path, key_file):
    repo = repo_with(tmp_path / 'repo', ['2.1.47', '2.1.48'], '2.1.48')
    withdraw(repo, '2.1.48')
    after = release(repo, '2.1.49', tmp_path, key_file)
    assert after['withdrawn'] == ['2.1.48'] and rc.signed_ok(after, PUB)
    withdraw(repo, '2.1.49')
    head = rc.read(repo / 'test' / 'release.json')
    assert head['version'] == '2.1.47' and head['withdrawn'] == ['2.1.48', '2.1.49']
    with pytest.raises(ValueError, match='withdrawn'):
        rc.cmd_promote(repo, '2.1.48', PUB)


def test_the_list_is_a_file_of_the_releases_repository_that_every_command_reads(tmp_path, key_file):
    repo = repo_with(tmp_path / 'repo', ['2.1.47', '2.1.48'], '2.1.48')
    withdraw(repo, '2.1.48')
    assert rc.read(repo / 'releases' / 'withdrawn.json') == {'withdrawn': ['2.1.48']}
    # Even when the channel manifests lost it (a release of an older pipeline), the file still holds.
    put(repo / 'test' / 'release.json', build('2.1.47'))
    assert rc.known_withdrawn(repo, PUB) == {'2.1.48'}
    with pytest.raises(ValueError, match='withdrawn'):
        rc.cmd_promote(repo, '2.1.48', PUB)
    with pytest.raises(ValueError, match='withdrawn'):
        release(repo, '2.1.48', tmp_path, key_file)


def test_a_broken_list_stops_everything_instead_of_counting_as_empty(tmp_path):
    repo = repo_with(tmp_path, ['2.1.48'], '2.1.48')
    for text in ('{', '[]', '{"withdrawn": "2.1.48"}', '{"withdrawn": ["x"]}'):
        (repo / 'releases' / 'withdrawn.json').write_text(text, encoding='utf-8')
        with pytest.raises(ValueError):
            rc.known_withdrawn(repo, PUB)


def test_a_release_with_nothing_withdrawn_is_the_same_manifest_as_before(tmp_path, key_file):
    repo = repo_with(tmp_path / 'repo', ['2.1.48'], '2.1.48')
    assert 'withdrawn' not in release(repo, '2.1.49', tmp_path, key_file)


def git(cwd, *args):
    done = subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


@pytest.fixture
def source(tmp_path):
    """A source repository with two commits: (path, first, second)."""
    path = tmp_path / 'source'
    path.mkdir()
    git(path, 'init', '-q')
    git(path, 'commit', '-q', '--allow-empty', '-m', '1')
    first = git(path, 'rev-parse', 'HEAD')
    git(path, 'commit', '-q', '--allow-empty', '-m', '2')
    return path, first, git(path, 'rev-parse', 'HEAD')


def check(repo, version, source, sha):
    return rc.release_check(repo, version, 'test', PUB, source, sha)


def test_a_new_version_may_be_published(tmp_path, source):
    path, _first, head = source
    repo = repo_with(tmp_path / 'repo', ['2.1.48'], '2.1.48')
    assert check(repo, '2.1.49', path, head) == 'absent'


def test_a_release_that_failed_after_its_tag_can_be_run_again(tmp_path, source):
    path, first, head = source
    repo = repo_with(tmp_path / 'repo', ['2.1.48'], '2.1.48')
    git(path, 'tag', '-a', 'v2.1.49', '-m', 'x', head)
    assert check(repo, '2.1.49', path, head) == 'same'
    with pytest.raises(ValueError, match='another commit'):
        check(repo, '2.1.49', path, first)


def test_a_published_version_is_never_published_again(tmp_path, source):
    path, _first, head = source
    repo = repo_with(tmp_path / 'repo', ['2.1.47', '2.1.48'], '2.1.48')
    git(path, 'tag', '-a', 'v2.1.48', '-m', 'x', head)
    with pytest.raises(ValueError, match='already published'):
        check(repo, '2.1.48', path, head)


def test_a_release_never_moves_a_channel_back(tmp_path, source):
    path, _first, head = source
    repo = repo_with(tmp_path / 'repo', ['2.1.50'], '2.1.50')
    with pytest.raises(ValueError, match='older'):
        check(repo, '2.1.49', path, head)


def test_the_command_line_refuses_with_a_reason(tmp_path, source, key_file):
    path, _first, head = source
    repo = repo_with(tmp_path / 'repo', ['2.1.48'], '2.1.48')
    command = [sys.executable, str(TOOLS / 'release_channels.py'), 'release-check', '--repo', str(repo)]
    command += ['--source-repo', str(path), '--source-sha', head, '--public-key', str(key_file), '--version']
    good = subprocess.run([*command, '2.1.49'], capture_output=True, text=True)
    bad = subprocess.run([*command, '2.1.48'], capture_output=True, text=True)
    assert good.returncode == 0 and 'absent' in good.stdout
    assert bad.returncode != 0 and 'already published' in bad.stderr


def test_the_station_accepts_a_release_that_carries_the_list(tmp_path, key_file):
    sys.path.insert(0, str(TOOLS.parent / 'src' / 'app'))
    ue = pytest.importorskip('updater_engine')
    repo = repo_with(tmp_path / 'repo', ['2.1.47', '2.1.48'], '2.1.48')
    withdraw(repo, '2.1.48')
    manifest = release(repo, '2.1.49', tmp_path, key_file)
    original = ue.PUB
    ue.PUB = key_file
    try:
        ue.verify(manifest)
    finally:
        ue.PUB = original
    assert json.dumps(manifest)
