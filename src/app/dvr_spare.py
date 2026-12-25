"""The spare recorder: the record goes on in a process of its own (recorder_helper) when the station's recorder failed.

Why a process: an encoder is foreign native code. One that crashes takes its whole process with it, and the station's
process also sends the controls. Here a crash costs the last half a second of the file: the station sees the pipe break and
goes on (dvr_runtime._fall_back) with another encoder in a new process, or says that the record stopped.

The screen's thread only puts the picture's reference in a line; one thread starts the process and sends, one hears it. A
helper that does not keep up gets fewer pictures (``send`` says False), never a queue without an end.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

import psutil
from PySide6.QtCore import QTimer, Signal

import dvr_own
import recorder_helper
from record_threads import ThreadedRecorder

WAIT_FRAMES = (
    180  # 3 s at 60 fps: the pictures the failed recorder gave back and those that come while the helper starts
)
WAIT_BYTES = 512 * 1024 * 1024  # and never more than a quarter of the memory that is free (``room``)
LEAST_BYTES = 64 * 1024 * 1024
CATCH_UP_S = 10.0  # by then the helper has worked off the pictures of its start; one still behind stays behind:
STEADY_FRAMES = 60  # from here on it gets a second's worth, and a weak PC its memory back
STEADY_BYTES = 192 * 1024 * 1024
START_S = 15.0  # a helper that is not ready by then (a cold disk, an antivirus) never will be
STUCK_S = 5.0  # not one picture came out for this long
STOP_S = 3.0  # finishing the file; then the helper is killed and the file is mended as after a crash
FLAGS = 0
if sys.platform == "win32":
    # Named: whatever class the station has in flight, the helper gets the ordinary one, below the station's.
    FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.NORMAL_PRIORITY_CLASS


def room() -> int:
    """Bytes of pictures that may wait now: a PC with little memory must not start to swap in flight."""
    try:
        free = psutil.virtual_memory().available
    except Exception:  # noqa: BLE001 - not known
        return STEADY_BYTES
    return max(LEAST_BYTES, min(WAIT_BYTES, free // 4))


def command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--recorder-helper"]
    return [sys.executable, str(Path(__file__).resolve().parent / "main.py"), "--recorder-helper"]


def open_helper(argv=None):
    return subprocess.Popen(  # noqa: S603 - the station's own program
        argv or command(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
        creationflags=FLAGS,
    )


class SpareRecorderPipeline(ThreadedRecorder):
    """The same shape as dvr_own.OwnRecorderPipeline. ``on_finished(failed)`` comes on the screen's thread, once."""

    absolute_sound = True
    _over = Signal()

    def __init__(self, path, on_finished, bad=(), argv=None):
        super().__init__()
        self.path = path
        self._on_finished = on_finished
        self._bad = sorted(bad)
        self._argv = argv
        self._options = {}
        self._cond = threading.Condition()
        self._line = deque()  # (frame, start_us, bytes) and (None, start_us, pcm)
        self._inside = deque()  # sent, not in the file yet: (frame, start_us)
        self._room = room()
        self._since = time.monotonic()
        self._sent = self._seen = 0  # pictures given to the helper, and those it is done with
        self._pictures = 0
        self._bytes = 0
        self._stopping = self._given_back = self._killed = self._ended = False
        self._problem = ""
        self._trying = ""  # the encoder the helper tries now (dvr_first)
        self._ready = False
        self._moved = time.monotonic()  # when the helper last showed that it works
        self._process = None
        self.encoder = ""  # the one it uses or was just opening
        self.packets = 0
        self.dropped = 0
        self.whole = False
        self.done = False
        self.exit_code = None
        self.error = ""
        self._over.connect(self._finish)
        self._limit = QTimer(self)
        self._limit.setSingleShot(True)
        self._limit.setInterval(int(STOP_S * 1000))
        self._limit.timeout.connect(self._give_up)

    # --- the screen's thread ---
    def configure(self, options):
        self._options = dict(options)

    def start(self):
        self._moved = time.monotonic()
        self._in_thread(self._work, "recorder-send")

    def resume(self, frames, sounds):
        """What the recorder before did not write goes first, in the order it came."""
        items = [(frame, at, dvr_own.frame_bytes(frame)) for frame, at in frames]
        items = sorted(items + [(None, at, pcm) for pcm, at in sounds], key=lambda item: item[1])
        with self._cond:
            self._line.extendleft(reversed(items))
            self._pictures += len(frames)
            self._bytes += sum(size for frame, _, size in items if frame is not None)
            self._cond.notify()

    def send(self, frame) -> bool:
        """Never waits. False = the picture was left out: the helper is behind or gone (``trouble`` says which)."""
        size = dvr_own.frame_bytes(frame)
        count, most = WAIT_FRAMES, self._room
        if time.monotonic() - self._since > CATCH_UP_S:
            count, most = min(count, STEADY_FRAMES), min(most, STEADY_BYTES)
        with self._cond:
            if self._stopping or self._given_back or self._problem:
                return False
            if self._pictures >= count or (self._pictures and self._bytes + size > most):
                self.dropped += 1
                return False
            self._line.append((frame, frame.startTime(), size))
            self._pictures += 1
            self._bytes += size
            self._cond.notify()
        return True

    def send_audio(self, pcm: bytes, start_us: int) -> bool:
        with self._cond:
            if self._stopping or self._given_back or self._options.get("sound") == "0":
                return False
            self._line.append((None, start_us, pcm))
            self._cond.notify()
        return True

    @property
    def trouble(self) -> str:
        """'' while all is well; 'failed', 'stuck', 'disk', 'disk-full'."""
        if not self._problem and not self._stopping:
            silent = time.monotonic() - self._moved
            if silent > (STUCK_S if self._ready and not self._trying else START_S) and (
                self._sent > self._seen or not self._ready
            ):
                self._problem = "stuck"
        return self._problem

    def take_back(self):
        """([(frame, start_us)], [(pcm, start_us)]): what did not get into the file, in order. It takes no more."""
        with self._cond:
            self._given_back = True
            frames = list(self._inside) + [(f, at) for f, at, _ in self._line if f is not None]
            sounds = [(pcm, at) for f, at, pcm in self._line if f is None]
            self._inside.clear()
            self._line.clear()
            self._pictures = self._bytes = 0
            self._cond.notify()
        if self._problem == "stuck":
            self.kill()
        return frames, sounds

    def stop(self):
        with self._cond:
            self._stopping = True
            self._cond.notify()
        if self.done:
            return
        if self._ended:
            self._finish()
        else:
            self._limit.start()

    def kill(self):
        """The helper goes at once; its file stays as after a crash (it plays, and is mended after the record)."""
        with self._cond:
            self._killed = True
            process = self._process
        if process is not None:
            try:
                process.kill()
            except OSError:
                pass  # it is gone already

    def _give_up(self):
        if not self._killed:
            self.kill()
            self._limit.start(1000)
        else:
            self._finish()

    def _finish(self):
        if self.done or not self._stopping:
            return
        self.done = True
        self._limit.stop()
        told, self._on_finished = self._on_finished, None  # it leads back to this object: no ring is left
        self._let_go()
        told(bool(self._problem or (self.packets and not self.whole)))

    # --- the sending thread ---
    def _get_process(self):
        return open_helper(self._argv)

    def _more(self) -> dict:
        """More for the helper's order (dvr_first)."""
        return {}

    def _work(self):
        process = None
        try:
            import av  # noqa: PLC0415
            import numpy as np  # noqa: PLC0415

            process = self._get_process()
            with self._cond:
                self._process = process
                killed = self._killed
            if killed:
                process.kill()
            self._in_thread(lambda: self._listen(process), "recorder-hear")
            order = {"path": str(self.path), "options": self._options, "bad": self._bad, **self._more()}
            self._message(b"C", 0, json.dumps(order).encode())
            while True:
                with self._cond:
                    while not self._line and not self._stopping and not self._given_back:
                        self._cond.wait()
                    if self._given_back or not self._line:
                        break
                    frame, at, rest = self._line.popleft()
                    if frame is not None:
                        self._pictures -= 1
                        self._bytes -= rest
                        if self._sent == self._seen:
                            self._moved = max(self._moved, time.monotonic())  # it had nothing to do until now
                        self._sent += 1
                        self._inside.append((frame, at))
                if frame is None:
                    self._message(b"S", at, rest)
                    continue
                try:
                    picture = dvr_own.to_av(av, np, frame)
                except Exception:  # noqa: BLE001 - one picture nobody can read is left out
                    with self._cond:
                        self._sent -= 1
                        if self._inside:
                            self._inside.pop()
                    continue
                name = picture.format.name.encode()
                self._message(b"P", at, recorder_helper.PICTURE.pack(picture.width, picture.height, name))
                for plane in picture.planes:
                    self._write(np.frombuffer(plane, np.uint8))
                del frame, picture
        except Exception as error:  # noqa: BLE001 - it did not start, or its pipe broke
            self.error = self.error or type(error).__name__
            if process is None:
                self._close("failed")
            return  # else the hearing thread says how it ended
        finally:
            if process is not None:
                try:
                    process.stdin.close()  # the end: the helper finishes its file and goes
                except OSError:
                    pass

    def _message(self, kind, at, body):
        self._write(recorder_helper.HEAD.pack(kind, at, len(body)) + bytes(body))

    def _write(self, data):
        write_all(self._process, data)

    # --- the hearing thread ---
    def _listen(self, process):
        try:
            for line in io_lines(process.stdout):
                self._hear(json.loads(line))
        except (OSError, ValueError):
            pass
        self.exit_code = process.wait()
        self._close("" if self._stopping or self._given_back else "failed")

    def _hear(self, said):
        with self._cond:
            self._moved = time.monotonic()
            if said.get("ready"):
                self._ready = True
            self._trying = said.get("trying", self._trying)
            if "encoder" in said:
                self.encoder = said["encoder"]
            if "written" in said:
                for _ in range(min(said["written"] - self.packets, len(self._inside))):
                    self._inside.popleft()
                self.packets = said["written"]
            self._seen = said.get("seen", self._seen)
            if "problem" in said:
                self._problem = self._problem or said["problem"]
                self.error = said.get("error", "")
            if said.get("end"):
                self.whole = bool(said.get("whole"))

    def _close(self, problem):
        self._problem = self._problem or problem
        self._ended = True
        try:
            self._over.emit()
        except RuntimeError:
            pass  # the station is closing: the object is gone


def write_all(process, data):
    view = memoryview(data)
    while view:
        view = view[process.stdin.write(view) :]


def io_lines(pipe):
    """Lines of an unbuffered pipe."""
    rest = b""
    while True:
        data = pipe.read(4096)
        if not data:
            return
        *lines, rest = (rest + data).split(b"\n")
        yield from lines
