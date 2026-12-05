"""The virtual camera's own test firmware (owner, 2026-12-05: «Додавання камери» testable from end to end).

The station flashes a camera from scratch with OpenIPC's official package; the virtual camera cannot run it, and
its sysupgrade stand-in needs only the two files. So the virtual camera offers its own small package on its control
port (GET /vcam/firmware.tgz, its size and SHA-256 in /vcam/state «testFirmware»). The station takes it only from
the camera that answers as virtual on its own address and sends it only back to that same camera: it is never in
the official catalog and never reaches real hardware.
"""

from __future__ import annotations

import hashlib
import io
import struct
import tarfile
import zlib

PATH = "/vcam/firmware.tgz"
PLATFORM = "ssc30kq"


def _uimage(body: bytes, name: bytes = b"Linux-virtual-ssc30kq") -> bytes:
    header = struct.pack(
        ">IIIIIIIBBBB32s",
        0x27051956,
        0,
        0,
        len(body),
        0x20008000,
        0x20008000,
        zlib.crc32(body) & 0xFFFFFFFF,
        5,
        2,
        2,
        0,
        name.ljust(32, b"\0"),
    )
    return header + body


def build() -> bytes:
    """The same bytes every time (so its SHA-256 is stable): a uImage and a squashfs-looking root file system."""
    kernel = _uimage(b"virtual camera kernel\n" * 200)
    rootfs = b"hsqs" + bytes(36) + struct.pack("<Q", 8192) + bytes(8192 - 48)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in ((f"uImage.{PLATFORM}", kernel), (f"rootfs.squashfs.{PLATFORM}", rootfs)):
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            tar.addfile(info, io.BytesIO(data))
    # gzip writes the time into its header: make it fixed too.
    data = bytearray(out.getvalue())
    data[4:8] = b"\0\0\0\0"
    return bytes(data)


PACKAGE = build()


def info() -> dict:
    return {
        "platform": PLATFORM,
        "path": PATH,
        "size": len(PACKAGE),
        "sha256": hashlib.sha256(PACKAGE).hexdigest(),
    }
