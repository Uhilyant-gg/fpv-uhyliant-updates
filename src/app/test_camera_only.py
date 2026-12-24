"""The picture that takes the flight screen's place while the window is minimised says why (camera_only)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = """
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame
app = QGuiApplication([])
from camera_only import CameraOnly
image = QImage(192, 108, QImage.Format.Format_RGB32); image.fill(QColor("#00ff00"))
now = [10.0]
only = CameraOnly(lambda: now[0])
assert only.picture(QVideoFrame(image)) is None, "nothing says that the screen is not drawn"
only.set_hidden(True)
picture = only.picture(QVideoFrame(image))
assert (picture.width(), picture.height()) == (192, 108), "no screen picture came yet: the camera's own size"
assert only.picture(QVideoFrame(image)) is None, "not more often than FPS"
only.screen(QImage(1280, 720, QImage.Format.Format_RGB32)); now[0] += 1
picture = only.picture(QVideoFrame(image))
assert (picture.width(), picture.height()) == (1280, 720)
other = CameraOnly(lambda: now[0]); other.set_hidden(True); other.screen(QImage(1280, 720, QImage.Format.Format_RGB32))
now[0] += 1; first = only.picture(QVideoFrame(image))
assert other.picture(QVideoFrame(image)).cacheKey() == first.cacheKey(), "made once for the recording and the broadcast"
# (which letters are drawn depends on this PC's fonts; the mark's dark plate does not)
green = lambda x, y: picture.pixelColor(x, y).green()
assert green(640, 360) > 200 and green(18, 720 - 18) < 120, "the mark in the corner"
print("ok")
"""


def test_the_cameras_picture_has_a_mark():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=Path(__file__).parent, env=env, capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout + out.stderr
