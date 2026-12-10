"""Build tools/virtual_camera/tone.opus: the virtual camera's «microphone» (owner, 2026-12-09: the camera's sound).

Six seconds of a test sound as our firmware sends it: Opus, 48 kHz mono, 20 ms a packet, ≈24 kbit/s with in-band FEC,
complexity 3 and DTX (Waybeam with our libopus settings, Uhiles 0.2.15). First 2 s of a 440 Hz tone that beeps twice a
second (0.25 s on, 0.25 s off), so a listener hears at once that the sound is alive and in time; then 4 s of a board's
empty input (noise at about −60 dBFS): with DTX (owner 2026-12-10: «вимикається сам і вмикається сам, якщо є звук»)
the encoder gives only a packet of 2 bytes or less for most of those frames, which the camera does not send. The camera
stand-in (rtsp.AudioStreamer) loops the packets as RTP type 98 in the video's own stream, skipping those, so the loop
is: sound → (almost) nothing on the link → sound again at once. It needs no Opus encoder of its own (the owner's WSL
has only plain Python).

File: for each packet, its length (2 bytes, big-endian) and the packet (DTX ones too: they keep the timing). Needs
PyAV with libopus:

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
RATE, FRAME = 48000, 960
BEEPS_S, QUIET_S = 2.0, 4.0
TONE_HZ, BEEP_S, LEVEL = 440.0, 0.25, 0.3
NOISE_DB = -60.0  # the board's empty input (a microphone input with nothing on it is noise, not zeros)
# Our firmware's libopus settings (fpv-uhyliant-firmware uhyliant/waybeam/apply.py).
OPTIONS = {
    "frame_duration": "20",
    "application": "audio",
    "fec": "1",
    "packet_loss": "10",
    "compression_level": "3",
    "dtx": "1",
}


def samples() -> np.ndarray:
    t = np.arange(int(RATE * BEEPS_S)) / RATE
    on = (np.floor(t / BEEP_S) % 2) == 0
    # soft edges (5 ms) so the beeps do not click
    edge = np.minimum(1.0, np.minimum(t % BEEP_S, BEEP_S - t % BEEP_S) / 0.005)
    beeps = LEVEL * np.sin(2 * math.pi * TONE_HZ * t) * on * edge
    noise = np.random.default_rng(3).standard_normal(int(RATE * QUIET_S)) * 10 ** (NOISE_DB / 20) / 3
    return (np.concatenate([beeps, noise]) * 32767).astype("<i2")


def main() -> None:
    encoder = av.codec.CodecContext.create("libopus", "w")
    encoder.sample_rate = RATE
    encoder.layout = "mono"
    encoder.format = "s16"
    encoder.bit_rate = 24000
    encoder.time_base = Fraction(1, RATE)
    encoder.options = dict(OPTIONS)
    pcm = samples()
    packets = []
    for i in range(0, len(pcm) - FRAME + 1, FRAME):
        frame = av.AudioFrame.from_ndarray(pcm[i : i + FRAME].reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate, frame.pts, frame.time_base = RATE, i, Fraction(1, RATE)
        packets += [bytes(p) for p in encoder.encode(frame)]
    packets += [bytes(p) for p in encoder.encode(None)]
    TARGET.write_bytes(b"".join(struct.pack("!H", len(p)) + p for p in packets))
    sent = sum(1 for p in packets if len(p) > 2)
    print(f"{TARGET.name}: {len(packets)} packets ({sent} sent, the rest DTX), {TARGET.stat().st_size} bytes")


if __name__ == "__main__":
    main()
