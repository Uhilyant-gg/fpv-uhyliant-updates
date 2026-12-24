import os
import math
import urllib.request

from PySide6.QtCore import QCoreApplication

from pathlib import Path

import map_tiles as mt

APP = QCoreApplication.instance() or QCoreApplication([])


class Telemetry:
    telemetry = {}


def fake_fetch(calls):
    def fetch(z, x, y, source=mt.IMAGERY):
        calls.append((z, x, y) if source == mt.IMAGERY else (source, z, x, y))
        return b"\xff\xd8jpeg" + bytes(f"{z}/{x}/{y}", "ascii")

    return fetch


def test_area_around_the_drone_is_small_and_detailed_near_it():
    tiles = mt.tiles_around(50.45, 30.52)
    assert 200 < len(tiles) < 400, len(tiles)
    zooms = {z for z, _, _ in tiles}
    assert zooms == {10, 12, 13, 14, 15, 16, 17}
    x, y = mt.tile_xy(50.45, 30.52, 17)
    assert (17, int(x), int(y)) in tiles, "the tile under the drone is in"


def test_ahead_fetches_only_missing_tiles_and_a_new_area_when_the_drone_moves(tmp_path):
    calls, telemetry = [], Telemetry()
    rt = mt.MapTilesRuntime(tmp_path, telemetry, fetcher=fake_fetch(calls), serve=False, run_async=False)
    rt.setActive(True)
    assert calls == [], "no position: nothing fetched"
    telemetry.telemetry = {"latitude": 50.45, "longitude": 30.52}
    rt.check()
    first = len(calls)
    assert first == len(mt.tiles_around(50.45, 30.52)) and not rt.downloading
    assert rt.text == "Мапа навколо дрона збережена"
    telemetry.telemetry = {"latitude": 50.4505, "longitude": 30.5205}
    rt.check()
    assert len(calls) == first, "moved less than 1 km: nothing new"
    telemetry.telemetry = {"latitude": 50.45, "longitude": 30.52}
    rt._area = None
    rt.check()
    assert len(calls) == first, "the same area again: every tile is kept, none fetched twice"
    telemetry.telemetry = {"latitude": 50.50, "longitude": 30.52}
    rt.check()
    assert first < len(calls) < 2 * first, "a new area: only the tiles not kept yet"


def test_the_local_map_server_answers_from_the_folder_and_fetches_once(tmp_path):
    calls = []
    rt = mt.MapTilesRuntime(tmp_path, Telemetry(), fetcher=fake_fetch(calls), run_async=False)
    try:
        url = rt.url.replace("%z", "5").replace("%y", "11").replace("%x", "18")
        assert url.startswith("http://127.0.0.1:")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        assert opener.open(url, timeout=5).read() == b"\xff\xd8jpeg5/18/11"
        assert opener.open(url, timeout=5).read() == b"\xff\xd8jpeg5/18/11"
        assert calls == [(5, 18, 11)], "kept after the first time"
        bad = url.replace("/tile/5/", "/../etc/")
        try:
            opener.open(bad, timeout=5)
            raise AssertionError("only tiles are served")
        except urllib.error.HTTPError as error:
            assert error.code == 404
    finally:
        rt.shutdown()


def test_store_limit_removes_the_oldest(tmp_path):
    store = mt.TileStore(tmp_path, limit=25)
    for i in range(5):
        store.write(10, i, 0, b"0123456789")
        os.utime(store.path(10, i, 0), (1000 + i, 1000 + i))
    store.prune()
    assert [store.has(10, i, 0) for i in range(5)] == [False, False, False, True, True]


def test_what_the_window_shows_is_fetched_with_one_level_closer(tmp_path):
    calls = []
    rt = mt.MapTilesRuntime(tmp_path, Telemetry(), fetcher=fake_fetch(calls), serve=False, run_async=False)
    rt.prefetchView(50.46, 30.50, 50.44, 30.54, 15.4)
    zooms = sorted({z for z, _, _ in calls})
    assert zooms == [15, 16], zooms
    assert set(calls) == set(
        mt.tiles_in_box(50.46, 30.50, 50.44, 30.54, 15) + mt.tiles_in_box(50.46, 30.50, 50.44, 30.54, 16)
    )
    before = len(calls)
    rt.prefetchView(50.46, 30.50, 50.44, 30.54, 15.4)
    assert len(calls) == before, "kept tiles are not fetched again"
    rt.prefetchView(80, -170, -80, 170, 12)
    assert len(calls) == before, "a whole-world view is not bulk-downloaded"


def test_a_missing_detailed_tile_is_an_enlarged_part_of_a_coarser_one(tmp_path):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage

    image = QImage(256, 256, QImage.Format_RGB32)
    image.fill(QColor("darkgreen"))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "JPG")
    store = mt.TileStore(tmp_path)
    store.write(16, 100, 200, bytes(data))
    out = mt.overzoom(store, 18, 401, 803)
    enlarged = QImage.fromData(QByteArray(out))
    assert enlarged.width() == 256 and enlarged.pixelColor(128, 128).green() > 80
    assert mt.overzoom(store, 18, 0, 0) is None, "nothing coarser kept: nothing to show"
    assert not store.has(18, 401, 803), "an enlarged part is not kept: the real tile comes later"


def test_starlink_position_is_used_when_the_flight_controller_has_no_gps(tmp_path):
    calls = []
    spare = {}
    rt = mt.MapTilesRuntime(
        tmp_path, Telemetry(), fetcher=fake_fetch(calls), serve=False, run_async=False, fallback=lambda: spare
    )
    rt.check()
    assert calls == []
    spare.update(lat=50.45, lon=30.52)
    rt.check()
    assert calls, "the area around the Starlink position is fetched"


def test_a_typed_point_loads_the_area_around_it(tmp_path):
    calls = []
    rt = mt.MapTilesRuntime(tmp_path, Telemetry(), fetcher=fake_fetch(calls), serve=False, run_async=False)
    rt.prefetchAround(48.62, 37.52)
    assert set(calls) == set(mt.tiles_around(48.62, 37.52))
    before = len(calls)
    rt.prefetchAround(91.0, 0.0)
    assert len(calls) == before, "a wrong point loads nothing"


def test_layers_go_through_the_same_server_and_folder(tmp_path):
    calls = []
    rt = mt.MapTilesRuntime(tmp_path, Telemetry(), fetcher=fake_fetch(calls), run_async=False)
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        roads = next(c for c in rt.layerChoices if c["key"] == "roads")
        assert roads["name"] == "Дороги" and roads["cache"] == "roads"
        url = roads["url"].replace("%z", "5").replace("%y", "11").replace("%x", "18")
        assert "/tile/roads/5/11/18" in url
        response = opener.open(url, timeout=5)
        assert response.headers["Content-Type"] == "image/png", "a layer over the map is a see-through picture"
        opener.open(url, timeout=5).read()
        assert calls == [("roads", 5, 18, 11)], "kept after the first time, in its own folder"
        assert (tmp_path / "layers" / "roads" / "5" / "18" / "11.png").is_file()
        assert not (tmp_path / "5").exists(), "the imagery's folder is not touched"
        for bad in ("/tile/imagery/5/11/18", "/tile/nope/5/11/18"):
            try:
                opener.open(url.split("/tile/")[0] + bad, timeout=5)
                raise AssertionError(bad)
            except urllib.error.HTTPError as error:
                assert error.code == 404
    finally:
        rt.shutdown()


def test_the_look_is_kept_and_only_what_is_drawn_is_fetched_ahead(tmp_path):
    calls, telemetry = [], Telemetry()
    ini = str(tmp_path / "flight-map.ini")
    rt = mt.MapTilesRuntime(tmp_path, telemetry, fetcher=fake_fetch(calls), serve=False, run_async=False, look_path=ini)
    assert (rt.baseMap, rt.layers, rt.dim) == ("imagery", [], 0), "as before: the satellite map, nothing over it"
    assert [c["name"] for c in rt.baseChoices] == ["Супутник", "Схема"]
    seen = []
    rt.lookChanged.connect(lambda: seen.append(1))
    rt.setLayer("places", True)
    rt.setLayer("roads", True)
    rt.setLayer("roads", True)
    rt.setDim(90)
    rt.setBaseMap("nope")
    assert rt.layers == ["roads", "places"], "always drawn in the same order"
    assert rt.dim == mt.DIM_MAX and len(seen) == 3
    assert "OpenStreetMap" in rt.credit and rt.credit.startswith("© Esri, Maxar")
    telemetry.telemetry = {"latitude": 50.45, "longitude": 30.52}
    rt.check()
    sources = {c[0] if isinstance(c[0], str) else "imagery" for c in calls}
    assert sources == {"imagery", "roads", "places"}, sources
    rt.setBaseMap("streets")
    rt.setLayer("roads", False)
    assert any(c[0] == "streets" for c in calls), "the new base is kept around the drone at once"
    again = mt.MapTilesRuntime(tmp_path, Telemetry(), serve=False, run_async=False, look_path=ini)
    assert (again.baseMap, again.layers, again.dim) == ("streets", ["places"], mt.DIM_MAX), "remembered by the station"
    assert again.credit.startswith("© Esri, HERE")


def test_one_limit_covers_every_layer(tmp_path):
    store = mt.TileStore(tmp_path, limit=25)
    roads = mt.TileStore(tmp_path, source="roads")
    store.write(10, 0, 0, b"0123456789")
    os.utime(store.path(10, 0, 0), (1000, 1000))
    roads.write(10, 1, 0, b"0123456789")
    os.utime(roads.path(10, 1, 0), (1001, 1001))
    store.write(10, 2, 0, b"0123456789")
    os.utime(store.path(10, 2, 0), (1002, 1002))
    store.prune()
    assert not store.has(10, 0, 0) and roads.has(10, 1, 0) and store.has(10, 2, 0)


def _jpeg(color, text=""):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage

    image = QImage(256, 256, QImage.Format_RGB32)
    image.fill(QColor(color))
    if text:  # white «letters» in the middle, as Esri's (no fonts: the checks run without a screen)
        for i in range(len(text)):
            for dy in range(8):
                image.setPixelColor(60 + i * 5, 120 + dy, QColor("white"))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "JPG", 75)
    return bytes(data)


def test_esri_placeholder_is_never_kept_nor_shown(tmp_path):
    """Owner 2026-12-10: the whole map was grey «Map data not yet available»; a coarser picture enlarged instead."""
    placeholder = _jpeg("#cccccc", "Map data not yet available")
    real = _jpeg("darkgreen")
    assert mt.is_placeholder(placeholder) and not mt.is_placeholder(real)
    assert not mt.is_placeholder(_jpeg("#f2eecf")), "a plain field on the street map is a real tile"
    calls = []

    def fetch(z, x, y, source=mt.IMAGERY):
        calls.append((source, z, x, y))
        return placeholder if z >= 19 else real

    rt = mt.MapTilesRuntime(tmp_path, Telemetry(), fetcher=fetch, run_async=False)
    try:
        url = rt.url.replace("%z", "19").replace("%y", str(803 * 2)).replace("%x", str(401 * 2))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        shown = opener.open(url, timeout=5).read()
        assert not mt.is_placeholder(shown) and shown != placeholder, "a coarser tile, enlarged"
        store = mt.TileStore(tmp_path)
        assert not store.path(19, 802, 1606).exists() and store.known_empty(19, 802, 1606), "never kept"
        assert store.has(18, 401, 803), "the coarser real tile is kept"
        before = len(calls)
        opener.open(url, timeout=5).read()
        assert len(calls) == before, "Esri is not asked again for a month"
        # How deep the pictures go where the map looks: the map is not zoomed deeper.
        lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (1606.5 / 2**19)))))
        lon = (802.5 / 2**19) * 360 - 180
        rt.prefetchView(lat + 0.001, lon - 0.001, lat - 0.001, lon + 0.001, 17)
        APP.processEvents()
        assert rt.detailZoom == 18
    finally:
        rt.shutdown()


def test_placeholders_kept_by_an_older_station_are_removed(tmp_path):
    placeholder = _jpeg("#cccccc", "Map data not yet available")
    store = mt.TileStore(tmp_path / "tiles")
    store.write(17, 5, 6, placeholder)
    store.write(17, 5, 7, _jpeg("darkgreen"))
    qt = tmp_path / "qt"
    qt.mkdir()
    (qt / "osm_100-l-8-17-5-6.jpg").write_bytes(placeholder)
    (qt / "osm_100-l-8-17-5-7.jpg").write_bytes(_jpeg("darkgreen"))
    assert store.clean() == 1 and mt.clean_qt_cache(qt) == 1
    assert not store.path(17, 5, 6).exists() and store.known_empty(17, 5, 6) and store.has(17, 5, 7)
    assert sorted(f.name for f in qt.iterdir()) == ["osm_100-l-8-17-5-7.jpg"]
    assert store.read(17, 5, 7) is not None


def test_no_gps_fix_is_no_place(tmp_path):
    calls, telemetry = [], Telemetry()
    rt = mt.MapTilesRuntime(tmp_path, telemetry, fetcher=fake_fetch(calls), serve=False, run_async=False)
    telemetry.telemetry = {"latitude": 50.45, "longitude": 30.52, "gpsFix": 1}
    rt.check()
    assert calls == [], "the numbers of a flight controller without a fix are not fetched around"


def test_brightness_is_the_other_side_of_the_old_dimming_and_the_old_look_moves_over(tmp_path):
    from PySide6.QtCore import QSettings

    ini = str(tmp_path / "flight-map.ini")
    old = QSettings(ini, QSettings.IniFormat)  # a station before «Яскравість мапи»: only «dim», 45 %
    old.beginGroup("flightMapLook")
    old.setValue("dim", 45)
    old.endGroup()
    old.sync()
    rt = mt.MapTilesRuntime(tmp_path, Telemetry(), serve=False, run_async=False, look_path=ini)
    assert (rt.dim, rt.brightness) == (45, 55), "the same picture as before, named the other way"
    assert (rt.showTrail, rt.trailMinutes) == (True, 10), "the trail as before, the last 10 minutes"
    rt.setBrightness(0)
    assert rt.brightness == 100 - mt.DIM_MAX
    rt.setBrightness(100)
    assert rt.dim == 0 and rt.brightness == 100
    rt.setBrightness(80)
    again = mt.MapTilesRuntime(tmp_path, Telemetry(), serve=False, run_async=False, look_path=ini)
    assert again.brightness == 80


def test_the_trail_switch_and_length_are_kept_and_only_known_lengths_are_taken(tmp_path):
    ini = str(tmp_path / "flight-map.ini")
    rt = mt.MapTilesRuntime(tmp_path, Telemetry(), serve=False, run_async=False, look_path=ini)
    seen = []
    rt.lookChanged.connect(lambda: seen.append(1))
    rt.setTrailMinutes(7)
    rt.setTrailMinutes(0)
    rt.setShowTrail(False)
    rt.setShowTrail(False)
    assert (rt.showTrail, rt.trailMinutes) == (False, 0) and len(seen) == 2
    again = mt.MapTilesRuntime(tmp_path, Telemetry(), serve=False, run_async=False, look_path=ini)
    assert (again.showTrail, again.trailMinutes) == (False, 0)


def test_the_counter_never_says_more_than_all(tmp_path):
    # Bench 2.1.44, bug 8: «Мапа навколо дрона: 3 з 2» — tiles were asked for while others were on their way.
    real = fake_fetch([])
    rt = mt.MapTilesRuntime(tmp_path, Telemetry(), fetcher=real, serve=False, run_async=False)
    said, more = [], [[(mt.IMAGERY, 3, 5, 5)], [(mt.IMAGERY, 3, 6, 6), (mt.IMAGERY, 3, 6, 5)]]
    rt._progress.disconnect(rt._apply_progress)  # the screen's thread is late: it hears of the progress afterwards
    rt._progress.connect(lambda done, total: said.append((done, total)))

    def fetch(*tile, **kw):
        if more:
            rt._enqueue(more.pop(0))
        return real(*tile, **kw)

    rt._fetcher = fetch
    rt._enqueue([(mt.IMAGERY, 3, 4, 4), (mt.IMAGERY, 3, 4, 5)])
    said = [s for s in said if s[0] >= 0]
    assert [d for d, _t in said] == [1, 2, 3, 4, 5]
    assert all(done <= total for done, total in said) and said[-1] == (5, 5), said


def test_no_internet_is_told_after_three_failures_and_goes_with_the_first_answer(tmp_path):
    online = [False]

    def fetch(z, x, y, **_k):
        if not online[0]:
            raise OSError("no network")
        return b"\xff\xd8picture"

    rt = mt.MapTilesRuntime(tmp_path, Telemetry(), fetcher=fetch, serve=False, run_async=False)
    store = rt._stores[mt.IMAGERY]
    for x in range(2):
        store.get_or_fetch(10, x, 0, fetch)
    assert rt.offline is False, "one slow answer is no lost internet"
    store.get_or_fetch(10, 2, 0, fetch)
    assert rt.offline is True
    rt.check()
    assert rt.offline is True
    online[0] = True
    rt.check()  # a tile is asked again by itself
    assert rt.offline is False
    qml = (Path(mt.__file__).with_name("FlightMap.qml")).read_text(encoding="utf-8")
    assert "Немає інтернету: видно лише збережені знімки мапи" in qml and "mapTiles.offline === true" in qml
