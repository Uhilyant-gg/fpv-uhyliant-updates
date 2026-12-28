"""«Супровід об'єкта» on the camera whose picture was clicked (owner 2026-12-28: «клік супроводу на меншому екрані,
наприклад камера 2, ставить супровід саме на ній»). The real windows (ExtraVideoWindow, extra_windows), TargetSource,
TargetFrame, camera_zone and zone_tracker, wired as Main.qml wires them; a second camera of another size (720x576):

- a right click on camera 2's small window follows the object there, from its frames (the main camera's are refused);
- a right click on the main picture moves the object there (one at a time);
- the pictures swapped while an object is held: the mark stays with its camera, big or small;
- camera 2's picture stopped: lost, said in a line, never over to the main camera; its window gone: released, said."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import sys, tempfile, time
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PySide6.QtCore import QObject, QPoint, QPointF, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem  # noqa: F401 - the window as a QQuickWindow
from PySide6.QtTest import QTest

app = QGuiApplication(sys.argv)
import camera_zone
import low_latency_player
import zone_tracker
from extra_windows import THERMAL_ID, ExtraWindowsRuntime
from target_look import TargetLook
from test_camera_zone import Agent, Connections
from test_camera_zone import Devices as Camera

class Devices(QObject):
    changed = Signal()
    activeId = "cam"
    activeStreams = []

class Workspace(QObject):
    changed = Signal()
    state = {}

class Pip(QObject):
    # camera_pip as the windows read it: a USB video device on the flown camera
    changed = Signal()
    available = listed = True
    label = cannotWhy = pauseWhy = ""
    def set_shown(self, on):
        pass

class Thermal(QObject):
    # camera_thermal as the windows read it («Камера 2 · USB»; its frames are given to the tracker below)
    changed = Signal()
    url = ""
    live = True
    kbps = 0
    def __init__(self):
        super().__init__(); self.pip = Pip(); self.windows = None
    def renew(self, *a):
        return False
    def player_error(self, *a):
        pass

rt = ExtraWindowsRuntime(Devices(), Workspace(), Path(tempfile.mkdtemp()) / "w.json")
rt.setDemo(False)
thermal = Thermal()
rt.attach_thermal(thermal)
tracker = zone_tracker.ZoneTrackerRuntime()
zone_tracker.install(tracker)
agent = Agent()
zone = camera_zone.CameraZone(Camera(), Connections(), agent, tracker=tracker, run_async=False, poll_ms=0)
zone.trackingChanged.connect(lambda: tracker.set_active(zone.wants_tracking(), *zone.aim_point()))
zone.refresh()
look = TargetLook(Path(tempfile.mkdtemp()) / "target-look.json")
engine = QQmlApplicationEngine()
ctx = engine.rootContext()
for name, value in (("extraWindows", rt), ("zoneTracker", tracker), ("cameraZone", zone), ("targetLook", look)):
    ctx.setContextProperty(name, value)
ctx.setContextProperty("station", {"videoSharpen": False, "osdSourceMode": "station", "osdFontColor": "white",
    "osdOutline": True, "alertThresholds": {}, "osdElements": {}, "osdEnabledElements": [], "osdPosition": "",
    "osdMarks": [], "osdOpacity": 1, "osdScale": 1})
engine.loadData(b'''
import QtQuick
import QtQuick.Window
import QtMultimedia
import Uhyliant.Video
Window {
 id: w
 width: 1280; height: 720; visible: true
 property int mainSource: -1
 property var lines: []
 function windowBoxes(but, count) {
  var boxes = [];
  for (var i = 0; i < count; i++) {
   var item = extraRepeater.itemAt(i);
   if (i !== but && item)
    boxes.push(item.box);
  }
  return boxes;
 }
 readonly property Item targetWindow: targetSource.source >= 0 ? extraRepeater.itemAt(targetSource.source) : null
 readonly property bool targetWindowBig: targetWindow !== null && targetWindow.shownAsMain && !targetWindow.fullscreen
 TargetSource {
  id: targetSource; objectName: "targetSource"
  windows: extraWindows.windows
  mainSource: w.mainSource
  zone: cameraZone
  onSaid: function (text) { w.lines = w.lines.concat([text]) }
 }
 LowLatencyPlayer { objectName: "mainPlayer"; primary: true; tracked: targetSource.source < 0; videoOutput: videoOut }
 Item {
  id: flightArea
  anchors.fill: parent
  onWidthChanged: extraWindows.setAspect(width / height)
  onHeightChanged: extraWindows.setAspect(width / height)
  VideoOutput {
   id: videoOut; objectName: "mainOut"
   readonly property var box: w.mainSource >= 0 && extraRepeater.itemAt(w.mainSource) ? extraRepeater.itemAt(w.mainSource).windowRect : null
   x: box ? box.x : 0
   y: box ? box.y : 0
   width: box ? box.width : parent.width
   height: box ? box.height : parent.height
   z: box ? extraRepeater.itemAt(w.mainSource).contentZ : 0
   VideoZoom {
    id: mainZoom; objectName: "mainZoom"
    blockers: [targetZoom].concat(w.windowBoxes(w.mainSource, extraRepeater.count))
    pickEnabled: true
    onPicked: function (fx, fy) { targetSource.pick(-1, fx, fy) }
   }
  }
  TargetFrame {
   id: mainTargetFrame; objectName: "mainTargetFrame"
   video: w.targetWindow ? w.targetWindow.videoItem : videoOut
   zoom: w.targetWindow ? w.targetWindow.zoomItem : mainZoom
   enabled: false
   z: w.targetWindow ? (w.targetWindowBig ? 2.5 : w.targetWindow.z + 0.5) : videoOut.z + 0.5
  }
  TargetZoom {
   id: targetZoom; objectName: "targetZoom"
   video: w.targetWindow ? w.targetWindow.videoItem : videoOut
   area: flightArea
   z: w.targetWindow && w.targetWindow.fullscreen ? w.targetWindow.z + 0.6 : 29.2
   obstacles: [extraRepeater.count > 0 && extraRepeater.itemAt(0) ? extraRepeater.itemAt(0).box : null]
  }
  Repeater {
   id: extraRepeater
   model: 3
   ExtraVideoWindow {
    slot: index
    win: extraWindows.windows[index] || ({})
    shownAsMain: w.mainSource === index
    baseZ: 30 + index * 4
    onSwapRequested: function (s) { w.mainSource = (w.mainSource === s) ? -1 : s }
    pickAllowed: true
    tracked: targetSource.source === index
    pickBlockers: shownAsMain ? [videoOut, targetZoom].concat(w.windowBoxes(index, extraRepeater.count)) : [targetZoom]
    onPicked: function (fx, fy) { targetSource.pick(index, fx, fy) }
   }
  }
 }
}
''', QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
assert engine.rootObjects(), "the scene loads"
window = engine.rootObjects()[0]

def pump(seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)

def wait(done, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not done():
        app.processEvents(); time.sleep(0.01)
    return done()

def find(name, item=None):
    item = item or window.contentItem()
    if item.objectName() == name:
        return item
    for child in item.childItems():
        found = find(name, child)
        if found is not None:
            return found
    return None

def picture(item, width, height, colour):
    image = QImage(width, height, QImage.Format_RGB32); image.fill(QColor(colour))
    item.property("videoSink").setVideoFrame(QVideoFrame(image))

source = window.findChild(QObject, "targetSource")
main_out = find("mainOut")
mark = find("mainTargetFrame")
import gc
# (the windows' players belong to their delegates, not to the window's own object tree)
players = [p for p in gc.get_objects() if isinstance(p, low_latency_player.LowLatencyPlayer)]
assert len(players) == 4, len(players)
main_player = [p for p in players if p.objectName() == "mainPlayer"][0]
def followed():
    # the players whose frames go to the tracker now
    return [p for p in players if p.property("tracked")]
def lines():
    return list(window.property("lines").toVariant())
def at(item, fx, fy):
    # the scene point of the picture point (fx, fy) of a video output
    r = item.property("contentRect")
    p = item.mapToScene(QPointF(r.x() + fx * r.width(), r.y() + fy * r.height()))
    return QPoint(round(p.x()), round(p.y()))
def right_click(point):
    QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, point); pump(0.3)
def left_click(point):
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point); pump(0.4)
def mark_at():
    # the middle of the object's mark, in the scene
    b = mark.property("box")
    p = mark.mapToScene(QPointF(b.x() + b.width() / 2, b.y() + b.height() / 2))
    return p.x(), p.y()
def near(point, want, by=3):
    return abs(point[0] - want.x()) <= by and abs(point[1] - want.y()) <= by

picture(main_out, 1280, 720, "orange")
pump(0.3)
assert followed() == [main_player] and tracker._source is main_player, "nothing held: the camera on the big screen"

# --- camera 2 is there: its window, small, of its own shape (720x576, not the main camera's 16:9)
slot = rt.open(THERMAL_ID)
assert slot >= 0, "the window of camera 2 opens"
pump(0.3)
out2 = find("extraVideoOutput%d" % slot)
picture(out2, 720, 576, "gray")
assert wait(lambda: abs(out2.property("contentRect").width() / max(1, out2.property("contentRect").height()) - 1.25) < 0.03)
pump(0.3)
assert out2.width() < 600, "a small window"

# --- 1. a right click on the small window: the object is followed THERE, the main camera is not asked
agent.sent.clear()
right_click(at(out2, 0.3, 0.6))
assert zone.hasTarget and source.property("source") == slot, (zone.hasTarget, source.property("source"))
aim = zone.aim_point()
assert abs(aim[0] - 0.3) < 0.02 and abs(aim[1] - 0.6) < 0.02, ("the point of camera 2's own frame", aim)
assert len(followed()) == 1 and followed()[0] is not main_player, "camera 2's player feeds the tracker, alone"
second = followed()[0]
assert tracker._source is second
assert zone.onSecond and agent.sent == [], ("the main camera's tracker is not asked", agent.sent)
assert mark.property("video") == out2 and mark.property("visible"), "the mark is on camera 2's picture"
assert near(mark_at(), at(out2, 0.3, 0.6)), (mark_at(), at(out2, 0.3, 0.6))
assert mark.z() > find("extraWindowFrame%d" % slot).parentItem().z(), "over the window, not under it"
assert find("targetZoom").property("video") == out2, "the zoom window cuts camera 2's picture"

# its frames, 720x576, move the mark; the main camera's frames change nothing
rng = np.random.default_rng(4)
ground = (rng.random((576 + 40, 720 + 200)) * 255).astype(np.uint8)
ground = np.kron(ground[::8, ::8], np.ones((8, 8), np.uint8))[: 576 + 40, : 720 + 200]
def frame(shift, when, width=720, height=576):
    out = av.VideoFrame.from_ndarray(np.ascontiguousarray(ground[20 : 20 + height, 100 - shift : 100 - shift + width]), format="gray")
    out.time_base = Fraction(1, 1_000_000); out.pts = when
    return out
tracker._seen_at = -1e9
zone_tracker.offer(frame(0, 0, 900, 560), main_player)
assert not tracker.can_track() and tracker._frame is None, "a frame of the main camera is not the followed picture"
for step in range(12):
    when = step * 100_000  # 10 frames a second, as camera 2 may give
    zone_tracker.offer(frame(step * 4, when), second)
    wait(lambda: when in tracker._places, 2.0)
    zone_tracker.displayed(when, None, second)
    pump(0.02)
assert tracker.following and not tracker.lost, "followed on camera 2's frames"
assert tracker._frame is None or tracker._frame[0].shape[0] == round(zone_tracker.WORK_WIDTH * 576 / 720)
moved = mark_at()[0] - at(out2, 0.3, 0.6).x()
want = 44 / 720 * out2.property("contentRect").width()
assert abs(moved - want) < max(2.0, want * 0.25), ("the mark went with the ground of camera 2", moved, want)

# --- 2. the pictures swapped while the object is held: it stays with ITS camera, now big
left_click(at(out2, 0.5, 0.5))
assert window.property("mainSource") == slot, "a left click on the small window swaps, as before"
assert zone.hasTarget and source.property("source") == slot and followed() == [second], "nothing let go by the swap"
assert lines() == [], lines()
assert out2.width() == 1280 and main_out.width() < 600, "camera 2 is big, the main video in the window's place"
assert mark.property("video") == out2 and mark.property("visible") and mark.z() == 2.5

# --- 3. a right click on the main picture (in the small box now): the object moves there, one at a time
agent.sent.clear()
right_click(at(main_out, 0.7, 0.4))
assert zone.hasTarget and source.property("source") == -1, (zone.hasTarget, source.property("source"))
aim = zone.aim_point()
assert abs(aim[0] - 0.7) < 0.02 and abs(aim[1] - 0.4) < 0.02, ("the point of the main camera's frame, and only that click", aim)
assert followed() == [main_player] and tracker._source is main_player and not zone.onSecond
assert mark.property("video") == main_out and near(mark_at(), at(main_out, 0.7, 0.4)), mark_at()
assert mark.z() > main_out.z(), "over the main video in its small box"
# swapped back: still on the main camera, big again
left_click(at(main_out, 0.5, 0.5))
assert window.property("mainSource") == -1 and zone.hasTarget and source.property("source") == -1
assert mark.property("video") == main_out and near(mark_at(), at(main_out, 0.7, 0.4)), mark_at()
# a second right click on the same camera releases, as always
right_click(at(main_out, 0.6, 0.7))  # (away from the zoom window: a right click on it has its own handler)
assert not zone.hasTarget and lines() == []

# --- 4. camera 2's picture stops: lost, said, never over to the main camera
right_click(at(out2, 0.5, 0.5))
assert zone.hasTarget and source.property("source") == slot and followed() == [second]
zone_tracker.offer(frame(0, 5_000_000), second)
zone._arm()
assert not zone.noPicture and lines() == []
tracker._seen_at = -1e9  # no frame of camera 2 for longer than FRAMES_STALE_S
zone_tracker.offer(frame(0, 0, 900, 560), main_player)  # the main camera goes on: not its picture
agent.sent.clear()
zone._arm(); pump(0.1)
assert zone.noPicture and zone.searching and zone.hasTarget, "lost, still held"
assert len(lines()) == 1 and "немає картинки" in lines()[0] and "втрачено" in lines()[0], lines()
assert mark.property("lost") and mark.property("video") == out2, "amber, on camera 2's picture"
assert source.property("source") == slot and followed() == [second], "never over to the main camera"
assert not [s for s in agent.sent if len(s) == 4 and s[2] == camera_zone.ZONE_LOCK], "the main camera's tracker is not asked"
zone._arm(); pump(0.1)
assert len(lines()) == 1, "said once"
zone_tracker.offer(frame(0, 6_000_000), second)  # its picture is back
zone._arm(); pump(0.1)
assert not zone.noPicture and zone.hasTarget

# --- 5. camera 2 is gone (unplugged): its window closes, the object is released, said
thermal.pip.available = thermal.pip.listed = False
thermal.changed.emit(); pump(0.4)
assert not rt.windows[slot]["open"], "the window of camera 2 went"
assert not zone.hasTarget and source.property("source") == -1, (zone.hasTarget, source.property("source"))
assert len(lines()) == 2 and "Об’єкт відпущено" in lines()[1], lines()
assert followed() == [main_player] and tracker._source is main_player and not zone.onSecond
right_click(at(main_out, 0.4, 0.5))
assert zone.hasTarget and mark.property("video") == main_out, "the main camera captures as before"
print("ok", flush=True)
import os; os._exit(0)
"""


def test_the_object_is_followed_on_the_camera_whose_picture_was_clicked():
    env = dict(os.environ, QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=HERE,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-4000:]


def test_main_wires_the_target_to_the_clicked_camera():
    """Main.qml, ExtraVideoWindow.qml and PrimaryVideoWindow.qml are wired as the scene above: every right click goes
    through targetSource with its camera, the followed camera's player is the tracked one, the mark and the zoom window
    are on its picture, and swapping the pictures releases nothing."""
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    window = (HERE / "ExtraVideoWindow.qml").read_text(encoding="utf-8")
    primary = (HERE / "PrimaryVideoWindow.qml").read_text(encoding="utf-8")
    assert "targetSource.pick(-1, fx, fy);" in main and "targetSource.pick(index, fx, fy);" in main
    assert "cameraZone.click(" not in main and "cameraZone.aim(" not in main, "only through targetSource"
    # one click, one camera: the main video is not asked under a window, nor a big camera under the main video's box
    assert "targetZoom].concat(w.windowBoxes(w.mainSource, extraRepeater.count))" in main
    assert (
        "pickBlockers: shownAsMain ? [videoOut, " in main
        and "targetZoom].concat(w.windowBoxes(index, extraRepeater.count)) : [targetZoom]" in main
    )
    assert "tracked: targetSource.source < 0" in main and "tracked: targetSource.source === index" in main
    assert "video: w.setupMode ? setupPicture : (w.targetWindow ? w.targetWindow.videoItem : videoOut)" in main
    assert "targetSource.captureOnBig(p.x, p.y);" in main, "the radio's switch: the centre of the big picture"
    assert "setOnSecond" not in main and "Об’єкт відпущено" not in main, "a swap lets nothing go"
    assert "!videoOut.box" not in main.split("pickEnabled:")[1].split("\n")[0], "the main video in a window's place too"
    assert "tracked: root.tracked && !root.isMap" in window
    assert "pickEnabled: root.pickAllowed && !root.isMap && !root.detached" in window
    assert "primaryStreamWindow.picked(fx, fy);" in primary and "cameraZone" not in primary
    assert primary.count("video: primaryStreamWindow.targetHere ? detachedPrimaryVideoOut : null") == 2
