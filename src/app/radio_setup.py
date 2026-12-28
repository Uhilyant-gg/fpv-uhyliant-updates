"""Our Lua script onto the radio by itself (owner, 2026-12-03): the radio connected by USB as a drive
("USB Storage (SD)") shows its SD card; the station finds it (EdgeTX's folders) and copies
``radio/uhpult.lua`` into SCRIPTS/FUNCTIONS. (No «Зберегти скрипт»: owner 2026-12-10.)

In the same visit the radio's own settings are set too: USB-VCP = LUA and a global function «Lua Script → uhpult»
(``radio_settings``, owner 2026-12-28: a full checked copy first, one button puts everything back). Where the station does not know the radio or
its file exactly, it changes nothing and the pilot does these two steps by hand. What always stays: USB as "USB Serial (VCP)".

Looking for the drive and writing to it may take seconds (a slow card, a sleeping disk): both run in one long-lived
thread, begun by the first look and woken by the next ones. That thread touches no Qt object: it leaves a plain ``Look``
in a queue, the screen's timer takes it. The script is said to be there only after it was written, flushed and read back; a failed write is tried again.
"""

from __future__ import annotations

import _thread
import os
import queue
import re
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import job_faults
import app_paths
import radio_drive
import radio_settings
from radio_settings import Settings
from thread_start import NO_THREAD

SCRIPT = Path(__file__).resolve().parent / "radio" / "uhpult.lua"
TARGET = Path("SCRIPTS") / "FUNCTIONS" / "uhpult.lua"
NUMBER = TARGET.with_suffix(".id")  # the radio's own number: the switch actions are kept by it (controller_actions)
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
    """Removable drives and mounted volumes the station can see. A test never sees them: a radio may be plugged in."""
    if os.environ.get("UH_TEST_DATA"):
        return []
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


def number(root: Path) -> str:
    """The radio's own number on its card, "" = none or a broken one."""
    try:
        text = (root / NUMBER).read_bytes()[:64].decode("ascii", "replace")
    except FileNotFoundError:
        return ""
    return text if re.fullmatch(r"[0-9a-f]{16}", text) else ""


def install(root: Path, script: Path = SCRIPT) -> Path:
    """Write the script and read it back; OSError when it is not there as it should be. The old script stays whole until
    the new one is: a cable pulled in the middle never leaves half a script on the radio."""
    target = root / TARGET
    data = script.read_bytes()
    target.parent.mkdir(parents=True, exist_ok=True)
    if not number(root):  # before the script, which reads it; one that is there stays for good
        _write_through(root / NUMBER, secrets.token_hex(8).encode("ascii"))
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
        return (root / TARGET).read_bytes() == script.read_bytes() and number(root) != ""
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
    settings: Settings = Settings()


@dataclass(frozen=True)
class Working:
    """The settings are being copied and written: it takes seconds, the cable has to stay."""

    card: Path


def look(find, script: Path, may_write, settings=None) -> Look | None:
    """One look at the drives, writing the script where it is missing; None = the drives could not be listed. Plain
    Python, no Qt: it runs in the worker's thread. ``may_write(card)``: this card still has a try left.
    ``settings(card)``: the radio's settings, only after the script is there (a function without its script is no use)."""
    try:
        cards = [d for d in find() if is_radio_card(d)]
        card = cards[0] if cards else None
    except Exception:  # noqa: BLE001 - not known is not «no radio»
        return None
    if card is None:
        return Look()

    def with_settings(wrote):
        if settings is None:
            return Look(card, installed=True, wrote=wrote)
        if len(cards) > 1:
            two = Settings("manual", "до комп’ютера підключено два пульти, залиште один")
            return Look(card, installed=True, wrote=wrote, settings=two)
        try:
            found = settings(card)
        except OSError as error:
            job_faults.note("radio-settings", error)
            found = Settings("failed", unsure=isinstance(error, radio_settings.Unsure))
        # Ejected on purpose: gone is right then. The next look says so by itself.
        here = found.state != "failed" or is_radio_card(card)
        return Look(card if here else None, installed=True, wrote=wrote, settings=found)

    if installed(card, script):
        return with_settings(False)
    if not may_write(card):
        return Look(card)
    try:
        install(card, script)
    except OSError as error:  # the card may be gone by now: then nobody tries again
        return Look(card if is_radio_card(card) else None, failed=True, unsure=isinstance(error, NotConfirmed))
    return with_settings(True)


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

    def __init__(self, find=drives, script: Path = SCRIPT, clock=None, run_async=True, drive=None, copies=None):
        super().__init__()
        self._find = find
        self._script = script
        self._clock = clock or time.monotonic
        self._async = run_async
        self._card = None
        self._installed = False  # on the last card seen; stays when the radio leaves the drive mode
        self._outcome = ""  # of the last write on the last card seen: "" = none needed, "wrote", "failed", "gave up"
        self._watch = 0
        self._drive = drive or radio_drive.Drive()
        self._store = radio_settings.Store(copies or app_paths.BASE / "radio-backups")
        self._settings = Settings()  # of the last card seen, as ``installed``
        self._settings_word = ""  # what to say: "set", "back", "failed", "not back", "by hand"
        self._undo_why = ""  # why the station could not put them back
        self._settings_failed = 0  # tries in a row the card refused the settings
        self._working = False
        self._undo_wanted = ""  # the change whose button was pressed (Settings.undo), until a look takes it
        self._undoing = False  # the look that runs now puts the settings back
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
        if self._working:
            return "Копіюю налаштування пульта на комп’ютер і змінюю їх. Не відключайте кабель."
        if self._settings_word in ("set", "back"):  # the card is gone by now: ejected, the cable is still in
            what = "Пульт налаштовано." if self._settings_word == "set" else "Налаштування пульта повернуто, як було."
            wait = "Відключіть USB" if self._settings.ejected else "Зачекайте 5 секунд і відключіть USB"
            return f"{what} {wait}" + (" і зробіть крок 2." if self._settings_word == "set" else ".")
        if self._settings_word == "not back":
            return "Не вдалося повернути налаштування пульта. Підключіть його як флешку й натисніть кнопку ще раз."
        if self._settings_word == "by hand":
            return (
                f"Станція не може повернути налаштування пульта: {self._undo_why}. Поверніть на пульті самі: "
                "SYS → «Hardware» → «USB-VCP» і SYS → «Global Functions» → функція uhpult."
            )
        if self._settings_word == "failed" and self._card:
            return "Не вдалося записати налаштування пульта, пробую ще раз. Не відключайте кабель."
        if self._settings_word == "failed":
            how = "не підтверджено" if self._settings.unsure else "не змінено"
            return f"Налаштування пульта {how}: пульт відключено раніше. Підключіть його як флешку ще раз."
        if self._outcome == "wrote" and self._card:
            steps = "крок 2" if self.settingsReady else "кроки 2–5"
            return f"Скрипт записано на пульт ({self._card}). Тепер відключіть USB і зробіть {steps}."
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

    @Property(bool, notify=changed)
    def settingsReady(self):
        """USB-VCP = LUA and the function are set on the last radio seen as a drive."""
        return self._settings.state == "ready"

    @Property(str, notify=changed)
    def settingsReason(self):
        """Why the pilot sets them by hand ("" = no need, or not known yet)."""
        if self._settings.state == "back":
            return radio_settings.RETURNED
        return self._settings.why if self._settings.state == "manual" else ""

    @Property(bool, notify=changed)
    def canUndo(self):
        """The radio is here as a drive and has something the station set."""
        busy = self._working or self._undoing or self._undo_wanted
        return self._card is not None and self._settings.undo != "" and not busy

    @Slot()
    def undoSettings(self):
        """«Повернути налаштування пульта»: in the worker's thread, right after a look that runs now."""
        if not self.canUndo:
            return
        self._undo_wanted = self._settings.undo
        self.changed.emit()
        self.scan()

    @Slot(bool)
    def setWatching(self, on):
        """The instructions are open: look for the radio's card every 2 s."""
        opened = on and not self._watch
        self._watch = max(0, self._watch + (1 if on else -1))
        if opened:
            self._failed = self._settings_failed = 0  # opened anew: a card that refused gets its tries again
            self._settings_word = ""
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

        store, drive, found = self._store, self._drive, self._found
        undo_of = self._undo_wanted
        self._undoing, self._undo_wanted = bool(undo_of), ""
        settings_left = self._settings_failed < TRIES

        def settings(seen):
            if undo_of:
                found.put(Working(seen))
                return radio_settings.put_back(seen, store, drive, undo_of, closing.is_set)
            may = settings_left or seen != card
            return radio_settings.visit(seen, store, drive, may, closing.is_set, lambda: found.put(Working(seen)))

        def work():
            return look(find, script, may_write, settings)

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
        while True:
            try:
                seen = self._found.get_nowait()
            except queue.Empty:
                return
            if not isinstance(seen, Working):
                break
            self._card, self._working, self._settings_word = seen.card, True, ""
            self.changed.emit()
        was_working, self._working = self._working, False
        self._looking = False
        undoing, self._undoing = self._undoing, False
        if seen is None:
            if was_working or undoing:
                self.changed.emit()
            return
        before = (self._card, self._installed, self._outcome, self._unsure)
        said = (self._settings, self._settings_word)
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
        self._take_settings(seen, before[0], undoing)
        now = (self._card, self._installed, self._outcome, self._unsure)
        if now != before or (self._settings, self._settings_word) != said or was_working or undoing:
            self.changed.emit()

    def _take_settings(self, seen, card_before, undoing):
        new = seen.settings
        if seen.card is not None and seen.card != card_before:
            self._settings_failed, self._settings_word = 0, ""
        if undoing and new.state != "back":
            self._settings_word, self._undo_why = ("by hand", new.why) if new.state == "manual" else ("not back", "")
        elif self._settings_word == "not back" and new.state == "manual" and new.why == radio_settings.RETURNED:
            self._settings_word = "back"  # the cable went after the file had got its name: it is back all the same
        if not new.state:  # nothing learnt: no card, or its script is not there yet
            if seen.card is not None:
                self._settings = new
            return
        if new.state == "failed" and not undoing:
            self._settings_failed += 1
            if self._settings_failed >= TRIES and seen.card is not None:
                new = Settings("manual", "не вдалося зберегти копію або змінити файл на картці", undo=new.undo)
                self._settings_word = ""
            else:
                self._settings_word = "failed"
        elif new.state != "failed":
            self._settings_failed = 0
            if new.wrote or new.state == "back":
                self._settings_word = "back" if new.state == "back" else "set"
            elif not undoing and (self._settings_word == "failed" or card_before is None):
                self._settings_word = ""
        self._settings = new

    def shutdown(self):
        """The station quits: nothing new begins, a write that has begun gets a moment to finish."""
        self._closing.set()
        self._timer.stop()
        self._jobs.put(None)
        if self._looking:
            self._ended.wait(CLOSE_S)
