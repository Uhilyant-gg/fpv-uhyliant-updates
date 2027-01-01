"""O18: a camera being written holds back the closing of the window and a station update, and never for ever."""

import os
import re
import subprocess
import sys
from pathlib import Path

from source_text import startup_text

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

app = QGuiApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
engine = QQmlApplicationEngine()
engine.loadData(('''
import QtQuick
import QtQuick.Window
Window {
    id: w
    width: 640; height: 400; visible: true
    property bool closingDown: false
    property bool connected: false
    property string said: ""
    function sayRestart(text) { said = text }
    QtObject { id: cameraFlash; objectName: "flash"; property bool busy: false }
    QtObject { id: cameraReflash; objectName: "reflash"; property var states: ({}) }
    QtObject { id: telemetryRuntime; property var fields: ({}) }
    QtObject { id: quitConfirm; function open() {} }
''' + Path(sys.argv[1]).read_text(encoding="utf-8") + "}").encode(), QUrl.fromLocalFile(str(Path("Scene.qml").resolve())))
w = engine.rootObjects()[0]
flash, reflash = w.findChild(QObject, "flash"), w.findChild(QObject, "reflash")

def closes():
    w.setProperty("said", "")
    w.setProperty("closingDown", True)  # «Вийти» of the question, the hardest way
    w.close()
    app.processEvents()
    gone = not w.isVisible()
    w.show()
    return gone

assert closes(), "nothing is being written"
flash.setProperty("busy", True)
assert not closes() and "прошивається" in w.property("said"), w.property("said")
assert not w.property("closingDown"), "the screen goes on remembering itself"
flash.setProperty("busy", False)
assert closes()
reflash.setProperty("states", {"c1": {"state": "done"}, "c2": {"state": "working"}})
assert not closes()
w.setProperty("cameraWrittenSince", w.property("cameraWrittenSince") - 29 * 60000)
assert not closes()
w.setProperty("cameraWrittenSince", w.property("cameraWrittenSince") - 2 * 60000)
assert closes(), "never for ever"
reflash.setProperty("states", {"c2": {"state": "failed"}})
assert closes()
print("ok")
"""


def test_the_window_stays_open_while_a_camera_is_written_and_never_for_ever(tmp_path):
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    start = main.index("    onClosing: function (close)")
    own = re.findall(r"(?m)^    (?:readonly )?property \w+ cameraWritten.*$|^    onCameraWritten.*$", main)
    (tmp_path / "rule.txt").write_text(
        "\n".join(own) + "\n" + main[start : main.index("\n    }\n", start) + 7], encoding="utf-8"
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(tmp_path / "rule.txt")],
        cwd=HERE,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert done.returncode == 0 and "ok" in done.stdout, done.stdout + done.stderr


def test_an_update_waits_for_the_camera():
    source = startup_text()
    assert "addUpdateBlocker('прошивається камера'" in source
    assert "rt.camera_flash.busy or camera_reflash.writing()" in source


def test_any_camera_written_over_the_network_counts():
    from camera_reflash import CameraReflash

    one = CameraReflash.__new__(CameraReflash)
    for states, writing in (
        ({}, False),
        ({"c1": {"state": "done"}}, False),
        ({"c1": {"state": "failed"}, "c2": {"state": "working"}}, True),
    ):
        one._states = states
        assert one.writing() is writing
