"""The flight controller's own OSD screen, as it sends it over MSP DisplayPort (command 182).

Betaflight and INAV (and ArduPilot with an MSP DisplayPort OSD) draw their OSD into a grid of
characters and send it to the "goggles" a few times a second: clear, write strings at row/column,
then draw. The station keeps the same grid and shows it over the video.

A write is [3, row, column, attribute, codes…]; the attribute (Betaflight 4.4+, INAV, ArduPilot alike) is
bits 0–1 the font page, bit 6 blink, bit 7 reserved (zero). In INAV's font page 1 holds codes 256–511 (other
symbols); in Betaflight and ArduPilot the page only picks a coloured copy of the same font, so the code stays.
Codes are turned into readable signs by the firmware's own table (osd_symbols, chosen by MSP_FC_VARIANT).

The grid's size: INAV and ArduPilot announce it (OPTIONS, each with its own numbering), MSP_OSD_CANVAS (189)
tells it when someone asks; Betaflight announces nothing, so a write past the grid grows it to the next
standard canvas (53×20, then 60×22), keeping what is drawn.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import Property, QCoreApplication, QObject, Qt, QTimer, Signal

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
STALE_S = 3.0
BLINK_MS = 250  # on 250 ms, off 250 ms: 2 blinks a second, like the goggles


def char(code: int, variant: str = "") -> str:
    """The readable sign of one font code (page included) in a firmware's font."""
    return osd_symbols.sign(code, osd_symbols.table_for(variant))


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
        self._front: tuple = ()  # rows of cells; a cell is (text, blinks)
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

    def set_variant(self, variant):
        """The firmware (MSP_FC_VARIANT: BTFL / INAV / ARDU …) picks the font table and OPTIONS' numbering."""
        variant = (variant or "").strip().upper()
        with self._lock:
            if variant == self._variant:
                return
            self._variant = variant
            self._table = osd_symbols.table_for(variant)
            if self._announced is not None:
                self._options(self._announced)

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
        page = (attr & ATTR_PAGE) if self._variant == "INAV" else 0
        blink = bool(attr & ATTR_BLINK)
        codes = payload[4:]
        self._grow_for(row, col + len(codes))
        if row >= self._rows:
            return
        line = self._back[row]
        for i, code in enumerate(codes):
            if col + i >= self._cols:
                break
            text = osd_symbols.sign(page * 256 + code, self._table)
            line[col + i] = (text, blink) if text.strip() else None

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
            return ["".join(osd_symbols.text(cell[0]) if cell else " " for cell in row).rstrip() for row in self._front]

    @Property(int, notify=changed)
    def frame(self):
        return self._frame

    @Property(int, notify=changed)
    def columns(self):
        return self._cols

    @Property(int, notify=changed)
    def rows(self):
        return self._rows

    @Property(bool, notify=changed)
    def blinkOn(self):
        """Blinking cells are shown now (half of every 0.5 s)."""
        return self._blink_on

    def picture(self):
        """(columns, rows, cells) of the screen as it is now, for the picture: rows of cell texts, a blinking
        cell left empty in the off half of its blink."""
        with self._lock:
            if not self._fresh():
                return self._cols, self._rows, ()
            on = self._blink_on
            cells = tuple(
                tuple((cell[0] if cell and (on or not cell[1]) else "") for cell in row) for row in self._front
            )
            return self._cols, self._rows, cells


# One character cell of the picture, in pixels: 0.6 of the row's height wide, like the controller's own font.
CELL_H = 36
CELL_W = round(CELL_H * 0.6)
HORIZON_PX = 3  # the artificial horizon's thickness
CELL_W_MIN, CELL_W_MAX = 8, 144  # a cell stretched to the video: never thinner or wider than this


def cell_width(shape_permille):
    """A cell's width (pixels, CELL_H high) for a cell of the given shape (width / height × 1000) (owner,
    2026-12-07: «завжди осд на ввесь екран»: the grid covers the whole video, so its cells take the video's
    shape; 0 or nonsense = the controller's own 0.6)."""
    try:
        shape = float(shape_permille) / 1000.0
    except (TypeError, ValueError):
        return CELL_W
    if not shape > 0 or shape != shape or shape == float("inf"):
        return CELL_W
    return max(CELL_W_MIN, min(CELL_W_MAX, round(CELL_H * shape)))


# How each outline style draws a character's surround: (offsets in pixels, its colour as RGBA). «shadow» is a soft
# shadow down-right (rings of fading copies), «box» a dark half-transparent box behind every run of text (drawn
# separately), «none» nothing. None of them draws more copies than the black outline (the drawing cost stays).
_SURROUND = {
    "black": (((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)), (0, 0, 0, 230)),
    "thin": (((-1, 0), (1, 0), (0, -1), (0, 1)), (0, 0, 0, 220)),
    "shadow": (((3, 3), (2, 3), (3, 2), (2, 2), (1, 2), (2, 1)), (0, 0, 0, 70)),
    "box": ((), (0, 0, 0, 0)),
    "none": ((), (0, 0, 0, 0)),
}
BOX_RGBA = (0, 0, 0, 140)
# The horizon's surround pen per style: (extra width, colour, offset).
_HORIZON_SURROUND = {
    "black": (4, (0, 0, 0, 230), 0),
    "thin": (2, (0, 0, 0, 220), 0),
    "shadow": (2, (0, 0, 0, 110), 2),
    "box": (4, (0, 0, 0, 140), 0),
}


def outline_style(outline):
    """The outline style from an address part or a flag: True/«1» = the black outline, False/«0» = none."""
    if outline is True or outline == "1":
        return "black"
    if outline is False or outline == "0" or outline is None:
        return "none"
    return outline if outline in _SURROUND else "black"


def render(columns, rows, cells, color="#ffffff", outline=True, cell_w=CELL_W, font="betaflight"):
    """The controller's OSD as a picture with a transparent background (called in Qt's image-loading thread).

    ``cells`` are rows of cell texts (a plain string row is one character a cell); a text longer than one
    character («mAh», «km/h») is squeezed into its cell, like the controller's font draws it. ``cell_w``: a
    cell's width, so the picture has the video's shape (cell_width); a character keeps its own shape, centred in
    a wider cell, made smaller as a whole in a narrower one. ``font``: osd_fonts.FONTS; ``outline``: a style of
    osd_fonts.OUTLINES (True / False = black / none)."""
    import osd_fonts

    cell_w = max(1, int(cell_w))
    style = outline_style(outline)
    from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter, QPen

    image = QImage(max(1, columns) * cell_w, max(1, rows) * CELL_H, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    if not cells:
        return image
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        qfont = osd_fonts.qfont(font, CELL_H)
        painter.setFont(qfont)
        metrics = QFontMetricsF(qfont)
        ink = QColor(color)
        levels = _horizon_levels(cells, rows, columns)
        k = min(1.0, cell_w / CELL_W)  # a narrower cell: the character smaller as a whole, never squashed
        room = cell_w / k  # the cell's width in the character's own pixels
        marks, glyphs = [], []
        for row, line in enumerate(list(cells)[:rows]):
            for col, text in enumerate(list(line)[:columns]):
                if not text or not text.strip():
                    continue
                x, y = col * cell_w, row * CELL_H
                if text.startswith(osd_symbols.HORIZON) or text.startswith(osd_symbols.VERTICAL):
                    marks.append((text, x, y, col))
                else:
                    glyphs.append((text, x, y, col, row))
        if style == "box":
            _draw_boxes(painter, glyphs, cell_w)
        for text, x, y, _col, _row in glyphs:
            tile = _glyph(text, font, qfont, metrics, style, color, cell_w, k, room)
            painter.drawImage(x - GLYPH_PAD, y - GLYPH_PAD, tile)
        # The horizon last: every dash's surround first, then the lines, so joins have no dark notch.
        pens = []
        if style in _HORIZON_SURROUND:
            extra, rgba, shift = _HORIZON_SURROUND[style]
            pens.append((QPen(QColor(*rgba), HORIZON_PX + extra, Qt.SolidLine, Qt.RoundCap), shift))
        pens.append((QPen(ink, HORIZON_PX, Qt.SolidLine, Qt.RoundCap), 0))
        for pen, shift in pens:
            painter.setPen(pen)
            for text, x, y, col in marks:
                for a, b in _horizon_segments(text, x, y, levels, col, cell_w):
                    painter.drawLine(a + _point(shift), b + _point(shift))
    finally:
        painter.end()
    return image


GLYPH_PAD = 4  # room around a cell's character for its outline / shadow
_GLYPH_CACHE: dict = {}
_GLYPH_CACHE_MAX = 4096
_glyph_lock = threading.Lock()


def _glyph(text, font, qfont, metrics, style, color, cell_w, k, room):
    """One cell's character with its outline as a small picture, made once per look (the OSD repeats the same
    few dozen characters, so a screen is mostly copies: never slower than drawing every outline again)."""
    key = (text, font, style, color, cell_w)
    with _glyph_lock:
        tile = _GLYPH_CACHE.get(key)
    if tile is not None:
        return tile
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    tile = QImage(cell_w + 2 * GLYPH_PAD, CELL_H + 2 * GLYPH_PAD, QImage.Format_ARGB32_Premultiplied)
    tile.fill(0)
    painter = QPainter(tile)
    try:
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        painter.setFont(qfont)
        offsets, surround = _SURROUND[style]
        width = max(float(CELL_W), metrics.horizontalAdvance(text))
        painter.translate(GLYPH_PAD + cell_w / 2, GLYPH_PAD + CELL_H / 2)
        if k < 1.0:
            painter.scale(k, k)
        if width > room:
            painter.scale(room / width, 1.0 if len(text) <= 2 else 0.8)
        box = QRectF(-width / 2, -CELL_H / 2, width, CELL_H)
        if offsets:
            painter.setPen(QColor(*surround))
            for dx, dy in offsets:
                painter.drawText(box.translated(dx, dy), Qt.AlignCenter, text)
        painter.setPen(QColor(color))
        painter.drawText(box, Qt.AlignCenter, text)
    finally:
        painter.end()
    with _glyph_lock:
        if len(_GLYPH_CACHE) >= _GLYPH_CACHE_MAX:
            _GLYPH_CACHE.clear()
        _GLYPH_CACHE[key] = tile
    return tile


def _point(shift):
    from PySide6.QtCore import QPointF

    return QPointF(shift, shift)


def _draw_boxes(painter, glyphs, cell_w):
    """«box»: one dark half-transparent box behind every run of neighbouring characters in a row."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor

    runs = {}
    for _text, _x, _y, col, row in glyphs:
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
                QRectF(start * cell_w - pad, row * CELL_H + 1, (prev - start + 1) * cell_w + 2 * pad, CELL_H - 2), 3, 3
            )
            if col is not None:
                start = prev = col
    painter.restore()


def _horizon_levels(cells, rows, columns):
    """Column → heights (pixels) of the artificial horizon's dashes, to join neighbours into one line."""
    levels = {}
    for row, line in enumerate(list(cells)[:rows]):
        for col, text in enumerate(list(line)[:columns]):
            if text and text.startswith(osd_symbols.HORIZON):
                levels.setdefault(col, []).append(row * CELL_H + (int(text[2:]) + 0.5) * CELL_H / 9)
    return levels


def _horizon_segments(mark, x, y, levels, col, cell_w=CELL_W):
    """One cell of the artificial horizon as line segments. A dash sits at its height; where the next column has
    a dash too, the two meet halfway, so a rolled horizon is one straight sloped line rather than steps. A
    steep-roll mark is a vertical dash at its place across the cell."""
    from PySide6.QtCore import QPointF

    step = int(mark[2:])
    if mark.startswith(osd_symbols.VERTICAL):
        place = x + (step + 0.5) * cell_w / 6
        return ((QPointF(place, y), QPointF(place, y + CELL_H)),)
    level = y + (step + 0.5) * CELL_H / 9

    def meet(other):
        near = [h for h in levels.get(other, ()) if abs(h - level) <= CELL_H * 1.2]
        return (level + min(near, key=lambda h: abs(h - level))) / 2 if near else level

    centre = QPointF(x + cell_w / 2, level)
    return ((QPointF(x, meet(col - 1)), centre), (centre, QPointF(x + cell_w, meet(col + 1))))


def image_provider(screen):
    """QML's «image://fcosd/<frame>/<rrggbb>/<outline>/<cell shape ‰>/<font>»: the screen drawn off the GUI thread
    (Image.asynchronous), its cells shaped like the video's (cell_width), in the pilot's look (osd_fonts;
    outline 1/0 = black/none, the old addresses)."""
    from PySide6.QtQuick import QQuickImageProvider

    class FcOsdImages(QQuickImageProvider):
        def __init__(self):
            super().__init__(QQuickImageProvider.ImageType.Image)
            self._cache = (None, None)

        def requestImage(self, image_id, size, requested_size):
            color, outline, cell_w, font = look_from_address(str(image_id).split("/")[1:])
            columns, rows, cells = screen.picture()
            key = (columns, rows, cells, color, outline, cell_w, font)
            if self._cache[0] != key:
                self._cache = (key, render(columns, rows, cells, color, outline, cell_w, font))
            image = self._cache[1]
            _tell_size(size, image)
            return image

    return FcOsdImages()


def look_from_address(parts):
    """(colour, outline style, cell width, font) from «<rrggbb>/<outline>/<cell shape ‰>/<font>»."""
    import osd_fonts

    color = "#" + parts[0] if parts and parts[0] else "#ffffff"  # no «#» in the address
    outline = outline_style(parts[1] if len(parts) > 1 else "1")
    cell_w = cell_width(parts[2]) if len(parts) > 2 else CELL_W
    font = parts[3] if len(parts) > 3 and parts[3] in osd_fonts.FONTS else "betaflight"
    return color, outline, cell_w, font


def _tell_size(size, image):
    if size is not None:
        try:
            size.setWidth(image.width())
            size.setHeight(image.height())
        except Exception:
            pass


# The settings' preview: a Betaflight screen with its usual symbols, 30×16 like an analogue OSD.
SAMPLE_CODES = (
    (0, 1, [0x01] + list(b"99")),  # RSSI
    (0, 12, list(b"ANGLE")),
    (0, 23, [0x97] + list(b"16.4") + [0x06]),  # battery, volts
    (1, 1, [0x7B] + list(b"100")),  # LQ
    (1, 23, [0x1E] + list(b"14")),  # satellites
    (2, 23, [0x90, 0x91, 0x92, 0x93, 0x94]),  # battery bar
    (6, 13, [0x13, 0x73, 0x13]),  # crosshair
    (7, 9, [0x84, 0x84, 0x84, 0x84, 0x84, 0x84, 0x84, 0x84, 0x84, 0x84, 0x84, 0x84]),  # horizon
    (13, 1, [0x9C] + list(b"02:41")),  # flight time
    (13, 22, [0x7F] + list(b"125") + [0x0C]),  # altitude
    (14, 1, [0x9A] + list(b"21.5")),  # current
    (14, 11, [0x11, 0x68] + list(b"420") + [0x0C]),  # home: arrow north, distance
    (14, 22, [0x70] + list(b"57") + [0x9E]),  # speed
)


def sample_cells():
    """The preview screen's cells (Betaflight's font table)."""
    table = osd_symbols.table_for("BTFL")
    grid = [[""] * SD[0] for _ in range(SD[1])]
    for row, col, codes in SAMPLE_CODES:
        for i, code in enumerate(codes):
            grid[row][col + i] = osd_symbols.sign(code, table)
    return tuple(tuple(line) for line in grid)


def sample_provider():
    """QML's «image://fcosdsample/<rrggbb>/<outline>/<cell shape ‰>/<font>»: the OSD settings' preview."""
    from PySide6.QtQuick import QQuickImageProvider

    class FcOsdSamples(QQuickImageProvider):
        def __init__(self):
            super().__init__(QQuickImageProvider.ImageType.Image)

        def requestImage(self, image_id, size, requested_size):
            color, outline, cell_w, font = look_from_address(str(image_id).split("/"))
            image = render(SD[0], SD[1], sample_cells(), color, outline, cell_w, font)
            _tell_size(size, image)
            return image

    return FcOsdSamples()
