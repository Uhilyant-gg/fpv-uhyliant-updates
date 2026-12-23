import json, os, subprocess, sys, time, shutil, re
from pathlib import Path
from startup_ack import pending_ack
from rollback_plan import rollback_preconditions, rolled_back_state

R = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
A = R / 'app'
C = A / 'current'
B = A / 'rollback' / 'previous'
S = A / 'launcher-state.json'
D = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'FPV-Uhyliant'
OK = D / 'startup-ok.json'
LOG = D / 'updater.log'
STAGES = D / 'startup-stages.jsonl'
SHA_RE = re.compile(r'^[0-9a-f]{64}$')
# The first start of a new version (audit 2.1.48, S1). It compiles every screen again, and on a slow disk with an
# antivirus that alone can pass 30 s: the version is given up only after QUIET_S without a new start stage, or TOTAL_S
# in all. Counted on the monotonic clock: a clock that Windows sets right during the start changes nothing.
QUIET_S = 45.0
TOTAL_S = 120.0
# Windows frees the folder of an ended program a little later; the renames are tried again for this long.
KILL_WAIT_S = 10.0
RENAME_TRIES = 40
RENAME_WAIT_S = 0.5
LOG_LIMIT = 512 * 1024

NO_ROLLBACK_TEXT = (
    'Нова версія станції не запустилася, а повернути попередню поки не вдалося: файли станції зайняті іншою '
    'програмою.\n\nПерезавантажте комп’ютер і запустіть станцію ще раз — попередня версія повернеться сама.'
)


def note(msg):
    """A line in updater.log. Never stops the start: a full disk or a locked file only loses the line (S16)."""
    try:
        D.mkdir(parents=True, exist_ok=True)
        try:
            if LOG.stat().st_size > LOG_LIMIT:  # never cleaned before (L13): the previous part is kept once
                os.replace(LOG, LOG.with_suffix('.old.log'))
        except OSError:
            pass
        with LOG.open('a', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' launcher ' + msg + '\n')
    except OSError:
        pass


def message(text):
    """A plain message window (never a traceback); nothing when Windows cannot show one."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, 'FPV Uhyliant', 0x30)
    except Exception:  # noqa: BLE001 - not Windows / no desktop
        pass


def load_state():
    try:
        state = json.loads(S.read_text(encoding='utf-8')) if S.exists() else {}
        return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def save_state(st):
    S.parent.mkdir(parents=True, exist_ok=True)
    tmp = S.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        f.write(json.dumps(st))
        f.flush()
        os.fsync(f.fileno())  # on the disk before the rename: a power cut never leaves an empty state
    os.replace(tmp, S)


def valid_pending(st):
    return (
        set(st) == {'current', 'pendingStartup', 'packageSha256', 'updatedAt'}
        and st.get('pendingStartup') is True
        and isinstance(st.get('current'), str)
        and bool(st['current'])
        and isinstance(st.get('packageSha256'), str)
        and bool(SHA_RE.fullmatch(st['packageSha256']))
        and type(st.get('updatedAt')) is int
        and st['updatedAt'] > 0
    )


def station_args(token=None):
    args = [str(C / 'FPV-Uhyliant.exe'), '--install-root', str(R)]
    if token:
        args += ['--startup-token', token]
    elif os.environ.get('GITHUB_ACTIONS') == 'true':
        args += ['--smoke-test', '--smoke-marker', str(D / 'launcher-smoke-ok.json')]
    return args


def run_current(token=None):
    if not (C / 'FPV-Uhyliant.exe').is_file():
        raise RuntimeError('current FPV-Uhyliant.exe missing')
    return subprocess.Popen(station_args(token), cwd=C)


def rename(src, dst, tries=None, sleep=time.sleep):
    """os.replace that waits for Windows to let go of a folder (WinError 5/32 right after its program ended)."""
    tries = RENAME_TRIES if tries is None else tries
    for left in range(tries - 1, -1, -1):
        try:
            os.replace(src, dst)
            return
        except OSError:
            if left == 0:
                raise
            sleep(RENAME_WAIT_S)


def end_process(p):
    """End the program and everything it started, and wait until it is really gone: Windows does not let its folder
    be renamed before that (S1: 10 of 10 rollbacks failed without the wait)."""
    if p is None or p.poll() is not None:
        return
    if os.name == 'nt':
        try:  # with its children (a player, an encoder): they hold the folder as well
            subprocess.run(
                ['taskkill', '/PID', str(p.pid), '/T', '/F'],
                capture_output=True,
                timeout=KILL_WAIT_S,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        p.kill()
    except OSError:
        pass
    try:
        p.wait(KILL_WAIT_S)
    except (OSError, subprocess.SubprocessError):
        note('the program did not end in ' + str(int(KILL_WAIT_S)) + ' s')


def restore_missing_current(st):
    """A power cut between the two renames of an update or of a rollback leaves no app/current (L7): the previous
    version is put back. Returns the state to go on with."""
    if (C / 'FPV-Uhyliant.exe').is_file() or not (B / 'FPV-Uhyliant.exe').is_file():
        return st
    note('app/current is missing; the previous version is put back')
    if C.exists():  # a half-made folder
        failed = A / 'staging' / 'failed'
        shutil.rmtree(failed, ignore_errors=True)
        failed.parent.mkdir(parents=True, exist_ok=True)
        rename(C, failed)
    rename(B, C)
    if st.get('pendingStartup'):
        # The update never got in place. It is not a version that failed to start, unless a rollback had begun.
        rolled = rolled_back_state(st, int(time.time()))
        if not st.get('rollbackWanted'):
            rolled.pop('failedVersion', None)
        rolled.pop('rollbackWanted', None)
        st = rolled
        save_state(st)
    return st


def rollback(st, reason, p=None):
    note(reason + '; rollback')
    # Written first: a power cut from here on still ends in the previous version (the next start comes straight here).
    if st.get('pendingStartup') and not st.get('rollbackWanted'):
        st = dict(st, rollbackWanted=True)
        save_state(st)
    end_process(p)
    action = rollback_preconditions(C.exists(), B.exists())
    if action == 'missing-rollback':
        # Nothing to go back to (the copy is gone, or the renames were done before a power cut): the version in
        # place is started as it is, without the check, so the pilot is never left with a station that closes.
        note('rollback copy missing; starting the version in place')
        done = dict(st, pendingStartup=False)
        done.pop('rollbackWanted', None)
        save_state(done)
        return subprocess.call(station_args(), cwd=C)
    failed = A / 'staging' / 'failed'
    try:
        shutil.rmtree(failed, ignore_errors=True)
        failed.parent.mkdir(parents=True, exist_ok=True)
        if action == 'replace-current':
            rename(C, failed)
        rename(B, C)
    except OSError as e:
        # Said once, and the state stays «rollback wanted»: the next start tries only the rollback again.
        note('rollback failed ' + repr(e))
        message(NO_ROLLBACK_TEXT)
        return 1
    done = rolled_back_state(st, int(time.time()))
    done.pop('rollbackWanted', None)
    save_state(done)
    return subprocess.call(station_args(), cwd=C)


def stages_mark():
    """Changes whenever the station writes a new start stage."""
    try:
        s = STAGES.stat()
        return (s.st_size, s.st_mtime_ns)
    except OSError:
        return None


def read_ack():
    try:
        ack = json.loads(OK.read_text(encoding='utf-8')) if OK.exists() else {}
        return ack if isinstance(ack, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def answered(st, token):
    ack = read_ack()
    if pending_ack(ack, token, st.get('current')):
        return 'ok'
    if ack.get('status') == 'ok' and ack.get('token') == token and isinstance(ack.get('version'), str):
        return 'other'
    return ''


def wait_started(p, st, token, clock=time.monotonic, sleep=time.sleep):
    """'ok' when the new version confirmed its start, 'other' when another version answered (the update never got in
    place), 'dead' when the program ended, 'hung' when it stopped advancing."""
    begun = quiet_from = clock()
    seen = stages_mark()
    while p.poll() is None:
        answer = answered(st, token)
        if answer:
            return answer
        now = clock()
        mark = stages_mark()
        if mark != seen:
            seen, quiet_from = mark, now
        if now - begun >= TOTAL_S or now - quiet_from >= QUIET_S:
            return 'hung'
        sleep(0.25)
    # It ended: an answer written just before (a short run that started fine and closed) still counts.
    return answered(st, token) or 'dead'


def main():
    st = load_state()
    token = os.urandom(16).hex()
    try:
        D.mkdir(parents=True, exist_ok=True)
        OK.unlink(missing_ok=True)
    except OSError:
        pass
    st = restore_missing_current(st)
    pending = bool(st.get('pendingStartup'))
    if pending and not valid_pending(st):
        return rollback(st, 'rollback wanted' if st.get('rollbackWanted') else 'invalid pending startup state')
    try:
        p = run_current(token if pending else None)
    except Exception as e:
        note('launch failed ' + repr(e))
        if pending:
            return rollback(st, 'pending launch failed')
        raise
    if pending:
        note('pending startup verification for ' + str(st.get('current', 'unknown')))
        verdict = wait_started(p, st, token)
        if verdict == 'ok':
            st['pendingStartup'] = False
            st['lastGood'] = st.get('current')
            st['lastGoodPackageSha256'] = st.get('packageSha256')
            save_state(st)
            note('startup OK ' + str(st.get('current')))
            # The files of a version that failed earlier are of no use once a newer one runs (never cleaned before).
            shutil.rmtree(A / 'staging' / 'failed', ignore_errors=True)
            return p.wait()
        if verdict == 'other':
            # The update was cut off before its files were in place: the version that was there runs. Not a failure.
            version = read_ack().get('version')
            note('version in place is ' + str(version) + ', not ' + str(st.get('current')) + '; update not applied')
            done = dict(st, current=version, pendingStartup=False)
            done.pop('packageSha256', None)
            save_state(done)
            return p.wait()
        return rollback(st, 'startup verification failed (' + verdict + ')', p)
    return p.wait()


if __name__ == '__main__':
    raise SystemExit(main())
