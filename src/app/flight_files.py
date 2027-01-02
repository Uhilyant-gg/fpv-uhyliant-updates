"""The files of one flight's journal (seconds.jsonl, events.jsonl and what is written at its end), kept by threads.

Audit of the recording 2026-12-31, findings 2-4 and 14: the screen's thread wrote these files itself. A disk that stood
still held the picture; one failed write ended the journal for the whole flight, and the error went out of whoever told
the event, so «Керування з пульта втрачено» never reached the screen.

Now the screen's thread only hands the lines over: that never waits and never raises. The flight's own folder and the
spare one have a thread each, so a disk that does not even answer holds neither the screen nor the spare folder. After
SPARE_AFTER failed tries in a row, or STALL_S without an answer, the whole flight goes on in the spare folder from its
first second. At the end its own folder is written anew from memory: a disk that came back holds all of it.

Windows keeps what was written in memory for a while and a power cut takes it, so the same threads force the lines to the
disk every SYNC_S seconds and the whole flight after its end (fault O23). That may be slow on a busy disk, and a disk that
is only slow keeps its flight: it has SYNC_STALL_S.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

import job_faults
import thread_start
from json_store import write_bytes_atomic, write_json_atomic

HEADER = "flight.json"
NAMES = ("seconds.jsonl", "events.jsonl")
RETRY_S = 1.0
SPARE_AFTER = 3  # tries in a row: a disk that only woke up slowly keeps its flight
STALL_S = 3.0  # one write that takes this long: the disk does not answer
END_STALL_S = 1.0  # the same at the end of a flight, where the screen waits for it
SYNC_S = 5.0  # a power cut takes no more of the flight than this
SYNC_STALL_S = 10.0  # forcing the lines to the disk takes this long: it does not answer
CLOSE_S = 4.0  # the most the end of a flight waits for the disks


class _Place:
    """One folder with the flight's files and the thread that writes them. Anything that goes wrong is a failed try."""

    def __init__(self, folder, header: dict, lines: dict, retry_s: float, failed=lambda: None, others=()):
        self.folder = Path(folder)
        self._places = [self.folder, *others] if others else []  # the first that takes the flight is ``folder``
        self.new = False  # the folder must not be there yet: another station may begin in the same second
        self._header, self._lines, self._retry_s, self._failed = header, lines, retry_s, failed
        self._ready = False
        self._files: dict = {}
        self._written = dict.fromkeys(NAMES, 0)  # lines in the file
        self._size = dict.fromkeys(NAMES)  # bytes of the file up to its last good line; None = not opened yet
        self._since: float | None = None  # when the write that runs now began
        self._syncing = False  # ... and it forces the lines to the disk
        self._synced, self._synced_at = dict(self._written), time.monotonic()  # lines surely on the disk
        self._final = None  # files(folder) -> {name: text} of the end of the flight
        self._anew = False
        self.made: tuple = ()  # the names of the end that were written
        self.failures, self.error = 0, ""
        self.paused = False  # the flight goes on elsewhere: nothing here until its end
        self.dropped = False  # nobody wants these files any more
        self.saved = False  # the whole flight is here
        self.started = False
        self._thread = None
        self._turn = threading.Lock()  # without a thread of its own two others may write here
        self._wake, self._hurry, self.ended = threading.Event(), threading.Event(), threading.Event()
        self.gone = threading.Event()  # nothing of this folder is open any more

    # --- for the screen's thread ---
    def start(self):
        self.started = True
        self._thread = threading.Thread(target=self._run, name="flight-files", daemon=True)
        try:
            self._thread.start()
        except thread_start.NO_THREAD as error:  # no memory for a thread: written by whoever adds a line, as before
            job_faults.note("flight-files", error)
            self._thread = None

    def look(self):
        """There are new lines."""
        if self._thread is None:
            self.attempt()
        else:
            self._wake.set()

    def finish(self, files, anew: bool):
        """The end of the flight. ``anew``: this folder missed a part, everything is written again from memory."""
        self._anew, self._final = anew, files
        if self._thread is None:
            self.attempt()
            self.ended.set()
            self.gone.set()
        else:
            self._hurry.set()
            self._wake.set()

    def drop(self):
        self.dropped = True
        if self._thread is None:
            self.ended.set()
            self.gone.set()
        self._hurry.set()
        self._wake.set()

    def silent(self, seconds: float) -> bool:
        since = self._since
        if self._syncing and self._final is None:
            seconds = max(seconds, SYNC_STALL_S)
        return since is not None and time.monotonic() - since > seconds

    # --- the thread ---
    def _run(self):
        while True:
            self._wake.wait(self._retry_s if self.error and not self.paused else None)
            self._wake.clear()
            final = self._final is not None
            if not self.dropped and (final or not self.paused):
                self.attempt()
                if not final and not self.error and time.monotonic() - self._synced_at >= SYNC_S:
                    self._sync()
            if self.dropped or final:
                self._close()
                self.ended.set()
                self._sync_all()  # nobody waits for it
                self.gone.set()
                return
            if self.error:
                self._hurry.wait(self._retry_s)  # new lines do not hurry a disk that refuses

    def attempt(self):
        # Whoever does not get its turn leaves its lines to the next one; only the end of the flight waits a little.
        if not self._turn.acquire(timeout=0.0 if self._final is None else END_STALL_S):
            return
        self._since = time.monotonic()
        try:
            if self._final is None:
                self._write()
            else:
                self._finish()
                self.saved = True
            self.failures, self.error = 0, ""
        except Exception as error:  # noqa: BLE001 - no memory is a failed try too, never the end of the journal
            self._close()
            self.error = f"{type(error).__name__}: {error}"
            self.failures += 1
        finally:
            self._since = None
            self._turn.release()
        if self.error and self._final is None:
            self._failed()

    def _sync(self):
        """The lines go from Windows' memory to the disk. A disk that cannot do it (some network ones) loses nothing
        else by it: whether it takes the lines at all, the writes say."""
        self._since, self._syncing = time.monotonic(), True
        try:
            for name, file in self._files.items():
                count = self._written[name]
                if count != self._synced[name]:
                    os.fsync(file.fileno())
                    self._synced[name] = count
        except OSError:
            pass
        finally:
            self._since, self._syncing = None, False
            self._synced_at = time.monotonic()

    def _sync_all(self):
        for name in (HEADER, *NAMES, *self.made) if self.saved else ():
            if self.dropped:
                return
            try:
                with open(self.folder / name, "r+b") as file:
                    os.fsync(file.fileno())
            except OSError:
                pass  # deleted already, or read by another program

    def _write(self):
        if not self._ready:
            self._begin()
            self._ready = True
        for name in NAMES:
            self._append(name, self._lines[name])

    def _begin(self):
        for place in self._places or [self.folder]:
            self.folder = place
            try:
                self._make()
                write_json_atomic(self.folder / HEADER, self._header, ensure_ascii=False, indent=1)
                return
            except OSError:
                if not self._places or place is self._places[-1]:
                    raise

    def _make(self):
        """One try, so a disk that is gone is waited for once (the flight begins on the screen's thread)."""
        name = self.folder.name
        for n in range(2, 100):
            try:
                self.folder.mkdir(parents=True, exist_ok=not self.new)
                return
            except FileExistsError:
                if not self.new:
                    raise
                self.folder = self.folder.with_name(f"{name} ({n})")

    def _append(self, name, lines):
        file = self._files.get(name)
        if file is None:
            file = self._files[name] = open(self.folder / name, "ab", buffering=0)
            size, good = file.seek(0, os.SEEK_END), self._size[name]
            if good is None:
                self._size[name] = size
            elif size < good:  # the disk was away and lost what it had taken: from the first line again
                file.truncate(0)
                self._written[name] = self._size[name] = 0
            else:
                file.truncate(good)  # half a line of the write that failed
        count = len(lines)
        if count == self._written[name]:
            return
        data = "".join(lines[self._written[name] : count]).encode("utf-8")
        if file.write(data) != len(data):
            raise OSError("the disk took only a part of the line")
        self._written[name] = count
        self._size[name] += len(data)

    def _finish(self):
        if self._anew:
            self._close()
            self.folder.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self.folder / HEADER, self._header, ensure_ascii=False, indent=1)
            for name in NAMES:
                self._put(name, "".join(self._lines[name]))
        else:
            self._write()
            self._close()
        for name, text in self._final(self.folder).items():
            self._put(name, text)
            self.made += (name,)

    def _put(self, name, text):
        if self.dropped:
            raise OSError("not needed any more")
        write_bytes_atomic(self.folder / name, text.encode("utf-8"))  # tries again while another program reads it

    def _close(self):
        files, self._files = self._files, {}
        for file in files.values():
            try:
                file.close()
            except OSError:
                pass


def spare_list(spare) -> list[Path]:
    """``spare``: no folder, one, or several, the first to be tried first."""
    return [Path(one) for one in (spare if isinstance(spare, (list, tuple)) else [spare]) if one]


class FlightFiles:
    """``add()`` from the screen's thread; everything that touches the disk is in _Place."""

    def __init__(self, folder, header: dict, spare=None, retry_s: float = RETRY_S, *, new: bool = False):
        self._lines: dict = {name: [] for name in NAMES}  # the whole flight: a folder can always get it from the start
        self._lock = threading.Lock()
        self._home = _Place(folder, dict(header), self._lines, retry_s, self._look)
        spares = spare_list(spare)
        self._place = self._home
        self._home.new = new
        self._home.attempt()  # the folder is there before the flight recorder opens its own file in it
        self._home.new = False  # its name is known to the others now
        if self._home.folder != Path(folder):
            spares = [place.with_name(self._home.folder.name) for place in spares]
        self._spare = _Place(spares[0], dict(header), self._lines, retry_s, others=spares[1:]) if spares else None
        self._home.start()

    @property
    def folder(self) -> Path:
        return self._place.folder

    @property
    def home(self) -> Path:
        """The flight's own folder, also while its journal goes on in the spare one."""
        return self._home.folder

    @property
    def moved(self) -> bool:
        return self._place is self._spare

    @property
    def error(self) -> str:
        """Why the last write failed; "" = everything is on the disk."""
        place = self._place
        return place.error or ("TimeoutError: the disk does not answer" if place.silent(STALL_S) else "")

    @property
    def stuck(self) -> bool:
        """Told to the pilot: not one slow answer of the disk, but tries in a row or a disk that does not answer."""
        return bool(self.error) and (self.moved or self._place.failures >= 2 or self._place.silent(STALL_S))

    def add(self, name: str, line: str):
        self._lines[name].append(line)
        self._look()
        self._place.look()

    def finish(self, files, timeout: float = CLOSE_S) -> Path | None:
        """Writes the rest and the files of the end; the folder that has all of it, None = no disk took it in time."""
        home, spare, until = self._home, self._spare, time.monotonic() + timeout
        home.finish(files, anew=self.moved)
        told = False
        while time.monotonic() < until:
            if home.saved:
                break
            if self.moved:
                if not told:  # here and not before: home's thread may move the flight at this very moment
                    told = True
                    spare.finish(files, anew=False)
                if spare.ended.is_set() and (home.ended.is_set() or home.silent(END_STALL_S)):
                    break
            elif home.ended.is_set() or home.silent(END_STALL_S):
                if spare is None and home.ended.is_set():
                    break
                if spare is not None:
                    self._move()
                    continue
            home.ended.wait(0.02)
        if home.saved:
            self._place = home
            if spare is not None and spare.started:
                spare.drop()
                self._when_ended([spare], self._clear_spare)
            return home.folder
        if self.moved and spare.saved:
            home.drop()
            return spare.folder
        return None  # a disk that answers later still gets the flight

    def remove(self):
        """A visit that was no flight."""
        places = [place for place in (self._home, self._spare) if place is not None and place.started]
        for place in places:
            place.drop()

        def work():
            for place in places:
                shutil.rmtree(place.folder, ignore_errors=True)

        self._when_ended(places, work)

    def _look(self):
        """The flight's own disk refuses or does not answer: the spare folder takes the flight over."""
        if self._home.failures >= SPARE_AFTER or self._home.silent(STALL_S):
            self._move()

    def _move(self):
        with self._lock:
            if self._spare is None or self._spare.started:
                return
            self._home.paused = True
            self._spare.start()
            self._place = self._spare
        self._spare.look()

    @staticmethod
    def _when_ended(places, work):
        """At once when their threads are done, else by a thread of its own as soon as the disk lets them go."""
        if all(place.gone.wait(0.2) for place in places):
            work()
            return

        def later():
            for place in places:
                place.gone.wait()
            work()

        try:
            threading.Thread(target=later, name="flight-files-remove", daemon=True).start()
        except thread_start.NO_THREAD as error:
            job_faults.note("flight-files", error)

    def _clear_spare(self):
        """The flight is whole in its own folder: its copy goes; the flight recorder's file there stays."""
        for name in (HEADER, *NAMES, *self._spare.made):
            try:
                (self._spare.folder / name).unlink(missing_ok=True)
            except OSError:
                pass  # open in another program: a copy too many, nothing is lost
        try:
            self._spare.folder.rmdir()
        except OSError:
            pass
