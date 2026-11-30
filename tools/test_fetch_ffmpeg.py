"""The pinned ffmpeg fetch: checksum, what gets unpacked, and the check mode."""

import hashlib
import io
import json
import zipfile

import fetch_ffmpeg


def build_archive():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as bundle:
        bundle.writestr('ffmpeg-build/bin/ffmpeg.exe', b'MZ fake encoder')
        bundle.writestr('ffmpeg-build/bin/ffplay.exe', b'not shipped')
        bundle.writestr('ffmpeg-build/bin/ffprobe.exe', b'not shipped')
        bundle.writestr('ffmpeg-build/LICENSE.txt', b'LGPL text')
    return buffer.getvalue()


class Response:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def opener(payload, seen=None):
    def open_url(url, timeout=0):
        if seen is not None:
            seen.append(url)
        return Response(payload)

    return open_url


def test_download_verifies_the_checksum_and_is_used_once(tmp_path):
    payload = build_archive()
    digest = hashlib.sha256(payload).hexdigest()
    seen = []
    archive = fetch_ffmpeg.download(tmp_path, opener=opener(payload, seen), sha256=digest)
    assert archive.read_bytes() == payload
    assert len(seen) == 1
    again = fetch_ffmpeg.download(tmp_path, opener=opener(b'other', seen), sha256=digest)
    assert again == archive and len(seen) == 1, 'a verified archive is not downloaded again'


def test_download_rejects_a_changed_archive(tmp_path):
    payload = build_archive()
    try:
        fetch_ffmpeg.download(tmp_path, opener=opener(payload), sha256='0' * 64)
    except ValueError as exc:
        assert str(exc) == 'ffmpeg-checksum-mismatch'
    else:
        raise AssertionError('a different archive must be refused')
    assert not (tmp_path / fetch_ffmpeg.FFMPEG_ASSET).exists(), 'nothing half-downloaded is kept'


def test_unpack_takes_ffmpeg_and_its_licence_only(tmp_path):
    archive = tmp_path / 'ffmpeg.zip'
    archive.write_bytes(build_archive())
    executable = fetch_ffmpeg.unpack(archive, tmp_path)
    assert executable == tmp_path / 'bin' / 'ffmpeg.exe'
    assert executable.read_bytes() == b'MZ fake encoder'
    assert (tmp_path / 'LICENSE.txt').read_text(encoding='utf-8') == 'LGPL text'
    assert 'BtbnN/FFmpeg-Builds' in (tmp_path / 'README.txt').read_text(encoding='utf-8').replace('BtbN', 'BtbnN')
    assert not (tmp_path / 'bin' / 'ffplay.exe').exists()
    assert not (tmp_path / 'bin' / 'ffprobe.exe').exists()


def test_unpack_reports_a_archive_without_ffmpeg(tmp_path):
    archive = tmp_path / 'empty.zip'
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('build/LICENSE.txt', b'LGPL')
    try:
        fetch_ffmpeg.unpack(archive, tmp_path)
    except ValueError as exc:
        assert str(exc) == 'ffmpeg-missing-in-archive'
    else:
        raise AssertionError('an archive without ffmpeg must be refused')


def test_ensure_skips_the_download_when_the_binary_is_there(tmp_path):
    (tmp_path / 'bin').mkdir()
    (tmp_path / 'bin' / 'ffmpeg.exe').write_bytes(b'ready')
    seen = []
    path = fetch_ffmpeg.ensure(tmp_path, opener=opener(b'', seen))
    assert path.read_bytes() == b'ready'
    assert seen == []


def test_check_mode_reports_without_downloading(tmp_path, capsys):
    assert fetch_ffmpeg.main(['--dest', str(tmp_path), '--check']) == 2
    assert fetch_ffmpeg.main(['--dest', str(tmp_path), '--check', '--json']) == 2
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload == {'available': False, 'path': ''}
    (tmp_path / 'bin').mkdir()
    (tmp_path / 'bin' / 'ffmpeg.exe').write_bytes(b'ready')
    assert fetch_ffmpeg.main(['--dest', str(tmp_path), '--check']) == 0


def test_write_readme_mentions_the_licence_and_the_source(tmp_path):
    note = fetch_ffmpeg.LICENSE_NOTE
    assert 'LGPL' in note and 'BtbN/FFmpeg-Builds' in note and fetch_ffmpeg.FFMPEG_RELEASE in note
    assert fetch_ffmpeg.FFMPEG_ASSET in fetch_ffmpeg.FFMPEG_URL
    assert len(fetch_ffmpeg.FFMPEG_SHA256) == 64
