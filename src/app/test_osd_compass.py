"""The compass tape's math: bearing and distance between GPS points, marks for home and the map's points."""

import unittest

from osd_compass import bearing_deg, compass_marks, distance_m, distance_text, drone_position, relative_deg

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
        self.assertEqual(compass_marks(self.tel(heading=None), [])[1], "немає напрямку з польотника")
        self.assertEqual(compass_marks(self.tel(freshness={"heading": False}), [])[1], "немає напрямку з польотника")
        points = [{"name": "1", "lat": 50.5, "lon": 30.5}]
        for no_gps in (self.tel(gpsFix=1), self.tel(latitude=None), self.tel(latitude=0.0, longitude=0.0)):
            marks, reason = compass_marks(no_gps, points)
            self.assertEqual(reason, "немає позиції")
            self.assertEqual(marks, [])

    def test_at_most_twelve_points(self):
        lat, lon = KYIV
        points = [{"name": str(i), "lat": lat + 0.001 * (i + 1), "lon": lon} for i in range(30)]
        marks, _ = compass_marks(self.tel(), points)
        self.assertEqual(len(marks), 12)
        self.assertEqual(marks[0]["name"], "0")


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
            telemetry = {"connected": True, "heading": 0, "gpsFix": 0, "freshness": {}}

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
        rt.fallback = lambda: 1 / 0  # a broken source is no position, not a crash
        rt.refresh()
        self.assertEqual(rt.source, "")


if __name__ == "__main__":
    unittest.main()
