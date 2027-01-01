"""«Скільки ще летіти»: the estimate from current, percent or voltage, the trip home, the warning colours."""

import unittest

import flight_time_left as ftl
from flight_time_left import TimeLeftEstimator, clock_text, lipo_percent


def flight(seconds, **values):
    """Feed one sample a second for `seconds`; values may be callables of t."""
    est = TimeLeftEstimator()
    for t in range(seconds + 1):
        tel = {"connected": True, "armed": True, "freshness": {}}
        for k, v in values.items():
            tel[k] = v(t) if callable(v) else v
        est.feed(tel, float(t))
    return est, float(seconds)


class FormulaTests(unittest.TestCase):
    def test_clock_text(self):
        self.assertEqual(clock_text(275), "4:35")
        self.assertEqual(clock_text(5), "0:05")
        self.assertEqual(clock_text(-30), "0:00")
        self.assertEqual(clock_text(10_000), "99:59")

    def test_lipo_curve(self):
        self.assertEqual(lipo_percent(4.2), 100.0)
        self.assertEqual(lipo_percent(3.0), 0.0)
        self.assertAlmostEqual(lipo_percent(3.84), 50.0)
        self.assertLess(lipo_percent(3.7), lipo_percent(3.9))

    def test_current_sensor(self):
        # 1300 mAh pack: 390 mAh used = 70 % left; 20 % floor → 650 mAh usable at 26 A → 90 s; no GPS: no trip home.
        est, now = flight(20, current=26.0, batteryRemaining=70, consumedMah=390)
        r = est.estimate(now, floor_percent=20, floor_cell_volts=0)
        self.assertTrue(r["available"])
        self.assertEqual(r["basis"], "current")
        self.assertAlmostEqual(r["seconds"], 650 / (26000 / 3600), delta=0.5)
        self.assertEqual(r["level"], "warn")  # under 2 minutes
        self.assertEqual(r["text"], "1:30")
        self.assertEqual(r["osdText"], "ЛЕТІТИ 1:30")
        self.assertEqual(r["hint"][:20], "Оцінка за струмом (2")
        self.assertIn("немає відстані додому", r["hint"])

    def test_current_is_averaged(self):
        # 10 A and 30 A alternating = 20 A on average.
        est, now = flight(20, current=lambda t: 10.0 if t % 2 else 30.0, batteryRemaining=50, consumedMah=1000)
        r = est.estimate(now, floor_percent=0, floor_cell_volts=0)
        # capacity 2000 mAh, 1000 left, 20 A → 180 s (±10 % for the window's odd count)
        self.assertAlmostEqual(r["seconds"], 180, delta=18)

    def test_trip_home_is_taken_off(self):
        # 300 s of battery; home 1200 m at 15 m/s → 80 s × 1.25 + 20 = 120 s → 180 s left.
        est, now = flight(20, current=24.0, batteryRemaining=50, consumedMah=1000, homeDistance=1200, groundSpeed=15.0)
        r = est.estimate(now, floor_percent=0, floor_cell_volts=0)
        flight_s = 1000 / (24000 / 3600)
        self.assertAlmostEqual(r["homeSeconds"], 1200 / 15 * ftl.HOME_MARGIN + ftl.LANDING_S, delta=0.5)
        self.assertAlmostEqual(r["seconds"], flight_s - r["homeSeconds"], delta=0.5)
        self.assertIn("запас на дорогу додому", r["hint"])

    def test_hovering_assumes_a_return_speed_and_crsf_speed_is_kmh(self):
        est, now = flight(20, current=24.0, batteryRemaining=50, consumedMah=1000, homeDistance=1000, groundSpeed=0.5)
        r = est.estimate(now, 0, 0)
        self.assertAlmostEqual(r["homeSeconds"], 1000 / ftl.RETURN_SPEED_DEFAULT * ftl.HOME_MARGIN + ftl.LANDING_S, 0.5)
        est, now = flight(
            20,
            current=24.0,
            batteryRemaining=50,
            consumedMah=1000,
            homeDistance=1000,
            groundSpeed=72.0,
            provider="CRSF",
        )
        r = est.estimate(now, 0, 0)
        self.assertAlmostEqual(r["homeSeconds"], 1000 / 20.0 * ftl.HOME_MARGIN + ftl.LANDING_S, 0.5)

    def test_red_when_it_is_time_to_go_home(self):
        est, now = flight(20, current=30.0, batteryRemaining=25, consumedMah=1500, homeDistance=800, groundSpeed=10)
        r = est.estimate(now, floor_percent=20, floor_cell_volts=0)
        self.assertEqual(r["level"], "bad")
        self.assertLessEqual(r["seconds"], 0)
        self.assertEqual(r["text"], "0:00")

    def test_percent_without_current_sensor(self):
        # 80 % falling 0.1 %/s, floor 20 % → 600 s.
        est, now = flight(40, batteryRemaining=lambda t: 80 - 0.1 * t)
        r = est.estimate(now, floor_percent=20, floor_cell_volts=0)
        self.assertEqual(r["basis"], "percent")
        self.assertAlmostEqual(r["seconds"], (76 - 20) / 0.1, delta=5)
        self.assertTrue(r["hint"].startswith("Немає датчика струму — оцінка за відсотком заряду"), r["hint"])
        self.assertFalse(r["rough"])
        self.assertEqual(r["level"], "")

    def test_voltage_only_is_rough(self):
        # 4S from 3.95 V a cell down 3 mV/s.
        est, now = flight(40, batteryVoltage=lambda t: 4 * (3.95 - 0.003 * t), cellCount=4)
        r = est.estimate(now, floor_percent=0, floor_cell_volts=3.5)
        self.assertTrue(r["available"])
        self.assertEqual(r["basis"], "voltage")
        self.assertTrue(r["rough"])
        self.assertTrue(r["osdText"].endswith("?"))
        self.assertTrue(
            r["hint"].startswith("Немає датчика струму і відсотка заряду — оцінка за напругою, грубо"), r["hint"]
        )
        self.assertGreater(r["seconds"], 0)

    def test_cell_count_guessed_from_the_voltage(self):
        est, now = flight(40, batteryVoltage=lambda t: 6 * (3.95 - 0.003 * t))
        self.assertTrue(est.estimate(now, 0, 3.5)["available"])

    def test_a_sagging_pack_is_never_taken_for_a_smaller_full_one(self):
        # Audit 2.1.37: the count was guessed on every sample (volts / 3.9, rounded): a 6S pack under 21.45 V became
        # «5S at 4.28 V» = 100 %, and the time left jumped up exactly when the battery was low.
        est, now = flight(60, batteryVoltage=lambda t: 6 * (3.80 - 0.005 * t))  # 22.8 V down to 21.0 V (3.50 V a cell)
        charge = [s[3] for s in est._samples]
        self.assertEqual(est._cells_guess, 6)
        self.assertLess(charge[-1], 10, "3.50 V a cell is nearly empty")
        self.assertEqual(charge, sorted(charge, reverse=True), "the charge only falls with the voltage")

    def test_the_guessed_cell_count_starts_over_for_another_battery(self):
        est, now = flight(10, batteryVoltage=6 * 3.9)
        self.assertEqual(est._cells_guess, 6)
        tel = {"connected": True, "armed": True, "freshness": {}, "batteryVoltage": 4 * 4.1}
        est.feed(tel, now + 1)  # a 4S pack without a pause: 2.73 V a «6S» cell is no flying battery
        self.assertEqual(est._cells_guess, 4)
        est, now = flight(10, batteryVoltage=6 * 3.9)
        est.feed({**tel, "batteryVoltage": 5 * 4.1}, now + 30)  # the drone was off for a while: guessed afresh
        self.assertEqual(est._cells_guess, 5)
        est, now = flight(10, batteryVoltage=6 * 3.9)
        est.feed({**tel, "armed": False, "batteryVoltage": 5 * 4.1}, now + 1)  # disarmed on the ground
        self.assertEqual(est._cells_guess, 5)

    def test_not_flying_or_too_early_or_no_data(self):
        est, now = flight(20, current=0.3, batteryRemaining=90, consumedMah=50)
        self.assertIn("не летить", est.estimate(now, 20, 3.5)["hint"])
        est, now = flight(5, batteryRemaining=lambda t: 80 - 0.1 * t)
        r = est.estimate(now, 20, 0)
        self.assertFalse(r["available"])
        self.assertTrue(r["hint"].startswith("Рахую"))
        est, now = flight(20, armed=False, current=20.0, batteryRemaining=60, consumedMah=500)
        self.assertIn("мотори вимкнено", est.estimate(now, 20, 0)["hint"])
        est = TimeLeftEstimator()
        self.assertFalse(est.estimate(0.0)["available"])

    def test_stale_values_are_not_used(self):
        est, now = flight(20, current=20.0, batteryRemaining=50, consumedMah=1000, freshness={"current": False})
        self.assertNotEqual(est.estimate(now, 0, 0)["basis"], "current")

    def fly(self, seconds, percent, current, ground=0, before=0.0):
        """``ground`` s disarmed, then ``seconds`` armed; the controller's mAh is the sum of its own current."""
        est, mah = TimeLeftEstimator(), before
        for t in range(ground + seconds + 1):
            armed = t >= ground
            flown = max(0, t - ground)
            mah += current(armed) / 3.6
            tel = {"connected": True, "armed": armed, "freshness": {}, "current": current(armed)}
            est.feed(tel | {"batteryRemaining": round(percent(flown)), "consumedMah": int(mah)}, float(t))
        return est.estimate(float(ground + seconds), 0, 0)

    def test_a_false_current_while_standing_does_not_lengthen_the_flight(self):
        """O44: the sensor says 12 A whatever the drone does (bench 2026-12-30); the percent comes from the voltage."""
        for ground in (0, 600, 3600):
            r = self.fly(120, lambda s: 95 - 0.2 * s, lambda armed: 12.0, ground)
            self.assertAlmostEqual(r["seconds"], (95 - 24) / 0.2, delta=25, msg=ground)

    def test_a_battery_that_was_not_full_is_not_a_small_one(self):
        r = self.fly(120, lambda s: 60 - 0.2 * s, lambda armed: 20.0 if armed else 1.0, 60)
        self.assertEqual(r["basis"], "current")
        self.assertAlmostEqual(r["seconds"], (60 - 24) / 0.2, delta=15)

    def test_a_true_sensor_gives_the_same_as_before(self):
        # 5000 mAh, 20 A: 0.111 %/s; 300 s flown = 1667 mAh, 3333 left.
        r = self.fly(300, lambda s: 100 - 20 / 3.6 * s / 50, lambda armed: 20.0 if armed else 1.0, 60)
        self.assertEqual(r["basis"], "current")
        self.assertAlmostEqual(r["seconds"], 3333 / (20 / 3.6), delta=30)

    def flights(self, *parts, period=1):
        """Parts (seconds, armed, A, % per s[, changes of the sent telemetry by the second of the part])."""
        est, t, percent, mah, out = TimeLeftEstimator(), 0, 100.0, 0.0, []
        for seconds, armed, amps, rate, *rest in parts:
            for s in range(seconds):
                mah += amps / 3.6
                percent -= rate
                tel = {"connected": True, "armed": armed, "freshness": {}, "current": amps}
                tel |= {"batteryRemaining": round(percent), "consumedMah": int(mah)}
                est.feed(tel | (rest[0](s, tel) if rest else {}), float(t))
                out.append((armed, s, percent, est.estimate(float(t), 0, 0)))
                t += 1
        return out

    def test_standing_before_the_start_does_not_lengthen_the_estimate(self):
        """Samples from before the ARM made the percent seem to fall slowly: 20-30 s of far too much after every ARM."""
        for stood in (30, 120):
            for armed, s, percent, r in self.flights((stood, False, 1.0, 0.0), (60, True, 20.0, 0.2)):
                if armed and r["available"]:
                    self.assertLess(r["seconds"], percent / 0.2 * 1.35, (stood, s))

    def test_a_nearly_empty_battery_is_amber_in_time(self):
        out = self.flights((200, True, 20.0, 0.4), (60, False, 1.0, 0.0), (20, True, 20.0, 0.4))
        for _, s, percent, r in out[-20:]:
            self.assertTrue(r["available"], s)
            self.assertAlmostEqual(r["seconds"], percent / 0.4, delta=8, msg=s)
            self.assertIn(r["level"], ("warn", "bad"))

    def test_the_first_flight_on_a_nearly_empty_battery(self):
        out = self.flights((1, False, 1.0, 75.0), (60, False, 1.0, 0.0), (25, True, 20.0, 0.3))
        self.assertTrue(all(r["level"] in ("warn", "bad") for _, _, _, r in out if r["available"]))
        self.assertTrue(out[-1][3]["available"])

    def test_the_capacity_is_forgotten_with_the_battery(self):
        # Another, half as big battery: the drone was off in between, or the count started anew.
        est, now = TimeLeftEstimator(), 0.0
        tel = {"connected": True, "freshness": {}, "current": 20.0}

        def part(n, armed, percent, mah):
            nonlocal now
            for s in range(n):
                now += 1
                est.feed(tel | {"armed": armed, "batteryRemaining": percent(s), "consumedMah": mah(s)}, now)

        part(200, True, lambda s: 100 - 0.2 * s, lambda s: 5.55 * s)
        part(5, False, lambda s: 60, lambda s: 1110)
        part(1, True, lambda s: 60, lambda s: 1110)
        self.assertEqual(est.estimate(now, 0, 0)["basis"], "current", "the same battery: known at once")
        part(5, False, lambda s: 60, lambda s: 1110)
        now += 30
        part(5, False, lambda s: 100, lambda s: 0)
        part(5, True, lambda s: 100 - 0.4 * s, lambda s: 5.55 * s)
        self.assertFalse(est.estimate(now, 0, 0)["available"], "another battery: measured anew")

    def test_one_wrong_mah_sample_changes_nothing(self):
        """A lost byte, another battery's message: one sample low (or high) is not a count that started anew."""
        clean = self.flights((30, False, 1.0, 0.0), (150, True, 20.0, 0.2))
        for at in (29, 60, 100):
            for wrong in (0, 5, 60000):
                for held in (1, 3):  # the message comes more seldom than the estimate looks at it

                    def odd(s, tel, at=at, wrong=wrong, held=held):
                        return {"consumedMah": wrong} if at <= s < at + held else {}

                    parts = [(30, False, 1.0, 0.0), (150, True, 20.0, 0.2)]
                    parts[0 if at == 29 else 1] += (odd,)
                    for a, b in list(zip(clean, self.flights(*parts)))[-45:]:
                        self.assertEqual(a[3]["basis"], b[3]["basis"])
                        self.assertAlmostEqual(a[3]["seconds"], b[3]["seconds"], delta=10, msg=(at, wrong, held))

    def test_no_mah_from_the_controller_or_its_count_started_anew(self):
        est, now = flight(60, current=12.0, batteryRemaining=lambda t: 80 - 0.1 * t)
        r = est.estimate(now, 20, 0)
        self.assertEqual(r["basis"], "percent")
        self.assertAlmostEqual(r["seconds"], (74 - 20) / 0.1, delta=5)
        est, now = flight(
            60,
            current=12.0,
            batteryRemaining=lambda t: 80 - 0.1 * t,
            consumedMah=lambda t: (t if t < 50 else t - 50) * 3,
        )
        self.assertEqual(est.estimate(now, 20, 0)["basis"], "percent", "another count: not compared with the old one")


if __name__ == "__main__":
    unittest.main()


class BigPackTests(unittest.TestCase):
    def test_a_full_big_pack_is_not_guessed_one_cell_larger(self):
        # Audit 2.1.48, U6: volts / 3.9 rounded made a full 7S / 8S / 12S pack into 8 / 9 / 13 cells.
        for cells in (7, 8, 12):
            est = TimeLeftEstimator()
            est.feed({"connected": True, "armed": True, "freshness": {}, "batteryVoltage": cells * 4.2}, 0.0)
            self.assertEqual(est._cells_guess, cells)
