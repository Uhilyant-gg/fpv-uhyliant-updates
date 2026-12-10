"""A LEFT click on the main video reaches cameraZone.aim (owner 2026-12-11: the target is captured with the left button,
«не правою, а лівою»; 2.1.13: «вікно призумлювання не запускається»), through the OSD's hover areas above it, a right
click does nothing, and a click that opens no window is said on the video (ZoneNotice), never silent."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QPoint, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest

app = QGuiApplication(sys.argv)
aimed = []


class Zone(QObject):
    noticeChanged = Signal()

    def __init__(self):
        super().__init__()
        self._notice = ''

    @Property(str, notify=noticeChanged)
    def notice(self):
        return self._notice

    @Slot(float, float)
    def aim(self, x, y):
        aimed.append((round(x, 2), round(y, 2)))
        self._notice = 'Прошивка камери не має зони: оновіть Uhiles'
        self.noticeChanged.emit()


QML = '''
import QtQuick
Item {
    width: 640; height: 360
    Rectangle {
        id: video
        anchors.fill: parent
        color: "black"
        VideoZoom {
            pickEnabled: true
            onPicked: function (fx, fy) { cameraZone.aim(fx, fy) }
        }
    }
    // the OSD's elements over the video: hover hints only (no button of its own)
    MouseArea { anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
    Item { anchors.fill: parent; HoverHint { text: "OSD" } }
    ZoneNotice { z: 90 }
}
'''

engine = QQmlEngine()
here = Path(os.environ['APP_DIR'])
engine.addImportPath(str(here))
zone = Zone()
engine.rootContext().setContextProperty('cameraZone', zone)
component = QQmlComponent(engine)
component.setData(QML.encode(), QUrl.fromLocalFile(str(here / 'zone_click_test.qml')))
root = component.create()
assert root is not None, component.errorString()
window = QQuickWindow()
window.resize(640, 360)
root.setParentItem(window.contentItem())
window.show()
for _ in range(20):
    app.processEvents()


def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit
    return None


notice = find(root, 'zoneNotice')
assert notice is not None and not notice.property('visible')
QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, QPoint(160, 270))
for _ in range(10):
    app.processEvents()
assert aimed == [], 'a right click does nothing'
QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(160, 270))
for _ in range(10):
    app.processEvents()
assert aimed == [(0.25, 0.75)], aimed
assert notice.property('visible') and 'Uhiles' in find(notice, 'zoneNoticeText').property('text')
print('OK')
"""


def test_a_left_click_reaches_the_zone_and_a_refusal_is_said_on_the_video():
    env = dict(
        os.environ, APP_DIR=str(Path(__file__).parent), QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen")
    )
    done = subprocess.run([sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr
