"""The flight controller's own OSD screen, as it sends it over MSP DisplayPort (command 182).

Betaflight and INAV (and ArduPilot with an MSP DisplayPort OSD) draw their OSD into a grid of
characters and send it to the "goggles" a few times a second: clear, write strings at row/column,
then draw. The station keeps the same grid and shows it over the video.

A write is [3, row, column, attribute, codes…]; the attribute (Betaflight 4.4+, INAV, ArduPilot alike) is
bits 0–1 the font page, bit 6 blink, bit 7 reserved (zero). In INAV's font page 1 holds codes 256–511 (other
symbols); in Betaflight and ArduPilot the page only picks a coloured copy of the same font, so the code stays.
The picture draws every cell as the glyph of its code from a real OSD font sheet (osd_fonts, owner 2026-12-08);
the text view (``lines``) turns codes into readable signs by the firmware's own table (osd_symbols).

The grid's size: INAV and ArduPilot announce it (OPTIONS, each with its own numbering), MSP_OSD_CANVAS (189)
tells it when someone asks; Betaflight announces nothing, so a write past the grid grows it to the next
standard canvas (53×20, then 60×22), keeping what is drawn.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import Property, QCoreApplication, QObject, Qt, QTimer, Signal, Slot

import osd_symbols

MSP_DISPLAYPORT = 182
MSP_OSD_CANVAS = 189
HEARTBEAT, RELEASE, CLEAR, WRITE, DRAW, OPTIONS = range(6)
ATTR_PAGE = 0x03
ATTR_BLINK = 0x40
# Resolutions announced with OPTIONS [5, font, resolution]: (columns, rows). INAV's numbering (also the default);
# ArduPilot sends its own OSD_TXT_RES there.
RESOLUTIONS = {0: (30, 16), 1: (50, 18), 2: (30, 16), 3: (60, 22), 4: (53, 20)}
RESOLUTIONS_ARDUPILOT = {0: (30, 16), 1: (50, 18), 2: (60, 22), 3: (53, 20)}
# Canvases a write past the edge grows the grid to, smallest first (Betaflight's HD default is 53×20).
GROW = {"BTFL": ((53, 20), (60, 22)), "": ((53, 20), (60, 22))}
GROW_OTHER = ((50, 18), (53, 20), (60, 22))
SD = (30, 16)
BLANK = (0x00, 0x20)  # nothing drawn: the font's empty cell and the space
STALE_S = 3.0
BLINK_MS = 250  # on 250 ms, off 250 ms: 2 blinks a second, like the goggles


class DisplayPortScreen(QObject):
    """Feed MSP payloads of command 182; `lines` is the last drawn screen.

    ``handle`` may be called from any thread (the flight-controller reader). The screen hears of a new OSD at most
    15 times a second and only when the text changed; QML shows it as one picture (``frame``, image provider
    «fcosd») drawn in Qt's image-loading thread, never on the GUI thread (owner, 2026-12-07, «А»). Blinking
    cells blink on the picture (4 pictures a second while any blinks).
    """

    changed = Signal()
    _wake = Signal()
    PUBLISH_MS = 66

    def __init__(self, clock=time.monotonic):
        super().__init__()
        self._clock = clock
        self._lock = threading.RLock()
        # The thread that made this object (the GUI's); never QThread.currentThread() from a reader thread: PySide
        # wrappers of adopted threads crashed on Linux.
        self._gui_thread = threading.get_ident()
        self._variant = ""
        self._table = osd_symbols.table_for("")
        self._cols, self._rows = SD
        self._announced = None  # the last OPTIONS resolution byte
        self._fixed = False  # the size was told (OPTIONS / canvas), not guessed from the writes
        self._back = self._blank()
        self._front: tuple = ()  # rows of cells; a cell is (code with its page, blinks)
        self._blinks = False
        self._blink_on = True
        self._drawn_at = None
        self._frame = 0  # the published picture's number
        self._dirty = False
        self._wake_pending = False
        self.published = 0  # how many times the screen was told (tests bound it)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._expire)
        self._publish_timer = QTimer(self)
        self._publish_timer.setSingleShot(True)
        self._publish_timer.setInterval(self.PUBLISH_MS)
        self._publish_timer.timeout.connect(self._publish)
        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(BLINK_MS)
        self._blink_timer.timeout.connect(self._blink)
        self._wake.connect(self._on_wake, Qt.QueuedConnection)

    def _blank(self):
        return [[None] * self._cols for _ in range(self._rows)]

    def _fresh(self):
        return self._drawn_at is not None and self._clock() - self._drawn_at <= STALE_S

    def _resize(self, size, fixed):
        """A new grid size; what is already drawn stays where it was."""
        if fixed:
            self._fixed = True
        if size == (self._cols, self._rows):
            return
        old = self._back
        self._cols, self._rows = size
        self._back = self._blank()
        for r, row in enumerate(old[: self._rows]):
            self._back[r][: min(len(row), self._cols)] = row[: self._cols]

    def _grow_for(self, row, end):
        """Betaflight never says its canvas: a write past the grid means a bigger (HD) one."""
        if self._fixed or (row < self._rows and end <= self._cols):
            return
        for size in GROW.get(self._variant, GROW_OTHER):
            if row < size[1] and end <= size[0] and size[0] >= self._cols and size[1] >= self._rows:
                self._resize(size, False)
                return
        biggest = GROW_OTHER[-1]
        if biggest[0] >= self._cols and biggest[1] >= self._rows:
            self._resize(biggest, False)

    def _text(self, code):
        """One cell's readable sign (the page counts only in INAV's font)."""
        return osd_symbols.text(osd_symbols.sign(code if self._variant == "INAV" else code & 0xFF, self._table))

    def set_variant(self, variant):
        """The firmware (MSP_FC_VARIANT: BTFL / INAV / ARDU …) picks the font table and OPTIONS' numbering."""
        variant = (variant or "").strip().upper()
        with self._lock:
            if variant == self._variant:
                return
            self._variant = variant
            self._table = osd_symbols.table_for(variant)
            self._dirty = True
            if self._announced is not None:
                self._options(self._announced)
            drawn = self._drawn_at is not None
        if drawn:  # its own font: the picture again
            self._tell()

    def set_canvas(self, columns, rows):
        """MSP_OSD_CANVAS: the controller's own canvas size."""
        if 20 <= columns <= 80 and 10 <= rows <= 40:
            with self._lock:
                self._resize((columns, rows), True)

    def _options(self, resolution):
        self._announced = resolution
        table = RESOLUTIONS_ARDUPILOT if self._variant == "ARDU" else RESOLUTIONS
        size = table.get(resolution)
        if size:
            self._resize(size, True)

    def _write(self, payload):
        row, col, attr = payload[1], payload[2], payload[3]
        page = attr & ATTR_PAGE
        blink = bool(attr & ATTR_BLINK)
        codes = payload[4:]
        self._grow_for(row, col + len(codes))
        if row >= self._rows:
            return
        line = self._back[row]
        for i, code in enumerate(codes):
            if col + i >= self._cols:
                break
            line[col + i] = (page * 256 + code, blink) if code not in BLANK else None

    def handle(self, payload: bytes):
        if not payload:
            return
        tell = False
        with self._lock:
            sub = payload[0]
            if sub == CLEAR:
                self._back = self._blank()
            elif sub == WRITE and len(payload) >= 4:
                self._write(payload)
            elif sub == DRAW:
                front = tuple(tuple(row) for row in self._back)
                tell = front != self._front or not self._fresh()
                self._front = front
                self._blinks = any(cell and cell[1] for row in front for cell in row)
                self._drawn_at = self._clock()
            elif sub == OPTIONS and len(payload) >= 3:
                self._options(payload[2])
            elif sub == RELEASE:
                tell = bool(self._front) or self._drawn_at is not None
                self._front, self._drawn_at, self._blinks = (), None, False
            if tell:
                self._dirty = True
        if tell:
            self._tell()

    def _tell(self):
        if QCoreApplication.instance() is None:
            self._publish()
        elif threading.get_ident() == self._gui_thread:
            self._on_wake()
        else:
            with self._lock:
                if self._wake_pending:
                    return
                self._wake_pending = True
            self._wake.emit()

    def _on_wake(self):
        with self._lock:
            self._wake_pending = False
            blinks = self._blinks
        if not self._timer.isActive():
            self._timer.start()
        if blinks and not self._blink_timer.isActive():
            self._blink_timer.start()
        if not self._publish_timer.isActive():
            self._publish_timer.start()

    def _blink(self):
        with self._lock:
            if not (self._blinks and self._fresh()):
                self._blink_on = True
                self._blink_timer.stop()
                return
            self._blink_on = not self._blink_on
            self._dirty = True
        if not self._publish_timer.isActive():
            self._publish_timer.start()

    def _publish(self):
        with self._lock:
            if not self._dirty:
                return
            self._dirty = False
            self._frame += 1
        self.published += 1
        self.changed.emit()

    def _expire(self):
        if not self.active:
            self._timer.stop()
            with self._lock:
                self._frame += 1
            self.changed.emit()

    @Property(bool, notify=changed)
    def active(self):
        """The controller has drawn its OSD within the last few seconds."""
        with self._lock:
            return self._fresh()

    @Property("QVariantList", notify=changed)
    def lines(self):
        """The drawn screen as text, one string per row (blinking cells included)."""
        with self._lock:
            if not self._fresh():
                return []
            return [
                "".join((self._text(cell[0]) or " ") if cell else " " for cell in row).rstrip() for row in self._front
            ]

    @Property(int, notify=changed)
    def frame(self):
        return self._frame

    @Property(int, notify=changed)
    def columns(self):
        return self._cols

    @Property(int, notify=changed)
    def rows(self):
        return self._rows

    @Property(str, notify=changed)
    def variant(self):
        """The controller's firmware (MSP_FC_VARIANT: BTFL / INAV / ARDU, «» unknown): its font is the default."""
        with self._lock:
            return self._variant

    def picture(self):
        """(columns, rows, cells) of the screen as it is now, for the picture: rows of font codes (page × 256 +
        code; 0 = empty), a blinking cell empty in the off half of its blink."""
        with self._lock:
            if not self._fresh():
                return self._cols, self._rows, ()
            on = self._blink_on
            cells = tuple(
                tuple((cell[0] if cell and (on or not cell[1]) else 0) for cell in row) for row in self._front
            )
            return self._cols, self._rows, cells

    @Slot(float, float, float, float, result=bool)
    def busy(self, x0, y0, x1, y1):
        """Whether the drawn screen has anything inside a part of it (fractions 0…1 of its width and height): the
        logo's free corner (osd_logo) and the station's tiles in «OSD польотника + OSD станції» (owner 2026-12-09)
        never lie over the controller's OSD. A blinking cell counts in both halves of its blink (nothing jumps with
        it); only the part asked is looked at (called many times a second)."""
        with self._lock:
            if not self._fresh():
                return False
            front, columns, rows = self._front, self._cols, self._rows
        if not front or columns <= 0 or rows <= 0:
            return False
        c0, c1 = max(0, int(x0 * columns)), max(0, min(columns, int(-(-x1 * columns // 1))))
        r0, r1 = max(0, int(y0 * rows)), max(0, min(rows, int(-(-y1 * rows // 1))))
        return any(cell and cell[0] not in BLANK for line in front[r0:r1] for cell in line[c0:c1])


# One character cell of the picture, in pixels: a glyph's height (36 for 24×36 HD glyphs), 0.6 of it wide like
# the controllers' fonts; on the screen the cells take the video's shape (cell_width).
CELL_H = 36
CELL_W = round(CELL_H * 0.6)
CELL_W_MIN, CELL_W_MAX = 8, 144  # a cell stretched to the video: never thinner or wider than this (at CELL_H)
GLYPH_PAD = 4  # room around a cell's glyph for the added outline / shadow


def cell_width(shape_permille, cell_h=CELL_H):
    """A cell's width (pixels, ``cell_h`` high) for a cell of the given shape (width / height × 1000) (owner,
    2026-12-07: «завжди осд на ввесь екран»: the grid covers the whole video, so its cells take the video's
    shape; 0 or nonsense = the controllers' own 0.6)."""
    k = cell_h / CELL_H
    try:
        shape = float(shape_permille) / 1000.0
    except (TypeError, ValueError):
        return round(CELL_W * k)
    if not shape > 0 or shape != shape or shape == float("inf"):
        return round(CELL_W * k)
    return round(max(CELL_W_MIN, min(CELL_W_MAX, CELL_H * shape)) * k)


def outline_style(outline):
    """The added outline from an address part: «font» (the font's own, nothing added), «thick», «box»."""
    import osd_fonts

    return outline if outline in osd_fonts.OUTLINES else "font"


# The added surround of «thick» at a 36-pixel glyph: (offsets, its colour as RGBA).
_SURROUND = {
    "thick": (((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)), (0, 0, 0, 235)),
}
BOX_RGBA = (0, 0, 0, 140)


def render(columns, rows, cells, color="font", outline="font", shape=600, font="auto", cell_px=CELL_H, variant=""):
    """The controller's OSD as a picture with a transparent background (called in Qt's image-loading thread).

    ``cells``: rows of font codes (page × 256 + code, 0 = empty). Each cell is the glyph of its code in the font's
    sheet (osd_fonts: the chosen one, or the controller's own for «auto», HD on an HD grid), the sheet nearest to
    the cell's height on the screen (``cell_px``); an analogue font's pixels are enlarged whole. ``shape``: a
    cell's shape (‰, cell_width), so the picture has the video's shape; a glyph keeps its own shape, centred in a
    wider cell, smaller as a whole in a narrower one. ``color``: «font» = the sheet's own colours, else #rrggbb
    tinting it; ``outline``: osd_fonts.OUTLINES."""
    import osd_cyrillic
    import osd_fonts
    from PySide6.QtGui import QImage, QPainter

    font_id, _fc, sheets = osd_fonts.resolve(font, variant, columns)
    path, gw, gh = osd_fonts.pick(sheets, cell_px)
    sheet = osd_fonts.read_sheet(path, gw, gh)
    if sheet is None:  # an own font gone bad: the controller's own
        _font_id, _fc, sheets = osd_fonts.resolve(osd_fonts.AUTO, variant, columns)
        path, gw, gh = osd_fonts.pick(sheets, cell_px)
        sheet = osd_fonts.read_sheet(path, gw, gh)
    scale = 1 if sheet is None or sheet.gh >= 24 else max(1, min(4, round(float(cell_px or CELL_H) / sheet.gh)))
    cell_h = (sheet.gh if sheet else CELL_H) * scale
    cell_w = max(1, cell_width(shape, cell_h))
    image = QImage(max(1, columns) * cell_w, max(1, rows) * cell_h, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    if not cells or sheet is None:
        return image
    style = outline_style(outline)
    pages = variant == "INAV" or sheet.count >= 1024  # Betaflight's colour pages only in a 4-page font
    placed = []
    for row, line in enumerate(list(cells)[:rows]):
        for col, code in enumerate(list(line)[:columns]):
            if not code or code in BLANK:
                continue
            if code >= osd_cyrillic.SYNTH_BASE:  # a Ukrainian capital the font lacks: drawn in its look
                index = code
            else:
                index = code if pages and code < sheet.count else code & 0xFF
            placed.append((index, col, row))
    painter = QPainter(image)
    try:
        if style == "box":
            _draw_boxes(painter, placed, cell_w, cell_h)
        for index, col, row in placed:
            tile = _glyph(sheet, path, index, scale, color, style, cell_w, cell_h)
            if tile is not None:
                painter.drawImage(col * cell_w - GLYPH_PAD, row * cell_h - GLYPH_PAD, tile)
    finally:
        painter.end()
    return image


_GLYPH_CACHE: dict = {}
_GLYPH_CACHE_MAX = 8192
_glyph_lock = threading.Lock()


def _glyph(sheet, path, index, scale, color, style, cell_w, cell_h):
    """One cell's glyph with its tint and added outline as a small picture, made once per look (the OSD repeats the
    same few dozen glyphs, so a screen is mostly copies)."""
    key = (path, index, scale, color, style, cell_w, cell_h)
    with _glyph_lock:
        if key in _GLYPH_CACHE:
            return _GLYPH_CACHE[key]
    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    import osd_cyrillic

    if index >= osd_cyrillic.SYNTH_BASE:
        glyph = osd_cyrillic.glyph(sheet, path, chr(index - osd_cyrillic.SYNTH_BASE))
    else:
        place = sheet.rect(index)
        glyph = None if place is None else sheet.image.copy(QRect(*place))
    tile = None
    if glyph is not None:
        if scale > 1:  # analogue pixels: enlarged whole, never blurred
            glyph = glyph.scaled(
                glyph.width() * scale, glyph.height() * scale, Qt.IgnoreAspectRatio, Qt.FastTransformation
            )
        if glyph.width() > cell_w:  # a narrower cell: smaller as a whole, never squashed
            glyph = glyph.scaledToWidth(cell_w, Qt.SmoothTransformation)
        if color != "font":
            glyph = _tinted(glyph, QColor("#" + color.lstrip("#")))
        tile = QImage(cell_w + 2 * GLYPH_PAD, cell_h + 2 * GLYPH_PAD, QImage.Format_ARGB32_Premultiplied)
        tile.fill(0)
        at = QPoint(GLYPH_PAD + (cell_w - glyph.width()) // 2, GLYPH_PAD + (cell_h - glyph.height()) // 2)
        painter = QPainter(tile)
        try:
            if style in _SURROUND:
                offsets, rgba = _SURROUND[style]
                shade = _silhouette(glyph, QColor(*rgba))
                k = max(1.0, cell_h / CELL_H)
                for dx, dy in offsets:
                    painter.drawImage(at + QPoint(round(dx * k), round(dy * k)), shade)
            painter.drawImage(at, glyph)
        finally:
            painter.end()
    with _glyph_lock:
        if len(_GLYPH_CACHE) >= _GLYPH_CACHE_MAX:
            _GLYPH_CACHE.clear()
        _GLYPH_CACHE[key] = tile
    return tile


def _tinted(glyph, ink):
    """The glyph in the ink: its light parts take the colour, its dark outline stays dark (multiply)."""
    from PySide6.QtGui import QImage, QPainter

    out = QImage(glyph)
    painter = QPainter(out)
    try:
        painter.setCompositionMode(QPainter.CompositionMode_Multiply)
        painter.fillRect(out.rect(), ink)
        painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        painter.drawImage(0, 0, glyph)
    finally:
        painter.end()
    return out


def _silhouette(glyph, color):
    from PySide6.QtGui import QImage, QPainter

    out = QImage(glyph)
    painter = QPainter(out)
    try:
        painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
        painter.fillRect(out.rect(), color)
    finally:
        painter.end()
    return out


def _draw_boxes(painter, placed, cell_w, cell_h):
    """«box»: one dark half-transparent box behind every run of neighbouring glyphs in a row."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor

    runs = {}
    for _index, col, row in placed:
        runs.setdefault(row, []).append(col)
    painter.save()
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(*BOX_RGBA))
    pad = max(1.0, cell_w * 0.12)
    for row, cols in runs.items():
        cols.sort()
        start = prev = cols[0]
        for col in cols[1:] + [None]:
            if col is not None and col == prev + 1:
                prev = col
                continue
            painter.drawRoundedRect(
                QRectF(start * cell_w - pad, row * cell_h + 1, (prev - start + 1) * cell_w + 2 * pad, cell_h - 2), 3, 3
            )
            if col is not None:
                start = prev = col
    painter.restore()


def image_provider(screen):
    """QML's «image://fcosd/<frame>/<rrggbb | font>/<outline>/<cell shape ‰>/<font>/<cell height px>»: the screen
    drawn off the GUI thread (Image.asynchronous) in the pilot's look (osd_fonts), cells shaped like the video's."""
    from PySide6.QtQuick import QQuickImageProvider

    class FcOsdImages(QQuickImageProvider):
        def __init__(self):
            super().__init__(QQuickImageProvider.ImageType.Image)
            self._cache = (None, None)

        def requestImage(self, image_id, size, requested_size):
            look = look_from_address(str(image_id).split("/")[1:])
            columns, rows, cells = screen.picture()
            key = (columns, rows, cells, screen.variant) + look
            if self._cache[0] != key:
                color, outline, shape, font, cell_px = look
                image = render(columns, rows, cells, color, outline, shape, font, cell_px, screen.variant)
                self._cache = (key, image)
            image = self._cache[1]
            _tell_size(size, image)
            return image

    return FcOsdImages()


def look_from_address(parts):
    """(colour, outline, cell shape ‰, font, cell height px) from «<rrggbb | font>/<outline>/<shape>/<font>/<px>»."""
    color = parts[0] if parts and parts[0] else "font"
    if color != "font":
        color = "#" + color.lstrip("#")[:6]
    outline = outline_style(parts[1] if len(parts) > 1 else "font")
    shape = parts[2] if len(parts) > 2 else 600
    font = parts[3] if len(parts) > 3 and parts[3] else "auto"
    try:
        cell_px = max(6, min(200, int(float(parts[4])))) if len(parts) > 4 else CELL_H
    except ValueError:
        cell_px = CELL_H
    return color, outline, shape, font, cell_px


TEXT_SHAPE = 667  # a station tile's cell: the HD glyph's own shape (24 × 36)


def text_cells(text):
    """One line of a station tile (owner 2026-12-09: «плитки станції тим самим шрифтом»; 2026-12-11: «українізуй
    осд станції») as font codes: upper case; Ukrainian capitals the font lacks are drawn in its look (osd_cyrillic)."""
    import osd_cyrillic

    return osd_cyrillic.codes(text)


def text_image_provider(screen):
    """QML's «image://osdtext/<rrggbb>/<outline>/<cell height px>/<font>/<text, percent-encoded>»: a station tile's
    line drawn with the pilot's OSD font («auto»: the controller's own HD set, screen.variant), off the GUI thread."""
    from urllib.parse import unquote

    import osd_fonts
    from PySide6.QtQuick import QQuickImageProvider

    from PySide6.QtQml import QQmlImageProviderBase

    class OsdTextImages(QQuickImageProvider):
        def __init__(self):
            # Always in the loader thread: a tile's line is asked for while QML builds the tiles (the GUI thread then
            # holds Python's lock, and a synchronous call back into Python would wait for ever).
            super().__init__(
                QQuickImageProvider.ImageType.Image, QQmlImageProviderBase.Flag.ForceAsynchronousImageLoading
            )
            self._cache = {}

        def requestImage(self, image_id, size, requested_size):
            parts = str(image_id).split("/", 4)
            color, outline, _shape, font, cell_px = look_from_address(parts[:2] + [""] + parts[3:4] + parts[2:3])
            cells = text_cells(unquote(parts[4]) if len(parts) > 4 else "")
            key = (cells, color, outline, cell_px, font, screen.variant)
            image = self._cache.get(key)
            if image is None:
                font = osd_fonts.resolve(font, screen.variant, 53)[0]  # «auto»: the HD set, crisp at a tile's size
                image = render(
                    max(1, len(cells)), 1, (cells,), color, outline, TEXT_SHAPE, font, cell_px, screen.variant
                )
                if len(self._cache) > 256:
                    self._cache.clear()
                self._cache[key] = image
            _tell_size(size, image)
            return image

    return OsdTextImages()


def _tell_size(size, image):
    if size is not None:
        try:
            size.setWidth(image.width())
            size.setHeight(image.height())
        except Exception:
            pass
