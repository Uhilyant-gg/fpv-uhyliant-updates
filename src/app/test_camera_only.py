"""The picture that takes the flight screen's place while the window is minimised says why (camera_only)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = """
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtMultimedia import QVideoFrame
app = QGuiApplication([])
import threading, time
import camera_only
from camera_only import CameraOnly
image = QImage(192, 108, QImage.Format.Format_RGB32); image.fill(QColor("#00ff00"))
now = [10.0]
def make():
    got = []
    return CameraOnly(lambda: now[0], lambda p: got.append((p, threading.get_ident()))), got
def wait(*lists):
    end = time.monotonic() + 10
    while not all(lists) and time.monotonic() < end:
        app.processEvents(); time.sleep(0.005)
    time.sleep(0.05); app.processEvents()
    return [l.pop(0)[0] if l else None for l in lists]
camera_only.MAKER.warm()
only, got = make()
only.offer(QVideoFrame(image)); time.sleep(0.1); app.processEvents()
assert not got, "nothing says that the screen is not drawn"
only.set_hidden(True)
only.offer(QVideoFrame(image)); only.offer(QVideoFrame(image))
while not got: app.processEvents()
assert got[0][1] == threading.get_ident(), "handed over on the screen's thread"
picture, = wait(got)
assert (picture.width(), picture.height()) == (192, 108), "no screen picture came yet: the camera's own size"
assert not got, "not more often than FPS"
screen = QImage(1280, 720, QImage.Format.Format_RGB32)
only.screen(screen); now[0] += 1; time.sleep(0.07)
only.offer(QVideoFrame(image)); picture, = wait(got)
assert (picture.width(), picture.height()) == (1280, 720)
other, too = make(); other.set_hidden(True); other.screen(screen)
now[0] += 1; time.sleep(0.07)
only.offer(QVideoFrame(image)); other.offer(QVideoFrame(image))
one, two = wait(got, too)
assert one.cacheKey() == two.cacheKey(), "made once for the recording and the broadcast"
# Made off the screen's thread; never a queue; a picture that comes too late is not used.
jobs = []; camera_only.MAKER = camera_only.Maker(submit=lambda job, gave_up: jobs.append(job))
now[0] += 1; only.offer(QVideoFrame(image)); assert len(jobs) == 1 and not got
time.sleep(0.07); now[0] += 1; only.offer(QVideoFrame(image)); assert len(jobs) == 1, "the last one is still being made"
only.set_hidden(False); only.screen(screen); jobs.pop()(); app.processEvents(); assert not got, "the screen's own are back"
only.set_hidden(True); time.sleep(0.07); now[0] += 1; only.offer(QVideoFrame(image)); only.begin(); jobs.pop()(); app.processEvents()
assert not got, "a new recording began meanwhile"
class Broken:
    def toImage(self): raise RuntimeError("x")
time.sleep(0.07); only.offer(Broken())
try: jobs.pop()()
except RuntimeError: pass
time.sleep(0.07); now[0] += 1; only.offer(QVideoFrame(image)); jobs.pop()(); app.processEvents(); assert got, "a broken frame stops nothing"
# A picture that hangs is given up: the next one comes without a restart, the late one is not used.
class Hung:
    free = threading.Event()
    def toImage(self): self.free.wait(20); return image
camera_only.MAKER = camera_only.Maker(limit_s=0.4); got.clear()
time.sleep(0.07); now[0] += 1; only.offer(Hung())
time.sleep(0.07); now[0] += 1; only.offer(QVideoFrame(image)); app.processEvents(); assert not got
end = time.monotonic() + 10
while not got and time.monotonic() < end:
    now[0] += 1; only.offer(QVideoFrame(image)); app.processEvents(); time.sleep(0.02)
assert got, "pictures again after a hung one"
time.sleep(0.2); app.processEvents(); got.clear()
Hung.free.set(); time.sleep(0.2); app.processEvents(); assert not got, "the hung one came back too late"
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
