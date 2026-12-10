"""The station's OSD grid (owner 2026-12-10 on 2.1.14: «зменшити відстань між рядками, елементи розставляються не по
сітці»): an old saved layout's stacks lose their gaps once, in the pilot's order, and each line shows on the grid."""

import json
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication

import osd_elements
from backend import Station
from osd_presets import OsdPresetsRuntime
from test_osd_presets import Settings

APP = QCoreApplication.instance() or QCoreApplication([])
HERE = Path(__file__).resolve().parent

# The owner's screen on 2.1.14: one column, a line every ≈6 %, an empty place before «TLM OK», a right column apart.
OLD = {
    "ipControl": [3.1, 5.0],
    "ipLink": [3.13, 11.0],
    "mode": [3.12, 17.0],
    "arm": [3.12, 23.0],
    "link": [2.2, 35.0],
    "altitude": [3.1, 47.0],
    "speed": [3.1, 53.0],
    "heading": [3.1, 59.0],
    "battery": [80.0, 5.0],
    "reticle": [50.0, 50.0],
}


def column(packed, names):
    return [packed[n][1] for n in names]


def test_pack_keeps_the_order_and_the_left_edge_and_closes_the_gaps():
    packed = osd_elements.pack_stacks(OLD)
    names = ["ipControl", "ipLink", "mode", "arm", "link", "altitude", "speed", "heading"]
    ys = column(packed, names)
    assert ys == sorted(ys) and len(set(ys)) == len(ys), ys  # the pilot's order, top to bottom
    assert all(b - a == osd_elements.STACK_PITCH_PCT for a, b in zip(ys, ys[1:])), ys  # each right under the one above
    assert packed["ipControl"] == [2.2, 5.0]  # the first stays where it was (the column's left edge)
    assert {packed[n][0] for n in names} == {2.2}  # «TLM OK» no longer starts left of the others
    assert packed["battery"] == [80.0, 5.0] and packed["reticle"] == [50.0, 50.0]  # elsewhere: untouched


def test_a_wide_gap_is_the_pilots_own_and_stays():
    packed = osd_elements.pack_stacks({"altitude": [3, 10], "speed": [3, 16], "heading": [3, 40]})
    assert packed["speed"] == [3, 10.5] and packed["heading"] == [3, 40]


def test_the_station_packs_its_saved_places_once():
    settings = Settings({Station.OSD_ELEMENTS_KEY: json.dumps(OLD)})
    station = Station(settings)
    assert station.osdElements["mode"][1] == 6.0
    assert settings[Station.OSD_GRID_VERSION_KEY] == osd_elements.GRID_VERSION
    # A gap the pilot leaves after the new grid is his: never packed again.
    station.setOSDElementPosition("speed", 3.1, 20.0)
    again = Station(settings)
    assert again.osdElements["speed"] == [3.1, 20.0]


def test_old_presets_are_packed_once_and_marked(tmp_path):
    path = tmp_path / "osd-presets.json"
    station = Station(Settings())
    osd = dict(station.exportSettings()["osd"], elements=OLD)
    path.write_text(json.dumps({"active": "a", "presets": [{"id": "a", "name": "Старий", "osd": osd}]}), "utf-8")
    OsdPresetsRuntime(station, path)
    data = json.loads(path.read_text("utf-8"))
    assert data["grid"] == osd_elements.GRID_VERSION
    assert data["presets"][0]["osd"]["elements"]["mode"] == [2.2, 6.0]


SCRIPT = r"""
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
import json
import osd_elements
OLD = json.loads(sys.argv[2])

app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
overlay = component.create()
assert overlay is not None, [e.toString() for e in component.errors()]
window = QQuickWindow()
overlay.setParentItem(window.contentItem())
overlay.setProperty("editing", True)
overlay.setProperty("enabledElements", {"homeDistance": True, "compass": False})
overlay.setProperty("positions", osd_elements.pack_stacks(OLD))
window.show()
names = ["ipControl", "ipLink", "mode", "arm", "link", "altitude", "speed", "heading"]
for width, height, scale in ((1920, 1080, 1.0), (1280, 720, 1.0), (800, 450, 0.8), (2560, 1440, 1.4)):
    window.resize(width, height)
    overlay.setProperty("scaleFactor", scale)
    overlay.setWidth(width); overlay.setHeight(height)
    app.processEvents()
    cw, ch = overlay.property("cellW"), overlay.property("cellH")
    t = {c.objectName()[4:]: c for c in overlay.childItems() if c.objectName().startswith("osd-") and c.isVisible()}
    # The old stack: one line a row, no empty rows, all from the same column, in the pilot's order.
    rows = [t[n].y() / ch for n in names]
    assert rows == [rows[0] + i for i in range(len(names))], (width, rows)
    assert len({t[n].x() for n in names}) == 1, (width, [t[n].x() for n in names])
    for name, item in t.items():
        if name in ("reticle", "horizon", "compass"):
            continue
        assert abs(item.x() / cw - round(item.x() / cw)) < 1e-6 and abs(item.y() / ch - round(item.y() / ch)) < 1e-6, name
        assert abs(item.height() - ch) < 1e-6, name
    overlay.refreshLayoutIssues()
    assert not [i for i in overlay.property("layoutIssues").toVariant() if i.get("kind") == "overlap"], (width, overlay.property("layoutIssues").toVariant())
if len(sys.argv) > 3:
    window.resize(1280, 720); overlay.setProperty("scaleFactor", 1.0); overlay.setWidth(1280); overlay.setHeight(720)
    overlay.setProperty("positions", {})
    app.processEvents()
    window.grabWindow().save(sys.argv[3])
print("ok")
"""


def test_an_old_stack_shows_packed_on_the_grid_at_every_size():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    args = [sys.executable, "-c", SCRIPT, str(HERE / "OsdOverlay.qml"), json.dumps(OLD)]
    if os.environ.get("OSD_GRID_SHOT"):
        args.append(os.environ["OSD_GRID_SHOT"])
    result = subprocess.run(args, cwd=HERE, env=env, capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stderr + result.stdout
