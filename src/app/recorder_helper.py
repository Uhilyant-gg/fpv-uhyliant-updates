"""The recorder's own process (started by dvr_spare and dvr_first as ``FPV-Uhyliant.exe --recorder-helper``).

It encodes the pictures the station sends and writes the file. An encoder that crashes or hangs here takes down only
this process: the station, its video and the controls do not notice. No Qt, no window, no settings, no network.

The station's end of the pipe is its life: when the station exits, crashes or is killed, the pipe ends, the file gets its
proper end and the process goes. An encoder that hangs cannot keep it alive either: a guard outside Python (faulthandler)
ends the process when one step takes longer than HANG_S.

In: HEAD + body for each message: T (json: find the encoder for this picture size, before a record), C (json: the file, the
options, the encoders not to try; with ``known`` = the first recorder: the graphics card first, each tried), P (a picture: PICTURE, then
its planes), S (48 kHz mono 16-bit sound), E (the end). Out: a line of json for each thing the station must know.
"""

from __future__ import annotations

import faulthandler
import io
import json
import os
import struct
import sys

HEAD = struct.Struct("<cqI")  # kind, the time on the record's clock (µs), the body's length
PICTURE = struct.Struct("<II16s")  # width, height, FFmpeg's name of the pixel format
HANG_S = 20.0
START_S = 60.0  # loading the libraries on a cold disk
CLOSE_S = 3.0  # the disk's last writes


def open_pipe(number: int):
    """Standard input (0) or output (1) as raw bytes. By Windows' own handle: a program without a console has none of
    Python's."""
    writing = number == 1
    if sys.platform == "win32":
        import ctypes
        import msvcrt

        kernel = ctypes.WinDLL("kernel32")
        kernel.GetStdHandle.restype, kernel.GetStdHandle.argtypes = ctypes.c_void_p, [ctypes.c_uint32]
        handle = kernel.GetStdHandle((-11 if writing else -10) & 0xFFFFFFFF)
        number = msvcrt.open_osfhandle(handle, os.O_BINARY | (os.O_WRONLY if writing else os.O_RDONLY))
    return io.FileIO(number, "wb" if writing else "rb")


def crash_quietly():
    """No «the program has stopped working» window over the flight screen."""
    if sys.platform == "win32":
        import ctypes

        ctypes.WinDLL("kernel32").SetErrorMode(0x0001 | 0x0002 | 0x8000)


def lower_this_thread(platform=None, kernel=None):
    """The encoding thread stays behind the station's threads also when the process has the station's class
    (dvr_first): a class «above normal» with a thread «below normal» = after the flight, before other programs. In the
    ordinary class it stays as it is: lowered there, it came after every program, and on a full PC it never ran."""
    if (platform or sys.platform) != "win32":
        return
    if kernel is None:
        import ctypes

        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentThread.restype = kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        kernel.GetPriorityClass.argtypes = [ctypes.c_void_p]
    if kernel.GetPriorityClass(kernel.GetCurrentProcess()) in (0x8000, 0x80):  # above normal, high
        kernel.SetThreadPriority(kernel.GetCurrentThread(), -1)


class Helper:
    def __init__(self, source, out, guard):
        self._source, self._out, self._guard = source, out, guard
        self._picker = self  # record_writer asks it for the encoders
        self._options, self._disk, self._names = {}, None, []
        self._tried = None  # own_encoder.Picker: this process finds its encoder by trial (the first recorder)
        self.encoder = ""
        self.packets = 0

    # --- what record_writer.Writer asks of its owner ---
    def names(self, *what):
        given = set()
        for source in (self._tried.names(*what) if self._tried else (), self._names):
            for name in source:
                if name not in given:
                    given.add(name)
                    self.say(
                        encoder=name
                    )  # said before it is opened: the station knows which one took the process down
                    yield name

    def bad(self, name):
        if self._tried:
            self._tried.bad(name)
            self.say(known={"bad": [name]})

    def _learn(self, known):
        import own_encoder

        if self._tried is None:
            self._tried = own_encoder.Picker(None, tester=self._trial)
        self._tried.learn(known)

    def _trial(self, name, width, height, rate, *rest):
        import own_encoder

        self._guard(HANG_S)
        self.say(trying=name)
        why = own_encoder.trial(name, width, height, rate, *rest)
        self.say(
            trying="",
            known={"failed": [[name, width, height, rate, why]]} if why else {"passed": {name: width * height * rate}},
        )
        return why

    def came_out(self, _at) -> bool:
        self.packets += 1
        return True

    # --- the pipe ---
    def say(self, **what):
        try:
            self._out.write(json.dumps(what).encode() + b"\n")
        except OSError:
            pass  # the station is gone: the end of the input says so too

    def _fill(self, view) -> bool:
        view, at = memoryview(view), 0
        while at < len(view):
            count = self._source.readinto(view[at:])
            if not count:
                return False
            at += count
        return True

    def _message(self):
        """(kind, time, body or None); None at the end of the pipe. A picture's planes are not read yet."""
        head = bytearray(HEAD.size)
        if not self._fill(head):
            return None
        kind, at, length = HEAD.unpack(head)
        body = bytearray(length)
        return (kind, at, body) if self._fill(body) else None

    def run(self):
        import av
        import numpy as np

        import crash_mp4
        import own_encoder
        import record_writer

        while True:
            faulthandler.cancel_dump_traceback_later()  # it may stand ready for hours
            first = self._message()
            if first is None or first[0] not in (b"T", b"C"):
                return
            self._guard(HANG_S)
            order = json.loads(bytes(first[2]))
            if "known" in order:
                self._learn(order["known"])
            if first[0] == b"C":
                break
            self.say(warm=self._tried.warm(*order["picture"]))
        lower_this_thread()  # the station gave the class before this order
        self._options = order["options"]
        self._names = own_encoder.spares(order["bad"])
        self._disk = crash_mp4.DiskFile(order["path"])
        self.say(ready=True)
        writer, problem, seen = None, "", 0
        while True:
            faulthandler.cancel_dump_traceback_later()  # waiting for the station may take as long as it takes
            message = self._message()
            if message is None or message[0] == b"E":
                break
            kind, at, body = message
            if kind == b"P":
                width, height, name = PICTURE.unpack(body)
                picture = av.VideoFrame(width, height, name.rstrip(b"\0").decode())
                if not all(self._fill(np.frombuffer(plane, np.uint8)) for plane in picture.planes):
                    break
            self._guard(HANG_S)
            try:
                if kind == b"P":
                    if writer is None:
                        writer = record_writer.Writer(self, av, np, picture, at)
                    writer.picture(picture, at)
                    seen += 1
                    self.say(seen=seen, written=self.packets)  # the encoder may keep the newest pictures for a while
                elif writer is not None:
                    writer.sound(bytes(body), at)
            except Exception as error:  # noqa: BLE001 - the station goes on another way
                problem = self._disk.problem or "failed"
                self.say(problem=problem, error=f"{type(error).__name__}: {error}"[:200])
                break
            if self._disk.problem:
                problem = self._disk.problem
                self.say(problem=problem)
                break
        self._guard(HANG_S)
        whole = False
        try:
            if writer is not None and self.packets and writer.close(flush=not problem):
                whole = self._disk.finish(CLOSE_S) and not self._disk.problem
        except Exception:  # noqa: BLE001 - it plays as after a crash
            pass
        self._disk.finish(CLOSE_S)
        self.say(end=True, whole=whole, written=self.packets)


def main():
    crash_quietly()
    quiet = open(os.devnull, "w")  # noqa: SIM115 - for the process's whole life

    def guard(seconds):
        faulthandler.dump_traceback_later(seconds, exit=True, file=quiet)

    guard(START_S)
    code = 1
    try:
        Helper(open_pipe(0), open_pipe(1), guard).run()
        code = 0
    except BaseException:  # noqa: BLE001 - never PyInstaller's error window
        pass
    os._exit(code)  # nothing is taken down piece by piece: the file is closed already


if __name__ == "__main__":
    main()
