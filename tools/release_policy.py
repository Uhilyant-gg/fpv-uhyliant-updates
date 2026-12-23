"""Pure validation helpers for the release pipeline."""

import ast, hashlib, re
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
# Two kinds of change need only the light job of verify.yml (ruff, the version/changelog/pin tests, project_doctor and,
# with a release file, tools/check_release_pin.py with the agent's md5), when the code under them - everything else in
# the commit, byte for byte - already passed the full verify:
#  - the release files: the version, «Що нового», the camera firmware pin;
#  - the notes: text and pictures under docs/ and CLAUDE.md. Nothing that is tested or shipped reads them: every job of
#    the full matrix deletes them before it starts (verify.yml), so a test that began to need one would fail there.
RELEASE_ONLY_FILES = frozenset(
    {'VERSION.json', 'src/app/version.py', 'src/app/changelog.json', 'src/app/firmware_pin.py'}
)
NOTES_FOLDER = 'docs/'
NOTES_FILE = 'CLAUDE.md'
NOTES_TYPES = ('.md', '.png', '.jpg', '.jpeg', '.webp')  # never a script, a page or data: those are code
# Release files that are Python: light only while nothing but their literal values changed (audit 2.1.48, R8).
RELEASE_CODE_FILES = frozenset({'src/app/version.py', 'src/app/firmware_pin.py'})
CODE_CHANGED = ' (code changed)'  # release_gate.changed adds such a path for them: never a release file, never a note
LIGHT_JOB = 'release-light'
GATE_EVENTS = frozenset({'push', 'workflow_dispatch', 'schedule'})  # main's own runs; a PR's run checks another commit


def on_main(compare_status):
    """The release commit must be main's own: GitHub's compare ``main...SHA`` says «identical» (SHA is main's head) or
    «behind» (SHA is an ancestor of main). «ahead» / «diverged» = a branch commit; anything else = unknown = refused."""
    return compare_status in ('identical', 'behind')


def _clean(paths):
    return [p.strip().replace('\\', '/') for p in paths if p and p.strip()]


def is_note(path):
    """The project's notes: CLAUDE.md, and the text and pictures under docs/."""
    if path == NOTES_FILE:
        return True
    return path.startswith(NOTES_FOLDER) and path.lower().endswith(NOTES_TYPES) and '..' not in path.split('/')


def light_only(paths):
    """True when the diff touches nothing but the release files and the notes (an empty diff proves nothing)."""
    paths = _clean(paths)
    return bool(paths) and all(p in RELEASE_ONLY_FILES or is_note(p) for p in paths)


def _skeleton(source):
    """A module with the values of its module-level assignments blanked (their types stay); comments are not in it."""
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            for part in ast.walk(node.value):
                if isinstance(part, ast.Constant):
                    part.value = type(part.value).__name__
    return ast.dump(tree)


def literals_only(old, new):
    """True when two versions of a release file differ only in assigned literal values and comments. Unreadable = no."""
    try:
        return _skeleton(old) == _skeleton(new)
    except (SyntaxError, ValueError):
        return False


def touches_release(paths):
    """The camera firmware pin is checked then. Not for notes alone: between releases the agent is rightly ahead of it."""
    return any(p in RELEASE_ONLY_FILES for p in _clean(paths))


def verify_kind(conclusion, jobs):
    """One verify.yml run: 'full' (green, every check ran), 'light' (green, only the release job) or '' (not green).

    ``jobs`` = {job name: conclusion}. A run from before the light job existed has no such job: it is full."""
    if conclusion != 'success':
        return ''
    return 'light' if jobs.get(LIGHT_JOB) == 'success' else 'full'


RED = frozenset({'failure', 'timed_out', 'startup_failure'})  # cancelled and skipped are not a verdict


def _pending(runs):
    return [r for r in runs if r.get('status') != 'completed']


def _red(runs):
    return any(r.get('status') == 'completed' and r.get('conclusion') in RED for r in runs)


def base_state(runs):
    """This main commit's verify: 'red' (any completed red run), 'yes' (a green FULL one), 'light' (a green light one),
    'wait' (still running), 'no'."""
    runs = [r for r in runs if r.get('event') in GATE_EVENTS]
    if _red(runs):
        return 'red'
    kinds = {r.get('kind') for r in runs}
    if 'full' in kinds:
        return 'yes'
    if _pending(runs):
        return 'wait'
    return 'light' if 'light' in kinds else 'no'


def light_base(under):
    """Is the code of a commit already fully verified? ``under`` = the commits under it, nearest first, each as (the diff
    from it to the commit, its runs). 'yes': down to one with a green full verify there are only green light ones, and
    the WHOLE diff from it is light. 'wait': a run on that way is not finished. 'code': something else changed on that
    way. 'no': no such commit. 'red': a run of one of them is red."""
    for paths, runs in under:
        if not light_only(paths):
            return 'code'
        state = base_state(runs)
        if state != 'light':
            return state
    return 'no'


def gate(sha_runs, under):
    """E13 for the release commit: ('ok' | 'wait' | 'fail', reason in English for the log).

    Any completed red run of the commit (a nightly or a manual one too) = fail, whatever else is green.

    ok   = a green full verify on the commit itself, or
           the light job is green on it AND its code is already fully verified (``light_base``: the same rule by which
           verify.yml chose the light job).
    wait = a run that could still make it ok has not finished.
    Each run: {'event', 'status', 'conclusion', 'kind'} (kind from verify_kind); ``under`` as in ``light_base``."""
    sha = [r for r in sha_runs if r.get('event') in GATE_EVENTS]
    if _red(sha):
        return 'fail', 'a verify.yml run of the release commit is red (re-run its failed jobs first)'
    if any(r.get('kind') == 'full' for r in sha):
        return 'ok', 'full verify.yml is green on the release commit'
    light = any(r.get('kind') == 'light' for r in sha)
    base = light_base(under)
    if light and base == 'yes':
        return 'ok', 'release files and notes only: light job green on it, full verify.yml green on its base'
    if _pending(sha) or base == 'wait':
        return 'wait', 'verify.yml still running'
    if light and base == 'red':
        return 'fail', 'a verify.yml run of the base commit is red (re-run its failed jobs first)'
    if light and base == 'code':
        return 'fail', 'only the light job ran, but the commit changes more than the release files and the notes'
    if light:
        return 'fail', 'the base commit has no green full verify.yml'
    return 'fail', 'no green verify.yml run for the release commit'
