"""All the radio's channels from our Lua script over USB serial (owner, 2026-12-03).

The radio (EdgeTX, e.g. TX16S) runs ``radio/uhpult.lua``: it sends every output channel as the radio itself
computes it, so the station sees channel N exactly as the radio has it (a three-position switch = three
values). Frame: b"UP", count, count × int16 LE (−1024…1024 = ±100 %), the sum of the bytes after "UP".
The value in µs is the radio's own: 1500 + v / 2. A newer script also says which radio it is ("UI", RADIO_NAME): USB cannot
tell, most EdgeTX radios give the same serial number (00000000001B).

The port is the radio's USB-VCP (STM32 0483:5740). A flight controller on USB has the same id: a port that
sends no frame in 2 s is closed and left alone for a while. Nothing is ever written to the port.

``diagnosis()`` says at which step the radio is lost (owner 2.1.31: «пульт підключений, станція його не бачить» — the
station was silent about why): no port, the port busy (and by which program, when that can be seen), the port silent
(the radio's USB-VCP is not «LUA» or the script is off), other data on it (CRSF / telemetry / CLI), or this copy of
the station without its serial module. A port that appears anew (plugged in) is tried at once.

The USB id cannot tell a radio from a flight controller, so the words are true for both. A port with other data on it is
left alone for a minute, but only for WATCHED_SKIP_S while «Пульт» or the instructions are open (``setWatched``): the pilot
is setting the radio up right now. A second such port beside the radio in use is named (``diagnosis()["others"]``),
never opened.
"""

from __future__ import annotations

import _thread
import logging
import re
import threading
import time
from typing import Any

from thread_start import NO_THREAD

_log = logging.getLogger(__name__)

VENDOR_ID = 0x0483
PRODUCT_ID = 0x5740
NAME = "Пульт EdgeTX (скрипт)"
MAX_COUNT = 32
MAX_NAME = 48  # bytes of a "UI" frame's text
RADIO_NAME = re.compile(r"[!-~]{1,24} [0-9a-f]{16}")  # the model and the number radio_setup wrote on its card
SEEN = 512  # so many first bytes of a port without our frames are kept: what it sends instead
FIRST_FRAME_S = 2.0
AGAIN_S = 0.5  # the same, for a port known to send other data, looked at again by an open window
GAP_S = 0.2  # polled later than this after the last time: the waiting frames are not new
STALE_S = 0.3  # the radio sends every ~30 ms; older channels must not reach the drone (audit)
SKIP_S = 60.0  # a port with other data on it (a flight controller?) is left alone this long
SILENT_SKIP_S = 10.0  # a silent port is tried again this soon: the pilot may be turning the script on right now
WATCHED_SKIP_S = 7.0  # …and only this long while the pilot looks at «Пульт» or the instructions (sets the radio up)
SCAN_S = 2.0
# Several USB ports without our frames: the one the pilot is told about, always the same while nothing changes. First what
# he can repair at once; other data comes last, it is most often a flight controller.
TOLD_FIRST = ("busy", "error", "silent", "crsf", "foreign")
OTHERS_S = 5.0  # how often the ports beside the radio in use are listed, only while the pilot looks at «Пульт»
NOT_READ_S = 1.0  # no radio is read: nothing to list, looked again this soon

# The programs that hold an STM32 radio's or flight controller's USB port (lower-case process names, no ".exe").
PORT_USERS = {
    "companion": "EdgeTX Companion",
    "edgetx-companion": "EdgeTX Companion",
    "opentx-companion": "OpenTX Companion",
    "betaflight-configurator": "Betaflight Configurator",
    "betaflight configurator": "Betaflight Configurator",
    "inav-configurator": "INAV Configurator",
    "inav configurator": "INAV Configurator",
    "elrs configurator": "ExpressLRS Configurator",
    "expresslrs configurator": "ExpressLRS Configurator",
    "missionplanner": "Mission Planner",
    "qgroundcontrol": "QGroundControl",
    "putty": "PuTTY",
    "termite": "Termite",
    "realterm": "RealTerm",
    "fpv-uhyliant": "ще одна копія станції",
}


def radio_ports(listed) -> list[str]:
    """The STM32 USB-VCP ports (0483:5740) among pyserial's port list: the radio (or a flight controller)."""
    return [p.device for p in listed if p.vid == VENDOR_ID and p.pid == PRODUCT_ID]


class PortOpenError(Exception):
    """Opening the port failed: ``reason`` "busy" (another program has it), "no-module" or "error"."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(detail or reason)
        self.reason = reason


def busy_reason(error: BaseException) -> str:
    """ "busy" when Windows says the port is in use (access denied / error 5), else "error"."""
    text = str(error).lower()
    if isinstance(error, PermissionError) or "access is denied" in text or "permissionerror" in text:
        return "busy"
    if "доступ" in text or "(5," in text or "errno 13" in text or "in use" in text or "busy" in text:
        return "busy"
    return "error"


def port_users(processes=None) -> list[str]:
    """The known programs running now that may hold the radio's port (best effort: Windows tells nobody without
    admin rights who has a COM port open)."""
    if processes is None:
        try:
            import os

            import psutil

            own = os.getpid()
            processes = [p.info.get("name") or "" for p in psutil.process_iter(["name"]) if p.pid != own]
        except Exception:  # noqa: BLE001 - no psutil / a process gone while listed
            return []
    found = []
    for name in processes:
        key = str(name).lower()
        if key.endswith(".exe"):
            key = key[:-4]
        label = PORT_USERS.get(key)
        if label and label not in found:
            found.append(label)
    return found


def looks_like_crsf(data: bytes) -> bool:
    """CRSF frames (telemetry mirror / a module's stream): an address byte, a sane length and a known type."""
    for i in range(max(0, len(data) - 3)):
        if (
            data[i] in (0xC8, 0xEA, 0xEE, 0xEC)
            and 2 <= data[i + 1] <= 62
            and data[i + 2]
            in (
                0x02,
                0x07,
                0x08,
                0x14,
                0x16,
                0x1E,
                0x21,
                0x29,
                0x2B,
                0x2D,
                0x32,
                0x3A,
            )
        ):
            return True
    return False


def diagnosis_text(diag: dict | None) -> str:
    """What the pilot reads on the «Пульт» card for ``diagnosis()`` ("" = nothing to add to the plain line)."""
    diag = diag or {}
    stage, port = diag.get("stage", ""), diag.get("port") or ""
    # The USB id is the same for a radio and a flight controller: «якщо це пульт» stays true for both.
    lua = (
        "SYS → «Hardware» → «USB-VCP» = «LUA» і SYS → «Global Functions» → «ON · Lua Script · uhpult». "
        "Усі кроки: «Як налаштувати пульт»"
    )
    new = f"якщо це пульт, він підключений, але ще не налаштований: {lua}"
    if stage == "no-module":
        where = f"порт {port} знайдено, але ця" if port else "Ця"
        return f"{where} копія станції не може читати пульт: бракує модуля pyserial. Запустіть станцію з ярлика «ФПВ Ухилянт»"
    if stage == "busy":
        users = diag.get("users") or []
        who = (
            " або ".join(users)
            if users
            else "інша програма (EdgeTX Companion, Betaflight Configurator, термінал або ще одна копія станції)"
        )
        return f"порт {port} знайдено, але його тримає {who} — закрийте її, станція підхопить пульт сама"
    if stage == "silent":
        return f"порт {port} знайдено, але даних немає — якщо це пульт, він підключений, але ще не налаштований або скрипт на ньому вимкнено: {lua}"
    if stage == "crsf":
        return f"порт {port} знайдено, але на ньому телеметрія CRSF, а не наш скрипт — {new}"
    if stage == "foreign":
        return f"порт {port} знайдено, але на ньому інші дані, не наш скрипт — {new}"
    if stage == "error":
        return f"порт {port} знайдено, але його не вдалося відкрити — перепідключіть кабель USB"
    return ""


def us(value: int) -> float:
    """The radio's output (−1024…1024) as µs, as the radio shows it."""
    return 1500 + value / 2


def radio_name(value) -> str | None:
    """Which radio it is, as our script says it («pocket 0123456789abcdef»); None = anything else."""
    return value if isinstance(value, str) and RADIO_NAME.fullmatch(value) else None


def parse_frames(buffer: bytearray) -> tuple[list[float] | None, list[float] | None, str | None]:
    """Take every whole frame out of ``buffer`` (changed in place): the last good channels in µs ("UP"), the last good
    sticks −1…1 in the order ail, ele, thr, rud ("US", newer scripts only) and which radio it is ("UI", newer still)."""
    latest, sticks, name = None, None, None
    while True:
        found = [i for i in (buffer.find(b"UP"), buffer.find(b"US"), buffer.find(b"UI")) if i >= 0]
        if not found:
            del buffer[: max(0, len(buffer) - 1)]
            return latest, sticks, name
        start = min(found)
        del buffer[:start]
        if len(buffer) < 3:
            return latest, sticks, name
        tag, count = bytes(buffer[:2]), buffer[2]
        text = tag == b"UI"
        if not 0 < count <= (MAX_NAME if text else MAX_COUNT) or (tag == b"US" and count != 4):
            del buffer[:2]
            continue
        size = 3 + (count if text else 2 * count) + 1
        if len(buffer) < size:
            return latest, sticks, name
        body = buffer[2 : size - 1]
        if sum(body) % 256 != buffer[size - 1]:
            del buffer[:2]
            continue
        if text:
            name = radio_name(bytes(buffer[3 : size - 1]).decode("ascii", "replace")) or name
            del buffer[:size]
            continue
        raw = []
        for i in range(count):
            value = buffer[3 + 2 * i] | (buffer[4 + 2 * i] << 8)
            raw.append(value - 65536 if value >= 32768 else value)
        if tag == b"UP":
            latest = [us(v) for v in raw]
        else:
            sticks = [max(-1.0, min(1.0, v / 1024)) for v in raw]
        del buffer[:size]


def parse(buffer: bytearray) -> list[float] | None:
    """The last good channels in µs (see parse_frames)."""
    return parse_frames(buffer)[0]


class _PySerialPort:
    """A pyserial port with the two calls ``poll()`` makes. pyserial, not QSerialPort: the port lives in the radio's
    own thread (controller_discovery.ThreadedSource), which has no Qt event loop; listing and opening ports there
    never holds the screen (bench 2026-12-10: the screen stood 0.5 s and the drone's controls with it)."""

    def __init__(self, port):
        self._port = port

    def readAll(self):  # noqa: N802 - the name QSerialPort has (tests' fake ports too)
        waiting = self._port.in_waiting
        return self._port.read(waiting) if waiting else b""

    def close(self):
        self._port.close()


class PortLister:
    """Lists the ports while a window about the radio is open, in a thread of its own: Windows may take long, and neither
    the screen nor the thread the drone's controls come through may wait for it. One thread for the station's life, begun
    by the first such window and only woken by the next ones."""

    def __init__(self, ports, needed=lambda: True, spawn=None):
        self._ports, self._needed = ports, needed
        # start_new_thread, not Thread.start(): that one waits until the new thread runs. Measured on the second PC
        # (2026-12-28): 1.45 s and 5.24 s soon after the station's start.
        self._spawn = spawn or _thread.start_new_thread
        self._begun = self._on = self._ended = False
        self._wake = threading.Event()
        self._names: list[str] = []  # what the thread saw last; every window has a list of its own

    def names(self) -> list[str]:
        return list(self._names)

    def watch(self, on):
        """The window is open / closed. Called by the screen's thread, never waits."""
        self._names, self._on = [], bool(on)
        self._wake.set()
        if not on or self._begun or self._ended:
            return
        try:
            self._spawn(self._run, ())
            self._begun = True
        except NO_THREAD as exc:  # no memory for a thread: this window does without, the next one tries again
            _log.info("radio usb: the ports are not listed: %s", exc)

    def stop(self):
        """The station quits: the thread ends by itself, nobody waits for it."""
        self._ended = True
        self._wake.set()

    def look(self):
        """One look → how long until the next (None: when woken)."""
        names = self._names  # a slow list of a window closed meanwhile changes nothing in the next one
        if not self._on:
            return None
        if not self._needed():
            return NOT_READ_S
        try:
            names[:] = self._ports()
        except Exception:  # noqa: BLE001 - not known: nothing is said
            names[:] = []
        return OTHERS_S

    def _run(self):
        while not self._ended:
            self._wake.clear()
            if not self._ended:  # stop() may have come just before the clear
                self._wake.wait(self.look())


class _Line:
    """One open port: what it sent and since when it is listened to."""

    def __init__(self, port, name, opened_at):
        self.port, self.name, self.opened_at = port, name, opened_at
        self.buffer = bytearray()
        self.seen = bytearray()  # its first bytes while it gave no frame yet (what it sends instead)
        self.seen_at = None  # when the first of them came
        self.stood = False  # this thread stood still since the last look: what waits in the port is old
        self.ours = False  # our frames came while it stood: too old to use, but this is a radio with our script

    def read(self, now) -> bytes:
        """What came since the last look. After a stall nothing: it is old by an unknown time (an ARM since lowered), the
        next frame comes in ~30 ms (audit 2.1.48 F12). Were they our frames, the port gets its time to send one anew."""
        data = bytes(self.port.readAll())
        if not self.stood:
            return data
        self.stood = False
        frame, _sticks, _name = self.take(data, True, now)
        self.buffer.clear()
        if frame is not None:
            self.__init__(self.port, self.name, now)  # as if it had been opened just now
            self.ours = True
        return b""

    def take(self, data, first, now):
        """→ (channels, sticks, which radio) of the last whole frames, each None without one."""
        if first and data and len(self.seen) < SEEN:
            self.seen += data[: SEEN - len(self.seen)]
            self.seen_at = now if self.seen_at is None else self.seen_at
        self.buffer += data
        if len(self.buffer) > 4096:
            del self.buffer[:-1024]
        return parse_frames(self.buffer)


class RadioSerialSource:
    """Reads the script's frames; ``poll()`` gives the same device list as the joystick source."""

    def __init__(self, ports=None, open_port=None, clock=None, users=None, spawn=None):
        self._clock = clock or time.monotonic
        self._users = users or port_users
        self._diag = {"stage": "no-port", "port": ""}
        self._known = set()  # the ports seen at the last scan: a new one (plugged in) is tried at once
        self._ports = ports or self._serial_ports
        self._open_port = open_port or self._serial_open
        self._line: _Line | None = None  # the port that is read
        self._beside: _Line | None = None  # another one, tried while our radio is quiet; our radio's stays open
        self._quiet_since = None  # our radio (`_good`) stopped sending then and is still plugged in, else None
        self._polled_at = None
        self._resumed_at = 0.0  # when this thread read the port again after it stood still (GAP_S)
        self._last_frame_at = None
        self._channels = None
        self._sticks = None  # ail, ele, thr, rud −1…1 from a newer script, else None
        self._name = None  # which radio is on this open port (radio_name); None = it has not said
        self._skip = {}  # port → (when it was let go, "silent" or "foreign")
        self._next_scan = 0.0
        self._good = ""  # the port that gave our frames last: tried first after a pause
        self._reopen = False  # that port has just been closed because it is quiet: opened again at the next look
        self._results: dict[str, dict] = {}  # port → what was wrong with it when it was tried last
        self._watched = False  # the pilot looks at «Пульт» or the instructions
        self._others = PortLister(self._ports, lambda: self._diag["stage"] == "ok", spawn)

    @staticmethod
    def _serial_ports():
        from serial.tools import list_ports

        return radio_ports(list_ports.comports())

    @staticmethod
    def _serial_open(name):
        import serial

        try:
            port = serial.Serial(name, 115200, timeout=0)  # DTR on (some USB-VCP stacks send only with it)
        except (serial.SerialException, OSError, ValueError) as exc:
            raise PortOpenError(busy_reason(exc), str(exc)) from exc
        return _PySerialPort(port)

    def diagnosis(self) -> dict[str, Any]:
        """Where the radio is lost now: {"stage", "port", "users"?}; stage "ok" | "no-port" | "busy" | "silent" |
        "crsf" | "foreign" | "no-module" | "error". Any thread (the dict is replaced whole). While «Пульт» is open and
        the radio is read: "others" = the other ports with the same USB id, if any (not used, not opened)."""
        diag = dict(self._diag)
        if diag["stage"] == "ok" and self._watched:
            others = [name for name in self._others.names() if name != diag["port"]]
            if others:
                diag["others"] = others
        return diag

    def setWatched(self, on):  # noqa: N802 - beside controllerActions.setWatching, which calls it
        """«Пульт» or the instructions are open: a port with other data on it is looked at again soon. Closed (or the
        station quits): its whole minute counts again, from when it was let go. Called by the screen's thread, never
        waits. The drone's controls come through ``poll()``: that thread neither starts the lister nor waits for it."""
        self._watched = bool(on)
        self._others.watch(on)

    def stopListing(self):  # noqa: N802
        """The station quits (never waits)."""
        self._others.stop()

    def _left_alone(self, name, now):
        at, kind = self._skip.get(name, (None, ""))
        if at is None:
            return False
        pause = SILENT_SKIP_S if kind == "silent" else (WATCHED_SKIP_S if self._watched else SKIP_S)
        return now < at + pause

    def recheck(self):
        """«Перевірити пульт»: forget the pauses and look at the ports at the next poll (nothing is written)."""
        self._skip.clear()
        self._next_scan = 0.0

    def _note(self, stage, port="", **extra):
        diag = {"stage": stage, "port": port, **extra}
        if diag != self._diag:
            self._diag = diag
            _log.info("radio usb: %s %s %s", stage, port, extra or "")

    def _wrong(self, stage, name, **extra):
        self._results[name] = {"stage": stage, "port": name, **extra}
        self._tell()

    def _tell(self):
        """Of all the ports that did not work, the one to tell the pilot about (none tried yet: as without a radio)."""
        if self._quiet_since is not None and self._good in self._known and self._good not in self._results:
            return  # our radio may only be pausing: the others are not the news
        if not self._results:
            self._note("no-port")
            return
        self._note(**min(self._results.values(), key=self._rank))

    def _rank(self, result):
        return result["port"] != self._good, TOLD_FIRST.index(result["stage"]), result["port"]

    def _shut(self, line, skip=""):
        """``skip``: why the port is left alone for a while ("silent" / "foreign"), "" = it may be opened again now."""
        try:
            line.port.close()
        except Exception:  # noqa: BLE001 - an unplugged port may fail to close
            pass
        if skip:
            self._skip[line.name] = (self._clock(), skip)

    def _close(self, skip=""):
        if self._line is not None:
            self._shut(self._line, skip)
        self._line, self._channels, self._last_frame_at, self._sticks, self._name = None, None, None, None, None

    def _drop_beside(self):
        if self._beside is not None:
            self._shut(self._beside)
            self._beside = None

    def _scan(self, now):
        """The general look: a port that has a turn is opened, beside our radio's quiet one if that is open."""
        if now < self._next_scan:
            return
        self._next_scan = now + SCAN_S
        try:
            names = list(self._ports())
        except Exception:  # noqa: BLE001
            return
        fresh = set(names) - self._known
        for name in fresh:
            self._skip.pop(name, None)  # plugged in (again): tried now, not after the old pause
        # Our radio's port first (its USB failed for a moment): another device would be held for 2 s meanwhile.
        # Next the port that has just come: the radio plugged into another one.
        names.sort(key=lambda name: (name != self._good, name not in fresh))
        self._known = set(names)
        if self._good not in self._known:
            self._quiet_since = None  # unplugged: what comes there next may be another device
        self._results = {name: result for name, result in self._results.items() if name in self._known}
        if self._line is not None and self._line.name not in self._known:
            self._close()
        if self._diag["port"] not in self._known:
            self._tell()  # never of a port that is gone
        for name in names:
            if self._left_alone(name, now) or (self._line is not None and self._line.name == name):
                continue
            line = self._open(name, now)
            if line is not None:
                if self._line is None:
                    self._line = line
                else:
                    self._beside = line
                return

    def _open(self, name, now) -> _Line | None:
        try:
            port = self._open_port(name)
        except PortOpenError as exc:
            if exc.reason == "busy":
                self._wrong("busy", name, users=self._users())
            else:
                self._wrong(exc.reason, name)
            return None
        if port is None:
            self._wrong("error", name)
            return None
        return _Line(port, name, now)

    def _over(self, line, now) -> bool:
        """Listened to for long enough without a frame. A port that sent other data the last time and sends it now is let
        go sooner: an open window looks at it often, and another program may need it (a flight controller's)."""
        if self._quiet_since is not None and line.name == self._good:  # half a frame: our radio starts again right now
            return now - (line.opened_at if line.seen_at is None else line.seen_at) > FIRST_FRAME_S
        if line.ours:  # beside our quiet radio: another radio, it may only be pausing
            return now - line.opened_at > SILENT_SKIP_S
        known = self._results.get(line.name, {}).get("stage") in ("crsf", "foreign")
        again = self._watched and known and line.seen
        return now - line.opened_at > (AGAIN_S if again else FIRST_FRAME_S)

    def _no_frames(self, line) -> str:
        """The port gave none in its time: told, and → the reason to leave it alone."""
        if not line.seen:
            self._wrong("silent", line.name)  # the radio's USB-VCP is not «LUA» / the script is off: soon again
            return "silent"
        self._wrong("crsf" if looks_like_crsf(line.seen) else "foreign", line.name)
        return "foreign"  # not our radio (a flight controller?): leave it alone

    def _look_beside(self, now):
        """Our radio is quiet: is another port the radio now? One at a time, ours is listened to all the while."""
        line = self._beside
        if line is None:
            self._scan(now)
            return
        try:
            data = line.read(now)
        except Exception:  # noqa: BLE001 - unplugged
            self._drop_beside()
            return
        frame, sticks, name = line.take(data, True, now)
        if frame is not None:
            self._close()
            self._line, self._beside = line, None
            self._got(frame, sticks, name, now)
        elif self._over(line, now):
            self._beside = None
            self._shut(line, self._no_frames(line))

    def _got(self, frame, sticks, name, now):
        if frame is not None:
            self._channels, self._last_frame_at, self._good = frame, now, self._line.name
            self._quiet_since = None
            self._drop_beside()
        if sticks is not None:
            self._sticks = sticks
        if name is not None:
            self._name = name

    def poll(self) -> list[dict[str, Any]]:
        now = self._clock()
        if self._polled_at is not None and now - self._polled_at > GAP_S:
            self._resumed_at = now  # until the next frame comes, the last one keeps its real age
            for line in (self._line, self._beside):
                if line is not None:  # also one just opened: the thread may have stood after the opening emptied it
                    line.stood = True
        self._polled_at = now
        if self._reopen:
            # Not at the pace of the general look (2 s), and without listing the ports: several short pauses in a row
            # cost nothing. A port that does not open waits for that look like any other.
            self._reopen = False
            self._line = self._open(self._good, now)
        if self._line is None:
            self._line, self._beside = self._beside, None
        if self._line is None:
            self._scan(now)
        if self._line is None:
            return []
        try:
            data = self._line.read(now)
        except Exception:  # noqa: BLE001 - unplugged
            if self._line.name == self._good:
                self._quiet_since = None
            self._close()
            return []
        if data:
            self._got(*self._line.take(data, self._last_frame_at is None, now), now)
        if self._quiet_since is not None and now - self._quiet_since > FIRST_FRAME_S:
            self._look_beside(now)
            if self._line is None:
                return []
        if self._last_frame_at is None:
            if self._line.ours and (self._quiet_since is None or self._line.name != self._good):
                # Known now, as if it had paused after a live frame.
                self._good, self._quiet_since = self._line.name, now
            if self._over(self._line, now):
                quiet = self._quiet_since is not None and self._line.name == self._good
                skip = self._no_frames(self._line)
                if quiet and len(self._line.seen) < SEEN:  # a stray byte or two is not another device
                    # Our radio, still plugged in: never left alone, it may send again at any moment. Opened anew now
                    # and then, the USB line may have died with the port still there (a gamepad is read by this thread
                    # too: not more often than any silent port).
                    if now - self._line.opened_at > SILENT_SKIP_S:
                        self._close()
                        self._reopen = True
                else:
                    if quiet:
                        self._quiet_since = None  # it sends other data now: a port like any other
                    self._close(skip)
            return []
        if now - self._last_frame_at > STALE_S:
            if now - self._resumed_at > STALE_S:
                self._close()
                self._reopen, self._quiet_since = True, now
            return []
        self._results.pop(self._line.name, None)
        self._note("ok", self._line.name)
        return [
            {
                "vendorId": VENDOR_ID,
                "productId": PRODUCT_ID,
                "name": NAME,
                "channels": list(self._channels),
                "sticks": list(self._sticks) if self._sticks is not None else None,
                "radio": self._name,
                "unit": "us",
                "via": "script",
                "frameAt": self._last_frame_at,  # the radio's last frame (this source's clock): how old they are
            }
        ]


class MissingSerialModule:
    """This copy of the station has no pyserial (a dev run from a bare Python; 2.1.31: the owner's radio streamed
    on COM19 and the station said «Пульт не видно»): the radio's port is still found (Qt's port list) and named, so
    the card says what is wrong instead of «підключіть кабель». Reads nothing. The ports are listed only by the
    open window's lister: ``diagnosis()`` is the screen's (20 times a second), ``poll()`` the thread a gamepad flies by."""

    def __init__(self, ports=None, spawn=None):
        self._found = PortLister(ports or self._qt_ports, spawn=spawn)

    @staticmethod
    def _qt_ports():
        from PySide6.QtSerialPort import QSerialPortInfo

        return [
            p.portName()
            for p in QSerialPortInfo.availablePorts()
            if p.hasVendorIdentifier() and p.vendorIdentifier() == VENDOR_ID and p.productIdentifier() == PRODUCT_ID
        ]

    def diagnosis(self) -> dict[str, Any]:
        names = self._found.names()
        return {"stage": "no-module", "port": names[0] if names else ""}

    def recheck(self):
        pass

    def setWatched(self, on):  # noqa: N802
        self._found.watch(on)

    def stopListing(self):  # noqa: N802
        self._found.stop()

    def poll(self):
        return []


class CombinedSource:
    """The script's channels when they come, else the radio as a joystick."""

    def __init__(self, *sources):
        self._sources = [s for s in sources if s is not None]

    def recheck(self):
        for source in self._sources:
            again = getattr(source, "recheck", None)
            if callable(again):
                again()

    def setWatched(self, on):  # noqa: N802
        for source in self._sources:
            tell = getattr(source, "setWatched", None)
            if callable(tell):
                tell(on)

    def stopListing(self):  # noqa: N802
        for source in self._sources:
            stop = getattr(source, "stopListing", None)
            if callable(stop):
                stop()

    def diagnosis(self) -> dict[str, Any] | None:
        """The first source's that can tell where the radio is lost (the USB serial one)."""
        for source in self._sources:
            find = getattr(source, "diagnosis", None)
            if callable(find):
                try:
                    return find()
                except Exception:  # noqa: BLE001
                    return None
        return None

    def poll(self):
        for source in self._sources:
            try:
                found = list(source.poll())
            except Exception:  # noqa: BLE001
                continue
            if found:
                return found
        return []


STEP_TITLES = {"usb": "USB-кабель", "data": "Пульт надсилає дані", "drone": "Дрон отримує команди"}


def radio_steps(via: str, diag: dict | None, agent: dict | None) -> list[dict[str, str]]:
    """The «Пульт» card's three checks, live (owner 2.1.31: «не дружнє»): [{key, title, state, value, text}], state
    "ok" | "bad" | "warn" | "wait" (an earlier step is not done) | "off" (not used: no camera, the home screen). ``agent``: {present,
    state: {text, level}, link: {on, ageMs}} as cameraAgent gives them."""
    diag, agent = diag or {}, agent or {}
    stage, port = diag.get("stage", ""), diag.get("port") or ""
    steps = []
    # Only a gamepad is read, and the radio's own port is there with a problem of its own: that one is shown.
    lost = via == "joystick" and port != "" and stage != "ok"
    if via or stage not in ("", "no-port"):
        value = port or ("як джойстик" if via == "joystick" else "є")
        steps.append({"key": "usb", "state": "ok", "value": value, "text": ""})
    else:
        steps.append(
            {
                "key": "usb",
                "state": "bad",
                "value": "немає",
                "text": "Підключіть пульт USB-кабелем; на пульті виберіть «USB Serial (VCP)»",
            }
        )
    if via and not lost:
        steps.append(
            {"key": "data", "state": "ok", "value": "наш скрипт" if via == "script" else "джойстик", "text": ""}
        )
    elif steps[0]["state"] != "ok":
        steps.append({"key": "data", "state": "wait", "value": "", "text": ""})
    else:
        text = diagnosis_text(diag)
        if " — " in text:
            head, text = text.split(" — ", 1)
            # A busy, foreign or unopenable port: what holds it or is on it is the point (bench 2.1.32: «Закрийте її,
            # станція підхопить пульт сама» named nothing to close). Only «порт COM19 знайдено, але» goes: the port
            # is already in step ①.
            head = head.replace(f"порт {port} знайдено, але ", "", 1)
            for old, new in (("його ", "порт "), ("на ньому ", "на порту ")):
                if head.startswith(old):
                    head = new + head[len(old) :]
            if stage in ("busy", "foreign", "crsf", "error"):
                text = head + " — " + text
        value = "лише джойстик" if lost else "немає"
        steps.append({"key": "data", "state": "bad", "value": value, "text": text[:1].upper() + text[1:]})
    if not agent.get("present"):
        steps.append({"key": "drone", "state": "off", "value": "камеру не вибрано", "text": ""})
    elif not via:
        steps.append({"key": "drone", "state": "wait", "value": "", "text": ""})
    else:
        state, link = agent.get("state") or {}, agent.get("link") or {}
        age = link.get("ageMs")
        level = state.get("level") or ""
        if link.get("on") and isinstance(age, (int, float)) and level not in ("warn", "bad"):
            steps.append({"key": "drone", "state": "ok", "value": f"{round(age)} мс", "text": ""})
        elif level == "off":
            # Not used here on purpose (the home screen, the drone's own receiver): nothing to fix (bench 2.1.45, bug 6).
            steps.append({"key": "drone", "state": "off", "value": "", "text": str(state.get("text") or "")})
        else:
            steps.append(
                {
                    "key": "drone",
                    "state": "bad" if level == "bad" else "warn",
                    "value": "ні",
                    "text": str(state.get("text") or "дрон не відповідає — увімкніть дрон і камеру"),
                }
            )
    for step in steps:
        step["title"] = STEP_TITLES[step["key"]]
    return steps
