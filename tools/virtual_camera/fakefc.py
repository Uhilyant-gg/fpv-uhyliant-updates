"""A flight controller on the camera's UART (/dev/ttyS2 inside the camera): a pseudo-terminal whose other end
speaks MAVLink 2 like ArduCopter (owner, 2026-12-05: «Віртуальний на MAVLink»). It sends its telemetry by itself
(heartbeat with the mode, battery, GPS, position, attitude, home), keeps the channels our agent sends
(RC_CHANNELS_OVERRIDE) so a test sees what reached the drone, and flies the scenarios the station's «Сценарії»
panel switches on: a circle round home, the battery draining, no GPS, far from home, failsafe (RTL home and
land), motors off in the air (it falls).

No pymavlink here (the WSL camera has only python3-paramiko): the few messages are packed by hand, checked
against pymavlink in tools/virtual_camera/test_virtual_camera.py.
"""

from __future__ import annotations

import math
import os
import struct
import threading
import time

HOME = (50.4105, 30.1210)  # fields west of Kyiv, as the station's sample values
EARTH_M = 6371000.0
CIRCLE_M = 300.0  # «Політ»: a circle this big round home
FAR_M = 2400.0  # «Далеко від дому»: the circle's centre this far north-east
ALTITUDE_M = 60.0
SPEED = 15.0  # m/s
RTL_SPEED = 12.0
RTL_ALT = 30.0
DESCENT = 3.0
CELLS = 4
FULL_CELL, EMPTY_CELL = 4.15, 3.30
DRAIN_S = 120.0  # «Батарея сідає»: full to empty in this long
CAPACITY_MAH = 1800

# ArduCopter's modes (custom_mode) the station reads through pymavlink's mode_string_v10.
STABILIZE, RTL, LAND = 0, 6, 9
SYSTEM, COMPONENT = 1, 1

# (crc_extra, struct format of the base fields in wire order) — the MAVLink common message set.
MESSAGES = {
    0: (50, "<IBBBBB"),  # HEARTBEAT
    1: (124, "<IIIHHhHHHHHHb"),  # SYS_STATUS
    20: (214, "<hBB16s"),  # PARAM_REQUEST_READ (the station's questions, by name)
    22: (220, "<fHH16sB"),  # PARAM_VALUE
    24: (24, "<QiiiHHHHBB"),  # GPS_RAW_INT
    30: (39, "<Iffffff"),  # ATTITUDE
    33: (104, "<IiiiihhhH"),  # GLOBAL_POSITION_INT
    65: (118, "<IHHHHHHHHHHHHHHHHHHBB"),  # RC_CHANNELS
    70: (124, "<HHHHHHHHBBHHHHHHHHHH"),  # RC_CHANNELS_OVERRIDE (what the agent sends)
    74: (20, "<ffffhH"),  # VFR_HUD
    147: (154, "<iih10HhBBBb"),  # BATTERY_STATUS
    242: (104, "<iiifff4ffff"),  # HOME_POSITION
}
RC_OVERRIDE = 70
PARAM_READ, PARAM_VALUE = 20, 22

# What the station's «Сценарії» switch on the flight controller (key -> words); the others are in scenarios.py.
FLIGHT_KEYS = ("flight", "battery", "noGps", "far", "failsafe", "disarm")


def crc_x25(data: bytes, crc: int = 0xFFFF) -> int:
    for b in data:
        tmp = b ^ (crc & 0xFF)
        tmp = (tmp ^ (tmp << 4)) & 0xFF
        crc = ((crc >> 8) ^ (tmp << 8) ^ (tmp << 3) ^ (tmp >> 4)) & 0xFFFF
    return crc


def frame(msgid: int, values, seq: int = 0) -> bytes:
    """One MAVLink 2 packet (the payload's trailing zeros trimmed, as MAVLink 2 does)."""
    extra, fmt = MESSAGES[msgid]
    payload = struct.pack(fmt, *values).rstrip(b"\0") or b"\0"
    header = bytes([len(payload), 0, 0, seq & 0xFF, SYSTEM, COMPONENT]) + struct.pack("<I", msgid)[:3]
    crc = crc_x25(header + payload)
    crc = crc_x25(bytes([extra]), crc)
    return b"\xfd" + header + payload + struct.pack("<H", crc)


def parse(buffer: bytes):
    """(packets [(msgid, payload)], rest): MAVLink 2 packets with a correct checksum; junk skipped."""
    out = []
    while True:
        start = buffer.find(b"\xfd")
        if start < 0:
            return out, b""
        buffer = buffer[start:]
        if len(buffer) < 12:
            return out, buffer
        size = buffer[1]
        if len(buffer) < 12 + size:
            return out, buffer
        msgid = int.from_bytes(buffer[7:10], "little")
        body, crc = buffer[1 : 10 + size], struct.unpack_from("<H", buffer, 10 + size)[0]
        packet_end = 12 + size + (13 if buffer[2] & 1 else 0)  # a signed packet has 13 more bytes
        known = MESSAGES.get(msgid)
        if known and crc_x25(bytes([known[0]]), crc_x25(body)) == crc:
            out.append((msgid, buffer[10 : 10 + size]))
            buffer = buffer[packet_end:]
        else:
            buffer = buffer[1:]


def _offset(lat, lon, north, east):
    return (
        lat + math.degrees(north / EARTH_M),
        lon + math.degrees(east / (EARTH_M * math.cos(math.radians(lat)))),
    )


class Drone:
    """The flying part: where it is, how it moves, what is left in the battery. step(dt) moves it on."""

    def __init__(self):
        self.on: set[str] = set()
        self.north = self.east = self.up = 0.0
        self.vn = self.ve = self.vd = 0.0
        self.heading = 0.0
        self.roll = self.pitch = 0.0
        self.armed = False
        self.mode = STABILIZE
        self.angle = 0.0  # on the circle
        self.battery = 1.0  # 0…1 of the usable charge
        self.consumed = 0.0  # mAh
        self.current = 0.0
        self.started = time.monotonic()

    def set(self, key: str, on: bool):
        if key not in FLIGHT_KEYS:
            raise ValueError(key)
        if on:
            self.on.add(key)
        else:
            self.on.discard(key)
        if key == "flight" and on:
            self.armed, self.mode = True, STABILIZE
        if key == "flight" and not on:
            self.on -= {"failsafe", "disarm"}
            self.armed, self.mode = False, STABILIZE
            self.north = self.east = self.up = self.vn = self.ve = self.vd = 0.0
        if key == "failsafe":
            self.mode = RTL if on else STABILIZE
            self.armed = on or ("flight" in self.on and "disarm" not in self.on)
        if key == "disarm":
            self.armed = not on and "flight" in self.on
            if not on and "failsafe" not in self.on:
                self.mode = STABILIZE
        if key == "battery" and not on:
            self.battery, self.consumed = 1.0, 0.0

    def centre(self):
        return (FAR_M, FAR_M) if "far" in self.on else (0.0, 0.0)

    def step(self, dt: float):
        flying = "flight" in self.on
        if "battery" in self.on and self.armed:
            self.battery = max(0.0, self.battery - dt / DRAIN_S)
        if self.armed and self.mode == RTL:
            self._home(dt)
        elif self.armed and flying:
            self._circle(dt)
        elif not self.armed and self.up > 0:
            self._fall(dt)
        else:
            self.vn = self.ve = self.vd = self.roll = self.pitch = 0.0
        if self.armed and self.up > 0:
            self.current = 18.0 + 4.0 * math.hypot(self.vn, self.ve) / SPEED
        else:
            self.current = 0.4
        self.consumed += self.current * dt / 3.6

    def _circle(self, dt):
        cn, ce = self.centre()
        climb = max(-3.0, min(3.0, ALTITUDE_M - self.up))
        self.up = max(0.0, self.up + climb * dt)
        self.angle = (self.angle + SPEED / CIRCLE_M * dt) % (2 * math.pi)
        north, east = cn + CIRCLE_M * math.cos(self.angle), ce + CIRCLE_M * math.sin(self.angle)
        self.vn, self.ve = (north - self.north) / dt, (east - self.east) / dt
        if math.hypot(self.vn, self.ve) > 3 * SPEED:  # far from the circle (just switched): fly to it
            self.vn, self.ve = self._towards(north, east, SPEED)
            north, east = self.north + self.vn * dt, self.east + self.ve * dt
        self.north, self.east, self.vd = north, east, -climb
        self.heading = math.degrees(math.atan2(self.ve, self.vn)) % 360
        self.roll, self.pitch = 17.0, -12.0  # a steady turn, nose down

    def _home(self, dt):
        away = math.hypot(self.north, self.east)
        if self.up < RTL_ALT and away > 2:
            climb = min(3.0, RTL_ALT - self.up)
        elif away <= 2:
            climb = -DESCENT
        else:
            climb = 0.0
        if away > 2:
            self.vn, self.ve = self._towards(0.0, 0.0, min(RTL_SPEED, away / dt))
            self.heading = math.degrees(math.atan2(self.ve, self.vn)) % 360
            self.roll, self.pitch = 0.0, -10.0
        else:
            self.vn = self.ve = self.roll = self.pitch = 0.0
        self.north += self.vn * dt
        self.east += self.ve * dt
        self.up = max(0.0, self.up + climb * dt)
        self.vd = -climb if self.up > 0 else 0.0
        if self.up == 0 and away <= 2:
            self.armed, self.mode = False, LAND  # landed at home: motors off by themselves

    def _fall(self, dt):
        fade = math.exp(-dt / 1.5)
        self.vn, self.ve = self.vn * fade, self.ve * fade
        self.vd = min(25.0, self.vd + 9.8 * dt)
        self.north += self.vn * dt
        self.east += self.ve * dt
        self.up = max(0.0, self.up - self.vd * dt)
        self.roll, self.pitch = 35.0, -40.0
        if self.up == 0:
            self.vn = self.ve = self.vd = 0.0

    def _towards(self, north, east, speed):
        dn, de = north - self.north, east - self.east
        d = math.hypot(dn, de) or 1.0
        return dn / d * speed, de / d * speed

    # --- what the flight controller reports ----------------------------------------------------
    def cell(self):
        return EMPTY_CELL + (FULL_CELL - EMPTY_CELL) * self.battery

    def position(self):
        return _offset(*HOME, self.north, self.east)

    def gps_ok(self):
        return "noGps" not in self.on

    def describe(self):
        lat, lon = self.position()
        return {
            "on": sorted(self.on),
            "armed": self.armed,
            "mode": {STABILIZE: "STABILIZE", RTL: "RTL", LAND: "LAND"}.get(self.mode, str(self.mode)),
            "lat": round(lat, 7),
            "lon": round(lon, 7),
            "altM": round(self.up, 1),
            "homeM": round(math.hypot(self.north, self.east)),
            "cellV": round(self.cell(), 2),
            "batteryPct": round(self.battery * 100),
        }


SPEEDS = (9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600)
TCGETS2 = 0x802C542A  # _IOR('T', 0x2A, struct termios2): x86-64 (the virtual camera runs on a PC)


def other_speed(fd) -> int:
    """A speed with no termios code (CRSF's 420000), as the camera's scan sets it (termios2, BOTHER)."""
    import fcntl

    try:
        raw = fcntl.ioctl(fd, TCGETS2, bytes(44))
    except OSError:
        return 0
    return struct.unpack_from("<I", raw, 36)[0]


def garbled(data: bytes) -> bytes:
    """What a UART at the wrong speed makes of bytes: framing errors, never a valid packet."""
    return bytes((b * 37 + 11) & 0xFF for b in data)


class Line:
    """The flight controller's end of the camera's UART (a pseudo-terminal). Like a wire, it carries the bytes only
    when the camera's side is at the flight controller's speed (what stty set there); else garbage. It counts the
    camera's speed changes away from the flight controller's own speed while it streams (the owner's SSC30KQ hung on
    exactly that, 2026-12-07)."""

    def __init__(self, baud: int):
        import tty  # POSIX only: the rest of this file is also used (and tested) on Windows

        self.baud = baud
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        os.set_blocking(self.master, False)  # nobody reading the port: telemetry is dropped, never waited on
        self.slave_path = os.ttyname(self.slave)
        self.switched_under_stream = 0
        self.speed_changes = 0
        self._last_speed = None

    def speed(self) -> int:
        import termios

        try:
            code = termios.tcgetattr(self.slave)[5]
        except (OSError, termios.error):
            return 0
        known = next((b for b in SPEEDS if getattr(termios, f"B{b}", None) == code), 0)
        return known or other_speed(self.slave)

    def matches(self) -> bool:
        return self.speed() == self.baud

    def note_speed(self, streaming: bool):
        speed = self.speed()
        if self._last_speed is not None and speed != self._last_speed:
            self.speed_changes += 1
            if streaming and self._last_speed == self.baud:
                self.switched_under_stream += 1
        self._last_speed = speed

    def set_baud(self, baud: int):
        """The flight controller moves to another speed: what it sent before (at the old speed) is gone from the
        camera's side, as on a wire after the switch."""
        import termios

        self.baud = baud
        try:
            termios.tcflush(self.slave, termios.TCIFLUSH)
        except (OSError, termios.error):
            pass

    def send(self, data: bytes):
        try:
            os.write(self.master, data if self.matches() else garbled(data))
        except OSError:
            pass

    def state(self) -> dict:
        return {
            "baud": self.baud,
            "lineBaud": self.speed(),
            "speedChanges": self.speed_changes,
            "switchedUnderStream": self.switched_under_stream,
        }


class FakeFc:
    def __init__(self, rate_hz: float = 10.0, baud: int = 115200):
        self.line = Line(baud)
        self.master, self.slave, self.slave_path = self.line.master, self.line.slave, self.line.slave_path
        self.drone = Drone()
        self.params = {"FS_THR_ENABLE": 1.0}  # what it answers when asked by name (a drone profile may change it)
        self.channels: list[int] = []
        self.frames = 0
        self.bytes_in = 0  # everything the camera wrote to this port (status only: nothing at all)
        self.last_at = 0.0
        self._seq = 0
        self._tick = 0
        self._rate = rate_hz
        self.plugged = True  # console «польотник вимк» / a drone profile without it: its wire pulled out (silent)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        threading.Thread(target=self._read, name="fake-fc-read", daemon=True).start()
        threading.Thread(target=self._send_loop, name="fake-fc-send", daemon=True).start()

    @property
    def armed(self):
        return self.drone.armed

    def set(self, key: str, on: bool):
        with self._lock:
            self.drone.set(key, on)

    def state(self) -> dict:
        age = round(time.monotonic() - self.last_at, 2) if self.last_at else None
        with self._lock:
            drone = self.drone.describe()
        return {
            "frames": self.frames,
            "bytesIn": self.bytes_in,
            "channels": list(self.channels),
            "lastFrameAgeS": age,
            "armed": drone["armed"],
            "protocol": "MAVLink",
            "plugged": self.plugged,
            "drone": drone,
            **self.line.state(),
        }

    # --- the telemetry it sends ------------------------------------------------------------------
    def packets(self, now_ms: int) -> list[bytes]:
        """What one tick sends (10 per second): position and attitude each tick, the rest less often."""
        d = self.drone
        tick = self._tick
        self._tick += 1
        lat, lon = d.position()
        gps = d.gps_ok()
        out = []

        def add(msgid, values):
            out.append(frame(msgid, values, self._seq))
            self._seq = (self._seq + 1) & 0xFF

        if tick % 10 == 0:
            base_mode = 1 | 128 if d.armed else 1  # CUSTOM_MODE_ENABLED, SAFETY_ARMED
            add(0, (d.mode, 2, 3, base_mode, 4 if d.armed else 3, 3))  # QUADROTOR, ArduPilot, ACTIVE/STANDBY
            hlat, hlon = HOME
            add(242, (int(hlat * 1e7), int(hlon * 1e7), 150000, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
            cells = [int(d.cell() * 1000)] * CELLS + [65535] * (10 - CELLS)
            add(147, (int(d.consumed), -1, 2500, *cells, int(d.current * 100), 0, 0, 1, round(d.battery * 100)))
        if tick % 5 == 0:
            volts = int(d.cell() * CELLS * 1000)
            add(1, (0, 0, 0, 200, volts, int(d.current * 100), 0, 0, 0, 0, 0, 0, round(d.battery * 100)))
            values = list(self.channels[:18]) + [0] * (18 - len(self.channels[:18]))
            add(65, (now_ms, *values, len(self.channels) or 0, 255))
        if tick % 2 == 0:
            speed = math.hypot(d.vn, d.ve)
            add(
                24,
                (
                    now_ms * 1000,
                    int(lat * 1e7) if gps else 0,
                    int(lon * 1e7) if gps else 0,
                    int((150 + d.up) * 1000),
                    80 if gps else 9999,
                    120 if gps else 9999,
                    int(speed * 100) if gps else 0,
                    int(d.heading * 100),
                    3 if gps else 1,
                    16 if gps else 3,
                ),
            )
            add(74, (speed, speed if gps else 0.0, d.up, -d.vd, int(d.heading), 45 if d.armed else 0))
        if gps:
            add(
                33,
                (
                    now_ms,
                    int(lat * 1e7),
                    int(lon * 1e7),
                    int((150 + d.up) * 1000),
                    int(d.up * 1000),
                    int(d.vn * 100),
                    int(d.ve * 100),
                    int(d.vd * 100),
                    int(d.heading * 100),
                ),
            )
        add(30, (now_ms, math.radians(d.roll), math.radians(d.pitch), math.radians(d.heading), 0.0, 0.0, 0.0))
        return out

    def _send_loop(self):
        period = 1.0 / self._rate
        last = time.monotonic()
        while not self._stop.is_set():
            time.sleep(period)
            now = time.monotonic()
            with self._lock:
                self.drone.step(min(1.0, now - last))
                data = b"".join(self.packets(int((now - self.drone.started) * 1000)))
            last = now
            self._keep_fresh()
            self.line.note_speed(streaming=self.plugged)
            if self.plugged:
                self.line.send(data)

    def _keep_fresh(self):
        """A real UART keeps no old telemetry: while nobody reads the port, what waits there is thrown away
        (else the next reader would get seconds-old positions first)."""
        import fcntl
        import termios

        try:
            waiting = struct.unpack("i", fcntl.ioctl(self.slave, termios.FIONREAD, bytes(4)))[0]
            if waiting > 1024:
                termios.tcflush(self.slave, termios.TCIFLUSH)
        except OSError:
            pass

    # --- what the agent sends ----------------------------------------------------------------------
    def take(self, msgid: int, payload: bytes):
        if msgid == PARAM_READ:
            answer = self.param_answer(payload)
            if answer:
                self.line.send(answer)
            return
        if msgid != RC_OVERRIDE:
            return
        payload = payload + bytes(42 - len(payload)) if len(payload) < 42 else payload
        values = struct.unpack_from(MESSAGES[RC_OVERRIDE][1], payload)
        channels = list(values[:8]) + list(values[10:])
        while channels and channels[-1] in (0, 0xFFFF):  # 0 = released (1–8), UINT16_MAX = not used (9–18)
            channels.pop()
        self.channels = channels
        self.frames += 1
        self.last_at = time.monotonic()

    def param_answer(self, payload: bytes) -> bytes:
        """PARAM_VALUE for a parameter it has; a name it does not know stays without an answer, as on ArduPilot."""
        _, _, _, name = struct.unpack(MESSAGES[PARAM_READ][1], payload.ljust(20, b"\0"))
        value = self.params.get(name.rstrip(b"\0").decode("ascii", "replace"))
        if value is None:
            return b""
        return frame(PARAM_VALUE, (value, len(self.params), 0xFFFF, name, 2))

    def _read(self):
        buffer = b""
        while not self._stop.is_set():
            try:
                data = os.read(self.master, 4096)
            except OSError:
                time.sleep(0.02)
                continue
            self.bytes_in += len(data)
            if not self.plugged or not self.line.matches():
                buffer = b""
                continue  # bytes at the wrong speed are garbage to it
            packets, buffer = parse(buffer + data)
            for msgid, payload in packets:
                self.take(msgid, payload)


MSP_MODE_RANGES = 34
ARM_RANGE = bytes((0, 0, 32, 48))  # ARM on AUX1, 1700–2100 µs


def msp_frame(command: int, payload: bytes) -> bytes:
    checksum = len(payload) ^ command
    for b in payload:
        checksum ^= b
    return b"$M>" + bytes((len(payload), command)) + payload + bytes((checksum & 0xFF,))


MSP_RC = 105
BF_ORDER = "AERT"  # Betaflight's own channel order (roll, pitch, yaw, throttle): what MSP_RC reports
RXFAIL = [1500, 1500, 1500, 885] + [1500] * 12  # Betaflight's receiver failsafe values (sticks centre, throttle low)


def rc_map(text: str) -> list[int]:
    """Betaflight's `map TAER1234` as its rcmap: for each of its channels (AERT1234), which receiver channel it takes."""
    text = text.upper()
    if sorted(text) != sorted("AERT1234"):
        raise ValueError(text)
    return [text.index(c) for c in BF_ORDER + "1234"]


class FakeBetaflight:
    """A Betaflight on another UART (/dev/ttyS3 inside the camera) at 57600 that sends nothing by itself and answers
    only MSP's identity questions (API version, «BTFL», its version, board) when asked at its speed, and MSP_RC: the
    channels of its CRSF receiver input (`rx`, FakeCrsfRx) through its channel map (`map`, AETR1234 by default) in
    its own order, else its receiver failsafe values (the station's «польотник бере канали» check reads that)."""

    # MSP_API_VERSION, MSP_FC_VARIANT, MSP_FC_VERSION, MSP_BOARD_INFO of the bench drone's Betaflight 4.5.1.
    ANSWERS = {1: bytes((0, 1, 46)), 2: b"BTFL", 3: bytes((4, 5, 1)), 4: b"S7X2"}

    def identify(self, variant: str = "BTFL", version=(4, 5, 1), api=(1, 46), board: str = "S7X2", ranges=b""):
        """Which flight controller firmware answers (a drone profile: an older Betaflight, INAV…) and its modes
        (MSP_MODE_RANGES; empty = that question stays without an answer)."""
        self.ANSWERS = {
            1: bytes((0, *api)),
            2: variant.encode("ascii")[:4],
            3: bytes(version),
            4: board.encode("ascii")[:4],
            **({MSP_MODE_RANGES: ranges} if ranges else {}),
        }

    def identity(self) -> dict:
        return {
            "variant": self.ANSWERS[2].decode("ascii"),
            "version": ".".join(map(str, self.ANSWERS[3])),
            "api": ".".join(map(str, self.ANSWERS[1][1:])),
        }

    def __init__(self, baud: int = 57600):
        self.line = Line(baud)
        self.slave_path = self.line.slave_path
        self.asked = 0
        self.rx = None  # FakeCrsfRx: the receiver input
        self.map = "AETR1234"
        self.plugged = True  # console «betaflight вимк»: its wire pulled out (the port stays quiet)
        self._stop = threading.Event()
        threading.Thread(target=self._read, name="fake-betaflight", daemon=True).start()
        threading.Thread(target=self._watch, name="fake-betaflight-speed", daemon=True).start()

    def state(self) -> dict:
        return {
            "protocol": "MSP",
            "plugged": self.plugged,
            **self.identity(),
            "asked": self.asked,
            "map": self.map,
            "rc": self.rc_channels(),
            **self.line.state(),
        }

    def rc_channels(self) -> list[int]:
        """What MSP_RC reports: the receiver's channels after the map (fresh ≤0.5 s), else the receiver failsafe."""
        rx = self.rx
        got = list(rx.channels) if rx is not None and rx.on and rx.last_at else []
        if not got or time.monotonic() - rx.last_at > 0.5:
            return list(RXFAIL)
        got += [1500] * (16 - len(got))
        mapping = rc_map(self.map)
        return [got[mapping[i]] for i in range(8)] + got[8:16]

    def answer(self, data: bytes) -> bytes:
        """MSP v1 questions in, answers out (only the identity ones)."""
        out = b""
        i = data.find(b"$M<")
        while i >= 0 and len(data) >= i + 6:
            size, command = data[i + 3], data[i + 4]
            if len(data) < i + 6 + size:
                break
            if command in self.ANSWERS:
                self.asked += 1
                out += msp_frame(command, self.ANSWERS[command])
            elif command == MSP_RC:
                self.asked += 1
                out += msp_frame(command, struct.pack(f"<{16}H", *self.rc_channels()))
            data = data[i + 6 + size :]
            i = data.find(b"$M<")
        return out

    def _watch(self):
        while not self._stop.is_set():
            self.line.note_speed(streaming=False)
            time.sleep(0.05)

    def _read(self):
        while not self._stop.is_set():
            try:
                data = os.read(self.line.master, 4096)
            except OSError:
                time.sleep(0.02)
                continue
            if self.plugged and self.line.matches():
                reply = self.answer(data)
                if reply:
                    self.line.send(reply)


# --- CRSF: the flight controller's receiver input -----------------------------------------------------------------
CRSF_BAUD = 420000
CRSF_SYNC = 0xC8
RC_CHANNELS_PACKED = 0x16


def crsf_crc8(data: bytes) -> int:
    crc = 0
    for a in data:
        crc ^= a
        for _ in range(8):
            crc = ((crc << 1) ^ 0xD5) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def crsf_frame(kind: int, payload: bytes) -> bytes:
    body = bytes((kind,)) + payload
    return bytes((CRSF_SYNC, len(body) + 1)) + body + bytes((crsf_crc8(body),))


def crsf_us(value: int) -> int:
    """A CRSF channel value as the flight controller's µs (Betaflight / INAV / ArduPilot / ExpressLRS: 992 = 1500)."""
    return round(1500 + (value - 992) * 5 / 8)


def crsf_decode(data: bytes) -> tuple[list[list[int]], int, bytes]:
    """RC_CHANNELS_PACKED frames in the bytes: (each as 16 channels in µs, frames with a bad CRC, the bytes left)."""
    frames, bad, i = [], 0, 0
    while i < len(data):
        if data[i] != CRSF_SYNC:
            i += 1
            continue
        if i + 2 > len(data):
            break
        size = data[i + 1]
        if size < 2 or size > 62:
            i += 1
            continue
        if i + 2 + size > len(data):
            break
        body, crc = data[i + 2 : i + 1 + size], data[i + 1 + size]
        if crsf_crc8(body) != crc:
            bad += 1
            i += 1
            continue
        if body[0] == RC_CHANNELS_PACKED and len(body) == 23:
            acc = int.from_bytes(body[1:], "little")
            frames.append([crsf_us((acc >> (11 * k)) & 0x7FF) for k in range(16)])
        i += 2 + size
    return frames, bad, data[i:]


class FakeCrsfRx:
    """Betaflight's CRSF receiver input on another UART (/dev/ttyS4 inside the camera, 420000), like the owner's drone
    (2026-12-10: MSP on one camera UART, the receiver input on another). Off: an unused port (silent, takes nothing).
    On: sends Betaflight's CRSF telemetry by itself (battery, attitude: how the camera's scan knows it) and decodes the
    RC_CHANNELS_PACKED frames the camera's agent writes: a test sees what reached the drone, and when it stopped."""

    def __init__(self, baud: int = CRSF_BAUD):
        self.line = Line(baud)
        self.slave_path = self.line.slave_path
        self.on = False
        self.frames = 0
        self.bad = 0
        self.channels: list[int] = []
        self.last_at = 0.0
        self._buf = b""
        self._stop = threading.Event()
        threading.Thread(target=self._read, name="fake-crsf-read", daemon=True).start()
        threading.Thread(target=self._send_loop, name="fake-crsf-send", daemon=True).start()

    def state(self) -> dict:
        return {
            "protocol": "CRSF",
            "on": self.on,
            "frames": self.frames,
            "badCrc": self.bad,
            "channels": list(self.channels),
            "ageS": round(time.monotonic() - self.last_at, 2) if self.last_at else None,
            **self.line.state(),
        }

    def take(self, data: bytes):
        frames, bad, self._buf = crsf_decode(self._buf + data)
        self.bad += bad
        if frames:
            self.frames += len(frames)
            self.channels = frames[-1]
            self.last_at = time.monotonic()

    def _read(self):
        while not self._stop.is_set():
            try:
                data = os.read(self.line.master, 4096)
            except OSError:
                time.sleep(0.01)
                continue
            if self.on and self.line.matches():
                self.take(data)

    def _send_loop(self):
        tick = 0
        while not self._stop.is_set():
            time.sleep(0.1)
            tick += 1
            self.line.note_speed(streaming=self.on)  # a speed change on the receiver input is counted (Line.state)
            if not self.on:
                continue
            # BATTERY_SENSOR (0x08): 16.4 V, 2.1 A, 350 mAh used, 87 %; ATTITUDE (0x1E): level.
            self.line.send(crsf_frame(0x08, struct.pack(">HH", 164, 21) + (350).to_bytes(3, "big") + bytes((87,))))
            self.line.send(crsf_frame(0x1E, bytes(6)))
