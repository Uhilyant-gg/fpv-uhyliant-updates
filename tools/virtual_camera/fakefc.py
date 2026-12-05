"""A flight controller on the camera's UART (/dev/ttyS2 inside the camera): a pseudo-terminal whose other end
answers MSP like Betaflight. It tells the station what it is (MSP_FC_VARIANT «BTFL»), that it is not armed, and
keeps the channels our agent sends (MSP_SET_RAW_RC), so a test sees what reached the drone."""

from __future__ import annotations

import os
import struct
import threading
import time
import tty

MSP_API_VERSION, MSP_FC_VARIANT, MSP_FC_VERSION, MSP_BOARD_INFO = 1, 2, 3, 4
MSP_STATUS, MSP_RC, MSP_ANALOG, MSP_SET_RAW_RC = 101, 105, 110, 200


def msp_frame(command: int, payload: bytes = b"", direction=b">") -> bytes:
    body = bytes([len(payload), command]) + payload
    crc = 0
    for b in body:
        crc ^= b
    return b"$M" + direction + body + bytes([crc])


class FakeFc:
    def __init__(self):
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        self.slave_path = os.ttyname(self.slave)
        self.channels: list[int] = []
        self.frames = 0
        self.last_at = 0.0
        self.armed = False
        self._stop = threading.Event()
        threading.Thread(target=self._run, name="fake-fc", daemon=True).start()

    def state(self) -> dict:
        age = round(time.monotonic() - self.last_at, 2) if self.last_at else None
        return {"frames": self.frames, "channels": list(self.channels), "lastFrameAgeS": age, "armed": self.armed}

    def _answer(self, command: int, payload: bytes) -> bytes:
        if command == MSP_API_VERSION:
            return msp_frame(command, bytes([0, 1, 46]))
        if command == MSP_FC_VARIANT:
            return msp_frame(command, b"BTFL")
        if command == MSP_FC_VERSION:
            return msp_frame(command, bytes([4, 5, 1]))
        if command == MSP_BOARD_INFO:
            return msp_frame(command, b"VCAM" + bytes([0, 0]))
        if command == MSP_STATUS:
            flags = 1 if self.armed else 0
            return msp_frame(command, struct.pack("<HHHIB", 125, 0, 0x23, flags, 0))
        if command == MSP_RC:
            values = self.channels or [1500] * 8
            return msp_frame(command, struct.pack(f"<{len(values)}H", *values))
        if command == MSP_ANALOG:
            return msp_frame(command, struct.pack("<BHHh", 168, 0, 0, 0))  # 16.8 V
        if command == MSP_SET_RAW_RC:
            count = len(payload) // 2
            self.channels = list(struct.unpack(f"<{count}H", payload[: 2 * count]))
            self.frames += 1
            self.last_at = time.monotonic()
            return msp_frame(command)
        return msp_frame(command, direction=b"!")

    def _run(self):
        buffer = b""
        while not self._stop.is_set():
            try:
                data = os.read(self.master, 4096)
            except OSError:
                time.sleep(0.05)
                continue
            buffer += data
            while True:
                start = buffer.find(b"$M<")
                if start < 0:
                    buffer = buffer[-2:]
                    break
                buffer = buffer[start:]
                if len(buffer) < 6:
                    break
                size, command = buffer[3], buffer[4]
                if len(buffer) < 6 + size:
                    break
                payload, crc = buffer[5 : 5 + size], buffer[5 + size]
                check = 0
                for b in buffer[3 : 5 + size]:
                    check ^= b
                buffer = buffer[6 + size :]
                if check != crc:
                    continue
                answer = self._answer(command, payload)
                if command != MSP_SET_RAW_RC:  # the agent writes only; an answer would just fill the port
                    try:
                        os.write(self.master, answer)
                    except OSError:
                        pass
