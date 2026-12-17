"""TargetFrame.qml: the held target's small frame on the main video (owner 2026-12-07; 2026-12-11: a fixed size, 1 × 1 m
at 40 m, never under 12 px), its middle on the target in fit, fill and the wheel zoom; beside it the word «Ціль» or
«Точка» (owner 2026-12-16), no word (inside) / «ціль за кадром» (out) in its place while a followed target is lost."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os
import sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView

import zone_tracker

app = QGuiApplication(sys.argv)


class Zone(QObject):
    # camera_zone as the frame reads it
    changed = Signal()
    v = {'hasTarget': True, 'kind': 'track', 'word': 'Ціль', 'searching': False, 'outside': False}

    def set(self, **values):
        self.v.update(values)
        self.changed.emit()

    hasTarget = Property(bool, lambda self: self.v['hasTarget'], notify=changed)
    kind = Property(str, lambda self: self.v['kind'], notify=changed)
    word = Property(str, lambda self: self.v['word'], notify=changed)
    searching = Property(bool, lambda self: self.v['searching'], notify=changed)
    outside = Property(bool, lambda self: self.v['outside'], notify=changed)


qml = b'''
import QtQuick
Item {
 width: 800; height: 600
 Image {
  id: photo; objectName: "photo"
  anchors.fill: parent; source: "setup-field.jpg"; fillMode: Image.PreserveAspectFit
  layer.enabled: zoom.zoomed
  layer.effect: PictureEffect { zoom: zoom.rect }
  VideoZoom { id: zoom; objectName: "zoom" }
 }
 TargetFrame { objectName: "marks"; video: photo; zoom: zoom }
}
'''
path = Path('_zone_marks_scene.qml')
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
    root = view.rootObject()
    photo = root.findChild(QQuickItem, 'photo')
    marks = root.findChild(QQuickItem, 'marks')
    for _ in range(50):
        app.processEvents()
        if photo.property('sourceSize').width() > 0:
            break
    assert not marks.property('visible'), 'nothing before the capture says where the target is'
    tracker.setShown(0.4, 0.3, 0.2, 0.2)
    app.processEvents()
    assert marks.property('visible')

    def find(it, name):
        if it.objectName() == name:
            return it
        for c in it.childItems():
            hit = find(c, name)
            if hit is not None:
                return hit
        return None

    def corner(i):
        def find(it, name):
            if it.objectName() == name:
                return it
            for c in it.childItems():
                hit = find(c, name)
                if hit is not None:
                    return hit
            return None

        item = find(marks, 'targetCorner%d' % i)
        p = item.mapToItem(marks, 0, 0)
        return p.x(), p.y(), item.property('width')

    # «Вписати»: 1920×1080 in 800×600 → 800×450 from y 75; the target (the middle of the shown part) at (400, 255); the
    # box 0.72 % of 800 px = 5.8 px → its least, 12 px
    assert abs(marks.property('side') - 12) < 1e-6
    x, y, _ = corner(0)
    assert abs(x - 394) < 0.5 and abs(y - 249) < 0.5, (x, y)
    x, y, arm = corner(3)
    assert abs(x + arm - 406) < 0.5 and abs(y + arm - 261) < 0.5, (x, y, arm)
    # «Заповнити»: 1066.7×600 from x −133.3: the target at (400, 240).
    photo.setProperty('fillMode', 2)  # Image.PreserveAspectCrop
    app.processEvents()
    x, y, _ = corner(0)
    assert abs(x - 394) < 0.5 and abs(y - 234) < 0.5, (x, y)
    photo.setProperty('fillMode', 1)  # back to fit
    # The main video's own wheel zoom: 2× around its middle.
    zoom = root.findChild(QQuickItem, 'zoom')
    zoom.setProperty('targetFactor', 2)
    zoom.jump()
    zoom.focusOn(0.5, 0.5)
    app.processEvents()
    x, y, _ = corner(0)
    assert abs(x - ((400 - 200) * 2 - 6)) < 0.5 and abs(y - ((255 - 150) * 2 - 6)) < 0.5, (x, y)
    zoom.setProperty('targetFactor', 1)
    zoom.jump()
    # The tracked ground moves: the marks move in the same event.
    tracker.setShown(0.1, 0.5, 0.2, 0.2)
    x, y, _ = corner(0)
    assert abs(x - (160 - 6)) < 0.5 and abs(y - (75 + 270 - 6)) < 0.5, (x, y)
    # The word beside the frame (owner 2026-12-16): «Ціль» followed, «Точка» a fixed place; amber words when lost.
    word = find(marks, 'targetFrameWord')
    assert word.property('visible') and word.property('text') == 'Ціль'
    wx = word.mapToItem(marks, 0, 0).x()
    assert wx > 160 + 6, ('beside the frame, never on it', wx)
    zone.set(kind='point', word='Точка')
    assert word.property('text') == 'Точка'
    zone.set(kind='track', word='Ціль', searching=True)
    assert word.property('text') == '' and not word.property('visible'), 'lost inside the frame: no word'
    zone.set(outside=True)
    assert word.property('text') == 'ціль за кадром'
    zone.set(kind='point', word='Точка', searching=False, outside=False)
    zone.set(hasTarget=False, word='')
    assert not marks.property('visible'), 'nothing held: no frame'
    zone.set(hasTarget=True, kind='track', word='Ціль')
    tracker.clearShown()
    assert not marks.property('visible')
    out = os.environ.get('ZONE_MARKS_SHOT')
    if out:
        photo.setProperty('fillMode', 2)
        view.setResizeMode(QQuickView.SizeRootObjectToView)
        view.resize(1280, 720)
        tracker.setShown(0.52, 0.42, 1 / 3, 1 / 3)
        for _ in range(20):
            app.processEvents()
        view.grabWindow().save(out)
    print('ok')
finally:
    path.unlink()
"""


def test_the_target_frame_follows_the_target_in_fit_fill_and_zoom_and_says_what_it_is():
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
