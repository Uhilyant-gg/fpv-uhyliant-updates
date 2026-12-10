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
from PySide6.QtCore import Property, Signal


class FakeFcOsd(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._variant = ""

    def _get(self):
        return self._variant

    variant = Property(str, _get, notify=changed)
    active = Property(bool, lambda self: False, notify=changed)


fc_osd = FakeFcOsd()
engine.rootContext().setContextProperty("fcOsd", fc_osd)


class FakeGain(QObject):
    changed = Signal()
    note = Property(str, lambda self: "Зараз вимкнено: темно", notify=changed)
    sharpen = Property(float, lambda self: 0.0, notify=changed)


gain = FakeGain()
engine.rootContext().setContextProperty("cameraGain", gain)
errors = []
engine.warnings.connect(lambda ws: errors.extend(w.toString() for w in ws))
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path("OsdSettingsPanel.qml").resolve())))
panel = component.create()
assert panel is not None, [e.toString() for e in component.errors()]
panel.setProperty("width", 1000); panel.setProperty("height", 680)
app.processEvents()
# Owner 2026-12-09 («оптимізувати вікно»): no «Де стоять спочатку» (the tiles start in the corners and are dragged on
# the flight screen), no separate outline switch, no «Банок в акумуляторі» (the controller tells it).
for gone in ("osdLayoutSelector", "osdOutline", "alertCellCount", "osdFcOpacity",
             "osdFcFontLicences", "osdFcColor-custom", "osdMark-reticle-thickness", "osdMark-reticle-opacity"):
    assert panel.findChild(QObject, gone) is None, gone
assert panel.findChild(QObject, "osdPreviewOverlay") is None, "no preview: arranging is on the flight screen"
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
# «Чіткість відео» moved to the camera ⚙ on the home screen (owner 2026-12-10).
assert item(panel, "videoSharpen") is None and item(panel, "videoSharpenNote") is None
panel.findChild(QObject, "osdPresetNew").clicked.emit()
app.processEvents()
panel.findChild(QObject, "osdPresetName").setProperty("text", "Нічний")
panel.findChild(QObject, "osdPresetNameOk").clicked.emit()
app.processEvents()
assert presets.activeName == "Нічний" and panel.findChild(QObject, "osdPresetSelector").property("currentIndex") == 1
# The look is chosen from pictures, not names: one tile per kind, the chosen one marked.
for kind in ("cross", "dot", "circle", "brackets", "fpm", "ticks"):
    assert item(panel, "osdMark-reticle-kind-" + kind) is not None, kind
for kind in ("wings", "ladder", "rollarc", "hud", "sidebars"):
    assert item(panel, "osdMark-horizon-kind-" + kind) is not None, kind
for gone in ("skyground", "dotted"):
    assert item(panel, "osdMark-horizon-kind-" + gone) is None, gone
for gone in ("tee", "chevron", "diamond"):
    assert item(panel, "osdMark-reticle-kind-" + gone) is None, gone
# The camera's up-tilt (only the pilot knows it): the horizon's own setting.
assert item(panel, "osdMark-horizon-tilt").property("visible") is True
assert item(panel, "osdMark-reticle-tilt").property("visible") is False
station.setOSDMark("horizon", "tilt", 25)
app.processEvents()
assert item(panel, "osdMark-horizon-tilt").property("value") == 25
# The new elements are in the list with their switch and hint.
for name in ("timeLeft", "compass"):
    assert item(panel, "osd-toggle-" + name) is not None, name
assert item(panel, "osd-toggle-compass").property("checked") is True
assert item(panel, "osd-toggle-timeLeft").property("checked") is False
assert item(panel, "osdMark-reticle-kind-cross").property("chosen") is True
station.setOSDMark("reticle", "shape", "ticks")
app.processEvents()
assert item(panel, "osdMark-reticle-kind-ticks").property("chosen") is True
assert item(panel, "osdMark-reticle-kind-cross").property("chosen") is False
# The marks' size takes the line's thickness with it (owner 2026-12-09: no separate «Товщина»).
item(panel, "osdMark-reticle-size").activated.emit(2)
app.processEvents()
assert station.osdMarks["reticle"]["size"] == "large" and station.osdMarks["reticle"]["thickness"] == "thick"
# Card 3 «Вигляд OSD» (owner 2026-12-09): the pilot chooses the font («шрифт обирає не станція, а користувач»),
# for the controller's OSD and the tiles; one colour row for both; what it shows follows card 2's choice.
card = item(panel, "osdCardLook")
font_box, outline_box, size = item(panel, "osdFcFont"), item(panel, "osdFcOutline"), item(panel, "osdScaleSlider")
mismatch = item(panel, "osdFcFontMismatch")
labels = [f["label"] for f in station.osdFcFonts]
assert len(labels) == 7 and labels[0].startswith("Як у польотника"), labels
assert font_box.property("currentIndex") == 0 and station.osdFcLook["font"] == "auto"
hint = next(c for c in font_box.childItems() if c.property("delay") == 600)
assert "MIT" in hint.property("text") and "GPL" in hint.property("text")
item(panel, "osdSource-fc").clicked.emit()
app.processEvents()
assert card.property("title") == "3 · Вигляд OSD польотника"
assert font_box.parentItem().property("visible") and outline_box.parentItem().property("visible")
assert not size.parentItem().property("visible"), "tiles are only the fallback here"
item(panel, "osdSource-station").clicked.emit()
app.processEvents()
assert card.property("title") == "3 · Вигляд плиток станції"
assert font_box.parentItem().property("visible"), "the tiles are drawn in the chosen font too"
assert not outline_box.parentItem().property("visible") and size.parentItem().property("visible")
item(panel, "osdSource-both").clicked.emit()
app.processEvents()
assert card.property("title") == "3 · Вигляд OSD" and size.parentItem().property("visible")
index = [f["value"] for f in station.osdFcFonts].index("ardu-clarity")
font_box.activated.emit(index)
app.processEvents()
assert station.osdFcLook["font"] == "ardu-clarity" and font_box.property("currentIndex") == index
assert mismatch.property("visible") is False, "no controller known: no warning"
fc_osd._variant = "INAV"; fc_osd.changed.emit()
app.processEvents()
assert mismatch.property("visible") is True
assert mismatch.property("text").startswith("Цей шрифт для ArduPilot, а польотник — INAV"), mismatch.property("text")
font_box.activated.emit(0)
app.processEvents()
assert station.osdFcLook["font"] == "auto" and mismatch.property("visible") is False
station.setOSDOutline(False)
item(panel, "osdColor-cyan").clicked.emit()
outline_box.activated.emit(2)
app.processEvents()
look = station.osdFcLook
assert (look["color"], look["ink"], look["outline"]) == ("cyan", "#6fe7ff", "box"), look
assert station.osdFontColor == "cyan" and station.osdOutline is True, "the tiles take the same colour, outlined"
assert "opacity" not in look
assert station.setOSDFcLook("font", "bf-bold") and station.osdFcLook["font"] == "auto", "a font no longer shipped"
assert not station.setOSDFcLook("font", "../x") and not station.setOSDFcLook("color", "pink")
item(panel, "osdColor-auto").clicked.emit()
app.processEvents()
assert station.osdFcLook["ink"] == "font" and station.osdFontColor == "auto"
# Kept with the OSD preset, back to standard with the rest.
station.setOSDFcLook("font", "inav-hd")
station.setOSDFcLook("outline", "thick")
assert station.exportSettings()["osd"]["fcLook"] == {"font": "inav-hd", "color": "font", "outline": "thick"}
station.resetOSDStyle()
assert station.osdFcLook == {"font": "auto", "color": "font", "outline": "font", "ink": "font"}
assert not [e for e in errors if 'of null' not in e], errors
print("ok")
"""


def test_osd_settings_panel():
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
