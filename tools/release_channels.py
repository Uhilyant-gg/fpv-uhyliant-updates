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
    release-check --version X --source-sha S   the release pipeline: may X of commit S be published (or published again
                           after a run that failed half way)?

The withdrawn versions are kept in ``releases/withdrawn.json`` of the releases repository: a new release writes a fresh
manifest, so the channel manifests alone would forget them (audit 2.1.48, R2). The release, the withdrawal and the
promotion all read the file together with every signed list.
"""

import argparse, base64, json, re, subprocess, sys
from pathlib import Path

VERSION_RE = re.compile(r'^\d+\.\d+\.\d+$')
CHANNELS = ('test', 'stable')
KEY_ID = 'fpv-uhyliant-production-v1'
# Which file of releases/<version>/ is the signed manifest of that version in the channel.
HISTORY = {'test': 'release.json', 'stable': 'stable.json'}
WITHDRAWN_FILE = Path('releases') / 'withdrawn.json'
PUBLIC_KEY = Path(__file__).resolve().parents[1] / 'test' / 'release-public-key.pem'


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


def after_withdrawal(head, history, version, known=()):
    """The channel's unsigned manifest once ``version`` is withdrawn.

    head = the channel's manifest now; history = {version: manifest} of the builds this channel had. The channel
    keeps its build unless that is a withdrawn one: then it goes back to the newest good build of its history; with
    none, it keeps the build and only the list tells the stations not to take it."""
    withdrawn = withdrawn_of(head) | set(known) | {version}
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


def listed_withdrawn(repo):
    """The list file of the releases repository; empty when there is none yet, ValueError when it cannot be read (a
    broken list never counts as «nothing withdrawn»)."""
    path = Path(repo) / WITHDRAWN_FILE
    if not path.is_file():
        return set()
    data = read(path)
    listed = data.get('withdrawn') if isinstance(data, dict) else None
    if not isinstance(listed, list) or not all(isinstance(v, str) and VERSION_RE.fullmatch(v) for v in listed):
        raise ValueError(f'{WITHDRAWN_FILE.as_posix()} of the releases repository is not a list of versions')
    return set(listed)


def known_withdrawn(repo, public_pem):
    """Every version ever withdrawn: the list file and the signed lists of the channels and of their histories."""
    out = listed_withdrawn(repo)
    for channel in CHANNELS:
        out |= withdrawn_of(signed_manifest(Path(repo) / channel / 'release.json', public_pem, channel))
        for manifest in channel_history(repo, channel, public_pem).values():
            out |= withdrawn_of(manifest)
    return out


def tag_state(source_repo, version, source_sha):
    """'absent' = no tag vX.Y.Z yet, 'same' = it is there on this very commit; ValueError when it is on another one."""
    done = subprocess.run(
        ['git', '-C', str(source_repo), 'rev-parse', '-q', '--verify', f'refs/tags/v{version}^{{commit}}'],
        capture_output=True,
        text=True,
    )
    if done.returncode:
        return 'absent'
    if done.stdout.strip() != source_sha:
        raise ValueError(f'the tag v{version} is on another commit ({done.stdout.strip()[:12]}): use the next version')
    return 'same'


def release_check(repo, version, channel, public_pem, source_repo, source_sha):
    """May the release publish this version? Returns the tag's state; ValueError with the reason when it may not."""
    if not VERSION_RE.fullmatch(version or ''):
        raise ValueError('invalid release version')
    if version in known_withdrawn(repo, public_pem):
        raise ValueError(f'{version} is withdrawn: it is never published again, use the next version')
    if (Path(repo) / 'releases' / version / 'release.json').is_file():
        raise ValueError(f'{version} is already published in the releases repository: use the next version')
    if channel in CHANNELS:
        head = signed_manifest(Path(repo) / channel / 'release.json', public_pem, channel)
        if head and key(version) <= key(head['version']):
            raise ValueError(f"{version} is older than (or is) the {head['version']} the {channel} channel offers")
    return tag_state(source_repo, version, source_sha)


def cmd_promote(repo, version, public_pem):
    source = signed_manifest(Path(repo) / 'releases' / version / 'release.json', public_pem)
    if source is None or source['version'] != version:
        raise ValueError(f'no signed release {version} in the releases repository')
    head = signed_manifest(Path(repo) / 'stable' / 'release.json', public_pem, 'stable')
    test_head = signed_manifest(Path(repo) / 'test' / 'release.json', public_pem, 'test')
    withdrawn = withdrawn_of(test_head) | known_withdrawn(repo, public_pem)
    return [write_unsigned(repo, 'stable', promoted(source, head, withdrawn))]


def cmd_withdraw(repo, version, public_pem):
    if not VERSION_RE.fullmatch(version or ''):
        raise ValueError('invalid release version')
    known = known_withdrawn(repo, public_pem) | {version}
    written = []
    for channel in CHANNELS:
        head = signed_manifest(Path(repo) / channel / 'release.json', public_pem, channel)
        if head is None:
            continue  # the channel has no build yet
        history = channel_history(repo, channel, public_pem)
        written.append(write_unsigned(repo, channel, after_withdrawal(head, history, version, known)))
    if not written:
        raise ValueError('no signed channel manifest to update')
    kept = Path(repo) / WITHDRAWN_FILE
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps({'withdrawn': sorted(known, key=key)}, indent=2) + '\n', encoding='utf-8')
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
    ap.add_argument('command', choices=['promote', 'withdraw', 'seal', 'release-check'])
    ap.add_argument('--repo', required=True)
    ap.add_argument('--version', default='')
    ap.add_argument('--public-key', default=str(PUBLIC_KEY))
    # release-check only.
    ap.add_argument('--channel', default='test')
    ap.add_argument('--source-repo', default='.')
    ap.add_argument('--source-sha', default='')
    a = ap.parse_args(argv)
    public_pem = Path(a.public_key).read_bytes()
    try:
        if a.command == 'release-check':
            tag = release_check(a.repo, a.version, a.channel, public_pem, a.source_repo, a.source_sha)
            print(f'{a.version} may be published; tag v{a.version}: {tag}')
            return 0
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
