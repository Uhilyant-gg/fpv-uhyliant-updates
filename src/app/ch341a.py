"""The CH341A programmer (USB 1a86:5512) and the SPI NOR flash chip under its SOIC-8 clip.

The CH341A's SPI mode as flashrom / ch341prog drive it: commands go to bulk endpoint 0x02, answers come from
0x82; SPI bytes travel least significant bit first (so each byte is reversed), 31 of them per 32-byte packet.
The chip side is the common SPI NOR command set (JEDEC ID 9F, read 03, write enable 06, status 05, page program
02, 64 KiB block erase D8), which every 8/16 MiB chip on these cameras speaks.

On Windows it works with either driver: WCH's own (CH341PAR / CH341WDM, the one most guides install — the
station then speaks through its CH341DLL) or WinUSB (Zadig; the station then speaks USB itself).
"""

from __future__ import annotations

import time

from nor_layout import FlashError

VENDOR, PRODUCT = 0x1A86, 0x5512
EP_OUT, EP_IN = 0x02, 0x82
PACKET = 32
CMD_SPI_STREAM = 0xA8
CMD_I2C_STREAM = 0xAA
CMD_UIO_STREAM = 0xAB
I2C_STM_SET = 0x60
I2C_STM_END = 0x00
UIO_STM_OUT = 0x80
UIO_STM_DIR = 0x40
UIO_STM_END = 0x20
UIO_STM_US = 0xC0
SPEED_750K = 0x03  # the fastest the CH341A's SPI stream takes reliably with a clip

PAGE = 256
BLOCK = 64 * 1024

# Known chips on these cameras (JEDEC ID → name, size); any other with a sane size code still works.
MAX_3BYTE = 16 << 20  # what 3-byte addresses reach

CHIPS = {
    0xC84017: ("GigaDevice GD25Q64", 8 << 20),
    0xC84018: ("GigaDevice GD25Q128", 16 << 20),
    0xEF4017: ("Winbond W25Q64", 8 << 20),
    0xEF4018: ("Winbond W25Q128", 16 << 20),
    0xC22017: ("Macronix MX25L64", 8 << 20),
    0xC22018: ("Macronix MX25L128", 16 << 20),
    0x204017: ("XMC XM25QH64", 8 << 20),
    0x204018: ("XMC XM25QH128", 16 << 20),
    0x1C7017: ("EON EN25QH64", 8 << 20),
    0x1C7018: ("EON EN25QH128", 16 << 20),
    0x0B4017: ("XTX XT25F64", 8 << 20),
    0x0B4018: ("XTX XT25F128", 16 << 20),
    0x5E4017: ("Zbit ZB25VQ64", 8 << 20),
    0x5E4018: ("Zbit ZB25VQ128", 16 << 20),
}

_REV = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


def reverse(data: bytes) -> bytes:
    return data.translate(_REV)


class UsbTransport:
    """pyusb (libusb) under the CH341A."""

    def __init__(self):
        try:
            import usb.core
            import usb.util
        except ImportError as exc:  # the package is part of the station's build
            raise FlashError("Модуль USB станції недоступний") from exc
        backend = None
        try:
            import libusb_package

            backend = libusb_package.get_libusb1_backend()
        except Exception:
            backend = None
        dev = usb.core.find(idVendor=VENDOR, idProduct=PRODUCT, backend=backend)
        if dev is None:
            raise FlashError("Програматор CH341A не видно: вставте його в USB")
        try:
            dev.set_configuration()
        except usb.core.USBError as exc:
            raise FlashError(
                "Програматор видно, але Windows не дає станції з ним працювати: потрібен драйвер WinUSB "
                "(один раз, кнопка «Поставити драйвер»)."
            ) from exc
        self._dev = dev

    def write(self, data: bytes):
        self._dev.write(EP_OUT, data, 2000)

    def read(self, size: int) -> bytes:
        out = b""
        while len(out) < size:
            out += bytes(self._dev.read(EP_IN, min(size - len(out), 4096), 2000))
        return out

    def close(self):
        import usb.util

        usb.util.dispose_resources(self._dev)


class DllSpi:
    """The programmer through WCH's own driver and its CH341DLL (CH341StreamSPI4): the chip select is handled
    by the driver for each call."""

    def __init__(self):
        import ctypes

        dll = None
        for name in ("CH341DLLA64.DLL", "CH341DLL.DLL"):
            try:
                dll = ctypes.WinDLL(name)
                break
            except (OSError, AttributeError):
                continue
        if dll is None:
            raise FlashError("Драйвер WCH для програматора не знайдено")
        self._dll = dll
        if dll.CH341OpenDevice(0) in (-1, 0xFFFFFFFF):
            raise FlashError("Програматор CH341A не відкривається: вийміть його з USB і вставте знову")
        dll.CH341SetStream(0, 0x80 | SPEED_750K)  # bit 7: SPI most significant bit first

    def transfer(self, out: bytes, read: int = 0) -> bytes:
        import ctypes

        data = out + b"\xff" * read
        buf = ctypes.create_string_buffer(data, len(data))
        if not self._dll.CH341StreamSPI4(0, 0x80, len(data), buf):
            raise FlashError("Програматор не відповів: перевірте USB")
        return buf.raw[len(out) :]

    def close(self):
        self._dll.CH341CloseDevice(0)


def open_programmer():
    """WinUSB (pyusb) first, then WCH's own driver; a plain reason when neither works."""
    errors = []
    try:
        return Ch341aSpi(UsbTransport())
    except FlashError as exc:
        errors.append(str(exc))
    try:
        return DllSpi()
    except FlashError as exc:
        errors.append(str(exc))
    if any("не видно" in e for e in errors[:1]) and not present():
        raise FlashError("Програматор CH341A не видно: вставте його в USB")
    raise FlashError(
        "Програматор видно, але немає драйвера. Натисніть «Поставити драйвер», запустіть SETUP і натисніть "
        "INSTALL (драйвер CH341 від WCH), потім вийміть програматор з USB і вставте знову."
    )


def present() -> bool:
    """Whether a CH341A is plugged in (seen even before its driver is right)."""
    try:
        import usb.core

        try:
            import libusb_package

            backend = libusb_package.get_libusb1_backend()
        except Exception:
            backend = None
        return usb.core.find(idVendor=VENDOR, idProduct=PRODUCT, backend=backend) is not None
    except Exception:
        return False


class Ch341aSpi:
    def __init__(self, transport):
        self._t = transport
        self._t.write(bytes([CMD_I2C_STREAM, I2C_STM_SET | SPEED_750K, I2C_STM_END]))
        self._pins(True)

    def _pins(self, enable: bool):
        self._t.write(bytes([CMD_UIO_STREAM, UIO_STM_OUT | 0x37, UIO_STM_DIR | (0x3F if enable else 0), UIO_STM_END]))

    def close(self):
        try:
            self._pins(False)
        finally:
            self._t.close()

    def transfer(self, out: bytes, read: int = 0) -> bytes:
        """One SPI transaction: chip select low, `out` then `read` dummy bytes, chip select high; returns the
        bytes that came back during the `read` part."""
        data = out + b"\xff" * read
        self._t.write(bytes([CMD_UIO_STREAM, UIO_STM_OUT | 0x37, UIO_STM_US | 2, UIO_STM_OUT | 0x36, UIO_STM_END]))
        got = b""
        # Many packets per USB write keep a whole-chip read to minutes.
        group = 31 * 32
        for start in range(0, len(data), group):
            part = data[start : start + group]
            buf = bytearray()
            for i in range(0, len(part), 31):
                chunk = part[i : i + 31]
                buf += bytes([CMD_SPI_STREAM]) + reverse(chunk)
            self._t.write(bytes(buf))
            got += reverse(self._t.read(len(part)))
        self._t.write(bytes([CMD_UIO_STREAM, UIO_STM_OUT | 0x37, UIO_STM_END]))
        return got[len(out) :]


class SpiNor:
    def __init__(self, spi, clock=time.monotonic, sleep=time.sleep):
        self._spi = spi
        self._clock = clock
        self._sleep = sleep

    def jedec(self) -> int:
        return int.from_bytes(self._spi.transfer(b"\x9f", 3), "big")

    def identify(self) -> tuple[str, int]:
        """The chip's name and size; refuses a missing or badly clipped chip (all 00 or FF)."""
        jid = self.jedec()
        if jid in (0, 0xFFFFFF):
            raise FlashError(
                "Мікросхема не відповідає. Перевірте прищепку: червоний провід — до точки (ніжка 1) на "
                "мікросхемі, прищепка сидить рівно на всіх 8 ніжках; живлення камери вимкнене."
            )
        if jid in CHIPS:
            return CHIPS[jid]
        size_code = jid & 0xFF
        if size_code > 0x18:
            # Over 16 MiB the chip needs 4-byte addresses; with 3-byte ones the writes wrap round onto its
            # start and wipe the camera's boot loader. The station does not write such chips.
            raise FlashError(
                f"Мікросхема більша за 16 МБ (JEDEC {jid:06X}): програматором станція таку не пише. "
                "Прошийте камеру через адаптер USB-UART."
            )
        if 0x16 <= size_code <= 0x18:
            return (f"JEDEC {jid:06X}", 1 << size_code)
        raise FlashError(f"Невідома мікросхема (JEDEC {jid:06X}): станція не ризикуватиме її писати")

    @staticmethod
    def _check_address(address: int, size: int = 1):
        if address < 0 or address + size > MAX_3BYTE:
            raise FlashError("Адреса поза першими 16 МБ мікросхеми: станція туди не пише")

    def read(self, address: int, size: int, progress=None) -> bytes:
        self._check_address(address, size)
        out = bytearray()
        step = 4096
        for off in range(0, size, step):
            n = min(step, size - off)
            a = address + off
            out += self._spi.transfer(bytes([0x03, (a >> 16) & 0xFF, (a >> 8) & 0xFF, a & 0xFF]), n)
            if progress:
                progress(off + n, size)
        return bytes(out)

    def _status(self) -> int:
        return self._spi.transfer(b"\x05", 1)[0]

    def _wait(self, timeout: float):
        end = self._clock() + timeout
        while self._status() & 1:
            if self._clock() > end:
                raise FlashError("Мікросхема не закінчила запис: перевірте прищепку")
            self._sleep(0.001)

    def _enable_write(self):
        self._spi.transfer(b"\x06")
        if not self._status() & 2:
            raise FlashError("Мікросхема не дозволяє запис (захист від запису або погана прищепка)")

    def erase_block(self, address: int):
        self._check_address(address, BLOCK)
        self._enable_write()
        self._spi.transfer(bytes([0xD8, (address >> 16) & 0xFF, (address >> 8) & 0xFF, address & 0xFF]))
        self._wait(5)

    def program_page(self, address: int, data: bytes):
        if data.count(0xFF) == len(data):
            return  # an erased page already reads all FF
        self._check_address(address, len(data))
        self._enable_write()
        self._spi.transfer(bytes([0x02, (address >> 16) & 0xFF, (address >> 8) & 0xFF, address & 0xFF]) + data)
        self._wait(0.1)

    def write_image(self, image: bytes, current: bytes, progress=None):
        """Write only the 64 KiB blocks that differ from what the chip holds, then read each back."""
        changed = [a for a in range(0, len(image), BLOCK) if image[a : a + BLOCK] != current[a : a + BLOCK]]
        for i, a in enumerate(changed):
            self.erase_block(a)
            block = image[a : a + BLOCK]
            for p in range(0, len(block), PAGE):
                self.program_page(a + p, block[p : p + PAGE])
            if self.read(a, len(block)) != block:
                raise FlashError(
                    f"Записане не збіглося з прочитаним (адреса {a:#x}). Прищепка могла зрушити: "
                    "не торкайтеся її й запустіть запис ще раз — станція допише лише те, що не збіглося."
                )
            if progress:
                progress(i + 1, len(changed))
        return len(changed)
