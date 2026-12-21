import unittest

from flight_alerts import DEFAULT_THRESHOLDS, evaluate_alerts, validate_threshold, validate_thresholds


def codes(alerts):
    return [a["code"] for a in alerts]


class EvaluateTests(unittest.TestCase):
    def test_healthy_flight_has_no_alerts(self):
        telemetry = {"connected": True, "linkQuality": 99, "batteryRemaining": 80, "batteryVoltage": 16.4}
        self.assertEqual(evaluate_alerts(telemetry, {"cellCount": 4}), [])

    def test_low_values_raise_alerts_most_severe_first(self):
        telemetry = {"connected": True, "linkQuality": 40, "batteryRemaining": 10, "batteryVoltage": 13.6}
        alerts = evaluate_alerts(telemetry, {"cellCount": 4})
        # Owner 2026-12-10: the voltage per cell is the battery warning; no «% заряду» one any more.
        self.assertEqual(codes(alerts), ["link-quality-low", "cell-voltage-low"])
        self.assertEqual([a["level"] for a in alerts], ["critical", "critical"])
        self.assertIn("3.40 В на банку", alerts[1]["text"])

    def test_cell_voltage_needs_operator_cell_count(self):
        telemetry = {"connected": True, "batteryVoltage": 10.0}
        self.assertEqual(evaluate_alerts(telemetry, {}), [])
        self.assertEqual(codes(evaluate_alerts(telemetry, {"cellCount": 4})), ["cell-voltage-low"])

    def test_stale_or_unknown_values_never_alert(self):
        telemetry = {
            "connected": True,
            "linkQuality": 10,
            "batteryRemaining": None,
            "freshness": {"linkQuality": False},
        }
        self.assertEqual(evaluate_alerts(telemetry, None), [])
        self.assertEqual(evaluate_alerts({"connected": None, "linkQuality": 10}, None), [])
        self.assertEqual(evaluate_alerts(None, None), [])

    def test_lost_telemetry_is_critical(self):
        self.assertEqual(codes(evaluate_alerts({"connected": False, "linkQuality": 10}, None)), ["telemetry-lost"])

    def test_zero_threshold_disables_alert(self):
        telemetry = {"connected": True, "linkQuality": 10, "batteryRemaining": 5}
        self.assertEqual(evaluate_alerts(telemetry, {"linkQualityMin": 0, "batteryRemainingMin": 0}), [])


class ThresholdTests(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(validate_threshold("linkQualityMin", 70), 70)
        self.assertEqual(validate_threshold("cellVoltageMin", 3.456), 3.46)
        for name, value in (
            ("linkQualityMin", 101),
            ("linkQualityMin", 50.5),
            ("cellCount", True),
            ("cellVoltageMin", float("nan")),
            ("unknown", 1),
        ):
            with self.assertRaises(ValueError, msg=(name, value)):
                validate_threshold(name, value)

    def test_stored_values_merge_over_defaults_and_invalid_fall_back(self):
        result = validate_thresholds({"linkQualityMin": 60, "cellCount": 99, "extra": 1})
        self.assertEqual(result["linkQualityMin"], 60)
        self.assertEqual(result["cellCount"], DEFAULT_THRESHOLDS["cellCount"])
        self.assertNotIn("extra", result)
        self.assertEqual(validate_thresholds("garbage"), DEFAULT_THRESHOLDS)


if __name__ == "__main__":
    unittest.main()


class NewAlertsTests(unittest.TestCase):
    """Owner, 2.0.43 tests: every simulated scenario's warning is a real one, each with its switch."""

    def test_fc_cell_count_is_used_when_the_operator_left_it_unset(self):
        telemetry = {"connected": True, "batteryVoltage": 13.6, "cellCount": 4}
        self.assertEqual(codes(evaluate_alerts(telemetry, {})), ["cell-voltage-low"])

    def test_stale_failsafe_gps_far_and_disarm(self):
        telemetry = {"connected": True, "health": "stale", "flightMode": "RTL", "gpsFix": 1, "homeDistance": 2400}
        alerts = evaluate_alerts(telemetry, {}, {"gpsSeen": True, "disarmedRecently": True})
        self.assertEqual(codes(alerts), ["telemetry-stale", "failsafe", "gps-lost", "far-from-home", "disarmed"])
        self.assertIn("2,4 км", alerts[3]["text"])
        # A drone that never had a fix is not «GPS втрачено».
        self.assertNotIn("gps-lost", codes(evaluate_alerts(telemetry, {}, {"gpsSeen": False})))
        # Nor one whose position Starlink gives, or the pilot's «Не вважати за проблему» (gps_source.quiet).
        self.assertNotIn("gps-lost", codes(evaluate_alerts(telemetry, {}, {"gpsSeen": True, "gpsQuiet": True})))

    def test_station_alerts_and_switches(self):
        station = {"lowSpace": True, "freeSpaceText": "вільно 0,4 ГБ", "cameraTempC": 92}
        alerts = evaluate_alerts({"connected": True}, {}, None, station)
        # «Мало місця для запису» is said once at «Почати політ», never on the OSD (owner 2026-12-10).
        self.assertEqual(codes(alerts), ["camera-hot"])
        self.assertEqual(alerts[0]["level"], "critical")
        self.assertEqual(codes(evaluate_alerts({}, {}, None, {"cameraTempC": 80})), ["camera-hot"])
        self.assertEqual(alerts[0]["text"], "Камера перегріта: 92 °C · вона пригальмовує, дайте їй охолонути")
        warm = evaluate_alerts({}, {}, None, {"cameraTempC": 83})
        self.assertEqual(warm[0]["level"], "warning")
        self.assertEqual(warm[0]["text"], "Камера гаряча: 83 °C · стежте, від 87 °C вона полегшує відео")
        self.assertEqual(evaluate_alerts({}, {}, None, {"cameraTempC": 79}), [])
        # The camera's agent eased the video for the heat (audit №9): the OSD says what it did, one alert only.
        eased = evaluate_alerts({}, {}, None, {"cameraTempC": 88, "cameraHeatLevel": 1})
        self.assertEqual(codes(eased), ["camera-hot"])
        self.assertEqual(eased[0]["level"], "warning")
        self.assertEqual(eased[0]["text"], "Камера гаряча: 88 °C · відео полегшено (бітрейт −25 %, ≤30 к/с)")
        hot = evaluate_alerts({}, {}, None, {"cameraTempC": 101, "cameraHeatLevel": 2})
        self.assertEqual(hot[0]["level"], "critical")
        self.assertIn("бітрейт −50 %", hot[0]["text"])
        self.assertTrue(hot[0]["text"].startswith("Камера перегріта: 101 °C"), hot[0]["text"])
        hidden = evaluate_alerts({"connected": True}, {"showCameraHot": 0}, None, station)
        self.assertEqual(hidden, [])

    def test_switches_are_thresholds_of_the_preset(self):
        self.assertEqual(DEFAULT_THRESHOLDS["showFailsafe"], 1)
        self.assertEqual(validate_threshold("showFailsafe", 0), 0)
        with self.assertRaises(ValueError):
            validate_threshold("showFailsafe", 2)

    def test_low_voltage_is_amber_on_the_ground_and_critical_in_flight(self):
        """Owner 2026-12-21: a low battery on the ground is only a warning."""
        for armed, level in ((False, "warning"), (True, "critical")):
            telemetry = {"connected": True, "batteryVoltage": 13.6, "cellCount": 4, "armed": armed}
            found = [a for a in evaluate_alerts(telemetry, {}) if a["code"] == "cell-voltage-low"]
            self.assertEqual([a["level"] for a in found], [level])

    def test_removed_switches_and_battery_percent_are_gone_and_old_values_still_load(self):
        """Owner 2026-12-10: no «Заряд батареї нижче, %», no switches for LQ, GPS, battery % and recording space."""
        for name in ("batteryRemainingMin", "showBatteryRemaining", "showDiskSpace", "showLinkQuality", "showGps"):
            self.assertNotIn(name, DEFAULT_THRESHOLDS)
            with self.assertRaises(ValueError):
                validate_threshold(name, 1)
        old = {"batteryRemainingMin": 30, "showGps": 0, "showLinkQuality": 0, "showDiskSpace": 0, "linkQualityMin": 60}
        loaded = validate_thresholds(old)
        self.assertEqual(loaded["linkQualityMin"], 60)
        self.assertFalse(set(old) - {"linkQualityMin"} & set(loaded))
        # An old «LQ hidden» switch no longer hides the warning: it shows whenever the controller reports LQ.
        telemetry = {"connected": True, "linkQuality": 20, "batteryRemaining": 1, "gpsFix": 1}
        self.assertEqual(codes(evaluate_alerts(telemetry, old, {"gpsSeen": True})), ["link-quality-low", "gps-lost"])


def test_low_space_is_said_once_at_the_flight_start_never_on_the_osd():
    """Owner 2026-12-10: «Мало місця для запису» once at «Почати політ» (only when the disk is really short)."""
    from pathlib import Path

    main = Path(__file__).with_name("Main.qml").read_text(encoding="utf-8")
    start = main.index("preflightCheck.start();")
    assert "w.sayLowSpaceOnce();" in main[start : start + 120]
    body = main[main.index("function sayLowSpaceOnce()") :][:400]
    assert "if (!dvrRuntime.lowSpace)" in body and "return;" in body
    assert "disk-low" not in Path(__file__).with_name("flight_alerts.py").read_text(encoding="utf-8")
