"""What kind of disk a letter of this PC is, asked of Windows by reading only (never on the screen's thread: a disk that
hangs holds who asks).

A record may go by itself only to a disk that is surely inside the PC: «fixed» says Windows also of external USB disks,
of some sticks, of letters made by subst and of disk images (review of PR 1095)."""

from __future__ import annotations

import ctypes
import os
import uuid

REMOVABLE, FIXED = 2, 3
INNER_BUSES = {3, 8, 10, 11, 17, 19}  # ATA, RAID, SAS, SATA, NVMe, UFS; not USB, SD, MMC, iSCSI, virtual, unknown
GPT_DATA = uuid.UUID("ebd0a0a2-b9e5-4433-87c0-68b6b72699c7")
GPT_SPECIAL = 1 | 0xF << 60  # needed by the system; read-only, a shadow copy, hidden, with no letter
MBR_DATA = {0x06, 0x07, 0x0B, 0x0C, 0x0E}  # not recovery (27), not a PC maker's own (12), not dynamic (42)
DEVICE_QUESTION = 0x002D1400  # IOCTL_STORAGE_QUERY_PROPERTY: the disk's description
PARTITION_QUESTION = 0x00070048  # IOCTL_DISK_GET_PARTITION_INFO_EX


def _kernel():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def _letters() -> list[str]:
    there = _kernel().GetLogicalDrives()
    return [f"{chr(65 + i)}:" for i in range(26) if there >> i & 1]


def _drive_type(letter: str) -> int:
    return _kernel().GetDriveTypeW(ctypes.c_wchar_p(letter + "\\"))


def _device(letter: str) -> str:
    """What the letter stands for: a volume of a disk, or (subst) only a folder."""
    name = ctypes.create_unicode_buffer(1024)
    return name.value if _kernel().QueryDosDeviceW(ctypes.c_wchar_p(letter), name, len(name)) else ""


def _control(letter: str, question: int, given: bytes = b"") -> bytes:
    """The volume's answer; b"" = none. It is opened with no right to read or write anything."""
    kernel = _kernel()
    kernel.CreateFileW.restype = ctypes.c_void_p
    share_all, open_existing = 7, 3
    handle = kernel.CreateFileW(ctypes.c_wchar_p(f"\\\\.\\{letter}"), 0, share_all, None, open_existing, 0, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        return b""
    try:
        answer, size = ctypes.create_string_buffer(1024), ctypes.c_uint32()
        said = kernel.DeviceIoControl(
            ctypes.c_void_p(handle), question, given, len(given), answer, len(answer), ctypes.byref(size), None
        )
        return answer.raw[: size.value] if said else b""
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def _quietly():
    """Windows asks for no disk to be put in: an empty card reader is just an error to this thread."""
    _kernel().SetThreadErrorMode(1, None)


def serial(folder) -> str:
    """The number of the volume ``folder`` is on (it need not be there); "" = no such disk now, or it does not say."""
    if os.name != "nt":
        return ""
    _quietly()
    kernel, root, number = _kernel(), ctypes.create_unicode_buffer(1024), ctypes.c_uint32()
    if not kernel.GetVolumePathNameW(ctypes.c_wchar_p(str(folder)), root, len(root)):
        return ""
    known = kernel.GetVolumeInformationW(root, None, 0, ctypes.byref(number), None, None, None, 0)
    return f"{number.value:08X}" if known and number.value else ""


def own_letters(but="") -> list[str]:
    """The letters of this PC's disks and sticks, not of the network."""
    if os.name != "nt":
        return []
    return [letter for letter in _letters() if letter != but.upper() and _drive_type(letter) in (REMOVABLE, FIXED)]


def _inside(description: bytes) -> bool:
    """STORAGE_DEVICE_DESCRIPTOR: a known inner bus and no medium that is taken out."""
    return (
        len(description) >= 32 and not description[10] and int.from_bytes(description[28:32], "little") in INNER_BUSES
    )


def _for_data(partition: bytes) -> bool:
    """PARTITION_INFORMATION_EX: an ordinary data partition."""
    if len(partition) < 72:
        return False
    style = int.from_bytes(partition[:4], "little")
    if style == 1:
        special = int.from_bytes(partition[64:72], "little") & GPT_SPECIAL
        return uuid.UUID(bytes_le=partition[32:48]) == GPT_DATA and not special
    return style == 0 and partition[32] in MBR_DATA


def is_inner(letter: str) -> bool:
    """An ordinary data partition of a disk inside this PC. Whatever is not known is not one."""
    return (
        _drive_type(letter) == FIXED
        and _device(letter).lower().startswith("\\device\\harddiskvolume")
        and _inside(_control(letter, DEVICE_QUESTION, bytes(12)))
        and _for_data(_control(letter, PARTITION_QUESTION))
    )


def inner_letters(but=()) -> list[str]:
    """The letters of such disks, except those in ``but``."""
    if os.name != "nt":
        return []
    skip = {letter.upper() for letter in but}
    return [letter for letter in _letters() if letter not in skip and is_inner(letter)]
