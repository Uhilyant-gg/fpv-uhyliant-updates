"""The station's OSD styles (owner 2026-12-11): «Класичний» tiles, or «Кутки» / «HUD» / «Кільця» with icons and
moving gauges (OsdIconStyle.qml): one click switches, the pilot's on/off and places work in each, a value the station
does not have is never drawn, the flight mode / ARM (the controller's own OSD shows them) never in an icon style, and
nothing animates while all is well."""

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSettings

import station_settings
from backend import Station

APP = QCoreApplication.instance() or QCoreApplication([])

SCRIPT = r"""
import sys, time
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem, QQuickWindow

app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
overlay.setParentItem(window.contentItem())
window.resize(1280, 720); overlay.setWidth(1280); overlay.setHeight(720)
FULL = {"connected": True, "armed": True, "flightMode": "ACRO", "batteryVoltage": 15.9, "cellCount": 4,
        "batteryRemaining": 76, "gpsFix": 3, "satellites": 14, "altitude": 125.4, "groundSpeed": 14.4, "heading": 270,
        "homeBearing": 40, "linkQuality": 98, "homeDistance": 350}
overlay.setProperty("thresholds", {"cellVoltageMin": 3.5, "linkQualityMin": 50})
overlay.setProperty("enabledElements", {"homeDistance": True, "compass": False})
overlay.setProperty("telemetry", FULL)
overlay.setProperty("ipLink", {"pingMs": 32, "hasStream": True, "lossPct": 0})
window.show()

def settle(n=10):
    for _ in range(n):
        app.processEvents(); time.sleep(0.01)

def layer():
    loader = overlay.findChild(QQuickItem, "osdIconStyle")
    return loader if loader.property("active") else None

def element(name):
    # By name under the loader (a Python wrapper of the loader's «item» would delete it when collected).
    return layer().findChild(QQuickItem, "osdStyle-" + name)

def tile(name):
    return next(c for c in overlay.childItems() if c.objectName() == "osd-" + name)

# «Класичний»: the tiles, no icon layer.
overlay.setProperty("osdStyle", "classic"); settle()
assert layer() is None
assert tile("battery").isVisible() and tile("arm").isVisible() and tile("mode").isVisible()

for style in ("corners", "hud", "rings"):
    overlay.setProperty("osdStyle", style); settle(30)
    assert layer() is not None, style
    # The icon style replaces the tiles it draws; the flight mode and ARM are not drawn at all.
    for name in ("battery", "link", "altitude", "arm", "mode"):
        assert not tile(name).isVisible(), (style, name)
    for name in ("battery", "link", "ipLink", "gps", "altitude", "speed", "heading", "homeDistance"):
        e = element(name)
        assert e is not None and e.isVisible() and e.width() > 10 and e.height() > 10, (style, name)
        assert 0 <= e.x() and e.x() + e.width() <= 1280 and 0 <= e.y() and e.y() + e.height() <= 720, (style, name)
    # Nothing blinks while all is well.
    assert element("battery").opacity() == 1.0
    # Shown elements never lie on one another.
    boxes = [(n, element(n)) for n in ("battery", "link", "ipLink", "gps", "altitude", "speed", "heading", "homeDistance")]
    for i, (a, ea) in enumerate(boxes):
        for b, eb in boxes[i + 1:]:
            apart = (ea.x() + ea.width() <= eb.x() or eb.x() + eb.width() <= ea.x()
                     or ea.y() + ea.height() <= eb.y() or eb.y() + eb.height() <= ea.y())
            assert apart, (style, a, b)
    # The centre stays clean: no element over the middle third of the picture's middle.
    for n, e in boxes:
        cx, cy = e.x() + e.width() / 2, e.y() + e.height() / 2
        assert not (1280 / 3 < cx < 1280 * 2 / 3 and 720 / 3 < cy < 720 * 2 / 3), (style, n)

overlay.setProperty("osdStyle", "corners"); settle(20)
# A value the station does not have is not drawn: no GPS data = no satellites icon.
overlay.setProperty("telemetry", {k: v for k, v in FULL.items() if k not in ("gpsFix", "satellites")}); settle(20)
assert not element("gps").isVisible()
# The pilot turned an element off: gone.
overlay.setProperty("enabledElements", {"homeDistance": True, "compass": False, "speed": False}); settle(20)
assert not element("speed").isVisible()
# While arranging, a missing value is shown grey so it can be placed.
overlay.setProperty("editing", True); settle(20)
assert element("gps").isVisible()
overlay.setProperty("editing", False)
overlay.setProperty("enabledElements", {"homeDistance": True, "compass": False})
# The pilot's own place (percent of the picture) is kept in every style.
overlay.setProperty("positions", {"battery": [50, 10]}); settle(20)
for style in ("corners", "hud", "rings"):
    overlay.setProperty("osdStyle", style); settle(20)
    assert abs(element("battery").x() - 640) < 1 and abs(element("battery").y() - 72) < 1, (style, element("battery").x())
overlay.setProperty("positions", {})
# A problem: the battery's level from the thresholds, and it blinks.
overlay.setProperty("osdStyle", "corners")
overlay.setProperty("telemetry", dict(FULL, batteryVoltage=13.6, batteryRemaining=12)); settle(60)
assert overlay.tileLevel("battery") == "bad"
seen = set()
for _ in range(60):
    app.processEvents(); time.sleep(0.02); seen.add(round(element("battery").opacity(), 1))
assert min(seen) < 0.9, seen
print("ok")
"""


def test_styles_on_the_overlay():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    here = Path(__file__).resolve().parent
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(here / "OsdOverlay.qml")],
        cwd=here,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr


class Settings(dict):
    def __bool__(self):
        return True

    def value(self, key, default=None):
        return self.get(key, default)

    def setValue(self, key, value):
        self[key] = value

    def remove(self, key):
        self.pop(key, None)

    def sync(self):
        pass

    def status(self):
        return QSettings.NoError


def test_a_new_station_starts_with_corners_an_old_one_keeps_classic():
    assert Station(Settings()).osdStyle == "corners"
    old = Settings({Station.OSD_SOURCE_KEY: "auto"})
    assert Station(old).osdStyle == "classic"
    assert old[Station.OSD_STYLE_KEY] == "classic", "stored at once: it never changes by itself later"
    old[Station.OSD_ELEMENTS_KEY] = "{}"
    assert Station(old).osdStyle == "classic"


def test_one_click_switches_and_is_kept():
    settings = Settings()
    station = Station(settings)
    assert station.chooseOSDStyle("hud") and station.osdStyle == "hud"
    assert not station.chooseOSDStyle("fancy") and station.osdStyle == "hud"
    assert Station(settings).osdStyle == "hud"
    assert station.exportSettings()["osd"]["style"] == "hud"


def test_presets_carry_the_style_older_ones_stay_classic():
    assert station_settings.validate_station_settings({"osd": {"style": "rings"}})["osd"]["style"] == "rings"
    assert station_settings.validate_station_settings({"osd": {"scale": 1.0}})["osd"]["style"] == "classic"
    assert station_settings.validate_station_settings({})["osd"]["style"] == "corners"
    try:
        station_settings.validate_station_settings({"osd": {"style": "neon"}})
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown style is refused")
