"""Every record from its first picture in a process of its own (recorder_helper), so no encoder ever runs in the station.

One helper stands ready while the camera's picture is there: it has its libraries loaded and has tried the encoders at the
picture's size (own_encoder.Picker, the graphics card first), so REC starts at once. A record takes it; the next one is made
after the record. What the trials gave is kept in the station (dvr_own.picker). An encoder that crashed the helper in its trial
is written down and not tried again; the station does not notice the crash.
"""

from __future__ import annotations

import json
import sys
import threading

import psutil

import dvr_own
import dvr_spare
import gui_offload
import recorder_helper

CRASHED = 0xC0000000  # Windows' exit codes from here on are crashes; a helper that was killed has another one


def crashed(code) -> bool:
    return code is not None and (code < 0 or code >= CRASHED) and code not in (-9, -15)


def ended_in_trial(name: str, code) -> None:
    """The helper is gone and ``name`` was being tried. A crash is remembered for good, a hang until the next start; a helper
    that somebody killed says nothing about the encoder."""
    if crashed(code):
        dvr_own.picker().killer(name)
    elif code == 1:  # its guard (recorder_helper.HANG_S)
        dvr_own.picker().bad(name)


def like_station(process) -> None:
    """In flight the station goes before the PC's other programs (pc_priority), and so must its record, else a busy PC
    leaves holes in it. The helper's encoding thread is lowered, so it still comes after the station's own threads."""
    if sys.platform != "win32":
        return
    try:
        mine = psutil.Process().nice()
        if mine in (psutil.ABOVE_NORMAL_PRIORITY_CLASS, psutil.HIGH_PRIORITY_CLASS):
            psutil.Process(process.pid).nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
    except (psutil.Error, OSError):
        pass  # it records at the ordinary class


class Standby:
    """The helper that waits for REC. All of its work is in a thread of its own; ``take`` belongs to a recorder's."""

    def __init__(self, argv=None):
        self._argv = argv
        self._lock = threading.Lock()  # held during a trial: a record that begins then waits for its end
        self._process = None
        self._asked = False
        self._submit = gui_offload.Worker("recorder-standby").submit

    # --- the screen's thread ---
    def prepare(self):
        """One stands ready again; called every second and costs nothing when it does."""
        if not self._asked:
            self._asked = True
            self._submit(self._prepare)

    def warm(self, width, height, fps, bitrate, source):
        """Find the encoder for this picture before the record needs it."""
        self._asked = True
        self._submit(lambda: self._warm([width, height, fps, bitrate, source]))

    # --- its thread ---
    def _alive(self):
        if self._process is None or self._process.poll() is not None:
            self._process = dvr_spare.open_helper(self._argv)
        return self._process

    def _prepare(self):
        with self._lock:
            self._alive()

    def _warm(self, picture):
        with self._lock:
            for _ in range(8):  # every encoder may take a helper down once
                process, trying, warm = self._alive(), "", None
                order = json.dumps({"picture": picture, "known": dvr_own.picker().known()}).encode()
                try:
                    dvr_spare.write_all(process, recorder_helper.HEAD.pack(b"T", 0, len(order)) + order)
                    for line in dvr_spare.io_lines(process.stdout):
                        said = json.loads(line)
                        dvr_own.picker().learn(said.get("known", {}))
                        trying = said.get("trying", trying)
                        warm = said.get("warm", warm)
                        if warm is not None:
                            return
                except (OSError, ValueError):
                    pass
                close(process)
                code = process.wait()
                self._process = None
                if not trying:
                    return  # it does not run here at all: the record will say so
                ended_in_trial(trying, code)

    # --- a recorder's thread ---
    def take(self):
        with self._lock:
            process, self._process = self._alive(), None
            self._asked = False
            return process

    def let_go(self):
        """The station closes: the helper's input ends and it goes."""
        if self._lock.acquire(timeout=0.2):  # else it is at a trial: it goes with the station's end of the pipe
            try:
                process, self._process = self._process, None
                self._asked = False
                if process is not None:
                    close(process)
            finally:
                self._lock.release()


def close(process):
    for pipe in (process.stdin, process.stdout):
        try:
            pipe.close()
        except OSError:
            pass


_standby = None


def standby() -> Standby:
    global _standby
    if _standby is None:
        _standby = Standby()
    return _standby


class FirstRecorderPipeline(dvr_spare.SpareRecorderPipeline):
    """The recorder of an ordinary record: the helper that stands ready, the graphics card's encoder first."""

    def _get_process(self):
        process = dvr_spare.open_helper(self._argv) if self._argv else standby().take()
        like_station(process)
        return process

    def _more(self):
        return {"known": dvr_own.picker().known()}

    def _hear(self, said):
        dvr_own.picker().learn(said.get("known", {}))
        super()._hear(said)

    def _close(self, problem):
        if problem and self._trying:
            ended_in_trial(self._trying, self.exit_code)
        super()._close(problem)
