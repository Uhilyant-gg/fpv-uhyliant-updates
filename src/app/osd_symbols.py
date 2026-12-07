"""What the flight controllers' OSD font codes mean, as readable signs or short text.

Each firmware has its own font: the same code is a different picture in Betaflight, INAV and ArduPilot. Only
the code → meaning facts are taken from their sources (drivers/osd_symbols.h of Betaflight and INAV,
AP_OSD_Backend.h of ArduPilot); no font picture is copied. One code is one cell on the screen: a short text
(«mAh», «km/h») is squeezed into its cell when drawn, like the controller's own font does.

A code missing from the table is printable ASCII shown as is, else nothing (never a guessed sign).
"""

from __future__ import annotations

# Eight arrows clockwise from up, for an angle in degrees (0 = up / north).
_ARROWS = "↑↗→↘↓↙←↖"


def _arrow(degrees: float) -> str:
    return _ARROWS[round((degrees % 360) / 45) % 8]


# The artificial horizon: one short dash a cell, at one of 9 heights (top 0 … bottom 8); the picture draws it
# as a thin segment at that height, so the cells together make one sloped line, as in the goggles. Steep rolls
# (INAV, ArduPilot) use a vertical dash at one of 6 places across the cell. These are marks, not text: the
# picture draws them (osd_displayport.render), the text view shows the nearest sign (``text``).
HORIZON = "h"
VERTICAL = "v"
_BARS = tuple(f"{HORIZON}{i}" for i in range(9))
_VBARS = tuple(f"{VERTICAL}{i}" for i in range(6))
_BAR_TEXT = "⎺⎺⎻⎻─⎼⎼⎽⎽"


def text(sign_: str) -> str:
    """A cell as plain text: the horizon marks become the nearest line sign."""
    if sign_.startswith(HORIZON):
        return _BAR_TEXT[int(sign_[2:])]
    if sign_.startswith(VERTICAL):
        return "│"
    return sign_


# --- Betaflight (also DJI goggles' font, INAV's DJI mode and ArduPilot with its «Betaflight symbols» option) ---
BETAFLIGHT = {
    0x01: "RS",  # RSSI
    0x02: "◄",  # artificial horizon, right side (also the menu)
    0x03: "►",  # artificial horizon, left side / menu cursor
    0x04: "T",  # throttle
    0x05: "⌂",  # over home
    0x06: "V",
    0x07: "mAh",
    0x08: "°",  # GPS degree (stick overlay top)
    0x09: "•",  # stick overlay
    0x0A: "•",
    0x0B: "+",
    0x0C: "m",
    0x0D: "°F",
    0x0E: "°C",
    0x0F: "ft",
    0x10: "BB",  # blackbox
    0x11: "⌂",  # home
    0x13: "-",  # horizon side marks
    0x14: "↻",  # roll
    0x15: "↕",  # pitch
    0x16: "│",  # stick overlay
    0x17: "─",
    0x18: "N",
    0x19: "S",
    0x1A: "E",
    0x1B: "W",
    0x1C: "┼",  # compass bar
    0x1D: "─",
    0x1E: "SAT",
    0x1F: "",
    0x24: "⚑",  # lap timer
    0x70: "»",  # speed
    0x71: "Σ",  # total distance
    0x72: "─",  # crosshair
    0x73: "✛",
    0x74: "─",
    0x75: "▴",
    0x76: "▾",
    0x79: "◷",  # previous lap
    0x7A: "t°",  # temperature
    0x7B: "LQ",
    0x7D: "km",
    0x7E: "mi",
    0x7F: "↥",  # altitude
    0x89: "LAT",
    0x8A: "[",  # progress bar
    0x8B: "█",
    0x8C: "▌",
    0x8D: "·",
    0x8E: "]",
    0x8F: "]",
    0x90: "█",  # battery, full …
    0x91: "▇",
    0x92: "▆",
    0x93: "▄",
    0x94: "▃",
    0x95: "▂",
    0x96: "▁",  # … empty
    0x97: "▮",  # main battery
    0x98: "LON",
    0x99: "f/s",
    0x9A: "A",
    0x9B: "⏻",  # on time
    0x9C: "✈",  # flight time
    0x9D: "mph",
    0x9E: "km/h",
    0x9F: "m/s",
}
# Direction arrows: 16 steps of 22.5°, south first, then east, north, west.
for _i in range(16):
    BETAFLIGHT[0x60 + _i] = _arrow(180 - _i * 22.5)
for _i in range(9):  # artificial horizon line, 9 heights
    BETAFLIGHT[0x80 + _i] = _BARS[_i]
for _code in range(0xA0, 0x100):  # the logo
    BETAFLIGHT[_code] = ""

# --- INAV's own font (HDZero, Walksnail, DJI WTF OS): 512 codes, page 1 = codes 256–511 ---
INAV = {
    0x01: "RS",
    0x02: "LQ",
    0x03: "LAT",
    0x04: "LON",
    0x05: "AZ",
    0x06: "",
    0x07: "",
    0x08: "SAT",
    0x09: "",
    0x0A: "⌂",
    0x0B: "°",
    0x0C: "HDG",
    0x0D: "↔",  # map scale
    0x0E: "HDOP",
    0x0F: "",
    0x10: "⌂",
    0x11: "RS2",
    0x12: "dB",
    0x13: "dBm",
    0x14: "SNR",
    0x15: "▴",
    0x16: "▾",
    0x1F: "V",
    0x22: "Ah/km",
    0x24: "Ah/mi",
    0x27: "VTX",
    0x60: "mAh",
    0x61: "/NM",
    0x62: "mΩ",
    0x63: "█",
    0x64: "▇",
    0x65: "▆",
    0x66: "▄",
    0x67: "▃",
    0x68: "▂",
    0x69: "▁",
    0x6A: "A",
    0x6B: "mAh",
    0x6C: "/km",
    0x6D: "Wh",
    0x6E: "Wh/km",
    0x6F: "Wh/mi",
    0x70: "Wh/NM",
    0x71: "W",
    0x72: "mW",
    0x73: "kW",
    0x74: "ft",
    0x75: "Σ",
    0x76: "m",
    0x77: "km",
    0x78: "ft",
    0x79: "kft",
    0x7A: "m",
    0x7E: "km",
    0x7F: "ft",
    0x80: "mi",
    0x81: "NM",
    0x82: "m",
    0x83: "km",
    0x84: "mi",
    0x85: "NM",
    0x86: "W→",  # wind, horizontal
    0x87: "W↕",
    0x88: "km/h",
    0x89: "mph",
    0x8A: "kt",
    0x8B: "RPM",
    0x8C: "AS",  # air speed
    0x8D: "ft/s",
    0x8E: "ft/m",
    0x8F: "m/s",
    0x90: "km/h",
    0x91: "mph",
    0x92: "kt",
    0x93: "mAh",
    0x94: "/mi",
    0x95: "T",
    0x96: "°F",
    0x97: "°C",
    0x99: "mAh",
    0x9A: "⏻",
    0x9B: "✈",
    0x9C: "GS",  # glideslope
    0x9D: "WP",
    0x9E: "⏻",
    0x9F: "✈",
    0xA0: "◷",
    0xAB: "A",  # auto throttle
    0xAC: "T",
    0xAD: "\\",  # roll left / level / right
    0xAE: "─",
    0xAF: "/",
    0xB0: "⇡",  # pitch up
    0xBB: "⇣",
    0xBC: "G",
    0xBD: "Gx",
    0xBE: "Gy",
    0xBF: "Gz",
    0xC0: "t°",
    0xC1: "t°",
    0xC8: "N",
    0xC9: "S",
    0xCA: "E",
    0xCB: "W",
    0xCC: "┼",
    0xCD: "─",
    0xCE: "MAX",
    0xCF: "P",  # profile
    0xD0: "↓",  # switch low / mid / high
    0xD1: "–",
    0xD2: "↑",
    0xD3: "Ah",
    0xD4: "GD",  # glide distance
    0xD5: "GT",  # glide time
    0xD6: "mAh",
    0xD7: "/ft",
    0xD8: "mAh",
    0xD9: "/m",
    0xDA: "⏳",  # flight time left
    0xDB: "⏳",
    0xDC: "GC",  # ground course
    0xDD: "⚠",
    0xDE: "GSm",  # minimum ground speed
    0xFB: "TF",  # terrain following
    0xFC: "XTE",
    0xFD: "ADS",
    0xFE: "BB",
    # Page 1.
    0x12C: "◄",
    0x12D: "►",
    0x13A: "─",
    0x13B: "─",
    0x155: "⇈",  # vario
    0x156: "↑",
    0x157: "↓",
    0x158: "⇊",
    0x159: "↥",  # altitude
    0x160: "▁",  # signal 0 … 100 %
    0x161: "▂",
    0x162: "▄",
    0x163: "▆",
    0x164: "█",
    0x165: "⌂",
    0x166: "✛",
    0x167: "DR",  # distance remaining
    0x168: "Σ",
    0x169: "BND",
    0x16A: "MOD",
    0x16B: "·",  # throttle gauge
    0x16C: "▄",
    0x16D: "█",
    0x1A2: "─",  # aircraft crosshair
    0x1A3: "─",
    0x1A4: "✛",
    0x1A5: "─",
    0x1A6: "─",
    0x1AE: "◄",
    0x1AF: "◄◄",
    0x1B0: "◄◄◄",
    0x1B1: "►",
    0x1B2: "►►",
    0x1B3: "►►►",
    0x1B4: "▲",
    0x1B5: "▲▲",
    0x1B6: "▲▲▲",
    0x1B7: "▼",
    0x1B8: "▼▼",
    0x1B9: "▼▼▼",
}
for _i in range(8):  # small direction arrows, clockwise from up
    INAV[0x17 + _i] = _arrow(_i * 45)
for _i in range(10):  # digits with a trailing / leading dot
    INAV[0xA1 + _i] = f"{_i}."
    INAV[0xB1 + _i] = f".{_i}"
for _code in range(0xC2, 0xC8):  # temperature sensors
    INAV[_code] = "t°"
for _code in range(0x101, 0x12A):  # the logo
    INAV[_code] = ""
for _code in range(0x12E, 0x134):  # horizon side marks
    INAV[_code] = "-"
for _i in range(16):  # direction arrows, clockwise from up
    INAV[0x13C + _i] = _arrow(_i * 22.5)
for _i in range(9):  # artificial horizon line, 9 heights
    INAV[0x14C + _i] = _BARS[_i]
for _i in range(6):  # vertical horizon, steep roll
    INAV[0x15A + _i] = _VBARS[_i]
for _base in range(0x190, 0x1A2, 3):  # crosshair styles 3–8: left, centre, right
    INAV[_base], INAV[_base + 1], INAV[_base + 2] = "─", "✛", "─"
for _i, _name in enumerate(("N", "30", "60", "E", "120", "150", "S", "210", "240", "W", "300", "330")):
    INAV[0x1BA + _i] = _name
for _code in range(0x1C6, 0x200):  # pan servo marks and the pilot's logo
    INAV[_code] = ""

# --- ArduPilot's own font (its default over MSP DisplayPort) ---
ARDUPILOT = {
    0x00: "●",  # armed
    0x01: "RS",
    0x06: "V",
    0x07: "mAh",
    0x09: "►",  # side bars
    0x0A: "◄",
    0x0D: "°F",
    0x0E: "°C",
    0x0F: "ft",
    0x11: "-",
    0x12: "-",
    0x13: "-",
    0x14: "-",
    0x15: "-",
    0x16: "W",  # wind
    0x18: "N",
    0x19: "S",
    0x1A: "E",
    0x1B: "W",
    0x1C: "┼",
    0x1D: "─",
    0x1E: "SAT",
    0x1F: "",
    0x22: "↔",  # distance
    0x23: "FLP",
    0x26: "─",
    0x27: "─",
    0x7A: "R",  # radius
    0x7C: "─",  # pitch level
    0x7E: "✛",
    0x89: "HDG",
    0x90: "█",
    0x97: "▮",
    0x99: "f/s",
    0x9A: "A",
    0x9C: "✈",
    0x9F: "m/s",
    0xA1: "km/h",
    0xA2: "⇈",
    0xA3: "↑",
    0xA4: "↓",
    0xA5: "⇊",
    0xA6: "LAT",
    0xA7: "LON",
    0xA8: "°",
    0xA9: "R°",
    0xAA: "°/s",
    0xAB: "Wh",
    0xAE: "W",
    0xAF: "P°",
    0xB0: "mph",
    0xB1: "m",
    0xB3: "ft",
    0xB9: "m",
    0xBA: "km",
    0xBB: "mi",
    0xBC: "◷",
    0xBD: "HDOP",
    0xBE: "",
    0xBF: "⌂",
    0xDA: "-",
    0xDB: "-",
    0xDC: "-",
    0xDD: "-",
    0xDE: "-",
    0xDF: "G",
    0xE0: "RPM",
    0xE1: "AS",
    0xE2: "GS",
    0xE3: "WS",
    0xE4: "VS",
    0xE5: "WP",
    0xE6: "WP↗",
    0xE7: "WP",
    0xE8: "ft/m",
    0xE9: "⊘",  # disarmed
    0xEA: "↻",
    0xEB: "↺",
    0xEC: "⇡",
    0xED: "⇣",
    0xEE: "XTE",
    0xEF: "TER",
    0xF0: "kn",
    0xF1: "NM",
    0xF2: "EFF",
    0xF3: "Ah",
    0xF4: "mW",
    0xF5: "FEN",
    0xF6: "F✕",
    0xF7: "RNG",
    0xF8: "LQ",
    0xF9: "dB",
    0xFA: "dBm",
    0xFB: "SNR",
    0xFC: "ANT",
    0xFD: "→",
    0xFE: "←",
}
for _i in range(16):  # direction arrows, clockwise from up
    ARDUPILOT[0x60 + _i] = _arrow(_i * 22.5)
for _i in range(9):
    ARDUPILOT[0x80 + _i] = _BARS[_i]
for _i in range(6):  # vertical horizon, steep roll
    ARDUPILOT[0xCA + _i] = _VBARS[_i]

TABLES = {"BTFL": BETAFLIGHT, "INAV": INAV, "ARDU": ARDUPILOT}


def table_for(variant: str) -> dict:
    """The font of a firmware by its MSP_FC_VARIANT; Betaflight's when unknown (the most common, also DJI's)."""
    return TABLES.get((variant or "").upper(), BETAFLIGHT)


def sign(code: int, table: dict) -> str:
    """One cell's text for a font code (page included: INAV's codes 256–511)."""
    found = table.get(code)
    if found is not None:
        return found
    if 0x20 <= code < 0x7F:
        return chr(code)
    return ""
