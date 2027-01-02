"""Read-only MSP v1/v2 parsing and telemetry runtime."""

from __future__ import annotations
import struct, threading, time
from dataclasses import dataclass
from PySide6.QtCore import QCoreApplication, QObject, Property, Qt, QTimer, Signal, Slot

import fc_failsafe
from armed_changes import ArmedChanges
from fc_switches import msp_arm_named, msp_switches, parse_mode_ranges
from ground_height import GroundHeight
from osd_displayport import MSP_DISPLAYPORT, MSP_OSD_CANVAS, DisplayPortScreen
from voltage_check import VoltageCheck

MSP_API_VERSION = 1
MSP_FC_VARIANT = 2
MSP_FC_VERSION = 3
MSP_BATTERY_CONFIG = 32  # read only: the battery limits set in the controller (no MSP_SET_*)
MSP_STATUS = 101
MSP_RC = 105
MSP_RAW_GPS = 106
MSP_ATTITUDE = 108
MSP_ALTITUDE = 109
MSP_ANALOG = 110
MSP_BATTERY_STATE = 130
MSP_STATUS_EX = 150
MSP_MODE_RANGES = 34  # read only: which AUX switch is ARM / a flight mode (fc_switches)
READ_ONLY_COMMANDS = (
    MSP_API_VERSION,
    MSP_FC_VARIANT,
    MSP_FC_VERSION,
    MSP_BATTERY_CONFIG,
    MSP_STATUS,
    MSP_RAW_GPS,
    MSP_ATTITUDE,
    MSP_ALTITUDE,
    MSP_ANALOG,
    MSP_BATTERY_STATE,
    MSP_STATUS_EX,
    MSP_MODE_RANGES,
    MSP_RC,  # reads the channels the controller takes (the write is MSP_SET_RAW_RC 200, never sent)
)

# What the station asks, one question every 250 ms (fc_link over the camera, serial_telemetry on a PC port).
# MSP_STATUS (ARM, the GPS module) every other question: «armed» decides the controls over IP and every ground-only
# rule, so a live link never lets it go unknown (STALE_SECONDS 3 s = six status answers lost in a row); before, it
# came once in 2.5 s and went unknown after one late answer. The live values share the other slots (3.5 s a round,
# FIELD_STALE_SECONDS 8 s = one answer lost is no gap); the controller's identity and settings take one slot of seven.
POLL_LIVE = (MSP_RC, MSP_RAW_GPS, MSP_ATTITUDE, MSP_ALTITUDE, MSP_ANALOG, MSP_BATTERY_STATE)
POLL_SLOW = (MSP_API_VERSION, MSP_FC_VARIANT, MSP_FC_VERSION, MSP_BATTERY_CONFIG, MSP_MODE_RANGES)


# Asked first at every start of a stream, in turn with MSP_STATUS, until the controller answers (or says it does not know
# the question), at most POLL_FIRST_TRIES questions: which switch is ARM, and whose mode numbers those are. In the usual
# round MODE_RANGES came only after 14 s, so at the first «▶» after a station start the controls came on by themselves
# with the ARM switch up (bench 2.1.46, bug 1).
POLL_FIRST = (MSP_MODE_RANGES, MSP_FC_VARIANT)
POLL_FIRST_TRIES = 12


def poll_command(index: int) -> int:
    """The question number ``index`` of the polling schedule (index 0 = MSP_API_VERSION)."""
    if index % 2:
        return MSP_STATUS
    slot = index // 2
    position = slot % (len(POLL_LIVE) + 1)
    if position == 0:
        return POLL_SLOW[(slot // (len(POLL_LIVE) + 1)) % len(POLL_SLOW)]
    return POLL_LIVE[position - 1]


def msp_fix_type(raw: int) -> int:
    """MSP_RAW_GPS's fix byte as a fix type like MAVLink's (0/1 none, 2 = 2D, 3 = 3D). Betaflight sends
    STATE(GPS_FIX) = 2 when it has its (3D) fix, else 0; INAV sends its fixType: 0 none, 1 = 2D, 2 = 3D. Both read
    the same way, so no controller variant is needed: before, a real outdoor fix showed as «2D» and never green."""
    return {0: 0, 1: 2}.get(int(raw), 3)


def crc8_dvb_s2(data):
    crc = 0
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = ((crc << 1) ^ 0xD5) & 255 if crc & 0x80 else (crc << 1) & 255
    return crc


def build_request(command, version=1):
    if command not in READ_ONLY_COMMANDS:
        raise ValueError(f'MSP command {command} is not allowed by the read-only runtime')
    if version == 1:
        if command > 255:
            raise ValueError('MSP v1 command must fit in one byte')
        return b'$M<' + bytes((0, command, command))
    if version == 2:
        body = struct.pack('<BHH', 0, command, 0)
        return b'$X<' + body + bytes((crc8_dvb_s2(body),))
    raise ValueError('MSP version must be 1 or 2')


@dataclass(frozen=True)
class MspFrame:
    version: int
    direction: str
    command: int
    payload: bytes


class MspParser:
    def __init__(self):
        self._buffer = bytearray()
        self.checksum_errors = 0
        self.frames = 0

    def feed(self, data):
        self._buffer.extend(data)
        result = []
        while True:
            start = self._buffer.find(b'$')
            if start < 0:
                self._buffer.clear()
                break
            if start:
                del self._buffer[:start]
            if len(self._buffer) < 3:
                break
            marker = bytes(self._buffer[:2])
            parsed = self._parse_v1() if marker == b'$M' else self._parse_v2() if marker == b'$X' else False
            if parsed is None:
                break
            if parsed is False:
                if self._buffer:
                    del self._buffer[0]
                continue
            result.append(parsed)
            self.frames += 1
        return result

    def _parse_v1(self):
        if len(self._buffer) < 6:
            return None
        direction = chr(self._buffer[2])
        if direction not in '>!':
            return False
        size, command = self._buffer[3], self._buffer[4]
        total = 6 + size
        if len(self._buffer) < total:
            return None
        payload = bytes(self._buffer[5 : 5 + size])
        checksum = size ^ command
        for value in payload:
            checksum ^= value
        received = self._buffer[5 + size]
        del self._buffer[:total]
        if checksum != received:
            self.checksum_errors += 1
            return False
        return MspFrame(1, direction, command, payload)

    def _parse_v2(self):
        if len(self._buffer) < 9:
            return None
        direction = chr(self._buffer[2])
        if direction not in '>!':
            return False
        command = int.from_bytes(self._buffer[4:6], 'little')
        size = int.from_bytes(self._buffer[6:8], 'little')
        total = 9 + size
        if len(self._buffer) < total:
            return None
        body = bytes(self._buffer[3 : 8 + size])
        payload = bytes(self._buffer[8 : 8 + size])
        received = self._buffer[8 + size]
        del self._buffer[:total]
        if crc8_dvb_s2(body) != received:
            self.checksum_errors += 1
            return False
        return MspFrame(2, direction, command, payload)


class MspRuntime(QObject):
    """MSP telemetry. ``feed`` may be called from any thread (the flight-controller reader parses in its own
    thread, owner 2026-12-07 «А»); the screen is told from the GUI thread, at most 10 times a second."""

    changed = Signal()
    _wake = Signal()
    STALE_SECONDS = 3.0
    # A value is kept this long after its last answer while the link is alive (poll_command: each live value once in
    # 3.5 s): GPS «немає фіксу» flickered amber ↔ «усе працює» when it went at 3 s (owner's drone 2026-12-10). The
    # link itself (any frame) and «armed» keep STALE_SECONDS (MSP_STATUS is asked every 0.5 s).
    FIELD_STALE_SECONDS = 8.0

    def __init__(self, clock=time.monotonic):
        super().__init__()
        self._clock = clock
        self._lock = threading.RLock()
        # The thread that made this object (the GUI's); never QThread.currentThread() from a reader thread: PySide
        # wrappers of adopted threads crashed on Linux.
        self._gui_thread = threading.get_ident()
        self._wake_pending = False
        self._wake.connect(self._on_wake, Qt.QueuedConnection)
        self.displayport = DisplayPortScreen(clock)
        self.armed_changes = ArmedChanges()  # for the flight journal: every ARM, however short
        self._parser = MspParser()
        self._values = {}
        self._updated = {}
        # The controller's own settings (battery limits): they do not go stale, they are its configuration.
        self._config = {}
        self._baro = False  # the controller has a barometer (MSP_STATUS sensors)
        # The height over the take-off point (never the one over the sea, bench 2.1.46: the two took turns on the OSD).
        self._own_height = False  # the controller gives it itself (MSP_ALTITUDE)
        self._ground = GroundHeight()
        self._forget_sea()
        self._mode_ranges = None  # the controller's AUX setup (MSP_MODE_RANGES), None until it answered
        self._ranges_raw = None  # that answer as it came: fc_failsafe looks at the always-on and linked modes too
        self._answered = set()  # POLL_FIRST questions answered (or refused) since this stream started
        self._no_ranges = False  # the controller does not know MSP_MODE_RANGES: it will never name its switches
        self._poll_index = self._first_asked = 0
        self._volts = VoltageCheck()
        self._volts_command = None  # the question whose odd voltage is asked again, out of turn
        self._volts_at = None  # … and before which turn that was done last: once a turn
        self._last_frame = None
        self._error = ''
        self._fc_variant = ''
        self._fc_version = ''
        self._api_version = ''
        self._expiry_timer = QTimer(self)
        self._expiry_timer.setInterval(250)
        self._expiry_timer.timeout.connect(self._refresh_freshness)
        # The screen hears of new values at most 10 times a second: a Betaflight streaming its OSD (MSP DisplayPort)
        # sends many frames a second and every «changed» re-evaluates the whole screen (the owner's station froze for
        # 6 s at a time, 2026-12-07). The OSD itself has its own signal (DisplayPortScreen).
        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.setInterval(100)
        self._emit_timer.timeout.connect(self._emit_changed)

    def _forget_sea(self):
        self._sea = self._sea_start = None  # the GPS's height over the sea: now, and where the motors were armed
        self._flown_from = None  # where the last flight started, kept after its landing
        self._seen_start = False  # … seen here; else (connected in the air) reckoned from the controller's own height
        self._height_asks = None  # a height like the one over the sea: the next MSP_STATUS says whether it is

    def start_polling(self, same_controller=True):
        """A stream starts: its first questions are asked again. Another drone's controller: what the last one said about
        itself (its switches, limits, name) goes, or its ARM switch would be looked for on the wrong channel."""
        with self._lock:
            self._answered = set()
            self._poll_index = self._first_asked = 0
            if not same_controller:
                self._volts = VoltageCheck()
                self.armed_changes.forget()
                for field in ('armed', 'rcChannels'):  # the last drone's «disarmed» says nothing of this one
                    self._values.pop(field, None)
                    self._updated.pop(field, None)
                self._mode_ranges, self._ranges_raw, self._no_ranges = None, None, False
                self._baro = self._own_height = False
                self._ground = GroundHeight()
                self._forget_sea()
                self._config = {}
                self._fc_variant = self._fc_version = self._api_version = ''

    def next_question(self) -> int:
        """The MSP question to ask now (every 250 ms): the first ones of a stream, then the usual round."""
        with self._lock:
            missing = [c for c in POLL_FIRST if c not in self._answered]
            if self._failsafe() == fc_failsafe.MSP_OVERRIDE and MSP_FC_VERSION not in self._answered:
                missing.append(MSP_FC_VERSION)  # a newer Betaflight does not have that fault
            if missing and self._first_asked < POLL_FIRST_TRIES:
                turn, self._first_asked = self._first_asked, self._first_asked + 1
                return missing[(turn // 2) % len(missing)] if turn % 2 else MSP_STATUS
            # Only straight after an MSP_STATUS (and then the usual question): «armed» stays as fresh as it was.
            if self._volts_command and self._poll_index % 2 == 0 and self._volts_at != self._poll_index:
                again, self._volts_command, self._volts_at = self._volts_command, None, self._poll_index
                return again
            index, self._poll_index = self._poll_index, self._poll_index + 1
            return poll_command(index)

    def _failsafe(self):
        if self._no_ranges:
            return fc_failsafe.UNKNOWN
        return fc_failsafe.msp_failsafe(self._fc_variant, self._fc_version, self._ranges_raw)

    @Property('QVariantMap', notify=changed)
    def telemetry(self):
        with self._lock:
            return self._telemetry_locked()

    def _telemetry_locked(self):
        now = self._clock()
        observed = self._last_frame is not None
        fresh = observed and now - self._last_frame <= self.STALE_SECONDS
        data = {
            k: v for k, v in self._values.items() if fresh and now - self._updated.get(k, 0) <= self.FIELD_STALE_SECONDS
        }
        armed = data.pop('armed', None)
        if now - self._updated.get('armed', -1e9) > self.STALE_SECONDS:
            armed = None  # unknown once MSP_STATUS is older than STALE_SECONDS: an old answer is not «disarmed»
        data.update(self._config)
        if self._mode_ranges is not None:
            data['fcSwitches'] = msp_switches(self._mode_ranges, self._fc_variant)
            data['fcArmNamed'] = msp_arm_named(self._ranges_raw, self._fc_variant)
        data['fcSwitchesKnown'] = self._mode_ranges is not None or self._no_ranges
        data['fcFailsafe'] = self._failsafe()
        data.update(
            {
                'connected': True if fresh else (False if observed else None),
                'armed': armed,
                'armedAt': self._updated.get('armed'),
                'armedSaid': self._values.get('armed'),
                'rcChannelsAt': self._updated.get('rcChannels'),
                'flightMode': None,
                'health': 'ok' if fresh else ('stale' if observed else None),
                'ages': {k: round(now - v, 3) for k, v in self._updated.items()},
                'freshness': {
                    k: fresh and now - stamp <= self.FIELD_STALE_SECONDS for k, stamp in self._updated.items()
                },
                'link': {
                    'protocol': 'MSP',
                    'fcVariant': self._fc_variant or None,
                    'fcVersion': self._fc_version or None,
                    'apiVersion': self._api_version or None,
                    'frames': self._parser.frames,
                    'checksumErrors': self._parser.checksum_errors,
                },
            }
        )
        return data

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Slot(bytes)
    def feed(self, data):
        changed = False
        with self._lock:
            was_fresh = self._last_frame is not None and self._clock() - self._last_frame <= self.STALE_SECONDS
            for frame in self._parser.feed(data):
                self._last_frame = self._clock()
                if frame.command != MSP_DISPLAYPORT or not was_fresh:
                    changed = True
                if frame.direction == '!':
                    self._error = f'MSP: відповідь із помилкою для команди {frame.command}'
                    self._answered.add(frame.command)
                    if frame.command == MSP_MODE_RANGES and self._mode_ranges is None:
                        self._no_ranges = True
                else:
                    self._decode(frame.command, frame.payload)
                    self._answered.add(frame.command)
                    self._error = ''
        if not changed:
            return
        if QCoreApplication.instance() is None:
            self.changed.emit()
        elif threading.get_ident() == self._gui_thread:
            self._on_wake()
        else:
            with self._lock:
                if self._wake_pending:
                    return
                self._wake_pending = True
            self._wake.emit()

    def _on_wake(self):
        with self._lock:
            self._wake_pending = False
        if not self._expiry_timer.isActive():
            self._expiry_timer.start()
        if not self._emit_timer.isActive():
            self._emit_timer.start()

    def _freshness_state(self):
        """Which values are fresh now: the 4-a-second check tells the screen only when this flips."""
        now = self._clock()
        fresh = self._last_frame is not None and now - self._last_frame <= self.STALE_SECONDS
        kept = frozenset(k for k, stamp in self._updated.items() if fresh and now - stamp <= self.FIELD_STALE_SECONDS)
        return fresh, kept, fresh and now - self._updated.get('armed', -1e9) <= self.STALE_SECONDS

    def _emit_changed(self):
        # On the screen's thread: never wait for the lock while the serial thread decodes a frame under it
        # (the screen stood 1.3 s here, bench run 2.1.38); try again a moment later instead.
        if not self._lock.acquire(blocking=False):
            self._emit_timer.start()
            return
        try:
            self._told_freshness = self._freshness_state()
        finally:
            self._lock.release()
        self.changed.emit()

    def _refresh_freshness(self):
        if not self._lock.acquire(blocking=False):
            return  # the 250 ms check runs again
        try:
            stale = self._last_frame is None or self._clock() - self._last_frame > self.STALE_SECONDS
            flipped = self._freshness_state() != getattr(self, '_told_freshness', None)
        finally:
            self._lock.release()
        if stale:
            self._expiry_timer.stop()
        if flipped:
            self._emit_changed()

    def _set(self, values):
        stamp = self._clock()
        self._values.update(values)
        self._updated.update({k: stamp for k in values})

    def _like_over_sea(self, height) -> bool:
        """Nearer to the GPS's height over the sea than to its height over the place the last flight started at."""
        if self._sea is None or self._flown_from is None:
            return False
        return abs(height - self._sea) < abs(height - (self._sea - self._flown_from))

    def _own_height_said(self, height, armed):
        """The controller's own height. A Betaflight with GPS gives the one over the sea whenever its motors are off, after
        a landing too (position.c, 4.2 to 2025.12): the OSD jumped from 1 m to 181 m."""
        self._height_asks = None
        if armed is False and self._like_over_sea(height):
            height -= self._flown_from
        elif armed and not self._seen_start and self._sea is not None:
            self._flown_from = self._sea - height
        height = self._ground.over_take_off(height, armed)
        self._set({'altitude': height, 'relativeAltitude': height})

    def _good_volts(self, volts, command) -> bool:
        now = self._clock()
        disarmed = self._values.get('armed') is False and now - self._updated.get('armed', -1e9) <= self.STALE_SECONDS
        fresh = now - self._updated.get('batteryVoltage', -1e9) <= self.FIELD_STALE_SECONDS
        good = self._volts.good(volts, disarmed, now, fresh)
        self._volts_command = command if self._volts.ask_again else None
        return good

    def _decode(self, command, payload):
        if command == MSP_DISPLAYPORT:
            self.displayport.handle(payload)
        elif command == MSP_API_VERSION and len(payload) >= 3:
            self._api_version = f'{payload[1]}.{payload[2]}'
        elif command == MSP_FC_VARIANT and len(payload) >= 4:
            self._fc_variant = payload[:4].decode('ascii', 'replace')
            self.displayport.set_variant(self._fc_variant)  # its OSD font and canvas numbering
        elif command == MSP_OSD_CANVAS and len(payload) >= 2:
            self.displayport.set_canvas(payload[0], payload[1])
        elif command == MSP_FC_VERSION and len(payload) >= 3:
            self._fc_version = '.'.join(str(v) for v in payload[:3])
        elif command in (MSP_STATUS, MSP_STATUS_EX) and len(payload) >= 10:
            # cycleTime u16, i2cErrors u16, sensors u16, flightModeFlags u32: bit 0 is ARM
            # (Betaflight and INAV always put the ARM box first).
            flags = struct.unpack_from('<I', payload, 6)[0]
            # sensors: ACC, BARO, MAG, GPS (bit 3), … — the same order in Betaflight and INAV.
            sensors = struct.unpack_from('<H', payload, 4)[0]
            self._baro = bool(sensors & 0x02)
            armed = bool(flags & 1)
            was_off = self._values.get('armed') is False
            # An old «off» says nothing: the link was lost meanwhile and the drone may be high in the air by now.
            seen_off = was_off and self._clock() - self._updated.get('armed', -1e9) <= self.STALE_SECONDS
            if not armed or seen_off:
                self._sea_start = self._sea  # on the ground: where the flight starts
            if armed and was_off:
                self._seen_start = seen_off and self._sea_start is not None
                self._flown_from = self._sea_start if seen_off else None
            self._ground.note_armed(armed)
            self.armed_changes.note(armed, self._clock())
            self._set({'armed': armed, 'gpsPresent': bool(sensors & 0x08), 'magPresent': bool(sensors & 0x04)})
            if self._height_asks is not None:
                self._own_height_said(self._height_asks, armed)
        elif command == MSP_RC and len(payload) >= 2:
            # What the flight controller takes as its channels: the station checks control over IP with it.
            self._set({'rcChannels': list(struct.unpack_from(f'<{len(payload) // 2}H', payload))})
        elif command == MSP_ATTITUDE and len(payload) >= 6:
            roll, pitch, yaw = struct.unpack_from('<hhh', payload)
            self._set({'roll': roll / 10, 'pitch': pitch / 10, 'yaw': float(yaw)})
        elif command == MSP_ALTITUDE and len(payload) >= 4:
            height = struct.unpack_from('<i', payload)[0] / 100
            # The controller's own estimate, over the take-off point. 0 for ever without a barometer or GPS: that is no
            # height (bench 2.1.45, bug 3); nor with GPS alone on an older Betaflight, which needs the barometer for it.
            self._own_height = self._own_height or self._baro or bool(self._values.get('gpsPresent') and height)
            if self._own_height:
                fresh = self._clock() - self._updated.get('armed', -1e9) <= self.STALE_SECONDS
                armed = self._values.get('armed') if fresh else None
                if armed is not False and self._like_over_sea(height):
                    self._height_asks = height  # the motors may have stopped since the last status: it is asked next
                else:
                    self._own_height_said(height, armed)
            elif not self._values.get('gpsPresent'):
                self._set({'altitude': height})
        elif command == MSP_ANALOG and len(payload) >= 7:
            voltage, mah, rssi, current = struct.unpack_from('<BHHH', payload)
            # The first byte holds only up to 25.5 V (a 12S pack showed 25,5 В); Betaflight 4+ adds the real
            # voltage in 0.01 V after the current.
            volts = struct.unpack_from('<H', payload, 7)[0] / 100 if len(payload) >= 9 else voltage / 10
            self._set({'current': current / 100, 'rssi': rssi, 'rssiSource': 'MSP', 'consumedMah': mah})
            if self._good_volts(volts, command):
                self._set({'batteryVoltage': volts})
        elif command == MSP_MODE_RANGES:
            self._mode_ranges, self._ranges_raw = parse_mode_ranges(payload), bytes(payload)
            self._no_ranges = False
        elif command == MSP_BATTERY_CONFIG and len(payload) >= 3:
            # vbatmincellvoltage, vbatmaxcellvoltage, vbatwarningcellvoltage (0.1 V), capacity u16, voltage and
            # current meter source; Betaflight 4+ repeats the three voltages in 0.01 V from byte 7.
            warn = payload[2] / 10
            if len(payload) >= 13:
                warn = struct.unpack_from('<H', payload, 11)[0] / 100
            config = {'fcWarnCellVoltage': round(warn, 2)} if warn > 0 else {}
            if len(payload) >= 5:
                capacity = struct.unpack_from('<H', payload, 3)[0]
                if capacity:
                    config['fcCapacityMah'] = capacity
            self._config.update(config)
        elif command == MSP_BATTERY_STATE and len(payload) >= 9:
            # cells, capacity (mAh), voltage (0.1 V), drawn (mAh), amperage (0.01 A), state; newer: voltage (0.01 V) at 9
            cells, _capacity, volt_dv, drawn, _amps = struct.unpack_from('<BHBHH', payload)
            volts = struct.unpack_from('<H', payload, 9)[0] / 100 if len(payload) >= 11 else volt_dv / 10
            values = {'consumedMah': drawn}
            if cells > 0 and volts > 0:
                values['cellCount'] = cells
            if volts > 0 and self._good_volts(volts, command):
                values['batteryVoltage'] = volts
                if cells > 0:
                    values['cellVoltage'] = round(volts / cells, 2)
            self._set(values)
        elif command == MSP_RAW_GPS and len(payload) >= 16:
            raw_fix, sats, lat, lon, alt, speed, course = struct.unpack_from('<BBiihHH', payload)
            fix = msp_fix_type(raw_fix)
            self._set(
                {
                    'gpsFix': fix,
                    'latitude': lat / 1e7 if fix and (lat or lon) else None,
                    'longitude': lon / 1e7 if fix and (lat or lon) else None,
                    'satellites': sats,
                    'groundSpeed': speed / 100,
                    'heading': course / 10,
                }
            )
            self._sea = float(alt) if fix >= 3 else self._sea
            if fix >= 3 and not self._own_height and self._sea_start is not None:
                over = self._sea - self._sea_start  # the controller has none of its own
                self._set({'altitude': over, 'relativeAltitude': over})
