"""Wait until a process has exited, safely on Windows.

On Windows os.kill(pid, 0) does not test a process: it calls TerminateProcess with exit code 0
and, for a process that is already gone, raised SystemError instead of OSError in the frozen
update helper ("<built-in function kill> returned a result with an exception set"). The process
is opened with SYNCHRONIZE rights instead and asked whether it is still running.
"""

import os
import sys
import time

SYNCHRONIZE = 0x00100000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WAIT_TIMEOUT = 0x102


def _alive_windows(pid):
    import ctypes

    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False  # no such process (or it is gone)
    try:
        return kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0) == WAIT_TIMEOUT
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def _alive_posix(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False
    return True


def alive(pid):
    if int(pid) <= 0:
        return False
    try:
        return _alive_windows(pid) if sys.platform == 'win32' else _alive_posix(pid)
    except Exception:
        return False


PROCESS_TERMINATE = 0x0001


def _terminate_windows(pid):
    import ctypes

    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(PROCESS_TERMINATE, False, int(pid))
    if not handle:
        return False
    try:
        return bool(kernel32.TerminateProcess(ctypes.c_void_p(handle), 1))
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def _terminate_posix(pid):
    import signal

    os.kill(int(pid), signal.SIGKILL)
    return True


def terminate(pid):
    """End a process that did not close by itself (the program that asked to be updated)."""
    if int(pid) <= 0 or int(pid) == os.getpid():
        return False
    try:
        return _terminate_windows(pid) if sys.platform == 'win32' else _terminate_posix(pid)
    except Exception:
        return False


def wait_exit(pid, timeout=30.0, step=0.25, is_alive=alive, sleep=time.sleep):
    """True once the process is gone; False if it is still running after the timeout."""
    waited = 0.0
    while is_alive(pid):
        if waited >= timeout:
            return False
        sleep(step)
        waited += step
    return True
