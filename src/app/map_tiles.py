"""The satellite map kept on this PC, filled around the drone by itself.

A tiny map server runs on this PC only (127.0.0.1). The map asks it for tiles; it answers from
its own folder and, for a tile it does not have yet, fetches it once from Esri and keeps it.
While flying, the station also fetches ahead a small area around the drone (about 1-2 km in
detail, 15 km as an overview), so the map is there even if the PC's internet drops later. When
the drone moves elsewhere, the new area is added; tiles already kept are never fetched again.

Only what the pilot flies over is fetched, at a polite pace, the way a map viewer would load it
(no bulk download of whole regions). The folder is limited in size; the oldest tiles go first.

The map's look (owner 2026-12-10, the ⚙ of the «Мапа» tile): the base («Супутник» = Esri World Imagery or
«Схема» = Esri World Street Map), layers ticked one by one over it (Esri's own reference layers, transparent:
«Дороги», «Назви і кордони») and «Яскравість мапи» (the dimming, for night flights), the drone's trail (its length). Every layer goes through
the same server and folder; the look is kept in the map's own small file (flight-map.ini) and every open map
window follows it at once.
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import gui_offload
import thread_start
from PySide6.QtCore import Property, QObject, QSettings, QTimer, Signal, Slot
from json_store import write_bytes_atomic

ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/{service}/MapServer/tile/{{z}}/{{y}}/{{x}}"
IMAGERY = "imagery"
# key -> (Esri service, file type, Ukrainian name, hover hint, is a base). Esri's basemaps and reference layers:
# free to use with Esri's attribution (shown on the map), the same terms as the imagery the map always used.
SOURCES = {
    IMAGERY: ("World_Imagery", "jpg", "Супутник", "Знімки з супутника й літаків (Esri World Imagery).", True),
    "streets": (
        "World_Street_Map",
        "jpg",
        "Схема",
        "Звичайна мапа: вулиці, дороги, назви, ліси й річки (Esri World Street Map).",
        True,
    ),
    "roads": (
        "Reference/World_Transportation",
        "png",
        "Дороги",
        "Дороги й залізниці з їхніми номерами поверх мапи (Esri World Transportation).",
        False,
    ),
    "places": (
        "Reference/World_Boundaries_and_Places",
        "png",
        "Назви і кордони",
        "Назви міст і сіл, кордони країн та областей поверх мапи (Esri World Boundaries and Places: назви й"
        " кордони в Esri — один шар).",
        False,
    ),
}
BASES = [k for k, v in SOURCES.items() if v[4]]
LAYERS = [k for k, v in SOURCES.items() if not v[4]]
CREDIT = {
    IMAGERY: "© Esri, Maxar, Earthstar Geographics",
    "streets": "© Esri, HERE, Garmin, USGS, © OpenStreetMap contributors",
}
LAYERS_CREDIT = "HERE, Garmin, © OpenStreetMap contributors"
DIM_MAX = 70  # the most the map is dimmed, %: it stays readable
BRIGHTNESS_MIN = 100 - DIM_MAX  # «Яскравість мапи», %: 100 = as Esri draws it (owner 2026-12-21; it was «Затемнення»)
TRAIL_MINUTES = (2, 10, 0)  # «Слід дрона»: the last 2 min, the last 10 min, the whole flight (0)
TRAIL_DEFAULT_MINUTES = 10
# Where Esri has no picture this detailed (often past level 18 in Ukraine, everywhere at sea) it answers a grey
# «Map data not yet available» tile (the same bytes for the imagery and the street map). Never shown, never kept
# (owner 2026-12-10): a coarser tile enlarged instead, and the map is not zoomed deeper than the pictures go.
PLACEHOLDER_SHA256 = {"9eafd300d61393184a4abc1d458564cfd1cd9b6f9c4e9c74687045c0a0e5b858"}
PLACEHOLDER_MAX_BYTES = 6000
EMPTY_KEEP_S = 30 * 24 * 3600  # «no picture here» is asked again after a month (Esri adds imagery)
DEEPEST = 19  # the map's own deepest level
AREA_Z = 10  # how deep the pictures go is noted per area of this level (≈ 30 km)
OVERZOOM_LEVELS = 5
SOURCE = ESRI.format(service=SOURCES[IMAGERY][0])
AGENT = "FPV-Uhyliant-ground-station"
MAX_TILE_BYTES = 2 * 1024 * 1024
MAX_STORE_BYTES = 1500 * 1024 * 1024
# (zoom, radius in km) fetched ahead around the drone: a wide overview, then ever finer detail nearer.
AHEAD = ((10, 15.0), (12, 6.0), (13, 4.0), (14, 3.0), (15, 2.0), (16, 1.5), (17, 1.0))
OFFLINE_AFTER = 3  # this many tiles in a row not reached = no internet (one slow answer is not)
MOVED_KM = 1.0  # a new area is added once the drone is this far from the last one
PACE_S = 0.12  # between fetched tiles, about eight a second at most
VIEW_MAX_TILES = 400  # what one map window can show at once, with room to spare
_PATH = re.compile(r"^/tile/(?:([a-z]{1,12})/)?(\d{1,2})/(\d{1,7})/(\d{1,7})$")


def tile_xy(lat: float, lon: float, z: int) -> tuple[float, float]:
    n = 2**z
    lat = max(-85.0511, min(85.0511, lat))
    x = (lon + 180.0) / 360.0 * n
    y = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    return x, y


def tiles_around(lat: float, lon: float, ahead=AHEAD) -> list[tuple[int, int, int]]:
    """(z, x, y) of the tiles within each level's radius of the point, coarse levels first."""
    out = []
    for z, radius_km in ahead:
        n = 2**z
        cx, cy = tile_xy(lat, lon, z)
        tile_km = 40075.0 * math.cos(math.radians(lat)) / n
        r = max(1, math.ceil(radius_km / max(tile_km, 1e-6)))
        for x in range(int(cx) - r, int(cx) + r + 1):
            for y in range(int(cy) - r, int(cy) + r + 1):
                if 0 <= y < n and math.hypot(x + 0.5 - cx, y + 0.5 - cy) <= r + 0.5:
                    out.append((z, x % n, y))
    return out


def tiles_in_box(north: float, west: float, south: float, east: float, z: int) -> list[tuple[int, int, int]]:
    """(z, x, y) of the tiles that cover the box (what the map window shows)."""
    n = 2**z
    x0, y0 = tile_xy(north, west, z)
    x1, y1 = tile_xy(south, east, z)
    xs = range(int(x0), int(x1) + 1) if x1 >= x0 else list(range(int(x0), n)) + list(range(0, int(x1) + 1))
    return [(z, x % n, y) for x in xs for y in range(max(0, int(y0)), min(n - 1, int(y1)) + 1)]


def is_placeholder(data: bytes | None) -> bool:
    """Esri's grey «Map data not yet available» tile: its known bytes, or a small, almost all light-grey JPEG."""
    if not data or len(data) > PLACEHOLDER_MAX_BYTES or data[:2] != b"\xff\xd8":
        return False
    if hashlib.sha256(data).hexdigest() in PLACEHOLDER_SHA256:
        return True
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QImage

    image = QImage.fromData(QByteArray(data))
    if image.isNull() or image.width() < 64:
        return False
    grey = total = 0
    step = max(1, image.width() // 64)
    for x in range(0, image.width(), step):
        for y in range(0, image.height(), step):
            c = image.pixelColor(x, y)
            total += 1
            r, g, b = c.red(), c.green(), c.blue()
            if 196 <= r <= 214 and abs(r - g) <= 4 and abs(g - b) <= 4:
                grey += 1
    return grey >= 0.9 * total


def overzoom(store, z: int, x: int, y: int, levels=OVERZOOM_LEVELS, fetcher=None) -> bytes | None:
    """Where the imagery has no tile this detailed, a part of a coarser tile, enlarged (fetched when not kept)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, Qt
    from PySide6.QtGui import QImage

    for up in range(1, levels + 1):
        if z - up < 0:
            break
        zz, xx, yy = z - up, x >> up, y >> up
        data = store.get_or_fetch(zz, xx, yy, fetcher) if fetcher is not None else store.read(zz, xx, yy)
        if data is None:
            continue
        image = QImage.fromData(QByteArray(data))
        if image.isNull():
            continue
        part = image.width() >> up
        if part < 8:
            break
        crop = image.copy(QRect((x % (1 << up)) * part, (y % (1 << up)) * part, part, part))
        big = crop.scaled(image.width(), image.height(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        out = QByteArray()
        buffer = QBuffer(out)
        buffer.open(QIODevice.WriteOnly)
        if store.ext == "png":  # a layer over the map keeps its see-through parts
            big.save(buffer, "PNG")
        else:
            big.save(buffer, "JPG", 85)
        return bytes(out)
    return None


def distance_km(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def source_url(key: str) -> str:
    return ESRI.format(service=SOURCES[key][0])


def fetch_tile(z: int, x: int, y: int, source=IMAGERY, timeout=10.0) -> bytes:
    url = source_url(source).format(z=z, x=x, y=y)
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as response:  # fixed https host
        kind = response.headers.get("Content-Type", "")
        data = response.read(MAX_TILE_BYTES + 1)
    if not kind.startswith("image/") or not data or len(data) > MAX_TILE_BYTES:
        raise ValueError("not a map tile")
    return data


class TileStore:
    """Tiles as files: <root>/<z>/<x>/<y>.jpg, written whole or not at all.

    The imagery is at the top of the folder (as always); every other source in layers/<key>, inside it, so
    one limit covers them all.
    """

    def __init__(self, root: Path, limit=MAX_STORE_BYTES, source=IMAGERY, on_empty=None, on_answer=None):
        self._on_answer = on_answer  # (True: the server answered / False: not reached, (z, x, y))
        self.source = source
        self.on_empty = on_empty  # (z, x, y): Esri has no picture there
        self.ext = SOURCES[source][1]
        self.top = Path(root)
        self.root = self.top if source == IMAGERY else self.top / "layers" / source
        self.limit = limit
        self._lock = threading.Lock()

    def path(self, z, x, y) -> Path:
        return self.root / str(int(z)) / str(int(x)) / f"{int(y)}.{self.ext}"

    def _files(self):
        for pattern in ("*.jpg", "*.png"):
            yield from self.top.rglob(pattern)

    def empty_path(self, z, x, y) -> Path:
        return self.root / str(int(z)) / str(int(x)) / f"{int(y)}.none"

    def known_empty(self, z, x, y) -> bool:
        """Esri said lately it has no picture here (a placeholder came): not asked again for a month."""
        try:
            return time.time() - self.empty_path(z, x, y).stat().st_mtime < EMPTY_KEEP_S
        except OSError:
            return False

    def has(self, z, x, y) -> bool:
        """Kept, or known to have no picture: nothing to fetch."""
        return self.path(z, x, y).is_file() or self.known_empty(z, x, y)

    def read(self, z, x, y) -> bytes | None:
        try:
            data = self.path(z, x, y).read_bytes()
        except OSError:
            return None
        if is_placeholder(data):  # kept by an older station
            self._mark_empty(z, x, y)
            return None
        return data

    def _mark_empty(self, z, x, y):
        try:
            self.path(z, x, y).unlink(missing_ok=True)
            mark = self.empty_path(z, x, y)
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.write_bytes(b"")
        except OSError:
            pass
        if self.on_empty is not None:
            self.on_empty(z, x, y)

    def clean(self) -> int:
        """Placeholders kept by an older station: removed (the folder's small JPEGs only are looked at)."""
        removed = 0
        for file in list(self.root.glob("*/*/*.jpg")) if self.ext == "jpg" else []:
            try:
                if file.stat().st_size <= PLACEHOLDER_MAX_BYTES and is_placeholder(file.read_bytes()):
                    z, x = int(file.parent.parent.name), int(file.parent.name)
                    self._mark_empty(z, x, int(file.stem))
                    removed += 1
            except (OSError, ValueError):
                pass
        return removed

    def write(self, z, x, y, data: bytes):
        path = self.path(z, x, y)
        write_bytes_atomic(path, data, tmp=path.with_suffix(f".{threading.get_ident()}.tmp"))

    def stats(self) -> tuple[int, int]:
        count = size = 0
        for file in self._files():
            try:
                size += file.stat().st_size
                count += 1
            except OSError:
                pass
        return count, size

    def prune(self):
        """Keep the folder under its limit: the tiles not used for the longest go first."""
        with self._lock:
            files = []
            for file in self._files():
                try:
                    st = file.stat()
                except OSError:
                    continue
                files.append((st.st_atime, st.st_size, file))
            total = sum(f[1] for f in files)
            for _atime, size, file in sorted(files):
                if total <= self.limit:
                    break
                try:
                    file.unlink()
                    total -= size
                except OSError:
                    pass

    def _answered(self, ok, tile):
        if self._on_answer:
            self._on_answer(ok, tile)

    def get_or_fetch(self, z, x, y, fetcher=fetch_tile) -> bytes | None:
        data = self.read(z, x, y)
        if data is not None:
            return data
        if self.known_empty(z, x, y):
            return None
        try:
            data = fetcher(z, x, y) if self.source == IMAGERY else fetcher(z, x, y, source=self.source)
        except Exception as error:
            # An answer that is no picture (404, not an image) is still an answer: the internet is there.
            self._answered(isinstance(error, (urllib.error.HTTPError, ValueError)), (z, x, y))
            return None
        self._answered(True, (z, x, y))
        if is_placeholder(data):
            self._mark_empty(z, x, y)
            return None
        try:
            self.write(z, x, y, data)
        except OSError:
            pass
        return data


def make_server(store, fetcher=fetch_tile) -> ThreadingHTTPServer:
    """The map server, on this PC only (127.0.0.1, a free port). Answers /tile/[<layer>/]<z>/<y>/<x> only.

    ``store`` is one TileStore (the imagery only) or {key: TileStore} for every source.
    """
    stores = store if isinstance(store, dict) else {IMAGERY: store}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the http.server name
            match = _PATH.match(self.path.split("?", 1)[0])
            if not match:
                self.send_error(404)
                return
            key, z, y, x = match.groups()
            z, y, x = int(z), int(y), int(x)
            tiles = stores.get(key or IMAGERY)
            if tiles is None or key == IMAGERY or z > 22 or x >= 2**z or y >= 2**z:
                self.send_error(404)
                return
            data = tiles.get_or_fetch(z, x, y, fetcher)
            if data is None and tiles.known_empty(z, x, y):
                # Esri has no picture this detailed: a coarser one enlarged, never its grey placeholder.
                data = overzoom(tiles, z, x, y, fetcher=fetcher)
            elif data is None:
                # Not kept on disk: the real tile is fetched next time it is online.
                data = overzoom(tiles, z, x, y)
            if data is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/png" if tiles.ext == "png" else "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    return server


def clean_qt_cache(folder) -> int:
    """Qt's own tile cache (map-cache): placeholders an older station showed and Qt kept, removed."""
    removed = 0
    try:
        files = [f for f in Path(folder).rglob("*") if f.is_file()]
    except OSError:
        return 0
    for file in files:
        try:
            if file.stat().st_size <= PLACEHOLDER_MAX_BYTES and is_placeholder(file.read_bytes()):
                file.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def default_look_path() -> str:
    """The map's own small file, the one FlightMap.qml keeps «курс угорі» and «дім» in."""
    from PySide6.QtCore import QStandardPaths

    return QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation) + "/flight-map.ini"


class MapTilesRuntime(QObject):
    changed = Signal()
    lookChanged = Signal()
    detailChanged = Signal()
    _progress = Signal(int, int)
    _found = Signal(object)  # tiles not kept yet, found in the check thread
    _emptySeen = Signal()
    offlineChanged = Signal()
    _offlineSeen = Signal(bool)  # from the threads that fetch

    def __init__(
        self,
        root: Path,
        telemetry,
        fetcher=fetch_tile,
        serve=True,
        run_async=True,
        interval_ms=10000,
        fallback=None,
        look_path=None,
        qt_cache=None,
        overlays_fetcher=None,
    ):
        super().__init__()
        self._fallback = fallback  # () -> {lat, lon} when the flight controller has no GPS (Starlink)
        # Where Esri has no picture: (source, area x, area y at level AREA_Z) -> the shallowest such level.
        self._empty_lock = threading.Lock()
        self._empty: dict[tuple[str, int, int], int] = {}
        self._view = None  # (lat, lon) the map window looks at
        self._detail = DEEPEST
        self._emptySeen.connect(self._update_detail)
        self._stores = {
            key: TileStore(
                root,
                source=key,
                on_empty=(lambda z, x, y, k=key: self._note_empty(k, z, x, y)),
                on_answer=(lambda ok, tile, k=key: self._note_answer(ok, (k, *tile))),
            )
            for key in SOURCES
        }
        # No internet: the map says why it is dark (audit 2.1.52: an empty square without a word).
        self._offline = False
        self._fails = 0  # tiles in a row the map server was not reached for
        self._failed_tile = None
        self._probing = False
        self._offlineSeen.connect(self._set_offline)
        self._store = self._stores[IMAGERY]
        # The look: kept in the map's own ini file (group flightMapLook); none = only for this run (checks).
        self._settings = QSettings(look_path, QSettings.IniFormat) if look_path else None
        self._base, self._layers, self._dim = IMAGERY, [], 0
        self._trail, self._trail_minutes = True, TRAIL_DEFAULT_MINUTES
        self._load_look()
        # What the internet adds over the map (obstacles, weather): its own switches and fetching (map_overlays.py).
        from map_overlays import MapOverlaysRuntime

        extra = {"fetcher": overlays_fetcher} if overlays_fetcher else {}
        self._overlays = MapOverlaysRuntime(Path(root) / "overlays", look_path, run_async=run_async, **extra)
        self._telemetry = telemetry
        self._fetcher = fetcher
        self._run_async = run_async
        self._server = None
        self._area = None
        self._queue: list[tuple[str, int, int, int]] = []
        self._done = 0
        self._total = 0
        self._taken = 0  # tiles the worker has taken from the queue in this run (the screen hears of them later)
        self._busy = False
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._progress.connect(self._apply_progress)
        self._found.connect(self._enqueue)
        self._check_worker = gui_offload.Worker("map-check")
        if serve:
            try:
                self._server = make_server(self._stores, fetcher)
                threading.Thread(target=self._server.serve_forever, name="map-tiles", daemon=True).start()
            except OSError:
                self._server = None
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.check)
        if serve:  # placeholders an older station kept: gone before the map needs them
            threading.Thread(target=self._clean, args=(qt_cache,), name="map-clean", daemon=True).start()

    def _clean(self, qt_cache):
        for store in self._stores.values():
            store.clean()
        if qt_cache:
            clean_qt_cache(qt_cache)

    # --- is there an internet to take the pictures from ----------------------------------
    def _note_answer(self, ok, tile):
        """From the fetching threads: OFFLINE_AFTER failures in a row = no internet, one answer = it is back."""
        with self._empty_lock:
            before = self._fails >= OFFLINE_AFTER
            self._fails = 0 if ok else self._fails + 1
            now = self._fails >= OFFLINE_AFTER
            if not ok:
                self._failed_tile = tile
        if now != before:
            self._offlineSeen.emit(now)

    def _set_offline(self, offline):
        if offline != self._offline:
            self._offline = offline
            self.offlineChanged.emit()

    @Property(bool, notify=offlineChanged)
    def offline(self):
        return self._offline

    def _probe(self):
        """One tile asked again while there is no internet, so that the note goes when it is back."""
        key, *tile = self._failed_tile
        try:
            self._stores[key].get_or_fetch(*tile, fetcher=self._fetcher)
        finally:
            self._probing = False

    # --- how deep the pictures go where the map looks ------------------------------------
    def _note_empty(self, key, z, x, y):
        if z <= AREA_Z:
            area = (key, x, y)
        else:
            area = (key, x >> (z - AREA_Z), y >> (z - AREA_Z))
        with self._empty_lock:
            if z >= self._empty.get(area, 99):
                return
            self._empty[area] = z
        self._emptySeen.emit()

    def _update_detail(self):
        detail = DEEPEST
        if self._view is not None:
            x, y = tile_xy(*self._view, AREA_Z)
            with self._empty_lock:
                z = self._empty.get((self._base, int(x), int(y)))
            if z is not None:
                detail = max(1, min(DEEPEST, z - 1))
        if detail != self._detail:
            self._detail = detail
            self.detailChanged.emit()

    @Property(int, notify=detailChanged)
    def detailZoom(self):
        """The deepest level with a real picture where the map looks (the map is never zoomed deeper)."""
        return self._detail

    # --- what QML shows -----------------------------------------------------------
    @Property(str, constant=True)
    def url(self):
        """The tile address for the map; Esri directly if the local server could not start."""
        return self._url(IMAGERY)

    def _url(self, key):
        if self._server is None:
            return source_url(key).replace("{z}", "%z").replace("{y}", "%y").replace("{x}", "%x")
        part = "" if key == IMAGERY else key + "/"
        return f"http://127.0.0.1:{self._server.server_address[1]}/tile/{part}%z/%y/%x"

    # --- the map's look (the ⚙ of the «Мапа» tile) --------------------------------------
    def _choice(self, key):
        service, ext, name, hint, _base = SOURCES[key]
        # «cache» = Qt's own folder for this source, inside mapTilesDir (the imagery keeps the folder itself).
        return {"key": key, "name": name, "hint": hint, "url": self._url(key), "cache": "" if key == IMAGERY else key}

    @Property("QVariantList", constant=True)
    def baseChoices(self):
        return [self._choice(k) for k in BASES]

    @Property("QVariantList", constant=True)
    def layerChoices(self):
        return [self._choice(k) for k in LAYERS]

    @Property(str, notify=lookChanged)
    def baseMap(self):
        return self._base

    @Property("QVariantList", notify=lookChanged)
    def layers(self):
        return list(self._layers)

    @Property(int, notify=lookChanged)
    def dim(self):
        return self._dim

    @Property(QObject, constant=True)
    def overlays(self):
        return self._overlays

    @Property(int, notify=lookChanged)
    def brightness(self):
        """«Яскравість мапи», %: the other side of the dimming (45 % dimmed = 55 % bright)."""
        return 100 - self._dim

    @Property(bool, notify=lookChanged)
    def showTrail(self):
        return self._trail

    @Property(int, notify=lookChanged)
    def trailMinutes(self):
        """How much of the trail is drawn: the last N minutes, 0 = the whole flight."""
        return self._trail_minutes

    @Property(str, notify=lookChanged)
    def credit(self):
        text = CREDIT[self._base]
        return text + ", " + LAYERS_CREDIT if self._layers and self._base == IMAGERY else text

    @Slot(str)
    def setBaseMap(self, key):
        if key in BASES and key != self._base:
            self._base = key
            self._look_changed()
            self._update_detail()

    @Slot(str, bool)
    def setLayer(self, key, on):
        if key not in LAYERS or (key in self._layers) == bool(on):
            return
        wanted = set(self._layers) ^ {key}
        self._layers = [k for k in LAYERS if k in wanted]  # always drawn in the same order
        self._look_changed()

    @Slot(int)
    def setBrightness(self, percent):
        try:
            value = int(percent)
        except (TypeError, ValueError):
            return
        self.setDim(100 - value)

    @Slot(bool)
    def setShowTrail(self, on):
        if bool(on) != self._trail:
            self._trail = bool(on)
            self._look_changed()

    @Slot(int)
    def setTrailMinutes(self, minutes):
        try:
            value = int(minutes)
        except (TypeError, ValueError):
            return
        if value in TRAIL_MINUTES and value != self._trail_minutes:
            self._trail_minutes = value
            self._look_changed()

    @Slot(int)
    def setDim(self, percent):
        try:
            value = max(0, min(DIM_MAX, int(percent)))
        except (TypeError, ValueError):
            return
        if value != self._dim:
            self._dim = value
            self._look_changed()

    def _load_look(self):
        if self._settings is None:
            return
        s = self._settings
        s.beginGroup("flightMapLook")
        base = str(s.value("base", IMAGERY) or IMAGERY)
        layers = s.value("layers", "") or ""
        dim = s.value("dim", 0)
        bright = s.value("brightness", None)
        trail = s.value("showTrail", True)
        minutes = s.value("trailMinutes", TRAIL_DEFAULT_MINUTES)
        s.endGroup()
        if (
            bright is not None
        ):  # the new key wins; an older station kept only «dim» (the same look, the other way round)
            try:
                dim = 100 - int(bright)
            except (TypeError, ValueError):
                pass
        self._trail = str(trail).lower() not in ("false", "0")
        try:
            self._trail_minutes = int(minutes) if int(minutes) in TRAIL_MINUTES else TRAIL_DEFAULT_MINUTES
        except (TypeError, ValueError):
            self._trail_minutes = TRAIL_DEFAULT_MINUTES
        self._base = base if base in BASES else IMAGERY
        names = layers if isinstance(layers, list) else str(layers).split(",")
        self._layers = [k for k in LAYERS if k in names]
        try:
            self._dim = max(0, min(DIM_MAX, int(dim)))
        except (TypeError, ValueError):
            self._dim = 0

    def _look_changed(self):
        if self._settings is not None:
            s = self._settings
            s.beginGroup("flightMapLook")
            s.setValue("base", self._base)
            s.setValue("layers", ",".join(self._layers))
            s.setValue("dim", self._dim)  # kept too: an older station reads it
            s.setValue("brightness", 100 - self._dim)
            s.setValue("showTrail", self._trail)
            s.setValue("trailMinutes", self._trail_minutes)
            s.endGroup()  # written to disk by QSettings itself (no sync() on every step of the dim slider)
        self.lookChanged.emit()
        if self._area is not None:  # a layer just ticked is kept around the drone too (looked up off the screen thread)
            self._enqueue_missing(tiles_around(*self._area))

    def _shown(self):
        """The sources the map draws now: what is fetched ahead."""
        return [self._base] + list(self._layers)

    @Property(bool, notify=changed)
    def downloading(self):
        return self._busy

    @Property(str, notify=changed)
    def text(self):
        if self._busy:
            return f"Мапа навколо дрона: {self._done} з {self._total}"
        return "Мапа навколо дрона збережена" if self._area else ""

    # --- around the drone ---------------------------------------------------------------
    @Slot(bool)
    def setActive(self, active):
        if active:
            self._timer.start()
            self.check()
        else:
            self._timer.stop()

    def _position(self):
        t = getattr(self._telemetry, "telemetry", {}) or {}
        try:
            if t.get("gpsFix") is not None and float(t.get("gpsFix")) < 2:
                raise ValueError("no GPS fix: its numbers are not a place")
            lat, lon = float(t.get("latitude")), float(t.get("longitude"))
        except (TypeError, ValueError):
            spare = (self._fallback() if self._fallback else None) or {}
            try:
                lat, lon = float(spare.get("lat")), float(spare.get("lon"))
            except (TypeError, ValueError):
                return None
        return (lat, lon) if -85 < lat < 85 and -180 <= lon <= 180 and (lat or lon) else None

    @Slot()
    def check(self):
        if self._offline and not self._busy and not self._probing:
            self._probing = True
            if self._run_async:
                self._check_worker.submit(self._probe)
            else:
                self._probe()
        where = self._position()
        if where is None or (self._area is not None and distance_km(where, self._area) < MOVED_KM):
            return
        self._area = where
        self._enqueue_missing(tiles_around(*where))
        self.changed.emit()

    def _missing(self, tiles, keys=None):
        """(source, z, x, y) of the tiles not kept yet, for every source the map draws."""
        out = []
        for key in self._shown() if keys is None else keys:
            store = self._stores[key]
            out += [(key, *t) for t in tiles if not store.has(*t)]
        return out

    def _enqueue_missing(self, tiles):
        """Which of these tiles are not kept yet is looked up on disk (hundreds of file checks: up to several hundred
        ms on a cold disk) in a thread of its own, then queued; the screen's thread never waits for it (audit after
        the bench run 2026-12-10)."""
        keys = list(self._shown())
        tiles = list(tiles)
        if not tiles or not keys:
            return
        if not self._run_async:
            self._enqueue(self._missing(tiles, keys))
            return
        self._check_worker.submit(lambda: self._found.emit(self._missing(tiles, keys)))

    @Slot(float, float)
    def prefetchAround(self, lat, lon):
        """A point the pilot typed: the same area as around the drone, first in the queue."""
        if not (-85 < lat < 85 and -180 <= lon <= 180):
            return
        self._enqueue_missing(tiles_around(lat, lon))

    @Slot(float, float, float, float, float)
    def prefetchView(self, north, west, south, east, zoom):
        """What the map window shows, and one level closer, so zooming in is already there."""
        try:
            z = max(0, min(19, int(zoom)))
        except (TypeError, ValueError):
            return
        if not (-90 <= south <= north <= 90):
            return
        self._view = ((north + south) / 2, (west + east) / 2)
        self._overlays.setView(north, west, south, east, zoom)
        self._update_detail()
        wanted = []
        for level in sorted({z, min(19, z + 1)}):
            tiles = tiles_in_box(north, west, south, east, level)
            if len(tiles) > VIEW_MAX_TILES:
                break
            wanted += tiles
        self._enqueue_missing(wanted)

    def _enqueue(self, missing):
        with self._lock:
            first = set(missing)
            self._queue = missing + [t for t in self._queue if t not in first]
            if not self._busy:
                self._done = self._taken = 0
            # From what the worker really took, not from what the screen has heard of («3 з 2», bench 2.1.44).
            self._total = self._taken + len(self._queue)
        if self._queue and not self._busy:
            self._busy = True
            self.changed.emit()
            self._run(self._work)

    def _run(self, work):
        if self._run_async:
            thread_start.start(threading.Thread(target=work, name="map-ahead", daemon=True))
        else:
            work()

    def _work(self):
        done = 0
        while not self._stop.is_set():
            with self._lock:
                if not self._queue:
                    break
                key, *tile = self._queue.pop(0)
                self._taken += 1
            store = self._stores[key]
            if not store.has(*tile):
                store.get_or_fetch(*tile, fetcher=self._fetcher)
                if self._run_async:
                    time.sleep(PACE_S)
            done += 1
            with self._lock:  # more may have been asked for meanwhile
                total = self._taken + len(self._queue)
            self._progress.emit(done, total)
        self._store.prune()
        self._progress.emit(-1, 0)

    def _apply_progress(self, done, total):
        if done < 0:
            self._busy = False
        else:
            self._done, self._total = done, total
        self.changed.emit()

    def shutdown(self):
        self._stop.set()
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
