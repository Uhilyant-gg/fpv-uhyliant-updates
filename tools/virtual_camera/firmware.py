"""The virtual camera's own test firmware (owner, 2026-12-05: «Додавання камери» testable from end to end).

The station flashes a camera from scratch with OpenIPC's official package; the virtual camera cannot run it, and
its sysupgrade stand-in needs only the two files. So the virtual camera offers its own small package on its control
port (GET /vcam/firmware.tgz, its size and SHA-256 in /vcam/state «testFirmware»). The station takes it only from
the camera that answers as virtual on its own address and sends it only back to that same camera: it is never in
the official catalog and never reaches real hardware.

A second package stands for OUR own image (own_firmware; GET /vcam/firmware-uhyliant.tgz, «testFirmwareOwn»): its
kernel's uImage name says «uhyliant». The sysupgrade stand-in looks at the flashed package (kind_of) and the camera
comes back with that firmware (camera.py).
"""

from __future__ import annotations

import hashlib
import io
import struct
import tarfile
import zlib

from . import rootfs as camera_files

PATH = "/vcam/firmware.tgz"
PATH_OWN = "/vcam/firmware-uhyliant.tgz"
PLATFORM = "ssc30kq"
OFFICIAL, OURS = "official", "uhyliant"  # the factory state; own_firmware.OURS = Uhiles
NAMES = {OFFICIAL: b"Linux-virtual-ssc30kq", OURS: b"Linux-virtual-uhyliant"}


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


def build(kind: str = OFFICIAL, copies: bool = False) -> bytes:
    """The same bytes every time (so its SHA-256 is stable): a uImage and a squashfs-looking root file system.
    copies: our firmware that can keep two copies of itself (its uhupgrade and version lie beside the image)."""
    kernel = _uimage(b"virtual camera kernel\n" * 200, NAMES[kind])
    rootfs = b"hsqs" + bytes(36) + struct.pack("<Q", 8192) + bytes(8192 - 48)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz", format=tarfile.USTAR_FORMAT) as tar:
        parts = [(f"uImage.{PLATFORM}", kernel), (f"rootfs.squashfs.{PLATFORM}", rootfs)]
        if copies:
            parts += [("uhupgrade", camera_files.UHUPGRADE.encode()), ("uhversion", camera_files.OWN_VERSION.encode())]
        for name, data in parts:
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            tar.addfile(info, io.BytesIO(data))
    # gzip writes the time into its header: make it fixed too.
    data = bytearray(out.getvalue())
    data[4:8] = b"\0\0\0\0"
    return bytes(data)


PACKAGE = build()
PACKAGE_OWN = build(OURS)
PACKAGE_COPIES = build(OURS, copies=True)


def package(kind: str = OFFICIAL, copies: bool = False) -> bytes:
    return PACKAGE if kind != OURS else PACKAGE_COPIES if copies else PACKAGE_OWN


def info(kind: str = OFFICIAL, copies: bool = False) -> dict:
    offered = package(kind, copies)
    return {
        "platform": PLATFORM,
        "path": PATH_OWN if kind == OURS else PATH,
        "size": len(offered),
        "sha256": hashlib.sha256(offered).hexdigest(),
    }


def has_copies(package: bytes) -> bool:
    """The flashed package is a firmware that can keep two copies of itself."""
    try:
        with tarfile.open(fileobj=io.BytesIO(package), mode="r:*") as tar:
            return "uhupgrade" in tar.getnames()
    except (tarfile.TarError, OSError):
        return False


def kind_of(package: bytes) -> str:
    """Which firmware a flashed package is: OURS when its kernel's uImage name says so, else OFFICIAL (any other
    package, the real official ones included)."""
    try:
        with tarfile.open(fileobj=io.BytesIO(package), mode="r:*") as tar:
            member = next((m for m in tar.getmembers() if m.isfile() and m.name.startswith("uImage.")), None)
            header = tar.extractfile(member).read(64) if member is not None else b""
    except (tarfile.TarError, OSError):
        return OFFICIAL
    if len(header) < 64 or struct.unpack(">I", header[:4])[0] != 0x27051956:
        return OFFICIAL
    return OURS if b"uhyliant" in header[32:64] else OFFICIAL
