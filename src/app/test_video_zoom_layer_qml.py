"""VideoZoom.layerSize: an enlarged picture keeps the stream's own pixels in the layer (owner 2026-12-09, «Зона»).

The zone window is smaller than the 720p stream but shows a fifth of it: every stream pixel is enlarged on screen.
The layer must then hold the stream's own pixels, so «Чіткість відео» (Catmull-Rom + sharpening in picture.frag)
works on them — not on a picture the video output had already stretched with plain smoothing.
"""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import QObject, Property, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView, QQuickItem

app = QGuiApplication(sys.argv)

class Station(QObject):
    def __init__(self):
        super().__init__()
        self._sharpen = True
    def _get(self):
        return self._sharpen
    videoSharpen = Property(bool, _get, constant=True)

qml = b'''
import QtQuick
Item {
 width: 1600; height: 900
 // A video output 552x310 showing a 1280x720 stream (the zone window).
 Item {
  objectName: "small"; width: 552; height: 310
  property rect sourceRect: Qt.rect(0, 0, 1280, 720)
  property rect contentRect: Qt.rect(0, 0, 551.1, 310)
  VideoZoom { objectName: "zone"; centred: true; minFactor: 2 }
 }
 // The main video: 1848x1040 showing the same stream.
 Item {
  objectName: "big"; width: 1848; height: 1040
  property rect sourceRect: Qt.rect(0, 0, 1280, 720)
  property rect contentRect: Qt.rect(0, 0, 1848, 1040)
  VideoZoom { objectName: "main" }
 }
}
'''
path = Path('_zoom_layer_scene.qml')
path.write_bytes(qml)
try:
    view = QQuickView()
    station = Station()
    view.rootContext().setContextProperty('station', station)
    view.setSource(QUrl.fromLocalFile(str(path.resolve())))
    assert view.status() == QQuickView.Ready, [e.toString() for e in view.errors()]
    root = view.rootObject()
    zone = root.findChild(QQuickItem, 'zone')
    main = root.findChild(QQuickItem, 'main')

    def layer(z):
        s = z.property('layerSize')
        return round(s.width()), round(s.height())

    # The zone at 2x: 1280/2 = 640 stream pixels in 552 screen pixels: not enlarged, nothing to do.
    zone.setProperty('targetFactor', 2); zone.jump()
    assert not zone.property('upscale')
    # The zone at 5.1x: 251 stream pixels across 552 screen pixels: enlarged 2.2x.
    zone.setProperty('targetFactor', 5.1); zone.jump()
    assert zone.property('upscale'), 'the zone enlarges the stream: the shader does it'
    w, h = layer(zone)
    assert abs(w - 1280) <= 2 and abs(h - 720) <= 2, ('the layer holds the stream as it is', w, h)

    # The main video enlarges at 1x already: the stream's own pixels, also zoomed.
    assert main.property('upscale')
    assert abs(layer(main)[0] - 1280) <= 2 and layer(main)[1] == 720, layer(main)
    main.setProperty('targetFactor', 3); main.jump()
    assert abs(layer(main)[0] - 1280) <= 2 and layer(main)[1] == 720, layer(main)
    print('ok')
finally:
    path.unlink()
"""


def test_enlarged_zone_keeps_the_streams_pixels():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
