"""The landing-zone runtime: local toggle, persistence, human states, no vehicle control."""

import math
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, Signal

import landing_zone as lz


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=""):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value

    def sync(self):
        pass


class FakeTelemetry(QObject):
    changed = Signal()

    def __init__(self, data=None):
        super().__init__()
        self._data = dict(data or {'connected': True})

    @property
    def telemetry(self):
        return dict(self._data)

    def set(self, data):
        self._data = dict(data)
        self.changed.emit()


class FakeWind:
    def __init__(self, wind=None, available=None):
        self.wind = dict(wind or {})
        self.available = bool(self.wind) if available is None else available


def app():
    return QCoreApplication.instance() or QCoreApplication([])


def flight(**values):
    base = {
        'connected': True,
        'relativeAltitude': 100.0,
        'altitude': 100.0,
        'velocityNorth': 10.0,
        'velocityEast': 0.0,
        'velocityDown': 0.5,
        'climb': None,
        'hdop': 1.0,
        'satellites': 12,
        'freshness': {},
    }
    base.update(values)
    return base


def runtime(telemetry=None, settings=None, wind=None):
    app()
    return lz.LandingZoneRuntime(telemetry or FakeTelemetry(flight()), wind=wind, settings=settings or FakeSettings())


def test_default_is_off_and_shows_nothing():
    instance = runtime()
    assert instance.enabled is False
    prediction = instance.prediction
    assert prediction['enabled'] is False
    assert prediction['available'] is False


def test_toggle_on_recomputes_the_prediction():
    instance = runtime(wind=FakeWind({'speedMs': 3.0, 'fromDeg': 90.0}))
    assert instance.toggle() is True
    assert instance.enabled is True
    prediction = instance.prediction
    assert prediction['enabled'] is True
    assert prediction['available'] is True
    assert prediction['confidence'] == 'degraded', 'a forecast wind is not a measurement'
    assert prediction['distanceText'].startswith('≈ ')
    assert 'азимут' in prediction['bearingText']
    assert prediction['semiMajor'] > 0 and prediction['semiMinor'] > 0
    assert prediction['windText'].startswith('вітер за прогнозом')


def test_toggle_off_clears_the_overlay_data():
    instance = runtime(wind=FakeWind({'speedMs': 3.0, 'fromDeg': 90.0}))
    instance.toggle()
    assert instance.toggle() is False
    prediction = instance.prediction
    assert prediction['enabled'] is False
    assert prediction['available'] is False


def test_the_toggle_is_remembered_between_launches():
    settings = FakeSettings()
    first = runtime(settings=settings, wind=FakeWind({'speedMs': 1.0, 'fromDeg': 0.0}))
    first.toggle()
    assert settings.value(lz.SETTINGS_KEY) == 'true'
    second = runtime(settings=settings, wind=FakeWind({'speedMs': 1.0, 'fromDeg': 0.0}))
    assert second.enabled is True
    second.toggle()
    assert settings.value(lz.SETTINGS_KEY) == 'false'


def test_refresh_follows_fresh_telemetry():
    telemetry = FakeTelemetry(flight(velocityNorth=0.0))
    instance = runtime(telemetry=telemetry, wind=FakeWind({'speedMs': 2.0, 'fromDeg': 0.0}))
    instance.setEnabled(True)
    assert instance.prediction['distanceText'].startswith('≈ 0')
    telemetry.set(flight(velocityNorth=20.0))
    instance.refresh()
    assert instance.prediction['distance'] > 50


def test_missing_height_is_explained_in_human_words():
    instance = runtime(telemetry=FakeTelemetry(flight(relativeAltitude=None, altitude=None)))
    instance.setEnabled(True)
    prediction = instance.prediction
    assert prediction['available'] is False
    assert prediction['reason'] == 'no-height'
    assert 'висота' in prediction['reasonText']


def test_stale_motion_is_explained_in_human_words():
    instance = runtime(telemetry=FakeTelemetry(flight(freshness={'velocityNorth': False})))
    instance.setEnabled(True)
    prediction = instance.prediction
    assert prediction['available'] is False
    assert prediction['reason'] == 'stale'
    assert 'застаріли' in prediction['reasonText']


def test_missing_wind_is_shown_as_unknown_wind():
    instance = runtime(wind=None)
    instance.setEnabled(True)
    prediction = instance.prediction
    assert prediction['available'] is True
    assert prediction['confidence'] == 'degraded'
    assert prediction['windText'] == 'вітер невідомий'


def test_disabled_runtime_does_no_estimation_work():
    calls = []

    def estimator(sample, wind=None, wind_kind=None):
        calls.append(1)
        return {
            'available': True,
            'confidence': 'good',
            'reason': '',
            'north': 1.0,
            'east': 0.0,
            'distance': 1.0,
            'bearing': 0.0,
            'time_s': 1.0,
            'semi_major': 10.0,
            'semi_minor': 5.0,
            'uncertainty': 10.0,
            'wind_used': True,
            'wind_kind': 'measured',
            'wind_speed': 1.0,
        }

    app()
    telemetry = FakeTelemetry(flight())
    instance = lz.LandingZoneRuntime(telemetry, wind=None, settings=FakeSettings(), estimator=estimator)
    telemetry.set(flight(velocityNorth=30.0))
    instance._tick()
    assert calls == [], 'nothing is computed while the overlay is off'
    instance.setEnabled(True)
    assert len(calls) == 1
    telemetry.set(flight(velocityNorth=31.0))
    instance._tick()
    assert len(calls) == 2, 'fresh telemetry is computed while the overlay is on'


def test_the_prediction_never_carries_vehicle_control():
    forbidden = (
        'VehicleRuntime',
        'pymavlink',
        'mavutil',
        'setFlightMode',
        'arm(',
        'disarm',
        'send_rc',
        'openipc',
        'paramiko',
    )
    for name in ('landing_area.py', 'landing_zone.py'):
        source = (Path(__file__).with_name(name)).read_text(encoding='utf-8').lower()
        for token in forbidden:
            assert token.lower() not in source, name + ' must not touch vehicle control: ' + token
    instance = runtime()
    for method in ('arm', 'disarm', 'setFlightMode', 'sendRc', 'takeoff', 'motor'):
        assert not hasattr(instance, method), method


def test_without_gps_the_card_says_rough_and_relative_to_the_nose():
    data = flight(velocityNorth=None, velocityEast=None, roll=25.0, pitch=0.0, hdop=None, satellites=None)
    instance = runtime(telemetry=FakeTelemetry(data))
    instance.setEnabled(True)
    prediction = instance.prediction
    assert prediction['available'] is True
    assert prediction['confidence'] == 'rough'
    assert prediction['confidenceText'] == 'грубий прогноз (без GPS)'
    assert prediction['frame'] == 'body'
    assert prediction['bearingText'] == 'праворуч 90° від носа'
    assert prediction['markerHeading'] == 0.0


def test_without_gps_but_with_a_compass_the_card_shows_an_azimuth():
    data = flight(velocityNorth=None, velocityEast=None, roll=0.0, pitch=-20.0, yaw=270.0, magPresent=True)
    instance = runtime(telemetry=FakeTelemetry(data))
    instance.setEnabled(True)
    prediction = instance.prediction
    assert prediction['confidence'] == 'rough'
    assert prediction['bearingText'] == 'азимут 270°'
    assert prediction['markerHeading'] == 270.0


def test_gps_prediction_leaves_the_marker_on_the_telemetry_heading():
    instance = runtime(wind=FakeWind({'speedMs': 3.0, 'fromDeg': 90.0}))
    instance.setEnabled(True)
    assert math.isnan(instance.prediction['markerHeading'])


def test_short_tilt_corrections_are_smoothed():
    now = [0.0]
    telemetry = FakeTelemetry(flight(velocityNorth=None, velocityEast=None, roll=0.0, pitch=0.0))
    app()
    instance = lz.LandingZoneRuntime(telemetry, settings=FakeSettings(), clock=lambda: now[0])
    instance.setEnabled(True)
    assert instance.prediction['distance'] == 0
    now[0] = 0.2
    telemetry.set(flight(velocityNorth=None, velocityEast=None, roll=0.0, pitch=-30.0))
    instance.refresh()
    jolt = instance.prediction['distance']
    now[0] = 5.0
    instance.refresh()
    steady = instance.prediction['distance']
    assert 0 < jolt < steady * 0.5, (jolt, steady)


def test_missing_attitude_without_gps_is_explained():
    instance = runtime(telemetry=FakeTelemetry(flight(velocityNorth=None, velocityEast=None)))
    instance.setEnabled(True)
    prediction = instance.prediction
    assert prediction['reason'] == 'no-attitude'
    assert 'нахилу' in prediction['reasonText']


def test_height_jitter_around_zero_does_not_flap_the_card():
    telemetry = FakeTelemetry(flight(relativeAltitude=0.0, altitude=0.0))
    instance = runtime(telemetry=telemetry)
    instance.setEnabled(True)
    seen = set()
    for height in (0.1, -0.2, 0.25, 0.0, 0.2, -0.1):
        telemetry.set(flight(relativeAltitude=height, altitude=height))
        instance.refresh()
        seen.add(instance.prediction['reason'])
    assert seen == {'on-ground'}


def test_airborne_state_is_kept_between_the_thresholds_and_released_below_ground_limit():
    telemetry = FakeTelemetry(flight(relativeAltitude=5.0))
    instance = runtime(telemetry=telemetry)
    instance.setEnabled(True)
    assert instance.prediction['available'] is True
    for height in (0.8, 0.5, 0.35, 0.9):
        telemetry.set(flight(relativeAltitude=height))
        instance.refresh()
        assert instance.prediction['available'] is True, height
    telemetry.set(flight(relativeAltitude=0.2))
    instance.refresh()
    assert instance.prediction['reason'] == 'on-ground'
    telemetry.set(flight(relativeAltitude=0.7))
    instance.refresh()
    assert instance.prediction['reason'] == 'on-ground'
    telemetry.set(flight(relativeAltitude=1.5))
    instance.refresh()
    assert instance.prediction['available'] is True


def test_a_drone_not_armed_is_always_on_the_ground():
    telemetry = FakeTelemetry(flight(relativeAltitude=30.0, armed=False))
    instance = runtime(telemetry=telemetry)
    instance.setEnabled(True)
    assert instance.prediction['reason'] == 'on-ground'
    telemetry.set(flight(relativeAltitude=30.0, armed=True))
    instance.refresh()
    assert instance.prediction['available'] is True
