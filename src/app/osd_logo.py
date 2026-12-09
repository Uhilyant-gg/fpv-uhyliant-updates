"""The station's logo over the video (owner 2026-12-09): one picture (PNG with transparency or SVG) the pilot adds;
the station keeps its own copy, puts it in a free corner by itself (dragged only while the OSD is arranged), its
size (share of the frame width) and opacity, and where it shows: on the screen / in the flight recording / in the
broadcast (default: recording + broadcast, not the screen).

Stored for the station (not per camera) in ACCOUNT_DATA/osd-logo.json, the picture inside it (base64), so
«Перенесення даних» carries it like any other settings file (station_backup.SERVER_FILES). The picture QML shows is
a PNG made from it (an SVG drawn once, so no SVG plugin is needed to show it).
"""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

import json_store

FILE = "osd-logo.json"
MAX_BYTES = 1536 * 1024  # the picture as chosen; base64 in the JSON stays well under a copy's 4 MB per file
MAX_SIDE = 4096
SVG_WIDTH = 1024  # an SVG is drawn this wide (its own shape kept)
SIZE_MIN, SIZE_MAX, SIZE_DEFAULT = 0.03, 0.4, 0.10  # share of the frame width
OPACITY_MIN, OPACITY_MAX, OPACITY_DEFAULT = 0.1, 1.0, 0.8
SHOW_DEFAULT = {"screen": False, "recording": True, "broadcast": True}


def _clamp(value, low, high, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:
        return default
    return round(max(low, min(high, number)), 3)


def picture_from_bytes(data: bytes, kind: str):
    """A QImage of the logo (ARGB, transparency kept) or None when it is no PNG / SVG the station can show."""
    from PySide6.QtCore import QByteArray, Qt
    from PySide6.QtGui import QImage, QPainter

    if not data or len(data) > MAX_BYTES:
        return None
    if kind == "svg":
        from PySide6.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(QByteArray(data))
        if not renderer.isValid():
            return None
        size = renderer.defaultSize()
        if size.width() <= 0 or size.height() <= 0:
            return None
        height = max(1, round(SVG_WIDTH * size.height() / size.width()))
        if height > MAX_SIDE:
            return None
        image = QImage(SVG_WIDTH, height, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        try:
            renderer.render(painter)
        finally:
            painter.end()
        return image
    image = QImage.fromData(QByteArray(data), "PNG")
    if image.isNull() or image.width() > MAX_SIDE or image.height() > MAX_SIDE:
        return None
    return image.convertToFormat(QImage.Format_ARGB32_Premultiplied)


def kind_of(name: str, data: bytes) -> str:
    """«png» / «svg» by the file's own bytes (its name only as a hint), «» when neither."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    head = data[:2048].lstrip().lower()
    if head.startswith(b"<?xml") or head.startswith(b"<svg") or b"<svg" in head:
        return "svg"
    return "svg" if str(name).lower().endswith(".svg") and b"<svg" in data[:65536].lower() else ""


class OsdLogo(QObject):
    changed = Signal()

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        self._folder = Path(folder)
        self._path = self._folder / FILE
        self._data = None  # {"kind", "data", "hash"}
        self._size = SIZE_DEFAULT
        self._opacity = OPACITY_DEFAULT
        self._position = None  # [x %, y %] of the top-left corner, or None: a free corner
        self._show = dict(SHOW_DEFAULT)
        self._width = self._height = 0
        self._message = ""
        self._load()

    # ------------------------------------------------------------ store

    def _load(self):
        try:
            stored = json_store.read_json(self._path)
        except Exception:  # noqa: BLE001 - a damaged file: no logo, never a crash
            stored = None
        if not isinstance(stored, dict):
            return
        self._size = _clamp(stored.get("size"), SIZE_MIN, SIZE_MAX, SIZE_DEFAULT)
        self._opacity = _clamp(stored.get("opacity"), OPACITY_MIN, OPACITY_MAX, OPACITY_DEFAULT)
        position = stored.get("position")
        if isinstance(position, list) and len(position) == 2:
            x, y = (_clamp(v, 0, 100, None) for v in position)
            self._position = [x, y] if x is not None and y is not None else None
        show = stored.get("show")
        if isinstance(show, dict):
            for key in SHOW_DEFAULT:
                if isinstance(show.get(key), bool):
                    self._show[key] = show[key]
        kind, encoded = stored.get("kind"), stored.get("data")
        if kind in ("png", "svg") and isinstance(encoded, str):
            try:
                raw = base64.b64decode(encoded, validate=True)
            except ValueError:
                return
            if self._make_picture(raw, kind):
                self._data = {"kind": kind, "data": encoded, "hash": hashlib.sha256(raw).hexdigest()[:12]}

    def _save(self):
        value = {
            "v": 1,
            "size": self._size,
            "opacity": self._opacity,
            "position": self._position,
            "show": dict(self._show),
        }
        if self._data:
            value.update(kind=self._data["kind"], data=self._data["data"])
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            json_store.write_json_atomic(self._path, value)
        except OSError:
            self._message = "Не вдалося зберегти логотип. Перевірте місце на диску."

    def _picture_path(self, digest):
        return self._folder / f"osd-logo-{digest}.png"

    def _make_picture(self, raw, kind):
        """The PNG QML shows (named by the picture's hash, so a new logo is never an old cached one)."""
        image = picture_from_bytes(raw, kind)
        if image is None:
            return False
        digest = hashlib.sha256(raw).hexdigest()[:12]
        path = self._picture_path(digest)
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        if not path.exists() and not image.save(str(path), "PNG"):
            return False
        for old in self._folder.glob("osd-logo-*.png"):
            if old != path:
                try:
                    old.unlink()
                except OSError:
                    pass
        self._width, self._height = image.width(), image.height()
        return True

    # ------------------------------------------------------------ QML

    @Property(bool, notify=changed)
    def present(self):
        return self._data is not None

    @Property(str, notify=changed)
    def source(self):
        if not self._data:
            return ""
        return QUrl.fromLocalFile(str(self._picture_path(self._data["hash"]))).toString()

    @Property(float, notify=changed)
    def aspect(self):
        """Height ÷ width of the picture."""
        return self._height / self._width if self._width else 1.0

    @Property(float, notify=changed)
    def size(self):
        return self._size

    @Property(float, notify=changed)
    def opacity(self):
        return self._opacity

    @Property("QVariant", notify=changed)
    def position(self):
        return list(self._position) if self._position else None

    @Property(bool, notify=changed)
    def onScreen(self):
        return self._show["screen"]

    @Property(bool, notify=changed)
    def inRecording(self):
        return self._show["recording"]

    @Property(bool, notify=changed)
    def inBroadcast(self):
        return self._show["broadcast"]

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Slot("QVariant", result=bool)
    def choose(self, url):
        """Take a picture the pilot chose (a file URL or path): checked, kept as the station's own copy."""
        path = Path(QUrl(str(url)).toLocalFile() or str(url)) if not isinstance(url, QUrl) else Path(url.toLocalFile())
        self._message = ""
        try:
            if path.stat().st_size > MAX_BYTES:
                self._message = "Файл завеликий: логотип має бути до 1,5 МБ."
                self.changed.emit()
                return False
            raw = path.read_bytes()
        except OSError:
            self._message = "Не вдалося прочитати файл."
            self.changed.emit()
            return False
        kind = kind_of(path.name, raw)
        if not kind or not self._make_picture(raw, kind):
            self._message = "Це не PNG і не SVG, або картинка завелика (до 4096 точок)."
            self.changed.emit()
            return False
        self._data = {
            "kind": kind,
            "data": base64.b64encode(raw).decode("ascii"),
            "hash": hashlib.sha256(raw).hexdigest()[:12],
        }
        self._position = None  # a new picture: a free corner again
        self._save()
        self.changed.emit()
        return True

    @Slot()
    def remove(self):
        self._data = None
        self._message = ""
        for old in self._folder.glob("osd-logo-*.png"):
            try:
                old.unlink()
            except OSError:
                pass
        self._save()
        self.changed.emit()

    @Slot(float)
    def setSize(self, value):
        self._size = _clamp(value, SIZE_MIN, SIZE_MAX, self._size)
        self._save()
        self.changed.emit()

    @Slot(float)
    def setOpacity(self, value):
        self._opacity = _clamp(value, OPACITY_MIN, OPACITY_MAX, self._opacity)
        self._save()
        self.changed.emit()

    @Slot(float, float)
    def setPosition(self, x, y):
        self._position = [_clamp(x, 0, 100, 0), _clamp(y, 0, 100, 0)]
        self._save()
        self.changed.emit()

    @Slot()
    def resetPosition(self):
        self._position = None
        self._save()
        self.changed.emit()

    @Slot(str, bool)
    def setShown(self, where, on):
        if where in self._show:
            self._show[where] = bool(on)
            self._save()
            self.changed.emit()
