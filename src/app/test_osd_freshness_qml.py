import os
from pathlib import Path
import subprocess
import sys
import unittest


class OsdFreshnessQmlTests(unittest.TestCase):
    def test_layout_diagnostics_remain_inside_safe_area_across_viewport_shapes(self):
        script = """
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
if overlay is None:
    raise RuntimeError([error.toString() for error in component.errors()])
window = QQuickWindow()
overlay.setParentItem(window.contentItem())
overlay.setProperty('editing', True)
overlay.setProperty('enabledElements', {'homeDistance': True})
window.show()
for width, height in ((1280, 720), (1024, 768), (600, 600), (480, 854), (300, 600)):
    window.resize(width, height)
    overlay.setWidth(width); overlay.setHeight(height)
    app.processEvents()
    overlay.refreshLayoutIssues()
    assert overlay.property('layoutIssues').toVariant() == [], (width, height, overlay.property('layoutIssues').toVariant())
    for name in ('osd-link', 'osd-battery', 'osd-homeDistance'):
        item = next((child for child in overlay.childItems() if child.objectName() == name), None)
        assert item is not None, name
        assert item.x() >= overlay.property('safeMarginX'), (width, height, name, item.x())
        assert item.y() >= overlay.property('safeMarginY'), (width, height, name, item.y())
# Two places saved on the same spot (an old layout): never on one another, the second on the next row.
overlay.setProperty('positions', {'link': [25, 25], 'battery': [25, 25]})
app.processEvents()
overlay.refreshLayoutIssues()
issues = overlay.property('layoutIssues').toVariant()
assert not any(issue.get('kind') == 'overlap' for issue in issues), issues
link = next(c for c in overlay.childItems() if c.objectName() == 'osd-link')
battery = next(c for c in overlay.childItems() if c.objectName() == 'osd-battery')
assert abs(abs(battery.y() - link.y()) - overlay.property('cellH')) < 0.01, (link.y(), battery.y())
overlay.setProperty('positions', {'link': [0, 0]})
app.processEvents()
overlay.refreshLayoutIssues()
issues = overlay.property('layoutIssues').toVariant()
assert any(issue.get('kind') == 'safe-area' and issue.get('name') == 'link' for issue in issues), issues
"""
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        path = str(Path(__file__).with_name("OsdOverlay.qml").resolve())
        result = subprocess.run(
            [sys.executable, "-c", script, path], capture_output=True, text=True, env=env, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_dragging_snaps_and_restores_position_after_resize(self):
        script = """
import sys
from PySide6.QtCore import QUrl, QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest
app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
if overlay is None:
    raise RuntimeError([error.toString() for error in component.errors()])
window = QQuickWindow()
window.resize(800, 600)
overlay.setParentItem(window.contentItem())
overlay.setWidth(800); overlay.setHeight(600); overlay.setProperty('editing', True)
saved = []
def persist(name, x, y):
    saved.append((name, x, y))
    overlay.setProperty('positions', {name: [x, y]})
overlay.positionChanged.connect(persist)
window.show(); app.processEvents()
tile = next((child for child in overlay.childItems() if child.objectName() == 'osd-link'), None)
other = next((child for child in overlay.childItems() if child.objectName() == 'osd-battery'), None)
assert tile is not None and other is not None
# Dragged close to the right of the battery tile: it sticks to it with a small gap, at the same height.
target_x = round(other.x() - tile.width() - 6 - 4)
target_y = round(other.y() + 3)
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(tile.x() + 8), round(tile.y() + 8)))
QTest.mouseMove(window, QPoint(target_x + 8, target_y + 8), 50)
app.processEvents()
# It moves cell by cell of the OSD's own grid (a character wide, a line high): elements always line up.
cw, ch = overlay.property('cellW'), overlay.property('cellH')
assert abs(tile.x() / cw - round(tile.x() / cw)) < 0.01, tile.x()
assert abs(tile.y() / ch - round(tile.y() / ch)) < 0.01, tile.y()
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(target_x + 8, target_y + 8))
app.processEvents()
assert saved and saved[0][0] == 'link', saved
name, x, y = saved[0]
assert 0 < x < 100 and 0 < y < 100, saved
# Dropped on top of another tile: it moves to a free spot instead of covering it.
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(tile.x() + 8), round(tile.y() + 8)))
QTest.mouseMove(window, QPoint(round(other.x() + 10), round(other.y() + 8)), 50)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(other.x() + 10), round(other.y() + 8)))
app.processEvents()
overlap = tile.x() < other.x() + other.width() and tile.x() + tile.width() > other.x() and tile.y() < other.y() + other.height() and tile.y() + tile.height() > other.y()
assert not overlap, (tile.x(), tile.y(), other.x(), other.y())
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(tile.x() + 8), round(tile.y() + 8)))
QTest.mouseMove(window, QPoint(790, 590), 50)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(790, 590))
app.processEvents()
assert tile.x() + tile.width() <= overlay.width() + 0.01, (tile.x(), tile.width(), overlay.width())
old_x = tile.x()
overlay.setWidth(1000); app.processEvents()
assert tile.x() > old_x, (tile.x(), old_x)
# Anywhere on the screen, to the very edge (no margin kept free).
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(tile.x() + 8), round(tile.y() + 8)))
QTest.mouseMove(window, QPoint(2, 300), 50)
app.processEvents()
assert tile.x() == 0, tile.x()
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(2, 300))
app.processEvents()
assert tile.x() == 0, tile.x()
"""
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        path = str(Path(__file__).with_name("OsdOverlay.qml").resolve())
        result = subprocess.run(
            [sys.executable, "-c", script, path], capture_output=True, text=True, env=env, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_real_qml_hides_expired_values_and_distinguishes_unknown(self):
        script = """
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
if overlay is None:
    raise RuntimeError([error.toString() for error in component.errors()])
overlay.setProperty('telemetry', {'connected': True, 'freshness': {'altitude': False, 'gpsFix': False}, 'gpsFix': 3})
assert overlay.telemetryText('altitude', 123, ' м', 0) == 'застаріло'
assert overlay.gpsFixDisplay() == 'застаріло'
assert overlay.telemetryText('heading', None, '°', 0) == '—'
overlay.setProperty('telemetry', {'connected': True, 'freshness': {'altitude': True}})
assert overlay.telemetryText('altitude', 123, ' м', 0) == '123 м'
overlay.setProperty('telemetry', {'connected': False})
assert overlay.telemetryText('altitude', 123, ' м', 0) == '—'
overlay.setProperty('telemetry', {'connected': True, 'linkQuality': 98, 'rssiDbm': -72, 'freshness': {'linkQuality': True, 'rssiDbm': True}})
assert overlay.linkDetails() == ' · якість 98% · -72 дБм', overlay.linkDetails()
overlay.setProperty('telemetry', {'connected': True, 'freshness': {'linkQuality': False}})
assert overlay.linkDetails() == ' · якість застаріло', overlay.linkDetails()
overlay.setProperty('telemetry', {'connected': True})
assert overlay.linkDetails() == '', overlay.linkDetails()
overlay.setProperty('telemetry', {'connected': True, 'heading': 90, 'homeBearing': 0})
assert overlay.homeArrow() == ' ←', overlay.homeArrow()
overlay.setProperty('telemetry', {'connected': True, 'heading': 350, 'homeBearing': 40})
assert overlay.homeArrow() == ' ↗', overlay.homeArrow()
overlay.setProperty('telemetry', {'connected': True, 'heading': 0, 'homeBearing': 180, 'freshness': {'homeBearing': False}})
assert overlay.homeArrow() == '', overlay.homeArrow()
overlay.setProperty('telemetry', {'connected': True, 'heading': 0, 'homeBearing': None})
assert overlay.homeArrow() == '', overlay.homeArrow()
"""
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        path = str(Path(__file__).with_name("OsdOverlay.qml").resolve())
        result = subprocess.run(
            [sys.executable, "-c", script, path], capture_output=True, text=True, env=env, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_optional_osd_widgets_follow_individual_visibility_and_attitude_freshness(self):
        script = """
import sys
from PySide6.QtCore import QObject, QPoint, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest
app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
if overlay is None:
    raise RuntimeError([error.toString() for error in component.errors()])
window = QQuickWindow()
window.resize(800, 600)
overlay.setParentItem(window.contentItem())
overlay.setWidth(800); overlay.setHeight(600); overlay.setProperty('editing', True)
reticle = overlay.findChild(QObject, 'osd-reticle')
horizon = overlay.findChild(QObject, 'osd-horizon')
assert reticle is not None and horizon is not None
overlay.setProperty('enabledElements', {'reticle': True, 'horizon': True, 'battery': False, 'homeDistance': True})
overlay.setProperty('telemetry', {'connected': True, 'roll': 12, 'pitch': -4, 'homeDistance': 80})
saved = []
overlay.positionChanged.connect(lambda name, x, y: saved.append((name, x, y)))
window.show()
app.processEvents()
assert reticle.property('visible') and horizon.property('visible')
assert overlay.findChild(QObject, 'osd-battery') is None
# The reticle and the horizon stay in the centre: dragging does not move them, saved places are ignored.
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, QPoint(400, 300))
QTest.mouseMove(window, QPoint(520, 390), 50)
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(520, 390))
app.processEvents()
assert not [x for x in saved if x[0] in ('reticle', 'horizon')], saved
overlay.setProperty('positions', {'reticle': [10, 10], 'horizon': [80, 80]})
app.processEvents()
for item in (reticle, horizon):
    assert abs(item.x() + item.width() / 2 - 400) < 1 and abs(item.y() + item.height() / 2 - 300) < 1, (item.x(), item.y())
# Their look comes from the OSD settings: another shape and size redraws them.
overlay.setProperty('marks', {'reticle': {'shape': 'brackets', 'size': 'large'}, 'horizon': {'type': 'ladder'}})
app.processEvents()
assert reticle.width() > 50 and abs(reticle.x() + reticle.width() / 2 - 400) < 1
overlay.setProperty('telemetry', {'connected': True, 'freshness': {'roll': False}, 'roll': 12, 'pitch': -4})
app.processEvents()
unavailable = horizon.findChild(QObject, 'osd-horizon-unavailable')
assert unavailable is not None and unavailable.property('visible')
"""
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        path = str(Path(__file__).with_name("OsdOverlay.qml").resolve())
        result = subprocess.run(
            [sys.executable, "-c", script, path], capture_output=True, text=True, env=env, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()


def test_source_modes_show_the_controller_screen_or_the_tiles():
    script = """
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
overlay.setProperty('width', 800); overlay.setProperty('height', 450)
overlay.setProperty('telemetry', {'connected': True, 'batteryVoltage': 14.0, 'batteryRemaining': 15, 'linkQuality': 60,
                                  'freshness': {'batteryVoltage': True, 'batteryRemaining': True, 'linkQuality': True}})
overlay.setProperty('thresholds', {'linkQualityMin': 50, 'cellCount': 0, 'cellVoltageMin': 3.5})
# 15 % left is no warning by itself (owner 2026-12-10: the voltage per cell is the battery warning).
assert overlay.tileLevel('battery') == '' and overlay.tileLevel('link') == 'warn' and overlay.tileLevel('gps') == ''
overlay.setProperty('thresholds', {'linkQualityMin': 50, 'cellCount': 4, 'cellVoltageMin': 3.6})
assert overlay.tileLevel('battery') == 'bad', '3,50 В на банку under 3,6'
assert overlay.property('tilesShown') and not overlay.property('fcShown'), 'no controller screen yet: tiles'
overlay.setProperty('fcActive', True)
app.processEvents()
assert overlay.property('fcShown') and not overlay.property('tilesShown'), 'fc: the controller screen alone'
overlay.setProperty('source', 'both')
assert overlay.property('fcShown') and overlay.property('tilesShown')
overlay.setProperty('source', 'video')
assert not overlay.property('fcShown') and not overlay.property('tilesShown')
overlay.setProperty('editing', True)
assert overlay.property('tilesShown'), 'arranging always shows the tiles'
overlay.setProperty('fontColor', 'yellow')
assert overlay.property('textColor').name() == '#ffe14d'
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    path = str(Path(__file__).with_name("OsdOverlay.qml").resolve())
    result = subprocess.run([sys.executable, "-c", script, path], capture_output=True, text=True, env=env, timeout=30)
    assert result.returncode == 0, result.stderr


def test_a_tile_keeps_moving_while_the_telemetry_updates():
    # The tile list is rebuilt on every telemetry update (5 times a second in flight and in the set-up);
    # the tiles must stay, or the one under the mouse is re-created and the drag is cut short.
    script = """
import sys
from PySide6.QtCore import QPoint, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest
app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
window = QQuickWindow(); window.resize(800, 600)
overlay.setParentItem(window.contentItem())
overlay.setWidth(800); overlay.setHeight(600); overlay.setProperty('editing', True)
overlay.setProperty('telemetry', {'connected': True, 'altitude': 10})
saved = []
def persist(name, x, y):
    saved.append((name, x, y))
    overlay.setProperty('positions', {name: [x, y]})
overlay.positionChanged.connect(persist)
window.show(); app.processEvents()
tile = next(c for c in overlay.childItems() if c.objectName() == 'osd-altitude')
start = (tile.x(), tile.y())
QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(tile.x() + 8), round(tile.y() + 8)))
for i in range(1, 9):
    overlay.setProperty('telemetry', {'connected': True, 'altitude': 10 + i})  # a new sample mid-drag
    QTest.mouseMove(window, QPoint(round(start[0] + 8 + 30 * i), round(start[1] + 8 - 20 * i)), 16)
    app.processEvents()
QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(round(start[0] + 248), round(start[1] - 152)))
app.processEvents()
assert saved and saved[-1][0] == 'altitude', saved
assert tile.x() > start[0] + 100 and tile.y() < start[1] - 50, (start, tile.x(), tile.y())
assert 'Висота: 18' in tile.property('tileText'), tile.property('tileText')
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    path = str(Path(__file__).with_name("OsdOverlay.qml").resolve())
    result = subprocess.run([sys.executable, "-c", script, path], capture_output=True, text=True, env=env, timeout=30)
    assert result.returncode == 0, result.stderr
