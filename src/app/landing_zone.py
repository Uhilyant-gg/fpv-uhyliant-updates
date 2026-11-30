"""Read-only OSD runtime for the probable landing area of the drone itself.

This object only reads the normalized telemetry and the optional wind source, asks
`landing_area.estimate` for numbers and hands the result to QML. It has no reference to the vehicle
runtime, to arm/flight-mode functions or to any command transport; the toggle is a local setting.

The estimate is recomputed at most twice a second while the overlay is on, and never while it is
off.
"""

from __future__ import annotations


from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import app_paths
import landing_area

SETTINGS_KEY = 'landing-zone/enabled'
REFRESH_MS = 500
CONFIDENCE_TEXT = {
    landing_area.GOOD: 'добрий прогноз',
    landing_area.DEGRADED: 'приблизний прогноз',
    landing_area.UNAVAILABLE: 'прогноз недоступний',
}


def _number_text(value, digits, suffix):
    try:
        return f'{float(value):.{digits}f}'.replace('.', ',') + suffix
    except (TypeError, ValueError):
        return '—'


class LandingZoneRuntime(QObject):
    changed = Signal()

    def __init__(self, telemetry, wind=None, settings=None, estimator=None, parent=None):
        super().__init__(parent)
        self._telemetry = telemetry
        self._wind = wind
        self._settings = settings or app_paths.settings()
        self._estimate = estimator or landing_area.estimate
        self._enabled = self._saved_enabled()
        self._dirty = True
        self._prediction = self._unavailable()
        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self._tick)
        changed = getattr(telemetry, 'changed', None)
        if changed is not None:
            changed.connect(self._telemetry_changed)
        if self._enabled:
            self._timer.start()

    # --- persisted local toggle ---------------------------------------------------------
    def _saved_enabled(self):
        try:
            return str(self._settings.value(SETTINGS_KEY, 'false')).lower() in ('true', '1')
        except Exception:
            return False

    @Property(bool, notify=changed)
    def enabled(self):
        return self._enabled

    @Slot(bool, result=bool)
    def setEnabled(self, value):
        value = bool(value)
        if value == self._enabled:
            return True
        self._enabled = value
        try:
            self._settings.setValue(SETTINGS_KEY, 'true' if value else 'false')
            self._settings.sync()
        except Exception:
            pass
        if value:
            self._dirty = True
            self.refresh()
            self._timer.start()
        else:
            self._timer.stop()
            self._prediction = self._unavailable()
        self.changed.emit()
        return True

    @Slot(result=bool)
    def toggle(self):
        """Flip the local overlay and return the new state (True = shown)."""
        self.setEnabled(not self._enabled)
        return self._enabled

    # --- the prediction QML draws ----------------------------------------------------------
    @Property('QVariantMap', notify=changed)
    def prediction(self):
        return dict(self._prediction)

    @Slot()
    def refresh(self):
        result = self._estimate(self._sample(), *self._wind_now())
        self._prediction = self._present(result)
        self._dirty = False
        self.changed.emit()

    # --- internals ---------------------------------------------------------------------------
    def _telemetry_changed(self):
        self._dirty = True

    def _tick(self):
        if not self._enabled:
            return
        if self._dirty:
            self.refresh()

    def _sample(self):
        telemetry = dict(getattr(self._telemetry, 'telemetry', {}) or {})
        return {
            'connected': telemetry.get('connected'),
            'relativeAltitude': telemetry.get('relativeAltitude'),
            'altitude': telemetry.get('altitude'),
            'velocityNorth': telemetry.get('velocityNorth'),
            'velocityEast': telemetry.get('velocityEast'),
            'velocityDown': telemetry.get('velocityDown'),
            'climb': telemetry.get('climb'),
            'groundSpeed': telemetry.get('groundSpeed'),
            'hdop': telemetry.get('hdop'),
            'satellites': telemetry.get('satellites'),
            'freshness': telemetry.get('freshness') or {},
        }

    def _wind_now(self):
        wind = self._wind
        if wind is None:
            return None, None
        try:
            available = bool(getattr(wind, 'available', False))
            values = dict(getattr(wind, 'wind', {}) or {})
        except Exception:
            return None, None
        if not available or not values:
            return None, None
        return values, 'forecast'

    def _present(self, result):
        available = result.get('available') is True
        confidence = result.get('confidence') or landing_area.UNAVAILABLE
        wind_kind = result.get('wind_kind') or ''
        if not available:
            reason = result.get('reason') or 'no-telemetry'
            return {
                'enabled': self._enabled,
                'available': False,
                'confidence': landing_area.UNAVAILABLE,
                'confidenceText': CONFIDENCE_TEXT[landing_area.UNAVAILABLE],
                'reason': reason,
                'reasonText': landing_area.REASONS.get(reason, 'прогноз недоступний'),
                'distanceText': '',
                'bearingText': '',
                'timeText': '',
                'uncertaintyText': '',
                'windText': '',
                'north': 0.0,
                'east': 0.0,
                'semiMajor': 0.0,
                'semiMinor': 0.0,
                'bearing': 0.0,
                'distance': 0.0,
                'timeS': 0.0,
            }
        wind_text = (
            'вітер за прогнозом: ' + _number_text(result.get('wind_speed'), 1, ' м/с')
            if wind_kind == 'forecast'
            else (
                'вітер виміряно: ' + _number_text(result.get('wind_speed'), 1, ' м/с')
                if wind_kind == 'measured'
                else 'вітер невідомий'
            )
        )
        return {
            'enabled': self._enabled,
            'available': True,
            'confidence': confidence,
            'confidenceText': CONFIDENCE_TEXT.get(confidence, ''),
            'reason': result.get('reason') or '',
            'reasonText': '',
            'distanceText': '≈ ' + _number_text(result.get('distance'), 0, ' м'),
            'bearingText': 'азимут ' + _number_text(result.get('bearing'), 0, '°'),
            'timeText': 'падіння за ' + _number_text(result.get('time_s'), 1, ' с'),
            'uncertaintyText': '± ' + _number_text(result.get('uncertainty'), 0, ' м'),
            'windText': wind_text,
            'north': float(result.get('north') or 0.0),
            'east': float(result.get('east') or 0.0),
            'semiMajor': float(result.get('semi_major') or 0.0),
            'semiMinor': float(result.get('semi_minor') or 0.0),
            'bearing': float(result.get('bearing') or 0.0),
            'distance': float(result.get('distance') or 0.0),
            'timeS': float(result.get('time_s') or 0.0),
        }

    def _unavailable(self):
        return {
            'enabled': self._enabled,
            'available': False,
            'confidence': landing_area.UNAVAILABLE,
            'confidenceText': CONFIDENCE_TEXT[landing_area.UNAVAILABLE],
            'reason': 'no-telemetry',
            'reasonText': landing_area.REASONS['no-telemetry'],
            'distanceText': '',
            'bearingText': '',
            'timeText': '',
            'uncertaintyText': '',
            'windText': '',
            'north': 0.0,
            'east': 0.0,
            'semiMajor': 0.0,
            'semiMinor': 0.0,
            'bearing': 0.0,
            'distance': 0.0,
            'timeS': 0.0,
        }


