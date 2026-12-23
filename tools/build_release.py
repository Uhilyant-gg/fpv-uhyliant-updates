import argparse, hashlib, json, shutil
from pathlib import Path

import release_channels as rc
from release_policy import VERSION_RE, validate_min_version


def sha256(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


ap = argparse.ArgumentParser()
ap.add_argument('--channel', choices=['test', 'stable', 'development'], required=True)
ap.add_argument('--version', required=True)
ap.add_argument('--build', type=int, required=True)
ap.add_argument('--package', required=True)
ap.add_argument('--base-url', required=True)
ap.add_argument('--notes', nargs='*', default=[])
ap.add_argument('--no-copy', action='store_true')
# Stations older than this must update before flying (owner, 2026-12-03); signed with the manifest.
ap.add_argument('--min-version', default='')
# A checkout of the public releases repository: the manifest carries its withdrawn list on (audit 2.1.48, R2).
ap.add_argument('--releases-repo', default='')
ap.add_argument('--public-key', default=str(rc.PUBLIC_KEY))
a = ap.parse_args()
if not VERSION_RE.fullmatch(a.version):
    raise SystemExit('invalid release version')
try:
    validate_min_version(a.min_version, a.version)
    withdrawn = rc.known_withdrawn(a.releases_repo, Path(a.public_key).read_bytes()) if a.releases_repo else set()
    if a.version in withdrawn:
        raise ValueError(f'{a.version} is withdrawn: it is never published again')
except ValueError as error:
    raise SystemExit(str(error)) from None
root = Path(__file__).resolve().parents[1]
ch = root / a.channel
pkg = Path(a.package)
if not pkg.is_file():
    raise SystemExit('package not found')
dest = ch / 'packages' / pkg.name
if not a.no_copy:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(pkg, dest)
obj = {
    'product': 'FPV-Uhyliant',
    'channel': a.channel,
    'version': a.version,
    'build': a.build,
    'mandatory': bool(a.min_version),
    'minVersion': a.min_version,
    'minimumUpdaterVersion': '1.5.0',
    'package': {
        'file': pkg.name,
        'url': a.base_url.rstrip('/') + '/' + pkg.name,
        'sha256': sha256(pkg),
        'size': pkg.stat().st_size,
    },
    'releaseNotes': a.notes,
}
if withdrawn:
    obj['withdrawn'] = sorted(withdrawn, key=rc.key)
out = ch / 'release.unsigned.json'
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding='utf-8')
print(out)
