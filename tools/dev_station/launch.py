"""«Станція (розробка)»: the newest main run straight from a separate clone (owner 2026-12-17).

The desktop shortcut starts this with pythonw from the clone's own .venv (tools/dev_station/setup.py makes both). It
closes the installed station, fast-forwards the clone to origin/main, installs packages only when their list changed,
and starts src/app/main.py. No internet, or an update that fails: the code already here starts.

The installed station is only read: its agent, ffmpeg and icon are used as released; its launcher-state.json and
updater are never touched. Standard library only: it runs while pip changes the packages.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / 'dev-station.log'
PYTHON = ROOT / '.venv' / 'Scripts' / 'python.exe'
PYTHONW = ROOT / '.venv' / 'Scripts' / 'pythonw.exe'
REQUIREMENTS = (ROOT / 'src' / 'requirements-windows.lock', ROOT / 'src' / 'requirements.txt')
MARK = ROOT / '.venv' / 'uh-requirements.sha256'
INSTALLED = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'Programs' / 'FPV Uhyliant'
INSTALLED_EXE = 'FPV-Uhyliant.exe'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
TITLE = 'Станція (розробка)'


def note(text):
    with LOG.open('a', encoding='utf-8') as f:
        f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} dev-station {text}\n')


def run(args, timeout=120):
    """(exit code, output); a missing program or a hang is a failure, never an exception."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
    try:
        r = subprocess.run(
            [str(a) for a in args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return 1, str(error)
    return r.returncode, (r.stdout or '') + (r.stderr or '')


def commit(run=run):
    code, out = run(['git', 'log', '-1', '--format=%h %cd', '--date=format:%d.%m %H:%M'])
    return out.strip() if code == 0 else '?'


def requirements_hash(files=REQUIREMENTS):
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.read_bytes() if path.is_file() else b'')
    return digest.hexdigest()


def install_requirements(run=run, files=REQUIREMENTS, mark=MARK):
    """pip only when the lists changed. The release's own pinned packages first, the plain list if that fails."""
    want = requirements_hash(files)
    if mark.is_file() and mark.read_text(encoding='utf-8') == want:
        return True
    lock, plain = files
    pip = [PYTHON, '-m', 'pip', 'install', '--disable-pip-version-check']
    code, out = run(pip + ['--require-hashes', '--no-deps', '-r', lock], timeout=900)
    if code != 0:
        note('pip (locked) failed: ' + out[-1500:])
        code, out = run(pip + ['-r', plain], timeout=900)
    if code != 0:
        note('pip failed: ' + out[-1500:])
        return False
    mark.write_text(want, encoding='utf-8')
    return True


def update(run=run, install=install_requirements, say=lambda text: None):
    """Fast-forward to origin/main. Any failure leaves (or puts back) the code that was here."""
    say('Оновлюю до свіжого коду…')
    code, out = run(['git', 'rev-parse', 'HEAD'])
    before = out.strip() if code == 0 else ''
    for args in (
        ['git', 'fetch', '--quiet', 'origin', 'main'],
        ['git', 'merge', '--ff-only', '--quiet', 'origin/main'],
    ):
        code, out = run(args)
        if code != 0:
            note(f'update skipped ({args[1]}): {out.strip()[-500:]}')
            break
    if not install():
        say('Не вдалося оновити пакети, запускаю попередній код…')
        if before:
            run(['git', 'reset', '--hard', '--quiet', before])
            install()


def copy_released(installed=INSTALLED, root=ROOT):
    """What a release builds and git does not carry, taken from the installed station: the camera agent exactly as
    released (the dev copy never puts another one on the camera), the rendezvous address, the icon."""
    internal = installed / 'app' / 'current' / '_internal'
    for name in ('agent/uhagent-armv7', 'agent/meet.url', 'fpv-uhyliant.ico'):
        source, target = internal / name, root / 'src' / 'app' / name
        try:
            if source.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        except OSError as error:
            note(f'not copied {name}: {error}')


def station_env(installed=INSTALLED, label=''):
    env = dict(os.environ, FPV_DEV_STATION=label, PYTHONUTF8='1')
    ffmpeg = installed / 'app' / 'current' / '_internal' / 'ffmpeg' / 'ffmpeg.exe'
    if ffmpeg.is_file():
        env['FPV_FFMPEG'] = str(ffmpeg)
    return env


# --- the installed station ---


def installed_pids(run=run):
    code, out = run(['tasklist', '/fi', f'imagename eq {INSTALLED_EXE}', '/fo', 'csv', '/nh'])
    pids = []
    for line in out.splitlines() if code == 0 else []:
        parts = line.split('","')
        if len(parts) > 1 and parts[0].strip('"').lower() == INSTALLED_EXE.lower() and parts[1].isdigit():
            pids.append(int(parts[1]))
    return pids


def ask_close():
    """A short note that answers itself in 8 s; «Скасувати» keeps the installed station (a drone in the air)."""
    text = (
        'Зараз відкрита встановлена станція. Закрию її і запущу версію з розробки (через 8 с).\n\n'
        'Якщо дрон у польоті — натисніть «Скасувати».'
    )
    ok_cancel_warning_topmost = 0x1 | 0x30 | 0x40000
    answer = ctypes.windll.user32.MessageBoxTimeoutW(None, text, TITLE, ok_cancel_warning_topmost, 0, 8000)
    return answer != 2  # IDCANCEL


def close_windows(pids):
    """WM_CLOSE to the station's windows: it shuts down as usual (recording finished, ports given back)."""
    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def each(hwnd, _):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)
        return True

    user32.EnumWindows(proc(each), 0)


def wait_installed_started(installed=INSTALLED, seconds=40):
    """A version just updated is closed only after its start check: an earlier end would roll it back."""
    state = installed / 'app' / 'launcher-state.json'
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if not json.loads(state.read_text(encoding='utf-8')).get('pendingStartup'):
                return
        except (OSError, ValueError, AttributeError):
            return
        time.sleep(1)


def close_installed(say=lambda text: None):
    """False: the owner pressed «Скасувати»."""
    if not installed_pids():
        return True
    if not ask_close():
        return False
    say('Закриваю встановлену станцію…')
    wait_installed_started()
    close_windows(installed_pids())
    end = time.monotonic() + 15
    while installed_pids() and time.monotonic() < end:
        time.sleep(0.5)
    for pid in installed_pids():
        note(f'installed station did not close by itself, ending process {pid}')
        run(['taskkill', '/f', '/pid', str(pid)])
    return True


# --- the window while it works ---


def dev_window_open():
    """A station of this kind is on the screen now (its window says «(розробка)»)."""
    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    found = []

    def each(hwnd, _):
        text = ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(ctypes.c_void_p(hwnd), text, 200)
        if '(розробка) ' in text.value and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            found.append(hwnd)
        return True

    user32.EnumWindows(proc(each), 0)
    return bool(found)


def with_splash(work):
    """Runs work(say) in a thread under a small window with its text; returns what it returned."""
    import tkinter

    window = tkinter.Tk()
    window.title(TITLE)
    window.overrideredirect(True)
    window.attributes('-topmost', True)
    w, h = 420, 90
    window.geometry(f'{w}x{h}+{(window.winfo_screenwidth() - w) // 2}+{(window.winfo_screenheight() - h) // 2}')
    label = tkinter.Label(window, text=TITLE, bg='#1c2128', fg='#ffffff', font=('Segoe UI', 13), wraplength=400)
    label.pack(fill='both', expand=True)
    state = {'text': TITLE, 'result': None, 'done': False}

    def job():
        try:
            state['result'] = work(lambda text: state.update(text=text))
        except Exception as error:  # noqa: BLE001 - said on screen and in the log
            note(f'failed: {type(error).__name__}: {error}')
        state['done'] = True

    def tick():
        label.config(text=state['text'])
        if state['done']:
            window.destroy()
        else:
            window.after(200, tick)

    threading.Thread(target=job, daemon=True).start()
    window.after(100, tick)
    window.mainloop()
    return state['result']


def message(text):
    ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x30 | 0x40000)


def start_station(env, log):
    return subprocess.Popen(
        [str(PYTHONW), 'main.py'],
        cwd=ROOT / 'src' / 'app',
        env=env,
        stdout=log,
        stderr=log,
        creationflags=NO_WINDOW,
    )


def main():
    if LOG.is_file() and LOG.stat().st_size > 2_000_000:
        LOG.replace(LOG.with_suffix('.old.log'))
    if dev_window_open():  # main.py only brings the running window to the front
        with LOG.open('a', encoding='utf-8') as log:
            return start_station(station_env(label=commit()), log).wait()
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, 'fpv-uhyliant-dev-station')
    if kernel32.GetLastError() == 183:  # another start is updating right now
        return 0

    def prepare(say):
        if not close_installed(say):
            return None
        update(say=say)
        copy_released()
        say('Запускаю станцію…')
        label = commit()
        log = LOG.open('a', encoding='utf-8')
        note('start ' + label)
        child = start_station(station_env(label=label), log)
        try:
            child.wait(timeout=6)  # the splash stays until the station's window is up
        except subprocess.TimeoutExpired:
            pass
        return child

    child = with_splash(prepare)
    kernel32.CloseHandle(mutex)  # only the update is one at a time
    if child is None:
        return 0
    started = time.monotonic()
    code = child.wait()
    note(f'station ended, code {code}')
    if code != 0 and time.monotonic() - started < 30:
        message(f'Станція з розробки не запустилась. Відкрийте встановлену станцію.\n\nЖурнал: {LOG}')
    return code


if __name__ == '__main__':
    sys.exit(main())
