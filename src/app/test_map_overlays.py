"""Obstacles over the map (OpenStreetMap): asked only while the switch is on, for the view only, kept on disk, and a
dead network leaves the layer empty without blocking anything."""

import map_overlays as mo

BOX = (50.50, 30.40, 50.40, 30.60)  # north, west, south, east: Kyiv, about 15 km wide

ANSWER = {
    "elements": [
        {"type": "way", "geometry": [{"lat": 50.45, "lon": 30.5}, {"lat": 50.46, "lon": 30.52}]},
        {"type": "way", "geometry": [{"lat": 50.45, "lon": 30.5}]},  # one point: no line
        {"type": "node", "lat": 50.44, "lon": 30.51},
        {"type": "node", "lat": "x", "lon": 30.51},  # broken: skipped
    ]
}


def make(tmp_path, fetcher, ini=None):
    return mo.MapOverlaysRuntime(tmp_path / "ov", look_path=ini, fetcher=fetcher, run_async=False)


def test_parse_keeps_lines_and_points_only():
    items = mo.parse_obstacles(ANSWER)
    assert [i["kind"] for i in items] == ["line", "tower"] and len(items[0]["path"]) == 2


def test_nothing_is_asked_while_the_switch_is_off(tmp_path):
    calls = []
    rt = make(tmp_path, lambda q: calls.append(q) or ANSWER)
    rt.setView(*BOX, 14)
    assert calls == [] and rt.obstacleItems == [] and not rt.showObstacles


def test_switch_on_asks_the_view_once_then_the_disk_serves(tmp_path):
    calls = []
    rt = make(tmp_path, lambda q: calls.append(q) or ANSWER)
    rt.setView(*BOX, 14)
    rt.setShowObstacles(True)  # the last view is used at once
    first = len(calls)
    assert 1 <= first <= mo.MAX_CELLS and len(rt.obstacleItems) >= 2
    assert "power" in calls[0] and "man_made" in calls[0]
    rt.setView(*BOX, 14)
    assert len(calls) == first, "a cell already kept is not asked again"
    again = make(tmp_path, lambda q: (_ for _ in ()).throw(AssertionError("disk first")))
    again.setShowObstacles(True)
    again.setView(*BOX, 14)
    assert len(again.obstacleItems) == len(rt.obstacleItems)


def test_a_dead_network_leaves_the_layer_empty_and_says_so(tmp_path):
    calls = []

    def down(query):
        calls.append(query)
        raise OSError("no network")

    rt = make(tmp_path, down)
    rt.setShowObstacles(True)
    rt.setView(*BOX, 14)
    assert rt.obstacleItems == [] and "Немає зв’язку" in rt.obstacleText
    n = len(calls)
    rt.setView(*BOX, 14)
    assert len(calls) == n, "after a failure the server is left alone for a while"


def test_too_wide_a_view_is_not_asked(tmp_path):
    calls = []
    rt = make(tmp_path, lambda q: calls.append(q) or ANSWER)
    rt.setShowObstacles(True)
    rt.setView(52, 28, 48, 34, 7)
    assert calls == [] and "Наблизьте" in rt.obstacleText
    rt.setView(51.5, 29.0, 49.5, 32.0, 11)
    assert calls == [], "more cells than allowed"


def test_the_switch_is_remembered(tmp_path):
    ini = str(tmp_path / "flight-map.ini")
    rt = make(tmp_path, lambda q: ANSWER, ini)
    rt.setShowObstacles(True)
    assert make(tmp_path, lambda q: ANSWER, ini).showObstacles
