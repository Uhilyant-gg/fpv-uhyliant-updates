"""The zone's state on the camera's window (CameraZoneFrame.qml) and the Z key (ZoneKeys.qml), owner 2026-12-10.

On the screen only: the zoom «×4 авто» in the window's corner; the target lost: an amber frame «ціль втрачено · шукаю…».
Z switches «Показувати зону (збільшення) при захваті» of the one «Захват цілі» tile's ⚙, T the capture."""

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
        self.v = {'hasTarget': True, 'available': True, 'showing': True, 'swapped': False, 'active': True, 'searching': False, 'outside': False,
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
    outside = _p('outside', changed)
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


class Look(QObject):
    # targetLook: T and Z (owner 2026-12-11: Z = «Показувати зону (збільшення) при захваті»), the mark's look
    changed = Signal()
    shape = Property(str, lambda self: 'corners', notify=changed)
    colourHex = Property(str, lambda self: '#9cf0b4', notify=changed)
    opacity = Property(int, lambda self: 60, notify=changed)
    metres = Property(float, lambda self: 1.0, notify=changed)

    @Slot()
    def toggleZone(self):
        calls.append('zone')

    @Slot()
    def toggle(self):
        calls.append('capture')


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
    look = Look()
    view.rootContext().setContextProperty('targetLook', look)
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

    # Z switches «Показувати зону (збільшення) при захваті» (the one tile's ⚙), T the capture; not off the flight screen.
    QTest.keyClick(view, Qt.Key_Z)
    app.processEvents()
    assert calls == ['zone'], calls
    QTest.keyClick(view, Qt.Key_T)
    app.processEvents()
    assert calls == ['zone', 'capture'], calls
    root.setProperty('keys', False)
    QTest.keyClick(view, Qt.Key_Z)
    app.processEvents()
    assert calls == ['zone', 'capture'], calls
    del calls[:]
    calls.append('toggle')  # (the Esc checks below count from here)
    # Esc: the target first (one Esc on the flight screen: it really fires), then what Main.qml goes back from
    root.setProperty('keys', True)
    QTest.keyClick(view, Qt.Key_Escape)
    app.processEvents()
    assert calls == ['toggle', 'clear'] and len(root.property('escapes').toVariant()) == 0, calls
    zone.set(hasTarget=False)
    QTest.keyClick(view, Qt.Key_Escape)
    app.processEvents()
    assert calls == ['toggle', 'clear'] and len(root.property('escapes').toVariant()) == 1, calls

    # The held target's box (owner 2026-12-11): small, a FIXED size (1 × 1 m at 40 m through a 120° lens ≈ 0.72 % of the
    # picture's width, never under 12 px), thin corners only, its middle on the target; lost = a small label beside it.
    zone.set(hasTarget=True, searching=False, outside=False)
    tracker.setShown(0.4, 0.4, 0.25, 0.25)  # the window's part round the target at (0.525, 0.525)
    for _ in range(5):
        app.processEvents()
    marks = find(root, 'marks')
    f = marks.property('frame')
    side = marks.property('side')
    assert abs(marks.property('sideFraction') - 0.0125 / 3 ** 0.5) < 1e-6
    assert abs(side - max(12.0, 0.0125 / 3 ** 0.5 * f.width())) < 1e-6 and side < 20, side
    c0, c3 = find(root, 'zoneBracket0'), find(root, 'zoneBracket3')
    p0, p3 = c0.mapToItem(marks, 0, 0), c3.mapToItem(marks, 0, 0)
    cx = (p0.x() + p3.x() + c3.property('width')) / 2
    cy = (p0.y() + p3.y() + c3.property('height')) / 2
    assert abs(cx - (f.x() + 0.525 * f.width())) < 0.5 and abs(cy - (f.y() + 0.525 * f.height())) < 0.5, (cx, cy)
    assert abs(p3.x() + c3.property('width') - p0.x() - side) < 1e-6, 'the box is side wide'
    assert c0.property('width') == 4 and abs(c0.property('opacity') - 0.6) < 1e-6, 'short, semi-transparent corners'
    # the pilot's shape (targetLook, owner 2026-12-11) is drawn on the video itself
    for shape, part in (('frame', 'targetMarkOutline'), ('circle', 'targetMarkOutline'), ('cross', 'targetMarkCross0'),
                        ('dot', 'targetMarkDot')):
        marks.setProperty('shape', shape)
        app.processEvents()
        assert find(marks, part) is not None and find(marks, part).property('visible'), shape
        assert find(marks, 'zoneBracket0') is None, shape
    marks.setProperty('shape', 'corners')
    app.processEvents()
    c0, c3 = find(root, 'zoneBracket0'), find(root, 'zoneBracket3')
    state = find(root, 'zoneBracketsState')
    assert not state.property('visible'), 'held: no text on or beside the box'
    zone.set(searching=True)
    app.processEvents()
    assert state.property('visible') and state.property('text') == 'шукаю…'
    assert state.property('x') >= p3.x() + c3.property('width'), 'beside the box, not on it'
    zone.set(outside=True)
    app.processEvents()
    assert state.property('text') == 'ціль за кадром'
    zone.set(searching=False, outside=False)

    out = os.environ.get('ZONE_STATE_SHOT')
    if out:
        find(root, 'cameraPicture').setProperty('visible', True)
        zone.set(searching=False, zoomText='×4', autoZoomNow=True)
        tracker.setShown(0.36, 0.40, 0.25, 0.25)
        for _ in range(30):
            app.processEvents()
        view.grabWindow().save(out)  # held: green
        zone.set(searching=True)
        tracker._published = {**tracker._published, 'lost': True}
        tracker.changed.emit()
        for _ in range(30):
            app.processEvents()
        view.grabWindow().save(out.replace('.png', '-lost.png'))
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
