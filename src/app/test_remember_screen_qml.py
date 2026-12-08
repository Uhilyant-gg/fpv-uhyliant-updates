"""The screen as the pilot left it comes back after a restart (owner, 2026-12-08: «станція має пам'ятати ВСІ
налаштування»): a window's chosen tab, the wheel zoom; and the flight screen's wiring for the rest."""

import os
import subprocess
import sys
from pathlib import Path

from source_text import startup_text

SCRIPT = r"""
import sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from ui_preferences import UiPreferences

app = QGuiApplication(sys.argv)
path = Path(tempfile.mkdtemp()) / "ui-preferences.json"

keep = []

def run(prefs):
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("uiPreferences", prefs)
    comp = QQmlComponent(engine)
    comp.setData('''
import QtQuick
Item {
 width: 900; height: 500
 TabbedHub { id: hub; anchors.fill: parent; title: "Налаштування станції"
  tabs: [{key: "osd", label: "OSD"}, {key: "video", label: "Відео"}, {key: "sound", label: "Звук"}] }
 Item { width: 400; height: 300; VideoZoom { objectName: "zoom" } }
}
'''.encode('utf-8'), QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
    root = comp.create()
    assert root is not None, [e.toString() for e in comp.errors()]
    app.processEvents()
    keep.append((engine, comp, root, prefs))
    return engine, root

engine, root = run(UiPreferences(path))
hub = root.findChild(QObject, "tabbedHub")
assert hub.property("currentKey") == "osd", "nothing saved: the first tab"
hub.setProperty("currentKey", "sound"); app.processEvents()

# «The station started again».
engine, root = run(UiPreferences(path))
assert root.findChild(QObject, "tabbedHub").property("currentKey") == "sound", "the tab chosen last time"

zoom = root.findChild(QObject, "zoom")
from PySide6.QtCore import QMetaObject, Q_ARG, Q_RETURN_ARG
zoom.setProperty("targetFactor", 3.0)
QMetaObject.invokeMethod(zoom, "showView", Q_ARG("QVariant", {"f": 3.0, "rx": 0.4, "ry": 0.9}))
assert abs(zoom.property("factor") - 3.0) < 1e-6
assert abs(zoom.property("rx") - 0.4) < 1e-6 and abs(zoom.property("ry") - 2 / 3) < 1e-6, "kept inside the picture"
print("ok", flush=True)
import os; os._exit(0)
"""


def test_a_window_tab_and_the_zoom_come_back():
    env = dict(os.environ, QT_QUICK_BACKEND="software")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]


def test_the_flight_screen_restores_what_the_pilot_left_and_nothing_that_acts_on_the_drone():
    main = (Path(__file__).resolve().parent / "Main.qml").read_text(encoding="utf-8")
    start = main.index("function restoreFlightScreen()")
    body = main[start : main.index("\n    }", start)]
    for sheet in ("hardwarePopup", "connectionPopup", "videoPresetsPopup"):
        assert f'"{sheet}": {sheet}' in body
    assert "ui.flightBarHidden === true" in body and "ui.mainDetached === true" in body
    # Never brought back by itself (owner): control over IP, recording, LIVE, «Втрачено».
    for unsafe in ("cameraAgent", "dvrRuntime", "broadcast", "markLost", "setEnabled"):
        assert unsafe not in body, unsafe
    assert "extraWindows.restoreSession();" in main and "mainZoom.showView(extraWindows.mainZoom)" in main


def test_the_station_always_starts_on_the_home_screen(tmp_path, monkeypatch):
    """A camera left active opened the flight screen at start with no video receiver (owner's camera, 2026-12-08):
    the start clears it, the flight screen opens only through «▶ Політ» / «Почати політ»."""
    import devices as devices_module

    monkeypatch.setattr(devices_module, "DATA", tmp_path)
    monkeypatch.setattr(devices_module, "DB", tmp_path / "devices.sqlite3")
    monkeypatch.setattr(devices_module, "LEGACY_DB", tmp_path / "devices.json", raising=False)
    monkeypatch.setattr(devices_module, "interfaces", lambda: [])
    d = devices_module.Devices()
    did = d.addDevice("Camera", "Camera", "192.168.1.40", 80, "Network", "")
    d.setActive(did)
    restarted = devices_module.Devices()
    assert restarted.activeName != "", "the database remembers the active camera"
    restarted.clearActive()  # what main.py does right after loading the devices
    assert restarted.activeName == "" and restarted.activeId == ""

    here = Path(__file__).resolve().parent
    main_py = startup_text(here)
    start = main_py.index("    d = Devices()\n")
    assert "d.clearActive()" in main_py[start : start + 600], "cleared before anything reads the active camera"
    # The flight screen is the page shown only while a camera is active (connected = an active camera).
    qml = (here / "Main.qml").read_text(encoding="utf-8")
    assert 'property bool connected: devicesModel.activeName !== ""' in qml
    assert "currentIndex: !connected && !setupMode ? 0 : 1" in qml
