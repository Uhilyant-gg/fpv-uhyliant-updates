"""The landing ring over video: it moves with the drift direction and never over a map."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
marker = component.create()
assert marker is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
marker.setParentItem(window.contentItem())
marker.setWidth(1280)
marker.setHeight(720)
window.resize(1280, 720)
window.show()

prediction = {
    "enabled": True,
    "available": True,
    "confidence": "degraded",
    "confidenceText": "приблизний прогноз",
    "reason": "",
    "reasonText": "",
    "distanceText": "≈ 121 м",
    "bearingText": "азимут 37°",
    "timeText": "падіння за 4,5 с",
    "uncertaintyText": "± 34 м",
    "windText": "вітер за прогнозом: 3,0 м/с",
    "north": 96.0,
    "east": 74.0,
    "semiMajor": 34.0,
    "semiMinor": 18.0,
    "bearing": 37.0,
    "distance": 121.0,
    "uncertainty": 34.0,
    "timeS": 4.5,
}


def show(active=True, heading=37.0, data=prediction):
    marker.setProperty("active", active)
    marker.setProperty("heading", heading)
    marker.setProperty("prediction", dict(data))
    app.processEvents()


def child(name):
    item = marker.findChild(QObject, name)
    assert item is not None, name
    return item


assert not marker.property("visible"), "nothing before it is turned on"

show(active=False)
assert not marker.property("visible"), "off means no ring"

show()
assert marker.property("visible")
centre = float(marker.property("centreX"))
assert abs(centre - marker.width() / 2) < 1, "same bearing and heading: ring in the centre"
assert child("landingMarkerDistance").property("text") == "≈ 121 м"
base_radius = float(marker.property("ringRadius"))
cross = child("landingMarkerCross")
assert abs(cross.property("x") + cross.property("width") / 2 - marker.property("centreX")) < 1, "cross sits at the ring centre"
assert 12 <= cross.property("width") <= 16, "cross has a fixed screen size"

show(heading=0.0)
assert marker.property("centreX") > marker.width() / 2, "drift to the right of the nose moves it right"
show(heading=74.0)
assert marker.property("centreX") < marker.width() / 2, "drift to the left of the nose moves it left"

show(heading=-83.0)
right_edge = float(marker.property("centreX"))
assert right_edge > marker.width() / 2, "a drift behind the camera stays clamped in the picture"
assert right_edge < marker.width(), "clamped inside the frame"
show(heading=157.0)
assert float(marker.property("centreX")) < marker.width() / 2

show(heading=float("nan"))
assert abs(float(marker.property("centreX")) - marker.width() / 2) < 1, "unknown heading: centred ring"
assert abs(cross.property("x") + cross.property("width") / 2 - marker.width() / 2) < 1, "cross follows the centre"

show()
uncertain = dict(prediction)
uncertain["uncertainty"] = 300.0
marker.setProperty("prediction", uncertain)
app.processEvents()
assert float(marker.property("ringRadius")) > base_radius, "more uncertainty, bigger ring"

broken = dict(prediction)
broken["uncertainty"] = float("nan")
broken["distance"] = float("nan")
marker.setProperty("prediction", broken)
app.processEvents()
import math
assert math.isfinite(float(marker.property("ringRadius")))
assert math.isfinite(float(marker.property("centreX")))

marker.setProperty("prediction", dict(prediction, available=False))
app.processEvents()
assert not marker.property("visible"), "no estimate, no ring and no cross"
print("ok")
"""


def test_landing_marker_moves_with_the_drift_and_hides_when_unsure():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(Path(__file__).with_name("LandingAreaMarker.qml").resolve())],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
