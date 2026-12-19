"""Pure validation helpers for the release pipeline."""

import hashlib, re
from pathlib import Path

VERSION_RE = re.compile(r'^\d+\.\d+\.\d+$')
CHANNELS = {'test', 'stable', 'development'}


def validate_release_inputs(version, channel, prerelease):
    if not VERSION_RE.fullmatch(version or ''):
        raise ValueError('invalid release version')
    if channel not in CHANNELS:
        raise ValueError('invalid release channel')
    if channel != 'stable' and not prerelease:
        raise ValueError('non-stable channels must be prerelease')
    return True


def _key(version):
    return tuple(int(x) for x in version.split('.'))


def validate_min_version(min_version, version):
    """The signed minimum a station may fly with: empty (none) or a version no higher than this release."""
    if not min_version:
        return True
    if not VERSION_RE.fullmatch(min_version) or not VERSION_RE.fullmatch(version or ''):
        raise ValueError('invalid minimum version')
    if _key(min_version) > _key(version):
        raise ValueError('minimum version above the release version')
    return True


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def verify_sha256(path, expected):
    expected = (expected or '').strip().lower()
    return bool(re.fullmatch(r'[0-9a-f]{64}', expected)) and sha256_file(path) == expected


# --- E13: the release needs a green verify.yml of its own commit (tools/release_gate.py) -------------------------------
# A release commit changes only these files (the version, «Що нового», the camera firmware pin). Its verify runs only the
# light job (ruff, the version/changelog/pin tests, tools/check_release_pin.py with the agent's md5, project_doctor)
# when its parent - everything else in it, byte for byte - already passed the full verify.
RELEASE_ONLY_FILES = frozenset(
    {'VERSION.json', 'src/app/version.py', 'src/app/changelog.json', 'src/app/firmware_pin.py'}
)
LIGHT_JOB = 'release-light'
GATE_EVENTS = frozenset({'push', 'workflow_dispatch', 'schedule'})  # main's own runs; a PR's run checks another commit


def on_main(compare_status):
    """The release commit must be main's own: GitHub's compare ``main...SHA`` says «identical» (SHA is main's head) or
    «behind» (SHA is an ancestor of main). «ahead» / «diverged» = a branch commit; anything else = unknown = refused."""
    return compare_status in ('identical', 'behind')


def release_only(paths):
    """True when the diff touches nothing but the release files (an empty diff is not a release)."""
    paths = [p.strip().replace('\\', '/') for p in paths if p and p.strip()]
    return bool(paths) and all(p in RELEASE_ONLY_FILES for p in paths)


def verify_kind(conclusion, jobs):
    """One verify.yml run: 'full' (green, every check ran), 'light' (green, only the release job) or '' (not green).

    ``jobs`` = {job name: conclusion}. A run from before the light job existed has no such job: it is full."""
    if conclusion != 'success':
        return ''
    return 'light' if jobs.get(LIGHT_JOB) == 'success' else 'full'


def _pending(runs):
    return [r for r in runs if r.get('status') != 'completed']


def base_state(runs):
    """Has this main commit a green FULL verify? 'yes', 'wait' (one is still running) or 'no'."""
    runs = [r for r in runs if r.get('event') in GATE_EVENTS]
    if any(r.get('kind') == 'full' for r in runs):
        return 'yes'
    return 'wait' if _pending(runs) else 'no'


def gate(sha_runs, parent_runs, diff_paths):
    """E13 for the release commit: ('ok' | 'wait' | 'fail', reason in English for the log).

    ok   = a green full verify on the commit itself, or
           the commit changes only the release files AND its parent has a green full verify AND the light job is green
           on the commit.
    wait = a run that could still make it ok has not finished.
    Each run: {'event', 'status', 'kind'} (kind from verify_kind)."""
    sha = [r for r in sha_runs if r.get('event') in GATE_EVENTS]
    parent = [r for r in parent_runs if r.get('event') in GATE_EVENTS]
    if any(r.get('kind') == 'full' for r in sha):
        return 'ok', 'full verify.yml is green on the release commit'
    light_path = release_only(diff_paths)
    if light_path and any(r.get('kind') == 'light' for r in sha) and any(r.get('kind') == 'full' for r in parent):
        return 'ok', 'release-only commit: light job green on it, full verify.yml green on its parent'
    if _pending(sha) or (light_path and _pending(parent)):
        return 'wait', 'verify.yml still running'
    if not light_path and any(r.get('kind') == 'light' for r in sha):
        return 'fail', 'only the light job ran, but the commit changes more than the release files'
    if light_path and any(r.get('kind') == 'light' for r in sha):
        return 'fail', "the parent commit has no green full verify.yml"
    return 'fail', 'no green verify.yml run for the release commit'
