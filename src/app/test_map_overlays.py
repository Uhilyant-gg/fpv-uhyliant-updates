"""Obstacles over the map (OpenStreetMap): asked only while the switch is on, for the view only, kept on disk, and a
dead network leaves the layer empty without blocking anything."""

import json
import urllib.error
import map_overlays as mo
import pytest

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
    assert rt.obstacleItems == [] and rt.obstacleText == "Сервер перешкод недоступний: перешкоди не завантажено"
    n = len(calls)
    rt.setView(*BOX, 14)
    assert len(calls) == n, "after a failure the server is left alone for a while"


class Reply:
    def __init__(self, body):
        self.body = body

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def internet(monkeypatch, answers):
    """urlopen by host: bytes = that answer, an exception = raised. Returns the hosts asked, in order."""
    asked = []

    def urlopen(req, timeout=None):
        host = req.full_url.split("/")[2]
        asked.append(host)
        assert req.get_header("User-agent") == mo.AGENT
        got = answers.get(host, OSError("down"))
        if isinstance(got, Exception):
            raise got
        return Reply(got)

    monkeypatch.setattr(mo.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(mo, "_last_good", "")
    return asked


KYIV = mo.obstacle_query((50.40, 30.50, 50.45, 30.58))
GOOD = json.dumps({"elements": []}).encode()


def test_a_busy_server_is_passed_over_and_the_mirror_that_answered_is_asked_first_next_time(monkeypatch):
    busy = urllib.error.HTTPError(mo.OVERPASS, 502, "Bad Gateway", {}, None)
    asked = internet(monkeypatch, {"overpass-api.de": busy, "ovp.dresel.systems": GOOD})
    assert mo.fetch_overpass(KYIV) == {"elements": []}
    assert asked == ["overpass-api.de", "ovp.dresel.systems"]
    del asked[:]
    mo.fetch_overpass(KYIV)
    assert asked == ["ovp.dresel.systems"], "the busy one is left alone"


@pytest.mark.parametrize(
    "bad",
    [
        b"<?xml version='1.0'?><html>runtime error: open64</html>",  # 200 with a broken database
        json.dumps({"elements": [], "remark": "runtime error: Query timed out"}).encode(),
    ],
)
def test_a_broken_answer_is_not_taken_for_an_empty_map(monkeypatch, bad):
    asked = internet(monkeypatch, {"overpass-api.de": bad, "ovp.dresel.systems": bad})
    with pytest.raises(Exception):
        mo.fetch_overpass(KYIV)
    assert asked == ["overpass-api.de", "ovp.dresel.systems", "overpass.private.coffee"]


def test_the_europe_only_mirror_is_not_asked_about_other_places(monkeypatch):
    asked = internet(monkeypatch, {})
    with pytest.raises(OSError):
        mo.fetch_overpass(mo.obstacle_query((40.70, -74.01, 40.75, -73.95)))  # New York
    assert asked == ["overpass-api.de", "overpass.private.coffee"]


def test_no_russian_server_is_ever_asked():
    hosts = [url.split("/")[2] for url, _ in mo.OVERPASS_SERVERS]
    assert not [h for h in hosts if h.endswith((".ru", "vk.com"))], "the map's view tells where the pilot flies"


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


WEATHER = [
    {
        "latitude": 50.4,
        "longitude": 30.5,
        "current": {"precipitation": 0.4, "cloud_cover": 80, "wind_speed_10m": 6.5, "wind_direction_10m": 270},
    },
    {
        "latitude": 50.5,
        "longitude": 30.6,
        "current": {"precipitation": 0, "cloud_cover": 10, "wind_speed_10m": 2, "wind_direction_10m": 90},
    },
]


def make_weather(tmp_path, fetcher, ini=None, clock=None):
    kw = {"clock": clock} if clock else {}
    return mo.MapOverlaysRuntime(
        tmp_path / "ov", look_path=ini, fetcher=lambda q: ANSWER, weather_fetcher=fetcher, run_async=False, **kw
    )


def test_parse_weather():
    got = mo.parse_weather(WEATHER + [{"broken": 1}])
    assert len(got) == 2 and got[0]["rain"] == 0.4 and got[0]["dir"] == 270 and got[1]["wind"] == 2
    assert len(mo.weather_grid(*BOX)) == 25 and "wind_speed_10m" in mo.weather_url([(50, 30)])


def test_weather_is_not_loaded_while_all_three_switches_are_off(tmp_path):
    calls = []
    rt = make_weather(tmp_path, lambda p: calls.append(p) or WEATHER)
    rt.setView(*BOX, 12)
    assert calls == [] and rt.weatherPoints == [] and not rt.anyWeather


def test_the_three_switches_are_independent_one_request_serves_them_all(tmp_path):
    calls = []
    rt = make_weather(tmp_path, lambda p: calls.append(p) or WEATHER)
    rt.setView(*BOX, 12)
    rt.setWeather("wind", True)
    assert len(calls) == 1 and len(rt.weatherPoints) == 2
    assert (rt.showRain, rt.showCloud, rt.showWind) == (False, False, True)
    rt.setWeather("rain", True)
    rt.setWeather("cloud", True)
    rt.setWeather("wind", False)
    assert (rt.showRain, rt.showCloud, rt.showWind) == (True, True, False) and len(calls) == 1
    rt.setWeather("nope", True)
    rt.setWeather("rain", False)
    rt.setWeather("cloud", False)
    assert rt.weatherPoints == [] and rt.weatherText == ""


def test_weather_is_asked_again_only_when_old_or_the_view_moved(tmp_path):
    calls, now = [], [1000.0]
    rt = make_weather(tmp_path, lambda p: calls.append(p) or WEATHER, clock=lambda: now[0])
    rt.setWeather("rain", True)
    rt.setView(*BOX, 12)
    now[0] += 60
    rt.setView(50.51, 30.41, 50.41, 30.61, 12)  # a small pan
    assert len(calls) == 1
    now[0] += 60
    rt.setView(50.80, 30.90, 50.70, 31.10, 12)  # far away
    assert len(calls) == 2
    now[0] += 31 * 60
    rt.setView(50.80, 30.90, 50.70, 31.10, 12)  # the numbers are old
    assert len(calls) == 3


def test_a_dead_network_leaves_the_weather_empty_and_does_not_block(tmp_path):
    calls = []

    def down(points):
        calls.append(points)
        raise OSError("no network")

    rt = make_weather(tmp_path, down)
    rt.setWeather("cloud", True)
    rt.setView(*BOX, 12)
    assert rt.weatherPoints == [] and "Немає зв’язку" in rt.weatherText
    rt.setView(51.5, 31.5, 51.4, 31.7, 12)
    assert len(calls) == 1, "after a failure the server is left alone for a while"


def test_the_weather_switches_are_remembered(tmp_path):
    ini = str(tmp_path / "flight-map.ini")
    rt = make_weather(tmp_path, lambda p: WEATHER, ini)
    rt.setWeather("rain", True)
    rt.setWeather("wind", True)
    again = make_weather(tmp_path, lambda p: WEATHER, ini)
    assert (again.showRain, again.showCloud, again.showWind) == (True, False, True)


def test_zoomed_in_again_the_hint_to_zoom_in_is_gone_at_once(tmp_path):
    # Bench 2.1.44, bug 8: «Наблизьте мапу, щоб побачити перешкоди» stayed over the obstacles already drawn.
    rt = make(tmp_path, lambda q: ANSWER)
    rt.setShowObstacles(True)
    rt.setView(*BOX, 14)
    rt.setView(*BOX, 5)
    assert "Наблизьте" in rt.obstacleText
    rt.setView(*BOX, 14)
    assert rt.obstacleItems and rt.obstacleText == ""
