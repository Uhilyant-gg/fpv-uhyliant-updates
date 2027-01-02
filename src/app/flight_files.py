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

    def __init__(self, folder, header: dict, lines: dict, retry_s: float, failed=lambda: None, own=True):
        self.folder = Path(folder)
        self._own = own  # the flight's own folder; a spare one is never touched by the screen's thread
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
        self._spawn()

    def _spawn(self):
        self._thread = thread_start.lets_go(threading.Thread(target=self._run, name="flight-files", daemon=True))
        try:
            self._thread.start()
        except thread_start.NO_THREAD as error:  # no memory for a thread: written by whoever adds a line, as before
            job_faults.note("flight-files", error)
            self._thread = None

    def look(self):
        """There are new lines."""
        if self._thread is None and not self._own:
            self._spawn()  # there may be memory for it now
        if self._thread is None:
            if self._own:
                self.attempt()
        else:
            self._wake.set()

    def finish(self, files, anew: bool):
        """The end of the flight. ``anew``: this folder missed a part, everything is written again from memory."""
        self._anew, self._final = anew, files
        if self._thread is None and not self._own:
            self._spawn()
        if self._thread is None:
            if self._own:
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

    def busy(self, seconds: float) -> bool:
        """One write, or one forcing to the disk, goes on for longer than this."""
        since = self._since
        return since is not None and time.monotonic() - since > seconds

    def silent(self, seconds: float) -> bool:
        """The disk does not answer. Forcing the lines to it may take long on a good one."""
        return self.busy(max(seconds, SYNC_STALL_S) if self._syncing else seconds)

    # --- the thread ---
    def _run(self):
        while True:
            self._wake.wait(self._retry_s if self.error and not self.paused else None)
            self._wake.clear()
            final = self._final is not None
            if not self.dropped and (final or not self.paused):
                self.attempt()
                if self._final is None and not self.error and time.monotonic() - self._synced_at >= SYNC_S:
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

    @property
    def refused(self) -> bool:
        """It is time for the next folder. A spare one that never took a line is not asked three times."""
        return self.failures >= (SPARE_AFTER if self._own or self._ready else 1)

    def _sync(self):
        """The lines go from Windows' memory to the disk. A disk that cannot do it (some network ones) loses nothing
        else by it: whether it takes the lines at all, the writes say."""
        self._since, self._syncing = time.monotonic(), True
        try:
            for name, file in self._files.items():
                if self._final is not None:
                    break  # the flight ended: its end first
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
            self._make()
            write_json_atomic(self.folder / HEADER, self._header, ensure_ascii=False, indent=1)
            self._ready = True
        for name in NAMES:
            self._append(name, self._lines[name])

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


REMOVE_TRIES = 40
_clearing: set = set()  # an Event for each folder that is being deleted or cleared now


def settle(timeout: float = 0.2) -> None:
    """The station quits: what is being deleted gets a moment to end; a disk that does not answer holds nothing."""
    until = time.monotonic() + timeout
    for done in tuple(_clearing):
        done.wait(max(0.0, until - time.monotonic()))


class FlightFiles:
    """``add()`` from the screen's thread; everything that touches the disk is in _Place."""

    def __init__(self, folder, header: dict, spare=None, retry_s: float = RETRY_S, *, new: bool = False):
        self._lines: dict = {name: [] for name in NAMES}  # the whole flight: a folder can always get it from the start
        self._lock = threading.Lock()
        self._home = _Place(folder, dict(header), self._lines, retry_s, self._look)
        self._place = self._home
        self._left: list = []  # the spare folders not used yet
        self._used: list = []  # ... and those the flight went to, the last one is where it goes on
        self._home.new = new
        self._home.attempt()  # the folder is there before the flight recorder opens its own file in it
        self._home.new = False  # its name is known to the others now
        for place in spare_list(spare):
            if self._home.folder != Path(folder):
                place = place.with_name(self._home.folder.name)
            self._left.append(_Place(place, dict(header), self._lines, retry_s, self._look, own=False))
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
        return self._place is not self._home

    @property
    def cut(self) -> bool:
        """The whole flight is in a spare folder and its own folder has only a part of it (so far)."""
        return self.moved and self._place.saved and not self._home.saved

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
        home, until = self._home, time.monotonic() + timeout
        home.finish(files, anew=self.moved)
        told = None
        while time.monotonic() < until and not home.saved:
            place = self._place
            if place is not home and told is not place:
                told = place  # here and not before: home's thread may move the flight at this very moment
                place.finish(files, anew=False)
            if self._whole_spare() is not None:
                # Its own folder is better: a disk that only forces the lines slowly has all the time there is.
                if home.ended.is_set() or home.silent(END_STALL_S):
                    break
            elif (place.ended.is_set() and not place.saved) or place.busy(END_STALL_S):
                if not self._move(place) and all(one.ended.is_set() for one in (home, *self._used)):
                    break
            home.ended.wait(0.02)
        if home.saved:
            self._place = home
            self._clear(self._used, told)
            return home.folder
        whole = self._whole_spare()
        if whole is not None:
            self._place = whole
            # A slow disk may still get all of it. Else the part in its own folder is no flight of its own.
            self._clear([place for place in (home, *self._used) if place is not whole], whole)
            return whole.folder
        return None  # a disk that answers later still gets the flight

    def _whole_spare(self):
        return next((place for place in self._used if place.saved), None)

    def remove(self):
        """A visit that was no flight."""
        places = [place for place in (self._home, *self._used) if place.started]
        for place in places:
            place.drop()

        def work():
            for place in places:
                # The list of flights is read at the same moment: Windows does not delete a file somebody holds open.
                for _ in range(REMOVE_TRIES):
                    shutil.rmtree(place.folder, ignore_errors=True)
                    if not place.folder.exists():
                        break
                    time.sleep(0.05)

        self._when_ended(places, work)

    def _look(self):
        """The disk refuses or does not answer: the next spare folder takes the flight over."""
        place = self._place
        if place.refused or place.silent(STALL_S):
            self._move(place)

    def _move(self, place) -> bool:
        """The flight goes on in the spare folder after ``place``; False = there is none."""
        with self._lock:
            if place is not self._place:
                return True  # another thread did it
            if not self._left:
                return False
            place.paused = True
            following = self._left.pop(0)
            following.start()
            self._used.append(following)
            self._place = following
        following.look()
        return True

    @staticmethod
    def _when_ended(places, work):
        """In a thread of its own as soon as their disks let them go; the screen does not wait for it (settle)."""
        done = threading.Event()

        def later():
            for place in places:
                place.gone.wait()
            try:
                work()
            finally:
                done.set()
                _clearing.discard(done)

        _clearing.add(done)
        try:
            threading.Thread(target=later, name="flight-files-remove", daemon=True).start()
        except thread_start.NO_THREAD as error:
            job_faults.note("flight-files", error)
            _clearing.discard(done)
            if all(place._own and place.gone.is_set() for place in places):
                work()

    def _clear(self, places, whole):
        """The flight is whole elsewhere: these copies go; the flight recorder's file there stays."""
        names = {HEADER, *NAMES, *(whole.made if whole is not None else ())}
        for place in places:
            if place is not self._home:
                place.drop()

        def work():
            for place in places:
                if place is self._home and place.saved:
                    continue  # its disk was only slow
                for name in names | set(place.made):
                    try:
                        (place.folder / name).unlink(missing_ok=True)
                    except OSError:
                        pass  # open in another program: a copy too many, nothing is lost
                try:
                    place.folder.rmdir()
                except OSError:
                    pass

        if places:
            self._when_ended(places, work)
