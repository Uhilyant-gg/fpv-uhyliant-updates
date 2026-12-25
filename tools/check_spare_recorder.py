#!/usr/bin/env python3
"""Does the packaged station really record as the spare recorder's own process (dvr_spare, recorder_helper)?

    python tools/check_spare_recorder.py dist/FPV-Uhyliant/FPV-Uhyliant.exe

A program without a console has none of Python's standard streams, and the package may lack a library: neither is seen
from the sources. Each encoder that is here writes two seconds at 1280x720 through the packaged program; the file is
opened and counted. Then the program is killed in the middle: this process goes on and what was written opens.
"""

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "app"))

import av  # noqa: E402
import dvr_spare  # noqa: E402
import own_encoder  # noqa: E402
from PySide6.QtCore import QCoreApplication, QSize  # noqa: E402
from PySide6.QtMultimedia import QVideoFrame, QVideoFrameFormat  # noqa: E402

FRAMES = 60


def wait(app, condition, seconds=60.0):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    return condition()


def record(app, exe, path, encoder, kill=False):
    over = []
    bad = [name for name in own_encoder.spares() if name != encoder]
    spare = dvr_spare.SpareRecorderPipeline(path, over.append, bad=bad, argv=[exe, "--recorder-helper"])
    spare.configure({"rate": 30, "quality": "high", "sound": "1"})
    began = time.monotonic()
    spare.start()
    if not wait(app, lambda: spare._ready or spare._ended):
        raise SystemExit("the helper did not answer")
    ready = time.monotonic() - began
    for number in range(FRAMES):
        frame = QVideoFrame(QVideoFrameFormat(QSize(1280, 720), QVideoFrameFormat.PixelFormat.Format_YUV420P))
        frame.setStartTime(number * 33_333)
        spare.send(frame)
        spare.send_audio(bytes(2 * 1600), number * 33_333)
    if not wait(app, lambda: spare._ended or (not spare._line and spare._sent == spare._seen == FRAMES)):
        raise SystemExit("the helper does not take pictures")
    if spare._ended:
        return None, spare.error or spare.exit_code
    if kill:
        time.sleep(1)
        spare.kill()
        if not wait(app, lambda: spare._ended, 10):
            raise SystemExit("a killed helper was not noticed")
    spare.stop()
    if not wait(app, lambda: over, 10):
        raise SystemExit("the helper did not finish")
    with av.open(str(path)) as file:
        count = sum(1 for _ in file.demux(video=0)) - 1
    if not kill and (count != FRAMES or not spare.whole or over != [False] or spare.exit_code != 0):
        raise SystemExit(f"{encoder}: {count} of {FRAMES} pictures, whole={spare.whole}, code {spare.exit_code}")
    return ready, count


def main():
    exe = str(Path(sys.argv[1]).resolve())
    app = QCoreApplication([])
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for encoder in own_encoder.spares():
            ready, said = record(app, exe, Path(folder) / f"{encoder}.mp4", encoder)
            print(
                f"{encoder}: " + (f"not here ({said})" if ready is None else f"{said} pictures, ready in {ready:.2f} s")
            )
            if ready is None and encoder == own_encoder.LAST:
                raise SystemExit("the encoder that needs nothing of the PC does not work in the package")
        ready, said = record(app, exe, Path(folder) / "killed.mp4", own_encoder.LAST, kill=True)
        print(f"killed in the middle: {said} pictures in the file")
        if not said or said < 10:
            raise SystemExit("what was recorded before the kill does not open")
    print("ok")


if __name__ == "__main__":
    main()
