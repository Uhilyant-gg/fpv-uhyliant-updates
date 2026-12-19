"""Promoting a build to stable and withdrawing a bad version (tools/release_channels.py), signed end to end."""

import base64, json, sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_channels as rc

KEY = Ed25519PrivateKey.generate()
PUB = KEY.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def sign(manifest):
    out = {k: v for k, v in manifest.items() if k != 'signature'}
    value = base64.b64encode(KEY.sign(rc.canonical(out))).decode('ascii')
    out['signature'] = {'algorithm': 'Ed25519', 'keyId': rc.KEY_ID, 'value': value}
    return out


def build(version, channel='test', **extra):
    name = f'FPV-Uhyliant-v{version}-test-UA-Windows.zip'
    package = {'file': name, 'url': 'https://example.com/' + name, 'sha256': 'a' * 64, 'size': 5}
    return sign({'product': 'FPV-Uhyliant', 'channel': channel, 'version': version, 'package': package, **extra})


def put(path, manifest):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest), encoding='utf-8')


def repo_with(tmp_path, versions, test_head, stable=()):
    for version in versions:
        put(tmp_path / 'releases' / version / 'release.json', build(version))
    put(tmp_path / 'test' / 'release.json', build(test_head))
    for version in stable:
        put(tmp_path / 'releases' / version / 'stable.json', build(version, 'stable'))
    if stable:
        put(tmp_path / 'stable' / 'release.json', build(stable[-1], 'stable'))
    return tmp_path


def sign_prepared(paths):
    for path in paths:
        put(Path(path), sign(rc.read(path)))


def test_a_released_build_becomes_stable_with_the_same_package(tmp_path):
    repo = repo_with(tmp_path, ['2.1.36', '2.1.37'], '2.1.37')
    sign_prepared(rc.cmd_promote(repo, '2.1.36', PUB))
    rc.cmd_seal(repo, PUB)
    stable = rc.read(repo / 'stable' / 'release.json')
    assert stable['channel'] == 'stable' and stable['version'] == '2.1.36' and rc.signed_ok(stable, PUB)
    assert stable['package'] == rc.read(repo / 'releases' / '2.1.36' / 'release.json')['package']
    assert rc.read(repo / 'releases' / '2.1.36' / 'stable.json') == stable, 'kept for a later withdrawal'
    assert rc.read(repo / 'test' / 'release.json')['version'] == '2.1.37', 'the test channel is untouched'


def test_promotion_refuses_an_unknown_an_older_or_a_withdrawn_build(tmp_path):
    repo = repo_with(tmp_path, ['2.1.35', '2.1.36', '2.1.37'], '2.1.37', stable=['2.1.36'])
    with pytest.raises(ValueError):
        rc.cmd_promote(repo, '2.1.99', PUB)
    with pytest.raises(ValueError):
        rc.cmd_promote(repo, '2.1.35', PUB)
    put(repo / 'releases' / '2.1.37' / 'release.json', {**build('2.1.37'), 'version': '2.1.38'})  # tampered
    with pytest.raises(ValueError):
        rc.cmd_promote(repo, '2.1.37', PUB)
    with pytest.raises(ValueError):
        rc.promoted(build('2.1.37'), build('2.1.36', 'stable', withdrawn=['2.1.37']))


def test_a_withdrawn_head_goes_back_to_the_newest_good_build_in_every_channel(tmp_path):
    repo = repo_with(tmp_path, ['2.1.35', '2.1.36', '2.1.37'], '2.1.37', stable=['2.1.35', '2.1.37'])
    sign_prepared(rc.cmd_withdraw(repo, '2.1.37', PUB))
    rc.cmd_seal(repo, PUB)
    test, stable = rc.read(repo / 'test' / 'release.json'), rc.read(repo / 'stable' / 'release.json')
    assert (test['version'], test['channel'], test['withdrawn']) == ('2.1.36', 'test', ['2.1.37'])
    assert (stable['version'], stable['channel'], stable['withdrawn']) == ('2.1.35', 'stable', ['2.1.37'])
    assert rc.signed_ok(test, PUB) and rc.signed_ok(stable, PUB)
    # A second withdrawal keeps the first; a version that is not the head only joins the list.
    sign_prepared(rc.cmd_withdraw(repo, '2.1.30', PUB))
    rc.cmd_seal(repo, PUB)
    test = rc.read(repo / 'test' / 'release.json')
    assert test['version'] == '2.1.36' and test['withdrawn'] == ['2.1.30', '2.1.37']
    with pytest.raises(ValueError):
        rc.cmd_promote(repo, '2.1.37', PUB)


def test_with_no_older_build_the_list_alone_tells_the_stations(tmp_path):
    repo = repo_with(tmp_path, ['2.1.37'], '2.1.37')
    paths = rc.cmd_withdraw(repo, '2.1.37', PUB)
    assert [Path(p).parent.name for p in paths] == ['test'], 'no stable channel yet: nothing to write there'
    prepared = rc.read(paths[0])
    assert prepared['version'] == '2.1.37' and prepared['withdrawn'] == ['2.1.37']


def test_an_unsigned_prepared_manifest_is_never_published(tmp_path):
    repo = repo_with(tmp_path, ['2.1.37'], '2.1.37')
    rc.cmd_promote(repo, '2.1.37', PUB)
    with pytest.raises(ValueError):
        rc.cmd_seal(repo, PUB)
    assert not (repo / 'stable' / 'release.json').exists()


def test_the_station_accepts_what_the_tool_signs(tmp_path):
    """The format stays the station's: the promoted manifest passes updater_engine.verify with the same key."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'app'))
    ue = pytest.importorskip('updater_engine')
    key_file = tmp_path / 'pub.pem'
    key_file.write_bytes(PUB)
    repo = repo_with(tmp_path / 'repo', ['2.1.37'], '2.1.37')
    sign_prepared(rc.cmd_promote(repo, '2.1.37', PUB))
    rc.cmd_seal(repo, PUB)
    original = ue.PUB
    ue.PUB = key_file
    try:
        ue.verify(rc.read(repo / 'stable' / 'release.json'))
    finally:
        ue.PUB = original
