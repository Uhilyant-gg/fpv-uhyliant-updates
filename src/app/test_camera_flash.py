"""Flashing without the network: the flash map, U-Boot's console, the TFTP server, the CH341A and the wizard,
against simulated hardware (nothing here is verified on a real camera yet)."""

import io
import socket
import struct
import sys
import tarfile
import zlib
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

import camera_flash as cf
import ch341a
import nor_layout as nl
from nor_layout import FlashError
from tftp_server import TftpServer
from uboot_console import UbootSession, parse_crc, parse_flash

APP = QCoreApplication.instance() or QCoreApplication([])
MIB = nl.MIB
ENV = {
    "bootargs": "console=ttyS0,115200 root=/dev/mtdblock3 LX_MEM=0x7f00000 mma_heap=mma_heap_name0,miu=0,sz=0x1C00000",
    "bootcmd": "run vendor",
    "baudrate": "115200",
}


def factory_chip(size=16 * MIB):
    chip = bytearray(b"\xff" * size)
    chip[:0x1000] = bytes(range(256)) * 16  # the vendor's boot loader
    chip[nl.ENV_ADDR : nl.ENV_ADDR + nl.ENV_SIZE] = nl.build_env(ENV)
    chip[0x50000:0x60000] = b"\x11" * 0x10000  # the vendor's kernel
    return bytes(chip)


def package(kernel=b"K" * 300_000, rootfs=b"R" * 900_000):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in (("uImage.ssc30kq", kernel), ("rootfs.squashfs.ssc30kq", rootfs)):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


# --- the flash map --------------------------------------------------------------------------------------------
def test_env_round_trip_and_crc():
    blob = nl.build_env({"a": "1", "bootargs": "x y"})
    assert len(blob) == nl.ENV_SIZE and nl.parse_env(blob) == {"a": "1", "bootargs": "x y"}
    broken = b"\0" + blob[1:]
    assert nl.parse_env(broken) == {}, "a wrong CRC is not trusted"


# What a camera with Uhiles really has (E3822A, read from its chip 2026-12-24); U-Boot fills in the ${...} by «run setargs».
UHILES_ENV = {
    "baseaddr": "0x21000000",
    "bootargs": "console=ttyS0,115200 panic=20 root=/dev/mtdblock3 init=/init "
    "mtdparts=NOR_FLASH:256k(boot),64k(env),-(firmware) LX_MEM=${memlx} "
    "mma_heap=mma_heap_name0,miu=0,sz=${memsz} cma=2M",
    "bootcmd": "sf probe 0; setenv setargs setenv bootargs ${bootargs}; run setargs; "
    "sf read ${baseaddr} ${kernaddr} ${kernsize}; bootm ${baseaddr}",
    "bootdelay": "0",
    "kernaddr": "0x50000",
    "kernsize": "0x200000",
    "memlx": "0xFFE0000",
    "memsz": "0x9E9C000",
    "rootaddr": "0x250000",
    "rootmtd": "8192k",
    "rootsize": "0x500000",
    "soc": "ssc30kq",
}
UHILES_KERNEL = 0x1F6330  # v2.1.51


def layout(kernel=UHILES_KERNEL, rootfs=0x4D9000, size=16 * MIB):
    return nl.layout_for(size, b"k" * kernel, b"r" * rootfs)


def test_a_camera_that_starts_uhiles_keeps_its_boot_settings_to_the_letter():
    """Before 2026-12-24 «${memlx}» stayed and what fills it in was dropped: the kernel got no memory size."""
    assert nl.boot_settings(UHILES_ENV, layout()) == UHILES_ENV


def test_the_settings_an_older_station_broke_are_mended():
    broken = dict(
        UHILES_ENV,
        bootargs="console=ttyS0,115200 panic=20 root=/dev/mtdblock3 init=/init mtdparts=NOR_FLASH:256k(boot),64k(env),"
        "3072k(kernel),10240k(rootfs),-(rootfs_data) LX_MEM=${memlx} mma_heap=mma_heap_name0,miu=0,sz=${memsz}",
        bootcmd="sf probe 0; sf read 0x21000000 0x50000 0x300000; bootm 0x21000000",
        kernsize="0x300000",
        rootaddr="0x350000",
    )
    new = nl.boot_settings(broken, layout())
    assert {k: new[k] for k in ("bootargs", "bootcmd", "kernsize", "rootaddr")} == {
        k: UHILES_ENV[k] for k in ("bootargs", "bootcmd", "kernsize", "rootaddr")
    }


# What a camera with two copies of the firmware adds (its own uhupgrade writes them; here only the names matter).
TWO_COPIES_ENV = dict(
    UHILES_ENV,
    bootcmd="sf probe 0; run uh_pick; run uh_${uh_s}; run uh_${uh_o}; reset",
    uh_was=UHILES_ENV["bootcmd"],
    ethaddr="02:00:00:00:00:01",
    uh_flash="token",
    **{name: "x" for name in ("uh_ab", "uh_a", "uh_b", "uh_pat", "uh_pick", "uh_try", "uh_probe", "uh_noab", "uh_s")},
)


def two_copies_chip(env=None, lost=False, copy=None):
    import gzip
    import hashlib

    env = nl.build_env({**TWO_COPIES_ENV, "uh_ab": "1", **(env or {})})
    packed = gzip.compress(env)
    head = f"UHCOPY1 {len(packed)} {hashlib.sha256(packed).hexdigest()}".encode().ljust(127) + b"\n"
    chip = bytearray(b"\x22" * (16 * MIB))
    chip[nl.ENV_ADDR : nl.ENV_ADDR + nl.ENV_SIZE] = env if lost is False else lost
    chip[0xFD0000:0xFE0000] = (head + packed if copy is None else copy).ljust(0x10000, b"\xff")
    return bytes(chip)


def test_a_chip_written_from_scratch_forgets_the_two_copies():
    """A word left of them would answer for the next change: «uh_probe» without an answer = refused for good."""
    kernel, rootfs = b"K" * UHILES_KERNEL, b"R" * 900_000
    image = nl.compose_image(two_copies_chip(), kernel, rootfs, {"uh_id": "new"})
    env = nl.env_in(image)
    assert env == {**UHILES_ENV, "ethaddr": "02:00:00:00:00:01", "uh_flash": "token", "uh_id": "new"}
    assert set(image[0x250000 + len(rootfs) :]) == {0xFF}, "the second copy and its records are gone"


def test_lost_boot_settings_come_from_the_cameras_own_copy():
    kernel, rootfs = b"K" * UHILES_KERNEL, b"R" * 900_000
    blank = b"\xff" * nl.ENV_SIZE
    built_in = nl.build_env(
        {"bootargs": "LX_MEM=${memlx}", "bootcmd": "x", "kernsize": "0x200000"}
    )  # U-Boot saved them
    for lost in (blank, built_in):
        chip = two_copies_chip(lost=lost)
        assert nl.compose_image(chip, kernel, rootfs) == nl.compose_image(two_copies_chip(), kernel, rootfs)
        assert nl.env_in(chip)["ethaddr"] == "02:00:00:00:00:01", "told from another camera by its MAC"
    lost = two_copies_chip(lost=blank)
    good = lost[0xFD0000:0xFE0000].rstrip(b"\xff")
    for copy in (b"", good[:300], good[:200] + b"\0" + good[201:], good.replace(b"UHCOPY1", b"UHCOPY9")):
        with pytest.raises(FlashError, match="прищепка"):
            nl.compose_image(two_copies_chip(lost=blank, copy=copy), kernel, rootfs)


def test_u_boot_reads_room_for_a_larger_kernel_of_a_later_update():
    """An update over the network leaves «kernsize» as it is: one cut to today's kernel would cut the next one short."""
    new = nl.boot_settings(UHILES_ENV, layout(kernel=0x1E0000))
    assert (new["kernsize"], new["rootaddr"]) == ("0x200000", "0x230000")
    assert nl.boot_settings(UHILES_ENV, layout(kernel=0x210000))["kernsize"] == "0x210000"


def test_boot_settings_keep_the_cameras_memory_split():
    new = nl.boot_settings(ENV, layout())
    assert "LX_MEM=0x7f00000" in new["bootargs"] and "mma_heap=mma_heap_name0,miu=0,sz=0x1C00000" in new["bootargs"]
    assert "mtdparts=NOR_FLASH:256k(boot),64k(env),-(firmware) " in new["bootargs"] and new["baudrate"] == "115200"
    assert new["bootcmd"] == "sf probe 0; sf read ${baseaddr} ${kernaddr} ${kernsize}; bootm ${baseaddr}"
    assert (new["baseaddr"], new["kernaddr"], new["kernsize"]) == ("0x21000000", "0x50000", "0x200000")
    assert (
        "cma=2M" in new["bootargs"]
        and "cma=8M" in nl.boot_settings(dict(ENV, bootargs=ENV["bootargs"] + " cma=8M"), layout())["bootargs"]
    ), "the camera's own, else what Uhiles runs with everywhere"


@pytest.mark.parametrize(
    "env",
    [
        {"bootargs": "console=ttyS0"},
        {"bootargs": "LX_MEM=${memlx} mma_heap=x,sz=1"},  # nobody says how much ${memlx} is
        dict(UHILES_ENV, memsz=""),
        dict(UHILES_ENV, memlx="${memlx}"),
    ],
)
def test_an_unknown_memory_size_stops_before_anything_is_written(env):
    with pytest.raises(FlashError, match="LX_MEM"):
        nl.boot_settings(env, layout())


def test_the_parts_lie_where_the_kernel_looks_for_them():
    """The kernel finds the system at the first 64 KiB border behind itself (split_layout.c), its settings behind it."""
    for size in (8 * MIB, 16 * MIB, 32 * MIB):
        at = layout(size=size)
        assert (at.kernel_size, at.rootfs_addr, at.rootfs_size) == (0x200000, 0x250000, 0x4E0000)
    assert layout(kernel=0x1F0000).rootfs_addr == 0x240000 and layout(kernel=0x1F0001).rootfs_addr == 0x250000
    with pytest.raises(FlashError, match="замала"):
        layout(size=4 * MIB)
    with pytest.raises(FlashError, match="не вміщується"):
        layout(rootfs=0x580000, size=8 * MIB)
    with pytest.raises(FlashError, match="немає ядра"):
        nl.layout_for(8 * MIB, b"", b"r")


def test_compose_keeps_the_boot_loader_and_writes_openipc():
    chip = factory_chip()
    kernel, rootfs = nl.unpack_firmware(package())
    image = nl.compose_image(chip, kernel, rootfs)
    assert image[: nl.BOOT_SIZE] == chip[: nl.BOOT_SIZE], "the camera's own boot loader stays"
    assert image[0x50000 : 0x50000 + len(kernel)] == kernel and image[0xA0000 : 0xA0000 + len(rootfs)] == rootfs
    assert set(image[0xA0000 + len(rootfs) :]) == {0xFF}, "no old settings behind the new system"
    env = nl.parse_env(image[nl.ENV_ADDR : nl.ENV_ADDR + nl.ENV_SIZE])
    assert "LX_MEM=0x7f00000" in env["bootargs"]
    with pytest.raises(FlashError, match="прищепка"):
        nl.compose_image(b"\xff" * (16 * MIB), kernel, rootfs)


def test_install_commands_check_every_part_twice():
    kernel, rootfs = b"k" * 1000, b"r" * 3000
    steps = nl.install_commands(
        nl.layout_for(8 * MIB, kernel, rootfs), "uImage.ssc30kq", kernel, "rootfs.squashfs.ssc30kq", rootfs
    )
    commands = [c for c, _ in steps]
    assert commands[0] == "tftpboot 0x21000000 uImage.ssc30kq" and "sf erase 0x60000 0x10000" in commands
    assert commands[-1] == "sf erase 0x70000 0x790000", "the old settings go: from behind the system to the end"
    crcs = [crc for _, crc in steps if crc is not None]
    assert crcs == [zlib.crc32(kernel)] * 2 + [zlib.crc32(rootfs)] * 2


def test_unpack_refuses_a_foreign_package():
    with pytest.raises(FlashError):
        nl.unpack_firmware(b"not a tar")


# --- U-Boot's console ----------------------------------------------------------------------------------------
class FakeUboot:
    """A camera on the other end of the adapter: boot messages, then a prompt once interrupted."""

    def __init__(self, env=None, flash="SF: Detected gd25q128 with page size 256 Bytes, total 16 MiB"):
        self.out = bytearray(b"\r\nU-Boot 2015.01 (SigmaStar)\r\nHit any key to stop autoboot:  1 ")
        self.stopped = False
        self.line = b""
        self.env = dict(env or ENV)
        self.flash = flash
        self.ran = []

    def write(self, data):
        if not self.stopped:
            self.stopped = True
            self.out += b"\r\nSigmaStar # "
            return
        for byte in data:
            ch = bytes([byte])
            if ch == b"\r":
                cmd = self.line.decode()
                self.line = b""
                self.ran.append(cmd)
                self.out += cmd.encode() + b"\r\n" + self.answer(cmd).encode() + b"\r\nSigmaStar # "
            elif ch in (b"\x03", b"\x1b", b" ") and not self.line:
                continue
            else:
                self.line += ch

    def answer(self, cmd):
        if cmd == "sf probe 0":
            return self.flash
        if cmd == "printenv":
            return "\r\n".join(f"{k}={v}" for k, v in self.env.items())
        if cmd.startswith("ping"):
            return "host 192.168.1.10 is alive"
        return ""

    def read_some(self, timeout):
        data, self.out = bytes(self.out[:256]), self.out[256:]
        return data

    def close(self):
        pass


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.01
        return self.t


def test_console_stops_the_boot_and_answers():
    cam = FakeUboot()
    s = UbootSession(cam, clock=Clock())
    assert s.interrupt(5) == b"SigmaStar #"
    chip, size = parse_flash(s.run("sf probe 0"))
    assert chip == "gd25q128" and size == 16 * MIB
    assert "LX_MEM" in s.run("printenv")


def test_the_chip_name_from_the_cameras_own_words():
    text = "Flash is detected (0x0B05, 0xC8, 0x40, 0x18)\nSF: Detected nor0 with total size 16 MiB"
    assert parse_flash(text) == ("GigaDevice GD25Q128", 16 * MIB)


def test_a_silent_camera_says_which_wires_to_check():
    class Silent:
        def write(self, d):
            pass

        def read_some(self, t):
            return b""

    with pytest.raises(FlashError, match="TX"):
        UbootSession(Silent(), clock=Clock()).interrupt(1)


def test_crc_line():
    assert parse_crc("crc32 for 21000000 ... 21000fff ==> 1a2b3c4d") == 0x1A2B3C4D


# --- the TFTP server -------------------------------------------------------------------------------------------
def test_tftp_serves_the_file_with_a_bigger_block():
    data = bytes(range(256)) * 20
    server = TftpServer({"uImage.ssc30kq": data}, host="127.0.0.1", port=0).start()
    try:
        c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        c.settimeout(3)
        c.sendto(struct.pack("!H", 1) + b"uImage.ssc30kq\x00octet\x00blksize\x001024\x00", ("127.0.0.1", server.port))
        reply, peer = c.recvfrom(2048)
        assert struct.unpack("!H", reply[:2])[0] == 6, "the block size is agreed"
        c.sendto(struct.pack("!HH", 4, 0), peer)
        got = b""
        while True:
            reply, peer = c.recvfrom(4096)
            op, num = struct.unpack("!HH", reply[:4])
            assert op == 3
            got += reply[4:]
            c.sendto(struct.pack("!HH", 4, num), peer)
            if len(reply) - 4 < 1024:
                break
        assert got == data
    finally:
        server.stop()


# --- the CH341A and the chip -------------------------------------------------------------------------------------
class FakeCh341a:
    """The programmer and a SPI NOR chip behind it, at the USB protocol level."""

    def __init__(self, chip: bytes, jedec=0xC84018):
        self.mem = bytearray(chip)
        self.jedec = jedec
        self.cs = False
        self.mosi = bytearray()
        self.wel = False
        self.reply = bytearray()

    def _spi(self, byte):
        i = len(self.mosi)
        self.mosi.append(byte)
        cmd = self.mosi[0]
        if cmd == 0x9F and 1 <= i <= 3:
            return self.jedec.to_bytes(3, "big")[i - 1]
        if cmd == 0x05 and i >= 1:
            return 2 if self.wel else 0
        if cmd == 0x03 and i >= 4:
            addr = int.from_bytes(self.mosi[1:4], "big") + (i - 4)
            return self.mem[addr]
        return 0xFF

    def _end(self):
        m = self.mosi
        if m[:1] == b"\x06":
            self.wel = True
        elif m[:1] == b"\xd8" and self.wel:
            a = int.from_bytes(m[1:4], "big")
            self.mem[a : a + ch341a.BLOCK] = b"\xff" * ch341a.BLOCK
            self.wel = False
        elif m[:1] == b"\x02" and self.wel:
            a = int.from_bytes(m[1:4], "big")
            for k, b in enumerate(m[4:]):
                self.mem[a + k] &= b
            self.wel = False
        self.mosi = bytearray()

    def write(self, data):
        i = 0
        while i < len(data):
            op = data[i]
            if op == ch341a.CMD_I2C_STREAM:
                i += 3
            elif op == ch341a.CMD_UIO_STREAM:
                i += 1
                while data[i] != ch341a.UIO_STM_END:
                    if data[i] == ch341a.UIO_STM_OUT | 0x36:
                        self.cs, self.mosi = True, bytearray()
                    elif data[i] == ch341a.UIO_STM_OUT | 0x37 and self.cs:
                        self.cs = False
                        self._end()
                    i += 1
                i += 1
            elif op == ch341a.CMD_SPI_STREAM:
                chunk = data[i + 1 : i + 32]
                if self.mosi[:1] == b"\x03" and len(self.mosi) >= 4:  # a long read: many bytes at once
                    at = int.from_bytes(self.mosi[1:4], "big") + len(self.mosi) - 4
                    self.mosi += chunk
                    self.reply += ch341a.reverse(bytes(self.mem[at : at + len(chunk)]))
                else:
                    for b in ch341a.reverse(chunk):
                        self.reply.append(ch341a.reverse(bytes([self._spi(b)]))[0])
                i += 1 + len(chunk)
            else:
                raise AssertionError(f"unknown command {op:#x}")

    def read(self, size):
        out = bytes(self.reply[:size])
        del self.reply[:size]
        return out

    def close(self):
        pass


def test_spi_nor_identifies_reads_and_writes_only_what_changed():
    chip = factory_chip(8 * MIB)
    fake = FakeCh341a(chip, jedec=0xEF4017)
    nor = ch341a.SpiNor(ch341a.Ch341aSpi(fake))
    assert nor.identify() == ("Winbond W25Q64", 8 * MIB)
    assert nor.read(0x40000, 16) == chip[0x40000 : 0x40000 + 16]
    image = bytearray(chip)
    image[0x60000:0x60010] = b"\x42" * 16
    assert nor.write_image(bytes(image), chip) == 1, "one 64 KiB block changed"
    assert bytes(fake.mem) == bytes(image)


def test_an_unclipped_chip_is_refused():
    nor = ch341a.SpiNor(ch341a.Ch341aSpi(FakeCh341a(b"\xff" * MIB, jedec=0xFFFFFF)))
    with pytest.raises(FlashError, match="червоний провід"):
        nor.identify()


# --- the programmer's Windows driver -----------------------------------------------------------------------------
def usb_library(monkeypatch, error):
    """pyusb with a CH341A plugged in, which answers set_configuration with this error."""
    import types

    class Device:
        def set_configuration(self):
            raise error

    core = types.SimpleNamespace(find=lambda **_: Device(), USBError=type("USBError", (OSError,), {}))
    usb = types.ModuleType("usb")
    usb.core, usb.util = core, types.SimpleNamespace(dispose_resources=lambda dev: None)
    for name, module in (("usb", usb), ("usb.core", core), ("usb.util", usb.util)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(ch341a, "windows_problem", lambda: None)


class WchDll:
    """WCH's CH341DLL with a chip behind it: 4004 bytes in one call and more it refuses, as the real one did."""

    def __init__(self, chip, opens=True):
        self.chip, self.opens = FakeCh341a(chip), opens

    def CH341OpenDevice(self, _index):
        return 1 if self.opens else -1

    def CH341SetStream(self, _index, _mode):
        return 1

    def CH341CloseDevice(self, _index):
        pass

    def CH341StreamSPI4(self, _index, _select, size, buffer):
        if size >= 4004:
            return 0
        self.chip.mosi = bytearray()
        buffer.raw = bytes(self.chip._spi(b) for b in buffer.raw[:size])
        self.chip._end()
        return 1


def wch_driver(monkeypatch, dll):
    import ctypes

    def load(name, *_args, **_kwargs):
        if dll is None or "341" not in name:
            raise OSError(name)
        return dll

    monkeypatch.setattr(ctypes, "WinDLL", load, raising=False)


def test_a_programmer_without_a_driver_is_said_in_plain_words(monkeypatch):
    usb_library(monkeypatch, NotImplementedError("Operation not supported or unimplemented on this platform"))
    wch_driver(monkeypatch, None)
    with pytest.raises(FlashError, match="не має для нього драйвера.*Поставити драйвер"):
        ch341a.open_programmer()


def test_wchs_driver_is_used_when_winusb_is_not_there_and_reads_the_chip(monkeypatch):
    chip = factory_chip(8 * MIB)
    usb_library(monkeypatch, NotImplementedError("Operation not supported or unimplemented on this platform"))
    wch_driver(monkeypatch, WchDll(chip))
    assert ch341a.SpiNor(ch341a.open_programmer()).read(0x3F000, 0x3000) == chip[0x3F000:0x42000]


def test_a_driver_that_does_not_open_is_not_called_missing(monkeypatch):
    usb_library(monkeypatch, NotImplementedError("no"))
    wch_driver(monkeypatch, WchDll(b"", opens=False))
    with pytest.raises(FlashError, match="Драйвер є, але програматор не відкривається"):
        ch341a.open_programmer()


def test_the_window_says_the_driver_is_missing_by_itself_and_goes_on_when_it_came(tmp_path, monkeypatch):
    problem = [None]  # Windows' word: not plugged in; 28 = no driver; 0 = works
    tries = []
    monkeypatch.setattr(ch341a, "windows_problem", lambda: problem[0])
    monkeypatch.setitem(sys.modules, "usb", None)

    def programmer():
        tries.append(1)
        return ch341a.Ch341aSpi(FakeCh341a(factory_chip(8 * MIB)))

    wiz = cf.CameraFlash(None, tmp_path, run_async=False, spi_open=programmer, ports=lambda: [])
    wiz.begin("clip")
    wiz.next()
    wiz.confirmVoltage(True)
    wiz.next()
    wiz.refresh()
    assert wiz.steps[wiz.step]["key"] == "driver" and not wiz.message, "nothing is plugged in yet"
    problem[0] = 28
    wiz.refresh()
    said = []
    wiz.changed.connect(lambda: said.append(wiz.message))
    wiz.refresh()
    assert wiz.driverMissing and wiz.message == ch341a.NO_DRIVER and not wiz.messageOk
    assert not said and not tries, "said once: the text does not blink, the programmer is not opened in vain"
    problem[0] = 0
    wiz.refresh()
    assert wiz.steps[wiz.step]["key"] == "clip" and len(tries) == 1, wiz.message


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own device list")
def test_windows_is_asked_without_an_error():
    assert ch341a.windows_problem() is None or ch341a.windows_problem() >= 0


# --- the wizard ---------------------------------------------------------------------------------------------------
class Key:
    """The station's SSH key: Uhiles takes keys only; written into U-Boot's settings with the boot settings."""

    def public_line(self):
        return "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIStation station"


class Acq:
    def __init__(self, tmp_path):
        self.path = tmp_path / "fw.tgz"
        self.path.write_bytes(package())

    def fetch_own(self, platform):
        assert platform == "ssc30kq"
        return str(self.path)

    def fetch_own_bytes(self, platform):
        return self.path.read_bytes()


def test_the_programmer_way_from_the_clip_to_a_written_chip(tmp_path):
    fake = FakeCh341a(factory_chip(8 * MIB), jedec=0xC84017)
    wiz = cf.CameraFlash(
        Acq(tmp_path),
        tmp_path / "backups",
        ssh_key=Key(),
        run_async=False,
        spi_open=lambda: ch341a.Ch341aSpi(fake),
        ports=lambda: [],
    )
    wiz.begin("clip")
    wiz.next()  # what is needed
    wiz.next()
    assert wiz.step == 1 and not wiz.messageOk, "the 3.3 V question must be answered"
    wiz.confirmVoltage(True)
    wiz.next()
    wiz.next()  # the driver: the programmer opens
    assert wiz.steps[wiz.step]["key"] == "clip", wiz.message
    wiz.next()
    assert "GD25Q64" in wiz.message
    wiz.next()  # backup: read twice, saved
    assert wiz.backupPath and (tmp_path / "backups").exists()
    wiz.next()  # flash
    assert wiz.steps[wiz.step]["key"] == "done", wiz.message
    kernel, rootfs = nl.unpack_firmware(package())
    assert bytes(fake.mem[0x50000 : 0x50000 + len(kernel)]) == kernel
    assert b"uh_keys=" in bytes(fake.mem) and b"uh_id=" in bytes(fake.mem), "the station's key for Uhiles' first start"


def test_the_console_way_stops_and_reads_the_camera(tmp_path):
    cam = FakeUboot()
    ports = [{"name": "COM7", "label": "USB-SERIAL CH340 (COM7)"}]
    wiz = cf.CameraFlash(
        Acq(tmp_path), tmp_path / "b", ssh_key=Key(), run_async=False, serial_open=lambda name: cam, ports=lambda: ports
    )
    wiz.open()
    wiz.begin("uart")
    wiz.next()  # what is needed
    wiz.refresh()  # the adapter is seen: the step moves on by itself
    assert wiz.steps[wiz.step]["key"] == "wires"
    wiz.next()
    wiz.next()  # power on: interrupted, the flash and the settings read
    assert "16 МБ" in wiz.message and wiz.steps[wiz.step]["key"] == "network", wiz.message
    wiz.close()


def test_md_dump_parsing():
    text = "21000000: 00 01 02 03 04 05 06 07 08 09 0a 0b 0c 0d 0e 0f    ................\n21000010: 10 11"
    assert cf._parse_md(text, 0x21000000, 18) == bytes(range(18))
    with pytest.raises(FlashError):
        cf._parse_md(text, 0x21000000, 32)


def test_a_chip_over_16_mib_is_refused_before_anything_is_written():
    """3-byte addresses wrap at 16 MiB: writing a 32 MiB chip would wipe its boot loader."""
    for jedec in (0xEF4019, 0xC84019, 0x204020):
        nor = ch341a.SpiNor(ch341a.Ch341aSpi(FakeCh341a(b"\xff" * MIB, jedec=jedec)))
        with pytest.raises(FlashError, match="16 МБ"):
            nor.identify()
    nor = ch341a.SpiNor(ch341a.Ch341aSpi(FakeCh341a(b"\xff" * MIB, jedec=0xEF4017)))
    with pytest.raises(FlashError):
        nor.erase_block(16 * MIB)


class ConsoleSession:
    """U-Boot over the adapter at the command level: the boot area in RAM after `sf read`, the settings."""

    def __init__(self, boot: bytes, env: dict, read_answer="SF: 327680 bytes @ 0x0 Read: OK", save_answer=None):
        self.boot, self.env, self.ran = boot, dict(env), []
        self.read_answer = read_answer
        self.save_answer = (
            save_answer or "Saving Environment to SPI Flash...\nErasing SPI flash...Writing to SPI flash...done"
        )
        self.saved = None

    def run(self, cmd, timeout=10):
        self.ran.append(cmd)
        if cmd.startswith("sf read") and cmd.endswith(f"0 {cf.BACKUP_BOOT_SIZE:#x}"):
            return self.read_answer
        if cmd.startswith("md.b"):
            _, addr, size = cmd.split()
            off, n = int(addr, 16) - nl.LOAD_ADDR, int(size, 16)
            lines = []
            for i in range(0, n, 16):
                row = self.boot[off + i : off + i + 16]
                lines.append(f"{nl.LOAD_ADDR + off + i:08x}: " + " ".join(f"{b:02x}" for b in row))
            return "\n".join(lines)
        if cmd.startswith("setenv "):
            name, _, value = cmd[7:].partition(" ")
            self.env[name] = value.strip("'")
            if not value:
                del self.env[name]
            return ""
        if cmd == "saveenv":
            self.saved = dict(self.env)
            return self.save_answer
        if cmd.startswith("printenv "):
            name = cmd.split()[1]
            return f"{name}={(self.saved or {}).get(name, '')}"
        if cmd.startswith("crc32"):
            return ""
        return ""


class Port:
    def __init__(self):
        self.sent = b""

    def write(self, data):
        self.sent += data

    def close(self):
        pass


def console_wizard(tmp_path, session):
    wiz = cf.CameraFlash(Acq(tmp_path), tmp_path / "b", ssh_key=Key(), run_async=False, ports=lambda: [])
    wiz._session, wiz._flash, wiz._env = session, ("gd25q128", 16 * MIB), dict(ENV)
    return wiz


def test_console_backup_needs_an_ok_read_and_the_boot_settings(tmp_path):
    boot = bytes(factory_chip(16 * MIB)[: cf.BACKUP_BOOT_SIZE])
    wiz = console_wizard(tmp_path, ConsoleSession(boot, ENV, read_answer="SF: probe failed"))
    with pytest.raises(FlashError, match="OK"):
        wiz._uart_backup()
    garbage = bytes(cf.BACKUP_BOOT_SIZE)  # read "worked" but no settings block where U-Boot keeps it
    wiz = console_wizard(tmp_path, ConsoleSession(garbage, ENV))
    with pytest.raises(FlashError, match="0x40000"):
        wiz._uart_backup()
    assert not wiz.backupPath
    wiz = console_wizard(tmp_path, ConsoleSession(boot, ENV))
    wiz._uart_backup()
    assert Path(wiz.backupPath).read_bytes() == boot


def test_console_flash_resets_only_after_the_settings_are_saved_and_read_back(tmp_path, monkeypatch):
    import tftp_server

    class Server:
        def __init__(self, *a, **k):
            pass

        def start(self):
            return self

        def stop(self):
            pass

    monkeypatch.setattr(tftp_server, "TftpServer", Server)
    monkeypatch.setattr(nl, "install_commands", lambda *a: [])
    boot = bytes(factory_chip(16 * MIB)[: cf.BACKUP_BOOT_SIZE])
    for answer in ("Saving Environment to SPI Flash...\n## Error: write failed", "Saving Environment to SPI Flash..."):
        session = ConsoleSession(boot, ENV, save_answer=answer)
        wiz = console_wizard(tmp_path, session)
        wiz._backup_path, wiz._net, wiz._port = "x", ("192.168.1.10", "192.168.1.11"), Port()
        with pytest.raises(FlashError, match="збереження"):
            wiz._uart_flash()
        assert b"reset" not in wiz._port.sent
    session = ConsoleSession(boot, ENV)
    wiz = console_wizard(tmp_path, session)
    port = Port()
    wiz._backup_path, wiz._net, wiz._port = "x", ("192.168.1.10", "192.168.1.11"), port
    wiz._uart_flash()
    assert b"reset" in port.sent and "printenv bootcmd" in session.ran
    two = {**TWO_COPIES_ENV, "uh_ab": "1"}  # a camera with two copies of the firmware: one again, not a word left
    session = ConsoleSession(boot, two)
    wiz = console_wizard(tmp_path, session)
    wiz._env, wiz._backup_path, wiz._net, wiz._port = two, "x", ("192.168.1.10", "192.168.1.11"), Port()
    wiz._uart_flash()
    assert not [name for name in session.saved if nl.TWO_COPIES.fullmatch(name)]
    assert session.saved["uh_flash"] == "token" and session.saved["bootcmd"] == UHILES_ENV["bootcmd"]


def test_every_flashing_picture_is_there_and_packaged():
    import re
    from pathlib import Path

    here = Path(__file__).resolve().parent
    panel = (here / "CameraFlashPanel.qml").read_text(encoding="utf-8")
    kinds = set(re.findall(r':\s*"(adapter|uart|network|ch341a|clip)"', panel))
    assert kinds == {"adapter", "uart", "network", "ch341a", "clip"}
    for kind in kinds:
        assert (here / "flashart" / f"{kind}.png").stat().st_size > 10_000, kind
    for workflow in ("automated-ota.yml", "windows-first-run-acceptance.yml"):
        text = (here.parents[1] / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
        assert '--add-data "src/app/flashart;flashart"' in text, workflow


def test_the_console_stops_when_u_boot_names_another_chip():
    cf.check_chip({"soc": "ssc30kq"})
    cf.check_chip({"soc": "SSC33x"})  # a family proves nothing: the memory split decides next
    cf.check_chip({})
    for other in ("ssc338q", "gk7205v300"):
        with pytest.raises(FlashError, match=other.upper()):
            cf.check_chip({"soc": other})


@pytest.mark.parametrize(
    "named, said",
    [
        ({"soc": "ssc338q"}, "SSC338Q"),
        ({"soc": "ssc30kq", "sensor": "imx415"}, "IMX415"),
        ({"sensor": "gc4653"}, "GC4653"),
        ({"sensor": "os04a10"}, "OS04A10"),
        ({"sensor": "jxf37"}, "JXF37"),
    ],
)
def test_the_programmer_refuses_another_chip_or_sensor(tmp_path, named, said):
    """Audit 2.1.48, U2 and U3: only the console asked for the chip, and nobody for the sensor."""
    chip = bytearray(factory_chip(8 * MIB))
    chip[nl.ENV_ADDR : nl.ENV_ADDR + nl.ENV_SIZE] = nl.build_env({**ENV, **named})
    fake = FakeCh341a(bytes(chip), jedec=0xC84017)
    wiz = cf.CameraFlash(
        Acq(tmp_path),
        tmp_path / "backups",
        ssh_key=Key(),
        run_async=False,
        spi_open=lambda: ch341a.Ch341aSpi(fake),
        ports=lambda: [],
    )
    wiz.begin("clip")
    wiz.next()
    wiz.confirmVoltage(True)
    for _ in range(6):
        wiz.next()
    assert said in wiz.message and not wiz.messageOk
    assert wiz.steps[wiz.step]["key"] == "backup"
    assert bytes(fake.mem) == bytes(chip), "nothing written"
    wiz._original = bytes(chip)  # and the writing itself asks again
    with pytest.raises(FlashError, match=said):
        wiz._clip_flash()
    assert bytes(fake.mem) == bytes(chip)


def test_the_console_stops_when_u_boot_names_another_sensor(tmp_path):
    cam = FakeUboot(env={**ENV, "soc": "ssc30kq", "sensor": "imx415"})
    ports = [{"name": "COM7", "label": "USB-SERIAL CH340 (COM7)"}]
    wiz = cf.CameraFlash(
        Acq(tmp_path), tmp_path / "b", ssh_key=Key(), run_async=False, serial_open=lambda name: cam, ports=lambda: ports
    )
    wiz.open()
    wiz.begin("uart")
    wiz.next()
    wiz.refresh()
    wiz.next()
    wiz.next()
    assert "IMX415" in wiz.message and not wiz.messageOk
    wiz.close()


def test_a_sensor_that_is_ours_or_not_named_is_no_reason_to_refuse():
    for sensor in ("imx335", "IMX335_fpv", "", "auto", "unknown"):
        cf.check_chip({"soc": "ssc30kq", "sensor": sensor})


def test_every_way_of_flashing_knows_the_same_sensors():
    import camera_reflash
    import camera_sensor

    for name in ("os04a10", "jxf37", "jxf23", "sc3336", "IMX415", "gc4653_mipi"):
        plain = name.lower().split("_")[0]
        assert camera_sensor.other(name) == plain and camera_reflash.other_sensor(f"env {name}") == plain
        with pytest.raises(FlashError, match=plain.upper()):
            cf.check_chip({"sensor": name})
    for name in ("imx335", "imx335_mipi", "", "auto", "unknown", "config", "sensor0"):
        assert camera_sensor.other(name) == "" == camera_reflash.other_sensor(f"env {name}")
