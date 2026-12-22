"""What is drawn over the map from the internet: power lines and obstacles (OpenStreetMap), the weather (Open-Meteo).

Owner 2026-12-21 («Додатково», «Погода»). Each overlay is asked for only while its switch is on and only for the part
of the map the window shows. Requests go through one background worker (the screen's thread never waits), with
time-outs, a pause between requests and a longer pause after a failure; what was fetched is kept on disk (the
obstacles for a week), so a place seen once is there without the internet. Without an answer the layer is simply
empty and says why («сервер перешкод недоступний»; the weather: «немає зв'язку»).

Obstacles: OpenStreetMap through the public Overpass API (power lines, masts, towers, chimneys). Its policy asks for
an identifying User-Agent (no personal data) and a modest rate: one request at a time, a request per map «cell» of
about 12 km, each kept for a week, never more than a few cells per view. The main server is often full (HTTP 502,
bench 2.1.40), so a mirror is asked next, one request at a time, and the one that answered stays first. Never a
server under Russian control: the cells asked tell where the pilot flies.

Weather: Open-Meteo (free for non-commercial use, no key, CC BY 4.0; under 10 000 calls a day). One request asks a
5x5 grid of points over the view («precipitation, cloud cover, wind») and serves all three switches («Опади»,
«Хмарність», «Вітер»); the map draws them as soft circles and arrows. Asked again only after 30 minutes or when
the view moved far, never faster than every 5 seconds, and not at all while the three switches are off.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import gui_offload
from map_tiles import AGENT, tile_xy
from PySide6.QtCore import Property, QObject, QSettings, Signal, Slot

OVERPASS = "https://overpass-api.de/api/interpreter"
EUROPE = (44.0, -10.0, 71.0, 40.5)  # south, west, north, east: inside the data of the mirror that has Europe only
# (address, where it has data; None = the whole world), in the order they are tried
OVERPASS_SERVERS = (
    (OVERPASS, None),
    ("https://ovp.dresel.systems/api/interpreter", EUROPE),
    ("https://overpass.private.coffee/api/interpreter", None),
)
CELL_Z = 11  # one request per tile of this level (about 12-20 km wide)
MIN_ZOOM = 11  # the map must show a small enough area (never one request for a whole country)
MAX_CELLS = 9
_last_good = ""  # the server that answered last: asked first
CELL_KEEP_S = 7 * 24 * 3600
PAUSE_S = 2.0  # between two requests to the public server
FAIL_PAUSE_S = 60.0  # after a failure (429, no network): not asked again for this long
TIMEOUT_S = 25.0
MAX_BYTES = 6 * 1024 * 1024
WEATHER = "https://api.open-meteo.com/v1/forecast"
WEATHER_GRID = 5
WEATHER_KEEP_S = 30 * 60
WEATHER_MIN_GAP_S = 5.0
WEATHER_MOVED = 0.4  # the view moved or zoomed by this part of its size: new numbers
WEATHER_KINDS = ("rain", "cloud", "wind")
MAX_ITEMS = 2500  # drawn at most (lines and points together)


def cell_box(z, x, y):
    """(south, west, north, east) of a tile."""
    import math

    n = 2.0**z

    def lat(ty):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * ty / n))))

    return lat(y + 1), x / n * 360.0 - 180.0, lat(y), (x + 1) / n * 360.0 - 180.0


def cells_in_view(north, west, south, east, z=CELL_Z):
    x0, y0 = tile_xy(north, west, z)
    x1, y1 = tile_xy(south, east, z)
    return [(int(x), int(y)) for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1)]


def obstacle_query(box):
    s, w, n, e = box
    b = f"({s:.5f},{w:.5f},{n:.5f},{e:.5f})"
    return (
        f"[out:json][timeout:20][maxsize:{MAX_BYTES}];("
        f'way["power"="line"]{b};'
        f'node["man_made"~"^(mast|tower|chimney)$"]{b};'
        f'node["tower:type"="communication"]{b};'
        f"); out geom 2500;"
    )


def overpass_servers(query):
    """The servers that have data for this query's box, the one that answered last first."""
    box = re.search(r"\((-?[\d.]+),(-?[\d.]+),(-?[\d.]+),(-?[\d.]+)\)", query)

    def has(area):
        if area is None:
            return True
        if box is None:
            return False
        s, w, n, e = (float(v) for v in box.groups())
        return area[0] <= s and area[1] <= w and n <= area[2] and e <= area[3]

    return sorted((url for url, area in OVERPASS_SERVERS if has(area)), key=lambda url: url != _last_good)


def fetch_overpass(query, timeout=TIMEOUT_S):
    """The first server that gives a whole answer; the last one's error when none does."""
    global _last_good
    body = urllib.parse.urlencode({"data": query}).encode()
    failure = OSError("no server")
    for url in overpass_servers(query):
        req = urllib.request.Request(url, data=body, headers={"User-Agent": AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:  # fixed https hosts
                data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("answer too big")
            doc = json.loads(data)  # a broken mirror answers 200 with a web page
            if "runtime error" in str(doc.get("remark", "")):
                raise ValueError("cut answer")  # never kept for a week as «nothing here»
        except Exception as error:  # noqa: BLE001 - busy, down, broken: the next one
            failure = error
            continue
        _last_good = url
        return doc
    raise failure


def parse_obstacles(doc):
    """[{kind: 'line', path: [{lat, lon}]} | {kind: 'tower', lat, lon}] from an Overpass answer."""
    out = []
    for el in (doc or {}).get("elements", []):
        try:
            if el.get("type") == "way":
                geom = el.get("geometry") or []
                path = [{"lat": float(p["lat"]), "lon": float(p["lon"])} for p in geom]
                if len(path) >= 2:
                    out.append({"kind": "line", "path": path})
            elif el.get("type") == "node":
                out.append({"kind": "tower", "lat": float(el["lat"]), "lon": float(el["lon"])})
        except (KeyError, TypeError, ValueError):
            continue
    return out[:MAX_ITEMS]


def weather_grid(north, west, south, east, n=WEATHER_GRID):
    """n x n points in the middle of equal parts of the box."""
    lats = [south + (north - south) * (i + 0.5) / n for i in range(n)]
    lons = [west + (east - west) * (j + 0.5) / n for j in range(n)]
    return [(la, lo) for la in lats for lo in lons]


def weather_url(points):
    lat = ",".join(f"{p[0]:.3f}" for p in points)
    lon = ",".join(f"{p[1]:.3f}" for p in points)
    return (
        f"{WEATHER}?latitude={lat}&longitude={lon}"
        "&current=precipitation,cloud_cover,wind_speed_10m,wind_direction_10m&wind_speed_unit=ms"
    )


def fetch_weather(points, timeout=TIMEOUT_S):
    req = urllib.request.Request(weather_url(points), headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as response:  # fixed https host
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("answer too big")
    return json.loads(data)


def parse_weather(doc):
    """[{lat, lon, rain (mm), cloud (%), wind (m/s), dir (degrees the wind blows FROM)}] from Open-Meteo's answer."""
    out = []
    for el in doc if isinstance(doc, list) else [doc]:
        try:
            cur = el["current"]
            out.append(
                {
                    "lat": float(el["latitude"]),
                    "lon": float(el["longitude"]),
                    "rain": float(cur.get("precipitation") or 0),
                    "cloud": float(cur.get("cloud_cover") or 0),
                    "wind": float(cur.get("wind_speed_10m") or 0),
                    "dir": float(cur.get("wind_direction_10m") or 0),
                }
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def default_cache_dir():
    from PySide6.QtCore import QStandardPaths

    return Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)) / "map-overlays"


ZOOM_IN = "Наблизьте мапу, щоб побачити перешкоди"


class MapOverlaysRuntime(QObject):
    changed = Signal()
    _loaded = Signal()

    def __init__(
        self,
        cache_dir=None,
        look_path=None,
        fetcher=fetch_overpass,
        run_async=True,
        clock=time.time,
        weather_fetcher=fetch_weather,
    ):
        super().__init__()
        self._dir = Path(cache_dir) if cache_dir else None
        self._fetcher = fetcher
        self._run_async = run_async
        self._clock = clock
        self._settings = QSettings(look_path, QSettings.IniFormat) if look_path else None
        self._obstacles = False
        self._weather_on = {k: False for k in WEATHER_KINDS}
        self._weather_fetcher = weather_fetcher
        self._weather: list = []
        self._weather_view = None  # the view the numbers are for
        self._weather_at = None
        self._weather_text = ""
        self._weather_failed_at = None
        self._weather_busy = False
        self._load()
        self._cells: dict[tuple[int, int], list] = {}  # kept in memory: cell -> items
        self._wanted: list[tuple[int, int]] = []
        self._items: list = []
        self._text = ""
        self._failed_at = None
        self._busy = False
        self._lock = threading.Lock()
        self._worker = gui_offload.Worker("map-overlays")
        self._loaded.connect(self._refresh)

    # --- the switches -------------------------------------------------------------------
    def _load(self):
        if self._settings is None:
            return
        s = self._settings
        s.beginGroup("flightMapOverlays")
        self._obstacles = str(s.value("obstacles", False)).lower() in ("true", "1")
        for k in WEATHER_KINDS:
            self._weather_on[k] = str(s.value("weather_" + k, False)).lower() in ("true", "1")
        s.endGroup()

    def _save(self):
        if self._settings is not None:
            s = self._settings
            s.beginGroup("flightMapOverlays")
            s.setValue("obstacles", self._obstacles)
            for k in WEATHER_KINDS:
                s.setValue("weather_" + k, self._weather_on[k])
            s.endGroup()

    @Property(bool, notify=changed)
    def showObstacles(self):
        return self._obstacles

    @Slot(bool)
    def setShowObstacles(self, on):
        if bool(on) == self._obstacles:
            return
        self._obstacles = bool(on)
        self._save()
        if not self._obstacles:
            self._items = []
            self._text = ""
        self.changed.emit()
        if self._obstacles and self._last_view is not None:
            self.setView(*self._last_view)

    _last_view = None

    def weatherOn(self, kind):
        return self._weather_on.get(kind, False)

    @Property(bool, notify=changed)
    def showRain(self):
        return self._weather_on["rain"]

    @Property(bool, notify=changed)
    def showCloud(self):
        return self._weather_on["cloud"]

    @Property(bool, notify=changed)
    def showWind(self):
        return self._weather_on["wind"]

    @Slot(str, bool)
    def setWeather(self, kind, on):
        if kind not in WEATHER_KINDS or self._weather_on[kind] == bool(on):
            return
        self._weather_on[kind] = bool(on)
        self._save()
        if not self.anyWeather:
            self._weather, self._weather_view, self._weather_text = [], None, ""
        self.changed.emit()
        if self.anyWeather and self._last_view is not None:
            self._weather_ask(self._last_view)

    @Property(bool, notify=changed)
    def anyWeather(self):
        return any(self._weather_on.values())

    @Property("QVariantList", notify=changed)
    def weatherPoints(self):
        return self._weather if self.anyWeather else []

    @Property(str, notify=changed)
    def weatherText(self):
        return self._weather_text if self.anyWeather else ""

    def _weather_ask(self, view):
        """Numbers for this view: from memory while fresh and near, else asked in the background."""
        north, west, south, east, _zoom = view
        if not (-85 < south < north < 85) or east <= west:
            return
        now = self._clock()
        have = self._weather_view
        if have is not None and self._weather_at is not None and now - self._weather_at < WEATHER_KEEP_S:
            hn, hw, hs, he = have
            span_lat, span_lon = hn - hs, he - hw
            moved = max(
                abs((north + south) / 2 - (hn + hs) / 2) / span_lat,
                abs((west + east) / 2 - (hw + he) / 2) / span_lon,
                abs((north - south) / span_lat - 1),
            )
            if moved < WEATHER_MOVED:
                return
        if self._weather_failed_at is not None and now - self._weather_failed_at < FAIL_PAUSE_S:
            return
        if self._weather_at is not None and now - self._weather_at < WEATHER_MIN_GAP_S:
            return
        with self._lock:
            if self._weather_busy:
                return
            self._weather_busy = True
        points = weather_grid(north, west, south, east)
        box = (north, west, south, east)
        if self._run_async:
            self._worker.submit(lambda: self._weather_fetch(points, box))
        else:
            self._weather_fetch(points, box)

    def _weather_fetch(self, points, box):
        """Runs in the worker."""
        try:
            got = parse_weather(self._weather_fetcher(points))
            if not got:
                raise ValueError("no numbers")
            self._weather, self._weather_view, self._weather_at = got, box, self._clock()
            self._weather_text = ""
        except Exception:  # noqa: BLE001 - no network, a limit, a bad answer: the layer stays as it was
            self._weather_failed_at = self._clock()
            self._weather_text = "Немає зв’язку: погоду не завантажено"
        finally:
            with self._lock:
                self._weather_busy = False
            self._loaded.emit()

    @Property("QVariantList", notify=changed)
    def obstacleItems(self):
        return self._items if self._obstacles else []

    @Property(str, notify=changed)
    def obstacleText(self):
        """Why the layer is empty, when the station knows: no server answered, the map too wide."""
        return self._text if self._obstacles else ""

    # --- what the map window shows -----------------------------------------------------------
    @Slot(float, float, float, float, float)
    def setView(self, north, west, south, east, zoom):
        self._last_view = (north, west, south, east, zoom)
        if self.anyWeather:
            self._weather_ask(self._last_view)
        if not self._obstacles:
            return
        if zoom < MIN_ZOOM or not (-85 < south <= north < 85):
            self._wanted = []
            self._set_text(ZOOM_IN)
            self._set_items([])
            return
        cells = cells_in_view(north, west, south, east)
        if len(cells) > MAX_CELLS:
            self._wanted = []
            self._set_text(ZOOM_IN)
            self._set_items([])
            return
        self._wanted = cells
        if self._text == ZOOM_IN:
            self._set_text("")  # near enough now, whether the cells are kept or still on their way
        self._refresh()
        missing = [c for c in cells if c not in self._cells]
        if missing:
            self._ask(missing)

    def _set_text(self, text):
        if text != self._text:
            self._text = text
            self.changed.emit()

    def _set_items(self, items):
        if items != self._items:
            self._items = items
            self.changed.emit()

    def _refresh(self):
        if not self._obstacles:
            self.changed.emit()  # the weather's numbers may have come
            return
        items = []
        for c in self._wanted:
            items += self._cells.get(c, [])
        self._items = items[:MAX_ITEMS]
        self.changed.emit()

    # --- fetching, off the screen's thread ----------------------------------------------------------
    def _cache_path(self, cell):
        return self._dir / "obstacles" / f"{CELL_Z}_{cell[0]}_{cell[1]}.json" if self._dir else None

    def _read_cache(self, cell):
        path = self._cache_path(cell)
        try:
            if path is not None and self._clock() - path.stat().st_mtime < CELL_KEEP_S:
                return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        return None

    def _write_cache(self, cell, items):
        path = self._cache_path(cell)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(items), encoding="utf-8")
        except OSError:
            pass

    def _ask(self, cells):
        with self._lock:
            if self._busy:
                return
            self._busy = True
        if self._run_async:
            self._worker.submit(lambda: self._fetch(cells))
        else:
            self._fetch(cells)

    def _fetch(self, cells):
        """Runs in the worker: from the disk if kept, else from Overpass, one cell at a time."""
        failed = False
        try:
            for cell in cells:
                items = self._read_cache(cell)
                if items is None:
                    if self._failed_at is not None and self._clock() - self._failed_at < FAIL_PAUSE_S:
                        failed = True
                        break
                    try:
                        items = parse_obstacles(self._fetcher(obstacle_query(cell_box(CELL_Z, *cell))))
                    except Exception:  # noqa: BLE001 - no network, 429, a bad answer: the layer stays empty
                        self._failed_at = self._clock()
                        failed = True
                        break
                    self._write_cache(cell, items)
                    if self._run_async:
                        time.sleep(PAUSE_S)
                self._cells[cell] = items
        finally:
            with self._lock:
                self._busy = False
            self._text = "Сервер перешкод недоступний: перешкоди не завантажено" if failed else ""
            self._loaded.emit()
