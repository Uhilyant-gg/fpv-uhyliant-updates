"""The flight screen's windows opened from the side panel's ⚙ stand beside their own tile (owner 2026-12-16: «вікно
налаштування звуку чомусь вгорі відкривається» — «Звук з камери» opened at the top, by the camera buttons, while its
tile is at the bottom of the panel).

The real StreamsSidebar under a flight bar, and the two windows of Main.qml with their own `y:` taken from Main.qml."""

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import Property, QMetaObject, QObject, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 — the root is a QQuickWindow

SHOT = sys.argv[1] if len(sys.argv) > 1 else ''
app = QGuiApplication(sys.argv)


class Simple(QObject):
    changed = Signal()

    def __init__(self, **values):
        super().__init__()
        self.values = values


def simple(**values):
    attrs = {k: Property(type(v) if not isinstance(v, (dict, list)) else ('QVariantMap' if isinstance(v, dict) else 'QVariantList'),
                         (lambda name: lambda self: self.values[name])(k), notify=Simple.changed)
             for k, v in values.items()}
    for slot in ('toggle', 'toggleMute'):
        attrs[slot] = Slot()(lambda self: None)
    attrs['setOSDEnabled'] = Slot(bool)(lambda self, on: None)
    attrs['open'] = Slot(str, result=int)(lambda self, s: 0)
    attrs['close'] = Slot(int)(lambda self, i: None)
    return type('Fake', (Simple,), attrs)(**values)


engine = QQmlApplicationEngine()
here = Path(os.environ['APP_DIR'])
engine.addImportPath(str(here))
ctx = engine.rootContext()
ctx.setContextProperty('cameraZone', None)
ctx.setContextProperty('targetLook', None)
ctx.setContextProperty('cameraPip', None)
ctx.setContextProperty('mapTiles', None)
ctx.setContextProperty('extraWindows', simple(sources=[{'id': 'map', 'kind': 'map', 'name': 'Мапа', 'slot': -1, 'number': 0}],
                                              windows=[], openCount=0, mainId='main', mainDeviceId='c1', mainName='Кам 1'))
ctx.setContextProperty('linkMonitor', simple(lost=False))
ctx.setContextProperty('streamWorkspace', simple(state={'primaryId': 'main'}))
ctx.setContextProperty('cameraAudio', simple(available=True, muted=False, playing=True, text='звук грає'))
ctx.setContextProperty('station', simple(osdEnabled=True))
ctx.setContextProperty('landingZoneRuntime', simple(enabled=False))
qml = '''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 width: 1100; height: 720; visible: true
 color: "#2a3340"
 Theme { id: theme }
 Item {
  anchors.fill: parent
  Rectangle { id: flightBar; objectName: "flightBar"; anchors.left: parent.left; anchors.right: parent.right; height: 52; color: "#11161e" }
  StreamsSidebar {
   id: streamsSidebar
   objectName: "streamsSidebar"
   anchors.left: parent.left
   anchors.top: flightBar.bottom
   anchors.bottom: parent.bottom
   width: implicitWidth
   onOpenAudio: audioPopup.open()
   onOpenStreamSettings: function (stream) { streamSettingsPopup.open() }
  }
  Popup {
   id: streamSettingsPopup
   objectName: "streamSettingsPopup"
   closePolicy: Popup.NoAutoClose
   x: streamsSidebar.width + 6
   STREAM_Y
   padding: 0
   background: Rectangle { color: theme.glassDense; border.color: theme.lineStrong; radius: 12 }
   contentItem: Item { implicitWidth: 340; implicitHeight: 420 }
  }
  Popup {
   id: audioPopup
   objectName: "audioPopup"
   closePolicy: Popup.NoAutoClose
   x: streamsSidebar.width + 6
   AUDIO_Y
   padding: 0
   background: Rectangle { color: theme.glassDense; border.color: theme.lineStrong; radius: 12 }
   contentItem: Item {
    implicitWidth: 320; implicitHeight: 170
    Text { x: 16; y: 14; text: "Звук з камери"; color: "white"; font.pixelSize: 15; font.bold: true }
   }
  }
 }
}
'''
qml = qml.replace('STREAM_Y', os.environ['STREAM_Y']).replace('AUDIO_Y', os.environ['AUDIO_Y'])
engine.loadData(qml.encode('utf-8'), here.as_uri() + '/')
assert engine.rootObjects(), 'QML did not load'
window = engine.rootObjects()[0]


def pump(n=20):
    for _ in range(n):
        app.processEvents()


def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit
    return None


pump()
root = window.contentItem()
sound, main = find(root, 'sideSound'), find(root, 'sideMain')
assert sound is not None and sound.property('visible') and main is not None
audio = window.findChild(QObject, 'audioPopup')
settings = window.findChild(QObject, 'streamSettingsPopup')
win_h = window.property('height')

# «Звук з камери»: beside the sound tile, its bottom level with the tile's, whole on the screen.
QMetaObject.invokeMethod(sound, 'settingsRequested')
pump()
assert audio.property('visible')
tile_top = sound.mapToItem(root, 0, 0).y()
tile_bottom = tile_top + sound.property('height')
top, h = audio.property('y'), audio.property('height')
assert tile_top > win_h / 2, ('the sound tile is in the bottom group', tile_top)
assert abs(top + h - tile_bottom) <= 1, ('bottom level with the tile', top, h, tile_bottom)
assert top >= 52 and top + h <= win_h - 6 + 0.5, ('whole on the screen', top, h)
if SHOT:
    window.grabWindow().save(SHOT)
audio.close()
pump()

# «Картинка» of a stream: beside the stream's tile at the top.
QMetaObject.invokeMethod(main, 'settingsRequested')
pump()
assert settings.property('visible')
main_top = main.mapToItem(root, 0, 0).y()
top, h = settings.property('y'), settings.property('height')
assert abs(top - main_top) <= 1, ('beside its tile', top, main_top)
assert top + h <= win_h + 0.5
settings.close()
pump()

# A small window: the sound window moves up to stay whole.
window.setProperty('height', 300)
pump()
QMetaObject.invokeMethod(sound, 'settingsRequested')
pump()
top, h = audio.property('y'), audio.property('height')
assert top >= 52 and top + h <= 300 - 6 + 0.5, ('kept on the screen', top, h)
print('ok')
"""


def popup_y(name):
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    start = main.index('objectName: "%s"' % name)
    return re.search(r"^\s*(y: .*)$", main[start:], re.M).group(1).strip()


def run(shot=""):
    env = dict(
        os.environ,
        QT_QPA_PLATFORM="offscreen",
        QT_QUICK_BACKEND="software",
        PYTHONIOENCODING="utf-8",
        APP_DIR=str(HERE),
        AUDIO_Y=popup_y("audioPopup"),
        STREAM_Y=popup_y("streamSettingsPopup"),
    )
    return subprocess.run(
        [sys.executable, "-", shot],
        input=SCRIPT,
        cwd=HERE,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def test_the_sound_and_picture_windows_open_beside_their_tiles():
    result = run(os.environ.get("SIDEBAR_POPUPS_SHOT", ""))
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]


def test_main_places_them_by_the_side_panel_not_the_flight_bar():
    assert "anchorBottom" in popup_y("audioPopup")
    assert "anchorTop" in popup_y("streamSettingsPopup")
