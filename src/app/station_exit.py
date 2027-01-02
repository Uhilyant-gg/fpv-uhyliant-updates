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

import json
import os
import sys
import threading
import time

RESTARTED_FROM = "UH_RESTARTED_FROM"  # the old process's pid, for the new one only
WRITE_S = 2.0  # a disk that hangs must not hold the exit
AGAIN_S = 1.0
UP_S = 20.0  # less than the new station waits for this one (single_instance.OLD_STATION_S)
UP = "qgui-application-begin"  # main(): everything is loaded, the lock comes next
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


def has_come_up(path, old) -> bool:
    """The station started in place of ``old`` has written that it is loaded. By ``restartedFrom``, not by its pid: a
    venv's python.exe starts the real one as its child."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - 65536))
            lines = f.read().splitlines()
    except OSError:
        return False
    new = set()
    for line in lines:
        try:
            row = json.loads(line)
            if row["stage"] == "main-entry" and (row.get("detail") or {}).get("restartedFrom") == old:
                new.add(row["pid"])
            elif row["stage"] == UP and row["pid"] in new:
                return True
        except (ValueError, KeyError, TypeError, AttributeError):  # cut by the 64 KB, or still being written
            continue
    return False


def ended_before_it_came_up(pid, path, wait_s=UP_S):
    """The exit code of a new process that was gone before it came to the lock; None = it came up, or it still loads
    after ``wait_s``, or nothing can be known. Costs the new station nothing: it loads meanwhile."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    synchronize_and_query, no_such_process = 0x100000 | 0x1000, 87
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
    kernel.WaitForSingleObject.argtypes = wintypes.HANDLE, wintypes.DWORD
    kernel.GetExitCodeProcess.argtypes = wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    process = kernel.OpenProcess(synchronize_and_query, False, pid)
    if not process:
        gone = ctypes.get_last_error() == no_such_process
        return -1 if gone and not has_come_up(path, os.getpid()) else None
    try:
        until = time.monotonic() + wait_s
        while time.monotonic() < until:
            ended = kernel.WaitForSingleObject(process, 100) == 0
            if has_come_up(path, os.getpid()):
                return None
            if ended:
                code = wintypes.DWORD()
                kernel.GetExitCodeProcess(process, ctypes.byref(code))
                return code.value
        return None
    finally:
        kernel.CloseHandle(process)


def start_again(args, harness, start=None, sleep=time.sleep, say=tell, ended=None) -> bool:
    """The new process in place of this one. Called when everything is saved, and this process ends right after.
    Refused, or gone before it came to the lock = once more, then the person is told: until 2.1.54 neither was looked at,
    and the station was simply gone."""
    if start is None:
        from PySide6.QtCore import QProcess

        start, ended = QProcess.startDetached, ended or ended_before_it_came_up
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
                code = ended(int(pid), harness.path)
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
