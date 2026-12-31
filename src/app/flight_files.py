"""The files of one flight's journal (seconds.jsonl, events.jsonl and what is written at its end), kept by a thread.

Audit of the recording 2026-12-31, findings 2-4 and 14: the screen's thread wrote these files itself. A disk that stood
still held the picture; one failed write ended the journal for the whole flight, and the error went out of whoever told
the event, so «Керування з пульта втрачено» never reached the screen.

Now the screen's thread only hands the lines over: that never waits and never raises. The thread writes them, tries again
every RETRY_S when it cannot, and after SPARE_AFTER tries in a row goes on in the spare folder with the whole flight from
its first second. At the end the flight's own folder is tried once more, so a disk that came back holds all of it.
"""

from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path

import job_faults
import thread_start
from json_store import write_json_atomic

HEADER = "flight.json"
NAMES = ("seconds.jsonl", "events.jsonl")
RETRY_S = 1.0
SPARE_AFTER = 3  # tries in a row: a disk that only woke up slowly keeps its flight
CLOSE_S = 5.0  # the most the end of a flight waits for the disk


class _Place:
    """One folder with the flight's files. After a failed write a file is cut back to its last good line and goes on."""

    def __init__(self, folder: Path, header: dict):
        self.folder = Path(folder)
        self._header = header
        self._ready = False
        self._files: dict = {}
        self._written = dict.fromkeys(NAMES, 0)  # lines in the file
        self._size = dict.fromkeys(NAMES)  # bytes of the file up to its last good line; None = not opened yet

    def write(self, lines: dict):
        try:
            if not self._ready:
                self.folder.mkdir(parents=True, exist_ok=True)
                write_json_atomic(self.folder / HEADER, self._header, ensure_ascii=False, indent=1)
                self._ready = True
            for name in NAMES:
                self._append(name, lines[name])
        except OSError:
            self.close()
            raise

    def _append(self, name, lines):
        file = self._files.get(name)
        if file is None:
            file = self._files[name] = open(self.folder / name, "ab", buffering=0)
            if self._size[name] is None:
                self._size[name] = file.seek(0, os.SEEK_END)
            else:
                file.truncate(self._size[name])  # half a line of the write that failed
        count = len(lines)
        if count == self._written[name]:
            return
        data = "".join(lines[self._written[name] : count]).encode("utf-8")
        if file.write(data) != len(data):
            raise OSError("the disk took only a part of the line")
        self._written[name] = count
        self._size[name] += len(data)

    def finish(self, lines: dict, files):
        """The end of the flight: every line, then ``files(folder)`` -> {name: text}."""
        self.write(lines)
        self.close()
        for name, text in files(self.folder).items():
            temp = self.folder / (name + ".tmp")
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, self.folder / name)

    def close(self):
        files, self._files = self._files, {}
        for file in files.values():
            try:
                file.close()
            except OSError:
                pass


class FlightFiles:
    """``add()`` from the screen's thread; everything that touches the disk is here."""

    def __init__(self, folder, header: dict, spare=None, retry_s: float = RETRY_S):
        self._home = _Place(folder, dict(header))
        self._spare = _Place(spare, dict(header)) if spare else None
        self._place = self._home
        self._lines: dict = {name: [] for name in NAMES}  # the whole flight: the spare folder gets it from the start
        self._retry_s = retry_s
        self._failures = 0
        self.error = ""  # why the last write failed; "" = everything is on the disk
        self._final = None  # files(folder) of the end of the flight
        self._saved: Path | None = None
        self._wake = threading.Event()
        self._ending = threading.Event()
        self._done = threading.Event()
        self._write()  # the folder is there before the flight recorder opens its own file in it
        self._thread = threading.Thread(target=self._run, name="flight-files", daemon=True)
        try:
            self._thread.start()
        except thread_start.NO_THREAD as error:  # no memory for a thread: written by whoever adds a line, as before
            job_faults.note("flight-files", error)
            self._thread = None

    @property
    def folder(self) -> Path:
        return self._place.folder

    @property
    def moved(self) -> bool:
        return self._place is self._spare

    @property
    def stuck(self) -> bool:
        """Told to the pilot: not one slow answer of the disk, but tries in a row."""
        return bool(self.error) and (self.moved or self._failures >= 2)

    def add(self, name: str, line: str):
        self._lines[name].append(line)
        if self._thread is None:
            self._write()
        else:
            self._wake.set()

    def finish(self, files, timeout: float = CLOSE_S) -> Path | None:
        """Writes the rest and the files of the end; the folder that has all of it, None = no disk took it (in time)."""
        self._final = files
        if self._thread is None:
            self._finish()
        else:
            self._ending.set()
            self._wake.set()
            self._done.wait(timeout)
        return self._saved

    def remove(self):
        """A visit that was no flight."""
        for place in (self._home, self._spare):
            if place is not None:
                shutil.rmtree(place.folder, ignore_errors=True)

    # --- the thread (or, without one, whoever adds a line) ---
    def _run(self):
        try:
            while True:
                self._wake.wait(self._retry_s if self.error else None)
                self._wake.clear()
                if self._final is not None:
                    self._finish()
                    return
                self._write()
                if self.error and self._final is None:
                    self._ending.wait(self._retry_s)  # new lines do not hurry a disk that refuses
        except Exception as error:  # noqa: BLE001 - said in flight and in the summary, never a silent end
            self.error = f"{type(error).__name__}: {error}"
            job_faults.note("flight-files", error)
        finally:
            self._done.set()

    def _write(self):
        try:
            self._place.write(self._lines)
            self._failures, self.error = 0, ""
        except OSError as error:
            self.error = f"{type(error).__name__}: {error}"
            self._failures += 1
            if self._failures >= SPARE_AFTER and self._spare is not None and not self.moved:
                self._place, self._failures = self._spare, 0
                self._write()

    def _finish(self):
        for place in (self._home, self._spare):  # its own folder first: the disk may be back
            if place is None:
                continue
            try:
                place.finish(self._lines, self._final)
            except OSError as error:
                self.error = f"{type(error).__name__}: {error}"
                continue
            if place is self._home and self.moved:
                self._clear_spare()
            self._place, self._saved, self.error = place, place.folder, ""
            return

    def _clear_spare(self):
        """The flight is whole in its own folder: its copy goes; the flight recorder's file there stays."""
        self._spare.close()
        for name in (HEADER, *NAMES):
            (self._spare.folder / name).unlink(missing_ok=True)
        try:
            self._spare.folder.rmdir()
        except OSError:
            pass
