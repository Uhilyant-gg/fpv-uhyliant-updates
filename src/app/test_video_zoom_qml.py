"""VideoZoom.qml: the mouse wheel zooms the picture under the cursor, towards the cursor."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
import time
from pathlib import Path
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QWheelEvent
from PySide6.QtQuick import QQuickView, QQuickItem

app = QGuiApplication(sys.argv)
qml = b'''
import QtQuick
Item {
 width: 800; height: 450
 Rectangle {
  id: picture; objectName: "picture"
  anchors.fill: parent; color: "#305070"
  Text { anchors.centerIn: parent; text: "FPV"; color: "white"; font.pixelSize: 80 }
  layer.enabled: zoom.zoomed
  layer.textureSize: zoom.textureSize(width, height)
  layer.effect: PictureEffect { zoom: zoom.rect }
  VideoZoom { id: zoom; objectName: "zoom" }
 }
 Rectangle {
  width: 400; height: 225; visible: false
  VideoZoom { objectName: "zone2"; centred: true; minFactor: 2 }
 }
}
'''
path = Path('_zoom_scene.qml')
path.write_bytes(qml)
try:
    view = QQuickView()
    view.setSource(QUrl.fromLocalFile(str(path.resolve())))
    assert view.status() == QQuickView.Ready, [e.toString() for e in view.errors()]
    view.show()
    app.processEvents()
    zoom = view.rootObject().findChild(QQuickItem, 'zoom')

    def wheel(x, y, notches):
        pos = QPointF(x, y)
        event = QWheelEvent(pos, view.mapToGlobal(pos), QPoint(0, 0), QPoint(0, 120 * notches),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QGuiApplication.sendEvent(view, event)
        app.processEvents()

    def settle():
        deadline = time.monotonic() + 3
        while zoom.property('animating') and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        assert not zoom.property('animating'), 'the glide ends'

    assert not zoom.property('zoomed')
    wheel(600, 300, 4)
    assert zoom.property('zoomed') and zoom.property('animating'), 'it glides, not jumps'
    assert zoom.property('factor') < 1.25 ** 4 - 1e-3
    samples = []
    while zoom.property('animating'):
        f = zoom.property('factor')
        # All the way through the glide the point under the cursor stays where it is.
        if f > 1.001:
            rx, ry = zoom.property('rx'), zoom.property('ry')
            samples.append(abs(rx + 0.75 / f - 0.75) + abs(ry + (300 / 450) / f - 300 / 450))
        app.processEvents()
        time.sleep(0.005)
    f = zoom.property('factor')
    assert abs(f - 1.25 ** 4) < 1e-6, f
    rx, ry = zoom.property('rx'), zoom.property('ry')
    assert abs(rx + 0.75 / f - 0.75) < 1e-6 and abs(ry + (300 / 450) / f - 300 / 450) < 1e-6, (rx, ry)
    assert samples and max(samples) < 1e-6, samples
    mark = view.rootObject().findChild(QQuickItem, 'videoZoomMark')
    assert mark.property('visible')
    assert view.rootObject().findChild(QQuickItem, 'videoZoomReset') is None, 'the wheel only: no button'
    wheel(600, 300, 40)
    settle()
    assert zoom.property('factor') == 8, 'at most 8×'
    wheel(100, 100, -60)
    settle()
    assert zoom.property('factor') == 1 and zoom.property('rx') == 0, 'all the way out: the whole picture'
    assert not mark.property('visible')
    wheel(0, 0, 2)
    settle()
    assert zoom.property('rx') == 0 and zoom.property('ry') == 0, 'a corner stays inside the picture'

    # The zone window: held on one point, 2…8×, the wheel around that point.
    zone = view.rootObject().findChild(QQuickItem, 'zone2')
    zone.setProperty('targetFactor', 3)
    zone.jump()
    zone.focusOn(0.9, 0.2)
    assert abs(zone.property('rx') - (1 - 1 / 3)) < 1e-6, 'kept inside the picture near its edge'
    zone.focusOn(0.5, 0.5)
    zone.zoomAt(-20, 10, 10)
    deadline = time.monotonic() + 3
    while zone.property('animating') and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert zone.property('factor') == 2, 'never below 2×'
    assert abs(zone.property('rx') - 0.25) < 1e-6 and abs(zone.property('ry') - 0.25) < 1e-6, 'its middle stays'
    print('ok')
finally:
    path.unlink()
"""


def test_video_zoom():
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
