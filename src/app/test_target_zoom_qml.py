"""TargetZoom.qml: the zoom window of a captured target (owner 2026-12-16 «Разом із захватом»). It opens with a capture
(the right mouse button or the radio's switch) and closes with the release; it shows the target's part of the main
video enlarged, follows a followed target («Стежити за ціллю»), stays on a fixed point («Точка на екрані»), never
stands over the other windows or the OSD, the wheel changes and remembers its zoom, a drag puts it in
another corner."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import math
import os
import sys
import tempfile
import time
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView

import zone_tracker
from target_look import TargetLook

app = QGuiApplication(sys.argv)


class Zone(QObject):
    # camera_zone as the zoom window and the video use it (its own rules: test_camera_zone): a right click captures /
    # releases, the switch's middle aims at the centre, up releases; the target's place goes to zoneTracker.shown
    changed = Signal()

    def __init__(self, tracker):
        super().__init__()
        self.tracker = tracker
        self.held = False
        self.mode = 'track'

    @Slot(float, float)
    def click(self, x, y):
        if self.held:
            self.clearTarget()
        else:
            self.aim(x, y)

    @Slot(float, float)
    def aim(self, x, y):
        self.held = True
        self.tracker.setShown(x - 0.05, y - 0.05, 0.1, 0.1)
        self.changed.emit()

    @Slot()
    def clearTarget(self):
        self.held = False
        self.tracker.clearShown()
        self.changed.emit()

    def setMode(self, mode):
        self.mode = mode
        self.changed.emit()

    def refresh(self):
        pass

    hasTarget = Property(bool, lambda self: self.held, notify=changed)
    kind = Property(str, lambda self: self.mode, notify=changed)
    lostNow = False
    searching = Property(bool, lambda self: self.lostNow, notify=changed)
    outside = Property(bool, lambda self: False, notify=changed)
    word = Property(str, lambda self: ('Ціль' if self.mode == 'track' else 'Точка') if self.held else '', notify=changed)


class Pip(QObject):
    # camera_pip as the zoom window reads it: the thermal picture in a corner of the main video
    changed = Signal()
    v = {'available': True, 'enabled': True, 'corner': 'tr', 'size': 30}

    def set(self, **values):
        self.v.update(values)
        self.changed.emit()

    available = Property(bool, lambda self: self.v['available'], notify=changed)
    enabled = Property(bool, lambda self: self.v['enabled'], notify=changed)
    corner = Property(str, lambda self: self.v['corner'], notify=changed)
    size = Property(int, lambda self: self.v['size'], notify=changed)


qml = b'''
import QtQuick
Item {
 id: area
 width: 1280; height: 720
 Image {
  id: photo; objectName: "photo"
  anchors.fill: parent; source: "setup-field.jpg"; fillMode: Image.PreserveAspectFit
  VideoZoom {
   id: zoom; objectName: "zoom"
   pickEnabled: true
   blockers: [targetZoom]
   onPicked: function (fx, fy) { cameraZone.click(fx, fy) }
  }
 }
 Item {
  id: osd; objectName: "osd"
  anchors.fill: parent
  Rectangle { objectName: "osd-battery"; x: 0; y: 0; width: 0; height: 0; color: "transparent" }
 }
 TargetFrame { video: photo; zoom: zoom }
 TargetZoom { id: targetZoom; objectName: "targetZoom"; video: photo; area: area; osd: osd; z: ZOOM_Z }
 // The main video's own buttons lie over the whole video, as in the flight screen (Main.qml).
 MainVideoTools { z: TOOLS_Z }
}
'''
# The real order of the flight screen: the hover goes only to the topmost item, never to the ones under it.
import re
main = Path('Main.qml').read_text(encoding='utf-8')
def layer(kind):
    return re.search(r'\n +' + kind + r' \{.*?\n +z: ([0-9.]+)', main, re.S).group(1)
qml = qml.replace(b'ZOOM_Z', layer('TargetZoom').encode()).replace(b'TOOLS_Z', layer('MainVideoTools').encode())
path = Path('_target_zoom_scene.qml')
path.write_bytes(qml)
try:
    tracker = zone_tracker.ZoneTrackerRuntime()
    zone = Zone(tracker)
    look = TargetLook(Path(tempfile.mkdtemp()) / 'target-look.json')
    zone.setMode(look.mode)
    pip = Pip()
    view = QQuickView()
    ctx = view.rootContext()
    ctx.setContextProperty('zoneTracker', tracker)
    ctx.setContextProperty('cameraZone', zone)
    ctx.setContextProperty('targetLook', look)
    ctx.setContextProperty('cameraPip', pip)
    view.setSource(QUrl.fromLocalFile(str(path.resolve())))
    assert view.status() == QQuickView.Ready, [e.toString() for e in view.errors()]
    view.show()
    root = view.rootObject()
    photo = root.findChild(QQuickItem, 'photo')
    box = root.findChild(QQuickItem, 'targetZoom')
    battery = root.findChild(QQuickItem, 'osd-battery')
    for _ in range(50):
        app.processEvents()
        if photo.property('sourceSize').width() > 0:
            break

    def settle(seconds=0.15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()

    def crop_middle():
        c = box.property('crop')
        return c.x() + c.width() / 2, c.y() + c.height() / 2

    # 1280×720 fits 1920×1080 exactly: picture point (fx, fy) = item pixel (1280 fx, 720 fy).
    assert not box.property('visible'), 'nothing held: no zoom window'

    # --- the mouse: a right click captures, the window opens on the target; a second one releases, it closes
    # (the right button's own TapHandler → pickAt is tested in test_right_click_capture_qml)
    zoom = root.findChild(QQuickItem, 'zoom')
    zoom.pickAt(500.0, 400.0)
    settle()
    assert zone.hasTarget and zone.kind == 'track'
    assert box.property('visible'), 'a capture opens the zoom window'
    assert box.findChild(QQuickItem, 'targetZoomWord') is None, 'no word beside the target (owner 2026-12-17)'
    assert box.findChild(QQuickItem, 'targetZoomMark') is None, 'no frame in the zoom window (owner 2026-12-17)'
    zone.lostNow = True
    zone.changed.emit()
    settle()
    zone.lostNow = False
    zone.changed.emit()
    mx, my = crop_middle()
    assert abs(mx - 500) < 1 and abs(my - 400) < 1, (mx, my)
    c = box.property('crop')
    assert abs(c.width() - box.property('width') / 3) < 1, ('×3 by default', c.width(), box.property('width'))
    # sharp (owner 2026-12-17 «не чітка»): the cut is copied at the picture's own pixels (1920 px shown 1280 wide:
    # ×1.5), never stretched to the window first, and enlarged by the shader (bicubic + sharpening)
    copy = box.property('copySize')
    assert abs(copy.width() - c.width() * 1.5) <= 1 and abs(copy.height() - c.height() * 1.5) <= 1, (copy, c)
    assert box.findChild(QQuickItem, 'targetZoomSharp') is not None
    # drawn from the bottom up: black, the picture, the label (bench 2.1.53, F11: the black one was on top)
    drawn = [i.objectName() for i in sorted(box.property('recordItem').childItems(), key=lambda i: i.z())]
    assert drawn == ['', 'targetZoomSharp', 'targetZoomFactor'], drawn
    # top left first (opposite «Камера 2 · USB», which opens top right)
    assert box.property('corner') == 'tl', box.property('corner')
    assert box.property('x') < 100 and box.property('y') < 100
    # «Стежити за ціллю»: the tracker moves the target, the window goes with it
    tracker.setShown(0.6 - 0.05, 0.3 - 0.05, 0.1, 0.1)
    settle()
    mx, my = crop_middle()
    assert abs(mx - 768) < 1 and abs(my - 216) < 1, (mx, my)
    # held still (owner 2026-12-17 «тремтіння картинки в вікні зуму»): the window tells the station its cut's size and
    # shows the station's frame with that frame's own cut (turned, scaled), the target where the station says
    cut = tracker._cut
    want = (box.property('width') / 3 / 1280, box.property('height') / 3 / 720)
    assert abs(cut[0] - want[0]) < 1e-3 and abs(cut[1] - want[1]) < 1e-3, (cut, want)
    assert not box.property('steady'), 'no held-still frames yet: it cuts the main video as before'
    tracker._zoom_pose = {'valid': True, 'x': 0.6, 'y': 0.3, 'angle': 0.1, 'scale': 1.2, 'spotX': 0.7, 'spotY': 0.5,
                          'frozen': False, 'frameW': 1920, 'frameH': 1080}
    tracker._zoom_at = time.monotonic() + 5  # (a held-still frame «now»: not stale during the checks)
    tracker._set_zoom_steady(True)
    settle()
    assert box.property('steady')
    sharp = box.findChild(QQuickItem, 'targetZoomSharp')
    assert sharp.property('source').objectName() == 'targetZoomSteadyPicture'
    r = box.property('region')
    z = box.property('steadyZoom')
    # the cut's middle (0.6, 0.3 of 1920×1080) in the copied square, its size ×1.2
    assert abs(r.x() + (z.x() + z.z() / 2) * r.width() - 1152) < 1 and abs(r.y() + (z.y() + z.w() / 2) * r.height() - 324) < 1
    assert abs(z.z() * r.width() - want[0] * 1920 * 1.2) < 1, (z.z() * r.width(), want[0] * 1920 * 1.2)
    assert abs(sharp.property('spin').x() - math.cos(0.1)) < 1e-6 and abs(sharp.property('spin').y() - math.sin(0.1)) < 1e-6
    spot = box.findChild(QQuickItem, 'targetZoomSpot')
    assert abs(spot.property('x') + spot.property('width') / 2 - 0.7 * box.property('width')) < 1
    # the target left the picture: the last picture stays, dimmed (no words: the colour is the signal)
    tracker._zoom_pose = {**tracker._zoom_pose, 'frozen': True}
    tracker.zoomChanged.emit()
    settle(0.4)
    assert box.property('frozen') and box.property('outside')
    assert sharp.property('opacity') < 0.5
    tracker._set_zoom_steady(False)
    settle()
    assert not box.property('steady') and sharp.property('source').objectName() == 'targetZoomPicture'
    zoom.pickAt(700.0, 500.0)
    settle()
    assert not zone.hasTarget and not box.property('visible'), 'a release closes it'

    # --- the radio's switch: middle = capture at the centre, up = release (Main.targetStep)
    zone.aim(0.5, 0.5)
    settle()
    assert box.property('visible')
    mx, my = crop_middle()
    assert abs(mx - 640) < 1 and abs(my - 360) < 1, (mx, my)
    zone.clearTarget()
    settle()
    assert not box.property('visible')

    # --- «Точка на екрані»: the window stays on the fixed point
    look.setMode('point')
    zone.setMode('point')
    zone.aim(0.25, 0.75)
    settle()
    assert zone.kind == 'point' and box.property('visible')
    first = crop_middle()
    assert abs(first[0] - 320) < 1 and abs(first[1] - 540) < 1, first
    for _ in range(3):
        zone.refresh()
        settle()
    assert crop_middle() == first, 'a fixed point does not move'
    zone.clearTarget()
    look.setMode('track')
    zone.setMode('track')

    # --- no composed thermal picture any more (owner 2026-12-16): its old corner moves nothing
    zone.aim(0.5, 0.5)
    settle()
    pip.set(corner='tl')
    settle()
    assert box.property('corner') == 'tl', box.property('corner')
    pip.set(corner='tr')
    settle()
    # an OSD tile in its corner: the next free corner
    battery.setProperty('width', 300)
    battery.setProperty('height', 120)
    box.pick()
    settle()
    assert box.property('corner') == 'tr', box.property('corner')
    battery.setProperty('width', 0)
    battery.setProperty('height', 0)
    box.pick()  # the tile gone: back to the first free corner before the drag below
    settle(0.4)

    # --- the wheel over the window: its zoom, remembered (×1.25 a step); the main video's zoom is untouched
    box.zoomBy(1.0)
    settle()
    assert abs(look.zoom - 3.75) < 1e-6 and zoom.property('targetFactor') == 1
    box.zoomBy(40.0)
    assert look.zoom == 8.0
    box.zoomBy(-40.0)
    assert look.zoom == 2.0
    look.setZoom(3)

    # --- dropped, it stays where it landed: flush with the area's edges near it (owner 2026-12-17: no slit), remembered
    box.setProperty('x', 1000)
    box.setProperty('y', 525)
    settle(0.4)  # (moved by hand here: the glide of a dropped window)
    box.dropAt()
    settle(0.4)
    w, h = box.property('width'), box.property('height')
    assert look.zoomCorner == 'place', look.zoomCorner
    assert abs(box.property('x') - (1280 - w)) < 0.5 and abs(box.property('y') - (720 - h)) < 0.5, (box.property('x'), box.property('y'), w, h)
    box.pick()
    settle(0.4)
    assert abs(box.property('x') - (1280 - w)) < 0.5, 'the pilot\'s place is kept'
    # a free spot in the middle stays as it is
    box.setProperty('x', 400)
    box.setProperty('y', 200)
    settle(0.4)
    box.dropAt()
    settle(0.4)
    assert abs(box.property('x') - 400) < 0.5 and abs(box.property('y') - 200) < 0.5, (box.property('x'), box.property('y'))
    # the auto corner: flush in the corner, no margin
    look.setZoomCorner('auto')
    box.pick()
    settle(0.4)
    assert box.property('corner') == 'tl' and box.property('x') == 0 and box.property('y') == 0, (box.property('x'), box.property('y'))
    look.setZoomCorner('auto')

    # --- like the other windows (owner 2026-12-17): the buttons show under the mouse, a resize keeps the shape (Shift = free)
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    assert zone.hasTarget
    tools = box.findChild(QQuickItem, 'targetZoomTools')
    QTest.mouseMove(view, QPoint(1200, 650))
    settle(0.3)
    assert tools is not None and not tools.property('visible'), 'the buttons hide while the mouse is away'
    look.setZoomCorner('auto')
    look.setZoomLocked(False)
    box.pick()
    settle(0.4)
    bw, bh = box.property('width'), box.property('height')
    QTest.mouseMove(view, QPoint(int(box.property('x') + bw / 2), int(box.property('y') + bh / 2)))
    QTest.mouseMove(view, QPoint(int(box.property('x') + bw / 2 + 3), int(box.property('y') + bh / 2 + 3)))
    settle(0.3)
    assert tools.property('visible'), 'the buttons show under the mouse'
    lock = box.findChild(QQuickItem, 'targetZoomLock')
    spot = lock.mapToItem(root, lock.width() / 2, lock.height() / 2)
    QTest.mouseMove(view, QPoint(int(spot.x()) - 1, int(spot.y())))
    QTest.mouseMove(view, QPoint(int(spot.x()), int(spot.y())))
    settle(0.3)
    assert lock.property('hovered'), 'the button itself is under the mouse, not the window-wide hint'
    assert box.findChild(QQuickItem, 'targetZoomLock') is not None and box.findChild(QQuickItem, 'targetZoomClose') is not None
    # drag the bottom right corner out: the shape stays
    ratio = bw / bh
    x0, y0 = int(box.property('x') + bw - 4), int(box.property('y') + bh - 4)
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, QPoint(x0, y0))
    for step in range(1, 6):
        QTest.mouseMove(view, QPoint(x0 + step * 20, y0 + step * 3))
        settle(0.03)
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, QPoint(x0 + 100, y0 + 15))
    settle(0.4)
    nw, nh = box.property('width'), box.property('height')
    assert nw > bw + 20 and abs(nw / nh - ratio) < 0.03, (bw, bh, nw, nh)
    shot = os.environ.get('TARGET_ZOOM_MOVED_SHOT')
    if shot:
        view.grabWindow().save(shot)
    # (Shift = free shape: QTest cannot send modifiers with mouse moves; the QML skips the keep-shape call then)
    look.setZoomLocked(True)
    # the ✕ releases the target
    box.findChild(QQuickItem, 'targetZoomClose').clicked.emit()
    settle()
    assert not zone.hasTarget, 'the ✕ releases the target and closes the window'
    zone.aim(0.5, 0.5)
    settle()

    out = os.environ.get('TARGET_ZOOM_SHOT')
    if out:
        zone.aim(0.52, 0.45)
        look.setZoomCorner('auto')
        for _ in range(30):
            app.processEvents()
        view.grabWindow().save(out)
    print('ok')
finally:
    path.unlink()
"""


def test_the_zoom_window_comes_with_the_capture_and_follows_it():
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
