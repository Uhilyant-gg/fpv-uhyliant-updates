import argparse, json, os, shutil, subprocess, sys, time
from pathlib import Path
from app.tool_refresh import LAUNCHER, refresh_tool
from app.update_package import extract_verified_zip, verify_package
from updater_handoff import valid_handoff
from process_wait import alive, terminate, wait_exit
from update_switch import IN_USE_TEXT, InUse, switch_current

a = argparse.ArgumentParser()
a.add_argument('--root', required=True)
a.add_argument('--package', required=True)
a.add_argument('--version', required=True)
a.add_argument('--sha256', required=True)
a.add_argument('--wait-pid', type=int, required=True)
x = a.parse_args()
if not valid_handoff(x.root, x.package, x.version, x.sha256, x.wait_pid):
    raise SystemExit('invalid updater handoff')
r = Path(x.root).resolve()
app = r / 'app'
cur = app / 'current'
old = app / 'rollback' / 'previous'
stage_root = app / 'staging'
stage = stage_root / x.version
state = app / 'launcher-state.json'
data = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'FPV-Uhyliant'
try:
    data.mkdir(parents=True, exist_ok=True)
except OSError:
    pass
log = data / 'updater.log'


def note(msg):
    try:  # a full disk or a locked log only loses the line, never the update or the restart
        with log.open('a', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' update ' + msg + '\n')
    except OSError:
        pass


def fail(msg):
    note('ERROR ' + msg)
    raise RuntimeError(msg)


def version_key(v):
    """(major, minor, patch) of '2.0.42' (a '-suffix' ignored); None when it is not a version."""
    try:
        parts = str(v).split('-', 1)[0].split('.')
        return tuple(int(p) for p in parts) if len(parts) == 3 else None
    except ValueError:
        return None


def installed_version(exe):
    """The version the installed program reports, or None when it cannot tell."""
    try:
        test = subprocess.run(
            [str(exe), '--self-test'], check=True, cwd=exe.parent, capture_output=True, text=True, timeout=30
        )
        return json.loads(test.stdout.strip()).get('version')
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None


BLOCKED_TEXT = (
    'Антивірус (Windows Defender) не дав запустити FPV-Uhyliant-Launcher.exe — це хибна тривога.\n\n'
    'Станцію запущено напряму, вона працює як звичайно.\n\n'
    'Щоб повернути лаунчер: «Безпека Windows» → «Захист від вірусів і загроз» → «Журнал захисту» → '
    'запис про FPV-Uhyliant-Launcher.exe → «Дії» → «Відновити».'
)


def message(text):
    """A plain message window (never a traceback); nothing when Windows cannot show one."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, 'FPV Uhyliant', 0x40)
    except Exception:  # noqa: BLE001 - not Windows / no desktop
        pass


def detached(args, cwd):
    return subprocess.Popen(args, cwd=cwd, creationflags=getattr(subprocess, 'DETACHED_PROCESS', 0))


def start_station():
    """The launcher, or — when it is gone or an antivirus blocks it (owner, 2026-12-06) — the station itself."""
    launcher = r / LAUNCHER[0]
    blocked = None
    if launcher.is_file():
        try:
            detached([str(launcher)], r)
            return 'launcher'
        except OSError as e:
            blocked = e
            note('launcher did not start ' + repr(e))
    else:
        note('launcher missing')
    try:
        detached([str(cur / 'FPV-Uhyliant.exe'), '--install-root', str(r)], cur)
    except OSError as e:
        note('station did not start ' + repr(e))
        message(
            'Не вдалося запустити станцію після оновлення: ' + (str(e.strerror or e)) + '\n\nЗапустіть її ще раз '
            'з меню «Пуск». Якщо не запускається — «Безпека Windows» → «Журнал захисту» → «Відновити».'
        )
        return ''
    if blocked is not None and getattr(blocked, 'winerror', None) in (225, 1260, 5):
        message(BLOCKED_TEXT)
    return 'station'


try:
    note('begin version=' + x.version)
    if not wait_exit(x.wait_pid, timeout=30.0):
        # The pilot chose to restart: a program that hangs while closing is ended here.
        note('application still running after 30 s; ending it')
        terminate(x.wait_pid)
        if not wait_exit(x.wait_pid, timeout=10.0):
            fail('application did not exit before update timeout')
    # Only a newer version is installed: never the same or an older one again.
    installed = version_key(installed_version(cur / 'FPV-Uhyliant.exe'))
    wanted = version_key(x.version)
    if wanted is None or (installed is not None and wanted <= installed):
        fail(f'version {x.version} is not newer than the installed one')
    pkg = Path(x.package).resolve()
    if not verify_package(pkg, x.sha256):
        fail('package digest mismatch at helper handoff')
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True, exist_ok=True)
    try:
        extract_verified_zip(pkg, stage, x.sha256)
    except ValueError as e:
        fail(str(e))
    payload = (
        stage
        if (stage / 'FPV-Uhyliant.exe').exists()
        else next((p for p in stage.iterdir() if p.is_dir() and (p / 'FPV-Uhyliant.exe').exists()), None)
    )
    if payload is None:
        fail('FPV-Uhyliant.exe missing from payload')
    test = subprocess.run(
        [str(payload / 'FPV-Uhyliant.exe'), '--self-test'],
        check=True,
        cwd=payload,
        capture_output=True,
        text=True,
        timeout=30,
    )
    try:
        reported = json.loads(test.stdout.strip()).get('version')
    except (ValueError, AttributeError):
        reported = None
    if reported != x.version:
        fail(f'payload version mismatch: expected {x.version}, got {reported!r}')
    if not verify_package(pkg, x.sha256):
        fail('package changed during staging')
    old.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(old, ignore_errors=True)
    if not cur.exists():
        fail('current application directory missing')
    note('validated package; switching current')
    # «Pending» first, then the two renames, each tried for 10 s; a folder that stays in use leaves all as it was.
    switch_current(
        cur,
        old,
        payload,
        state,
        {
            'current': x.version,
            'pendingStartup': True,
            'packageSha256': x.sha256.lower(),
            'updatedAt': int(time.time()),
        },
    )
    for p in stage_root.iterdir():
        if p != stage and p.name != 'failed':
            shutil.rmtree(p, ignore_errors=True)
    # The new version's launcher beside the program (the old one may still be closing: tried for 10 s).
    try:
        if refresh_tool(r, LAUNCHER, x.version, attempts=20, wait=0.5):
            note('launcher refreshed')
    except Exception as e:  # noqa: BLE001 - the old launcher stays
        note('launcher refresh failed ' + repr(e))
    note('switch complete; starting launcher')
    start_station()
except Exception as e:
    # Never an error window with a traceback: the reason goes to updater.log and the pilot gets
    # the program back (the version that was there, if the switch did not happen).
    note('failed ' + repr(e))
    try:
        if not alive(x.wait_pid):
            started = start_station()
            if started and isinstance(e, InUse):
                # Said once, here: the package stays ready, so the station does not download it again (S15).
                message(IN_USE_TEXT)
    except Exception as e2:  # noqa: BLE001 - nothing more can be done here; the log says why
        note('restart failed ' + repr(e2))
    sys.exit(1)
