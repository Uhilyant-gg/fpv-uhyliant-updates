"""Read-only CRSF parser/runtime; absent observations remain unavailable."""

from __future__ import annotations
import threading, time
from dataclasses import dataclass
from PySide6.QtCore import QCoreApplication, QObject, Property, Qt, QTimer, Signal, Slot

CRSF_FRAMETYPE_GPS = 0x02
CRSF_FRAMETYPE_BATTERY_SENSOR = 0x08
CRSF_FRAMETYPE_LINK_STATISTICS = 0x14


def crc8_dvb_s2(data):
    crc = 0
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = ((crc << 1) ^ 0xD5) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


@dataclass(frozen=True)
class CrsfFrame:
    address: int
    frame_type: int
    payload: bytes


class CrsfParser:
    def __init__(self):
        self._buffer = bytearray()
        self.frames = 0
        self.crc_errors = 0

    def feed(self, data):
        self._buffer.extend(data)
        result = []
        while len(self._buffer) >= 2:
            length = self._buffer[1]
            if length < 2 or length > 64:
                del self._buffer[0]
                continue
            total = length + 2
            if len(self._buffer) < total:
                break
            raw = bytes(self._buffer[:total])
            del self._buffer[:total]
            frame_type = raw[2]
            payload = raw[3:-1]
            if crc8_dvb_s2(raw[2:-1]) != raw[-1]:
                self.crc_errors += 1
                continue
            result.append(CrsfFrame(raw[0], frame_type, payload))
            self.frames += 1
        return result


class CrsfRuntime(QObject):
    """CRSF telemetry. ``feed`` may be called from any thread; the screen is told from the GUI thread, at most
    10 times a second (CRSF sends 50-150 frames a second)."""

    changed = Signal()
    _wake = Signal()
    STALE_SECONDS = 3.0

    def __init__(self, clock=time.monotonic):
        super().__init__()
        self._clock = clock
        self._lock = threading.RLock()
        # The thread that made this object (the GUI's); never QThread.currentThread() from a reader thread: PySide
        # wrappers of adopted threads crashed on Linux.
        self._gui_thread = threading.get_ident()
        self._wake_pending = False
        self._wake.connect(self._on_wake, Qt.QueuedConnection)
        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.setInterval(100)
        self._emit_timer.timeout.connect(self._emit_changed)
        self._parser = CrsfParser()
        self._values = {}
        self._updated = {}
        self._last_frame = None
        self._error = ''
        self._expiry_timer = QTimer(self)
        self._expiry_timer.setInterval(250)
        self._expiry_timer.timeout.connect(self._refresh_freshness)

    @Property('QVariantMap', notify=changed)
    def telemetry(self):
        with self._lock:
            return self._telemetry_locked()

    def _telemetry_locked(self):
        now = self._clock()
        observed = self._last_frame is not None
        fresh = observed and now - self._last_frame <= self.STALE_SECONDS
        values = {k: v for k, v in self._values.items() if now - self._updated.get(k, 0) <= self.STALE_SECONDS}
        values.update(
            {
                'connected': True if fresh else (False if observed else None),
                'armed': None,
                'flightMode': None,
                'health': 'ok' if fresh else ('stale' if observed else None),
                'ages': {k: round(now - stamp, 3) for k, stamp in self._updated.items()},
                'freshness': {k: now - stamp <= self.STALE_SECONDS for k, stamp in self._updated.items()},
                'link': {'protocol': 'CRSF', 'frames': self._parser.frames, 'crcErrors': self._parser.crc_errors},
            }
        )
        return values

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Slot(bytes)
    def feed(self, data):
        with self._lock:
            frames = self._parser.feed(data)
            if not frames:
                return
            for frame in frames:
                self._last_frame = self._clock()
                self._decode(frame.frame_type, frame.payload)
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
        return fresh, frozenset(k for k, stamp in self._updated.items() if now - stamp <= self.STALE_SECONDS)

    def _emit_changed(self):
        with self._lock:
            self._told_freshness = self._freshness_state()
        self.changed.emit()

    def _refresh_freshness(self):
        with self._lock:
            stale = self._last_frame is None or self._clock() - self._last_frame > self.STALE_SECONDS
            flipped = self._freshness_state() != getattr(self, '_told_freshness', None)
        if stale:
            self._expiry_timer.stop()
        if flipped:
            self._emit_changed()

    def _set(self, values):
        stamp = self._clock()
        self._values.update(values)
        self._updated.update({key: stamp for key in values})

    def _decode(self, frame_type, payload):
        if frame_type == CRSF_FRAMETYPE_BATTERY_SENSOR and len(payload) >= 8:
            self._set(
                {
                    'batteryVoltage': int.from_bytes(payload[0:2], 'big') / 10.0,
                    'current': int.from_bytes(payload[2:4], 'big') / 10.0,
                    'batteryRemaining': payload[7],
                    'consumedMah': int.from_bytes(payload[4:7], 'big'),
                }
            )
        elif frame_type == CRSF_FRAMETYPE_GPS and len(payload) >= 15:
            lat = int.from_bytes(payload[0:4], 'big', signed=True) / 1e7
            lon = int.from_bytes(payload[4:8], 'big', signed=True) / 1e7
            self._set(
                {
                    'latitude': lat if (lat or lon) else None,
                    'longitude': lon if (lat or lon) else None,
                    'groundSpeed': int.from_bytes(payload[8:10], 'big') / 10.0,
                    'heading': int.from_bytes(payload[10:12], 'big') / 100.0,
                    'altitude': float(int.from_bytes(payload[12:14], 'big') - 1000),
                    'satellites': payload[14],
                }
            )
        elif frame_type == CRSF_FRAMETYPE_LINK_STATISTICS and len(payload) >= 5:
            # Uplink RSSI ant1/ant2 (-dBm), uplink link quality (%), uplink SNR (int8),
            # active antenna. Link quality is a percentage, not a raw RSSI value.
            antenna = 1 if payload[4] == 1 else 0
            self._set(
                {
                    'rssiDbm': -int(payload[antenna]),
                    'linkQuality': int(payload[2]),
                    'snr': payload[3] - 256 if payload[3] > 127 else payload[3],
                }
            )
