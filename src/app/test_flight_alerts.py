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

    def test_uncharged_battery_on_the_ground_is_told_only_before_the_first_arm(self):
        """Owner 2026-12-23. In flight the low voltage is still told: that is not an uncharged battery."""
        low = {"connected": True, "batteryVoltage": 13.6, "cellCount": 4}
        for armed, seen, told in ((False, False, True), (True, True, True), (False, True, False)):
            found = evaluate_alerts({**low, "armed": armed}, {}, {"armedSeen": seen})
            self.assertEqual("cell-voltage-low" in codes(found), told, (armed, seen))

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


class AnyControllerTests(unittest.TestCase):
    """Audit 2.1.48, U6 and U7: an alert either works from what this controller really gives, or says it cannot."""

    def test_pack_threshold_of_the_controller_works_without_a_cell_count(self):
        # ArduPilot's default: the pack voltage and BATT_LOW_VOLT only, no cells.
        telemetry = {"connected": True, "batteryVoltage": 21.0, "fcLowVolt": 21.6}
        alerts = evaluate_alerts(telemetry, {})
        self.assertEqual(codes(alerts), ["cell-voltage-low"])
        self.assertIn("21,0 В", alerts[0]["text"])
        self.assertIn("21,6 В", alerts[0]["text"])
        self.assertEqual(evaluate_alerts({**telemetry, "batteryVoltage": 22.4}, {}), [])
        # the pilot's own «0» still switches the battery alert off
        self.assertEqual(evaluate_alerts(telemetry, {"cellVoltageMin": 0}), [])

    def test_the_cell_count_seen_from_the_voltage_is_used_when_nobody_gives_one(self):
        telemetry = {"connected": True, "batteryVoltage": 20.4}  # CRSF, old MSP: only the pack voltage
        self.assertEqual(evaluate_alerts(telemetry, {}), [])
        alerts = evaluate_alerts(telemetry, {}, {"cellsGuess": 6})
        self.assertEqual(codes(alerts), ["cell-voltage-low"])
        self.assertIn("3.40 В на банку", alerts[0]["text"])
        self.assertIn("6S за напругою", alerts[0]["text"])
        # a count from the controller or typed by the pilot outranks the guess, and is not called a guess
        typed = evaluate_alerts(telemetry, {"cellCount": 5}, {"cellsGuess": 6})
        self.assertEqual(typed, [])

    def test_cells_from_voltage(self):
        from flight_alerts import CellGuess, cells_from_voltage

        # Full packs of every size, LiPo and LiHV: round(V / 3.9) made 7S/8S/12S into 8/9/13.
        for cells in (1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14):
            self.assertEqual(cells_from_voltage(cells * 4.2), cells, cells)
            self.assertEqual(cells_from_voltage(cells * 4.35), cells, cells)
        self.assertEqual(cells_from_voltage(0), 0)
        self.assertEqual(cells_from_voltage(None), 0)
        guess = CellGuess()
        self.assertEqual(guess.feed(25.0, now=0), 6)
        self.assertEqual(guess.feed(20.5, now=10), 6)  # a pack that sags or landed empty is not a smaller, full one
        self.assertEqual(guess.feed(16.6, now=20), 4)  # under 3 V a cell: a smaller battery was put in
        self.assertEqual(guess.feed(None, now=21), 4)
        self.assertEqual(guess.feed(0, now=30), 4)
        self.assertEqual(guess.feed(12.5, now=40), 3)  # no voltage for a while (the drone was off): seen afresh

    def test_far_from_home_from_the_position_when_the_controller_gives_no_distance(self):
        # Betaflight / INAV over MSP, CRSF: a position, never «homeDistance».
        telemetry = {"connected": True, "latitude": 50.0, "longitude": 30.0, "gpsFix": 3}
        self.assertEqual(
            evaluate_alerts(telemetry, {}, {"homeDistanceM": 2500.0}),
            [{"code": "far-from-home", "level": "warning", "text": "Далеко від дому: 2,5 км"}],
        )
        self.assertEqual(evaluate_alerts(telemetry, {}, {"homeDistanceM": 150.0}), [])
        # the controller's own distance counts first
        self.assertEqual(evaluate_alerts({**telemetry, "homeDistance": 100}, {}, {"homeDistanceM": 2500.0}), [])

    def test_home_watch_keeps_the_point_the_drone_was_armed_at(self):
        from flight_alerts import HomeWatch

        watch = HomeWatch()
        here = {"connected": True, "latitude": 50.0, "longitude": 30.0, "gpsFix": 3, "armed": False}
        self.assertIsNone(watch.feed(here))  # on the ground: no home yet
        self.assertEqual(watch.feed({**here, "armed": True}), 0.0)
        far = watch.feed({**here, "armed": True, "latitude": 50.01})
        self.assertAlmostEqual(far, 1112, delta=5)
        # no fix or a stale position: nothing is claimed, the home stays
        self.assertIsNone(watch.feed({**here, "armed": True, "latitude": 50.01, "gpsFix": 1}))
        self.assertIsNone(watch.feed({**here, "armed": True, "latitude": None}))
        self.assertAlmostEqual(watch.feed({**here, "armed": True, "latitude": 50.01}), 1112, delta=5)
        watch.feed(here)  # landed and disarmed: the next arming sets a new home
        self.assertEqual(watch.feed({**here, "armed": True, "latitude": 50.01}), 0.0)

    def test_what_this_drone_cannot_warn_about_is_said(self):
        from flight_alerts import unavailable

        # No controller data yet: nothing is known, nothing is said.
        self.assertEqual(unavailable({"connected": None}, {}), {})
        betaflight = {"connected": True, "provider": "MSP", "batteryVoltage": 16.0, "flightMode": None}
        notes = unavailable(betaflight, {})
        self.assertIn("режим польоту", notes["showFailsafe"])
        self.assertIn("позиці", notes["showFarFromHome"])
        self.assertNotIn("showCellVoltage", notes)
        ardupilot = {"connected": True, "flightMode": "LOITER", "homeDistance": 3.0, "batteryVoltage": 22.0}
        self.assertEqual(unavailable(ardupilot, {"modeSeen": True, "positionSeen": True}), {})
        # seen once in this flight = the drone has it (a GPS that lost its fix is not «no GPS»)
        self.assertEqual(unavailable(betaflight, {"modeSeen": True, "positionSeen": True}), {})
        self.assertIn("напруг", unavailable({"connected": True, "flightMode": "ACRO"}, {})["showCellVoltage"])
