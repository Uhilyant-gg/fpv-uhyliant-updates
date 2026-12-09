"""The station's logo over the video (owner 2026-12-09): kept for the station, PNG / SVG checked, a free corner by
itself, and drawn into the recording / broadcast picture."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage

import osd_logo
import station_backup
import data_transfer

SVG = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><rect width="200" height="100" fill="#ff0000"/></svg>'


@pytest.fixture(scope="module", autouse=True)
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QGuiApplication.instance() or QGuiApplication([])


def png(path, w=100, h=50, color=QColor(255, 0, 0, 255)):
    image = QImage(w, h, QImage.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    for x in range(w // 4, w):
        for y in range(h):
            image.setPixelColor(x, y, color)
    image.save(str(path), "PNG")
    return path


def test_a_png_is_kept_with_its_transparency_and_survives_a_restart(tmp_path):
    logo = osd_logo.OsdLogo(tmp_path / "data")
    assert not logo.present and logo.size == 0.1 and logo.opacity == 0.8
    assert (logo.onScreen, logo.inRecording, logo.inBroadcast) == (False, True, True), "owner's defaults"
    assert logo.choose(str(png(tmp_path / "my logo.png")))
    assert logo.present and abs(logo.aspect - 0.5) < 1e-6
    shown = QImage(QUrl(logo.source).toLocalFile())
    assert shown.pixelColor(2, 2).alpha() == 0 and shown.pixelColor(80, 20).red() == 255
    logo.setSize(0.25)
    logo.setOpacity(0.5)
    logo.setShown("screen", True)
    logo.setPosition(12.5, 80)
    stored = json.loads((tmp_path / "data" / osd_logo.FILE).read_text(encoding="utf-8"))
    assert stored["kind"] == "png" and stored["show"]["screen"] is True
    again = osd_logo.OsdLogo(tmp_path / "data")
    assert again.present and again.size == 0.25 and again.opacity == 0.5 and again.position == [12.5, 80]
    assert again.onScreen and again.source == logo.source
    (tmp_path / "my logo.png").unlink()
    assert osd_logo.OsdLogo(tmp_path / "data").present, "the station keeps its own copy"
    again.remove()
    assert not again.present and not list((tmp_path / "data").glob("osd-logo-*.png"))
    assert not osd_logo.OsdLogo(tmp_path / "data").present


def test_svg_is_drawn_once_and_a_new_picture_goes_back_to_a_free_corner(tmp_path):
    logo = osd_logo.OsdLogo(tmp_path)
    logo.setPosition(50, 50)
    (tmp_path / "logo.svg").write_bytes(SVG)
    assert logo.choose(str(tmp_path / "logo.svg")) and logo.position is None
    assert abs(logo.aspect - 0.5) < 0.01
    assert QImage(QUrl(logo.source).toLocalFile()).width() == osd_logo.SVG_WIDTH


def test_what_is_no_logo_is_refused_with_a_reason(tmp_path):
    logo = osd_logo.OsdLogo(tmp_path)
    (tmp_path / "x.png").write_bytes(b"not a picture")
    assert not logo.choose(str(tmp_path / "x.png")) and "PNG" in logo.message and not logo.present
    (tmp_path / "big.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * osd_logo.MAX_BYTES)
    assert not logo.choose(str(tmp_path / "big.png")) and "1,5 МБ" in logo.message
    assert not logo.choose(str(tmp_path / "missing.png")) and logo.message
    (tmp_path / osd_logo.FILE).write_text('{"kind": "png", "data": "%%%", "size": "x"}', encoding="utf-8")
    damaged = osd_logo.OsdLogo(tmp_path)
    assert not damaged.present and damaged.size == osd_logo.SIZE_DEFAULT


def test_the_logo_goes_with_the_data_transfer():
    assert osd_logo.FILE in station_backup.SERVER_FILES
    assert osd_logo.FILE in data_transfer.FILE_LABELS


SCENE = r"""
import QtQuick
import "%(dir)s"
Item {
 width: 640; height: 360
 Item {
  id: overlay
  anchors.fill: parent
  // A station tile in the bottom-right corner: the logo must not lie on it.
  Rectangle { objectName: "osd-battery"; x: 540; y: 300; width: 90; height: 50; color: "green" }
 }
 OsdLogo { id: screenLogo; objectName: "screenLogo"; overlay: overlay; visible: false }
 Item {
  id: composite
  objectName: "composite"
  anchors.fill: parent
  Rectangle { anchors.fill: parent; color: "black" }
  OsdLogo { objectName: "recordLogo"; follow: screenLogo }
 }
}
"""

QML_SCRIPT = r"""
import sys, time
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
import osd_logo
app = QGuiApplication([])
logo = osd_logo.OsdLogo(sys.argv[3])
assert logo.choose(sys.argv[2])
logo.setOpacity(1.0)
view = QQuickView()
view.rootContext().setContextProperty("osdLogo", logo)
view.setSource(QUrl.fromLocalFile(sys.argv[1]))
assert not view.errors(), [e.toString() for e in view.errors()]
view.resize(640, 360); view.show()
for _ in range(20):
    app.processEvents(); time.sleep(0.01)
root = view.rootObject()
screen = root.findChild(object, "screenLogo")
x, y, w, h = (screen.property(k) for k in ("x", "y", "width", "height"))
assert (w, h) == (64, 32), (w, h)  # 10 %% of the width, the picture's shape
assert x > 320 and y < 100, ("the bottom-right corner has a tile: top-right", x, y)
composite = root.findChild(object, "composite")
result = composite.grabToImage()
for _ in range(100):
    app.processEvents()
    if not result.image().isNull():
        break
    time.sleep(0.02)
image = result.image()
inside = image.pixelColor(int(x + w * 0.8), int(y + h / 2))
assert inside.red() > 200 and inside.green() < 60, ("the logo is in the recorded picture", inside.name())
assert image.pixelColor(int(x + 2), int(y + h / 2)).red() < 40, "its transparent part shows the video"
logo.setPosition(10, 50)
app.processEvents()
assert (screen.property("x"), screen.property("y")) == (64, 180), "dragged: where the pilot put it"
print("ok")
"""


def test_the_logo_takes_a_free_corner_and_is_in_the_recorded_picture(tmp_path):
    here = Path(__file__).resolve().parent
    scene = tmp_path / "scene.qml"
    scene.write_text(SCENE % {"dir": here.as_uri()}, encoding="utf-8")
    script = tmp_path / "run.py"
    script.write_text(QML_SCRIPT, encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONPATH=str(here))
    done = subprocess.run(
        [sys.executable, str(script), str(scene), str(png(tmp_path / "logo.png")), str(tmp_path / "data")],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert done.returncode == 0 and "ok" in done.stdout, done.stdout + done.stderr
