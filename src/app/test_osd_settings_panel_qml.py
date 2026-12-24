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
from PySide6.QtCore import Property, Signal, Slot


class FakeFcOsd(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._variant = ""

    def _get(self):
        return self._variant

    variant = Property(str, _get, notify=changed)
    _active = False
    active = Property(bool, lambda self: self._active, notify=changed)
    frame = Property(int, lambda self: 0, notify=changed)
    columns = Property(int, lambda self: 30, notify=changed)
    rows = Property(int, lambda self: 16, notify=changed)


fc_osd = FakeFcOsd()
engine.rootContext().setContextProperty("fcOsd", fc_osd)


class FakeTelemetry(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.values = {"connected": False}

    fields = Property("QVariantMap", lambda self: self.values, notify=changed)


telemetry = FakeTelemetry()
engine.rootContext().setContextProperty("telemetryRuntime", telemetry)
from setup_screen import SetupScreen
setup = SetupScreen()
engine.rootContext().setContextProperty("setupScreen", setup)


class FakeGain(QObject):
    changed = Signal()
    note = Property(str, lambda self: "Зараз вимкнено: темно", notify=changed)
    sharpen = Property(float, lambda self: 0.0, notify=changed)


gain = FakeGain()
engine.rootContext().setContextProperty("cameraGain", gain)
from flight_alerts import SWITCHES


class FakeAlerts(QObject):
    changed = Signal()
    lq = False
    switches = Property("QVariantList", lambda self: [{"key": k, "label": t} for k, t in SWITCHES], constant=True)
    linkQualitySeen = Property(bool, lambda self: self.lq, notify=changed)
    drone_cells = {"count": 0, "source": ""}
    drone_notes = {}
    cells = Property("QVariantMap", lambda self: self.drone_cells, notify=changed)
    notes = Property("QVariantMap", lambda self: self.drone_notes, notify=changed)


alerts = FakeAlerts()
engine.rootContext().setContextProperty("flightAlerts", alerts)


class FakeLink(QObject):
    changed = Signal()
    tones = []
    sound = Property(bool, lambda self: True, notify=changed)

    @Slot(bool)
    def setSound(self, value):
        self.tones.append(value)


link_panel = FakeLink()
engine.rootContext().setContextProperty("linkPanel", link_panel)
errors = []
engine.warnings.connect(lambda ws: errors.extend(w.toString() for w in ws))
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path("OsdSettingsPanel.qml").resolve())))
panel = component.create()
assert panel is not None, [e.toString() for e in component.errors()]
panel.setProperty("width", 1000); panel.setProperty("height", 680)
app.processEvents()
# Owner 2026-12-09 («оптимізувати вікно»): no «Де стоять спочатку» (the tiles start in the corners and are dragged on
# the flight screen), no separate outline switch, no «Банок в акумуляторі» (the controller tells it; since the audit
# of 2.1.48 it is back only for a controller that does NOT tell it: checked below with «alertCellsNote»).
for gone in ("osdLayoutSelector", "osdOutline", "osdFcOpacity",
             "osdFcFontLicences", "osdFcColor-custom", "osdMark-reticle-thickness", "osdMark-reticle-opacity"):
    assert panel.findChild(QObject, gone) is None, gone
from PySide6.QtQuick import QQuickItem



import shiboken6


def item(node, name):
    # Any item below the panel by its objectName (Repeater delegates included).
    seen, stack = set(), [node] + list(node.findChildren(QQuickItem))
    while stack:
        current = stack.pop()
        try:
            key = shiboken6.getCppPointer(current)[0]
            if key in seen:
                continue
            seen.add(key)
            if current is not node and current.objectName() == name:
                return current
            stack.extend(current.childItems())
        except RuntimeError:
            continue
    return None


# «Попередження» (owner 2026-12-10, 4 points): no «Заряд батареї нижче, %»; no switches for LQ, GPS, battery % and
# recording space; the LQ row only once the controller reports LQ (none with control over IP).
assert item(panel, "alertBatteryRemainingMin") is None
for gone in ("showBatteryRemaining", "showDiskSpace", "showLinkQuality", "showGps"):
    assert item(panel, "alertSwitch-" + gone) is None, gone
for kept in ("showFailsafe", "showDisarmed", "showTelemetry", "showCellVoltage", "showCameraHot"):
    assert item(panel, "alertSwitch-" + kept) is not None, kept
assert item(panel, "alertLinkQualityMin").property("visible") is False
alerts.lq = True; alerts.changed.emit(); app.processEvents()
assert item(panel, "alertLinkQualityMin").property("visible") is True
# Owner 2026-12-10, point 2: four cards; the preset is in the header, the marks and the logo are element rows.
for card in ("osdCardPreview", "osdCardSource", "osdCardLook", "osdCardLogo", "osdCardElements", "osdCardAlerts"):
    assert item(panel, card) is not None, card
for gone in ("osdCardPreset", "osdCardMarks"):
    assert item(panel, gone) is None, gone
assert len([c for c in panel.findChildren(QQuickItem) if c.objectName().startswith("osdCard")]) == 6
# 2026-12-17: nothing is folded (no «Більше» / «Додатково»), the status strip says the mode, the data and the font.
for gone in ("osdMore", "osdMoreToggle", "osdAlertsToggle", "osdLogoMore"):
    assert item(panel, gone) is None, gone
assert item(panel, "osdLogoSize").property("visible") is False, "no logo yet: no size row"
assert item(panel, "osdPresetSelector") is not None and item(panel, "osdResetStyle") is not None
assert item(panel, "osdVerdictText").property("text").startswith("OSD: Авто · польотник не надсилає")
assert item(panel, "osdFontSource").property("text").startswith("шрифт з польотника")
assert item(panel, "osdLogoRow") is not None and item(panel, "osdLogoChoose") is not None
# Point 1: a live preview with the real OsdOverlay over the setup photo (no drone: the sample numbers).
overlay = item(panel, "osdPreviewOverlay")
assert overlay is not None and item(panel, "osdPreviewPhoto").property("visible") is True
tel = overlay.property("telemetry")
tel = tel.toVariant() if hasattr(tel, "toVariant") else tel
assert tel["connected"] is True
assert "дрона немає" in item(panel, "osdPreviewNote").property("text")
# A new station starts with the icon style «Кутки» (the controller's OSD shows ARM, so it draws none); the style
# buttons switch the preview at once.
assert station.osdStyle == "corners" and item(panel, "osdIconStyle").property("active") is True
assert item(panel, "osd-arm").property("visible") is False
item(panel, "osdStyle-classic").clicked.emit()
app.processEvents()
assert station.osdStyle == "classic" and item(panel, "osdIconStyle").property("active") is False
assert item(panel, "osd-arm").property("visible") is True, "the sample's ARM tile is drawn"
station.setOSDElementEnabled("arm", False)
app.processEvents()
assert item(panel, "osd-arm").property("visible") is False, "the preview follows every switch at once"
station.setOSDElementEnabled("arm", True)
# Point 4: «Авто» is the default and first; the three manual choices stay.
assert station.osdSourceMode == "auto"
assert item(panel, "osdSource-video") is None
assert all(item(panel, "osdSource-" + v) is not None for v in ("auto", "fc", "both", "station"))
assert item(panel, "osdSourceNow").property("text").startswith("Зараз: ")
assert item(panel, "osdFcState").property("visible") is False, "«Авто» switches by itself: no warning"
assert overlay.property("tilesShown") is True and overlay.property("fcShown") is False
fc_osd._active = True; fc_osd.changed.emit()
app.processEvents()
assert overlay.property("fcShown") is True and overlay.property("tilesShown") is False, "FC OSD there: it is shown"
fc_osd._active = False; fc_osd.changed.emit()
app.processEvents()
item(panel, "osdSource-station").clicked.emit()
app.processEvents()
assert station.osdSourceMode == "station"
item(panel, "osdSource-both").clicked.emit()
item(panel, "osdColor-yellow").clicked.emit()
app.processEvents()
assert station.osdSourceMode == "both" and station.osdFontColor == "yellow"
assert panel.findChild(QObject, "osdArrangeOnScreen") is not None
# Point 5: the elements in four groups, from the registry (osd_elements): every one listed in its group.
import osd_elements
for key, _label in osd_elements.GROUPS:
    assert item(panel, "osdGroup-" + key) is not None, key
# Greyed with the reason while there are no data: no flight controller → «польотник не надсилає дані».
station.setOSDElementEnabled("battery", True); station.setOSDElementEnabled("gps", True); station.setOSDElementEnabled("reticle", True)
app.processEvents()
assert "польотник" in item(panel, "osd-toggle-battery").property("reason")
assert item(panel, "osd-toggle-reticle").property("reason") == "", "the reticle needs no data"
verdict = item(panel, "osdVerdict")
assert verdict.property("waiting") is True and "чекають даних" in item(panel, "osdVerdictText").property("text")
telemetry.values = {"connected": True, "batteryVoltage": 16.0, "gpsFix": 0}; telemetry.changed.emit()
app.processEvents()
assert item(panel, "osd-toggle-battery").property("reason") == ""
assert item(panel, "osd-toggle-gps").property("reason") == "немає GPS"
assert item(panel, "osd-dot-battery").property("color").name() == "#2eb46e", "green: data arrive"
assert item(panel, "osd-dot-gps").property("color").name() == "#f0b428", "yellow: no data yet"
station.setOSDElementEnabled("gps", False)
app.processEvents()
assert item(panel, "osd-toggle-gps").property("opacity") < 1 and item(panel, "osd-dot-gps").property("color").name() == "#88919f"
station.setOSDElementEnabled("gps", True)
app.processEvents()
hint = next(c for c in item(panel, "osd-toggle-gps").childItems() if c.objectName() == "osd-hint-gps")
assert "Жовта крапка: немає GPS" in hint.property("text")
telemetry.values = {"connected": False}; telemetry.changed.emit()
app.processEvents()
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
# The look is chosen from pictures, not names (opened on the element's own row): one tile per kind, the chosen one marked.
item(panel, "osd-style-compass").clicked.emit()
app.processEvents()
for kind in ("cardinal", "degrees", "wind", "home", "landing", "marks", "targets"):
    assert item(panel, "osdCompassMark-" + kind).property("checked") is True, kind
station.setOSDMark("compassMarks", "wind", False)
app.processEvents()
assert item(panel, "osdCompassMark-wind").property("checked") is False
assert station.exportSettings()["osd"]["marks"]["compassMarks"]["wind"] is False
assert not station.setOSDMark("compassMarks", "wind", "yes") and not station.setOSDMark("compassMarks", "x", True)
station.setOSDMark("compassMarks", "wind", True)
item(panel, "osd-style-reticle").clicked.emit()
item(panel, "osd-style-horizon").clicked.emit()
app.processEvents()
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
assert item(panel, "osd-toggle-compass").property("shown") is True
assert item(panel, "osd-toggle-timeLeft").property("shown") is False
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
font_box, outline_box, size = item(panel, "osdFcFont"), item(panel, "osdFcOutline"), item(panel, "osdScaleValue").parentItem()
mismatch = item(panel, "osdFcFontMismatch")
labels = [f["label"] for f in station.osdFcFonts]
assert len(labels) == 7 and labels[0].startswith("Як у польотника"), labels
assert font_box.property("currentIndex") == 0 and station.osdFcLook["font"] == "auto"
hint = next(c for c in font_box.childItems() if c.property("delay") == 600)
assert "MIT" in hint.property("text") and "GPL" in hint.property("text")
item(panel, "osdSource-fc").clicked.emit()
app.processEvents()
assert font_box.parentItem().property("visible") and outline_box.parentItem().property("visible")
assert not size.property("visible"), "tiles are only the fallback here"
item(panel, "osdSource-station").clicked.emit()
app.processEvents()
assert font_box.parentItem().property("visible"), "the tiles are drawn in the chosen font too"
assert not outline_box.parentItem().property("visible") and size.property("visible")
item(panel, "osdSource-both").clicked.emit()
app.processEvents()
assert card.property("title") == "Вигляд" and size.property("visible")
before = station.osdScale
item(panel, "osdScalePlus").clicked.emit()
app.processEvents()
assert station.osdScale > before and item(panel, "osdScaleValue").property("text").endswith(" %")
item(panel, "osdScaleMinus").clicked.emit()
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
# Point 3: the battery warnings from the flight controller by itself, «з польотника»; the pilot may override.
assert item(panel, "alertNoFc").property("visible") is True
# Audit 2.1.48, U6 and U7: a controller that gives no cell count: the count seen from the voltage is said and the
# real one can be typed; a warning this drone gives no data for says so under its switch.
assert item(panel, "alertCellsNote").property("visible") is False
assert item(panel, "alertNote-showFailsafe").property("visible") is False
alerts.drone_cells = {"count": 6, "source": "guess"}
alerts.drone_notes = {"showFailsafe": "цей польотник не передає станції режим польоту"}
alerts.changed.emit()
app.processEvents()
assert "6S" in item(panel, "alertCellsNote").property("text")
assert item(panel, "alertCellCount").property("visible") is True
assert item(panel, "alertNote-showFailsafe").property("text").startswith("Не спрацює: цей польотник")
assert item(panel, "alertNote-showDisarmed").property("visible") is False
item(panel, "alertCellCount").setProperty("value", 5)
item(panel, "alertCellCount").valueModified.emit()
app.processEvents()
assert station.alertThresholds["cellCount"] == 5 and station.alertSources["cellCount"] == "manual"
was = station.alertThresholds["cellVoltageMin"]
station.setAlertThreshold("cellVoltageMin", 0)
app.processEvents()
assert item(panel, "alertCellCount").property("visible") is False, "the low-voltage warning is off: nothing to ask"
station.setAlertThreshold("cellVoltageMin", was)
station.useFcAlert("cellVoltageMin")
app.processEvents()
assert item(panel, "alertCellCount").property("visible") is True
station.setAlertThreshold("cellCount", 0)
station.useFcAlert("cellCount")
alerts.drone_cells = {"count": 0, "source": ""}
alerts.drone_notes = {}
alerts.changed.emit()
app.processEvents()
station.noteFcTelemetry({"cellCount": 4, "fcWarnCellVoltage": 3.4})
app.processEvents()
assert station.alertThresholds["cellVoltageMin"] == 3.4 and station.alertSources["cellVoltageMin"] == "fc"
assert item(panel, "alertSource-cellVoltageMin").property("visible") is True
assert item(panel, "alertCells").property("text") == "4S · з польотника"
assert item(panel, "alertCellCount").property("visible") is False, "the controller tells the cells: not asked"
assert item(panel, "alertNoFc").property("visible") is False
station.setAlertThreshold("cellVoltageMin", 3.6)
app.processEvents()
assert station.alertThresholds["cellVoltageMin"] == 3.6 and station.alertSources["cellVoltageMin"] == "manual"
back = item(panel, "alertUseFc-cellVoltageMin")
assert back.property("visible") is True and "3,40" in back.property("text")
back.clicked.emit()
app.processEvents()
assert station.alertThresholds["cellVoltageMin"] == 3.4 and station.alertSources["cellVoltageMin"] == "fc"
assert panel.findChild(QObject, "alertReset") is None
assert not [e for e in errors if 'of null' not in e and 'image provider: image://fcosd' not in e and 'HoverHint: Detected anchors' not in e]  # the latter: KeyValueGrid's own row hint, errors
# A camera with no microphone has no sound window: the link's tone switch (owner 2026-12-23) is with the warnings.
tones = item(panel, "osdLinkTones")
assert tones.property("visible") and tones.property("checked")
tones.toggle(); tones.toggled.emit()
assert FakeLink.tones == [False], FakeLink.tones


class FakeAudio(QObject):
    changed = Signal()
    available = Property(bool, lambda self: True, notify=changed)


audio = FakeAudio()
engine.rootContext().setContextProperty("cameraAudio", audio)
app.processEvents()
assert not tones.property("visible"), "with a microphone the switch is in «Звук з камери»: one switch"
# Audit E15: in a low window (1024x640) the preview gives way, the switches under it are seen without scrolling.
from PySide6.QtQuick import QQuickWindow
_window = QQuickWindow(); _window.resize(980, 520); _window.show()
panel.setParentItem(_window.contentItem())
panel.setProperty("width", 980); panel.setProperty("height", 520)
for _ in range(60): app.processEvents()
_low = panel.findChild(QObject, "osdPreview")
assert 100 <= _low.property("height") <= 300, (_low.property("width"), _low.property("height"))
assert abs(_low.property("width") * 9 / 16 - _low.property("height")) < 2, "the picture keeps its shape"
panel.setParentItem(None); panel.setProperty("width", 1000); panel.setProperty("height", 680)
for _ in range(20): app.processEvents()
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
