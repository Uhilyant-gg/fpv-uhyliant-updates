"""The station's tiles in the controller's own OSD font (owner 2026-12-09: «плитки станції тим самим шрифтом» →
short Latin lines, as a controller's OSD writes them)."""

import os
import subprocess
import sys
from pathlib import Path

import osd_displayport

SCRIPT = r"""
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
import osd_displayport

class Screen:
    variant = "INAV"

app = QGuiApplication([])
engine = QQmlEngine()
engine.addImageProvider("osdtext", osd_displayport.text_image_provider(Screen()))
engine.rootContext().setContextProperty("osdTextFont", True)
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
overlay.setParentItem(window.contentItem())
window.resize(1280, 720); overlay.setWidth(1280); overlay.setHeight(720)
overlay.setProperty("telemetry", {
    "connected": True, "freshness": {"heading": False}, "armed": True, "flightMode": "ANGLE",
    "batteryVoltage": 16.43, "batteryRemaining": 87, "gpsFix": 3, "satellites": 14, "altitude": 125.4,
    "groundSpeed": 14.4, "heading": 270, "linkQuality": 98, "rssiDbm": -62, "homeDistance": 350,
})
overlay.setProperty("ipLink", {"pingMs": 32, "hasStream": True, "lossPct": 0})
overlay.setProperty("ipControl", {"on": True, "answering": True, "state": "active", "ageMs": 14, "lossPct": 0.4})
window.show()
app.processEvents()
line = lambda name: overlay.osdLine(name)
assert overlay.property("fontTiles") is True
expected = {
    "link": "ЯКІСТЬ 98% СИГН -62ДБМ", "arm": "МОТОРИ УВІМК", "mode": "СТАБ", "battery": "16.4В 87%",
    "gps": "GPS 3D СУПУТН 14", "altitude": "ВИС 125М", "speed": "52КМ/ГОД", "heading": "КУРС ЗАСТАР",
    "homeDistance": "ДОДОМУ 350М", "ipLink": "IP 32МС 0.0%", "ipControl": "КЕР 14МС 0.4%",
}
for name, text in expected.items():
    assert line(name) == text, (name, line(name))
# Every letter is drawn in the OSD font (Ukrainian capitals the font lacks are drawn in its look): none left out.
from osd_displayport import text_cells
for name in expected:
    assert len(text_cells(line(name))) == len(line(name)), name
overlay.setProperty("ipControl", {"on": True, "answering": True, "state": "failsafe"})
assert line("ipControl") == "КЕР ФЕЙЛСЕЙВ"
# The controller's flight modes in Ukrainian; an unknown one as the controller wrote it, Betaflight's «*» kept.
for mode, word in (("ACRO", "АКРО"), ("HORIZON", "ГОРИЗОНТ"), ("!FS!", "ФЕЙЛСЕЙВ"), ("RTL", "ДОДОМУ"),
                   ("ACRO*", "АКРО*"), ("WEIRD", "WEIRD")):
    overlay.setProperty("telemetry", {"connected": True, "flightMode": mode})
    assert line("mode") == word, (mode, line("mode"))
overlay.setProperty("telemetry", {"connected": False})
assert line("link") == "ТЕЛЕМ НЕМАЄ" and line("arm") == "МОТОРИ -"
# A tile shows its line as a picture in the OSD font; the Ukrainian text is not drawn.
overlay.setProperty("telemetry", {"connected": True, "batteryVoltage": 16.4, "batteryRemaining": 87})
app.processEvents()
tile = next(c for c in overlay.childItems() if c.objectName() == "osd-battery")
picture = next(c for c in tile.childItems() if c.objectName() == "osdTileText")
label = next(c for c in tile.childItems() if c.objectName() != "osdTileText" and c.property("text") is not None)
assert picture.property("visible") is True and label.property("visible") is False
src = picture.property("source").toString()
from urllib.parse import unquote
assert src.startswith("image://osdtext/") and unquote(src).endswith("/auto/16.4В 87%"), src
import time
for _ in range(200):
    app.processEvents()
    if picture.property("implicitWidth") > 0:
        break
    time.sleep(0.02)
assert picture.property("implicitWidth") == 9 * 24, picture.property("implicitWidth")  # «16.4В 87%», HD glyphs
print("ok", flush=True)
# QML goes first, as in test_control_handover_qml: childItems() above made PySide wrap QML's own items, and the teardown at
# the process's end then touched them (0xC0000005 once on a Windows runner).
from PySide6.QtCore import QEvent

overlay.deleteLater()
window.deleteLater()
app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
engine.deleteLater()
app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
del tile, picture, label, overlay, window, component, engine
"""


def test_tiles_are_drawn_in_the_osd_font():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    here = Path(__file__).resolve().parent
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(here / "OsdOverlay.qml")],
        cwd=here,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0 and "ok" in result.stdout, (result.returncode, result.stdout + result.stderr)


def test_a_line_is_drawn_with_the_controllers_hd_font():
    from PySide6.QtGui import QGuiApplication

    QGuiApplication.instance() or QGuiApplication([])

    class Screen:
        variant = "BTFL"

    assert osd_displayport.text_cells("ip 32ms ✓") == tuple(ord(c) for c in "IP 32MS ")
    provider = osd_displayport.text_image_provider(Screen())
    image = provider.requestImage("ffffff/font/26/auto/ALT%20125M", None, None)
    assert image.height() == 36 and image.width() == 8 * 24, (image.width(), image.height())
    assert any(image.pixelColor(x, 18).alpha() > 200 for x in range(image.width())), "glyphs drawn"
    # The pilot's font: an analogue one is drawn with its own 12 × 18 glyphs, enlarged whole.
    analogue = provider.requestImage("ffffff/font/36/bf-clarity/ALT", None, None)
    assert analogue.height() == 36, analogue.height()
