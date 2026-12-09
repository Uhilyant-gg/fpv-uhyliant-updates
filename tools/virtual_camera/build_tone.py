"""Build tools/virtual_camera/tone.opus: the virtual camera's «microphone» (owner, 2026-12-09: the camera's sound).

Two seconds of a test sound as our firmware sends it: Opus, 48 kHz mono, 20 ms a packet, ≈24 kbit/s (Waybeam with our
libopus settings). A 440 Hz tone that beeps twice a second (0.25 s on, 0.25 s off), so a listener hears at once that
the sound is alive and in time. The camera stand-in (rtsp.AudioStreamer) loops the packets as RTP type 98 in the
video's own stream; it needs no Opus encoder of its own (the owner's WSL has only plain Python).

File: for each packet, its length (2 bytes, big-endian) and the packet. Needs PyAV with libopus:

    python tools/virtual_camera/build_tone.py
"""

from __future__ import annotations

import math
import struct
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

TARGET = Path(__file__).with_name("tone.opus")
RATE, SECONDS, FRAME = 48000, 2.0, 960
TONE_HZ, BEEP_S, LEVEL = 440.0, 0.25, 0.3


def samples() -> np.ndarray:
    t = np.arange(int(RATE * SECONDS)) / RATE
    on = (np.floor(t / BEEP_S) % 2) == 0
    # soft edges (5 ms) so the beeps do not click
    edge = np.minimum(1.0, np.minimum(t % BEEP_S, BEEP_S - t % BEEP_S) / 0.005)
    return (LEVEL * 32767 * np.sin(2 * math.pi * TONE_HZ * t) * on * edge).astype("<i2")


def main() -> None:
    encoder = av.codec.CodecContext.create("libopus", "w")
    encoder.sample_rate = RATE
    encoder.layout = "mono"
    encoder.format = "s16"
    encoder.bit_rate = 24000
    encoder.time_base = Fraction(1, RATE)
    encoder.options = {"frame_duration": "20", "application": "audio"}
    pcm = samples()
    packets = []
    for i in range(0, len(pcm) - FRAME + 1, FRAME):
        frame = av.AudioFrame.from_ndarray(pcm[i : i + FRAME].reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate, frame.pts, frame.time_base = RATE, i, Fraction(1, RATE)
        packets += [bytes(p) for p in encoder.encode(frame)]
    packets += [bytes(p) for p in encoder.encode(None)]
    TARGET.write_bytes(b"".join(struct.pack("!H", len(p)) + p for p in packets))
    print(f"{TARGET.name}: {len(packets)} packets, {TARGET.stat().st_size} bytes")


if __name__ == "__main__":
    main()
