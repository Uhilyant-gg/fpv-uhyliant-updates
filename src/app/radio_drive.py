"""What Windows knows about the radio's SD card: which card it is, what is really on it (past Windows' memory), eject.

Only for ``radio_settings``. Everything here answers for a REMOVABLE drive's root and refuses any other folder: a copy of
a radio's card on the PC's own disk is no radio, and the tests' temporary folders are none either.
"""

from __future__ import annotations

import ctypes
import mmap
import os
import shutil
import sys
import time
from pathlib import Path

REMOVABLE = 2  # GetDriveTypeW
SHARE_ALL = 7
OPEN_EXISTING = 3
READ, WRITE = 0x80000000, 0x40000000
NO_BUFFERING = 0x20000000
LOCK, DISMOUNT = 0x00090018, 0x00090020  # FSCTL_LOCK_VOLUME, FSCTL_DISMOUNT_VOLUME
ALLOW_REMOVAL, EJECT = 0x002D4804, 0x002D4808  # IOCTL_STORAGE_MEDIA_REMOVAL, IOCTL_STORAGE_EJECT_MEDIA
LOCK_TRIES, LOCK_PAUSE_S = 10, 0.2  # Windows and an antivirus look at a new file for a moment
CHUNK = 1 << 16


def _kernel32():
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    k.CreateFileW.restype = w.HANDLE
    k.CloseHandle.argtypes = [w.HANDLE]
    k.FlushFileBuffers.argtypes = [w.HANDLE]
    k.GetDriveTypeW.argtypes = [w.LPCWSTR]
    k.ReadFile.argtypes = [w.HANDLE, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID]
    k.DeviceIoControl.argtypes = [
        w.HANDLE,
        w.DWORD,
        w.LPVOID,
        w.DWORD,
        w.LPVOID,
        w.DWORD,
        ctypes.POINTER(w.DWORD),
        w.LPVOID,
    ]
    k.GetVolumeInformationW.argtypes = [
        w.LPCWSTR,
        w.LPWSTR,
        w.DWORD,
        ctypes.POINTER(w.DWORD),
        w.LPVOID,
        w.LPVOID,
        w.LPWSTR,
        w.DWORD,
    ]
    return k


def _open(k, name: str, access: int, flags: int = 0):
    handle = k.CreateFileW(name, access, SHARE_ALL, None, OPEN_EXISTING, flags, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def _is_removable_root(root: Path) -> bool:
    text = str(root)
    if sys.platform != "win32" or len(text) != 3 or text[1:] != ":\\":
        return False
    return _kernel32().GetDriveTypeW(text) == REMOVABLE


class Drive:
    def serial(self, root: Path) -> str:
        """The card's volume number; "" = not a removable drive, or Windows does not say."""
        if not _is_removable_root(root):
            return ""
        from ctypes import wintypes as w

        number = w.DWORD(0)
        if not _kernel32().GetVolumeInformationW(str(root), None, 0, ctypes.byref(number), None, None, None, 0):
            return ""
        return f"{number.value:08x}" if number.value else ""

    def free(self, root: Path) -> int:
        return shutil.disk_usage(root).free

    def read(self, path: Path) -> bytes:
        """The file as it is on the card, not as Windows remembers it."""
        if sys.platform != "win32":
            return path.read_bytes()
        from ctypes import wintypes as w

        k = _kernel32()
        size = os.stat(path).st_size
        handle = _open(k, str(path), READ, NO_BUFFERING)
        try:
            data = bytearray()
            with mmap.mmap(-1, CHUNK) as page:  # such a read needs memory that begins at a page
                view = (ctypes.c_char * CHUNK).from_buffer(page)
                try:
                    while True:
                        got = w.DWORD(0)
                        if not k.ReadFile(handle, view, CHUNK, ctypes.byref(got), None):
                            raise ctypes.WinError(ctypes.get_last_error())
                        data += page[: got.value]
                        if got.value < CHUNK or len(data) >= size:
                            return bytes(data)
                finally:
                    del view
        finally:
            k.CloseHandle(handle)

    def eject(self, root: Path) -> bool:
        """«Safely remove»: everything is on the card and Windows has let go of it. False = a program still holds it."""
        if not _is_removable_root(root):
            return False
        from ctypes import wintypes as w

        k = _kernel32()
        try:
            handle = _open(k, f"\\\\.\\{str(root)[:2]}", READ | WRITE)
        except OSError:
            return False
        try:
            got = w.DWORD(0)

            def ask(code, data=None):
                size = ctypes.sizeof(data) if data is not None else 0
                at = ctypes.byref(data) if data is not None else None
                return bool(k.DeviceIoControl(handle, code, at, size, None, 0, ctypes.byref(got), None))

            k.FlushFileBuffers(handle)
            for _ in range(LOCK_TRIES):
                if ask(LOCK):
                    break
                time.sleep(LOCK_PAUSE_S)
            else:
                return False
            if not ask(DISMOUNT):
                return False
            ask(ALLOW_REMOVAL, ctypes.c_ubyte(0))
            return ask(EJECT)
        finally:
            k.CloseHandle(handle)
