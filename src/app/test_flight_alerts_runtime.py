import json
import unittest

from PySide6.QtCore import QCoreApplication, QObject, QSettings, Signal

from backend import Station
from flight_alerts import DEFAULT_THRESHOLDS
from flight_alerts_runtime import FlightAlertsRuntime


class Settings:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.sync_status = QSettings.NoError

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value

    def sync(self):
        pass

    def status(self):
        return self.sync_status


class Telemetry(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.telemetry = {"connected": None}

    def set(self, **values):
        self.telemetry = values
        self.changed.emit()


class StationThresholdTests(unittest.TestCase):
    def test_defaults_then_persisted_changes_survive_restart(self):
        settings = Settings()
        station = Station(settings)
        self.assertEqual(station.alertThresholds, DEFAULT_THRESHOLDS)
        self.assertTrue(station.setAlertThreshold("linkQualityMin", 65))
        self.assertTrue(station.setAlertThreshold("cellCount", 6))
        self.assertEqual(json.loads(settings.values["alerts/thresholds"])["linkQualityMin"], 65)
        restarted = Station(settings)
        self.assertEqual(restarted.alertThresholds["linkQualityMin"], 65)
        self.assertEqual(restarted.alertThresholds["cellCount"], 6)

    def test_invalid_values_are_rejected_and_reset_restores_defaults(self):
        settings = Settings()
        station = Station(settings)
        self.assertFalse(station.setAlertThreshold("linkQualityMin", 150))
        self.assertFalse(station.setAlertThreshold("nope", 1))
        self.assertEqual(station.alertThresholds, DEFAULT_THRESHOLDS)
        station.setAlertThreshold("batteryRemainingMin", 35)
        self.assertTrue(station.resetAlertThresholds())
        self.assertEqual(Station(settings).alertThresholds, DEFAULT_THRESHOLDS)

    def test_corrupt_stored_thresholds_fall_back_to_defaults(self):
        station = Station(Settings({"alerts/thresholds": "{not json"}))
        self.assertEqual(station.alertThresholds, DEFAULT_THRESHOLDS)

    def test_failed_save_is_reported(self):
        settings = Settings()
        station = Station(settings)
        settings.sync_status = QSettings.AccessError
        self.assertFalse(station.setAlertThreshold("linkQualityMin", 60))


class FlightAlertsRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_alerts_follow_telemetry_and_thresholds(self):
        telemetry = Telemetry()
        station = Station(Settings())
        runtime = FlightAlertsRuntime(telemetry, station)
        self.assertFalse(runtime.active)
        telemetry.set(connected=True, linkQuality=45)
        self.assertTrue(runtime.active)
        self.assertEqual(runtime.level, "critical")
        self.assertIn("LQ 45%", runtime.text)
        station.setAlertThreshold("linkQualityMin", 40)
        self.assertFalse(runtime.active)
        telemetry.set(connected=False)
        self.assertEqual(runtime.text, "Телеметрію втрачено")

    def test_no_lost_banner_for_telemetry_that_never_came(self):
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        telemetry.set(connected=False)
        self.assertFalse(runtime.active, "a drone without a flight-controller link is not an emergency")
        telemetry.set(connected=True)
        telemetry.set(connected=False)
        self.assertEqual(runtime.text, "Телеметрію втрачено")
        runtime.resetSession()
        self.assertFalse(runtime.active, "a new flight starts clean")

    def test_telemetry_seen_tells_the_screens_when_missing_data_is_a_fault(self):
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        self.assertFalse(runtime.telemetrySeen)
        telemetry.set(connected=True)
        self.assertTrue(runtime.telemetrySeen)
        telemetry.set(connected=False)
        self.assertTrue(runtime.telemetrySeen, "lost after it was there: still a fault")
        runtime.resetSession()
        self.assertFalse(runtime.telemetrySeen)


if __name__ == "__main__":
    unittest.main()


class SessionAlertsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_disarm_in_the_air_shows_for_a_while_landing_does_not(self):
        now = [0.0]
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()), clock=lambda: now[0])
        telemetry.set(connected=True, armed=True, relativeAltitude=30)
        telemetry.set(connected=True, armed=False, relativeAltitude=30)
        self.assertIn("Мотори вимкнено", runtime.text)
        now[0] += 20
        runtime.refresh()
        self.assertFalse(runtime.active)
        telemetry.set(connected=True, armed=True, relativeAltitude=0.5)
        telemetry.set(connected=True, armed=False, relativeAltitude=0.5)
        self.assertFalse(runtime.active, "a landing is not a warning")

    def test_gps_lost_only_after_a_fix(self):
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        telemetry.set(connected=True, gpsFix=1)
        self.assertFalse(runtime.active)
        telemetry.set(connected=True, gpsFix=3)
        telemetry.set(connected=True, gpsFix=1)
        self.assertIn("GPS втрачено", runtime.text)
        self.assertTrue(any(s["key"] == "showGps" for s in runtime.switches))
