"""OSD «Керування по IP» (P0.12 step 1): how long ago the camera got the last control frame, and the loss."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from PySide6.QtCore import QUrl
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
overlay.setProperty("enabledElements", {"ipControl": True})


def tile():
    def walk(item):
        for node in item.childItems():
            if node.objectName() == "osd-ipControl" and node.isVisible():
                return node
            found = walk(node)
            if found is not None:
                return found
        return None
    for _ in range(3): app.processEvents()
    return walk(overlay)


def show(link):
    overlay.setProperty("ipControl", link)
    found = tile()
    return found.property("tileText") if found is not None else None


assert show({"on": False}) is None, "control off: no tile"
assert show({"on": True, "answering": True, "state": "active", "ageMs": 14, "lossPct": 0.4}) == "КЕР 14 мс · 0,4%"
assert overlay.tileLevel("ipControl") == ""
show({"on": True, "answering": True, "state": "active", "ageMs": 130, "lossPct": None})
assert overlay.tileLevel("ipControl") == "warn", "a few frames in a row lost"
show({"on": True, "answering": True, "state": "active", "ageMs": 14, "lossPct": 6.0})
assert overlay.tileLevel("ipControl") == "bad"
assert show({"on": True, "answering": True, "state": "failsafe", "ageMs": 900}) == "КЕР: аварійний режим"
assert overlay.tileLevel("ipControl") == "bad"
assert show({"on": True, "answering": False}) == "КЕР: камера не відповідає"
assert overlay.tileLevel("ipControl") == "bad"
overlay.setProperty("enabledElements", {"ipControl": False})
assert show({"on": True, "answering": True, "state": "active", "ageMs": 14}) is None, "the pilot can hide it"
if len(sys.argv) > 2:
    overlay.setProperty("enabledElements", {"ipControl": True, "ipLink": True})
    overlay.setProperty("ipLink", {"pingMs": 48, "lossPct": 0.3, "hasStream": True, "control": True})
    show({"on": True, "answering": True, "state": "active", "ageMs": 14, "lossPct": 0.4})
    window.grabWindow().save(sys.argv[2])
print("ok")
"""


def run(*extra):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    return subprocess.run(
        [sys.executable, "-c", SCRIPT, str(Path(__file__).with_name("OsdOverlay.qml").resolve()), *extra],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_ip_control_osd_tile_qml():
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
