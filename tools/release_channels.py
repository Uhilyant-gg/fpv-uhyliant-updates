"""Promote a tested build to the stable channel and withdraw a bad version (project audit 2.1.37, 2026-12-19).

Works on a checkout of the public releases repository (``--repo``), where the stations read
``<channel>/release.json``. Every release leaves its signed manifest in ``releases/<version>/release.json``; a promoted
one also ``releases/<version>/stable.json``. The commands only prepare ``<channel>/release.unsigned.json``; the workflow
(.github/workflows/release-channel.yml) signs it with the release key, then ``seal`` checks the signature and puts it
in place. The manifest format and the key do not change: «withdrawn» is one more signed field, older stations ignore it.

    promote  --version X   the build X (already released to test) becomes the stable one, the same package
    withdraw --version X   X goes to the signed «withdrawn» list of every channel; a channel that offered X goes back
                           to its newest good version
    seal                   after signing: verify and move release.unsigned.json -> release.json
"""

import argparse, base64, json, re, sys
from pathlib import Path

VERSION_RE = re.compile(r'^\d+\.\d+\.\d+$')
CHANNELS = ('test', 'stable')
KEY_ID = 'fpv-uhyliant-production-v1'
# Which file of releases/<version>/ is the signed manifest of that version in the channel.
HISTORY = {'test': 'release.json', 'stable': 'stable.json'}


def key(version):
    return tuple(int(x) for x in version.split('.'))


def canonical(manifest):
    unsigned = dict(manifest)
    unsigned.pop('signature', None)
    return json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def signed_ok(manifest, public_pem):
    """True when the manifest carries a valid signature of the release key."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import serialization

    try:
        signature = manifest['signature']
        if signature.get('algorithm') != 'Ed25519' or signature.get('keyId') != KEY_ID:
            return False
        public = serialization.load_pem_public_key(public_pem)
        public.verify(base64.b64decode(signature['value'], validate=True), canonical(manifest))
        return True
    except (InvalidSignature, ValueError, KeyError, TypeError, AttributeError):
        return False


def withdrawn_of(manifest):
    listed = (manifest or {}).get('withdrawn') or []
    return {v for v in listed if isinstance(v, str) and VERSION_RE.fullmatch(v)}


def rechannel(manifest, channel, withdrawn=()):
    """The same build as an unsigned manifest of the channel, carrying the withdrawn list."""
    out = {k: v for k, v in manifest.items() if k not in ('signature', 'withdrawn')}
    out['channel'] = channel
    if withdrawn:
        out['withdrawn'] = sorted(set(withdrawn), key=key)
    return out


def promoted(manifest, stable_head=None, withdrawn=()):
    """The unsigned stable manifest for a released build; ValueError when it may not be promoted."""
    version = manifest.get('version') or ''
    if not VERSION_RE.fullmatch(version):
        raise ValueError('invalid release version')
    withdrawn = set(withdrawn) | withdrawn_of(stable_head)
    if version in withdrawn:
        raise ValueError(f'{version} is withdrawn: it cannot become stable')
    if stable_head and key(version) < key(stable_head['version']):
        raise ValueError(f"{version} is older than the stable {stable_head['version']}")
    return rechannel(manifest, 'stable', withdrawn)


def after_withdrawal(head, history, version):
    """The channel's unsigned manifest once ``version`` is withdrawn.

    head = the channel's manifest now; history = {version: manifest} of the builds this channel had. The channel
    keeps its build unless that is a withdrawn one: then it goes back to the newest good build of its history; with
    none, it keeps the build and only the list tells the stations not to take it."""
    withdrawn = withdrawn_of(head) | {version}
    build = head
    if head['version'] in withdrawn:
        good = [v for v in history if v not in withdrawn and key(v) < key(head['version'])]
        if good:
            build = history[max(good, key=key)]
    return rechannel(build, head['channel'], withdrawn)


# --- files -----------------------------------------------------------------------------------------------------------


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_unsigned(repo, channel, manifest):
    out = Path(repo) / channel / 'release.unsigned.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return out


def signed_manifest(path, public_pem, channel=None):
    """A manifest file with a valid signature (and of the channel), else None."""
    try:
        manifest = read(path)
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict) or not signed_ok(manifest, public_pem):
        return None
    if not VERSION_RE.fullmatch(str(manifest.get('version') or '')):
        return None
    return manifest if channel is None or manifest.get('channel') == channel else None


def channel_history(repo, channel, public_pem):
    found = {}
    for path in sorted((Path(repo) / 'releases').glob('*/' + HISTORY[channel])):
        manifest = signed_manifest(path, public_pem)
        if manifest and manifest['version'] == path.parent.name:
            found[manifest['version']] = manifest
    return found


def cmd_promote(repo, version, public_pem):
    source = signed_manifest(Path(repo) / 'releases' / version / 'release.json', public_pem)
    if source is None or source['version'] != version:
        raise ValueError(f'no signed release {version} in the releases repository')
    head = signed_manifest(Path(repo) / 'stable' / 'release.json', public_pem, 'stable')
    test_head = signed_manifest(Path(repo) / 'test' / 'release.json', public_pem, 'test')
    return [write_unsigned(repo, 'stable', promoted(source, head, withdrawn_of(test_head)))]


def cmd_withdraw(repo, version, public_pem):
    if not VERSION_RE.fullmatch(version or ''):
        raise ValueError('invalid release version')
    written = []
    for channel in CHANNELS:
        head = signed_manifest(Path(repo) / channel / 'release.json', public_pem, channel)
        if head is None:
            continue  # the channel has no build yet
        history = channel_history(repo, channel, public_pem)
        written.append(write_unsigned(repo, channel, after_withdrawal(head, history, version)))
    if not written:
        raise ValueError('no signed channel manifest to update')
    return written


def cmd_seal(repo, public_pem):
    """After signing: every prepared manifest must verify; it replaces the channel's one and joins the history."""
    sealed = []
    for channel in CHANNELS:
        prepared = Path(repo) / channel / 'release.unsigned.json'
        if not prepared.is_file():
            continue
        manifest = signed_manifest(prepared, public_pem, channel)
        if manifest is None:
            raise ValueError(f'{channel}: the prepared manifest is not correctly signed')
        target = Path(repo) / channel / 'release.json'
        prepared.replace(target)
        if channel == 'stable':
            kept = Path(repo) / 'releases' / manifest['version'] / 'stable.json'
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(target.read_text(encoding='utf-8'), encoding='utf-8')
        sealed.append(target)
        print(f"{channel}: {manifest['version']} withdrawn={sorted(withdrawn_of(manifest), key=key)}")
    if not sealed:
        raise ValueError('nothing was prepared')
    return sealed


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('command', choices=['promote', 'withdraw', 'seal'])
    ap.add_argument('--repo', required=True)
    ap.add_argument('--version', default='')
    ap.add_argument(
        '--public-key', default=str(Path(__file__).resolve().parents[1] / 'test' / 'release-public-key.pem')
    )
    a = ap.parse_args(argv)
    public_pem = Path(a.public_key).read_bytes()
    try:
        if a.command == 'promote':
            paths = cmd_promote(a.repo, a.version, public_pem)
        elif a.command == 'withdraw':
            paths = cmd_withdraw(a.repo, a.version, public_pem)
        else:
            paths = cmd_seal(a.repo, public_pem)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    for path in paths:
        print(path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
