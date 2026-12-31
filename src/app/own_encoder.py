"""Which H.264 encoder really works on this PC, found by encoding, not by the graphics card's name (dvr_own.py).

The first encoder that passes is taken: it opens at the record's own picture size, encodes a second of moving pictures at
least TRIAL_SPEED times faster than they would come, keeps every picture's time and order, begins with a key frame, and
what it wrote decodes back to the same pictures. The graphics card's encoders first (they take next to no processor time),
then Windows' own. An encoder that ever killed the station during its trial is not tried again (``Marker``).
"""

from __future__ import annotations

import json
import sys
import threading
import time
from fractions import Fraction
from pathlib import Path

US = Fraction(1, 1_000_000)
TRIAL_FRAMES = 30
TRIAL_SPEED = 1.5
TRIAL_MAX_S = 4.0
PICTURE_OFF = 20.0  # mean difference of brightness (of 255) between what went in and what came out
KEY_EVERY_S = 2

OPTIONS = {
    "h264_nvenc": {"preset": "p4", "tune": "ll", "rc": "vbr"},
    "h264_amf": {"usage": "transcoding", "quality": "balanced", "rc": "vbr_peak"},
    "h264_qsv": {"preset": "faster", "async_depth": "4"},
    "h264_mf": {"scenario": "camera_record"},
    "libx264": {"preset": "superfast", "tune": "zerolatency"},
}
LAST = "mpeg4"  # FFmpeg's own encoder (LGPL): needs no driver and nothing of Windows, so it is there on every PC
# Its clock has at most 65535 steps a second: two pictures' times must be a step apart.
BASES = {LAST: Fraction(1, 60_000)}
STEP_US = {LAST: 17}


def candidates(platform=sys.platform) -> list[str]:
    # libx264 (GPL) only where the station is developed and tested, never on the pilot's Windows.
    return ["h264_nvenc", "h264_amf", "h264_qsv", "h264_mf"] if platform == "win32" else ["h264_nvenc", "libx264"]


def spares(bad=(), platform=sys.platform) -> list[str]:
    """The encoders of the spare recorder (recorder_helper), first to last, without those that failed already. Windows'
    own software one first: what broke was most likely the graphics card's driver."""
    cards = candidates(platform)
    return [name for name in cards[-1:] + cards[:-1] + [LAST] if name not in bad]


def pixel_format(name: str, source: str) -> str:
    return "nv12" if name == "h264_qsv" or source == "nv12" else "yuv420p"


def prepare(context, name, width, height, fps, bitrate, source="yuv420p"):
    """Set an encoder's context up for a record (not opened yet)."""
    context.width, context.height = width, height
    context.pix_fmt = pixel_format(name, source)
    context.time_base = BASES.get(name, US)
    context.framerate = Fraction(max(1, round(fps)))
    context.bit_rate = int(bitrate)
    context.gop_size = max(1, round(fps)) * KEY_EVERY_S
    context.max_b_frames = 0
    context.options = dict(
        OPTIONS.get(name, {}), maxrate=str(int(bitrate * 3 // 2)), bufsize=str(int(bitrate * 3 // 2))
    )
    return context


class Marker:
    """A note on the disk while an encoder is tried: still there at the next start = it took the station down."""

    def __init__(self, path=None):
        self._path = Path(path) if path else None
        self.killers = set()
        if self._path is None:
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self.killers = set(data.get("killers", []))
            if data.get("trying"):
                self.killers.add(data["trying"])
                self._write("")
        except (OSError, ValueError, AttributeError):
            pass

    def _write(self, trying):
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"trying": trying, "killers": sorted(self.killers)}), encoding="utf-8")
        except OSError:
            pass

    def trying(self, name):
        self._write(name)

    def done(self):
        self._write("")


def _pictures(av, width, height, source):
    """Four pictures that differ (blocks that move), as the camera's would come."""
    import numpy as np  # noqa: PLC0415

    blocks = np.random.default_rng(7).integers(40, 210, (height // 16 + 2, width // 16 + 2), dtype=np.uint8)
    luma = np.kron(blocks, np.ones((16, 16), np.uint8))
    out = []
    for step in range(4):
        y = np.ascontiguousarray(np.roll(luma, step * 16, axis=1)[:height, :width])
        picture = np.vstack([y, np.full((height // 2, width), 128, np.uint8)])
        out.append((av.VideoFrame.from_ndarray(picture, format=source), y[::8, ::8].astype(np.int16)))
    return out


def trial(name, width, height, fps, bitrate, source="yuv420p", av=None, clock=time.perf_counter) -> str:
    """'' when the encoder really works at this size and rate, else why not."""
    if av is None:
        import av  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415

    try:
        context = prepare(av.CodecContext.create(name, "w"), name, width, height, fps, bitrate, source)
        pictures = _pictures(av, width, height, "yuv420p")
        ready = [(p.reformat(format=context.pix_fmt), y) for p, y in pictures]
        context.open()
        step = int(1_000_000 / fps)
        packets, began = [], None
        for index in range(TRIAL_FRAMES + 1):
            frame = ready[index % 4][0]
            frame.pts, frame.time_base = index * step, US
            packets += context.encode(frame)
            if began is None:
                began = clock()  # the first picture starts the encoder: not counted as its speed
                opened = began
            elif clock() - opened > TRIAL_MAX_S:
                return "slow"
        packets += context.encode(None)
        took = clock() - began
        if [p.pts for p in packets] != [i * step for i in range(TRIAL_FRAMES + 1)]:
            return "times"
        if any(p.dts != p.pts for p in packets) or not packets[0].is_keyframe:
            return "order"
        if took * TRIAL_SPEED > TRIAL_FRAMES / fps:
            return "slow"
        decoder = av.CodecContext.create("h264", "r")
        decoder.extradata = context.extradata
        shown = []
        for packet in packets[:8]:
            shown += decoder.decode(packet)
        shown += decoder.decode(None)
        if len(shown) != 8:
            return "decode"
        for index, frame in enumerate(shown):
            y = np.asarray(frame.to_ndarray(format="gray"))[::8, ::8].astype(np.int16)
            if y.shape != ready[index % 4][1].shape or np.abs(y - ready[index % 4][1]).mean() > PICTURE_OFF:
                return "picture"
        return ""
    except Exception as error:  # noqa: BLE001 - it does not work here, whatever the reason
        return type(error).__name__


class Picker:
    """The encoders that passed, for every recorder of this run. Slow work: never call names()/warm() on the screen's
    thread."""

    def __init__(self, marker_path=None, names=None, tester=trial):
        self._marker_path, self._marker = marker_path, None
        self._names = list(names) if names is not None else candidates()
        self._tester = tester
        self._lock = threading.Lock()  # one trial at a time
        self._passed = {}  # name -> pixels a second it passed at
        self._failed = {}  # (name, width, height, rate) -> why
        self._bad = set()  # failed in a real record: not before the next start

    @staticmethod
    def _rate(fps):
        """Trials are made for the usual rates, so a rate that wanders a little needs no new trial."""
        return next((step for step in (30, 60, 90, 120) if fps <= step + 3), 240)

    def names(self, width, height, fps, bitrate, source="yuv420p"):
        """The encoders to use at this size, best first (each tried just before it is given out)."""
        rate = self._rate(fps)
        for name in self._names:
            if self.ready(name, width, height, rate):
                yield name
                continue
            with self._lock:
                if self._marker is None:
                    self._marker = Marker(self._marker_path)
                key = (name, width, height, rate)
                if name in self._bad or name in self._marker.killers or key in self._failed:
                    continue
                if not self.ready(name, width, height, rate):
                    self._marker.trying(name)
                    why = self._tester(name, width, height, rate, bitrate, source)
                    self._marker.done()
                    if why:
                        self._failed[key] = why
                        continue
                    self._passed[name] = max(self._passed.get(name, 0), width * height * rate)
            yield name

    def ready(self, name, width, height, rate):
        """It passed a trial at least this heavy, so it needs none now."""
        return name not in self._bad and width * height * rate <= self._passed.get(name, 0)

    def warm(self, width, height, fps, bitrate, source="yuv420p"):
        """Find the encoder before the record needs it. The name, or ''."""
        return next(self.names(width, height, fps, bitrate, source), "")

    def bad(self, name):
        """It failed in a real record."""
        self._bad.add(name)

    # --- the trial in the recorder's own process (dvr_first in the station, recorder_helper there) ---
    def known(self) -> dict:
        """What is known already, for the helper (plain data: it goes through a pipe)."""
        with self._lock:
            if self._marker is None:
                self._marker = Marker(self._marker_path)
            return {
                "passed": dict(self._passed),
                "failed": [[*key, why] for key, why in self._failed.items()],
                "bad": sorted(self._bad | self._marker.killers),
            }

    def learn(self, known: dict):
        """The other side of ``known``; also what one trial in the helper gave."""
        with self._lock:
            for name, load in known.get("passed", {}).items():
                self._passed[name] = max(self._passed.get(name, 0), load)
            for name, width, height, rate, why in known.get("failed", []):
                self._failed[(name, width, height, rate)] = why
            self._bad.update(known.get("bad", []))

    def killer(self, name):
        """It took the helper down in its trial: not tried again, also after a restart."""
        with self._lock:
            if self._marker is None:
                self._marker = Marker(self._marker_path)
            self._marker.killers.add(name)
            self._marker.done()

    def unfit(self) -> set:
        """What the spare recorder must not try: failed in a record, killed the station, or did not pass its trial (being
        slow is no reason: the spare one leaves pictures out). Never waits for a trial that runs now."""
        killers = self._marker.killers if self._marker is not None else ()
        return {*self._bad, *killers, *(key[0] for key, why in list(self._failed.items()) if why != "slow")}
