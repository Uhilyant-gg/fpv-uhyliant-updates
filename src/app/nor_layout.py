"""The camera's NOR flash map for OpenIPC on the SigmaStar SSC30KQ, the U-Boot environment and the whole-chip image.

Used when the camera is flashed without the network (owner, 2026-12-04): over the UART console (U-Boot writes
the kernel and the root file system the station serves by TFTP) or with a CH341A programmer on the flash chip
(the station writes the whole chip). Both keep the camera's own boot loader (the first 256 KiB): only the
kernel, the root file system and the boot settings change, so the camera always boots the way it did.

The layouts are OpenIPC's (docs.openipc.org, «Sysupgrade»; the OpenFPV / QuadroFleet SSC30KQ guide):
  8 MiB chip:  boot 256k · env 64k · kernel 2048k @0x50000 · rootfs 5120k @0x250000 · rootfs_data
  16 MiB chip: boot 256k · env 64k · kernel 3072k @0x50000 · rootfs 10240k @0x350000 · rootfs_data
"""

from __future__ import annotations

import hashlib
import io
import tarfile
import zlib
from dataclasses import dataclass

KIB = 1024
MIB = 1024 * KIB
BOOT_SIZE = 256 * KIB
ENV_ADDR = 0x40000
ENV_SIZE = 64 * KIB
KERNEL_ADDR = 0x50000
# Where U-Boot loads a file it receives (the SSC30KQ's RAM; the OpenFPV guide's `tftp 0x21000000 ...`).
LOAD_ADDR = 0x21000000


@dataclass(frozen=True)
class Layout:
    flash: int
    kernel_size: int
    rootfs_addr: int
    rootfs_size: int

    @property
    def mtdparts(self) -> str:
        return (
            f"mtdparts=NOR_FLASH:256k(boot),64k(env),{self.kernel_size // KIB}k(kernel),"
            f"{self.rootfs_size // KIB}k(rootfs),-(rootfs_data)"
        )


LAYOUTS = {
    8 * MIB: Layout(8 * MIB, 0x200000, 0x250000, 0x500000),
    16 * MIB: Layout(16 * MIB, 0x300000, 0x350000, 0xA00000),
}


class FlashError(Exception):
    """A plain-language reason the station stops before writing anything."""


def layout_for(flash_size: int) -> Layout:
    """The layout for a chip of this size; a 32 MiB chip uses the 16 MiB layout (the rest is data)."""
    if flash_size >= 16 * MIB:
        return LAYOUTS[16 * MIB]
    if flash_size >= 8 * MIB:
        return LAYOUTS[8 * MIB]
    raise FlashError(f"Пам’ять камери замала ({flash_size // MIB} МБ): потрібно щонайменше 8 МБ")


def check_fits(layout: Layout, kernel: bytes, rootfs: bytes):
    if not kernel or not rootfs:
        raise FlashError("У прошивці немає ядра або файлової системи")
    if len(kernel) > layout.kernel_size:
        raise FlashError("Ядро прошивки більше за місце для нього на камері")
    if len(rootfs) > layout.rootfs_size:
        raise FlashError("Файлова система прошивки більша за місце для неї на камері")


# --- the firmware package -------------------------------------------------------------------------------
UIMAGE_MAGIC = b"'V"
SQUASHFS_MAGIC = b"hsqs"


def split_image(image: bytes) -> tuple[bytes, bytes]:
    """OpenIPC's «split» package (2026-12: firmware.bin.<soc>) is the kernel (a uImage at 0) and the root file
    system (squashfs, at a 64 KiB boundary after it) in one file: cut out each by its own header's size."""
    if image[:4] != UIMAGE_MAGIC or len(image) < 64:
        raise FlashError("Образ прошивки не схожий на образ OpenIPC (немає ядра на початку)")
    kernel_size = 64 + int.from_bytes(image[12:16], "big")
    start = (kernel_size + 0xFFFF) & ~0xFFFF
    at = image.find(SQUASHFS_MAGIC, start)
    if kernel_size > len(image) or at < 0 or at % 0x10000:
        raise FlashError("Образ прошивки не схожий на образ OpenIPC (немає файлової системи)")
    used = int.from_bytes(image[at + 40 : at + 48], "little")
    end = at + ((used + 0xFFF) & ~0xFFF)
    if used <= 0 or end > len(image):
        raise FlashError("Файлова система в образі прошивки пошкоджена")
    return image[:kernel_size], image[at:end]


def unpack_firmware(package: bytes, soc: str = "ssc30kq") -> tuple[bytes, bytes]:
    """The kernel and the root file system from OpenIPC's .tgz (uImage.<soc> + rootfs.squashfs.<soc>, or the
    «split» package's firmware.bin.<soc> checked by its .md5sum)."""
    try:
        with tarfile.open(fileobj=io.BytesIO(package), mode="r:*") as tar:
            files = {m.name.rsplit("/", 1)[-1]: m for m in tar.getmembers() if m.isfile()}
            kernel = files.get(f"uImage.{soc}")
            rootfs = files.get(f"rootfs.squashfs.{soc}")
            if kernel is not None and rootfs is not None:
                return tar.extractfile(kernel).read(), tar.extractfile(rootfs).read()
            whole = files.get(f"firmware.bin.{soc}")
            if whole is None:
                raise FlashError(f"У пакеті прошивки немає файлів для {soc}")
            image = tar.extractfile(whole).read()
            check = files.get(f"firmware.bin.{soc}.md5sum")
            if check is not None:
                expected = tar.extractfile(check).read().decode("ascii", "replace").split()[:1]
                if expected and expected[0].lower() != hashlib.md5(image).hexdigest():
                    raise FlashError("Пакет прошивки пошкоджено (контрольна сума)")
            return split_image(image)
    except (tarfile.TarError, OSError) as exc:
        raise FlashError("Пакет прошивки пошкоджено") from exc


# --- the U-Boot environment -------------------------------------------------------------------------------
def parse_env(blob: bytes) -> dict[str, str]:
    """The settings in an environment block (CRC32 + "name=value\\0..."), or {} when its CRC does not match."""
    if len(blob) < 8:
        return {}
    crc = int.from_bytes(blob[:4], "little")
    data = blob[4:]
    if zlib.crc32(data) & 0xFFFFFFFF != crc:
        return {}
    out = {}
    for item in data.split(b"\0"):
        if not item:
            break
        name, sep, value = item.partition(b"=")
        if sep:
            out[name.decode("latin-1")] = value.decode("latin-1")
    return out


ENV_SIZES = (ENV_SIZE, 0x8000, 0x4000, 0x2000, 0x1000)  # U-Boot's CONFIG_ENV_SIZE differs by vendor


def env_in(chip: bytes) -> dict[str, str]:
    """The boot settings block at 0x40000 of a chip or of its saved boot area ({} when none has a matching CRC)."""
    for size in ENV_SIZES:
        env = parse_env(chip[ENV_ADDR : ENV_ADDR + size])
        if env:
            return env
    return {}


def build_env(values: dict[str, str], size: int = ENV_SIZE) -> bytes:
    body = b"".join(f"{k}={v}".encode("latin-1") + b"\0" for k, v in values.items()) + b"\0"
    if len(body) > size - 4:
        raise FlashError("Налаштування завантаження не вміщаються")
    body = body.ljust(size - 4, b"\0")
    return (zlib.crc32(body) & 0xFFFFFFFF).to_bytes(4, "little") + body


def parse_printenv(text: str) -> dict[str, str]:
    """`printenv` output from the console: "name=value" lines."""
    out = {}
    for line in text.replace("\r", "").split("\n"):
        name, sep, value = line.partition("=")
        name = name.strip()
        if sep and name and " " not in name and not name.startswith("#"):
            out[name] = value
    return out


def boot_settings(old: dict[str, str], layout: Layout) -> dict[str, str]:
    """The camera's own settings with OpenIPC's boot: its memory split (LX_MEM, mma_heap) is kept from the
    camera, never guessed — without it the station stops."""
    old_args = old.get("bootargs", "")
    memlx = _arg(old_args, "LX_MEM") or old.get("memlx", "")
    heap = _arg(old_args, "mma_heap")
    memsz = old.get("memsz", "")
    if not heap and memsz:
        heap = f"mma_heap_name0,miu=0,sz={memsz}"
    if not memlx or not heap:
        raise FlashError(
            "Камера не сказала, як ділиться її пам’ять (LX_MEM): станція не прошиватиме навмання. "
            "Надішліть розробникам журнал з вікна прошивки."
        )
    args = (
        f"console=ttyS0,115200 panic=20 root=/dev/mtdblock3 init=/init {layout.mtdparts} "
        f"LX_MEM={memlx} mma_heap={heap}"
    )
    new = dict(old)
    new.update(
        {
            "bootargs": args,
            "bootcmd": f"sf probe 0; sf read {LOAD_ADDR:#x} {KERNEL_ADDR:#x} {layout.kernel_size:#x}; bootm {LOAD_ADDR:#x}",
            "kernaddr": f"{KERNEL_ADDR:#x}",
            "kernsize": f"{layout.kernel_size:#x}",
            "rootaddr": f"{layout.rootfs_addr:#x}",
            "rootsize": f"{layout.rootfs_size:#x}",
            "rootmtd": f"{layout.rootfs_size // KIB}k",
            "bootdelay": old.get("bootdelay") or "1",
        }
    )
    return new


def _arg(args: str, name: str) -> str:
    for part in args.split():
        key, sep, value = part.partition("=")
        if sep and key == name:
            return value
    return ""


# --- the whole chip (the programmer) ----------------------------------------------------------------------
def compose_image(original: bytes, kernel: bytes, rootfs: bytes, extra_env: dict | None = None) -> bytes:
    """The new contents of the whole chip: the camera's own boot loader, its settings with OpenIPC's boot (and
    ``extra_env``: what Uhiles reads at its first start), the kernel and the root file system; the data partition is
    cleared (the firmware's first start fills it)."""
    layout = layout_for(len(original))
    check_fits(layout, kernel, rootfs)
    env = parse_env(original[ENV_ADDR : ENV_ADDR + ENV_SIZE])
    if not env:
        raise FlashError(
            "На мікросхемі не знайшлися налаштування завантаження камери: схоже, прищепка сидить криво "
            "або це інша плата. Перевірте прищепку й прочитайте мікросхему ще раз."
        )
    image = bytearray(b"\xff" * len(original))
    image[:BOOT_SIZE] = original[:BOOT_SIZE]
    image[ENV_ADDR : ENV_ADDR + ENV_SIZE] = build_env(dict(boot_settings(env, layout), **(extra_env or {})))
    image[KERNEL_ADDR : KERNEL_ADDR + len(kernel)] = kernel
    image[layout.rootfs_addr : layout.rootfs_addr + len(rootfs)] = rootfs
    return bytes(image)


# --- the console (UART + TFTP) ------------------------------------------------------------------------------
def install_commands(
    layout: Layout, kernel_name: str, kernel: bytes, rootfs_name: str, rootfs: bytes, flash_size: int = 0
) -> list:
    """What U-Boot runs, step by step: each file is received, checked by its CRC32 in RAM, written, read back
    and checked again; then the data partition (the old overlay: settings, passwords, keys) is erased, so the
    camera starts as flashed from scratch (owner, 2026-12-05). Entries are (command, expected crc or None)."""
    check_fits(layout, kernel, rootfs)
    steps = []
    for name, data, addr, size in (
        (kernel_name, kernel, KERNEL_ADDR, layout.kernel_size),
        (rootfs_name, rootfs, layout.rootfs_addr, layout.rootfs_size),
    ):
        crc = zlib.crc32(data) & 0xFFFFFFFF
        steps += [
            (f"tftpboot {LOAD_ADDR:#x} {name}", None),
            (f"crc32 {LOAD_ADDR:#x} {len(data):#x}", crc),
            ("sf probe 0", None),
            (f"sf erase {addr:#x} {size:#x}", None),
            (f"sf write {LOAD_ADDR:#x} {addr:#x} {len(data):#x}", None),
            (f"sf read {LOAD_ADDR:#x} {addr:#x} {len(data):#x}", None),
            (f"crc32 {LOAD_ADDR:#x} {len(data):#x}", crc),
        ]
    data_addr = layout.rootfs_addr + layout.rootfs_size
    end = max(int(flash_size or 0), layout.flash)
    if end > data_addr:
        steps.append((f"sf erase {data_addr:#x} {end - data_addr:#x}", None))
    return steps
