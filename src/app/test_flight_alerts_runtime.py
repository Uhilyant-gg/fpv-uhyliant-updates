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
        station.setAlertThreshold("homeDistanceMax", 3500)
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
        self.assertEqual(runtime.text, "Дані польотника втрачено")

    def test_after_the_first_arm_the_ground_says_nothing_about_the_battery(self):
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        low = dict(connected=True, batteryVoltage=13.6, cellCount=4)
        codes = lambda: [a["code"] for a in runtime.alerts]  # noqa: E731
        telemetry.set(**low, armed=False)
        self.assertIn("cell-voltage-low", codes())
        telemetry.set(**low, armed=True)
        self.assertIn("cell-voltage-low", codes())
        telemetry.set(**low, armed=False)
        self.assertNotIn("cell-voltage-low", codes())
        runtime.resetSession()  # a new flight: it is told again
        self.assertIn("cell-voltage-low", codes())

    def test_battery_alert_without_a_cell_count_from_anybody(self):
        # Audit 2.1.48, U6: CRSF, old MSP and ArduPilot's default give the pack voltage only: no alert at any voltage.
        now = [0.0]
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()), clock=lambda: now[0])
        telemetry.set(connected=True, armed=False, batteryVoltage=25.0)
        self.assertEqual(runtime.cells, {"count": 6, "source": "guess"})
        self.assertFalse(runtime.active)
        now[0] = 5.0
        telemetry.set(connected=True, armed=True, batteryVoltage=20.4)
        self.assertIn("3,40 В на банку (6S за напругою)", runtime.text)
        self.assertEqual(runtime.level, "critical")

    def test_cells_typed_or_from_the_controller_are_not_a_guess(self):
        telemetry = Telemetry()
        station = Station(Settings())
        runtime = FlightAlertsRuntime(telemetry, station)
        telemetry.set(connected=True, batteryVoltage=21.5)
        self.assertEqual(runtime.cells, {"count": 5, "source": "guess"})
        station.setAlertThreshold("cellCount", 6)
        self.assertEqual(runtime.cells, {"count": 6, "source": "manual"})
        telemetry.set(connected=True, batteryVoltage=21.5, cellCount=6)
        station.setAlertThreshold("cellCount", 0)
        self.assertEqual(runtime.cells, {"count": 6, "source": "fc"})
        # ArduPilot: its own threshold for the whole pack
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        telemetry.set(connected=True, batteryVoltage=21.5, fcLowVolt=21.6)
        self.assertEqual(runtime.cells, {"count": 0, "source": "pack"})
        self.assertIn("поріг польотника 21,6 В", runtime.text)

    def test_far_from_home_on_a_controller_that_gives_only_the_position(self):
        # U7: Betaflight / INAV over MSP: no «homeDistance», the alert could never fire.
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        here = dict(connected=True, provider="MSP", gpsFix=3, latitude=50.0, longitude=30.0)
        telemetry.set(**here, armed=False)
        telemetry.set(**here, armed=True)
        self.assertFalse(runtime.active)
        telemetry.set(**{**here, "latitude": 50.03}, armed=True)  # 3.3 km
        self.assertEqual(runtime.text, "Далеко від дому: 3,3 км")

    def test_what_this_drone_cannot_warn_about_is_said_next_to_the_switch(self):
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        self.assertEqual(runtime.notes, {})
        telemetry.set(connected=True, provider="MSP", batteryVoltage=16.0, flightMode=None)
        self.assertEqual(sorted(runtime.notes), ["showFailsafe", "showFarFromHome"])
        telemetry.set(connected=True, provider="MSP", batteryVoltage=16.0, latitude=50.0, longitude=30.0, gpsFix=3)
        telemetry.set(connected=True, provider="MSP", batteryVoltage=16.0, gpsFix=0)  # the fix is lost: still a GPS
        self.assertEqual(sorted(runtime.notes), ["showFailsafe"])
        telemetry.set(connected=False)
        self.assertEqual(runtime.notes, {}, "no controller data: nothing is claimed")

    def test_no_lost_banner_for_telemetry_that_never_came(self):
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        telemetry.set(connected=False)
        self.assertFalse(runtime.active, "a drone without a flight-controller link is not an emergency")
        telemetry.set(connected=True)
        telemetry.set(connected=False)
        self.assertEqual(runtime.text, "Дані польотника втрачено")
        runtime.resetSession()
        self.assertFalse(runtime.active, "a new flight starts clean")

    def test_no_lost_telemetry_alert_while_the_station_reboots_the_camera(self):
        # Bench 2.1.36 row 16: a critical «Дані польотника втрачено» for the reboot the pilot asked for (the FC's data
        # come through the camera).
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        restart = [12.0]
        runtime.station_restart = lambda: restart[0]
        telemetry.set(connected=True)
        telemetry.set(connected=False)
        self.assertFalse(runtime.active)
        restart[0] = None
        telemetry.set(connected=False)
        self.assertEqual(runtime.text, "Дані польотника втрачено", "not back after the reboot: a real loss")

    def test_no_lost_alert_after_the_flight_ended_or_at_the_next_start(self):
        # Bench 2026-12-11: the FC link stops on the ground, «Дані польотника втрачено» stayed on after the flight and the
        # next flight's black box wrote it at t=0 every start.
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        runtime.resetSession()
        telemetry.set(connected=True)
        runtime.endSession()
        telemetry.set(connected=False)  # the FC link stops with the flight screen
        self.assertFalse(runtime.active, "nothing on the ground")
        runtime.resetSession()
        self.assertEqual(runtime.alerts, [], "a new flight starts without the old alert")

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

    def fly(self, landing, armed_for=6.0, step=0.5):
        """A runtime that saw a drone armed for some seconds; ``landing(t)`` gives its other data at t s before the
        disarm (0 = the disarm itself). Returns (the alert's code, its text) or ("", "")."""
        now = [0.0]
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()), clock=lambda: now[0])
        left = armed_for
        while left > 0:
            telemetry.set(connected=True, armed=True, **landing(left))
            now[0] += step
            left -= step
        telemetry.set(connected=True, armed=False, **landing(0))
        found = [a for a in runtime.alerts if a["code"].startswith("disarmed")]
        return (found[0]["code"], found[0]["text"]) if found else ("", "")

    def test_only_a_drone_seen_up_there_was_disarmed_in_the_air(self):
        """Bench 2.1.45, bug 3: the drone on the table, no height (the key is there, its value None): every disarm was
        «мотори вимкнулись у повітрі»."""
        up = self.fly(lambda t: {"relativeAltitude": 30 + t, "roll": 3 * t, "pitch": 1.0})
        self.assertEqual(up[0], "disarmed-air")
        self.assertIn("у повітрі", up[1])
        self.assertIn("30 м", up[1])
        # the height above sea level only (CRSF, some MAVLink): counted from where it was armed
        sea = self.fly(lambda t: {"relativeAltitude": None, "altitude": 180.0 if t > 4 else 212.0, "roll": 5 * t})
        self.assertEqual(sea[0], "disarmed-air")
        # low but moving fast: in the air too
        fast = self.fly(lambda t: {"relativeAltitude": 3.5, "groundSpeed": 9.0, "roll": 5 * t})
        self.assertEqual(fast[0], "disarmed-air")

    def test_a_landing_is_no_warning_on_any_drone(self):
        self.assertEqual(self.fly(lambda t: {"relativeAltitude": 0.4 + 2 * t})[0], "", "landed where it took off")
        self.assertEqual(self.fly(lambda t: {"relativeAltitude": -6.0})[0], "", "below the take-off point")
        sea = self.fly(lambda t: {"altitude": 180.0 + (20 if 2 < t < 4 else 0)})
        self.assertEqual(sea[0], "", "above sea level: back to the height it was armed at")

    def test_what_is_not_known_is_not_claimed(self):
        """No barometer or GPS, a hill, a gap in the data: «мотори вимкнено», never «у повітрі»."""
        for name, landing in {
            "no height at all": lambda t: {"relativeAltitude": None, "roll": 0.0},
            "a height that is always 0 (no sensor)": lambda t: {"altitude": 0.0},
            "stands still on a hill": lambda t: {"relativeAltitude": 12.0, "roll": 1.2, "pitch": -0.4},
            "low, not moving": lambda t: {"relativeAltitude": 3.5, "groundSpeed": 0.2, "roll": 5 * t},
            "stale height": lambda t: {"relativeAltitude": 40.0, "freshness": {"relativeAltitude": False}},
        }.items():
            code, text = self.fly(landing)
            self.assertEqual(code, "disarmed", name)
            self.assertNotIn("повітрі", text, name)

    def test_the_data_gone_before_the_disarm_prove_nothing(self):
        now = [0.0]
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()), clock=lambda: now[0])
        telemetry.set(connected=True, armed=True, relativeAltitude=40, roll=9)
        now[0] += 40  # the camera restarted meanwhile
        telemetry.set(connected=True, armed=False, relativeAltitude=0.1, roll=0)
        self.assertEqual([a["code"] for a in runtime.alerts], ["disarmed"])

    def test_gps_lost_only_after_a_fix(self):
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        telemetry.set(connected=True, gpsFix=1)
        self.assertFalse(runtime.active)
        telemetry.set(connected=True, gpsFix=3)
        telemetry.set(connected=True, gpsFix=1)
        self.assertIn("GPS втрачено", runtime.text)
        self.assertFalse(any(s["key"] == "showGps" for s in runtime.switches), "no switch: shown only when it applies")

    def test_gps_lost_quiet_when_gps_source_says_so(self):
        """gps_source.quiet (no GPS on this drone, the pilot's «Не вважати за проблему», Starlink's position)."""
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))

        class Gps(QObject):
            changed = Signal()
            quiet = True

        gps = Gps()
        runtime.attach(gps=gps)
        telemetry.set(connected=True, gpsFix=3)
        telemetry.set(connected=True, gpsFix=1)
        self.assertNotIn("GPS втрачено", runtime.text)
        gps.quiet = False
        gps.changed.emit()
        self.assertIn("GPS втрачено", runtime.text)

    def test_link_quality_seen_only_when_the_controller_reports_it(self):
        telemetry = Telemetry()
        runtime = FlightAlertsRuntime(telemetry, Station(Settings()))
        telemetry.set(connected=True, batteryVoltage=16.0)
        self.assertFalse(runtime.linkQualitySeen, "control over IP: no LQ, no threshold row")
        telemetry.set(connected=True, linkQuality=None)
        self.assertFalse(runtime.linkQualitySeen)
        telemetry.set(connected=True, linkQuality=98)
        self.assertTrue(runtime.linkQualitySeen)
        telemetry.set(connected=False)
        self.assertTrue(runtime.linkQualitySeen, "kept: the row does not blink away with the data")
