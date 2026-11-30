"""Fetch the ffmpeg build that ships with the station.

The station carries ffmpeg only to encode the composed flight picture for a broadcast. The build is
an LGPL one (no GPL codecs: H.264 through Media Foundation or OpenH264), taken from the BtbN
FFmpeg-Builds project and pinned here by release tag and SHA-256, so every package is built from
exactly the same file. Nothing is fetched at run time.

Usage:
    python tools/fetch_ffmpeg.py            # download (once) and unpack next to the repository
    python tools/fetch_ffmpeg.py --check    # print the usable path, or exit 2
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

FFMPEG_RELEASE = 'autobuild-2026-11-30-12-45'
FFMPEG_ASSET = 'ffmpeg-N-129410-g7deb6639f9-win64-lgpl.zip'
FFMPEG_SHA256 = 'b63089a6e0f4f5d15f5e7f84b230277dedbe1d5db23f0ab0b21200589ce58237'
FFMPEG_URL = f'https://github.com/BtbN/FFmpeg-Builds/releases/download/{FFMPEG_RELEASE}/{FFMPEG_ASSET}'
LICENSE_NOTE = (
    'This folder holds the ffmpeg build shipped with FPV Uhyliant (LGPL, no GPL codecs), '
    f'taken from https://github.com/BtbN/FFmpeg-Builds ({FFMPEG_RELEASE}). '
    'The licence text is LICENSE.txt; the exact source is the upstream FFmpeg release for that build.'
)
DEFAULT_DEST = Path(__file__).resolve().parent.parent / 'third_party' / 'ffmpeg'


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def download(dest_dir, opener=urllib.request.urlopen, url=FFMPEG_URL, sha256=FFMPEG_SHA256):
    """Download the pinned archive once; returns the archive path (verifies the checksum)."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    archive = dest_dir / FFMPEG_ASSET
    if archive.is_file() and sha256_of(archive) == sha256:
        return archive
    with opener(url, timeout=120) as response:
        payload = response.read()
    if hashlib.sha256(payload).hexdigest() != sha256:
        raise ValueError('ffmpeg-checksum-mismatch')
    archive.write_bytes(payload)
    return archive


def unpack(archive, dest_dir):
    """Take only ffmpeg.exe and its licence out of the archive; returns the executable path."""
    dest_dir = Path(dest_dir)
    bin_dir = dest_dir / 'bin'
    bin_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        for name in bundle.namelist():
            lower = name.lower()
            if lower.endswith('/bin/ffmpeg.exe'):
                (bin_dir / 'ffmpeg.exe').write_bytes(bundle.read(name))
            elif lower.endswith('/license.txt'):
                (dest_dir / 'LICENSE.txt').write_bytes(bundle.read(name))
    (dest_dir / 'README.txt').write_text(LICENSE_NOTE + '\n', encoding='utf-8')
    executable = bin_dir / 'ffmpeg.exe'
    if not executable.is_file():
        raise ValueError('ffmpeg-missing-in-archive')
    return executable


def ensure(dest_dir=DEFAULT_DEST, opener=urllib.request.urlopen):
    """The shipped ffmpeg.exe, downloaded and unpacked when it is not there yet."""
    dest_dir = Path(dest_dir)
    executable = dest_dir / 'bin' / 'ffmpeg.exe'
    if executable.is_file():
        return executable
    return unpack(download(dest_dir, opener=opener), dest_dir)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Fetch the pinned ffmpeg build for the station package.')
    parser.add_argument('--dest', default=str(DEFAULT_DEST))
    parser.add_argument('--check', action='store_true', help='only report the path; no download')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    dest_dir = Path(args.dest)
    executable = dest_dir / 'bin' / 'ffmpeg.exe'
    if args.check:
        result = {'available': executable.is_file(), 'path': str(executable) if executable.is_file() else ''}
        print(json.dumps(result, ensure_ascii=False) if args.json else result['path'])
        return 0 if result['available'] else 2
    try:
        path = ensure(dest_dir)
    except (OSError, ValueError) as exc:
        reason = str(exc) or 'ffmpeg-unavailable'
        print(json.dumps({'available': False, 'error': reason}) if args.json else f'ffmpeg недоступний: {reason}')
        return 1
    print(json.dumps({'available': True, 'path': str(path)}) if args.json else str(path))
    return 0


if __name__ == '__main__':
    sys.exit(main())
