"""The landing-area card on the OSD: shown only when asked, human when the estimate is missing."""

import os
import subprocess
import sys
from pathlib import Path

from source_text import main_qml_text

SCRIPT = r"""
import sys
from PySide6.QtCore import Property, QObject, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

app = QGuiApplication([])


class Zone(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._enabled = False
        self._prediction = {}

    @Property(bool, notify=changed)
    def enabled(self):
        return self._enabled

    @Property("QVariantMap", notify=changed)
    def prediction(self):
        return dict(self._prediction)

    def set_state(self, enabled, prediction):
        self._enabled = enabled
        self._prediction = dict(prediction)
        self.changed.emit()


zone = Zone()
prediction = {
    "enabled": True,
    "available": True,
    "confidence": "degraded",
    "confidenceText": "приблизний прогноз",
    "reason": "",
    "reasonText": "",
    "distanceText": "≈ 120 м",
    "bearingText": "азимут 37°",
    "timeText": "падіння за 4,5 с",
    "uncertaintyText": "± 35 м",
    "windText": "вітер за прогнозом: 3,0 м/с",
    "north": 118.0,
    "east": 22.0,
    "semiMajor": 35.0,
    "semiMinor": 18.0,
    "bearing": 37.0,
    "distance": 120.0,
    "timeS": 4.5,
}
unavailable = {
    "enabled": True,
    "available": False,
    "confidence": "unavailable",
    "confidenceText": "прогноз недоступний",
    "reason": "no-height",
    "reasonText": "невідома висота над поверхнею",
    "distanceText": "",
    "bearingText": "",
    "timeText": "",
    "uncertaintyText": "",
    "windText": "",
}

engine = QQmlEngine()
engine.rootContext().setContextProperty("landingZoneRuntime", zone)
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
overlay.setParentItem(window.contentItem())
overlay.setProperty("landingZone", zone)
overlay.setWidth(1280)
overlay.setHeight(720)
window.resize(1280, 720)
window.show()
app.processEvents()


def card():
    return overlay.findChild(QObject, "landingZoneCard")


def child(name):
    found = overlay.findChild(QObject, name)
    assert found is not None, name
    return found


assert card() is not None
assert not card().property("visible"), "off by default"

zone.set_state(True, prediction)
app.processEvents()
assert card().property("visible"), "on shows the card"
assert child("osdLandingConfidence").property("text") == "приблизний прогноз"
assert "≈ 120 м" in child("osdLandingSummary").property("text")
assert "± 35 м" in child("osdLandingUncertainty").property("text")
assert child("osdLandingWind").property("text").startswith("вітер за прогнозом")
assert child("osdLandingDiagram").property("visible")
assert not child("osdLandingReason").property("visible")
marker = child("osdLandingMarker")
assert marker.property("visible"), "the ring over the video follows the overlay"
overlay.setProperty("mapShown", True)
app.processEvents()
assert not marker.property("visible"), "no ring over a map"
overlay.setProperty("mapShown", False)
overlay.setProperty("editing", True)
app.processEvents()
assert not marker.property("visible"), "no ring while arranging the OSD"
overlay.setProperty("editing", False)
app.processEvents()

rough = dict(
    prediction,
    confidence="rough",
    confidenceText="грубий прогноз (без GPS)",
    source="tilt",
    frame="body",
    markerHeading=0.0,
    bearingText="праворуч 40° від носа",
    bearing=40.0,
)
overlay.setProperty("telemetry", {"heading": 200.0})
zone.set_state(True, rough)
app.processEvents()
assert child("osdLandingConfidence").property("text") == "грубий прогноз (без GPS)"
assert "праворуч 40° від носа" in child("osdLandingSummary").property("text")
assert marker.property("heading") == 0.0, "the rough estimate names its own heading reference"
assert marker.property("centreX") > marker.property("width") / 2, "drift to the right of the nose: ring to the right"
zone.set_state(True, prediction)
app.processEvents()
assert marker.property("heading") == 200.0, "the GPS estimate keeps the telemetry heading"
overlay.setProperty("telemetry", {})
app.processEvents()

zone.set_state(True, unavailable)
app.processEvents()
assert card().property("visible"), "an unavailable estimate still says why"
assert child("osdLandingReason").property("visible")
assert "невідома висота над поверхнею" in child("osdLandingReason").property("text")
assert not child("osdLandingDiagram").property("visible")

zone.set_state(False, unavailable)
app.processEvents()
assert not card().property("visible"), "off hides everything"

zone.set_state(True, prediction)
overlay.setWidth(1024)
overlay.setHeight(576)
window.resize(1024, 576)
app.processEvents()
assert card().property("visible"), "a small screen still shows it"
assert card().property("x") >= overlay.property("safeMarginX")
# The station's banners above the OSD (Main.qml topNotes) push the card down: never drawn over it (owner, 2026-12-07).
top_y = card().property("y")
overlay.setProperty("topInset", 130)
app.processEvents()
assert card().property("y") >= 130, card().property("y")
overlay.setProperty("topInset", 0)
app.processEvents()
assert card().property("y") == top_y

overlay.setWidth(200)
app.processEvents()
assert not card().property("visible"), "on a tiny surface the card would cover the video"
print("ok")
"""


def test_landing_zone_card_qml():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(Path(__file__).with_name("OsdOverlay.qml").resolve())],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout


def test_no_banner_over_the_video():
    """Owner 2026-12-16 («ці вікна попередження потрібно прибрати з відео»): nothing is drawn over the video; what the
    banners said is in the flight bar's message line (FlightMessages.qml → MessageLine.qml)."""
    main = main_qml_text()
    here = Path(__file__).resolve().parent
    assert not (here / "TopNotes.qml").exists() and "TopNotes {" not in main
    messages = (here / "FlightMessages.qml").read_text(encoding="utf-8")
    assert "visible: false" in messages and "Rectangle" not in messages, "a list, nothing drawn"
    for key in ("starlinkBan", "flightAlert", "link", "linkWarn", "linkBack", "held", "capture", "display"):
        assert ('"flightAlert_"' if key == "flightAlert" else '"%s"' % key) in messages, key
    assert "messages: flightMessages.items" in main
    assert "topInset: compassBottom" in main and "bannerWidth:" not in main
