"""The station's last words and its restart (fault O2, 2026-12-31 and 2027-01-01).

Twice a station was gone with no crash: it had left by its normal exit, and nothing said why it quit or whether the new
process of a restart had come up. Now ``startup-stages.jsonl`` (startup_harness: append-only, 2 MB and one old part)
has, beside the ``main-entry`` of every start:

    exit            one line of every exit, written as the closing begins: reason (see ``reason``), restart due or not
    windows-asked   Windows asked the programs to end. No ``exit`` after it = Windows ended the station by itself
    restart-child   what Windows answered to the start of the new process: started, childPid, attempt. A second line of
                    the same childPid with ``ended`` = it was gone, with that code, before it came to the lock
    main-entry      of the new process: its own pid = childPid, and restartedFrom = the old one's

Nothing of the pilot's
is written here (no arguments, folders, accounts).

The old station keeps the lock of the data until its process is gone: what its threads still do can never write beside
the new station, which waits for that lock (single_instance)."""

from __future__ import annotations

import os
import sys
import threading
import time

RESTARTED_FROM = "UH_RESTARTED_FROM"  # the old process's pid, for the new one only
WRITE_S = 2.0  # a disk that hangs must not hold the exit
AGAIN_S = 1.0
STEP_S = 1.0  # the most that one look counts for: a PC that slept meanwhile used none of the wait
UP_S = 60.0  # a slow PC still loads; the new station that came to the lock is never kept waiting for this
TELL_S = 60.0  # the window closes by itself: until then the station's files and data are held
NOT_RESTARTED = "Станція не змогла перезапуститися. Натисніть «OK», зачекайте хвилину й відкрийте її самі."
SM_SHUTTINGDOWN = 0x2000


def write_later(harness, stage, status="ok", detail=None):
    """A line of the journal, written beside what goes on: it can neither stop nor hold the exit."""

    def write():
        try:
            harness.mark(stage, status, detail)
        except Exception:  # noqa: BLE001 - only the record is lost
            pass

    writer = threading.Thread(target=write, name="last-words", daemon=True)
    try:
        writer.start()
    except RuntimeError:  # no thread can be started any more
        return None
    return writer


class LastWords:
    """``why()`` -> (reason, restart due) is asked as the closing begins. Made before the closing itself is connected to
    aboutToQuit: an update ends the process 8 s later whatever still closes, and the line must be there by then."""

    def __init__(self, app, harness, why):
        self._harness, self._why, self._writer = harness, why, None
        app.commitDataRequest.connect(self._windows_asks)
        app.aboutToQuit.connect(self._closing)

    def _windows_asks(self, *_):
        # Maybe the last thing this process does; maybe called off. So it is not the ``exit`` line.
        writer = write_later(self._harness, "windows-asked")
        if writer is not None:
            writer.join(WRITE_S)

    def _closing(self):
        why, restart = self._why()
        self._writer = write_later(self._harness, "exit", detail={"reason": why, "restart": restart})

    def settle(self, wait_s=WRITE_S):
        """Called when nothing else is left to save: the line had the whole closing to be written."""
        if self._writer is not None:
            self._writer.join(wait_s)


def windows_is_ending() -> bool:
    """True only while this Windows session really ends, never after a shutdown that was called off."""
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.user32.GetSystemMetrics(SM_SHUTTINGDOWN))


def reason(restart, updater, root, check=False, ending=windows_is_ending) -> str:
    """Why the station closes. ``restart``: watch_restart's list (arguments, who asked)."""
    try:
        if restart:
            return f"restart-{restart[1]}"
        if check:
            return "check"
        if updater.state == "installing":
            return "update"
        if ending():
            return "windows-ending"
        if root.property("closingDown"):  # Main.qml onClosing, QuitConfirm
            return "window-closed"
    except Exception:  # noqa: BLE001 - the exit goes on
        pass
    return "unknown"


def restarted_from(env=os.environ) -> int:
    """The pid of the station that started this one in its place, 0 = an ordinary start. Taken out of the environment:
    what this station starts later must not inherit it."""
    value = env.pop(RESTARTED_FROM, "")
    return int(value) if value.isascii() and value.isdigit() else 0


def message_box(text, seconds=TELL_S) -> None:
    """A plain window of Windows' own, closed by itself after ``seconds``: the station's windows are gone already."""
    if sys.platform != "win32":
        return
    import ctypes

    topmost_to_the_front_warning = 0x40000 | 0x10000 | 0x30
    ctypes.windll.user32.MessageBoxTimeoutW(
        None, text, "FPV Uhyliant", topmost_to_the_front_warning, 0, int(seconds * 1000)
    )


def tell(text, box=message_box) -> None:
    """Never on Qt's thread: a message window turns Windows' messages there, and with them every Qt timer and queued
    signal of a station that has closed already. This thread only waits."""

    def show():
        try:
            box(text)
        except Exception:  # noqa: BLE001 - no desktop
            pass

    window = threading.Thread(target=show, name="exit-message", daemon=True)
    try:
        window.start()
    except RuntimeError:
        return
    window.join(TELL_S + 5)


def _kernel():
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.restype = kernel.OpenEventW.restype = kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CreateEventW.argtypes = ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR
    kernel.OpenEventW.argtypes = wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR
    kernel.OpenProcess.argtypes = wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
    kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.WaitForSingleObject.argtypes = wintypes.HANDLE, wintypes.DWORD
    kernel.GetExitCodeProcess.argtypes = wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)
    return kernel


def _sign(old) -> str:
    return f"Local\\fpv-uhyliant-at-the-lock-{old}"


def at_the_lock(old) -> None:
    """The new station tells the old one that everything is loaded and only the lock is left. Windows carries it, not the
    journal: a full disk or a held file must not hold the restart."""
    if not old or sys.platform != "win32":
        return
    try:
        kernel, modify = _kernel(), 2
        sign = kernel.OpenEventW(modify, False, _sign(old))
        if sign:
            kernel.SetEvent(sign)
            kernel.CloseHandle(sign)
    except Exception:  # noqa: BLE001 - the old one is gone, or looks no more
        pass


class NewStation:
    """What became of the process that takes this one's place. Made before it is started."""

    def __init__(self):
        self._kernel = self._sign = None
        if sys.platform == "win32":
            try:
                self._kernel = _kernel()
                self._sign = self._kernel.CreateEventW(None, True, False, _sign(os.getpid()))
            except Exception:  # noqa: BLE001 - then nothing is known, as before
                pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self._sign:
            self._kernel.CloseHandle(self._sign)
            self._sign = None

    def ended(self, pid, wait_s=UP_S, clock=time.monotonic):
        """The exit code of a new process that was gone before it came to the lock; None = it came there, or still loads
        after ``wait_s``, or nothing can be known. Costs the new station nothing: it loads meanwhile."""
        if not self._sign:
            return None
        import ctypes
        from ctypes import wintypes

        kernel, synchronize_and_query, no_such_process = self._kernel, 0x100000 | 0x1000, 87

        def came():
            return kernel.WaitForSingleObject(self._sign, 0) == 0

        process = kernel.OpenProcess(synchronize_and_query, False, pid)
        if not process:
            return -1 if ctypes.get_last_error() == no_such_process and not came() else None
        try:
            waited, before = 0.0, clock()
            while waited < wait_s:
                # asked before the sign: that may be the last thing it did
                gone = kernel.WaitForSingleObject(process, 50) == 0
                if came():
                    return None
                if gone:
                    code = wintypes.DWORD()
                    kernel.GetExitCodeProcess(process, ctypes.byref(code))
                    return code.value
                now = clock()
                waited, before = waited + min(now - before, STEP_S), now
            return None
        finally:
            kernel.CloseHandle(process)


def start_again(args, harness, start=None, sleep=time.sleep, say=tell, ended=None) -> bool:
    """The new process in place of this one. Called when everything is saved, and this process ends right after.
    Refused, or gone before it came to the lock = once more, then the person is told: until 2.1.54 neither was looked at,
    and the station was simply gone."""
    if start is None:
        from PySide6.QtCore import QProcess

        with NewStation() as new:
            return start_again(args, harness, QProcess.startDetached, sleep, say, ended or new.ended)
    os.environ[RESTARTED_FROM] = str(os.getpid())
    for attempt in (1, 2):
        try:
            started, pid = start(sys.executable, args)
        except Exception:  # noqa: BLE001 - as a refusal
            started, pid = False, 0
        answer = {"started": bool(started), "childPid": int(pid) if started else 0, "attempt": attempt}
        writer = write_later(harness, "restart-child", "ok" if started else "error", answer)
        if writer is not None:
            writer.join(WRITE_S)
        code = None
        if started and ended is not None:
            try:
                code = ended(int(pid))
            except Exception:  # noqa: BLE001 - it was started, more is not known
                pass
        if started and code is None:
            return True
        if started:
            writer = write_later(harness, "restart-child", "error", {**answer, "ended": code})
            if writer is not None:
                writer.join(WRITE_S)
        if attempt == 1:
            sleep(AGAIN_S)
    say(NOT_RESTARTED)
    return False
