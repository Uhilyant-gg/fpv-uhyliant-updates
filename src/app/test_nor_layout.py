"""nor_layout: OpenIPC's firmware packages."""

import pytest


def test_the_split_package_is_cut_into_kernel_and_rootfs():
    """OpenIPC's «split» package (2026-12): firmware.bin.<soc> = uImage at 0 + squashfs at a 64 KiB boundary."""
    import hashlib
    import io
    import struct
    import tarfile

    import nor_layout as nl

    body = b"k" * 70000
    kernel = b"\x27\x05\x19\x56" + bytes(8) + struct.pack(">I", len(body)) + bytes(48) + body
    rootfs = b"hsqs" + bytes(36) + struct.pack("<Q", 5000) + bytes(5000 - 48)
    image = kernel.ljust(0x20000, b"\xff") + rootfs.ljust(8192, b"\0") + b"\xff" * 1000
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in (
            ("firmware.bin.ssc30kq", image),
            ("firmware.bin.ssc30kq.md5sum", f"{hashlib.md5(image).hexdigest()}  firmware.bin.ssc30kq\n".encode()),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    got_kernel, got_rootfs = nl.unpack_firmware(out.getvalue())
    assert got_kernel == kernel and got_rootfs == rootfs.ljust(8192, b"\0")
    with pytest.raises(nl.FlashError):
        nl.split_image(b"not an image" * 10)
