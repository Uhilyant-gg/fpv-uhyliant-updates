"""The flight screen's capture keys (TargetKeys.qml) and the held target's frame (TargetFrame.qml), owner 2026-12-11/16.

T switches the capture, Esc releases the held target first (then the flight screen's own Esc); Z does nothing any more
(«Зона» removed). The frame: a fixed small size, the pilot's shape, the word «Ціль» / «Точка» beside it, amber words while
a followed target is lost."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os
import sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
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
        self.v = {'hasTarget': True, 'searching': False, 'outside': False, 'kind': 'track', 'word': 'Ціль'}

    def set(self, **kw):
        self.v.update(kw)
        self.changed.emit()

    hasTarget = _p('hasTarget', changed)
    searching = _p('searching', changed)
    outside = _p('outside', changed)
    kind = _p('kind', changed, str)
    word = _p('word', changed, str)

    @Slot()
    def clearTarget(self):
        calls.append('clear')


class Look(QObject):
    # targetLook: T, the mark's look
    changed = Signal()
    shape = Property(str, lambda self: 'corners', notify=changed)
    colourHex = Property(str, lambda self: '#9cf0b4', notify=changed)
    opacity = Property(int, lambda self: 60, notify=changed)
    metres = Property(float, lambda self: 1.0, notify=changed)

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
 TargetFrame { objectName: "marks"; video: photo }
 TargetKeys { objectName: "keys"; active: parent.keys; onEscaped: escapes.push(1) }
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

    # T the capture; Z nothing («Зона» removed, owner 2026-12-16); not off the flight screen.
    QTest.keyClick(view, Qt.Key_Z)
    app.processEvents()
    assert calls == [], calls
    QTest.keyClick(view, Qt.Key_T)
    app.processEvents()
    assert calls == ['capture'], calls
    root.setProperty('keys', False)
    QTest.keyClick(view, Qt.Key_T)
    app.processEvents()
    assert calls == ['capture'], calls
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
    c0, c3 = find(root, 'targetCorner0'), find(root, 'targetCorner3')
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
        assert find(marks, 'targetCorner0') is None, shape
    marks.setProperty('shape', 'corners')
    app.processEvents()
    c0, c3 = find(root, 'targetCorner0'), find(root, 'targetCorner3')
    state = find(root, 'targetFrameWord')
    assert state.property('visible') and state.property('text') == 'Ціль', 'held: «Ціль» beside the frame'
    zone.set(kind='point', word='Точка')
    app.processEvents()
    assert state.property('text') == 'Точка'
    zone.set(searching=True)
    app.processEvents()
    assert state.property('text') == 'Точка', 'a fixed point is never lost'
    zone.set(kind='track', word='Ціль', searching=False)
    zone.set(searching=True)
    app.processEvents()
    assert not state.property('visible') and state.property('text') == '', 'lost inside the frame: no word'
    assert state.property('x') >= p3.x() + c3.property('width'), 'beside the box, not on it'
    zone.set(outside=True)
    app.processEvents()
    assert state.property('text') == 'ціль за кадром'
    zone.set(searching=False, outside=False)

    out = os.environ.get('TARGET_FRAME_SHOT')
    if out:  # the owner's report: the frame with its word, followed and a fixed point
        tracker.setShown(0.40, 0.42, 0.1, 0.1)
        for kind, word, name in (('track', 'Ціль', '-track'), ('point', 'Точка', '-point')):
            zone.set(kind=kind, word=word)
            for _ in range(30):
                app.processEvents()
            view.grabWindow().save(out.replace('.png', name + '.png'))
    print('ok')
finally:
    path.unlink()
"""


def test_the_capture_keys_and_the_frame_with_its_word():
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
