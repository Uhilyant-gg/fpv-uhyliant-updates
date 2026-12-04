"""The camera's boot loader (U-Boot) through a USB-UART adapter: stop it at power-on, ask it, give it commands.

Any USB-UART adapter (CH340, CP2102, FTDI, PL2303…) at 115200 8N1 (OpenIPC «Installation»). The pilot powers
the camera after the station starts listening; the station keeps sending Ctrl-C / Enter / Esc (the keys boot
loaders wait for) until a prompt answers, so nobody has to press anything at the right moment.
"""

from __future__ import annotations

import re
import time

from nor_layout import FlashError

BAUD = 115200
INTERRUPT_KEYS = (b"\x03", b"\r", b"\x1b", b" ")
# A U-Boot prompt at the end of what came: "SigmaStar # ", "=> ", "OpenIPC # ", "hisilicon # "...
PROMPT_RE = re.compile(rb"(?:^|[\r\n])([A-Za-z0-9_\-]*\s?[#>]|=>) ?$")
LINUX_RE = re.compile(rb"Starting kernel|Linux version|login:")


class SerialPort:
    """pyserial behind the small interface the session uses (write / read_some)."""

    def __init__(self, name, baud=BAUD):
        import serial  # pyserial

        self._port = serial.Serial(name, baud, timeout=0.05)

    def write(self, data: bytes):
        self._port.write(data)

    def read_some(self, timeout: float) -> bytes:
        self._port.timeout = timeout
        waiting = self._port.in_waiting
        return self._port.read(waiting or 1)

    def close(self):
        self._port.close()


class UbootSession:
    def __init__(self, port, clock=time.monotonic, log=None):
        self._port = port
        self._clock = clock
        self._log = log or (lambda text: None)
        self.prompt = b""
        self.banner = b""

    def _read(self, timeout=0.05) -> bytes:
        data = self._port.read_some(timeout)
        if data:
            self._log(data.decode("latin-1", "replace"))
        return data

    def interrupt(self, wait_s: float = 90.0, on_boot=None) -> bytes:
        """Wait for the camera to start and stop it in the boot loader. on_boot() is called once the first
        characters come (the adapter and the wires are right)."""
        end = self._clock() + wait_s
        seen = b""
        started = False
        key = 0
        while self._clock() < end:
            data = self._read(0.02)
            if data:
                seen = (seen + data)[-4096:]
                self.banner = (self.banner + data)[-16384:]
                if not started:
                    started = True
                    if on_boot:
                        on_boot()
            if started:
                self._port.write(INTERRUPT_KEYS[key % len(INTERRUPT_KEYS)])
                key += 1
                tail = seen.rstrip(b"\x00")
                m = PROMPT_RE.search(tail[-64:])
                if m and not LINUX_RE.search(seen[-512:]):
                    # Make sure it is a prompt: an empty line gives the same prompt back.
                    self._port.write(b"\r")
                    answer = self._collect(1.0)
                    m2 = PROMPT_RE.search(answer.rstrip()[-64:] + b" ")
                    if m2:
                        self.prompt = m.group(1).strip()
                        self._drain()
                        return self.prompt
                if LINUX_RE.search(seen[-512:]):
                    raise FlashError(
                        "Камера проскочила завантажувач і вже запускає систему. Вимкніть живлення камери, "
                        "зачекайте 3 секунди й увімкніть знову — станція спробує ще раз."
                    )
        if not started:
            raise FlashError(
                "Камера мовчить. Перевірте: TX адаптера — до RX камери, RX — до TX, GND — до GND; "
                "живлення камери ввімкнене. Часто допомагає поміняти місцями TX і RX."
            )
        raise FlashError("Камера відповідає, але завантажувач не зупинився. Вимкніть і ввімкніть її ще раз.")

    def _collect(self, timeout) -> bytes:
        out = b""
        end = self._clock() + timeout
        while self._clock() < end:
            out += self._read(0.05)
        return out

    def _drain(self):
        self._collect(0.3)

    def run(self, command: str, timeout: float = 10.0) -> str:
        """Send one command and return what it printed (without the echo and the prompt)."""
        if not self.prompt:
            raise FlashError("Завантажувач камери не зупинено")
        self._port.write(command.encode("latin-1") + b"\r")
        out = b""
        end = self._clock() + timeout
        while self._clock() < end:
            out += self._read(0.05)
            text = out.rstrip()
            if text.endswith(self.prompt) and len(text) > len(command):
                body = text[: -len(self.prompt)].decode("latin-1", "replace")
                lines = body.replace("\r", "").split("\n")
                if lines and lines[0].strip().endswith(command.strip()[-20:]):
                    lines = lines[1:]
                return "\n".join(lines).strip()
        raise FlashError(f"Камера не відповіла на «{command.split()[0]}» за {int(timeout)} с")

    def has(self, command: str) -> bool:
        """Whether the boot loader knows a command (from `help`)."""
        if not hasattr(self, "_help"):
            self._help = self.run("help", 10)
        return re.search(rf"(?m)^\s*{re.escape(command)}\b", self._help) is not None


# --- what the boot loader says -------------------------------------------------------------------------------
_SIZE_RE = re.compile(r"(?:total|size)[^0-9]*([0-9]+)\s*(MiB|MB|KiB|KB)", re.I)
_CHIP_RE = re.compile(r"SF:\s*Detected\s+(\S+)", re.I)


def parse_flash(text: str) -> tuple[str, int]:
    """The chip's name and size from `sf probe 0` ("SF: Detected gd25q128 with page size 256 Bytes, erase
    size 64 KiB, total 16 MiB")."""
    m = _SIZE_RE.search(text)
    if not m:
        raise FlashError("Камера не назвала розмір своєї пам’яті")
    value = int(m.group(1))
    size = value * (1024 * 1024 if m.group(2).upper().startswith("M") else 1024)
    jedec = re.search(
        r"detected\s*\(\s*0x[0-9a-f]+\s*,\s*(0x[0-9a-f]+)\s*,\s*(0x[0-9a-f]+)\s*,\s*(0x[0-9a-f]+)", text, re.I
    )
    if jedec:
        from ch341a import CHIPS

        jid = int(jedec.group(1), 16) << 16 | int(jedec.group(2), 16) << 8 | int(jedec.group(3), 16)
        if jid in CHIPS:
            return CHIPS[jid][0], size
    chip = _CHIP_RE.search(text)
    name = chip.group(1) if chip else ""
    return ("" if name.startswith("nor") else name), size


def parse_crc(text: str) -> int | None:
    """The CRC32 U-Boot printed ("crc32 for 21000000 ... 211fdd67 ==> 1a2b3c4d")."""
    m = re.search(r"==>\s*([0-9a-fA-F]{8})", text)
    return int(m.group(1), 16) if m else None


def parse_filesize(text: str) -> int | None:
    """Bytes received by tftpboot ("Bytes transferred = 2088296 (1fdd68 hex)")."""
    m = re.search(r"Bytes transferred\s*=\s*([0-9]+)", text)
    return int(m.group(1)) if m else None


def quote(value: str) -> str:
    """A value for `setenv name '...'` (U-Boot's shell takes single quotes; none inside)."""
    if "'" in value:
        raise FlashError("Недопустимий символ у налаштуваннях завантаження")
    return f"'{value}'"
