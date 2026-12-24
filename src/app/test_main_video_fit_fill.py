"""The main video's two buttons (owner, 2026-12-07): «⤢ На весь екран» and «▭ Вписати / ▣ Заповнити».

«Вписати» = the whole frame with black bars; «Заповнити» = no bars, the frame's edges cut off, never stretched.
Everything laid on the video follows what is SEEN: the controller's OSD grid, the landing ring (over the whole
frame), the click that captures the zone's target and the wheel zoom. Both choices are remembered."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from source_text import SourceText, main_qml_text, read_source
from ui_preferences import UiPreferences, load, load_theme

HERE = Path(__file__).resolve().parent


def test_both_choices_are_remembered_and_the_theme_is_kept():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "ui-preferences.json"
        path.write_text(json.dumps({"theme": "light"}), encoding="utf-8")  # a file from before
        prefs = UiPreferences(path)
        assert prefs.videoFill is False and prefs.videoFullScreen is False and prefs.theme == "light"
        seen = []
        prefs.changed.connect(lambda: seen.append(1))
        prefs.setVideoFill(True)
        prefs.setVideoFill(True)  # the same again: nothing written, nothing told
        prefs.setVideoFullScreen(True)
        assert len(seen) == 2
        again = UiPreferences(path)
        assert again.videoFill is True and again.videoFullScreen is True and again.theme == "light"
        again.setTheme("dark")
        assert load(path) == {"theme": "dark", "videoFill": True, "videoFullScreen": True, "ui": {}}
        path.write_text(json.dumps({"theme": "dark", "videoFill": "yes", "videoFullScreen": 1}), encoding="utf-8")
        assert load(path)["videoFill"] is False and load(path)["videoFullScreen"] is False, "only true booleans"
        assert load_theme(path) == "dark"


GEOMETRY = r"""
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtQuick import QQuickItem, QQuickView

app = QGuiApplication([])
W, H, FILL = 1855, 900, sys.argv[1] == "fill"
qml = b'''
import QtQuick
import QtMultimedia
Item {
 width: 1855; height: 900
 VideoOutput {
  id: video; objectName: "video"
  anchors.fill: parent
  fillMode: FILLMODE
  VideoZoom { id: zoom; objectName: "zoom"; pickEnabled: true }
 }
 OsdOverlay { id: osd; objectName: "osd"; anchors.fill: parent; videoItem: video }
}
'''.replace(b"FILLMODE", b"VideoOutput.PreserveAspectCrop" if FILL else b"VideoOutput.PreserveAspectFit")
path = HERE_PATH = sys.argv[2]
open(path, "wb").write(qml)
view = QQuickView()
view.setColor(QColor("black"))
view.setSource(QUrl.fromLocalFile(path))
assert view.status() == QQuickView.Ready, [e.toString() for e in view.errors()]
view.resize(W, H)
view.show()
root = view.rootObject()
video = root.findChild(QQuickItem, "video")
image = QImage(1280, 720, QImage.Format_RGB32)
image.fill(QColor("#305070"))
video.property("videoSink").setVideoFrame(QVideoFrame(image))
for _ in range(50):
    app.processEvents()
content = video.property("contentRect")
scale = (max if FILL else min)(W / 1280, H / 720)
fw, fh = 1280 * scale, 720 * scale
fx, fy = (W - fw) / 2, (H - fh) / 2
assert abs(content.width() - fw) < 1 and abs(content.height() - fh) < 1, (content, fw, fh)
assert abs(content.width() / content.height() - 16 / 9) < 0.01, "never stretched"
osd = root.findChild(QQuickItem, "osd")
frame, seen = osd.property("videoRect"), osd.property("fcArea")
assert abs(frame.x() - fx) < 1 and abs(frame.y() - fy) < 1 and abs(frame.width() - fw) < 1, (frame, fx, fy, fw)
if FILL:
    # No bars: the controller's OSD covers the whole screen, the frame's top and bottom are cut off.
    assert fy < -60 and abs(fx) < 1, (fx, fy)
    assert (seen.x(), seen.y(), seen.width(), seen.height()) == (0, 0, W, H), seen
else:
    # Bars left and right (the owner's 1855-wide screen): the OSD lies on the picture only.
    assert fx > 120 and abs(fy) < 1, (fx, fy)
    assert abs(seen.x() - fx) < 1 and abs(seen.width() - fw) < 1 and abs(seen.height() - H) < 1, seen
ring = None
for item in osd.findChildren(QQuickItem):
    if item.objectName() == "osdLandingMarker":
        ring = item
assert abs(ring.x() - fx) < 1 and abs(ring.y() - fy) < 1 and abs(ring.width() - fw) < 1, "the ring: the whole frame"
# The click (zone target) and the wheel zoom: a point of the screen is the frame's point seen there.
zoom = root.findChild(QQuickItem, "zoom")
def frame_at(px, py):
    p = zoom.itemToFrame(px / W, py / H)
    return p.x(), p.y()
assert frame_at(W / 2, H / 2) == (0.5, 0.5)
top_x, top_y = frame_at(W / 2, 0)
assert abs(top_y - (0 - fy) / fh) < 1e-3, (top_y, fy, fh)  # fill: the top edge of the screen is ~7 % into the frame
left_x, _ = frame_at(0, H / 2)
assert abs(left_x - max(0.0, (0 - fx) / fw)) < 1e-3, left_x
if FILL:
    assert top_y > 0.05
    p = zoom.frameToItem(0.5, top_y)
    assert abs(p.y()) < 1e-3, "and back"
view.close()
import os
os.remove(path)
print("ok")
"""


def run(script, *args):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", script, *map(str, args)],
        cwd=HERE,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert "ok" in result.stdout
    return result


def test_fit_keeps_the_whole_frame_and_the_osd_on_the_picture():
    run(GEOMETRY, "fit", HERE / "_fit_fill_scene.qml")


def test_fill_cuts_the_edges_and_everything_follows_what_is_seen():
    run(GEOMETRY, "fill", HERE / "_fit_fill_scene2.qml")


def test_main_qml_has_both_buttons_with_keys_and_follows_the_choice():
    main = SourceText(main_qml_text(HERE))
    # The video, its last frame and the setup photo follow «Вписати» / «Заповнити»; a swapped-in window keeps the frame.
    assert "fillMode: w.videoFill && !box ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit" in main
    assert "fillMode: w.videoFill && !box ? Image.PreserveAspectCrop : Image.PreserveAspectFit" in main
    assert "videoOut.fillMode === VideoOutput.PreserveAspectCrop ? Image.PreserveAspectCrop" in main
    assert "MainVideoTools {" in main and "onFullToggled: w.toggleVideoFull()" in main
    tools = read_source(HERE / "MainVideoTools.qml")
    for name in ('"mainVideoTools"', '"mainVideoFit"', '"mainVideoFullscreen"'):
        assert name in tools
    # Owner «Б»: never in the way: bottom-right (off the OSD's battery, audit 2.1.52), half see-through, gone 2 s after the mouse stops.
    assert "anchors.right: parent.right; anchors.bottom: parent.bottom" in tools
    assert "interval: 2000" in tools and ": 0.6) : 0" in tools
    # The keys, told in the hints.
    assert 'objectName: "videoFullShortcut"' in main and 'objectName: "videoFillShortcut"' in main
    assert "(F)." in tools and "(F11)" in tools and "(F11 або Esc)" in tools
    # Esc: windows on the whole screen first, then the main video; never together with the OSD arranging's Esc.
    # One Esc on the flight screen (TargetKeys: the held target first, then escapeFlight; never while arranging)
    assert "active: pages.currentIndex === 1 && !w.osdMoving" in main and "onEscaped: w.escapeFlight()" in main
    assert "if (!any && w.videoFull)" in main
    # Back as it was: the window's state, its place and size, the panel.
    for part in ("visibility: w.visibility", "barHidden: w.flightBarHidden", "w.x = before.x", "w.showMaximized()"):
        assert part in main
    assert "uiPreferences.setVideoFullScreen(full)" in main and "uiPreferences.videoFullScreen === true" in main


if __name__ == "__main__":
    print(run(GEOMETRY, sys.argv[1] if len(sys.argv) > 1 else "fill", HERE / "_fit_fill_scene.qml").stdout)
