"""All the radio's channels from our Lua script over USB serial (owner, 2026-12-03).

The radio (EdgeTX, e.g. TX16S) runs ``radio/uhpult.lua``: it sends every output channel as the radio itself
computes it, so the station sees channel N exactly as the radio has it (a three-position switch = three
values). Frame: b"UP", count, count × int16 LE (−1024…1024 = ±100 %), the sum of the bytes after "UP".
The value in µs is the radio's own: 1500 + v / 2.

The port is the radio's USB-VCP (STM32 0483:5740). A flight controller on USB has the same id: a port that
sends no frame in 2 s is closed and left alone for a minute. Nothing is ever written to the port.
"""

from __future__ import annotations

import time
from typing import Any

VENDOR_ID = 0x0483
PRODUCT_ID = 0x5740
NAME = "Пульт EdgeTX (скрипт)"
MAX_COUNT = 32
FIRST_FRAME_S = 2.0
STALE_S = 0.3  # the radio sends every ~30 ms; older channels must not reach the drone (audit)
SKIP_S = 60.0


def us(value: int) -> float:
    """The radio's output (−1024…1024) as µs, as the radio shows it."""
    return 1500 + value / 2


def parse_frames(buffer: bytearray) -> tuple[list[float] | None, list[float] | None]:
    """Take every whole frame out of ``buffer`` (changed in place): the last good channels in µs ("UP") and the
    last good sticks −1…1 in the order ail, ele, thr, rud ("US", newer scripts only)."""
    latest, sticks = None, None
    while True:
        found = [i for i in (buffer.find(b"UP"), buffer.find(b"US")) if i >= 0]
        if not found:
            del buffer[: max(0, len(buffer) - 1)]
            return latest, sticks
        start = min(found)
        del buffer[:start]
        if len(buffer) < 3:
            return latest, sticks
        tag, count = bytes(buffer[:2]), buffer[2]
        if not 0 < count <= MAX_COUNT or (tag == b"US" and count != 4):
            del buffer[:2]
            continue
        size = 3 + 2 * count + 1
        if len(buffer) < size:
            return latest, sticks
        body = buffer[2 : size - 1]
        if sum(body) % 256 != buffer[size - 1]:
            del buffer[:2]
            continue
        raw = []
        for i in range(count):
            value = buffer[3 + 2 * i] | (buffer[4 + 2 * i] << 8)
            raw.append(value - 65536 if value >= 32768 else value)
        if tag == b"UP":
            latest = [us(v) for v in raw]
        else:
            sticks = [max(-1.0, min(1.0, v / 1024)) for v in raw]
        del buffer[:size]


def parse(buffer: bytearray) -> list[float] | None:
    """The last good channels in µs (see parse_frames)."""
    return parse_frames(buffer)[0]


class _PySerialPort:
    """A pyserial port with the two calls ``poll()`` makes. pyserial, not QSerialPort: the port lives in the radio's
    own thread (controller_discovery.ThreadedSource), which has no Qt event loop; listing and opening ports there
    never holds the screen (bench 2026-12-10: the screen stood 0.5 s and the drone's controls with it)."""

    def __init__(self, port):
        self._port = port

    def readAll(self):  # noqa: N802 - the name QSerialPort has (tests' fake ports too)
        waiting = self._port.in_waiting
        return self._port.read(waiting) if waiting else b""

    def close(self):
        self._port.close()


class RadioSerialSource:
    """Reads the script's frames; ``poll()`` gives the same device list as the joystick source."""

    def __init__(self, ports=None, open_port=None, clock=None):
        self._clock = clock or time.monotonic
        self._ports = ports or self._serial_ports
        self._open_port = open_port or self._serial_open
        self._port = None
        self._name = ""
        self._opened_at = 0.0
        self._last_frame_at = None
        self._channels = None
        self._sticks = None  # ail, ele, thr, rud −1…1 from a newer script, else None
        self._buffer = bytearray()
        self._skip = {}
        self._next_scan = 0.0

    @staticmethod
    def _serial_ports():
        from serial.tools import list_ports

        return [p.device for p in list_ports.comports() if p.vid == VENDOR_ID and p.pid == PRODUCT_ID]

    @staticmethod
    def _serial_open(name):
        import serial

        try:
            port = serial.Serial(name, 115200, timeout=0)  # DTR on (some USB-VCP stacks send only with it)
        except (serial.SerialException, OSError, ValueError):
            return None
        return _PySerialPort(port)

    def _close(self, skip):
        if self._port is not None:
            try:
                self._port.close()
            except Exception:  # noqa: BLE001 - an unplugged port may fail to close
                pass
        if skip:
            self._skip[self._name] = self._clock() + SKIP_S
        self._port, self._channels, self._last_frame_at, self._sticks = None, None, None, None
        self._buffer.clear()

    def _scan(self, now):
        if now < self._next_scan:
            return
        self._next_scan = now + 2.0
        try:
            names = list(self._ports())
        except Exception:  # noqa: BLE001
            return
        for name in names:
            if self._skip.get(name, 0) > now:
                continue
            port = self._open_port(name)
            if port is not None:
                self._port, self._name, self._opened_at = port, name, now
                return

    def poll(self) -> list[dict[str, Any]]:
        now = self._clock()
        if self._port is None:
            self._scan(now)
        if self._port is None:
            return []
        try:
            data = bytes(self._port.readAll())
        except Exception:  # noqa: BLE001 - unplugged
            self._close(False)
            return []
        if data:
            self._buffer += data
            if len(self._buffer) > 4096:
                del self._buffer[:-1024]
            frame, sticks = parse_frames(self._buffer)
            if frame is not None:
                self._channels, self._last_frame_at = frame, now
            if sticks is not None:
                self._sticks = sticks
        if self._last_frame_at is None:
            if now - self._opened_at > FIRST_FRAME_S:
                self._close(True)  # not our radio (a flight controller?): leave it alone
            return []
        if now - self._last_frame_at > STALE_S:
            self._close(False)
            return []
        return [
            {
                "vendorId": VENDOR_ID,
                "productId": PRODUCT_ID,
                "name": NAME,
                "channels": list(self._channels),
                "sticks": list(self._sticks) if self._sticks is not None else None,
                "unit": "us",
                "via": "script",
                "frameAt": self._last_frame_at,  # the radio's last frame (this source's clock): how old they are
            }
        ]


class CombinedSource:
    """The script's channels when they come, else the radio as a joystick."""

    def __init__(self, *sources):
        self._sources = [s for s in sources if s is not None]

    def poll(self):
        for source in self._sources:
            try:
                found = list(source.poll())
            except Exception:  # noqa: BLE001
                continue
            if found:
                return found
        return []
