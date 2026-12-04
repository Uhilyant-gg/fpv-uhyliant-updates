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


def svg(body):
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{W}' height='{H}' viewBox='0 0 {W} {H}'>"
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


def camera_back(x, y):
    """The back of the SSC30KQ camera board (38 × 38 mm style): returns the RX1 / TX1 / GND points."""
    s = "<g filter='url(#sh)'>"
    s += f"<rect x='{x}' y='{y}' width='230' height='230' rx='10' fill='url(#greenpcb)'/>"
    for cx, cy in ((x + 16, y + 16), (x + 214, y + 16), (x + 16, y + 214), (x + 214, y + 214)):
        s += f"<circle cx='{cx}' cy='{cy}' r='9' fill='#c9ced3'/><circle cx='{cx}' cy='{cy}' r='5' fill='#0d1117'/>"
    s += chip(x + 70, y + 60, 64, 64, "SSC30KQ", 8)
    s += chip(x + 150, y + 70, 40, 24, "DDR", 5)
    s += chip(x + 150, y + 104, 40, 18, "25Q128", 4)
    # The SPEAKER / MIC connector (white JST) at the bottom edge; its first pin is GND.
    s += f"<rect x='{x + 40}' y='{y + 172}' width='86' height='26' rx='2' fill='#f4f1e8' stroke='#b9b2a0'/>"
    for i in range(4):
        s += f"<rect x='{x + 50 + i * 19}' y='{y + 180}' width='9' height='11' fill='#8f8a7a'/>"
    s += text(x + 83, y + 214, "SPEAKER / MIC", 9, "#ffffff", anchor="middle")
    s += text(x + 54, y + 168, "GND", 9, "#ffffff", anchor="middle")
    # The Ethernet connector on the side.
    s += f"<rect x='{x + 160}' y='{y + 160}' width='54' height='26' rx='2' fill='#f4f1e8' stroke='#b9b2a0'/>"
    s += text(x + 187, y + 200, "ETH", 9, "#ffffff", anchor="middle")
    rx1, tx1 = (x + 40, y + 120), (x + 40, y + 145)
    for (px, py), n in ((rx1, "RX1"), (tx1, "TX1")):
        s += f"<circle cx='{px}' cy='{py}' r='6' fill='url(#gold)' stroke='#7a5d12'/>"
        s += text(px + 10, py + 4, n, 11, "#ffd33d", "bold")
    s += text(x + 115, y - 8, "Камера SSC30KQ — тильна сторона", 12, "#e6edf3", "bold", "middle")
    return s + "</g>", rx1, tx1, (x + 55, y + 185)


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


def uart_png():
    body, pins = cp2102(10, 100)
    cam, rx1, tx1, gnd = camera_back(500, 18)
    body += cam
    body += dupont(*pins["TXD"], *rx1, "#2ea043")
    body += dupont(*pins["RXD"], *tx1, "#f2cc60")
    body += dupont(*pins["GND"], *gnd, "#30363d")
    body += f"<path d='M{pins['3V3'][0] + 6},{pins['3V3'][1] - 6} l12,12 m0,-12 l-12,12' stroke='#f85149' stroke-width='3'/>"
    body += f"<path d='M{pins['+5V'][0] + 6},{pins['+5V'][1] - 6} l12,12 m0,-12 l-12,12' stroke='#f85149' stroke-width='3'/>"
    body += text(10, 30, "TXD → RX1 · RXD → TX1 · GND → GND", 15, "#e6edf3", "bold")
    body += text(10, 52, "3V3 і +5V не під’єднувати (✕): камера живиться від свого джерела", 12, "#f85149")
    body += text(10, 236, "RX1 і TX1 — маленькі площадки: до них треба припаяти дроти", 12, "#f2cc60")
    return svg(body)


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


PICTURES = {"adapter": adapter_png, "uart": uart_png, "network": network_png, "ch341a": ch341a_png, "clip": clip_png}


def main():
    from PySide6.QtCore import QByteArray, QRectF
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 - fonts need the application
    OUT.mkdir(parents=True, exist_ok=True)
    for name, make in PICTURES.items():
        renderer = QSvgRenderer(QByteArray(make().encode("utf-8")))
        image = QImage(W * 2, H * 2, QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        renderer.render(painter, QRectF(0, 0, W * 2, H * 2))
        painter.end()
        image.save(str(OUT / f"{name}.png"))
        print(OUT / f"{name}.png")


if __name__ == "__main__":
    main()
