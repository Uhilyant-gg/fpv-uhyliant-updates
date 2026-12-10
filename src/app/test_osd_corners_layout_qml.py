"""The default "corners" OSD layout spreads tiles and keeps bottom-right free for flight buttons.

Since 2.1.15 (owner 2026-12-10: «зменшити відстань між рядками, елементи розставляються не по сітці») every tile is
one grid row high, whole cells wide, its top-left on a cell corner, and a corner's stack has no empty rows."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow

app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
assert overlay.property("corner") == "corners"
window = QQuickWindow()
overlay.setParentItem(window.contentItem())
overlay.setProperty("enabledElements", {"homeDistance": True, "video": True})
overlay.setProperty("telemetry", {"connected": True, "armed": False, "flightMode": "ACRO", "batteryVoltage": 16.1,
                                  "gpsFix": 3, "altitude": 12, "groundSpeed": 3, "heading": 90, "homeDistance": 40})
window.show()

def tiles():
    return {c.objectName()[4:]: c for c in overlay.childItems() if c.objectName().startswith("osd-") and c.isVisible()}

for width, height in ((1920, 1080), (1280, 720), (1024, 768)):
    window.resize(width, height)
    overlay.setWidth(width); overlay.setHeight(height)
    app.processEvents()
    overlay.refreshLayoutIssues()
    assert overlay.property("layoutIssues").toVariant() == [], (width, overlay.property("layoutIssues").toVariant())
    t = tiles()
    mx, my = overlay.property("safeMarginX"), overlay.property("safeMarginY")
    cw, ch = overlay.property("cellW"), overlay.property("cellH")
    cols, rows = overlay.property("gridCols"), overlay.property("gridRows")
    left, top = overlay.property("marginCols") * cw, overlay.property("marginRows") * ch
    assert mx <= left < mx + cw and my <= top < my + ch, (left, top, mx, my)
    for name, item in t.items():
        if name in ("reticle", "horizon", "compass"):
            continue
        # On the grid: the top-left on a cell corner, one row high, whole cells wide.
        assert abs(item.x() / cw - round(item.x() / cw)) < 1e-6 and abs(item.y() / ch - round(item.y() / ch)) < 1e-6, name
        assert abs(item.height() - ch) < 1e-6 and abs(item.width() / cw - round(item.width() / cw)) < 1e-6, name
    for name in ("link", "arm", "mode"):
        assert abs(t[name].x() - left) < 1 and t[name].y() < height / 2, name
    for name in ("battery", "gps", "video"):
        assert abs(t[name].x() + t[name].width() - (cols - overlay.property("marginCols")) * cw) < 1, name
        assert t[name].y() < height / 2, name
    for name in ("altitude", "speed", "heading", "homeDistance"):
        assert abs(t[name].x() - left) < 1 and t[name].y() > height / 2, name
    # One line a row, no empty rows: link, then mode and ARM together.
    assert abs(t["link"].y() - top) < 1, (t["link"].y(), top)
    assert abs(t["mode"].y() - (t["link"].y() + ch)) < 1 and abs(t["arm"].y() - (t["mode"].y() + ch)) < 1
    for a, b in (("altitude", "speed"), ("speed", "heading"), ("heading", "homeDistance"), ("battery", "gps"), ("gps", "video")):
        assert abs(t[b].y() - (t[a].y() + ch)) < 1, (a, b, t[a].y(), t[b].y())
    assert abs(t["homeDistance"].y() + t["homeDistance"].height() - (rows - overlay.property("marginRows")) * ch) < 1
    assert t["homeDistance"].y() + t["homeDistance"].height() <= height - my
    for item in t.values():
        if item.objectName() in ("osd-reticle", "osd-horizon"):
            continue
        assert not (item.x() > width / 2 and item.y() > height / 2), "bottom-right stays free: " + item.objectName()

# A hidden tile leaves no gap in its corner.
overlay.setProperty("enabledElements", {"homeDistance": True, "video": True, "arm": False})
app.processEvents()
t = tiles()
assert "arm" not in t
assert abs(t["mode"].y() - (t["link"].y() + overlay.property("cellH"))) < 1

# A dragged tile keeps its own position.
overlay.setProperty("positions", {"battery": [50, 50]})
app.processEvents()
cw = overlay.property("cellW")
assert abs(tiles()["battery"].x() - round(overlay.width() / 2 / cw) * cw) < 1

# The classic one-corner stacks still work.
overlay.setProperty("positions", {})
overlay.setProperty("corner", "top-left")
app.processEvents()
t = tiles()
assert abs(t["battery"].x() - t["link"].x()) < 1
# Without a flight controller there are no empty "—" tiles; arranging the OSD shows them all.
overlay.setProperty("telemetry", {"connected": False})
overlay.setProperty("positions", {})
app.processEvents()
assert set(tiles()) <= {"video"}, set(tiles())
overlay.setProperty("editing", True)
app.processEvents()
assert {"link", "battery", "altitude"} <= set(tiles())
overlay.setProperty("editing", False)
overlay.setProperty("enabledElements", {})
overlay.setProperty("telemetry", {"connected": True, "batteryVoltage": 15.9})
app.processEvents()
# The compass tape (on by default, 2.1.14) stays, greyed, saying the controller gives no heading.
assert set(tiles()) == {"link", "battery", "compass"}, set(tiles())
assert overlay.findChild(QQuickItem, "osd-compass").property("grey") is True
print("ok")
"""


def test_corners_layout():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    path = str(Path(__file__).with_name("OsdOverlay.qml").resolve())
    result = subprocess.run([sys.executable, "-c", SCRIPT, path], capture_output=True, text=True, env=env, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
