"""The broadcast with the camera's sound, end to end with a real ffmpeg (CI: the narrow ffmpeg right after its build).

BroadcastEncoder runs exactly as in a flight (the picture through ffmpeg's pipe, the sound over its local TCP input),
only the destination is a file: 4 s of pictures and a 440 Hz tone that starts 1 s in. The file must hold both tracks,
the sound loud where the tone was, silent before it, and as long as the picture.

    python tools/check_broadcast_sound.py <ffmpeg.exe>
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "app"))

import av  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

import broadcast_encoder  # noqa: E402

SECONDS, FPS, TONE_FROM = 4.0, 25, 1.0


def main(ffmpeg: str) -> int:
    folder = Path(tempfile.gettempdir()) / f"uh-broadcast-sound-{os.getpid()}"  # mkdtemp's owner-only ACL (3.13+)
    folder.mkdir(exist_ok=True)
    out = folder / "sound.ts"
    broadcast_encoder.output_args = lambda _destination: ["-f", "mpegts", str(out)]
    encoder = broadcast_encoder.BroadcastEncoder("srt://127.0.0.1:9", fps=FPS, target_height=180, ffmpeg=ffmpeg)
    if not encoder.start():
        print("encoder did not start")
        return 1
    if not encoder._sound:
        print("this ffmpeg takes no raw sound (s16le)")
        return 1
    image = QImage(320, 180, QImage.Format.Format_RGBA8888)
    image.fill(QColor(20, 60, 120))
    start = time.monotonic()
    fed = 0
    while time.monotonic() - start < SECONDS:
        now = time.monotonic() - start
        encoder.push_image(image)
        while fed < int(now * 48000):
            t = (fed + np.arange(960)) / 48000
            tone = (9000 * np.sin(2 * math.pi * 440 * t) * (t >= TONE_FROM)).astype("<i2")
            encoder.push_audio(tone.tobytes())
            fed += 960
        time.sleep(0.02)
    # End like a finished file, not a killed one: the sound's socket closed, then the pictures' pipe, then wait.
    process = encoder._process
    sent = encoder._sent
    encoder._stop_requested = True
    for thread in (encoder._writer, encoder._audio_thread):
        if thread is not None:
            thread.join(timeout=3)
    try:
        process.stdin.close()
        process.wait(timeout=20)
    except Exception as error:  # noqa: BLE001
        print("ffmpeg did not finish:", error)
    if encoder._drain is not None:
        encoder._drain.join(timeout=3)
    log = list(encoder._log)
    encoder.stop()
    print(f"pictures sent {sent}")
    print("ffmpeg said:", *(log or ["(nothing)"]), sep="\n  ")
    size = out.stat().st_size if out.exists() else 0
    print(f"file {size} bytes, ffmpeg exit {process.poll() if process else None}")
    if size < 1000:
        return 1
    with av.open(str(out)) as container:
        kinds = sorted(s.type for s in container.streams)
        print("streams", kinds)
        if kinds != ["audio", "video"]:
            return 1
        sound = np.concatenate([f.to_ndarray().reshape(-1) for f in container.decode(audio=0)])
    rate = 48000 * 2  # stereo, interleaved after reshape
    quiet = float(np.abs(sound[: int(0.6 * rate)]).max())
    loud = float(np.abs(sound[int(2.0 * rate) : int(3.0 * rate)]).max())
    length = len(sound) / rate
    print(f"before the tone {quiet:.3f}, during it {loud:.3f}, sound {length:.2f} s")
    return 0 if quiet < 0.05 and loud > 0.1 and length > SECONDS - 1.5 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
