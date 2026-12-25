"""In flight R / F9 stop the recording only when held 1 s (owner 2026-12-24). Main.qml's own Shortcut and function."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r'''
import re, sys
from pathlib import Path
from PySide6.QtCore import QObject, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from key_hold import KeyHold

app = QGuiApplication([])
main = Path("Main.qml").read_text(encoding="utf-8")
start = main.rindex("Shortcut {", 0, main.index('sequence: "F9"'))
end = main.index("Запис зупинено")
end = main.index("\n    }\n", end) + 7  # the end of Connections
hold = KeyHold(ms=300)
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty("keyHold", hold)
engine.loadData(("""
import QtQuick
Window { id: w; width: 200; height: 100; visible: true
 property bool connected: true
 property bool armed: true
 property int toggles: 0
 property string said: ""
 function mayBeArmed() { return armed }
 QtObject { id: dvrRuntime; objectName: "dvr"; property bool recording: false; function toggle() { recording = !recording; w.toggles++ } }
 QtObject { id: flightMessages; function showCaptureHint(text) { w.said = text } }
""" + main[start:end] + "}").encode(), QUrl.fromLocalFile(str(Path.cwd() / "probe.qml")))
window = engine.rootObjects()[0]
window.requestActivate(); QTest.qWait(100)
dvr = window.findChild(QObject, "dvr")
recording = lambda: dvr.property("recording")

QTest.keyClick(window, Qt.Key_F9); QTest.qWait(20)
assert recording() and window.property("toggles") == 1, "starts at once, armed or not"
QTest.keyClick(window, Qt.Key_F9); QTest.qWait(500)
assert recording() and "Тримайте" in window.property("said") and not hold.holding, "a short press does not end the file"
QTest.keyPress(window, Qt.Key_F9); QTest.qWait(150)
assert recording() and hold.holding
QTest.qWait(400)
assert not recording() and window.property("said") == "Запис зупинено"
QTest.qWait(300); QTest.keyRelease(window, Qt.Key_F9); QTest.qWait(50)
assert not recording() and window.property("toggles") == 2, "held longer: no new file"
QTest.keyClick(window, Qt.Key_F9)
window.setProperty("armed", False)
QTest.keyClick(window, Qt.Key_F9); QTest.qWait(20)
assert not recording() and window.property("toggles") == 4, "on the ground at once, as before"
window.setProperty("armed", True)
QTest.keyClick(window, Qt.Key_F9)
QTest.keyPress(window, Qt.Key_F9); QTest.qWait(50)
dvr.setProperty("recording", False)  # stopped by the button meanwhile
QTest.qWait(400); QTest.keyRelease(window, Qt.Key_F9)
assert not recording() and window.property("toggles") == 5, "a held key never starts a file"
print("ok")
'''


def test_the_recording_is_stopped_in_flight_only_by_a_held_key():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    out = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=Path(__file__).parent, env=env, capture_output=True, timeout=60
    )
    text = out.stdout.decode("utf-8", "replace") + out.stderr.decode("utf-8", "replace")
    assert out.returncode == 0 and "ok" in text, text[-3000:]
