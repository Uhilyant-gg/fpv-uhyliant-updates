"""A grabbed picture of a QML item reaches the recording (QML ItemGrabResult.image -> pushImage)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys, tempfile, time
from pathlib import Path
from PySide6.QtCore import QSettings, QUrl, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from dvr_runtime import DvrRuntime

class Pipe:
    frames = []
    def __init__(self, path, done): self.path = path; Path(path).write_bytes(b'')
    def start(self): pass
    def send(self, frame): Pipe.frames.append(frame.size()); return True
    def stop(self): pass

app = QGuiApplication(sys.argv)
tmp = Path(tempfile.mkdtemp())
runtime = DvrRuntime(settings=QSettings(str(tmp / 's.ini'), QSettings.IniFormat), pipeline_factory=Pipe, default_folder=str(tmp), disk=lambda job: job())
runtime.setOption('content', 'screen')
runtime.setVideoAvailable(True)
assert runtime.start()
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty('dvrRuntime', runtime)
engine.loadData(b'''
import QtQuick
import QtQuick.Window
Window {
 width: 320; height: 180; visible: true
 Item {
  id: composite; anchors.fill: parent
  Rectangle { anchors.fill: parent; color: "steelblue" }
  Timer { interval: 40; repeat: true; running: true
   onTriggered: composite.grabToImage(function(r) { dvrRuntime.pushImage(r.image) }) }
 }
}
''')
deadline = time.monotonic() + 5
while len(Pipe.frames) < 3 and time.monotonic() < deadline:
    app.processEvents(); time.sleep(0.02)
assert len(Pipe.frames) >= 3, Pipe.frames
assert Pipe.frames[0].width() == 320, Pipe.frames[0]
print('ok', flush=True)
import os; os._exit(0)
"""


def test_grabbed_screen_pictures_are_recorded():
    env = dict(os.environ, QT_QUICK_BACKEND="software")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr
