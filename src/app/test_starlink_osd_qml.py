"""Starlink OSD tiles: state, quality and the update ban, with human text only."""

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
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
overlay.setParentItem(window.contentItem())
overlay.setWidth(1280)
overlay.setHeight(720)
window.resize(1280, 720)
window.show()
overlay.setProperty("telemetry", {"connected": True})
overlay.setProperty("enabledElements", {"starlink": True, "starlinkQuality": True})
for _ in range(3): app.processEvents()


def child_or_none(name):
    # A tile is made once and hidden when it has nothing to show: «no tile» means none visible.
    def walk0(item):
        for node in item.childItems():
            if node.objectName() == name and node.isVisible():
                return node
            found = walk0(node)
            if found is not None:
                return found
        return None
    return walk0(overlay)

def child(name):
    def walk(item):
        for node in item.childItems():
            if node.objectName() == name:
                return node
            found = walk(node)
            if found is not None:
                return found
        return None
    found = walk(overlay)
    assert found is not None, name
    return found


assert child_or_none("osd-starlink") is None, "no dish, no tile"
assert child_or_none("osd-starlinkQuality") is None, "no dish, no quality tile"

overlay.setProperty("starlinkAvailable", True)
overlay.setProperty("starlinkStatus", {"stateText": "на зв’язку", "latencyMs": 42, "dropPct": 0.1,
                                       "obstructedPct": 0.3, "downMbps": 120.0, "upMbps": 12.0})
for _ in range(3): app.processEvents()
state_tile = child("osd-starlink")
quality_tile = child("osd-starlinkQuality")
assert state_tile.property("visible"), "the dish tile appears"
assert "на зв’язку" in state_tile.property("tileText") and "42" in state_tile.property("tileText")
assert quality_tile.property("visible"), "the quality tile appears"
assert "небо" in quality_tile.property("tileText") and "0,3%" in quality_tile.property("tileText")

overlay.setProperty("starlinkSafety", {"blocked": True, "text": "Оновлення Starlink 65%", "progress": 65})
for _ in range(3): app.processEvents()
assert "Оновлення Starlink 65%" in child("osd-starlink").property("tileText"), "an update replaces the state line"

overlay.setProperty("starlinkSafety", {"blocked": False, "text": "", "progress": 0})
overlay.setProperty("starlinkAvailable", False)
for _ in range(3): app.processEvents()
assert child_or_none("osd-starlink") is None and child_or_none("osd-starlinkQuality") is None

overlay.setProperty("enabledElements", {"starlink": False, "starlinkQuality": False})
overlay.setProperty("starlinkAvailable", True)
for _ in range(3): app.processEvents()
assert child_or_none("osd-starlink") is None, "the pilot can keep the tiles off"
print("ok")
"""


def test_starlink_osd_tiles_qml():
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
