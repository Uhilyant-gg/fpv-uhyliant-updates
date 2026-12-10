"""The zone's state on the camera's window (CameraZoneFrame.qml) and the Z key (ZoneKeys.qml), owner 2026-12-10.

On the screen only: the zoom «×4 авто» in the window's corner; the target lost: an amber frame «ціль втрачено · шукаю…».
Z switches the zone like the «Зона» tile."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os
import sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QPoint, QPointF, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QWheelEvent
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtTest import QTest

import zone_tracker

app = QGuiApplication(sys.argv)
calls = []


def _p(name, notify, kind=bool):
    return Property(kind, lambda self: self.v[name], notify=notify)


class Zone(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.v = {'hasTarget': True, 'available': True, 'showing': True, 'swapped': False, 'active': True, 'searching': False,
                  'zoomText': '×4', 'autoZoomNow': True,
                  'window': {'valid': True, 'x': 0.7, 'y': 0.7, 'w': 0.3, 'h': 0.3}}

    def set(self, **kw):
        self.v.update(kw)
        self.changed.emit()

    available = _p('available', changed)
    hasTarget = _p('hasTarget', changed)
    showing = _p('showing', changed)
    swapped = _p('swapped', changed)
    active = _p('active', changed)
    searching = _p('searching', changed)
    autoZoomNow = _p('autoZoomNow', changed)
    zoomText = _p('zoomText', changed, str)
    window = _p('window', changed, 'QVariantMap')

    @Slot()
    def toggle(self):
        calls.append('toggle')

    @Slot()
    def clearTarget(self):
        calls.append('clear')

    @Slot(float)
    def zoomBy(self, s):
        calls.append(('zoomBy', s))

    @Slot(str)
    def setPlace(self, p):
        calls.append(('place', p))


qml = b'''
import QtQuick
Item {
 width: 1280; height: 720
 property bool keys: true
 Image {
  id: photo; objectName: "photo"
  anchors.fill: parent; source: "setup-field.jpg"; fillMode: Image.PreserveAspectCrop
 }
 // the screenshot only: what the camera lays into its video (the target enlarged), under the station's marks
 ShaderEffectSource {
  objectName: "cameraPicture"
  visible: false
  x: 0.7 * parent.width; y: 0.7 * parent.height; width: 0.3 * parent.width; height: 0.3 * parent.height
  sourceItem: photo
  sourceRect: Qt.rect(0.36 * parent.width, 0.40 * parent.height, 0.25 * parent.width, 0.25 * parent.height)
 }
 ZoneBrackets { objectName: "marks"; video: photo }
 CameraZoneFrame { objectName: "frame"; video: photo }
 ZoneKeys { objectName: "keys"; active: parent.keys; onEscaped: escapes.push(1) }
 property var escapes: []
}
'''
path = Path('_zone_state_scene.qml')
path.write_bytes(qml)
try:
    tracker = zone_tracker.ZoneTrackerRuntime()
    zone = Zone()
    view = QQuickView()
    view.rootContext().setContextProperty('zoneTracker', tracker)
    view.rootContext().setContextProperty('cameraZone', zone)
    view.setSource(QUrl.fromLocalFile(str(path.resolve())))
    assert view.status() == QQuickView.Ready, [e.toString() for e in view.errors()]
    view.show()
    view.requestActivate()
    root = view.rootObject()
    for _ in range(30):
        app.processEvents()

    def find(item, name):
        if item.objectName() == name:
            return item
        for child in item.childItems():
            hit = find(child, name)
            if hit is not None:
                return hit
        return None

    frame = find(root, 'frame')
    label = find(root, 'cameraZoneZoom')
    search = find(root, 'cameraZoneSearching')
    assert frame.property('visible') and label.property('visible')
    assert label.property('text') == '×4 авто', label.property('text')
    assert not search.property('visible'), 'followed: no amber frame'
    zone.set(searching=True, zoomText='×5,5', autoZoomNow=False)
    app.processEvents()
    assert search.property('visible') and label.property('text') == '×5,5', (search.property('visible'), label.property('text'))
    texts = [t.property('text') for c in search.childItems() for t in c.childItems()]
    assert 'ціль втрачено · шукаю…' in texts, texts
    # The window lies where the camera put it (its bottom-right corner).
    box = find(root, 'cameraZoneFrame')
    p = box.mapToItem(root, 0, 0)
    assert abs(p.x() - 896) < 1 and abs(p.y() - 504) < 1 and abs(box.property('width') - 384) < 1, (p, box.property('width'))

    # The wheel over the window: every notch counts (drone test 2.1.13), parts of a notch are added up.
    def wheel(dy):
        at = QPointF(1000, 600)
        ev = QWheelEvent(at, view.mapToGlobal(at), QPoint(0, 0), QPoint(0, dy), Qt.NoButton, Qt.NoModifier,
                         Qt.NoScrollPhase, False)
        QGuiApplication.sendEvent(view, ev)
        app.processEvents()

    for _ in range(3):
        wheel(40)
    wheel(360)
    wheel(-120)
    assert calls == [('zoomBy', 1.0), ('zoomBy', 3.0), ('zoomBy', -1.0)], calls
    del calls[:]

    # Z switches the zone like the tile; not when the zone is unknown to the camera, not off the flight screen.
    QTest.keyClick(view, Qt.Key_Z)
    app.processEvents()
    assert calls == ['toggle'], calls
    zone.set(available=False)
    QTest.keyClick(view, Qt.Key_Z)
    root.setProperty('keys', False)
    zone.set(available=True)
    QTest.keyClick(view, Qt.Key_Z)
    app.processEvents()
    assert calls == ['toggle'], calls
    # Esc: the target first (one Esc on the flight screen: it really fires), then what Main.qml goes back from
    root.setProperty('keys', True)
    QTest.keyClick(view, Qt.Key_Escape)
    app.processEvents()
    assert calls == ['toggle', 'clear'] and len(root.property('escapes').toVariant()) == 0, calls
    zone.set(hasTarget=False)
    QTest.keyClick(view, Qt.Key_Escape)
    app.processEvents()
    assert calls == ['toggle', 'clear'] and len(root.property('escapes').toVariant()) == 1, calls

    out = os.environ.get('ZONE_STATE_SHOT')
    if out:
        find(root, 'cameraPicture').setProperty('visible', True)
        zone.set(searching=True, zoomText='×4', autoZoomNow=True)
        tracker._published = {**tracker._published, 'lost': True}
        tracker.changed.emit()
        tracker.setShown(0.36, 0.40, 0.25, 0.25)
        for _ in range(30):
            app.processEvents()
        view.grabWindow().save(out)
    print('ok')
finally:
    path.unlink()
"""


def test_the_zone_state_on_its_window_and_the_z_key():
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
