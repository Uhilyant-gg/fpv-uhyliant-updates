"""The compass tape's math: bearing and distance between GPS points, marks for home and the map's points."""

import unittest

from osd_compass import (
    bearing_deg,
    compass_heading,
    compass_marks,
    compass_wind,
    distance_m,
    distance_text,
    drone_position,
    fc_heading,
    landing_mark,
    relative_deg,
)

KYIV = (50.4501, 30.5234)


class MathTests(unittest.TestCase):
    def test_bearing_cardinal(self):
        lat, lon = KYIV
        self.assertAlmostEqual(bearing_deg(lat, lon, lat + 0.01, lon), 0.0, places=3)
        self.assertAlmostEqual(bearing_deg(lat, lon, lat - 0.01, lon), 180.0, places=3)
        self.assertAlmostEqual(bearing_deg(lat, lon, lat, lon + 0.01), 90.0, delta=0.01)
        self.assertAlmostEqual(bearing_deg(lat, lon, lat, lon - 0.01), 270.0, delta=0.01)

    def test_bearing_known_pair(self):
        # Kyiv → Lviv: about 263° (west, a little south), about 469 km.
        lviv = (49.8397, 24.0297)
        self.assertAlmostEqual(bearing_deg(*KYIV, *lviv), 263.6, delta=1.0)
        self.assertAlmostEqual(distance_m(*KYIV, *lviv) / 1000, 469, delta=3)

    def test_distance_small(self):
        lat, lon = KYIV
        # 0.001° of latitude ≈ 111.2 m.
        self.assertAlmostEqual(distance_m(lat, lon, lat + 0.001, lon), 111.2, delta=0.3)
        self.assertEqual(distance_m(lat, lon, lat, lon), 0.0)

    def test_relative_and_text(self):
        self.assertEqual(relative_deg(10, 350), 20)
        self.assertEqual(relative_deg(350, 10), -20)
        self.assertEqual(relative_deg(190, 10), -180)
        self.assertEqual(distance_text(850), "850 м")
        self.assertEqual(distance_text(1234), "1,2 км")
        self.assertEqual(distance_text(12_345), "12 км")


class MarksTests(unittest.TestCase):
    def tel(self, **more):
        lat, lon = KYIV
        base = {"connected": True, "heading": 90, "latitude": lat, "longitude": lon, "gpsFix": 3, "freshness": {}}
        base.update(more)
        return base

    def test_home_and_points(self):
        lat, lon = KYIV
        points = [{"name": "1", "lat": lat + 0.01, "lon": lon}, {"name": "far", "lat": lat - 0.1, "lon": lon}]
        marks, reason = compass_marks(self.tel(homeLatitude=lat, homeLongitude=lon + 0.01), points)
        self.assertEqual(reason, "")
        self.assertEqual([m["kind"] for m in marks], ["home", "point", "point"])
        self.assertAlmostEqual(marks[0]["bearing"], 90.0, delta=0.05)
        self.assertEqual(marks[1]["name"], "1")  # the nearest first
        self.assertAlmostEqual(marks[1]["bearing"], 0.0, delta=0.01)
        self.assertEqual(marks[1]["distanceText"], "1,1 км")

    def test_home_from_distance_and_bearing(self):
        marks, reason = compass_marks(self.tel(homeDistance=872, homeBearing=251), [])
        self.assertEqual(reason, "")
        self.assertEqual(
            marks, [{"name": "Дім", "kind": "home", "bearing": 251.0, "distance": 872.0, "distanceText": "872 м"}]
        )

    def test_grey_reasons(self):
        self.assertEqual(compass_marks({}, [])[1], "немає даних з польотника")
        self.assertEqual(compass_marks(self.tel(heading=None), [])[1], "немає напрямку")
        self.assertEqual(compass_marks(self.tel(freshness={"heading": False}), [])[1], "немає напрямку")
        points = [{"name": "1", "lat": 50.5, "lon": 30.5}]
        for no_gps in (self.tel(gpsFix=1), self.tel(latitude=None), self.tel(latitude=0.0, longitude=0.0)):
            marks, reason = compass_marks(no_gps, points)
            self.assertEqual(reason, "немає позиції")
            self.assertEqual(marks, [])

    def test_at_most_five_marks_home_first(self):
        lat, lon = KYIV
        points = [{"name": str(i), "lat": lat + 0.001 * (i + 1), "lon": lon} for i in range(30)]
        marks, _ = compass_marks(self.tel(), points)
        self.assertEqual([m["name"] for m in marks], ["0", "1", "2", "3", "4"])
        marks, _ = compass_marks(self.tel(homeLatitude=lat, homeLongitude=lon + 0.01), points)
        self.assertEqual([m["name"] for m in marks], ["Дім", "0", "1", "2", "3"])


class StarlinkFallbackTests(unittest.TestCase):
    """No GPS fix: the drone's own Starlink dish gives the position; a GPS fix always wins."""

    def tel(self, **more):
        base = {"connected": True, "heading": 0, "gpsFix": 0, "latitude": None, "longitude": None, "freshness": {}}
        base.update(more)
        return base

    def test_marks_and_home_from_the_dish_without_gps(self):
        lat, lon = KYIV
        points = [{"name": "1", "lat": lat + 0.01, "lon": lon}]
        take_off = (lat, lon - 0.01)
        marks, reason = compass_marks(self.tel(), points, spare=(lat, lon), spare_home=take_off)
        self.assertEqual(reason, "")
        self.assertEqual([m["kind"] for m in marks], ["home", "point"])
        self.assertAlmostEqual(marks[0]["bearing"], 270.0, delta=0.05)
        self.assertAlmostEqual(marks[1]["bearing"], 0.0, delta=0.01)
        self.assertEqual(drone_position(self.tel(), {"lat": lat, "lon": lon}), ((lat, lon), "starlink"))

    def test_gps_fix_wins_over_the_dish(self):
        lat, lon = KYIV
        tel = self.tel(gpsFix=3, latitude=lat, longitude=lon)
        self.assertEqual(drone_position(tel, (lat + 1, lon + 1)), ((lat, lon), "gps"))
        points = [{"name": "1", "lat": lat + 0.01, "lon": lon}]
        marks, _ = compass_marks(tel, points, spare=(lat - 0.02, lon), spare_home=(lat - 0.05, lon))
        self.assertAlmostEqual(marks[0]["distance"], 1112, delta=5)  # from the GPS position, not the dish's
        self.assertEqual([m["kind"] for m in marks], ["point"], "with GPS the take-off point is the controller's")

    def test_no_gps_and_no_dish(self):
        for spare in (None, {}, (0.0, 0.0), ("x", 1)):
            marks, reason = compass_marks(self.tel(), [{"name": "1", "lat": 50.5, "lon": 30.5}], spare=spare)
            self.assertEqual((marks, reason), ([], "немає позиції"))
            self.assertEqual(drone_position(self.tel(), spare), (None, ""))


class RuntimeTests(unittest.TestCase):
    def test_note_and_home_for_the_osd(self):
        from PySide6.QtCore import QCoreApplication

        QCoreApplication.instance() or QCoreApplication([])
        from osd_compass import OsdCompassRuntime

        lat, lon = KYIV

        class Router:
            telemetry = {"connected": True, "heading": 0, "gpsFix": 0, "magPresent": True, "freshness": {}}

        rt = OsdCompassRuntime(Router())
        rt._timer.stop()
        rt.refresh()
        self.assertEqual((rt.source, rt.note, rt.home), ("", "немає позиції", {}))
        rt.fallback = lambda: (lat, lon)
        rt.home_fallback = lambda: (lat - 0.001, lon)
        rt.refresh()
        self.assertEqual((rt.source, rt.note), ("starlink", "позиція: Starlink"))
        self.assertAlmostEqual(rt.home["distance"], 111.2, delta=0.5)
        self.assertAlmostEqual(rt.home["bearing"], 180.0, delta=0.01)
        self.assertEqual((rt.headingSource, rt.heading), ("fc", 0.0))
        rt.fallback = lambda: 1 / 0  # a broken source is no position, not a crash
        rt.refresh()
        self.assertEqual(rt.source, "")

    def test_heading_from_the_dish_without_a_compass(self):
        from PySide6.QtCore import QCoreApplication

        QCoreApplication.instance() or QCoreApplication([])
        from osd_compass import OsdCompassRuntime

        class Router:
            telemetry = {"connected": True, "heading": 7, "gpsFix": 0, "magPresent": False, "freshness": {}}

        rt = OsdCompassRuntime(Router())
        rt._timer.stop()
        rt.fallback = lambda: KYIV
        rt.refresh()
        self.assertEqual((rt.headingSource, rt.heading, rt.reason), ("", -1.0, "немає напрямку"))
        rt.dish_heading = lambda: 45.0
        rt.refresh()
        self.assertEqual((rt.headingSource, rt.heading), ("starlink", 45.0))
        self.assertEqual(rt.note, "курс: Starlink · позиція: Starlink")
        rt.dish_heading = lambda: 45.0
        rt.fc_trusted = lambda: 1  # the controller's heading proved right against GPS travel: it wins
        rt.refresh()
        self.assertEqual((rt.headingSource, rt.heading), ("fc", 7.0))


class WindAndLandingTests(unittest.TestCase):
    def test_wind_from_the_controller_first_then_the_forecast(self):
        tel = {"connected": True, "windFromDeg": 370.0, "windSpeed": 6.2, "freshness": {}}
        forecast = {"fromDeg": 90.0, "speedMs": 3.0}
        self.assertEqual(
            compass_wind(tel, forecast), {"fromDeg": 10.0, "speedMs": 6.2, "source": "fc", "text": "вітер 6 м/с"}
        )
        stale = dict(tel, freshness={"windSpeed": False})
        self.assertEqual(compass_wind(stale, forecast)["text"], "вітер 3 м/с · прогноз")
        self.assertEqual(compass_wind({"connected": True}, forecast)["source"], "forecast")
        self.assertEqual(compass_wind({"connected": True}, {}), {}, "neither: no wind on the tape")

    def test_landing_spot_only_while_on_and_known(self):
        on = {"enabled": True, "available": True, "bearing": 45.0, "distance": 38.0}
        self.assertEqual(landing_mark(on)["kind"], "landing")
        self.assertEqual(landing_mark(on)["distanceText"], "38 м")
        self.assertIsNone(landing_mark(dict(on, enabled=False)))
        self.assertIsNone(landing_mark(dict(on, available=False)))
        self.assertIsNone(landing_mark({}))

    def test_runtime_puts_the_landing_spot_after_home_and_keeps_five(self):
        from PySide6.QtCore import QCoreApplication

        QCoreApplication.instance() or QCoreApplication([])
        from osd_compass import OsdCompassRuntime

        lat, lon = KYIV

        class Router:
            telemetry = {
                "connected": True,
                "heading": 0,
                "gpsFix": 3,
                "latitude": lat,
                "longitude": lon,
                "homeLatitude": lat,
                "homeLongitude": lon + 0.01,
                "freshness": {},
            }

        class Marks:
            marks = [{"name": str(i), "lat": lat + 0.001 * (i + 1), "lon": lon} for i in range(9)]

        rt = OsdCompassRuntime(Router(), Marks())
        rt._timer.stop()
        rt.landing = lambda: {"enabled": True, "available": True, "bearing": 10.0, "distance": 30.0}
        rt.wind_forecast = lambda: {"fromDeg": 200.0, "speedMs": 4.4}
        rt.refresh()
        self.assertEqual([m["kind"] for m in rt.marks], ["home", "landing", "point", "point", "point"])
        self.assertEqual(rt.wind["text"], "вітер 4 м/с · прогноз")


if __name__ == "__main__":
    unittest.main()


LIVE = {"connected": True, "heading": 120.0, "freshness": {}}


class HeadingSourceTests(unittest.TestCase):
    """Owner 2026-12-15: «азимут компасу не відповідає азимуту старлінка» — a Betaflight drone without a compass or GPS
    reports a gyro «heading» that starts at 0 and drifts; the tape then takes the dish's."""

    def test_controller_heading_counts_with_a_compass_or_a_gps_fix(self):
        self.assertEqual(fc_heading(dict(LIVE, magPresent=True)), 120.0)
        self.assertEqual(fc_heading(dict(LIVE, magPresent=False, gpsFix=3)), 120.0)
        self.assertEqual(fc_heading(dict(LIVE, magPresent=None), trusted=1), 120.0)
        self.assertEqual(fc_heading(dict(LIVE, heading=-30.0, magPresent=True)), 330.0)

    def test_gyro_only_heading_does_not_count(self):
        self.assertIsNone(fc_heading(dict(LIVE, magPresent=False, gpsFix=0)))
        self.assertIsNone(fc_heading(dict(LIVE)))  # no sensor list, no GPS: not known to be real
        self.assertIsNone(fc_heading(dict(LIVE, magPresent=True), trusted=0))  # disagrees with the GPS travel
        self.assertIsNone(fc_heading(dict(LIVE, magPresent=True, freshness={"heading": False})))
        self.assertIsNone(fc_heading(dict(LIVE, magPresent=True, connected=False)))

    def test_compass_heading_prefers_a_real_controller_heading_then_the_dish(self):
        self.assertEqual(compass_heading(dict(LIVE, magPresent=True), 200.0), (120.0, "fc"))
        self.assertEqual(compass_heading(dict(LIVE, magPresent=False), 200.0), (200.0, "starlink"))
        self.assertEqual(compass_heading(dict(LIVE, magPresent=False), -1.0), (None, ""))
        self.assertEqual(compass_heading(dict(LIVE, magPresent=False), None), (None, ""))
        self.assertEqual(compass_heading(dict(LIVE, connected=False), 200.0), (200.0, "starlink"))  # the map's arrow
        # GPS without a compass, not yet proven by flight: the dish first (the controller's is the gyro until it flies).
        self.assertEqual(compass_heading(dict(LIVE, gpsFix=3), 200.0), (200.0, "starlink"))
        self.assertEqual(compass_heading(dict(LIVE, gpsFix=3), -1.0), (120.0, "fc"))
        self.assertEqual(compass_heading(dict(LIVE, gpsFix=3), 200.0, trusted=1), (120.0, "fc"))
        self.assertEqual(compass_heading(dict(LIVE, gpsFix=3, magPresent=True), 200.0, trusted=0), (200.0, "starlink"))

    def test_marks_hide_without_a_real_heading_and_show_with_the_dishs(self):
        tel = dict(LIVE, magPresent=False, homeDistance=100.0, homeBearing=90.0)
        self.assertEqual(compass_marks(tel, [], heading_known=False), ([], "немає напрямку"))
        marks, reason = compass_marks(tel, [], spare=KYIV, heading_known=True)
        self.assertEqual(reason, "")
        self.assertEqual([m["kind"] for m in marks], ["home"])
