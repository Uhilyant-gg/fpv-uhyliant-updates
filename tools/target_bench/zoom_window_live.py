"""The zoom window as the station draws it, on this PC's graphics card, before and after holding it still (owner
2026-12-17, «тремтіння картинки в вікні зуму, потрібна стабілізація»). A developer tool, not part of the station.

A made-up flight (scenes.py: a still of a real clip, the drone's vibration / jolts / roll) is decoded-to-YUV frame by
frame and put through the station's own pieces exactly as the main video does it: zone_tracker (its thread, the
held-still cut), LowLatencyPlayer's frame_to_qt, the main VideoOutput and TargetZoom.qml with its shader. Every frame
the window is grabbed from the screen; then:

- the window's shake: how its picture moves from frame to frame (zoom_steady.motion on the grabbed pictures:
  px of the window a frame, RMS, and its roll, degrees a frame);
- `--out PNG`: the window averaged over `--average` frames in a row, «було» above «стало» — a shaking window averages
  into a smear, a still one stays sharp.

Run (Windows, the station's Python): python tools/target_bench/zoom_window_live.py --still fox.webm --kind vibe
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import tempfile
import time
from fractions import Fraction
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1] / "src" / "app"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(APP))

import scenes  # noqa: E402

# the station's own size of picture: 1280×720
scenes.W, scenes.H = 1280, 720
scenes._GRID = np.mgrid[0 : scenes.H, 0 : scenes.W].astype(np.float32)

QML = b"""
import QtQuick
import QtMultimedia
Item {
 id: area
 width: 1280; height: 720
 VideoOutput { id: main; objectName: "main"; anchors.fill: parent; fillMode: VideoOutput.PreserveAspectFit }
 TargetZoom { id: box; objectName: "box"; video: main; area: area }
}
"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--still", required=True, help="a picture or a video (one frame of it) for the ground")
    ap.add_argument("--kind", default="vibe", help="scenes.Motion kind: hover, shake, vibe, roll, …")
    ap.add_argument("--frames", type=int, default=150)
    ap.add_argument("--average", type=int, default=20)
    ap.add_argument("--out", default="")
    ap.add_argument("--shots", default="", help="a folder: the whole window at the middle frame of each run")
    a = ap.parse_args(argv)

    import av
    from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickItem, QQuickView

    import bench
    import zone_tracker
    import zoom_steady
    from low_latency_player import frame_to_qt
    from target_look import TargetLook

    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    zone_tracker.ZOOM_STALE_S = 1e9  # made-up frames come slowly here (each is rendered): never «stale»
    still = bench.load_stills([a.still], 1)[0][1]
    if still.shape[1] < 1600:  # the ground at least as big as the made-up camera needs
        k = math.ceil(1600 / still.shape[1])
        still = np.ascontiguousarray(np.kron(still, np.ones((k, k, 1), np.float32)))

    class Zone(QObject):
        changed = Signal()

        def __init__(self, tracker):
            super().__init__()
            self.tracker = tracker
            self.held = False
            tracker.changed.connect(self._follow)

        def _follow(self):
            if self.held:
                x, y = self.tracker.x, self.tracker.y
                self.tracker.setShown(x - 0.05, y - 0.05, 0.1, 0.1)

        @Slot(float, float)
        def click(self, x, y):
            pass

        def aim(self, x, y):
            self.held = True
            self.tracker.set_active(True, x, y)
            self.tracker.setShown(x - 0.05, y - 0.05, 0.1, 0.1)
            self.changed.emit()

        hasTarget = Property(bool, lambda self: self.held, notify=changed)
        kind = Property(str, lambda self: "track", notify=changed)
        searching = Property(bool, lambda self: False, notify=changed)
        outside = Property(bool, lambda self: False, notify=changed)
        word = Property(str, lambda self: "", notify=changed)  # no word over the picture measured

    def run(steady: bool):
        tracker = zone_tracker.ZoneTrackerRuntime()
        zone = Zone(tracker)
        look = TargetLook(Path(tempfile.mkdtemp()) / "target-look.json")
        view = QQuickView()
        view.engine().addImportPath(str(APP))
        ctx = view.rootContext()
        ctx.setContextProperty("zoneTracker", tracker)
        ctx.setContextProperty("cameraZone", zone)
        ctx.setContextProperty("targetLook", look)
        path = APP / "_zoom_window_live.qml"
        path.write_bytes(QML)
        try:
            view.setSource(QUrl.fromLocalFile(str(path)))
            assert view.status() == QQuickView.Ready, [e.toString() for e in view.errors()]
        finally:
            path.unlink()
        view.show()
        root = view.rootObject()
        sink = root.findChild(QQuickItem, "main").property("videoSink")
        box = root.findChild(QQuickItem, "box")
        rng = np.random.default_rng(1)
        target = scenes.pick_target(still, rng)
        motion = scenes.Motion(a.kind, still.shape[1], still.shape[0], seed=1)
        grabs = []

        def pump(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()

        for k in range(a.frames):
            t = k / scenes.FPS
            rgb, viewp = scenes.render(still, target, motion, t, rng, prev_t=t - 0.5 / scenes.FPS)
            frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(rgb), format="rgb24").reformat(format="yuv420p")
            frame.pts = k
            frame.time_base = Fraction(1, scenes.FPS)
            if k == 0:
                tx, ty = scenes.project(target, viewp)
                zone.aim(tx / scenes.W, ty / scenes.H)
                pump(0.1)
            if not steady:
                tracker.setZoomCut(0, 0)  # as 2.1.35: the window cuts the main video itself
            when = int(frame.time * 1_000_000)
            tracker.offer(frame)
            end = time.monotonic() + 1.0
            while when not in tracker._places and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.001)
            qt = frame_to_qt(frame)
            qt.setStartTime(when)
            tracker.displayed(when, qt)  # as LowLatencyPlayer: the tracker hears of the frame, then the screen gets it
            sink.setVideoFrame(qt)
            pump(0.03)
            if k >= 10:
                img = view.grabWindow()
                if a.shots and k == a.frames // 2:
                    img.save(str(Path(a.shots) / f"window-{'steady' if steady else 'before'}.png"))
                    sv = box.findChild(QQuickItem, "targetZoomSteadyVideo")
                    print(
                        "pose",
                        dict(tracker.zoomPose),
                        "region",
                        box.property("region"),
                        "zoom",
                        box.property("steadyZoom"),
                        "tex",
                        box.property("regionPixels"),
                        "cut",
                        tracker._cut,
                        "video",
                        sv.property("width"),
                        sv.property("height"),
                        flush=True,
                    )
                r = img.devicePixelRatio()
                x, y, w, h = (int(round(box.property(n) * r)) for n in ("x", "y", "width", "height"))
                # the window without its edges (the ×N badge)
                x, y, w, h = x + w // 10, y + h // 10, w - w // 5, h - h // 5
                img = img.copy(x, y, w, h).convertToFormat(img.Format.Format_RGB888)
                ptr = img.constBits()
                arr = np.frombuffer(ptr, np.uint8).reshape(h, img.bytesPerLine())[:, : w * 3].reshape(h, w, 3)
                grabs.append(arr.copy())
        steady_seen = bool(tracker.zoomSteady)
        tracker.shutdown()
        view.close()
        return grabs, steady_seen

    def shake(grabs):
        moves, turns = [], []
        for p, q in zip(grabs, grabs[1:]):
            gp, gq = p.mean(2, dtype=np.float32), q.mean(2, dtype=np.float32)
            h, w = gp.shape
            m = zoom_steady.motion(gp, gq, w / 2, h / 2, min(w, h) / 2.6)
            if m is None:
                continue
            ma, mb, tx, ty = m
            corners = ((w * 0.3, h * 0.3), (w * 0.7, h * 0.3), (w * 0.7, h * 0.7), (w * 0.3, h * 0.7))
            moves.append(np.mean([math.hypot(ma * x - mb * y + tx - x, mb * x + ma * y + ty - y) for x, y in corners]))
            turns.append(math.degrees(math.atan2(mb, ma)))
        return float(np.sqrt(np.mean(np.square(moves)))), float(np.sqrt(np.mean(np.square(turns))))

    before, _ = run(False)
    after, held = run(True)
    print(f"held-still frames reached the window: {held}", flush=True)
    sb, rb = shake(before)
    sa, ra = shake(after)
    print(f"{a.kind}: window shake {sb:.2f} → {sa:.2f} px a frame, roll {rb:.2f}° → {ra:.2f}° a frame", flush=True)
    if a.out:
        from PySide6.QtGui import QImage

        n = min(a.average, len(before), len(after))
        mid = len(before) // 2 - n // 2
        top = np.mean(before[mid : mid + n], 0)
        bottom = np.mean(after[mid : mid + n], 0)
        w = min(top.shape[1], bottom.shape[1])
        gap = np.full((8, w, 3), 255.0)
        both = np.ascontiguousarray(np.concatenate([top[:, :w], gap, bottom[:, :w]], 0).astype(np.uint8))
        h = both.shape[0]
        QImage(both.tobytes(), w, h, 3 * w, QImage.Format.Format_RGB888).save(a.out)
        print("saved", a.out, flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
