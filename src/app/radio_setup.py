"""Our Lua script onto the radio by itself (owner, 2026-12-03): the radio connected by USB as a drive
("USB Storage (SD)") shows its SD card; the station finds it (EdgeTX's folders) and copies
``radio/uhpult.lua`` into SCRIPTS/FUNCTIONS. (No «Зберегти скрипт»: owner 2026-12-10.)

What the pilot still does on the radio (the station does not change the radio's settings): USB-VCP = LUA,
a global function «Lua Script → uhpult», and USB as "USB Serial (VCP)". The instructions say how.

Looking for the drive and writing to it may take seconds (a slow card, a sleeping disk): both run in one long-lived
thread, begun by the first look and woken by the next ones. That thread touches no Qt object: it leaves a plain ``Look``
in a queue, the screen's timer takes it. The script is said to be there only after it was written, flushed and read back; a failed write is tried again.
"""

from __future__ import annotations

import _thread
import os
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import job_faults
from thread_start import NO_THREAD

SCRIPT = Path(__file__).resolve().parent / "radio" / "uhpult.lua"
TARGET = Path("SCRIPTS") / "FUNCTIONS" / "uhpult.lua"
LOOK_S = 2.0  # the pause between two looks: a failed write is tried again this soon too
TICK_MS = 100  # how often the screen's thread asks whether a look is done, only while one is wanted
TRIES = 5  # a card that refuses this many writes in a row is left alone until it is plugged in again
CLOSE_S = 1.0  # the station quits: a write that has begun gets this long to finish


class NotConfirmed(OSError):
    """The script got its name on the card, but reading it back failed: it may be there, whole."""


def is_radio_card(root: Path) -> bool:
    """An EdgeTX SD card: its version file, or its RADIO and MODELS folders side by side."""
    try:
        if (root / "edgetx.sdcard.version").is_file():
            return True
        return (root / "RADIO").is_dir() and (root / "MODELS").is_dir()
    except OSError:
        return False


def drives() -> list[Path]:
    """Removable drives and mounted volumes the station can see."""
    try:
        import psutil

        return [Path(p.mountpoint) for p in psutil.disk_partitions(all=False)]
    except Exception:  # noqa: BLE001
        return []


def _write_through(path: Path, data: bytes) -> None:
    with open(path, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def install(root: Path, script: Path = SCRIPT) -> Path:
    """Write the script and read it back; OSError when it is not there as it should be. The old script stays whole until
    the new one is: a cable pulled in the middle never leaves half a script on the radio."""
    target = root / TARGET
    data = script.read_bytes()
    target.parent.mkdir(parents=True, exist_ok=True)
    fresh = target.with_suffix(".new")
    try:
        _write_through(fresh, data)
        if fresh.read_bytes() != data:
            raise OSError("the script read back is not the one written")
        try:
            os.replace(fresh, target)
        except OSError as error:
            if is_radio_card(root):
                raise
            raise NotConfirmed("the card went away during the renaming") from error
    except OSError:
        try:
            fresh.unlink()
        except OSError:
            pass
        raise
    if not installed(root, script):
        raise NotConfirmed("the script is not on the card after the write")
    return target


def installed(root: Path, script: Path = SCRIPT) -> bool:
    try:
        return (root / TARGET).read_bytes() == script.read_bytes()
    except OSError:
        return False


@dataclass(frozen=True)
class Look:
    """What one look found: the card (None = no radio as a drive), the script on it, and how the write went.
    ``unsure``: it failed after the script had got its name (it may be there)."""

    card: Path | None = None
    installed: bool = False
    wrote: bool = False
    failed: bool = False
    unsure: bool = False


def look(find, script: Path, may_write) -> Look | None:
    """One look at the drives, writing the script where it is missing; None = the drives could not be listed. Plain
    Python, no Qt: it runs in the worker's thread. ``may_write(card)``: this card still has a try left."""
    try:
        card = next((d for d in find() if is_radio_card(d)), None)
    except Exception:  # noqa: BLE001 - not known is not «no radio»
        return None
    if card is None:
        return Look()
    if installed(card, script):
        return Look(card, installed=True)
    if not may_write(card):
        return Look(card)
    try:
        install(card, script)
    except OSError as error:  # the card may be gone by now: then nobody tries again
        return Look(card if is_radio_card(card) else None, failed=True, unsure=isinstance(error, NotConfirmed))
    return Look(card, installed=True, wrote=True)


def _serve(jobs, found, ended):
    """The worker's thread: one look after another until None comes."""
    while (job := jobs.get()) is not None:
        result = None
        try:
            result = job()
        except Exception as error:  # noqa: BLE001 - the next look has to come
            job_faults.note("radio-card", error)
        found.put(result)
    ended.set()


class RadioSetup(QObject):
    changed = Signal()

    def __init__(self, find=drives, script: Path = SCRIPT, clock=None, run_async=True):
        super().__init__()
        self._find = find
        self._script = script
        self._clock = clock or time.monotonic
        self._async = run_async
        self._card = None
        self._installed = False  # on the last card seen; stays when the radio leaves the drive mode
        self._outcome = ""  # of the last write on the last card seen: "" = none needed, "wrote", "failed", "gave up"
        self._watch = 0
        self._failed = 0  # writes in a row this card refused
        self._unsure = False  # one of them failed only after the script had got its name
        self._begun = False  # the worker's thread
        self._looking = False  # a look is asked for and not taken yet
        self._closing, self._ended = threading.Event(), threading.Event()
        self._jobs, self._found = queue.SimpleQueue(), queue.SimpleQueue()
        self._next_look = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)

    @Property(str, notify=changed)
    def card(self):
        """Where the radio's SD card is ("" = not connected as a drive)."""
        return str(self._card) if self._card else ""

    @Property(bool, notify=changed)
    def installed(self):
        """The script is on the radio connected as a drive or, without one, on the last radio that was (since the station
        started). Which radio is plugged in later nobody can tell: the words beside it say so."""
        return self._installed

    @Property(str, notify=changed)
    def message(self):
        """Made from what is known now, never kept: a text about a write must not outlive its card or its failure."""
        if self._outcome == "wrote" and self._card:
            return f"Скрипт записано на пульт ({self._card}). Тепер відключіть USB і зробіть кроки 2–5."
        if self._outcome == "gave up":
            return (
                "Не вдалося записати скрипт на пульт. Перевірте, що картка не захищена від запису й на ній є місце, "
                "і підключіть пульт як флешку ще раз."
            )
        if self._outcome == "failed" and self._card:
            return "Не вдалося записати скрипт на пульт, пробую ще раз. Не відключайте кабель."
        if self._outcome == "failed" and self._unsure:
            return "Запис скрипта не підтверджено: пульт відключено раніше. Підключіть його як флешку ще раз для перевірки."
        if self._outcome == "failed":
            return "Скрипт не записано: пульт відключено раніше. Підключіть його як флешку ще раз."
        return ""

    @Slot(bool)
    def setWatching(self, on):
        """The instructions are open: look for the radio's card every 2 s."""
        opened = on and not self._watch
        self._watch = max(0, self._watch + (1 if on else -1))
        if opened:
            self._failed = 0  # opened anew: a card that refused gets its tries again
            self.scan()
        self._sync_timer()

    @Slot()
    def scan(self):
        """One look now, unless one is still running."""
        if self._looking or self._closing.is_set():
            return
        self._next_look = self._clock() + LOOK_S
        card, tries_left = self._card, self._failed < TRIES
        closing, find, script = self._closing, self._find, self._script

        def may_write(seen):
            return not closing.is_set() and (tries_left or seen != card)

        def work():
            return look(find, script, may_write)

        if not self._async:
            self._found.put(work())
            self._take()
            return
        if not self._begun:
            try:
                # Not Thread.start(): it waits until the new thread runs, 1.45 s and 5.24 s on the second PC (2026-12-28).
                _thread.start_new_thread(_serve, (self._jobs, self._found, self._ended))
            except NO_THREAD as error:  # no memory for a thread now: the next look tries again
                job_faults.note("radio-card", error)
                return
            self._begun = True
        self._looking = True
        self._jobs.put(work)
        self._sync_timer()

    def _sync_timer(self):
        if not self._closing.is_set() and (self._watch or self._looking):
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def _tick(self):
        self._take()
        if self._watch and self._clock() >= self._next_look:
            self.scan()
        self._sync_timer()

    def _take(self):
        """The finished look, on the screen's thread."""
        try:
            seen = self._found.get_nowait()
        except queue.Empty:
            return
        self._looking = False
        if seen is None:
            return
        before = (self._card, self._installed, self._outcome, self._unsure)
        if seen.card != self._card:
            self._failed = 0
            if seen.card is not None:
                self._unsure = False
        self._card = seen.card
        if seen.card is not None:
            self._installed = seen.installed
        if seen.failed:
            self._failed += 1
            self._installed = False  # also when this card is gone already: the tick was another one's
            self._unsure = self._unsure or seen.unsure
            self._outcome = "failed" if self._failed < TRIES else "gave up"
        elif seen.installed:
            self._failed, self._unsure = 0, False
            if seen.wrote:
                self._outcome = "wrote"
            elif self._outcome != "wrote" or before[0] != seen.card:
                self._outcome = ""
        if (self._card, self._installed, self._outcome, self._unsure) != before:
            self.changed.emit()

    def shutdown(self):
        """The station quits: nothing new begins, a write that has begun gets a moment to finish."""
        self._closing.set()
        self._timer.stop()
        self._jobs.put(None)
        if self._looking:
            self._ended.wait(CLOSE_S)
