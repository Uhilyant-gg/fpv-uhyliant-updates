"""Setting up the flight screen without a camera: clearly not-real data that moves.

Owner decision: "Налаштування польотного екрану" opens the flight screen with simulated video,
flight controller, network and Starlink data, marked "РЕЖИМ НАЛАШТУВАННЯ — дані не справжні",
so the OSD, windows, sound and map can be arranged and every warning seen. Nothing here ever
reaches a real flight: the data is used only while this mode is on.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

SCENARIOS = {
    'good': 'Добрий зв’язок',
    'dropout': 'Обрив відео',
    'loss': 'Втрати пакетів',
    'obstruction': 'Перешкода Starlink',
    'battery': 'Низький заряд',
}


AUDIO_DEFAULT = {'muted': False, 'volume': 70, 'mic': True, 'micVolume': 60, 'rate': 8000}


class SetupSimRuntime(QObject):
    changed = Signal()

    def __init__(self, interval_ms=200, clock=time.monotonic, parent=None):
        super().__init__(parent)
        self._clock = clock
        self._active = False
        self._scenario = 'good'
        self._t0 = 0.0
        self._history = []
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)
        self._last_second = -1
        # The sound panel while setting up the flight screen: it only looks real (owner, 2026-12-02);
        # nothing goes to a camera and nothing plays.
        self._audio = dict(AUDIO_DEFAULT)

    # --- control ---------------------------------------------------------------
    @Slot()
    def start(self):
        self._active = True
        self._scenario = 'good'
        self._t0 = self._clock()
        self._history = [30] * 60
        self._timer.start()
        self.changed.emit()

    @Property('QVariantMap', notify=changed)
    def audio(self):
        return dict(self._audio)

    @Slot(str, 'QVariant')
    def setAudio(self, key, value):
        """The sound panel's controls while setting up: they move, nothing else happens."""
        if key not in AUDIO_DEFAULT:
            return
        if isinstance(AUDIO_DEFAULT[key], bool):
            self._audio[key] = bool(value)
        else:
            try:
                self._audio[key] = int(value)
            except (TypeError, ValueError):
                return
        self.changed.emit()

    @Slot()
    def stop(self):
        self._active = False
        self._timer.stop()
        self.changed.emit()

    @Slot(str)
    def setScenario(self, name):
        if name in SCENARIOS:
            self._scenario = name
            self._t0 = self._clock()
            self.changed.emit()

    def _tick(self):
        second = int(self._clock() - self._t0)
        if second != self._last_second:
            self._last_second = second
            self._history = (self._history + [self.linkFps])[-60:]
        self.changed.emit()

    # --- what the flight screen shows ---------------------------------------------
    def _elapsed(self):
        return max(0.0, self._clock() - self._t0)

    @Property(bool, notify=changed)
    def active(self):
        return self._active

    @Property(str, notify=changed)
    def scenario(self):
        return self._scenario

    @Property('QVariantList', constant=True)
    def scenarios(self):
        return [{'key': k, 'label': v} for k, v in SCENARIOS.items()]

    @Property('QVariantMap', notify=changed)
    def telemetry(self):
        s = self._elapsed()
        battery = 22 if self._scenario == 'battery' else max(30, 86 - int(s / 20))
        voltage = 14.1 if self._scenario == 'battery' else round(16.6 - (86 - battery) * 0.02, 2)
        lost = self._scenario == 'dropout'
        return {
            'connected': True,
            'provider': 'setup',
            'armed': True,
            'flightMode': 'ACRO',
            'batteryVoltage': voltage,
            'current': 18.5,
            'batteryRemaining': battery,
            'gpsFix': 3,
            'satellites': 14,
            'hdop': 0.9,
            'altitude': round(42 + 8 * math.sin(s / 6), 1),
            'groundSpeed': round(14 + 4 * math.sin(s / 4), 1),
            'heading': int((s * 9) % 360),
            'homeDistance': int(350 + 120 * math.sin(s / 15)),
            'homeBearing': int((180 + s * 9) % 360),
            'roll': round(12 * math.sin(s / 2), 1),
            'pitch': round(6 * math.sin(s / 3), 1),
            'yaw': int((s * 9) % 360),
            'rssi': 40 if lost else 80,
            'rssiDbm': -98 if lost else -62,
            'linkQuality': 35 if self._scenario in ('loss', 'dropout') else 98,
            'freshness': 'fresh',
            'health': 'ok',
        }

    @Property('QVariantMap', notify=changed)
    def video(self):
        return {'state': 'lost' if self._scenario == 'dropout' else 'playing', 'streamId': 'setup'}

    @Property(int, notify=changed)
    def linkFps(self):
        if self._scenario == 'dropout':
            return 0
        if self._scenario == 'loss':
            return 18 + int(6 * math.sin(self._elapsed()))
        return 30

    @Property(bool, notify=changed)
    def linkLost(self):
        return self._scenario == 'dropout'

    @Property(int, notify=changed)
    def linkLostSeconds(self):
        return int(self._elapsed()) if self._scenario == 'dropout' else 0

    @Property(bool, notify=changed)
    def linkWarning(self):
        return self._scenario in ('loss', 'obstruction')

    @Property('QVariantList', notify=changed)
    def linkHistory(self):
        return list(self._history)

    @Property(str, notify=changed)
    def starlinkText(self):
        return 'перешкода в небі' if self._scenario == 'obstruction' else 'на зв’язку'

    @Property(str, notify=changed)
    def alertText(self):
        return {
            'dropout': 'Відео втрачено — так виглядатиме обрив зв’язку',
            'loss': 'Втрати пакетів 6 % — так виглядатиме нестабільний зв’язок',
            'obstruction': 'Перешкода в небі для Starlink — так виглядатиме попередження антени',
            'battery': 'Низький заряд батареї — так виглядатиме попередження польотника',
        }.get(self._scenario, '')
