"""Load OsdSettingsPanel.qml offscreen with a real Station."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile
from pathlib import Path
from PySide6.QtCore import QObject, QSettings, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from backend import Station

from PySide6.QtQuickControls2 import QQuickStyle

QQuickStyle.setStyle("Basic")  # as the app does (main.py); the Windows style rejects custom buttons
app = QGuiApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
station = Station(QSettings(str(tmp / "s.ini"), QSettings.IniFormat))
engine = QQmlEngine()
from osd_presets import OsdPresetsRuntime
presets = OsdPresetsRuntime(station, tmp / "osd-presets.json")
engine.rootContext().setContextProperty("station", station)
engine.rootContext().setContextProperty("osdPresets", presets)
import osd_fonts
from osd_displayport import sample_provider
osd_fonts.load()
engine.addImageProvider("fcosdsample", sample_provider())
errors = []
engine.warnings.connect(lambda ws: errors.extend(w.toString() for w in ws))
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path("OsdSettingsPanel.qml").resolve())))
panel = component.create()
assert panel is not None, [e.toString() for e in component.errors()]
panel.setProperty("width", 1000); panel.setProperty("height", 680)
app.processEvents()
selector = panel.findChild(QObject, "osdLayoutSelector")
assert selector is not None
assert station.osdPosition == "corners"
assert selector.property("currentIndex") == 0
selector.activated.emit(2)
app.processEvents()
assert station.osdPosition == "top-right"
assert selector.property("currentIndex") == 2
assert panel.findChild(QObject, "osdPreviewOverlay") is None, "no preview: arranging is on the flight screen"
station.resetOSDStyle()
app.processEvents()
assert station.osdPosition == "corners"
assert selector.property("currentIndex") == 0
from PySide6.QtQuick import QQuickItem


def item(node, name):
    for child in node.findChildren(QQuickItem):
        if child.objectName() == name:
            return child
    for child in node.findChildren(QQuickItem):
        for sub in child.childItems():
            if sub.objectName() == name:
                return sub
# «Що показувати»: exactly the owner's three choices (2026-12-07), «Лише OSD у відео» gone.
assert item(panel, "osdSource-video") is None
titles = [item(panel, "osdSource-" + v).childItems()[0] for v in ("fc", "both", "station")]
assert all(t is not None for t in titles)
item(panel, "osdSource-station").clicked.emit()
app.processEvents()
assert station.osdSourceMode == "station"
item(panel, "osdSource-both").clicked.emit()
item(panel, "osdColor-yellow").clicked.emit()
app.processEvents()
assert station.osdSourceMode == "both" and station.osdFontColor == "yellow"
assert panel.findChild(QObject, "osdArrangeOnScreen") is not None
# «Тести 2.0.49» test 14: every OSD element has a hover hint: what it shows and where the data come from.
for option in panel.property("elementOptions").toVariant():
    toggle = item(panel, "osd-toggle-" + option["name"])
    hint = next((c for c in toggle.childItems() if c.objectName() == "osd-hint-" + option["name"]), None)
    assert hint is not None, option["name"]
    text = hint.property("text")
    assert "Дані" in text or "Даних не потребує" in text, (option["name"], text)
    if option["name"] == "ipControl":
        assert "300 мс" in text, text
# «Чіткість відео» (owner, 2026-12-06): on by default, a switch here.
sharpen = item(panel, "videoSharpen")
assert sharpen is not None and sharpen.property("checked") is True
sharpen.setProperty("checked", False); sharpen.toggled.emit()
app.processEvents()
assert station.videoSharpen is False
panel.findChild(QObject, "osdPresetNew").clicked.emit()
app.processEvents()
panel.findChild(QObject, "osdPresetName").setProperty("text", "Нічний")
panel.findChild(QObject, "osdPresetNameOk").clicked.emit()
app.processEvents()
assert presets.activeName == "Нічний" and panel.findChild(QObject, "osdPresetSelector").property("currentIndex") == 1
# The look is chosen from pictures, not names: one tile per kind, the chosen one marked.
for kind in ("cross", "tee", "chevron", "diamond"):
    assert item(panel, "osdMark-reticle-kind-" + kind) is not None, kind
for kind in ("wings", "ladder", "rollarc", "dotted", "sidebars"):
    assert item(panel, "osdMark-horizon-kind-" + kind) is not None, kind
assert item(panel, "osdMark-horizon-kind-skyground") is None
assert item(panel, "osdMark-reticle-kind-cross").property("chosen") is True
station.setOSDMark("reticle", "shape", "chevron")
app.processEvents()
assert item(panel, "osdMark-reticle-kind-chevron").property("chosen") is True
assert item(panel, "osdMark-reticle-kind-cross").property("chosen") is False
# The controller's OSD look (owner, 2026-12-08): font, colour (+ own), outline, opacity; a preview on a frame.
font_box = item(panel, "osdFcFont")
assert font_box.property("currentIndex") == 0 and station.osdFcLook["font"] == "betaflight"
font_box.activated.emit(3)
app.processEvents()
assert station.osdFcLook["font"] == "segment" and font_box.property("currentIndex") == 3
item(panel, "osdFcColor-red").clicked.emit()
item(panel, "osdFcOutline").activated.emit(3)
app.processEvents()
look = station.osdFcLook
assert (look["color"], look["ink"], look["outline"]) == ("red", "#ff4d4d", "box"), look
assert station.setOSDFcLook("opacity", 0.1) and station.osdFcLook["opacity"] == 0.3, "never below 30 %"
assert not station.setOSDFcLook("font", "comic") and not station.setOSDFcLook("custom", "red")
station.setOSDFcLook("custom", "#12AB34"); station.setOSDFcLook("color", "custom")
assert station.osdFcLook["ink"] == "#12ab34"
preview = item(panel, "osdFcPreviewPicture")
from PySide6.QtCore import QEventLoop, QTimer
loop = QEventLoop()  # the picture comes from Python in Qt's image thread: wait in an event loop (no GIL held)
QTimer.singleShot(300, loop.quit)
loop.exec()
source = preview.property("source").toString()
assert source.startswith("image://fcosdsample/12ab34/box/") and source.endswith("/segment"), source
assert abs(preview.property("opacity") - 0.3) < 1e-6
assert "OFL" in item(panel, "osdFcFontLicences").property("text")
# Kept with the OSD preset, back to standard with the rest.
assert presets.presets and station.exportSettings()["osd"]["fcLook"]["font"] == "segment"
station.resetOSDStyle()
assert station.osdFcLook["font"] == "betaflight" and station.osdFcLook["opacity"] == 1.0
assert not [e for e in errors if 'of null' not in e], errors
print("ok")
"""


def test_layout_selector_changes_station_layout():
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
