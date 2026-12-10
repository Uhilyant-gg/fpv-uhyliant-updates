"""The flight controller's OSD always covers the whole video (owner, 2026-12-07: «завжди осд на ввесь екран»).

The DisplayPort grid (SD 30×16, HD 50/53×18/20) is laid over the visible picture of the video, edge to edge,
whatever the window's shape; the characters keep their own shape inside the stretched cells."""

import os
import subprocess
import sys
from pathlib import Path

from osd_displayport import CELL_H, CELL_W, cell_width

HERE = Path(__file__).resolve().parent


def test_cell_width_follows_the_cell_shape():
    assert cell_width(600) == CELL_W  # the controller's own shape
    # 1280×720 video, 30×16 grid: a cell 42.7 × 45 px
    assert cell_width(round(1000 * (1280 / 30) / (720 / 16))) == round(CELL_H * 0.948)
    assert cell_width(0) == CELL_W and cell_width("x") == CELL_W and cell_width(None) == CELL_W
    assert cell_width(100) == 8 and cell_width(99999) == 144  # never absurd


RENDER = r"""
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
from osd_displayport import CELL_H, CELL_W, cell_width, render

EIGHT = 0x38  # «8» in Betaflight's analogue default font (12×18 glyphs, enlarged ×2 to a 36 px cell)

def ink_columns(image, row):
    xs = set()
    for y in range(row * CELL_H, (row + 1) * CELL_H):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() > 200:
                xs.add(x)
    return min(xs), max(xs)

for shape in (600, 1111, 333):
    cell_w = cell_width(shape)
    image = render(3, 1, ((0, EIGHT, 0),), "#ffffff", "font", shape, "bf-clarity", 36, "BTFL")
    assert (image.width(), image.height()) == (3 * cell_w, CELL_H), (image.width(), image.height())
    left, right = ink_columns(image, 0)
    middle = (left + right) / 2
    assert abs(middle - 1.5 * cell_w) <= 3.5, ("centred in its cell", cell_w, left, right)
    assert left >= cell_w - 2 and right <= 2 * cell_w + 1, ("inside its cell", cell_w, left, right)
    if shape == 1111:
        native = right - left  # a wider cell: the character keeps its own width
    if shape == 333:
        narrow = right - left
# The narrow cell's character is smaller as a whole: its height shrinks with its width.
image = render(1, 1, ((EIGHT,),), "#ffffff", "font", 333, "bf-clarity", 36, "BTFL")
ys = [y for y in range(CELL_H) for x in range(12) if image.pixelColor(x, y).alpha() > 200]
tall = max(ys) - min(ys)
image = render(1, 1, ((EIGHT,),), "#ffffff", "font", 1111, "bf-clarity", 36, "BTFL")
ys = [y for y in range(CELL_H) for x in range(40) if image.pixelColor(x, y).alpha() > 200]
assert tall < (max(ys) - min(ys)) * 0.8, ("not squashed: smaller in height too", tall, max(ys) - min(ys))
assert narrow < native
print("ok")
"""


OVERLAY = r"""
import sys
from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow

app = QGuiApplication([])
from test_osd_displayport import Clock, DisplayPortScreen, betaflight_frame, write
from osd_displayport import image_provider


def wait(ms):
    # the real event loop: the picture is drawn in Qt's loading thread, which needs Python too
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()

W, H, COLS, ROWS = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
screen = DisplayPortScreen(Clock())
screen.set_canvas(COLS, ROWS)
X = 0x58  # «X»: a full-width character in every corner, the crosshair in the middle
mid_r, mid_c = ROWS // 2, COLS // 2
betaflight_frame(screen, [write(0, 0, [X]), write(0, COLS - 1, [X]), write(ROWS - 1, 0, [X]),
                          write(ROWS - 1, COLS - 1, [X]), write(mid_r, mid_c, [X])])
engine = QQmlEngine()
engine.addImageProvider("fcosd", image_provider(screen))
component = QQmlComponent(engine)
component.setData(b'''
import QtQuick
Rectangle {
 color: "#203040"
 Image { id: photo; objectName: "photo"; anchors.fill: parent; fillMode: Image.PreserveAspectFit; source: "setup-field.jpg" }
 OsdOverlay { id: osd; objectName: "osd"; anchors.fill: parent; anchors.margins: 12; videoItem: photo }
}
''', QUrl.fromLocalFile(sys.argv[5]))
root = component.create()
assert root is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
window.setColor(QColor("black"))
root.setParentItem(window.contentItem())
root.setWidth(W)
root.setHeight(H)
window.resize(W, H)
window.show()
overlay = root.findChild(QQuickItem, "osd")
overlay.setProperty("fcColumns", COLS)
overlay.setProperty("fcRows", ROWS)
overlay.setProperty("fcFrame", 1)
wait(50)
# Turned on only now, with the event loop running: a picture asked for while the scene is being made would wait
# for the main thread's Python (the station too shows the controller's OSD only after it has started).
overlay.setProperty("fcActive", True)
photo = root.findChild(QQuickItem, "photo")
photo.setProperty("opacity", 1.0 if len(sys.argv) > 6 else 0.0)  # the checks look at the OSD alone
for _ in range(100):
    wait(20)
    if photo.property("paintedWidth") > 0:
        break
pw, ph = photo.property("paintedWidth"), photo.property("paintedHeight")
vx, vy = (W - pw) / 2, (H - ph) / 2
area = overlay.property("fcArea")
assert abs(area.x() - (vx - 12)) < 1 and abs(area.y() - (vy - 12)) < 1, (area, vx, vy)
assert abs(area.width() - pw) < 1 and abs(area.height() - ph) < 1, (area, pw, ph)
# The picture itself lies on the video, edge to edge.
picture = None
def walk(item):
    global picture
    for node in item.childItems():
        if node.objectName() == "osdFcPicture":
            picture = node
        walk(node)
walk(overlay)
for _ in range(100):
    wait(20)
    if picture.property("progress") >= 1.0 and picture.property("sourceSize").width() > 0:
        break
assert picture.property("sourceSize").width() > 0, "the picture was drawn"
src = picture.property("source").toString()
assert src.endswith("/font/font/" + str(overlay.property("fcCellShape")) + "/auto/" + str(overlay.property("fcCellPx"))), src
# The pilot's look (owner, 2026-12-08) reaches the picture: ink and outline in the address; the font is the
# controller's own (owner 2026-12-09: no font choice, no opacity).
overlay.setProperty("fcLook", {"ink": "#ffe14d", "outline": "box"})
wait(50)
src = picture.property("source").toString()
assert "/ffe14d/box/" in src and "/auto/" in src, src
assert abs(picture.property("opacity") - 1.0) < 1e-6
overlay.setProperty("fcLook", {})
wait(50)
wait(100)
top_left = picture.mapToItem(root, 0, 0)
assert abs(top_left.x() - vx) < 1 and abs(top_left.y() - vy) < 1, (top_left, vx, vy)
assert abs(picture.width() - pw) < 1 and abs(picture.height() - ph) < 1
image = window.grabWindow()
if len(sys.argv) > 6:
    image.save(sys.argv[6])
cell_w, cell_h = pw / COLS, ph / ROWS

def ink(c, r):
    # pixels of the drawn character (its light ink or dark outline) inside one cell of the grid laid on the video
    x0, y0 = int(vx + c * cell_w), int(vy + r * cell_h)
    n = 0
    for y in range(y0 + 1, int(y0 + cell_h) - 1):
        for x in range(x0 + 1, int(x0 + cell_w) - 1):
            colour = image.pixelColor(x, y)
            if colour.red() > 120 or colour.green() < 20:
                n += 1
    return n

for c, r in ((0, 0), (COLS - 1, 0), (0, ROWS - 1), (COLS - 1, ROWS - 1), (mid_c, mid_r)):
    assert ink(c, r) > 3, ("a character at the grid's cell", c, r, ink(c, r))
# Nothing of the OSD outside the video (the bars of the letterbox stay clean).
if vx > 4 and len(sys.argv) <= 6:
    assert all(
        image.pixelColor(x, y).name() == "#203040" for x in range(0, int(vx) - 1, 3) for y in range(0, H, 7)
    ), "nothing drawn on the black bars"
print("ok")
"""


def run(script, *args):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", script, *map(str, args)],
        cwd=HERE,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    return result


def test_a_character_keeps_its_shape_centred_in_a_stretched_cell():
    run(RENDER)


def test_sd_grid_covers_a_letterboxed_video_edge_to_edge():
    # The owner's window: 1717 px wide, the 16:9 video with black bars left and right.
    run(OVERLAY, 1717, 800, 30, 16, HERE / "FcOsdTest.qml")


def test_hd_grid_covers_a_video_with_bars_above_and_below():
    run(OVERLAY, 1000, 800, 53, 20, HERE / "FcOsdTest.qml")


if __name__ == "__main__":  # a picture for the owner: python test_fc_osd_full_video.py out.png
    print(run(OVERLAY, 1717, 1000, 30, 16, HERE / "FcOsdTest.qml", sys.argv[1]).stdout)


def test_three_choices():
    import pytest
    import station_settings

    assert station_settings.SOURCES == ("auto", "fc", "both", "station")  # «Авто» first (owner 2026-12-10)
    with pytest.raises(ValueError):
        station_settings.validate_station_settings({"osd": {"source": "video"}})
    assert station_settings.validate_station_settings({"osd": {"source": "station"}})["osd"]["source"] == "station"


CHOICES = r"""
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine

app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
overlay.setProperty("fcActive", True)
seen = {}
for source in ("fc", "both", "station"):
    overlay.setProperty("source", source)
    seen[source] = (overlay.property("fcShown"), overlay.property("tilesShown"))
assert seen == {"fc": (True, False), "both": (True, True), "station": (False, True)}, seen
overlay.setProperty("fcActive", False)
overlay.setProperty("source", "fc")
assert overlay.property("tilesShown"), "no OSD from the controller: its data as tiles"
print("ok")
"""


def test_what_each_choice_draws():
    run(CHOICES, HERE / "OsdOverlay.qml")
