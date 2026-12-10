"""Ukrainian capitals for the station's OSD lines in the controllers' own OSD fonts (owner 2026-12-11: «українізуй
осд станції»).

The OSD fonts (osd_fonts: HDZero / INAV HD sheets, MAX7456 .mcm) have Latin capitals, digits and signs only. A
Cyrillic capital that looks like a Latin one (А В Е І К М Н О Р С Т Х) is that Latin glyph of the same font; З is the
font's own «3»; И, Й, Я are its N and R mirrored; Ж is its X with a stem, Є its C with a bar, Ї its I with two dots.
The rest (Б Г Ґ Д Л П У Ф Ц Ч Ш Щ Ь Ю) are drawn from bars and stems measured on the same font's «H» — its stem
width, bar height, cap height, outline or shadow — so every letter of a line has the same weight and look. Nothing
is drawn from another font, nothing is downloaded.
"""

from __future__ import annotations

import threading

# A tile's character code for a drawn letter: past every font page (a sheet has at most 1024 glyphs).
SYNTH_BASE = 0x10000

# Cyrillic capitals that are a Latin glyph of the font.
SAME_AS_LATIN = {
    "А": "A",
    "В": "B",
    "Е": "E",
    "І": "I",
    "К": "K",
    "М": "M",
    "Н": "H",
    "О": "O",
    "Р": "P",
    "С": "C",
    "Т": "T",
    "Х": "X",
}
DRAWN = frozenset("БГҐДЄЖЗИЇЙЛПУФЦЧШЩЬЮЯ")
# Signs a line may carry that the fonts write as ASCII.
SIGNS = {"’": "'", "ʼ": "'", "…": "...", "—": "-", "–": "-", "·": " ", "−": "-"}


def codes(text) -> tuple:
    """One OSD line as cell codes: upper case; ASCII and the Latin look-alikes as the font's own codes, the other
    Ukrainian capitals as SYNTH_BASE + their code point; anything else left out."""
    out = []
    for c in str(text).upper():
        c = SIGNS.get(c, c)
        for ch in c:
            if 0x20 <= ord(ch) < 0x7F:
                out.append(ord(ch))
            elif ch in SAME_AS_LATIN:
                out.append(ord(SAME_AS_LATIN[ch]))
            elif ch in DRAWN:
                out.append(SYNTH_BASE + ord(ch))
    return tuple(out)


# ---------------------------------------------------------------- the font's measures


class _Measure:
    """What a font's «H» tells: ink box x0..x1, y0..y1 (exclusive ends), stem width, bar height and row, the
    outline's reach on each side (0 for a font with a shadow only to the right and down), ink and outline colours."""

    def __init__(self, rgba):
        import numpy as np

        alpha = rgba[..., 3] > 128
        light = alpha & (rgba[..., :3].max(axis=-1) > 100)
        rows = np.where(light.any(axis=1))[0]
        cols = np.where(light.any(axis=0))[0]
        if not len(rows) or not len(cols):
            raise ValueError("no H")
        self.y0, self.y1 = int(rows[0]), int(rows[-1]) + 1
        self.x0, self.x1 = int(cols[0]), int(cols[-1]) + 1
        h = self.y1 - self.y0
        probe = self.y0 + max(1, h // 5)
        run = 0
        while self.x0 + run < self.x1 and light[probe, self.x0 + run]:
            run += 1
        self.s = max(1, run)
        full = [y for y in range(self.y0, self.y1) if light[y, self.x0 : self.x1].all()]
        self.b = max(1, len(full)) if full else max(1, round(self.s * 0.75))
        self.ym = full[0] if full else self.y0 + (h - self.b) // 2
        dark = alpha & ~light

        def reach(points):
            return 1 if any(0 <= y < dark.shape[0] and 0 <= x < dark.shape[1] and dark[y, x] for y, x in points) else 0

        mid = probe
        self.left = reach([(mid, self.x0 - 1)])
        self.right = reach([(mid, self.x0 + self.s)])
        self.top = reach([(self.y0 - 1, self.x0 + self.s // 2)])
        self.bottom = reach([(self.y1, self.x0 + self.s // 2)])
        ink = rgba[light]
        self.ink = tuple(int(v) for v in ink[ink[:, :3].sum(axis=1).argmax()]) if len(ink) else (255, 255, 255, 255)
        shade = rgba[dark]
        self.shade = tuple(int(v) for v in shade[shade[:, :3].sum(axis=1).argmin()]) if len(shade) else (0, 0, 0, 255)


_cache: dict = {}
_lock = threading.Lock()


def _rgba(image):
    """A QImage (ARGB32 premultiplied) as an (h, w, 4) RGBA array."""
    import numpy as np
    from PySide6.QtGui import QImage

    img = image.convertToFormat(QImage.Format_RGBA8888)
    data = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(img.height(), img.bytesPerLine())
    return data[:, : img.width() * 4].reshape(img.height(), img.width(), 4).copy()


def _image(rgba):
    from PySide6.QtGui import QImage

    h, w = rgba.shape[:2]
    buf = rgba.copy(order="C")
    return (
        QImage(buf.data, w, h, w * 4, QImage.Format_RGBA8888).copy().convertToFormat(QImage.Format_ARGB32_Premultiplied)
    )


def _latin(sheet, ch):
    from PySide6.QtCore import QRect

    place = sheet.rect(ord(ch))
    return None if place is None else _rgba(sheet.image.copy(QRect(*place)))


def _mirrored(rgba):
    """The glyph mirrored left to right around its own ink (outline included), so it keeps its place in the cell."""
    import numpy as np

    cols = np.where((rgba[..., 3] > 0).any(axis=0))[0]
    out = np.zeros_like(rgba)
    if not len(cols):
        return out
    a, b = int(cols[0]), int(cols[-1]) + 1
    out[:, a:b] = rgba[:, a:b][:, ::-1]
    return out


def glyph(sheet, path, letter):
    """The drawn letter as a picture of the sheet's glyph size (as ``sheet.image.copy(rect)`` would give), or None
    when the sheet has no «H» to measure (then the letter is left out)."""
    key = (path, sheet.gw, sheet.gh, letter)
    with _lock:
        if key in _cache:
            return _cache[key]
    try:
        made = _make(sheet, letter)
    except (ValueError, IndexError):
        made = None
    with _lock:
        if len(_cache) > 2048:
            _cache.clear()
        _cache[key] = made
    return made


def _make(sheet, letter):
    import numpy as np

    h_glyph = _latin(sheet, "H")
    if h_glyph is None:
        return None
    m = _Measure(h_glyph)
    gh, gw = h_glyph.shape[:2]
    base = np.zeros((gh, gw, 4), dtype=np.uint8)
    add = np.zeros((gh, gw), dtype=bool)
    x0, x1, y0, y1, s, b, ym = m.x0, m.x1, m.y0, m.y1, m.s, m.b, m.ym
    # Letters with three stems or a ring beside a stem take more of the cell (never past its outline).
    wx0, wx1 = max(m.left, x0 - max(1, s // 3)), min(gw - m.right, x1 + max(1, s // 2) + 1)
    above = max(0, y0 - m.top - 1)  # free rows above the capitals (accents)
    below = max(0, gh - m.bottom - y1)  # free rows under them (tails)
    tail = max(1, min(b + 1, below))

    def box(xa, ya, xb, yb):
        xa, xb = max(0, int(xa)), min(gw, int(xb))
        ya, yb = max(0, int(ya)), min(gh, int(yb))
        if xb > xa and yb > ya:
            add[ya:yb, xa:xb] = True

    def accent_rows(height):
        height = max(1, min(height, above))
        top = max(0, y0 - m.top - 1 - height) if above else 0
        return top, top + height

    cx = (x0 + x1) // 2
    if letter == "Г":
        box(x0, y0, x0 + s, y1)
        box(x0, y0, x1, y0 + b)
    elif letter == "Ґ":
        box(x0, y0, x0 + s, y1)
        box(x0, y0, x1, y0 + b)
        box(x1 - s, max(0, y0 - min(b + 1, above)), x1, y0)
    elif letter == "П":
        box(x0, y0, x0 + s, y1)
        box(x1 - s, y0, x1, y1)
        box(x0, y0, x1, y0 + b)
    elif letter in ("Ш", "Щ"):
        mid = (wx0 + wx1 - s) // 2
        for xa in (wx0, mid, wx1 - s):
            box(xa, y0, xa + s, y1)
        box(wx0, y1 - b, wx1, y1)
        if letter == "Щ":
            box(wx1 - s, y1, wx1, y1 + tail)
    elif letter == "Ц":
        box(x0, y0, x0 + s, y1)
        box(x1 - s, y0, x1, y1)
        box(x0, y1 - b, x1 + s // 2, y1)
        box(x1, y1 - b, x1 + s // 2, y1 + tail)
    elif letter in ("Ч", "У"):
        box(x0, y0, x0 + s, ym + b)
        box(x0, ym, x1, ym + b)
        box(x1 - s, y0, x1, y1)
        if letter == "У":
            box(x0, y1 - b, x1, y1)
    elif letter in ("Ь", "Б"):
        box(x0, y0, x0 + s, y1)
        box(x0, ym, x1, ym + b)
        box(x1 - s, ym, x1, y1)
        box(x0, y1 - b, x1, y1)
        if letter == "Б":
            box(x0, y0, x1, y0 + b)
    elif letter == "Д":
        inner = x0 + max(1, s // 2) + 1
        box(inner, y0, x1, y0 + b)
        box(inner, y0, inner + s, y1)
        box(x1 - s, y0, x1, y1)
        box(wx0, y1 - b, wx1, y1)
        box(wx0, y1, wx0 + s, y1 + tail)
        box(wx1 - s, y1, wx1, y1 + tail)
    elif letter == "Л":
        inner = x0 + max(1, s // 2) + 1
        box(inner, y0, x1, y0 + b)
        box(inner, y0, inner + s, y1)
        box(x0, y1 - b, inner + s, y1)
        box(x1 - s, y0, x1, y1)
    elif letter == "Ф":
        box((wx0 + wx1 - s) // 2, y0, (wx0 + wx1 - s) // 2 + s, y1)
        top, bottom = y0 + b, y1 - b
        box(wx0, top, wx1, top + b)
        box(wx0, bottom - b, wx1, bottom)
        box(wx0, top, wx0 + s, bottom)
        box(wx1 - s, top, wx1, bottom)
    elif letter == "Ю":
        box(wx0, y0, wx0 + s, y1)
        ring = wx0 + s + max(1, s // 2) + 1
        box(wx0, ym, ring, ym + b)
        box(ring, y0, wx1, y0 + b)
        box(ring, y1 - b, wx1, y1)
        box(ring, y0, ring + s, y1)
        box(wx1 - s, y0, wx1, y1)
    elif letter == "З":
        three = _latin(sheet, "3")
        if three is None:
            return None
        base = three
    elif letter in ("И", "Й"):
        n = _latin(sheet, "N")
        if n is None:
            return None
        base = _mirrored(n)
        if letter == "Й":
            top, bottom = accent_rows(b)
            box(cx - (x1 - x0) // 4, top, cx + (x1 - x0) // 4 + 1, bottom)
    elif letter == "Я":
        r = _latin(sheet, "R")
        if r is None:
            return None
        base = _mirrored(r)
    elif letter == "Ж":
        x = _latin(sheet, "X")
        if x is None:
            return None
        base = x
        cols = np.where((x[..., 3] > 128).any(axis=0))[0]
        mid = (int(cols[0]) + int(cols[-1]) + 1 - s) // 2 if len(cols) else cx - s // 2
        box(mid, y0, mid + s, y1)
    elif letter == "Є":
        c = _latin(sheet, "C")
        if c is None:
            return None
        base = c
        box(x0, ym, x0 + max(s + 1, (x1 - x0) * 3 // 4), ym + b)
    elif letter == "Ї":
        i = _latin(sheet, "I")
        if i is None:
            return None
        base = i
        cols = np.where(((i[..., 3] > 128) & (i[..., :3].max(axis=-1) > 100)).any(axis=0))[0]
        sx0, sx1 = (int(cols[0]), int(cols[-1]) + 1) if len(cols) else (cx - s // 2, cx - s // 2 + s)
        top, bottom = accent_rows(b)
        d = max(1, min(s, bottom - top + 1))
        gap = max(1, s // 2)
        box(sx0 - gap - d + s // 2, top, sx0 - gap + s // 2, bottom)
        box(sx1 + gap - s // 2, top, sx1 + gap - s // 2 + d, bottom)
    else:
        return None
    return _image(_compose(base, add, m))


def _compose(base, add, m):
    """The base glyph (its own pixels) with the added bars: each added part gets the font's outline (or shadow) where
    the base has nothing, then the font's ink."""
    import numpy as np

    out = base.copy()
    ring = np.zeros_like(add)
    for dy in range(-m.top, m.bottom + 1):
        for dx in range(-m.left, m.right + 1):
            if dx == 0 and dy == 0:
                continue
            shifted = np.zeros_like(add)
            ys = slice(max(0, dy), add.shape[0] + min(0, dy))
            yd = slice(max(0, -dy), add.shape[0] + min(0, -dy))
            xs = slice(max(0, dx), add.shape[1] + min(0, dx))
            xd = slice(max(0, -dx), add.shape[1] + min(0, -dx))
            shifted[ys, xs] = add[yd, xd]
            ring |= shifted
    ring &= ~add
    empty = out[..., 3] == 0
    out[ring & empty] = m.shade
    out[add] = m.ink
    return out
