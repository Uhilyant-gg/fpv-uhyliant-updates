"""«Скільки ще летіти»: the estimate from current, percent or voltage, the trip home, the warning colours."""

import itertools
import random
import unittest
from collections import deque
from types import SimpleNamespace

import flight_time_left as ftl
from flight_time_left import TimeLeftEstimator, clock_text, lipo_percent


def flight(seconds, **values):
    """Feed one sample a second for `seconds`; values may be callables of t. An ArduPilot, unless told otherwise."""
    est = TimeLeftEstimator()
    for t in range(seconds + 1):
        tel = {"connected": True, "armed": True, "freshness": {}, "percentCounted": True}
        for k, v in values.items():
            tel[k] = v(t) if callable(v) else v
        est.feed(tel, float(t))
    return est, float(seconds)


def drained(seconds, mah, amps, end, **values):
    """``flight`` with a true sensor: a battery of ``mah``, its whole percent falls by ``amps`` down to ``end``."""
    rate = 100 * amps / 3.6 / mah
    return flight(
        seconds, **{"current": amps, "batteryRemaining": lambda t: round(end + rate * (seconds - t))} | values
    )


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
        # 1300 mAh pack with 70 % left; 20 % floor → 650 mAh usable at 26 A → 90 s; no GPS: no trip home.
        est, now = drained(20, 1300, 26.0, 70)
        r = est.estimate(now, floor_percent=20, floor_cell_volts=0)
        self.assertTrue(r["available"])
        self.assertEqual(r["basis"], "current")
        self.assertAlmostEqual(r["seconds"], 650 / (26000 / 3600), delta=2)
        self.assertEqual(r["level"], "warn")  # under 2 minutes
        self.assertEqual(r["text"], clock_text(r["seconds"]))
        self.assertEqual(r["osdText"], "ЛЕТІТИ " + r["text"])
        self.assertEqual(r["hint"][:20], "Оцінка за струмом (2")
        self.assertIn("немає відстані додому", r["hint"])

    def test_current_is_averaged(self):
        # 10 A and 30 A alternating = 20 A on average.
        est, now = drained(40, 2000, 20.0, 50, current=lambda t: 10.0 if t % 2 else 30.0)
        r = est.estimate(now, floor_percent=0, floor_cell_volts=0)
        # capacity 2000 mAh, 1000 left, 20 A → 180 s (±10 % for the window's odd count)
        self.assertAlmostEqual(r["seconds"], 180, delta=18)

    def test_trip_home_is_taken_off(self):
        # 300 s of battery; home 1200 m at 15 m/s → 80 s × 1.25 + 20 = 120 s → 180 s left.
        est, now = drained(20, 2000, 24.0, 50, homeDistance=1200, groundSpeed=15.0)
        r = est.estimate(now, floor_percent=0, floor_cell_volts=0)
        flight_s = 1000 / (24000 / 3600)
        self.assertAlmostEqual(r["homeSeconds"], 1200 / 15 * ftl.HOME_MARGIN + ftl.LANDING_S, delta=0.5)
        self.assertAlmostEqual(r["seconds"], flight_s - r["homeSeconds"], delta=8)
        self.assertIn("запас на дорогу додому", r["hint"])

    def test_hovering_assumes_a_return_speed_and_crsf_speed_is_kmh(self):
        est, now = drained(20, 2000, 24.0, 50, homeDistance=1000, groundSpeed=0.5)
        r = est.estimate(now, 0, 0)
        self.assertAlmostEqual(r["homeSeconds"], 1000 / ftl.RETURN_SPEED_DEFAULT * ftl.HOME_MARGIN + ftl.LANDING_S, 0.5)
        est, now = drained(20, 2000, 24.0, 50, homeDistance=1000, groundSpeed=72.0, provider="CRSF")
        r = est.estimate(now, 0, 0)
        self.assertAlmostEqual(r["homeSeconds"], 1000 / 20.0 * ftl.HOME_MARGIN + ftl.LANDING_S, 0.5)

    def test_red_when_it_is_time_to_go_home(self):
        est, now = drained(20, 2000, 30.0, 25, homeDistance=800, groundSpeed=10)
        r = est.estimate(now, floor_percent=20, floor_cell_volts=0)
        self.assertEqual(r["level"], "bad")
        self.assertLessEqual(r["seconds"], 0)
        self.assertEqual(r["text"], "0:00")

    def test_percent_without_current_sensor(self):
        """Nothing to count mAh with: such a percent is made from the voltage, and only the voltage's own fall counts."""
        percent = {"batteryRemaining": lambda t: 80 - 0.1 * t, "percentCounted": None}
        est, now = flight(150, **percent)
        self.assertFalse(est.estimate(now, floor_percent=20, floor_cell_volts=0)["available"])
        est, now = flight(150, **percent, batteryVoltage=lambda t: 4 * (3.95 - 0.001 * t), cellCount=4)
        r = est.estimate(now, floor_percent=0, floor_cell_volts=3.5)
        self.assertEqual((r["basis"], r["rough"], r["level"]), ("voltage", True, ""))
        self.assertTrue(r["hint"].startswith("Відсоток польотника може рахуватись із напруги — оцінка"), r["hint"])

    def test_voltage_only_is_rough(self):
        # 4S from 3.95 V a cell down 1 mV/s.
        est, now = flight(150, batteryVoltage=lambda t: 4 * (3.95 - 0.001 * t), cellCount=4)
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
        est, now = flight(150, batteryVoltage=lambda t: 6 * (3.95 - 0.001 * t))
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
        est, now = flight(5, current=20.0, batteryRemaining=lambda t: 80 - 0.1 * t)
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
            tel = {
                "connected": True,
                "armed": armed,
                "freshness": {},
                "current": current(armed),
                "percentCounted": True,
            }
            est.feed(tel | {"batteryRemaining": round(percent(flown)), "consumedMah": int(mah)}, float(t))
        return est.estimate(float(ground + seconds), 0, 0)

    def test_a_false_current_while_standing_does_not_lengthen_the_flight(self):
        """O44: the sensor says 12 A whatever the drone does (bench 2026-12-30)."""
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
                tel = {"connected": True, "armed": armed, "freshness": {}, "current": amps, "percentCounted": True}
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
        self.assertFalse(out[-19][3]["available"], "nothing of the last flight is used in this one")
        for _, s, percent, r in out[-10:]:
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
        tel = {"connected": True, "freshness": {}, "current": 20.0, "percentCounted": True}

        def part(n, armed, percent, mah):
            nonlocal now
            for s in range(n):
                now += 1
                est.feed(tel | {"armed": armed, "batteryRemaining": percent(s), "consumedMah": mah(s)}, now)

        part(200, True, lambda s: 100 - 0.2 * s, lambda s: 5.55 * s)
        self.assertEqual(est.estimate(now, 0, 0)["basis"], "current")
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
        self.assertEqual(r["basis"], "current")
        self.assertAlmostEqual(r["seconds"], (74 - 20) / 0.1, delta=5)
        est, now = flight(
            60,
            current=12.0,
            batteryRemaining=lambda t: 80 - 0.1 * t,
            consumedMah=lambda t: (t if t < 50 else t - 50) * 3,
        )
        self.assertAlmostEqual(est.estimate(now, 20, 0)["seconds"], (74 - 20) / 0.1, delta=5, msg="another count")


def sweep_flight(mah, amps, start, sag, arm_known, join, wrong, standing, punches, seconds=450):
    """One flight, a sample a second: (t, the true seconds left at the draw of the last 10 s, the estimate).

    The controller's percent is whole: the charge left, less ``sag`` % for every ampere (made from the voltage). Without a
    sag it is counted from its mAh; an ArduPilot where the arm state is known, over CRSF nobody says which.
    ``join``: the second the station is opened at (-30: 30 s before the take-off, standing with ``standing`` A).
    ``wrong``: (the second, how much is added to that one sample of the mAh). ``punches``: 3 s of 2.5x every 40 s."""
    est, charge, used = TimeLeftEstimator(), mah * start / 100, mah * (1 - start / 100)
    seen = deque(maxlen=11)
    for t in range(min(join, 0), seconds):
        draw = amps * (2.5 if punches and t % 40 < 3 else 1) if t >= 0 else standing
        used += draw / 3.6
        if t >= 0 or not sag:
            charge -= draw / 3.6
        if t == 0 and arm_known:
            seen.clear()  # over CRSF nobody tells the take-off: the mean of the last 10 s reaches back over it
        percent = 100 * charge / mah
        if percent <= sag * draw:
            return
        if t < join:
            continue
        seen.append(draw)
        tel = {"connected": True, "armed": t >= 0 if arm_known else None, "freshness": {}, "current": draw}
        tel["batteryRemaining"] = round(percent - sag * draw)
        tel["consumedMah"] = int(used) + (wrong[1] if t == wrong[0] else 0)
        tel["percentCounted"] = True if arm_known and not sag else None
        est.feed(tel, float(t))
        if t >= 0:
            mean = sum(seen) / len(seen)
            yield t, max(0.0, percent - sag * mean) / 100 * mah * 3.6 / mean, est.estimate(float(t), 0, 0)


class SweepTests(unittest.TestCase):
    """Second review of PR 1085: never much too long, never amber or red too late, whatever the battery and the draw."""

    def check(self, *flight):
        shown = 0
        for t, true, r in sweep_flight(*flight):
            if r["available"]:
                shown += 1
                where = (flight, t, round(true), r["seconds"])
                if true > 10:
                    self.assertLessEqual(r["seconds"], 1.5 * true, where)
                if true > 150:
                    self.assertNotEqual(r["level"], "bad", where)
                if true < 120:
                    self.assertIn(r["level"], ("warn", "bad"), where)
                if true < 45:
                    self.assertEqual(r["level"], "bad", where)
        return shown

    def test_batteries_currents_and_percents(self):
        grid = itertools.product(
            (1000, 1500, 5000, 10000, 16000, 20000),  # mAh
            (5, 10, 20, 35, 60),  # A
            (100, 80.4, 50.2, 30.5, 15.4, 8, 5.3, 3.4),  # % at the take-off
            (0.0, 0.1, 0.3),  # sag, % per A; 0: the percent is counted from the mAh
            (True, False),  # the arm state is known (CRSF: never)
            (-30, 20, 41),  # opened on the ground, in flight, in a punch
            ((9999, 0), (60, 190), (25, -50)),  # one wrong mAh sample
            (0.5, 12.0),  # A while standing: true, and a false sensor
            (False, True),  # punches
        )
        flights = list(itertools.islice(grid, 0, None, 101))
        shown = [self.check(*flight) for flight in flights]
        self.assertGreater(len(shown), 500)
        counted = [n for n, flight in zip(shown, flights) if not flight[3] and flight[4]]
        self.assertGreater(sum(map(bool, counted)), len(counted) / 2, "a rule that never shows anything proves nothing")

    def test_the_cases_of_the_review(self):
        never = (9999, 0)
        for flight in (
            (16000, 10, 100, 0, True, -30, never, 0.5, False),  # 28126 s shown, 5645 true
            (16000, 10, 3.4, 0, True, -30, never, 0.5, False),  # 574 s shown, 115 true, no amber
            (1500, 15, 80, 0.5, True, 41, never, 0.5, True),  # opened in a punch, the percent from the voltage
            (1500, 20, 100, 0, True, -30, (60, 150), 0.5, False),
            (1500, 20, 100, 0, True, -30, (36, 190), 0.5, False),
        ):
            self.check(*flight)

    def test_standing_long_with_the_arm_state_never_known(self):
        """CRSF telemetry only, a false 12 A and a percent that does not come from it: 6276 s shown, 455 true."""
        est = TimeLeftEstimator()
        for t in range(750):
            percent = 95 - 0.2 * max(0, t - 600)
            tel = {"connected": True, "armed": None, "freshness": {}, "current": 12.0, "consumedMah": int(t * 12 / 3.6)}
            est.feed(tel | {"batteryRemaining": round(percent)}, float(t))
            r = est.estimate(float(t), 0, 0)
            if r["available"]:
                self.assertLess(r["seconds"], 1.5 * percent / 0.2, t)
        self.assertFalse(r["available"], "its mAh and its percent never give one capacity")

    def test_crsf_with_a_battery_that_fell_slowly_while_standing(self):
        """A false 12 A and a real slow fall on the ground: nearly the same mAh in every step until the take-off."""
        for stand, rate in ((0.005, 0.2), (0.02, 0.2), (0.02, 0.4), (0.07, 0.2)):
            est, percent = TimeLeftEstimator(), 95.0
            for t in range(720):
                percent -= stand if t < 600 else rate
                tel = {"connected": True, "armed": None, "freshness": {}, "current": 12.0}
                est.feed(tel | {"batteryRemaining": round(percent), "consumedMah": int(t * 12 / 3.6)}, float(t))
                r = est.estimate(float(t), 0, 0)
                if t > 608 and r["available"]:  # until the percent's first step in the air nothing tells the take-off
                    self.assertLessEqual(r["seconds"], 1.5 * percent / rate, (stand, rate, t))

    def test_the_second_take_off_on_the_battery_is_not_falsely_red(self):
        est, t, charge, seen = TimeLeftEstimator(), 0, 100.0, []
        for seconds, armed, amps in ((20, False, 0.5), (100, True, 20.0), (20, False, 0.5), (60, True, 20.0)):
            for _ in range(seconds):
                charge -= amps / 3.6 / 15
                tel = {"connected": True, "armed": armed, "freshness": {}, "current": amps}
                est.feed(tel | {"batteryRemaining": round(charge), "percentCounted": True}, float(t))
                seen.append((armed, charge / (20 / 3.6 / 15), est.estimate(float(t), 0, 0)))
                t += 1
        for armed, true, r in seen[-38:]:
            self.assertTrue(armed and r["available"])
            self.assertAlmostEqual(r["seconds"], true, delta=0.15 * true)
            self.assertNotEqual(r["level"], "bad")

    def voltage_flight(self, minutes, sag, noise, punches, change, start, quant, step=10):
        """A Betaflight over MSP: (the second, the true seconds until the voltage alarm, the estimate) every ``step`` s.

        ``sag``: V a cell at the usual draw, which takes ``minutes`` for a full battery; ``change``: every other 90 s
        the draw is so many times bigger; ``noise``: V a cell; ``quant``: the controller's step, V of the pack."""
        rng, est, charge, out = random.Random(1), TimeLeftEstimator(), start, []
        for t in itertools.count():
            draw = (2.5 if punches and t % 40 < 3 else 1) * (change if t // 90 % 2 else 1)
            charge -= draw * 100 / 60 / minutes
            if charge <= 0 or cell_volts(charge) - sag < 3.5:
                return [(s, t - s, r) for s, r in out]
            volts = 6 * (cell_volts(charge) - sag * draw + rng.gauss(0, noise))
            tel = {"connected": True, "armed": True, "freshness": {}, "provider": "MSP", "current": 0.0}
            est.feed(tel | {"batteryVoltage": round(volts / quant) * quant}, float(t))
            if t % step == 0:
                out.append((t, est.estimate(float(t), 0, 3.5)))

    def test_only_the_voltage(self):
        """Noise, sag, punches and a changing draw (finding 3 of the third review: red with 250 s left)."""
        grid = itertools.product(
            (5, 12, 30), (0, 0.03, 0.08), (0.003, 0.01), (False, True), (1, 1.4), (100, 70), (0.01, 0.1)
        )
        for flight_of in itertools.islice(grid, 0, None, 5):
            out = self.voltage_flight(*flight_of)
            for t, true, r in out:
                self.assertEqual(r["level"], "", (flight_of, t))
                if t < ftl.VOLTAGE_MIN_S:
                    self.assertTrue(r["hint"].startswith("Рахую"), (flight_of, t))
                elif r["available"] and true > 60:
                    most = 1.5 if flight_of[-1] < 0.1 else 1.75  # 0.1 V steps: an old Betaflight
                    self.assertLessEqual(r["seconds"], most * true, (flight_of, t, true))
            # «—» near the end is this rule's own answer (under 2:00 by its own, low, count), not a missing figure
            shown = [r["available"] or r["hint"].startswith("Час уже") for t, _, r in out if t > 300]
            if len(shown) > 10:
                self.assertGreater(sum(shown), 0.8 * len(shown), flight_of)

    def joined(self, est, stood, percent, rate, seconds, amps=12.0, armed=True, **more):
        """A sensor that says ``amps`` whatever the drone does, ``stood`` s on the ground before; the station looks now."""
        seen = []
        for s in range(seconds):
            tel = {"connected": True, "armed": armed, "freshness": {}, "current": amps} | more
            tel |= {"consumedMah": int((stood + s) * amps / 3.6), "batteryRemaining": round(percent - rate * s)}
            tel.setdefault("percentCounted", True)
            est.feed(tel, 10_000.0 + s)
            seen.append(((percent - rate * s) / rate, est.estimate(10_000.0 + s, 0, 0)))
        return seen

    def check_seen(self, seen):
        self.assertTrue(seen[-1][1]["available"])
        for true, r in seen:
            if r["available"]:
                self.assertLessEqual(r["seconds"], 1.5 * true)
                if true > 150:
                    self.assertNotEqual(r["level"], "bad")

    def test_opened_in_flight_after_standing_long(self):
        """Finding 5: the mAh of the standing made a false 12 A look like a big battery."""
        for stood in (0, 300, 600, 1800):
            for rate in (0.05, 0.1, 0.2, 0.3):
                self.check_seen(self.joined(TimeLeftEstimator(), stood, 85, rate, 120))
                for _, r in self.joined(TimeLeftEstimator(), stood, 85, rate, 120, armed=None, percentCounted=None):
                    self.assertFalse(r["available"], "a percent that does not come from these mAh")

    def test_telemetry_silent_while_the_motors_were_started(self):
        for before in (False, True, None):  # True: landed, another battery and armed again, all of it unseen
            est = TimeLeftEstimator()
            for s in range(600):
                tel = {"connected": True, "armed": before, "freshness": {}, "current": 12.0}
                est.feed(tel | {"batteryRemaining": round(90 - s / 15), "percentCounted": True}, 9384.0 + s)
            seen = self.joined(est, 600, 50, 0.25, 60, armed=None if before is None else True)
            self.assertFalse(seen[0][1]["available"], before)
            self.check_seen(seen)

    def test_another_drone_in_flight(self):
        """Finding 2: 1747 s shown, 132 true: the big battery's rate with the small one's percent."""

        def one(est, t0, seconds, mah, percent, **whose):
            out, source = [], whose.pop("source", None)
            for s in range(seconds):
                left = percent - 100 * 20 / 3.6 / mah * s
                tel = {
                    "connected": True,
                    "armed": True,
                    "freshness": {},
                    "current": 20.0,
                    "percentCounted": True,
                } | whose
                est.feed(tel | {"batteryRemaining": round(left)}, float(t0 + s), source=source)
                out.append((left / (100 * 20 / 3.6 / mah), est.estimate(float(t0 + s), 0, 0)))
            return out

        a, b = {"source": "a", "provider": "MAVLink"}, {"source": "b", "provider": "MAVLink"}
        for other in (b, a | {"provider": "CRSF"}):
            est = TimeLeftEstimator()
            self.assertTrue(one(est, 0, 200, 20000, 55, **a)[-1][1]["available"])
            seen = one(est, 200, 40, 1500, 50, **other)
            self.assertFalse(seen[0][1]["available"])
            self.check_seen(seen)
        est = TimeLeftEstimator()  # the same source, but the percent rose: another battery all the same
        one(est, 0, 200, 20000, 55, **a)
        seen = one(est, 200, 40, 1500, 90, **a)
        self.assertFalse(seen[0][1]["available"])
        self.check_seen(seen)

    def test_another_battery_with_the_arm_state_never_known(self):
        est = TimeLeftEstimator()
        for s in range(200):
            tel = {"connected": True, "armed": None, "freshness": {}, "current": 20.0}
            est.feed(tel | {"batteryRemaining": round(100 - s / 9), "percentCounted": True}, 9700.0 + s)
        seen = self.joined(est, 0, 77, 20 / 3.6 / 13, 60, amps=20.0, armed=None)
        self.assertFalse(seen[0][1]["available"])
        self.check_seen(seen)

    def test_the_runtime_tells_whose_telemetry_it_is(self):
        camera, now = ["a"], [0.0]
        telemetry = SimpleNamespace(telemetry={})
        runtime = ftl.FlightTimeLeftRuntime(telemetry, clock=lambda: now[0], source=lambda: camera[0])
        runtime._timer.stop()
        for s in range(100):
            now[0] = float(s)
            telemetry.telemetry = {"connected": True, "armed": True, "current": 20.0, "batteryRemaining": 90 - s // 5}
            telemetry.telemetry["percentCounted"] = True
            runtime.tick()
        self.assertTrue(runtime.state["available"])
        camera[0], now[0] = "b", 100.0
        runtime.tick()
        self.assertFalse(runtime.state["available"])


# Whose percent it is: (percentCounted, is the arm state told, made from the voltage: (empty V, full V, smoothing s, how
# much of the sag the controller adds back) or None: counted, the provider).
KINDS = {
    "ArduPilot": (True, True, None, "MAVLink"),
    "counted, MAVLink": (None, True, None, "MAVLink"),
    "counted, CRSF": (None, None, None, "CRSF"),
    "from the voltage, CRSF": (None, None, (3.3, 4.3, 3, 0), "CRSF"),
    "from the voltage, MAVLink": (None, True, (3.3, 4.2, 3, 0), "MAVLink"),
    "PX4": (False, True, (3.6, 4.05, 8, 0.8), "MAVLink"),
}
DRAWS = {
    "even": lambda t, rng: 1.0,
    "gentle": lambda t, rng: 1 + 0.25 * (t // 20 % 3 - 1) + rng.gauss(0, 0.05),
    "punches": lambda t, rng: 2.5 if t % 40 < 3 else 1.0,
    "uneven": lambda t, rng: max(0.3, rng.gauss(1, 0.3)),
}


def battery_flight(kind, minutes, draw, start=100, sag=0.05, join=-3, dip=(), gap=(), amps=20.0, seed=1):
    """One flight: [(the second, the true seconds left at the draw of the last 10 s, the estimate)].

    ``minutes`` a full battery lasts at ``amps``; ``sag``: V a cell at ``amps``; the station is opened at ``join``;
    ``dip``: seconds with the motor off (0.5 A); ``gap``: seconds without telemetry. The end: the charge or 3.5 V a cell
    (what the time is counted to), whichever a percent of this kind is about."""
    counted, armed, made, provider = KINDS[kind]
    rng, est, charge, smooth, out = random.Random(seed), TimeLeftEstimator(), float(start), None, []
    per_percent = amps * minutes / 6  # mAh
    draws = deque(maxlen=11)
    for t in itertools.count(-3):
        now = 0.08 if t < 0 else 0.025 if t in dip else 1.8 if t < 2 else DRAWS[draw](t, rng)
        charge -= now * 100 / 60 / minutes
        if charge <= 0 or (made and cell_volts(charge) - sag < 3.5):
            break
        volts = cell_volts(charge) - sag * now + rng.gauss(0, 0.003)
        percent = charge
        if made:
            empty, full, seconds, back = made
            smooth = volts if smooth is None else smooth + (volts + back * sag * now - smooth) / seconds
            percent = max(0, min(100, (smooth - empty) / (full - empty) * 100))
        if t >= 0 and now > 0.05:
            draws.append(now)
        if t < join or t in gap:
            continue
        tel = {"connected": True, "armed": armed, "freshness": {}, "provider": provider, "percentCounted": counted}
        tel |= {"current": round(amps * now, 1), "batteryRemaining": int(percent)}
        tel |= {
            "consumedMah": int(per_percent * (100 - charge)),
            "batteryVoltage": round(volts * 6, 1 if provider == "CRSF" else 2),
        }
        est.feed(tel, float(t))
        mean = sum(draws) / len(draws) if draws else 1.0
        out.append((t, charge * 0.6 * minutes / mean, est.estimate(float(t), 0, 3.5 if made else 0)))
    if made:
        return [(t, out[-1][0] - t, r) for t, _, r in out]
    return out


class PercentKindsTests(unittest.TestCase):
    """First review of PR 1091: a percent made from the voltage gave up to 9.6 times too long."""

    STEP = 19  # of 384 flights of a kind; 1 = all of them

    def measure(self, kind):
        """(the longest shown/true, how many flights showed a figure) over batteries, draws and sags."""
        most, shown, flights = 0.0, 0, 0
        grid = itertools.product((4, 12, 30, 60), DRAWS, (100, 70, 40, 25), (0.02, 0.06, 0.12), (-3, 15))
        for which in itertools.islice(grid, 0, None, self.STEP):
            minutes, draw, start, sag, join = which
            out = [x for x in battery_flight(kind, minutes, draw, start, sag, join) if x[2]["available"]]
            flights, shown = flights + 1, shown + bool(out)
            for t, true, r in out:
                where = (kind, which, t, round(true), r["text"])
                if r["rough"]:
                    self.assertEqual(r["level"], "", where)
                    self.assertGreaterEqual(r["seconds"], ftl.VOLTAGE_SHOW_S, where)
                elif true < 120:
                    self.assertIn(r["level"], ("warn", "bad"), where)
                if true < 45:
                    self.assertEqual(r["level"], "bad", where)
                if true > 150:
                    self.assertNotEqual(r["level"], "bad", where)
                if true > 20:
                    most = max(most, r["seconds"] / true)
        self.assertLessEqual(most, 1.5, kind)
        return most, shown / flights

    def test_a_counted_percent_is_shown_with_its_colours(self):
        for kind, least in (("ArduPilot", 0.95), ("counted, MAVLink", 0.95), ("counted, CRSF", 0.95)):
            self.assertGreaterEqual(self.measure(kind)[1], least, kind)

    def test_a_percent_from_the_voltage_has_the_rules_of_the_voltage(self):
        for kind in ("from the voltage, MAVLink", "PX4"):
            self.assertGreater(self.measure(kind)[1], 0.25, kind)
        # Nothing tells the flight from the ground there, so there is no figure at all but for a chance.
        self.assertLess(self.measure("from the voltage, CRSF")[1], 0.05)

    def test_a_percent_that_stays_at_0_is_not_a_percent(self):
        est, now = flight(400, current=20.0, batteryRemaining=0, batteryVoltage=lambda t: 24 - 0.003 * t, cellCount=6)
        self.assertEqual(est.estimate(now, 0, 3.5)["basis"], "voltage")

    def test_a_false_current_sensor_in_flight(self):
        """It says 12 A whatever is drawn, and the percent falls faster from the half of the flight on."""
        for minutes, more in itertools.product((5, 10, 30), (1.5, 2, 3)):
            est, percent = TimeLeftEstimator(), 100.0
            for t in range(1800):
                rate = (more if percent < 60 else 1) * 100 / 60 / minutes
                percent -= rate
                tel = {"connected": True, "armed": None, "freshness": {}, "current": 12.0, "provider": "CRSF"}
                est.feed(tel | {"batteryRemaining": round(max(0, percent)), "consumedMah": int(t * 12 / 3.6)}, float(t))
                r = est.estimate(float(t), 0, 0)
                if percent < 50 and r["available"] and percent / rate > 20:
                    self.assertLessEqual(r["seconds"], 1.5 * percent / rate, (minutes, more, t))

    def test_a_moment_or_a_glide_with_the_motor_off_keeps_the_figure_and_its_red(self):
        for minutes, left, seconds in ((10, 60, 1), (20, 60, 1), (30, 100, 3), (30, 60, 25), (60, 100, 25)):
            start = minutes * 60 - left
            out = battery_flight("ArduPilot", minutes, "even", dip=range(start, start + seconds))
            for t, _, r in out:
                if start - 5 < t < start + seconds + 20:
                    self.assertTrue(r["available"], (minutes, t))
                    self.assertIn(r["level"], ("warn", "bad"), (minutes, t))

    def test_a_short_gap_keeps_the_figure_and_a_long_one_does_not(self):
        for kind in ("ArduPilot", "counted, MAVLink", "counted, CRSF"):
            for minutes, left, seconds in ((5, 60, 6), (20, 60, 6), (30, 60, 12), (60, 100, 13), (20, 100, 20)):
                start = minutes * 60 - left
                out = battery_flight(kind, minutes, "even", gap=range(start, start + seconds))
                known = [r["level"] for t, _, r in out if start - 3 <= t < start]
                after = [r for t, _, r in out if t >= start + seconds]
                self.assertTrue(all(known), (kind, minutes))
                if seconds < 15:
                    self.assertTrue(all(r["level"] in ("warn", "bad") for r in after), (kind, minutes))
                else:
                    self.assertFalse(after[0]["available"])

    def test_after_a_gap_the_percent_must_go_on_from_where_it_was(self):
        for percent, available in ((50, True), (47, True), (51, False), (90, False), (35, False)):
            est, _ = flight(250, current=20.0, batteryRemaining=lambda t: 100 - t // 5)
            tel = {"connected": True, "armed": True, "freshness": {}, "percentCounted": True, "current": 20.0}
            est.feed(tel | {"batteryRemaining": percent}, 260.0)
            self.assertEqual(est.estimate(260.0, 0, 0)["available"], available, percent)

    def test_the_arm_state_unknown_for_a_moment(self):
        """MSP_STATUS a little late: for 5 s it is not another drone; for longer nothing tells the flight any more."""
        for silent in (1, 4, 9):
            est, lost = TimeLeftEstimator(), 0
            for t in range(400):
                tel = {"connected": True, "freshness": {}, "provider": "MSP", "current": 20.0, "cellCount": 6}
                tel["armed"] = None if 300 <= t < 300 + silent else True
                est.feed(tel | {"batteryVoltage": 6 * (4.1 - 0.0009 * t)}, float(t))
                lost += t >= 300 and not est.estimate(float(t), 0, 3.5)["available"]
            self.assertEqual(lost > 0, silent > 5, silent)

    def test_over_crsf_a_very_slow_fall_is_a_drone_that_stands(self):
        for minutes, available in ((80, True), (100, False)):
            out = battery_flight("counted, CRSF", minutes, "even")
            self.assertEqual(any(r["available"] for _, _, r in out), available, minutes)

    def test_the_voltage_near_the_end_gives_no_false_zero(self):
        est, seen = TimeLeftEstimator(), []
        for t in range(600):
            tel = {
                "connected": True,
                "armed": True,
                "freshness": {},
                "provider": "MSP",
                "current": 20.0,
                "cellCount": 6,
            }
            est.feed(tel | {"batteryVoltage": 6 * (4.0 - 0.00085 * t)}, float(t))
            seen.append(est.estimate(float(t), 0, 3.5))
        self.assertTrue(any(r["available"] for r in seen))
        self.assertTrue(all(r["seconds"] >= 120 for r in seen if r["available"]))
        self.assertEqual((seen[-1]["text"], seen[-1]["osdText"]), ("—", "ЛЕТІТИ -"))
        self.assertIn("дивіться на напругу", seen[-1]["hint"])


def cell_volts(charge):
    """LIPO_CURVE the other way round."""
    for (v0, p0), (v1, p1) in itertools.pairwise(ftl.LIPO_CURVE):
        if charge <= p1:
            return v0 + (v1 - v0) * (charge - p0) / (p1 - p0)
    return 4.2


class BigPackTests(unittest.TestCase):
    def test_a_full_big_pack_is_not_guessed_one_cell_larger(self):
        # Audit 2.1.48, U6: volts / 3.9 rounded made a full 7S / 8S / 12S pack into 8 / 9 / 13 cells.
        for cells in (7, 8, 12):
            est = TimeLeftEstimator()
            est.feed({"connected": True, "armed": True, "freshness": {}, "batteryVoltage": cells * 4.2}, 0.0)
            self.assertEqual(est._cells_guess, cells)


if __name__ == "__main__":
    unittest.main()
