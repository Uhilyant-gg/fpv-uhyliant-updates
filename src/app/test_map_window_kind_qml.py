"""The map's window always shows the map, the zone's always the zone (owner, 2.0.64: «Карта» showed a piece of the
video with «8×»). A flight-screen window is reused for whatever opens in its place: the map opened where the zone
was kept the zone's last frame and its 8× zoom over the map."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem

app = QGuiApplication(sys.argv)
import low_latency_player  # noqa: F401 - Uhyliant.Video
from extra_windows import ExtraWindowsRuntime

class Devices(QObject):
    changed = Signal()
    activeId = ""
    activeStreams = []

class Workspace(QObject):
    changed = Signal()
    state = {}

rt = ExtraWindowsRuntime(Devices(), Workspace(), Path(tempfile.mkdtemp()) / "w.json")
rt.setDemo(False)  # a live flight: the zone mirrors the main video's frames
engine = QQmlApplicationEngine()
ctx = engine.rootContext()
ctx.setContextProperty("extraWindows", rt)
ctx.setContextProperty("station", {"videoSharpen": False, "osdSourceMode": "station", "osdFontColor": "white",
    "osdOutline": True, "alertThresholds": {}, "osdElements": {}, "osdEnabledElements": [], "osdPosition": "",
    "osdMarks": [], "osdOpacity": 1, "osdScale": 1})
engine.loadData(b'''
import QtQuick
import QtQuick.Window
import QtMultimedia
Window {
 width: 1200; height: 600; visible: true
 Item {
  anchors.fill: parent
  onWidthChanged: extraWindows.setAspect(width / height)
  onHeightChanged: extraWindows.setAspect(width / height)
  VideoOutput { id: mainOut; objectName: "mainOut"; anchors.fill: parent }
  Repeater {
   model: 3
   ExtraVideoWindow { slot: index; win: extraWindows.windows[index] || ({}); mainSink: mainOut.videoSink; baseZ: 30 + index * 4 }
  }
 }
}
''', QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
assert engine.rootObjects(), "the windows load"
window = engine.rootObjects()[0]

def pump(seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)

def find(name, item=None):
    item = item or window.contentItem()
    if item.objectName() == name:
        return item
    for child in item.childItems():
        found = find(name, child)
        if found is not None:
            return found
    return None

def find_all(name, item=None, out=None):
    out = [] if out is None else out
    item = item or window.contentItem()
    if item.objectName() == name:
        out.append(item)
    for child in item.childItems():
        find_all(name, child, out)
    return out

image = QImage(320, 180, QImage.Format_RGB32); image.fill(QColor("orange"))
find("mainOut").property("videoSink").setVideoFrame(QVideoFrame(image))
pump(0.3)

def shows_map(slot):
    loader = find("extraMap%d" % slot)
    out = find("extraVideoOutput%d" % slot)
    has_map = loader is not None and loader.property("item") is not None
    return has_map and not out.isVisible() and not out.property("videoSink").videoFrame().isValid()

def shows_zone(slot):
    loader = find("extraMap%d" % slot)
    out = find("extraVideoOutput%d" % slot)
    return (loader is None or loader.property("item") is None) and out.isVisible() and out.property("videoSink").videoFrame().isValid()

def zoom_marks():
    return [m for m in find_all("videoZoomMark") if m.isVisible()]

# The zone, zoomed all the way in, then closed: the map opens in the same window.
z = rt.open("zone"); rt.setZoneFactor(8.0); pump(0.4)
assert shows_zone(z), "the zone shows the main video"
rt.close(z); pump(0.2)
m = rt.open("map"); pump(0.4)
assert m == z, ("the map takes the zone's place", m, z)
assert shows_map(m), "the map's window shows the map, not the zone's last frame"
assert not zoom_marks(), "no «8×» left over from the zone"

# Both open: each window its own.
z2 = rt.open("zone"); pump(0.4)
assert z2 != m
assert shows_map(m) and shows_zone(z2), "map and zone side by side, each its own"
assert not zoom_marks(), "the zone's zoom is centred: no mark"

# Back the other way: the map closed, the zone opened where the map was shows the zone.
rt.close(z2); rt.close(m); pump(0.2)
z3 = rt.open("zone"); pump(0.4)
assert shows_zone(z3), "the zone after the map shows the zone"
rt.close(z3); pump(0.2)
m2 = rt.open("map"); pump(0.4)
assert shows_map(m2) and not zoom_marks()
print("ok", flush=True)
import os; os._exit(0)
"""


def test_map_window_shows_the_map_and_the_zone_its_own():
    env = dict(os.environ, QT_QUICK_BACKEND="software")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]
