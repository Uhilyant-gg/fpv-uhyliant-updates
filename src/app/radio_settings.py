"""The radio's own settings file (EdgeTX, RADIO/radio.yml): USB-VCP = LUA and the global function that runs our script.

Owner, 2026-12-28: the station may change this file itself, with a full checked copy first and one button that puts
everything back. The danger is real: a file the radio does not accept costs the calibration of the sticks and the switches.
So the file is never made anew: its own bytes stay, only these lines change (all read in EdgeTX's source and tried with
its real reader, docs/notes/control-fc.md):

- ``manuallyEdited: 0`` -> ``1``. The radio then takes a file whose checksum line does not fit, clears the mark and writes
  the file again with a right checksum. The old checksum line stays: a right one together with the mark is a fault of
  EdgeTX before 2.11.9 / 2.12.6, so an old number that happens to fit the new content = nothing is changed;
- ``customFn``: one new element in a free slot. A slot in use is never touched;
- ``serialPort`` / ``VCP``: ``LUA``, only where it was ``NONE`` or ``CLI`` (what the radio itself sets).

Anything not known exactly = nothing is changed and the pilot gets the manual steps with the reason.

A cable pulled at any point: the new file gets its name only when it is whole on the card, and the radio's own spare
(``radio_new.yml``, read by the radio when radio.yml is not good) is the pilot's file as it was.

No Qt here: this runs in the worker's thread of ``radio_setup``.
"""

from __future__ import annotations

import binascii
import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

# Checked one by one: the same lines, order, checksum and spare file in each. x.y.0 is out: a test build says the same.
VERSIONS = {f"2.11.{n}" for n in range(4, 10)} | {f"2.12.{n}" for n in range(1, 7)}
# The radios whose firmware has USB-VCP at all. Without it (X7, X9, X-Lite, T8, T12, TX12, Commando 8) nothing would help.
BOARDS = set(
    "boxer bumblebee c14 el18 f16 gx10 gx12 gx15 h17 lr3pro mt12 nb4p nv14 pa01 pl18 pl18ev pl18u pocket st16 t12max t14 "
    "t15 t15h7 t15pro t16 t18 t18h7 t20 t20v2 t22 tlite tlitef4 tpro tpros tprov2 tx12mk2 tx15 tx16s tx16smk3 v12 v14 "
    "v14lcd v15 v16 x10 x10express x12s zorro".split()
)
SLOTS = 64
SCRIPT_NAME = b"uhpult"
OURS = (b'swtch: "ON"', b"func: PLAY_SCRIPT", b'def: "uhpult,1,On"')
STICKS = (b"LH", b"LV", b"RV", b"RH", b"ST", b"TH")
NOT_CALIBRATED = (b"mid: 1023", b"spanNeg: 1008", b"spanPos: 1008")
FREE_MODES = (b"NONE", b"CLI")
FILE, SPARE, REFUSED = "radio.yml", "radio_new.yml", "radio_error.yml"
TEMP, SPARE_TEMP = "uhradio.tmp", "uhspare.tmp"
MAX_FILE = 1 << 17
MAX_COPY = 64 << 20  # RADIO and MODELS together: text files, usually under 2 MB
ROOM = 1 << 17  # on the card besides the two new files

RETURNED = "налаштування пульта повернуто, як було"
UNKNOWN = "файл налаштувань пульта не такий, як станція знає"


class Unknown(ValueError):
    """The file is not one the station may change; the text says why (in the pilot's words)."""


class Unsure(OSError):
    """The new file got its name, but reading it back failed: it may be there, whole."""


class Stopped(OSError):
    """The station quits, or the settings changed meanwhile: nothing was changed."""


@dataclass(frozen=True)
class Edit:
    data: bytes  # the new file
    slot: int | None  # the function's slot; None = the pilot has the function already
    mode: str | None  # USB-VCP as it was; None = no such lines


def _checksum(lines: list[bytes]) -> int:
    return binascii.crc_hqx(b"\r\n".join(lines[1:]), 0xFFFF)


def _value(lines: list[bytes], key: bytes) -> bytes:
    found = [line for line in lines if line.startswith(key + b":")]
    if len(found) != 1:
        raise Unknown(UNKNOWN)
    return found[0][len(key) + 1 :].strip()


def _block(lines: list[bytes], key: bytes) -> tuple[int, int] | None:
    """From the key's line to the next key's; None = the file has no such key (the radio leaves empty ones out)."""
    heads = [i for i, line in enumerate(lines) if line.startswith(key + b":")]
    if not heads:
        return None
    if len(heads) != 1 or lines[heads[0]].rstrip() != key + b":":
        raise Unknown(UNKNOWN)
    end = heads[0] + 1
    while end < len(lines) and lines[end].startswith(b"   "):
        end += 1
    return heads[0], end


def _elements(lines: list[bytes], block) -> list[tuple[bytes, int, int]]:
    """The block's elements: name, from, to."""
    found: list[tuple[bytes, int, int]] = []
    if block is None:
        return found
    for i in range(block[0] + 1, block[1]):
        head = re.fullmatch(rb"   (\w+): ?", lines[i])
        if head:
            found.append((head[1], i, i + 1))
        elif found and re.fullmatch(rb"      \w+: ?.*", lines[i]):
            found[-1] = (*found[-1][:2], i + 1)
        else:
            raise Unknown(UNKNOWN)
    if len({name for name, _, _ in found}) != len(found):
        raise Unknown(UNKNOWN)
    return found


def _functions(lines) -> list[tuple[int, int, int]]:
    found = []
    for name, start, end in _elements(lines, _block(lines, b"customFn")):
        if not name.isdigit() or int(name) >= SLOTS or (found and int(name) <= found[-1][0]):
            raise Unknown(UNKNOWN)
        found.append((int(name), start, end))
    return found


def _ports(lines) -> dict[bytes, tuple[int, int, bytes, int]]:
    """Each serial port: its lines, its mode and the mode's line."""
    found = {}
    for name, start, end in _elements(lines, _block(lines, b"serialPort")):
        modes = [i for i in range(start + 1, end) if lines[i].startswith(b"      mode:")]
        if len(modes) != 1:
            raise Unknown(UNKNOWN)
        found[name] = (start, end, lines[modes[0]].split(b":", 1)[1].strip(), modes[0])
    return found


def _is_ours(lines, start, end) -> bool:
    return tuple(line.strip() for line in lines[start + 1 : end]) == OURS


def parse(data: bytes) -> list[bytes]:
    """The lines of a radio.yml the radio wrote itself; Unknown for every other file."""
    if not 200 < len(data) <= MAX_FILE or b"\0" in data or not data.endswith(b"\r\n"):
        raise Unknown(UNKNOWN)
    lines = data.split(b"\r\n")
    if any(b"\r" in line or b"\n" in line for line in lines) or b"" in lines[:-1]:
        raise Unknown(UNKNOWN)
    head = re.fullmatch(rb"checksum: ([1-9]\d{0,4})", lines[0])
    if head is None or int(head[1]) != _checksum(lines) or lines[1] != b"manuallyEdited: 0":
        raise Unknown(UNKNOWN)
    version, board = _value(lines, b"semver").decode("ascii", "replace"), board_of(data)
    if version not in VERSIONS:
        raise Unknown(f"версію EdgeTX {version[:16]} станція ще не перевіряла")
    if board not in BOARDS:
        raise Unknown(f"для пульта {board[:16]} станція цього не вміє")
    if _value(lines, b"radioGFDisabled") != b"0":
        raise Unknown("на пульті вимкнено «Global Functions»")
    return lines


def board_of(data: bytes) -> str:
    found = re.findall(rb"^board: ?([\w+]+)\r?$", data, re.M)
    return found[0].decode("ascii") if len(found) == 1 else ""


def calibration_of(data: bytes) -> str:
    """The sticks' calibration, shortened: it tells two radios with one copied card apart."""
    lines = data.split(b"\r\n")
    try:
        block = _block(lines, b"calib")
    except Unknown:
        block = None
    return hashlib.sha256(b"\n".join(lines[slice(*block)])).hexdigest()[:16] if block else ""


def _never_calibrated(data: bytes) -> bool:
    """Every stick as EdgeTX sets it when it begins with empty settings (adcCalibDefaults)."""
    lines = parse(data)
    start, end = _block(lines, b"calib") or (0, 0)
    # Read by name: the places a radio has no input for stand in this block without one («   :»).
    sticks = [i for i in range(start, end) if lines[i].strip().rstrip(b":") in STICKS]
    return bool(sticks) and all(tuple(line.strip() for line in lines[i + 1 : i + 4]) == NOT_CALIBRATED for i in sticks)


def _mark(lines: list[bytes]) -> bytes:
    """The changed file: the mark is set, the old checksum line stays."""
    lines[1] = b"manuallyEdited: 1"
    if int(lines[0].split(b":")[1]) == _checksum(
        lines
    ):  # one in 65536: the mark and a right checksum are a fault there
        raise Unknown("контрольна сума випадково збіглася")
    return b"\r\n".join(lines)


def _after(lines, *keys) -> int:
    """Where a missing block belongs: after the last of these keys (the radio's own order)."""
    if sum(line.startswith(b"varioRepeat:") for line in lines) != 1:
        raise Unknown(UNKNOWN)
    end = 0
    for i, line in enumerate(lines):
        if line.startswith(b"varioRepeat:") or any(line.startswith(key + b":") for key in keys):
            end = i + 1
            while lines[end].startswith(b"   "):
                end += 1
    return end


def plan(data: bytes) -> Edit | None:
    """The changed file; None = the radio has both settings already. Unknown = hands off, and why."""
    lines = parse(data)
    ports, functions = _ports(lines), _functions(lines)
    mode = ports[b"VCP"][2] if b"VCP" in ports else None
    if mode not in (None, b"LUA", *FREE_MODES):
        raise Unknown("USB-VCP на пульті зайнято іншим")
    if any(port[2] == b"LUA" for name, port in ports.items() if name != b"VCP"):
        raise Unknown("«LUA» на пульті вже вибрано для іншого порту")
    scripts = [
        tuple(line.strip() for line in lines[start + 1 : end])
        for _, start, end in functions
        if any(b'"' + SCRIPT_NAME + b"," in line for line in lines[start + 1 : end])
    ]
    running = OURS in scripts  # on a switch of the pilot's it would stop with that switch
    if scripts and not running:
        raise Unknown("функція uhpult на пульті вже є, але вимкнена або інша")
    if running and mode == b"LUA":
        return None
    slot = None
    # From the end of the file to its beginning: the places found above stay right.
    if mode is not None and mode != b"LUA":
        at = ports[b"VCP"][3]
        lines[at] = lines[at].replace(b"mode: " + mode, b"mode: LUA")
    elif mode is None:
        new = [b"   VCP:", b"      mode: LUA", b"      power: 0"]
        block = _block(lines, b"serialPort")
        if block:
            lines[block[1] : block[1]] = new
        else:
            at = _after(lines, b"customFn", b"auxSerialMode", b"aux2SerialMode")
            lines[at:at] = [b"serialPort: ", *new]
    if not running:
        used = {index for index, _, _ in functions}
        slot = next((n for n in range(SLOTS) if n not in used), None)
        if slot is None:
            raise Unknown("на пульті немає вільної функції в «Global Functions»")
        new = [b"   %d:" % slot, *(b"      " + line for line in OURS)]
        block = _block(lines, b"customFn")
        if block:
            at = next((start for index, start, _ in functions if index > slot), block[1])
            lines[at:at] = new
        else:
            at = _after(lines)
            lines[at:at] = [b"customFn: ", *new]
    return Edit(_mark(lines), slot, mode.decode() if mode is not None else None)


def take_back(data: bytes, slot: int | None, mode: str | None) -> bytes | None:
    """The file as it is NOW without the station's changes: whatever else the pilot changed since stays. None = nothing
    of ours is there any more."""
    lines = parse(data)
    changed = False
    ports = _ports(lines)
    functions = _functions(lines)
    ours = next((f for f in functions if f[0] == slot and _is_ours(lines, *f[1:])), None)
    if mode != "LUA" and b"VCP" in ports and ports[b"VCP"][2] == b"LUA":
        start, end, _, at = ports[b"VCP"]
        if mode is not None:
            lines[at] = lines[at].replace(b"mode: LUA", b"mode: " + mode.encode())
        else:
            lines[start - (1 if len(ports) == 1 else 0) : end] = []
        changed = True
    if ours:
        lines[ours[1] - (1 if len(functions) == 1 else 0) : ours[2]] = []
        changed = True
    return _mark(lines) if changed else None


# ── Files ──


def _write_through(path: Path, data: bytes) -> None:
    with open(path, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _put(folder: Path, temp: str, name: str, data: bytes, drive, last_look=lambda: None) -> None:
    """The whole file is on the card and read back BEFORE it gets its name."""
    fresh = folder / temp
    try:
        _write_through(fresh, data)
        if drive.read(fresh) != data:
            raise OSError("the settings read back are not the ones written")
        last_look()
        os.replace(fresh, folder / name)
    except OSError:
        try:
            fresh.unlink()
        except OSError:
            pass
        raise


def replace_settings(card: Path, old: bytes, new: bytes, spare: bytes, drive, stopping=lambda: False) -> None:
    """``radio.yml``: old -> new. Until the last step the old file is untouched. ``spare``: what the radio takes if the
    cable goes while the name changes hands. Always a file the radio wrote itself, never one with our mark: EdgeTX before
    2.11.9 / 2.12.6 takes such a spare, saves it with a wrong checksum and begins with empty settings the next time."""
    folder = card / "RADIO"

    def still_the_same():
        if stopping() or drive.read(folder / FILE) != old:
            raise Stopped("the settings changed meanwhile, or the station quits")

    _put(folder, SPARE_TEMP, SPARE, spare, drive, still_the_same)
    _put(folder, TEMP, FILE, new, drive, still_the_same)
    try:
        good = drive.read(folder / FILE) == new
    except OSError as error:
        raise Unsure("the card went away after the settings had got their name") from error
    if not good:
        raise Unsure("the settings on the card are not the ones written")


def _files(card: Path) -> list[Path]:
    found = []
    for top in ("RADIO", "MODELS"):
        for folder, _, names in os.walk(card / top, onerror=_raise):
            found += [Path(folder, name).relative_to(card) for name in names]
    return sorted(found)


def _raise(error):
    raise error


def copy_all(card: Path, to: Path, stopping=lambda: False) -> None:
    """RADIO and MODELS onto the PC, each file read twice from the card and once from the copy: all the same, or OSError."""
    files = _files(card)
    if sum((card / name).stat().st_size for name in files) > MAX_COPY:
        raise Unknown("на картці пульта завеликі папки RADIO і MODELS")
    for name in files:
        if stopping():
            raise Stopped("the station quits")
        data = (card / name).read_bytes()
        (to / name).parent.mkdir(parents=True, exist_ok=True)
        _write_through(to / name, data)
        if (to / name).read_bytes() != data or (card / name).read_bytes() != data:
            raise OSError(f"the copy of {name} is not the same")
    if _files(card) != files:
        raise OSError("the card changed during the copying")


class Store:
    """What the station did to which radio, and the copies. A folder per change: ``record.json``, ``before.yml``,
    ``after.yml`` and ``card/`` (RADIO and MODELS as they were)."""

    def __init__(self, base: Path, clock=time.time):
        self.base, self._clock = Path(base), clock

    def find(self, serial: str, data: bytes) -> dict | None:
        """The newest record of this radio. Cards copied from one another have one number: then the calibration decides."""
        mine = []
        for path in sorted(self.base.glob("*/record.json")) if self.base.is_dir() else []:
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                record["before"] = (path.parent / "before.yml").read_bytes()
                record["after"] = (path.parent / "after.yml").read_bytes()
                record["back"] = _read(path.parent / "back.yml")
                record["state"], record["slot"], record["mode"], record["calib"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if record.get("serial") == serial and board_of(record["before"]) == board_of(data):
                mine.append({**record, "folder": path.parent})
        if len({record["calib"] for record in mine}) > 1:
            here = calibration_of(data)
            mine = [r for r in mine if r["calib"] == here] or [r for r in mine if data in (r["after"], r["before"])]
        return mine[-1] if mine else None

    def begin(self, card: Path, serial: str, before: bytes, edit: Edit, stopping) -> dict:
        """The checked copy and the record, both on the disk before the card is touched."""
        name = f"{board_of(before)}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(self._clock()))}"
        number = 1 + max((int(p.name[:5]) for p in self.base.glob("?????-*") if p.name[:5].isdigit()), default=0)
        folder = self.base / f"{number:05d}-{name}"
        folder.mkdir(parents=True)
        try:
            copy_all(card, folder / "card", stopping)
            if (folder / "card" / "RADIO" / FILE).read_bytes() != before:
                raise Stopped("the settings changed meanwhile")
            _write_through(folder / "before.yml", before)
            _write_through(folder / "after.yml", edit.data)
            record = {
                "serial": serial,
                "slot": edit.slot,
                "mode": edit.mode,
                "calib": calibration_of(before),
                "folder": folder,
            }
            self.set_state(record, "prepared")
        except (OSError, Unknown):
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return {**record, "before": before, "after": edit.data, "back": b""}

    def set_state(self, record: dict, state: str) -> None:
        record["state"] = state
        kept = {key: record[key] for key in ("serial", "slot", "mode", "calib", "state")}
        fresh = record["folder"] / "record.new"
        _write_through(fresh, json.dumps(kept, ensure_ascii=False).encode())
        os.replace(fresh, record["folder"] / "record.json")


# ── One visit ──


@dataclass(frozen=True)
class Settings:
    """How the radio's settings are. ``state``: "ready" (USB-VCP and the function are there), "manual" (the pilot does it,
    ``why``), "failed" (the card did not take it: tried again), "back" (put back as it was), "" (not known)."""

    state: str = ""
    why: str = ""
    wrote: bool = False
    ejected: bool = False
    undo: str = ""  # the change that can be put back (its folder's name); "" = there is nothing of ours
    unsure: bool = False  # failed after the new file had got its name


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""


def _refused(card: Path, record: dict) -> bool:
    """The radio did not accept our file: it sets such a file aside under this name."""
    return _read(card / "RADIO" / REFUSED) == record["after"]


def _back(card: Path, data: bytes, record: dict | None) -> bytes | None:
    """The file that puts everything back on this radio; None = there is nothing of ours. Unknown = by hand."""
    if record is None or record["state"] == "undone" or data == record["back"]:
        return None
    if data == record["after"]:
        return record["before"]  # the radio has not read it yet: exactly the pilot's file
    if data == record["before"]:
        return None
    if _refused(card, record):
        # Refused, and the spare did not help either: the radio began with empty settings. The pilot's file returns, but
        # only while the sticks are not calibrated: the refused file stays on the card for good, and whatever the pilot
        # has set since is worth more than the old file.
        return record["before"] if _never_calibrated(data) and calibration_of(data) != record["calib"] else None
    return take_back(data, record["slot"], record["mode"])


def _room(card: Path, size: int, drive) -> None:
    if drive.free(card) < 2 * size + ROOM:
        raise Unknown("на картці пульта мало місця")


def visit(card: Path, store: Store, drive, may_write=True, stopping=lambda: False, begun=lambda: None) -> Settings:
    """The radio is here as a drive: set up what is missing. OSError = the card did not take it."""
    serial = drive.serial(card)
    if not serial:
        return Settings("manual", "картку пульта не вдалося розпізнати")
    data = _read(card / "RADIO" / FILE)
    if not data:
        return Settings("manual", "на картці немає файла налаштувань пульта")
    record = store.find(serial, data)
    try:
        undo = record["folder"].name if _back(card, data, record) is not None else ""
        if record is not None and record["state"] == "undoing":  # cut short: what is on the card says how it ended
            store.set_state(record, "done" if undo else "undone")
    except Unknown:
        undo = ""
    if record is not None and record["state"] == "undone" and data == record["back"]:
        return Settings("manual", RETURNED)
    live = record is not None and record["state"] in ("prepared", "done")
    if live and data == record["after"]:
        if record["state"] == "prepared":
            store.set_state(record, "done")
        return Settings("ready", undo=record["folder"].name)
    try:
        edit = plan(data)
        if edit is None:
            if live and record["state"] == "prepared":
                store.set_state(record, "done")
            return Settings("ready", undo=undo)
        if live and _refused(card, record):
            return Settings("manual", "пульт не прийняв налаштування від станції", undo=undo)
        if record is not None and record["state"] in ("undone", "undoing"):
            return Settings("manual", RETURNED)
        if live and record["state"] == "done":
            if data == record["before"]:  # taken away on the radio, or the card lost them: not written again unasked
                return Settings("manual", "налаштувань від станції на пульті вже немає")
            return Settings("manual", "після станції ці налаштування змінили на пульті", undo=undo)
        _room(card, len(edit.data), drive)
        if not may_write or stopping():
            return Settings("failed", undo=undo)
        begun()
        earlier, record = record, store.begin(card, serial, data, edit, stopping)
        if live and earlier["state"] == "prepared":  # that try changed nothing: its copy would only take room
            shutil.rmtree(earlier["folder"], ignore_errors=True)
        replace_settings(card, data, edit.data, data, drive, stopping)
    except Unknown as reason:
        return Settings("manual", str(reason), undo=undo)
    store.set_state(record, "done")
    return Settings("ready", wrote=True, ejected=drive.eject(card), undo=record["folder"].name)


def put_back(card: Path, store: Store, drive, change: str, stopping=lambda: False) -> Settings:
    """The one undo button. ``change``: what ``visit`` offered to put back; another radio by now = nothing is done."""
    data = _read(card / "RADIO" / FILE)
    serial = drive.serial(card)
    record = store.find(serial, data) if serial else None
    if record is None or record["folder"].name != change:
        return Settings()
    try:
        old = _back(card, data, record)
        if old is not None:
            _room(card, len(old), drive)
    except Unknown as reason:
        return Settings("manual", str(reason))
    if old is None:
        store.set_state(record, "undone")
        return Settings("back")
    _write_through(record["folder"] / "before-undo.yml", data)
    _write_through(record["folder"] / "back.yml", old)
    store.set_state(record, "undoing")
    spare = old if old == record["before"] else data
    replace_settings(card, data, old, spare, drive, stopping)
    store.set_state(record, "undone")
    return Settings("back", wrote=True, ejected=drive.eject(card))
