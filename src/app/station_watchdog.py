"""The station's watchdog: a tiny second process that brings the station back during a flight.

Owner 2026-12-11 («станція не має зникати під час польоту»): the station starts this process itself (the same
FPV-Uhyliant.exe with ``--watchdog``: nothing extra to install, no administrator, no Windows task); it imports only
the standard library (≈10 MB, no Qt). The station writes its heartbeat (``station-beat.json``: pid, a counter, «in
flight», the active camera) from its screen's thread every 0.5 s (station_watch.py). This process:

* the station's process ends without its «exit» beat while it was in flight (a crash, killed from the task manager)
  → started again at once;
* in flight the counter stands still ≥ ``HANG_S`` (the screen's thread hangs) → the process is ended and started again;
* a normal exit (``state: exit``, also the pilot's confirmed close in flight) or an end on the ground → this process
  ends too (the next start reports a crash on the ground as before: crash_report.py).

Before each start it writes ``station-restart.json`` (why, when it was seen, the camera): the new station goes
straight back to the flight screen of that camera (station_watch.py) and writes the crash report and the «Звіти» line
«станцію перезапущено під час польоту, відновлено за N с». At most ``MAX_RESTARTS`` in ``RESTART_WINDOW_S`` (a station
that dies at every start must not loop forever).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

BEAT = 'station-beat.json'
RESTART = 'station-restart.json'
LOG = 'watchdog.log'
POLL_S = 0.1
HANG_S = 5.0  # the station's screen silent this long in flight = hung
RESUME_S = 60.0  # a station started again counts as in flight this long, or until it says it is back in flight
SLEPT_S = 2.0  # this process itself stood this long (the PC slept): the silence is not the station's
MAX_RESTARTS = 5
RESTART_WINDOW_S = 300.0
# Arguments of the station's own start that are not repeated (the launcher's one-time start check, tests' modes).
ONCE_ARGS = {'--startup-token': 1, '--smoke-marker': 1, '--startup-marker': 1, '--watched-by': 1}
ONCE_FLAGS = {'--smoke-test', '--self-test', '--first-run-acceptance-smoke', '--startup-diagnostics'}


def read_json(path: Path) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(path: Path, value: dict) -> bool:
    """Atomic; False when the reader held the file this moment (the next beat comes in 0.5 s)."""
    path = Path(path)
    tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


def restart_args(argv: list[str]) -> list[str]:
    """The station's own arguments for its next start, without the one-time ones."""
    out, skip = [], 0
    for arg in argv:
        if skip:
            skip -= 1
            continue
        if arg in ONCE_ARGS:
            skip = ONCE_ARGS[arg]
            continue
        if arg in ONCE_FLAGS:
            continue
        out.append(arg)
    return out


# --- processes (Windows: kernel32; elsewhere: signals) -------------------------------------------------------------
if sys.platform == 'win32':
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _k32.WaitForSingleObject.restype = wintypes.DWORD
    _k32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _k32.SetThreadExecutionState.argtypes = (wintypes.DWORD,)
    _k32.SetThreadExecutionState.restype = wintypes.DWORD
    _SYNCHRONIZE, _TERMINATE, _QUERY = 0x00100000, 0x0001, 0x1000

    class Process:
        def __init__(self, pid: int):
            self.pid = int(pid)
            self._h = _k32.OpenProcess(_SYNCHRONIZE | _TERMINATE | _QUERY, False, self.pid)

        def alive(self) -> bool:
            return bool(self._h) and _k32.WaitForSingleObject(self._h, 0) == 0x102  # WAIT_TIMEOUT

        def kill(self, wait_s: float = 3.0):
            if self._h:
                _k32.TerminateProcess(self._h, 1)
                _k32.WaitForSingleObject(self._h, int(wait_s * 1000))

        def close(self):
            if self._h:
                _k32.CloseHandle(self._h)
                self._h = None

    def keep_awake(on: bool):
        # The few seconds between the two stations: the PC must not fall asleep (pc_power holds it while one runs).
        _k32.SetThreadExecutionState(0x80000000 | (0x00000001 | 0x00000002 if on else 0))

    def spawn(cmd: list[str], cwd: str | None) -> int:
        flags = 0x00000200 | 0x00000008  # CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS
        for extra in (0x01000000, 0):  # CREATE_BREAKAWAY_FROM_JOB when the launcher's job allows it
            try:
                return subprocess.Popen(cmd, cwd=cwd, creationflags=flags | extra, close_fds=True).pid
            except OSError:
                if not extra:
                    raise
        raise OSError('not started')

else:
    import signal

    class Process:
        def __init__(self, pid: int):
            self.pid = int(pid)
            self._child = None

        def alive(self) -> bool:
            try:
                done, _ = os.waitpid(self.pid, os.WNOHANG)  # our own child (tests): reap it
                if done:
                    return False
            except ChildProcessError:
                pass
            try:
                os.kill(self.pid, 0)
                return True
            except OSError:
                return False

        def kill(self, wait_s: float = 3.0):
            try:
                os.kill(self.pid, signal.SIGKILL)
            except OSError:
                return
            end = time.monotonic() + wait_s
            while self.alive() and time.monotonic() < end:
                time.sleep(0.02)

        def close(self):
            pass

    def keep_awake(on: bool):
        pass

    def spawn(cmd: list[str], cwd: str | None) -> int:
        return subprocess.Popen(cmd, cwd=cwd, start_new_session=True, close_fds=True).pid


# --- the watch -----------------------------------------------------------------------------------------------------
class Watchdog:
    def __init__(
        self,
        data: Path,
        pid: int,
        cmd: list[str],
        cwd: str | None = None,
        clock=time.monotonic,
        wall=time.time,
        sleep=time.sleep,
        process=Process,
        start=spawn,
    ):
        self.data = Path(data)
        self.cmd = list(cmd)
        self.cwd = cwd
        self._clock, self._wall, self._sleep = clock, wall, sleep
        self._process, self._start = process, start
        self.restarts: list[float] = []
        self._watch(pid)

    def log(self, line: str):
        try:
            with (self.data / LOG).open('a', encoding='utf-8') as f:
                f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + line + '\n')
        except OSError:
            pass

    def _watch(self, pid: int):
        self.proc = self._process(pid)
        self.started = self._clock()
        self.seq = None  # the last counter seen from THIS process
        self.seen = None  # when it last moved
        self.beat: dict = {}
        self.resuming = False  # started by this process: in flight until its own beat says so (or RESUME_S)

    def _read(self):
        beat = read_json(self.data / BEAT)
        if beat.get('pid') != self.proc.pid:
            return  # an older process's last beat (or none yet)
        if beat.get('seq') != self.seq:
            self.seq, self.seen, self.beat = beat.get('seq'), self._clock(), beat

    def step(self, gap: float = 0.0) -> str:
        """One look: "" = go on watching, "done" = this process ends, "restarted" = a new station runs."""
        self._read()
        if gap >= SLEPT_S and self.seen is not None:
            self.seen = self._clock()  # this process was asleep too: the station gets a fresh 5 s
        if self.beat.get('state') == 'exit':
            return 'done'
        if self.resuming and (
            self.beat.get('flying') is True
            or self.beat.get('resume') == 'failed'
            or self._clock() - self.started >= RESUME_S
        ):
            self.resuming = False
        flying = self.beat.get('flying') is True
        if not self.proc.alive():
            self._read()  # its very last beat (an «exit» written just before the end)
            if self.beat.get('state') == 'exit' or not (self.beat.get('flying') is True or self.resuming):
                self.log(
                    f'station {self.proc.pid} ended ({"exit" if self.beat.get("state") == "exit" else "on the ground"})'
                )
                return 'done'
            return self._restart('crash', 'станція аварійно закрилась або її зупинили')
        if flying and self.seen is not None and self._clock() - self.seen >= HANG_S:
            return self._restart('hang', f'станція не відповідала {self._clock() - self.seen:.1f} с')
        return ''

    def _restart(self, reason: str, text: str) -> str:
        now = self._clock()
        self.restarts = [t for t in self.restarts if now - t < RESTART_WINDOW_S]
        if len(self.restarts) >= MAX_RESTARTS:
            self.log(f'{reason}: {MAX_RESTARTS} restarts in {RESTART_WINDOW_S:.0f} s already, giving up')
            return 'done'
        self.restarts.append(now)
        detected = self._wall()
        last_beat_wall = self.beat.get('wall')
        keep_awake(True)
        if reason == 'hang':
            self.proc.kill()
        self.proc.close()
        info = {
            'reason': reason,
            'text': text,
            'detected': detected,
            'lastBeat': last_beat_wall,
            'camera': self.beat.get('camera') or '',
            'armed': self.beat.get('armed'),
            'oldPid': self.proc.pid,
            'watchdog': os.getpid(),
            'count': len(self.restarts),
        }
        write_json(self.data / RESTART, info)
        cmd = self.cmd + ['--watched-by', str(os.getpid())]
        try:
            pid = self._start(cmd, self.cwd)
        except OSError as exc:
            self.log(f'{reason}: could not start the station again: {exc!r}')
            keep_awake(False)
            return 'done'
        info['newPid'] = pid
        info['started'] = self._wall()
        write_json(self.data / RESTART, info)
        self.log(f'{reason} ({text}); station {self.proc.pid} → {pid} in {self._wall() - detected:.2f} s')
        keep_awake(False)
        self._watch(pid)
        self.resuming = True
        return 'restarted'

    def run(self) -> int:
        last = self._clock()
        while True:
            now = self._clock()
            result = self.step(now - last - POLL_S)
            last = now
            if result == 'done':
                return 0
            self._sleep(POLL_S)


def main(argv: list[str]) -> int:
    """``--watchdog --pid N --data DIR [--cwd DIR] -- <the station's command>``"""
    try:
        pid = int(argv[argv.index('--pid') + 1])
        data = Path(argv[argv.index('--data') + 1])
        cwd = argv[argv.index('--cwd') + 1] if '--cwd' in argv else None
        cmd = argv[argv.index('--') + 1 :]
    except (ValueError, IndexError):
        return 2
    if not cmd:
        return 2
    return Watchdog(data, pid, cmd, cwd).run()


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
