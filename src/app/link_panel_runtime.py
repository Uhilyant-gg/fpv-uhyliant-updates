"""«linkPanel» in QML: the station's measurements into link_panel.LinkPanel a few times a second while the flight
screen is open, its answer to the flight bar, and the short tones. It reads only: nothing goes to the drone or camera.
"""

from __future__ import annotations

import math
import struct
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from json_store import read_json_dict, write_json_atomic
from link_panel import TICK_S, LinkPanel

RATE = 48000
QUEUE_S = 1.0  # the whole tone is handed over at once
# (Hz, seconds); 0 Hz = silence. One short tone on yellow, a double tone on red.
TONES = {"yellow": [(880, 0.18)], "red": [(1175, 0.14), (0, 0.08), (1175, 0.14)]}
LOUDNESS = 0.45
FADE_S = 0.008  # no click at the edges


def tone(name: str) -> bytes:
    """The tone as 48 kHz mono 16-bit, what the PC's sound output takes."""
    out = []
    for hz, seconds in TONES[name]:
        count = int(RATE * seconds)
        fade = int(RATE * FADE_S)
        for i in range(count):
            edge = min(1.0, i / fade, (count - 1 - i) / fade)
            out.append(int(32767 * LOUDNESS * edge * math.sin(2 * math.pi * hz * i / RATE)))
    return struct.pack(f"<{len(out)}h", *out)


def speakers(on_failed=lambda: None):
    """The PC's default output in its own thread, as the camera's sound goes (camera_audio)."""
    import camera_audio

    return camera_audio.ThreadedSink(lambda: camera_audio.qt_sink(QUEUE_S), 1.0, on_failed)


class LinkPanelRuntime(QObject):
    changed = Signal()
    soundChanged = Signal()

    def __init__(
        self,
        monitor,
        doctor,
        commands,
        key=lambda: (),
        store_path=None,
        sink=speakers,
        clock=time.monotonic,
        timer=True,
    ):
        """``commands``: () -> camera_agent.command_watch(); ``key``: () -> what a new «own normal» starts with (the
        connection, the preset); ``sink``: (on_failed) -> the PC's sound output."""
        super().__init__()
        self._monitor, self._doctor, self._commands, self._key = monitor, doctor, commands, key
        self._store, self._sink_factory, self._clock = store_path, sink, clock
        self._panel = LinkPanel()
        self._state: dict = {}
        self._sound = bool(read_json_dict(store_path).get("sound", True)) if store_path else True
        self._sink = None
        self._tones: dict[str, bytes] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(int(TICK_S * 1000))
        self._timer.timeout.connect(self.tick)
        if timer:
            self._timer.start()

    @Property("QVariantMap", notify=changed)
    def state(self):
        """{controls, video: {level, ms, word, trend, share}, line, message, other, videoRed, controlsRed, videoCause,
        controlsCause, places: {link, hardware}}; {} off the flight screen."""
        return dict(self._state)

    @Property(bool, notify=soundChanged)
    def sound(self):
        return self._sound

    @Slot(bool)
    def setSound(self, on):
        if bool(on) == self._sound:
            return
        self._sound = bool(on)
        if self._store:
            try:
                write_json_atomic(self._store, {"sound": self._sound})
            except OSError:
                pass
        self.soundChanged.emit()

    def sample(self) -> dict:
        monitor = self._monitor
        details = self._doctor.details or {}
        split = self._doctor.delaySplit or {}
        age, seen = monitor.frame_age()
        return {
            "frameAge": age,
            "seenFrame": seen,
            "videoMine": monitor.video_expected(),  # False: another station flies the camera and gets its video
            "videoMs": split.get("channel"),  # the network's, one way (owner 2026-12-24)
            "fps": monitor.fps,
            "lossPct": details.get("lossPct", 0),
            "frozenMs": details.get("frozenMs", 0),
            "videoWhy": str(getattr(self._doctor, "code", "") or ""),  # the cause of a standing picture, once known
            "restarting": bool(monitor.cameraRestarting or monitor.rebooting),
            "key": (*self._key(), monitor.frameSize),
            **self._commands(),
        }

    @Slot()
    def tick(self):
        if not self._monitor.watching:
            if self._state:
                self._panel.reset()
                self._state = {}
                self.changed.emit()
            return
        state = self._panel.update(self._clock(), self.sample())
        sound = state.pop("sound")
        if state != self._state:
            self._state = state
            self.changed.emit()
        if sound and self._sound:
            self._play(sound)

    def _play(self, name):
        try:
            if self._sink is None:
                self._sink = self._sink_factory(self._no_output)
            if name not in self._tones:
                self._tones[name] = tone(name)
            self._sink.write(self._tones[name])
        except Exception:  # noqa: BLE001 - no sound is never worth the flight screen
            self._sink = None

    def _no_output(self):
        sink, self._sink = self._sink, None
        if sink is not None and hasattr(sink, "stop"):
            sink.stop()

    @Slot()
    def stop(self):
        """The station closes: the sound output and its thread end."""
        self._timer.stop()
        sink, self._sink = self._sink, None
        if sink is not None and hasattr(sink, "stop"):
            try:
                sink.stop(wait=True)
            except TypeError:
                sink.stop()
