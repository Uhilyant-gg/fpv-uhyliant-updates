"""Draws the wiring pictures of «Прошити через адаптер» (owner, 2.0.45 tests: like the real devices).

Our own drawings, made to look like the common parts: the red CP2102 «USB TO TTL» adapter, the back of the
SSC30KQ camera module with its RX1 / TX1 pads, the black CH341A programmer with its SOIC-8 clip. The SVG is
written here and rendered to PNG (twice the size, for sharp lines) with Qt, so the station needs no SVG support.

    python tools/build_flash_art.py   →  src/app/flashart/*.png
"""

from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "app" / "flashart"
W, H = 760, 260
FONT = "font-family='Segoe UI, Arial, sans-serif'"


def svg(body, h=H):
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{W}' height='{h}' viewBox='0 0 {W} {h}'>"
        "<defs>"
        "<linearGradient id='metal' x1='0' y1='0' x2='0' y2='1'><stop offset='0' stop-color='#f2f4f6'/>"
        "<stop offset='0.5' stop-color='#b9c0c7'/><stop offset='1' stop-color='#e3e7ea'/></linearGradient>"
        "<linearGradient id='redpcb' x1='0' y1='0' x2='0' y2='1'><stop offset='0' stop-color='#d7263d'/>"
        "<stop offset='1' stop-color='#a1121f'/></linearGradient>"
        "<linearGradient id='blackpcb' x1='0' y1='0' x2='0' y2='1'><stop offset='0' stop-color='#2b2f33'/>"
        "<stop offset='1' stop-color='#121416'/></linearGradient>"
        "<linearGradient id='greenpcb' x1='0' y1='0' x2='0' y2='1'><stop offset='0' stop-color='#1f6f43'/>"
        "<stop offset='1' stop-color='#11472a'/></linearGradient>"
        "<linearGradient id='gold' x1='0' y1='0' x2='1' y2='1'><stop offset='0' stop-color='#ffe08a'/>"
        "<stop offset='1' stop-color='#c99a2e'/></linearGradient>"
        "<filter id='sh' x='-10%' y='-10%' width='130%' height='140%'><feDropShadow dx='2' dy='4' stdDeviation='3' "
        "flood-color='#000' flood-opacity='0.45'/></filter>"
        "</defs>" + body + "</svg>"
    )


def text(x, y, s, size=13, color="#e6edf3", weight="normal", anchor="start"):
    return (
        f"<text x='{x}' y='{y}' font-size='{size}' fill='{color}' font-weight='{weight}' "
        f"text-anchor='{anchor}' {FONT}>{s}</text>"
    )


def usb_plug(x, y, w=46, h=34):
    return (
        f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='2' fill='url(#metal)' stroke='#8a939b'/>"
        f"<rect x='{x + 8}' y='{y + 9}' width='8' height='5' fill='#5b6470'/>"
        f"<rect x='{x + 8}' y='{y + h - 14}' width='8' height='5' fill='#5b6470'/>"
    )


def chip(x, y, w, h, label, pins=4, color="#151719"):
    s = f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='2' fill='{color}' stroke='#3a3f44'/>"
    for i in range(pins):
        px = x + (i + 0.5) * w / pins - 2
        s += f"<rect x='{px:.1f}' y='{y - 4}' width='4' height='4' fill='#c9ced3'/>"
        s += f"<rect x='{px:.1f}' y='{y + h}' width='4' height='4' fill='#c9ced3'/>"
    s += f"<circle cx='{x + 5}' cy='{y + 5}' r='1.8' fill='#6b7178'/>"
    return s + text(x + w / 2, y + h / 2 + 4, label, 9, "#aeb6bd", anchor="middle")


def cp2102(x, y):
    """The common red «USB TO TTL» CP2102 board; returns where its header pins are."""
    s = f"<g filter='url(#sh)'>{usb_plug(x, y + 22)}"
    s += f"<rect x='{x + 44}' y='{y}' width='190' height='78' rx='5' fill='url(#redpcb)'/>"
    s += chip(x + 92, y + 22, 34, 34, "CP2102", 6)
    s += f"<rect x='{x + 140}' y='{y + 14}' width='8' height='5' fill='#f0f0f0'/><rect x='{x + 140}' y='{y + 58}' width='8' height='5' fill='#f0f0f0'/>"
    s += f"<circle cx='{x + 160}' cy='{y + 16}' r='3' fill='#ff4d4d'/><circle cx='{x + 160}' cy='{y + 62}' r='3' fill='#58ff8a'/>"
    s += text(x + 54, y + 14, "USB TO TTL", 9, "#ffffff", "bold")
    names = ["3V3", "TXD", "RXD", "GND", "+5V"]
    pins = {}
    for i, n in enumerate(names):
        py = y + 9 + i * 14
        s += f"<rect x='{x + 222}' y='{py - 5}' width='12' height='11' fill='#111'/>"
        s += f"<rect x='{x + 226}' y='{py - 2}' width='18' height='4' fill='url(#gold)'/>"
        s += text(x + 218, py + 4, n, 9, "#ffffff", anchor="end")
        pins[n] = (x + 244, py)
    return s + "</g>", pins


def dupont(x1, y1, x2, y2, color):
    mx = (x1 + x2) / 2
    return (
        f"<path d='M{x1},{y1} C{mx},{y1} {mx},{y2} {x2},{y2}' stroke='#000' stroke-opacity='0.35' stroke-width='7' fill='none'/>"
        f"<path d='M{x1},{y1} C{mx},{y1} {mx},{y2} {x2},{y2}' stroke='{color}' stroke-width='4.5' fill='none' stroke-linecap='round'/>"
        f"<rect x='{x1 - 2}' y='{y1 - 5}' width='16' height='10' rx='1' fill='#141414'/>"
    )


def jst(x, y, n, vertical=False):
    """A white JST connector with n pins."""
    w, h = (22, 14 * n + 8) if vertical else (14 * n + 8, 22)
    out = f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='2' fill='#f4f1e8' stroke='#b9b2a0'/>"
    for i in range(n):
        px, py = (x + 7, y + 6 + i * 14) if vertical else (x + 6 + i * 14, y + 7)
        out += f"<rect x='{px}' y='{py}' width='8' height='8' fill='#8f8a7a'/>"
    return out


def camera_back(x, y, size=250):
    """The back of the SSC30KQ module, laid out as on the owner's reference photo (2.0.45 tests): the flat
    cable socket on top, the big «PPT» chip top right, the «USB» connector top left, the 7-pin connector on
    the right, two screws in the middle, the «AUDIO» connector (GND / SPEAKER / MIC / GND) low on the left,
    the heatsink (upright fins) low in the middle, the 5-pin connector at the bottom right and the two tiny
    RX1 / TX1 pads at the bottom edge between the heatsink and that connector.
    Returns the drawing, the pads' point and the left connector's lowest GND box."""

    def u(v):
        return v * size

    s = "<g filter='url(#sh)'>"
    s += f"<rect x='{x}' y='{y}' width='{size}' height='{size}' rx='8' fill='#141618'/>"
    for cx, cy in ((x + 14, y + 14), (x + size - 14, y + 14), (x + 14, y + size - 14), (x + size - 14, y + size - 14)):
        s += f"<circle cx='{cx}' cy='{cy}' r='11' fill='#c8743a'/><circle cx='{cx}' cy='{cy}' r='6' fill='#0d1117'/>"
    # Small parts scattered over the board.
    for fx, fy, fw, fh in (
        (0.38, 0.14, 0.05, 0.03),
        (0.4, 0.21, 0.03, 0.05),
        (0.46, 0.3, 0.06, 0.04),
        (0.55, 0.32, 0.05, 0.03),
        (0.63, 0.31, 0.04, 0.03),
        (0.42, 0.4, 0.04, 0.05),
        (0.6, 0.42, 0.05, 0.04),
        (0.8, 0.53, 0.06, 0.04),
        (0.58, 0.55, 0.04, 0.05),
        (0.66, 0.6, 0.12, 0.06),
        (0.6, 0.7, 0.05, 0.04),
        (0.72, 0.72, 0.06, 0.06),
        (0.6, 0.79, 0.04, 0.04),
        (0.82, 0.7, 0.05, 0.05),
        (0.22, 0.9, 0.24, 0.03),
        (0.33, 0.4, 0.05, 0.06),
    ):
        s += f"<rect x='{x + u(fx):.1f}' y='{y + u(fy):.1f}' width='{u(fw):.1f}' height='{u(fh):.1f}' rx='1' fill='#25292e' stroke='#3a3f45' stroke-width='0.6'/>"
    # The flat cable socket on top.
    s += f"<rect x='{x + u(0.16)}' y='{y + u(0.015)}' width='{u(0.32)}' height='{u(0.07)}' rx='2' fill='#0b0c0d' stroke='#3a3f45'/>"
    for i in range(12):
        s += (
            f"<rect x='{x + u(0.18) + i * u(0.024):.1f}' y='{y + u(0.06):.1f}' width='3' height='5' fill='url(#gold)'/>"
        )
    # The big chip top right and the flash chip on the left.
    s += chip(x + u(0.52), y + u(0.04), u(0.32), u(0.2), "PPT", 8)
    s += chip(x + u(0.2), y + u(0.2), u(0.13), u(0.17), "", 4)
    # Connectors: «USB» top left, 7 pins on the right, 5 pins at the bottom right.
    s += jst(x + u(0.035), y + u(0.14), 4, True)
    s += (
        f"<text x='{x + u(0.165):.1f}' y='{y + u(0.27):.1f}' font-size='7' fill='#8b949e' "
        f"transform='rotate(-90 {x + u(0.165):.1f} {y + u(0.27):.1f})' text-anchor='middle'>USB</text>"
    )
    s += jst(x + size - 32, y + u(0.12), 7, True)
    s += jst(x + u(0.57), y + size - 30, 5)
    # Two screws in the middle.
    for sx in (0.29, 0.73):
        cx, cy = x + u(sx), y + u(0.47)
        s += f"<circle cx='{cx}' cy='{cy}' r='10' fill='#0b0c0d' stroke='#555c63'/>"
        s += f"<path d='M{cx - 5},{cy} h10 M{cx},{cy - 5} v10' stroke='#6e7681' stroke-width='2'/>"
    s += text(x + u(0.07), y + u(0.5), "254 R", 7, "#8b949e")
    # The heatsink, upright fins.
    hx, hy, hw, hh = x + u(0.19), y + u(0.53), u(0.34), u(0.35)
    s += f"<rect x='{hx}' y='{hy}' width='{hw}' height='{hh}' rx='3' fill='url(#alu)' stroke='#8a939b'/>"
    for i in range(1, 7):
        fx = hx + i * hw / 7
        s += f"<line x1='{fx:.1f}' y1='{hy + 4}' x2='{fx:.1f}' y2='{hy + hh - 4}' stroke='#9aa3ab' stroke-width='1.5'/>"
    # The «AUDIO» connector low on the left: GND, SPEAKER, MIC, GND from the top.
    lx, ly = x + u(0.035), y + u(0.58)
    s += jst(lx, ly, 4, True)
    s += (
        f"<text x='{x + u(0.165):.1f}' y='{y + u(0.71):.1f}' font-size='7' fill='#8b949e' "
        f"transform='rotate(-90 {x + u(0.165):.1f} {y + u(0.71):.1f})' text-anchor='middle'>AUDIO</text>"
    )
    s += "</g>"
    names = ["GND", "SPEAKER", "MIC", "GND"]
    top = ly - 6
    for i, n in enumerate(names):
        by = top + i * 24
        s += f"<rect x='{x - 110}' y='{by}' width='92' height='22' fill='#ffffff' stroke='#111'/>"
        s += text(x - 64, by + 16, n, 12, "#111", "bold", "middle")
        s += f"<line x1='{x - 18}' y1='{by + 11}' x2='{lx + 11}' y2='{ly + 10 + i * 14}' stroke='#c9d1d9' stroke-width='1.2'/>"
        if i < 3:
            s += f"<path d='M{x - 124},{by + 6} l9,9 m0,-9 l-9,9' stroke='#f85149' stroke-width='2.5'/>"
    gnd = (x - 110, top + 3 * 24 + 11)
    # The two pads at the bottom edge, between the heatsink and the bottom connector, circled.
    px, py = x + u(0.525), y + u(0.925)
    s += f"<circle cx='{px - 3}' cy='{py + 3}' r='3' fill='url(#gold)'/><circle cx='{px + 3}' cy='{py - 3}' r='3' fill='url(#gold)'/>"
    s += f"<circle cx='{px}' cy='{py}' r='11' fill='none' stroke='#f85149' stroke-width='3'/>"
    s += text(x + size / 2, y - 26, "Модуль камери SSC30KQ", 15, "#e6edf3", "bold", "middle")
    s += text(x + size / 2, y - 8, "(тильна сторона)", 13, "#e6edf3", "bold", "middle")
    return s, (px, py), gnd


def adapter_png():
    body, pins = cp2102(40, 70)
    body += "<path d='M40,109 C10,109 10,200 -10,200' stroke='#20242a' stroke-width='8' fill='none'/>"
    body += text(40, 215, "у USB комп’ютера", 13, "#9aa6b2")
    body += text(40, 50, "Найпоширеніший: червоний «USB TO TTL» на CP2102", 14, "#e6edf3", "bold")
    # The 3.3 V / 5 V jumper on adapters that have one.
    x = 430
    body += f"<rect x='{x}' y='70' width='280' height='110' rx='10' fill='#1c2733' stroke='#30363d'/>"
    body += text(x + 16, 96, "Якщо на адаптері є перемикач напруги:", 12, "#e6edf3")
    body += f"<rect x='{x + 30}' y='112' width='30' height='40' fill='#111'/><rect x='{x + 66}' y='112' width='30' height='40' fill='#111'/>"
    body += f"<rect x='{x + 26}' y='108' width='38' height='48' rx='3' fill='#2f81f7' opacity='0.9'/>"
    body += text(x + 45, 172, "3,3 В", 12, "#3fb950", "bold", "middle") + text(
        x + 81, 172, "5 В", 12, "#9aa6b2", anchor="middle"
    )
    body += text(x + 120, 138, "← перемичка на 3,3 В", 12, "#3fb950")
    return svg(body)


UART_H = 470


def uart_png():
    body, pins = cp2102(20, 340)
    cam, pads, gnd = camera_back(500, 66)
    body += cam
    # A magnifier on the pads (RX1 left, TX1 right), below the module, clear of the labels.
    mx, my = 600, 360
    body += f"<path d='M{pads[0]},{pads[1] + 11} L{pads[0]},{my - 50} L{mx + 12},{my - 26}' stroke='#f2a33a' stroke-width='3' fill='none'/>"
    body += f"<circle cx='{mx}' cy='{my}' r='28' fill='#1a1208' stroke='#f2a33a' stroke-width='3'/>"
    body += f"<circle cx='{mx - 9}' cy='{my + 2}' r='8' fill='url(#gold)'/><circle cx='{mx + 10}' cy='{my - 4}' r='8' fill='url(#gold)'/>"
    by = my + 36
    body += f"<rect x='{mx - 48}' y='{by}' width='48' height='30' fill='#ffffff' stroke='#111'/>"
    body += f"<rect x='{mx}' y='{by}' width='48' height='30' fill='#ffffff' stroke='#111'/>"
    body += text(mx - 24, by + 21, "RX1", 14, "#111", "bold", "middle") + text(
        mx + 24, by + 21, "TX1", 14, "#111", "bold", "middle"
    )
    # The wires: TXD → RX1 (purple), RXD → TX1 (green), GND → the left connector's lowest GND (black).
    tx, ty = pins["TXD"]
    body += f"<path d='M{tx},{ty} L530,{ty} L530,{by + 44} L{mx - 24},{by + 44} L{mx - 24},{by + 30}' stroke='#b48ef5' stroke-width='3' fill='none'/>"
    rx, ry = pins["RXD"]
    body += f"<path d='M{rx},{ry} L518,{ry} L518,{by + 56} L{mx + 24},{by + 56} L{mx + 24},{by + 30}' stroke='#7ee05b' stroke-width='3' fill='none'/>"
    gx, gy = pins["GND"]
    route = f"M{gx},{gy} L{gx + 60},{gy} L{gx + 60},{gnd[1]} L{gnd[0]},{gnd[1]}"
    body += f"<path d='{route}' stroke='#000' stroke-width='4' fill='none'/><path d='{route}' stroke='#6e7681' stroke-width='1' fill='none'/>"
    body += f"<path d='M{pins['3V3'][0] + 6},{pins['3V3'][1] - 6} l12,12 m0,-12 l-12,12' stroke='#f85149' stroke-width='3'/>"
    body += f"<path d='M{pins['+5V'][0] + 6},{pins['+5V'][1] - 6} l12,12 m0,-12 l-12,12' stroke='#f85149' stroke-width='3'/>"
    body += text(10, 30, "TXD → RX1 · RXD → TX1 · GND → GND", 16, "#e6edf3", "bold")
    body += text(10, 54, "3V3 і +5V не під’єднувати (✕): камера живиться від свого джерела.", 12, "#f85149")
    body += text(10, 74, "GND — нижній контакт лівого роз’єму", 12, "#c9d1d9")
    body += text(10, 92, "(GND / SPEAKER / MIC / GND).", 12, "#c9d1d9")
    body += text(10, 116, "RX1 і TX1 — дві крихітні площадки внизу плати,", 12, "#f2cc60")
    body += text(10, 134, "між радіатором і нижнім роз’ємом (обведено):", 12, "#f2cc60")
    body += text(10, 152, "до них треба припаяти тонкі дроти.", 12, "#f2cc60")
    return svg(body, UART_H)


def network_png():
    body = text(20, 30, "Камера і комп’ютер в одній мережі", 15, "#e6edf3", "bold")
    body += "<g filter='url(#sh)'>"
    body += "<rect x='30' y='90' width='130' height='110' rx='12' fill='#30363d'/><circle cx='95' cy='145' r='34' fill='#111'/>"
    body += (
        "<circle cx='95' cy='145' r='22' fill='#1f3a5f'/><circle cx='88' cy='138' r='6' fill='#8ab4f8' opacity='0.7'/>"
    )
    body += "<rect x='300' y='120' width='170' height='54' rx='8' fill='#e9ecef'/>"
    body += "<rect x='320' y='70' width='6' height='52' fill='#c9ced3'/><rect x='444' y='70' width='6' height='52' fill='#c9ced3'/>"
    for i in range(4):
        body += f"<circle cx='{330 + i * 14}' cy='150' r='3' fill='#3fb950'/>"
    body += "<rect x='560' y='80' width='160' height='100' rx='6' fill='#1c2733' stroke='#6e7681'/>"
    body += "<rect x='572' y='92' width='136' height='76' fill='#0d1117'/><rect x='540' y='180' width='200' height='12' rx='4' fill='#6e7681'/>"
    body += "</g>"
    body += "<path d='M160,170 C230,170 230,160 300,160' stroke='#2f81f7' stroke-width='5' fill='none'/>"
    body += "<path d='M470,160 C520,160 520,176 560,176' stroke='#2f81f7' stroke-width='5' fill='none'/>"
    body += text(95, 225, "камера", 13, "#e6edf3", anchor="middle") + text(
        385, 205, "роутер", 13, "#e6edf3", anchor="middle"
    )
    body += text(640, 215, "цей комп’ютер", 13, "#e6edf3", anchor="middle")
    body += text(230, 150, "кабель", 12, "#58a6ff") + text(
        20, 250, "Можна й кабелем від камери одразу в комп’ютер.", 12, "#9aa6b2"
    )
    return svg(body)


def ch341a_png():
    x, y = 60, 60
    body = text(20, 30, "Програматор CH341A: перемичка на 1-2, прищепка — у слот «25 SPI»", 15, "#e6edf3", "bold")
    body += f"<g filter='url(#sh)'>{usb_plug(x - 40, y + 48, 44, 40)}"
    body += f"<rect x='{x}' y='{y}' width='330' height='140' rx='6' fill='url(#blackpcb)'/>"
    body += chip(x + 40, y + 70, 46, 30, "CH341A", 5)
    body += chip(x + 40, y + 24, 26, 18, "1117", 3)
    # The ZIF socket: lever, two rows of 8, with «24» / «25» printed beside the rows.
    zx, zy = x + 140, y + 18
    body += f"<rect x='{zx}' y='{zy}' width='160' height='104' rx='3' fill='#2b8a3e' stroke='#1b5e2a'/>"
    body += f"<rect x='{zx + 150}' y='{zy - 10}' width='8' height='60' rx='3' fill='#e9ecef'/>"
    for row in range(2):
        for i in range(8):
            body += f"<rect x='{zx + 12 + i * 17}' y='{zy + 18 + row * 56}' width='9' height='12' fill='#0d1117'/>"
    body += f"<rect x='{zx + 6}' y='{zy + 12}' width='76' height='80' rx='3' fill='none' stroke='#ffd33d' stroke-width='3'/>"
    body += text(zx + 44, zy + 58, "25 SPI", 12, "#ffd33d", "bold", "middle")
    body += text(zx + 118, zy + 58, "24", 11, "#c9d1d9", anchor="middle")
    # The 3-pin jumper header: the cap on 1-2.
    jx, jy = x + 100, y + 112
    for i in range(3):
        body += f"<rect x='{jx + i * 12}' y='{jy}' width='7' height='7' fill='url(#gold)'/>"
        body += text(jx + 3 + i * 12, jy + 22, str(i + 1), 10, "#ffffff", anchor="middle")
    body += f"<rect x='{jx - 3}' y='{jy - 4}' width='25' height='15' rx='2' fill='#ffd33d'/>"
    body += "</g>"
    body += text(430, 100, "Перемичка (жовта) — на контакти 1 і 2.", 13, "#ffd33d")
    body += text(430, 124, "Прищепку — у ліві 8 гнізд «25 SPI».", 13, "#e6edf3")
    body += text(430, 148, "Червоний провід — до краю з цифрою 1.", 13, "#f85149")
    return svg(body)


def clip_png():
    body = text(
        20, 30, "Прищепка SOIC-8 на мікросхемі пам’яті (25Q128) — живлення камери вимкнене", 15, "#e6edf3", "bold"
    )
    cx, cy = 230, 120
    body += "<g filter='url(#sh)'>"
    body += f"<rect x='{cx - 40}' y='{cy - 30}' width='300' height='150' rx='8' fill='url(#greenpcb)'/>"
    body += chip(cx + 40, cy + 20, 120, 54, "25Q128", 4)
    body += f"<circle cx='{cx + 52}' cy='{cy + 32}' r='4' fill='#e6edf3'/>"
    # The grey clip over the chip, the ribbon with its red wire on pin 1.
    body += f"<rect x='{cx + 30}' y='{cy - 6}' width='140' height='106' rx='10' fill='#8b949e' opacity='0.55' stroke='#d0d7de' stroke-width='2'/>"
    body += "</g>"
    body += f"<path d='M{cx + 46},{cy - 6} C{cx + 30},{cy - 60} {cx - 120},{cy - 40} {cx - 170},{cy - 40}' stroke='#f85149' stroke-width='5' fill='none'/>"
    for i in range(1, 4):
        body += f"<path d='M{cx + 46 + i * 12},{cy - 6} C{cx + 30 + i * 12},{cy - 60 + i * 4} {cx - 120},{cy - 40 + i * 6} {cx - 170},{cy - 40 + i * 6}' stroke='#c9d1d9' stroke-width='4' fill='none'/>"
    body += text(cx + 64, cy + 36, "ключ", 10, "#e6edf3")
    body += text(560, 150, "Точка або виїмка на", 13, "#f85149") + text(560, 168, "корпусі = ніжка 1:", 13, "#f85149")
    body += text(560, 186, "туди червоний провід.", 13, "#f85149")
    body += text(20, cy - 50, "до програматора", 12, "#9aa6b2")
    return svg(body)


HEIGHTS = {"uart": UART_H}
PICTURES = {"adapter": adapter_png, "uart": uart_png, "network": network_png, "ch341a": ch341a_png, "clip": clip_png}


def main():
    from PySide6.QtCore import QByteArray, QRectF
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 - fonts need the application
    OUT.mkdir(parents=True, exist_ok=True)
    for name, make in PICTURES.items():
        renderer = QSvgRenderer(QByteArray(make().encode("utf-8")))
        h = HEIGHTS.get(name, H)
        image = QImage(W * 2, h * 2, QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        renderer.render(painter, QRectF(0, 0, W * 2, h * 2))
        painter.end()
        image.save(str(OUT / f"{name}.png"))
        print(OUT / f"{name}.png")


if __name__ == "__main__":
    main()
