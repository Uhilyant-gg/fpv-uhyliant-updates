"""The compass tape's math: bearing and distance between GPS points, marks for home and the map's points."""

import unittest

from osd_compass import bearing_deg, compass_marks, distance_m, distance_text, relative_deg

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
            self.assertEqual(reason, "немає GPS — мітки мапи не показані")
            self.assertEqual(marks, [])

    def test_at_most_twelve_points(self):
        lat, lon = KYIV
        points = [{"name": str(i), "lat": lat + 0.001 * (i + 1), "lon": lon} for i in range(30)]
        marks, _ = compass_marks(self.tel(), points)
        self.assertEqual(len(marks), 12)
        self.assertEqual(marks[0]["name"], "0")


if __name__ == "__main__":
    unittest.main()
