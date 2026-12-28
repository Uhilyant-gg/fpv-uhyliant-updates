"""Local RC controller detection and live input acquisition.

Radios such as EdgeTX/OpenTX transmitters expose themselves to Windows as USB HID
joysticks. This module observes them through the WinMM joystick API (no extra
dependency) behind an injectable source, so tests and non-Windows hosts never
synthesize controller presence or channel values.

Evidence rules:
- a controller is only ``connected`` when the source returned a live input frame;
- identity is derived from observed vendor/product/name only, never from the
  joystick slot index, and identical devices are reported as ambiguous instead of
  guessed;
- every observation carries ``observedAt`` so consumers can reject stale input.
"""

from __future__ import annotations

import _thread
import math
import sys
import threading
import time
from typing import Any, Callable, Iterable, Mapping
from number_utils import finite_number as _finite_number

import job_faults
import thread_start

TRANSPORT_USB_HID = "usb-hid"
DEFAULT_MAX_AGE_SECONDS = 1.0
_MAX_CHANNELS = 32  # EdgeTX has 32 output channels; our script sends them all
_MAX_NAME_LENGTH = 64


class ControllerSourceUnavailable(RuntimeError):
    """The local controller input API cannot be used on this host."""


def _clean_name(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    printable = "".join(ch for ch in value if ch.isprintable()).strip()
    return printable[:_MAX_NAME_LENGTH]


def _hardware_key(raw: Mapping[str, Any]) -> str | None:
    vendor, product = raw.get("vendorId"), raw.get("productId")
    if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 0xFFFF for v in (vendor, product)):
        return None
    name = _clean_name(raw.get("name"))
    if not name:
        return None
    return f"{TRANSPORT_USB_HID}:{vendor:04x}:{product:04x}:{name}"


def _channels(raw: Mapping[str, Any]) -> list[int | float] | None:
    channels = raw.get("channels")
    if not isinstance(channels, (list, tuple)) or not 0 < len(channels) <= _MAX_CHANNELS:
        return None
    if any(not _finite_number(v) for v in channels):
        return None
    return list(channels)


def _sticks(value) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        out = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    return out if all(math.isfinite(v) for v in out) else None


def discover_controllers(source: Any, clock: Callable[[], float] | None = None) -> dict[str, Any]:
    """Return fresh observations for all locally visible controllers.

    The result is ``{"available": bool, "reasonCode": str, "controllers": [...]}``.
    A failing or missing source is ``available: False`` (unknown), never "no controller".
    """
    from controller_serial import radio_name

    clock = clock or time.monotonic
    if source is None:
        return {"available": False, "reasonCode": "controller-source-unavailable", "controllers": []}
    try:
        raw_devices = list(source.poll())
    except ControllerSourceUnavailable:
        return {"available": False, "reasonCode": "controller-source-unavailable", "controllers": []}
    except Exception:  # noqa: BLE001 - any API failure is unknown evidence, not absence
        return {"available": False, "reasonCode": "controller-source-failed", "controllers": []}
    observed_at = clock()

    keyed: dict[str, list[dict[str, Any]]] = {}
    unidentified: list[dict[str, Any]] = []
    for raw in raw_devices:
        if not isinstance(raw, Mapping):
            continue
        key = _hardware_key(raw)
        channels = _channels(raw)
        entry = {
            "name": _clean_name(raw.get("name")) or None,
            "transport": TRANSPORT_USB_HID,
            "connected": channels is not None,
            "channels": channels,
            "observedAt": observed_at,
            # "us": µs as the radio shows them (our script); else the joystick's raw scale.
            "unit": "us" if raw.get("unit") == "us" else "raw",
            "via": "script" if raw.get("via") == "script" else "joystick",
            # Our newer script: the four sticks (ail, ele, thr, rud, −1…1) to learn which channel each drives.
            "sticks": _sticks(raw.get("sticks")),
            # Which radio it is, said by the script (controller_serial.radio_name); None = not known.
            "radio": radio_name(raw.get("radio")),
        }
        if key is None:
            unidentified.append({**entry, "id": None, "reasonCode": "controller-identity-unavailable"})
        else:
            keyed.setdefault(key, []).append(entry)

    controllers: list[dict[str, Any]] = []
    for key in sorted(keyed):
        group = keyed[key]
        if len(group) == 1:
            reason = "controller-input-observed" if group[0]["connected"] else "controller-input-unavailable"
            controllers.append({**group[0], "id": key, "reasonCode": reason})
        else:
            for entry in group:
                controllers.append({**entry, "id": None, "reasonCode": "controller-identity-ambiguous"})
    controllers.extend(unidentified)
    return {"available": True, "reasonCode": "controller-source-observed", "controllers": controllers}


def is_fresh(observation: Mapping[str, Any] | None, now: float, max_age: float = DEFAULT_MAX_AGE_SECONDS) -> bool:
    if not isinstance(observation, Mapping):
        return False
    observed_at = observation.get("observedAt")
    if not _finite_number(observed_at):
        return False
    return 0 <= now - observed_at <= max_age


def select_controller(discovery: Mapping[str, Any], saved_ids: Iterable[str] = ()) -> dict[str, Any]:
    """Pick the single controller to use without guessing between candidates."""
    if not isinstance(discovery, Mapping) or discovery.get("available") is not True:
        reason = discovery.get("reasonCode") if isinstance(discovery, Mapping) else None
        return {"health": "unknown", "controller": None, "reasonCode": reason or "controller-source-unavailable"}
    controllers = [c for c in discovery.get("controllers", []) if isinstance(c, Mapping)]
    identified = [c for c in controllers if c.get("id")]
    if not controllers:
        return {"health": "unknown", "controller": None, "reasonCode": "controller-not-observed"}
    if not identified:
        reason = controllers[0].get("reasonCode") if len(controllers) == 1 else "controller-identity-ambiguous"
        return {"health": "attention", "controller": None, "reasonCode": reason or "controller-identity-unavailable"}
    if len(identified) == 1 and len(controllers) == 1:
        return {"health": "ready", "controller": dict(identified[0]), "reasonCode": "controller-selected"}
    saved = set(saved_ids)
    matches = [c for c in identified if c["id"] in saved]
    if len(matches) == 1:
        return {"health": "ready", "controller": dict(matches[0]), "reasonCode": "controller-selected-saved"}
    return {
        "health": "attention",
        "controller": None,
        "reasonCode": "controller-selection-required",
        "candidates": [c["id"] for c in identified],
    }


def _raw_input_joysticks():
    """Handles of the HID joysticks/gamepads Windows sees now (Raw Input: ~0.03 ms, no registry, nothing left
    open). ``None`` when Raw Input cannot be used."""
    import ctypes
    from ctypes import wintypes

    class RAWINPUTDEVICELIST(ctypes.Structure):
        _fields_ = [("hDevice", wintypes.HANDLE), ("dwType", wintypes.DWORD)]

    class RID_DEVICE_INFO_HID(ctypes.Structure):
        _fields_ = [
            ("dwVendorId", wintypes.DWORD),
            ("dwProductId", wintypes.DWORD),
            ("dwVersionNumber", wintypes.DWORD),
            ("usUsagePage", wintypes.USHORT),
            ("usUsage", wintypes.USHORT),
        ]

    class RID_DEVICE_INFO(ctypes.Structure):  # the union is as big as its keyboard part: 24 bytes
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("dwType", wintypes.DWORD),
            ("hid", RID_DEVICE_INFO_HID),
            ("_rest", ctypes.c_byte * 8),
        ]

    user32 = ctypes.WinDLL("user32")
    user32.GetRawInputDeviceList.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.UINT), wintypes.UINT]
    user32.GetRawInputDeviceList.restype = ctypes.c_int  # UINT, (UINT)-1 on failure
    user32.GetRawInputDeviceInfoW.argtypes = [
        wintypes.HANDLE,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.UINT),
    ]
    user32.GetRawInputDeviceInfoW.restype = ctypes.c_int
    count = wintypes.UINT(0)
    item = ctypes.sizeof(RAWINPUTDEVICELIST)
    if user32.GetRawInputDeviceList(None, ctypes.byref(count), item) != 0:
        return None
    room = count.value + 8
    devices = (RAWINPUTDEVICELIST * room)()
    count = wintypes.UINT(room)
    got = int(user32.GetRawInputDeviceList(devices, ctypes.byref(count), item))
    if got < 0 or got > room:
        return None
    found = set()
    for device in devices[:got]:
        if device.dwType != _RIM_TYPEHID:
            continue
        info = RID_DEVICE_INFO()
        info.cbSize = ctypes.sizeof(RID_DEVICE_INFO)
        size = wintypes.UINT(ctypes.sizeof(RID_DEVICE_INFO))
        if (
            int(user32.GetRawInputDeviceInfoW(device.hDevice, _RIDI_DEVICEINFO, ctypes.byref(info), ctypes.byref(size)))
            <= 0
        ):
            continue
        if info.hid.usUsagePage == 0x01 and info.hid.usUsage in _JOYSTICK_USAGES:
            found.add(int(device.hDevice or 0))
    return frozenset(found)


_RIM_TYPEHID = 2
_RIDI_DEVICEINFO = 0x2000000B
_JOYSTICK_USAGES = (0x04, 0x05, 0x08)  # joystick, gamepad, multi-axis controller

READ_S = 0.05  # 20×/s while someone reads the channels
IDLE_READ_S = 0.2  # a joystick is there but nobody reads it now: keep the last values fresh enough
WANTED_S = 1.5  # poll() within this long = someone reads the channels
PRESENCE_S = 2.0  # how often to look whether a joystick was plugged in or out
REPROBE_S = 30.0  # a joystick is there but WinMM shows none: look again this seldom
STALE_S = 0.3  # older values are no values (the same rule as the radio script's channels)


class WinMMJoystickSource:
    """Read USB HID joysticks through ``winmm.dll``; Windows only.

    Found on the owner's PC (2026-12-09, no joystick plugged in): ``joyGetPosEx`` and ``joyGetDevCapsW`` on an
    empty slot each take ~11 ms and leave ~5 registry keys open; at 20×/s that was 130 000 open handles in 30 min
    and a GUI thread stalled 9 ms each time. So WinMM is never asked while Windows has no joystick (Raw Input
    says so, every 2 s), the slots and the device's name are found once per plug-in, only the found slot is read,
    and all of it runs in its own thread: ``poll()`` only hands over the last values.
    """

    _JOY_RETURNALL = 0x000000FF
    _JOYERR_NOERROR = 0

    def __init__(self, dll: Any = None, present: Callable[[], Any] | None = None, clock=None, threaded=True):
        if dll is None:
            if sys.platform != "win32":
                raise ControllerSourceUnavailable("winmm-unavailable")
            import ctypes

            dll = ctypes.WinDLL("winmm")
            if present is None:
                present = _raw_input_joysticks
        self._dll = dll
        self._present = present
        self._clock = clock or time.monotonic
        self._structs = self._build_structs()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._threaded = threaded
        self._begun = False
        self._wanted_at = None
        self._snapshot: tuple[float, list[dict[str, Any]]] | None = None
        self._seen = None  # the joystick handles Raw Input gave last time
        self._slots: dict[int, dict[str, Any]] | None = None  # slot → vendor/product/name/axes, None = look again
        self._next_presence = 0.0
        self._probed_at = None

    @staticmethod
    def _build_structs():
        import ctypes
        from ctypes import wintypes

        class JOYCAPSW(ctypes.Structure):
            _fields_ = [
                ("wMid", wintypes.WORD),
                ("wPid", wintypes.WORD),
                ("szPname", wintypes.WCHAR * 32),
                ("wXmin", wintypes.UINT),
                ("wXmax", wintypes.UINT),
                ("wYmin", wintypes.UINT),
                ("wYmax", wintypes.UINT),
                ("wZmin", wintypes.UINT),
                ("wZmax", wintypes.UINT),
                ("wNumButtons", wintypes.UINT),
                ("wPeriodMin", wintypes.UINT),
                ("wPeriodMax", wintypes.UINT),
                ("wRmin", wintypes.UINT),
                ("wRmax", wintypes.UINT),
                ("wUmin", wintypes.UINT),
                ("wUmax", wintypes.UINT),
                ("wVmin", wintypes.UINT),
                ("wVmax", wintypes.UINT),
                ("wCaps", wintypes.UINT),
                ("wMaxAxes", wintypes.UINT),
                ("wNumAxes", wintypes.UINT),
                ("wMaxButtons", wintypes.UINT),
                ("szRegKey", wintypes.WCHAR * 32),
                ("szOEMVxD", wintypes.WCHAR * 260),
            ]

        class JOYINFOEX(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("dwXpos", wintypes.DWORD),
                ("dwYpos", wintypes.DWORD),
                ("dwZpos", wintypes.DWORD),
                ("dwRpos", wintypes.DWORD),
                ("dwUpos", wintypes.DWORD),
                ("dwVpos", wintypes.DWORD),
                ("dwButtons", wintypes.DWORD),
                ("dwButtonNumber", wintypes.DWORD),
                ("dwPOV", wintypes.DWORD),
                ("dwReserved1", wintypes.DWORD),
                ("dwReserved2", wintypes.DWORD),
            ]

        return JOYCAPSW, JOYINFOEX

    # -- WinMM (only from step()) -------------------------------------------------------
    def _read(self, index):
        import ctypes

        _, JOYINFOEX = self._structs
        info = JOYINFOEX()
        info.dwSize = ctypes.sizeof(JOYINFOEX)
        info.dwFlags = self._JOY_RETURNALL
        if self._dll.joyGetPosEx(index, ctypes.byref(info)) != self._JOYERR_NOERROR:
            return None
        return [info.dwXpos, info.dwYpos, info.dwZpos, info.dwRpos, info.dwUpos, info.dwVpos]

    def _probe(self):
        """Which slots hold a joystick, with its name and axis count (read once per plug-in)."""
        import ctypes

        JOYCAPSW, _ = self._structs
        slots = {}
        for index in range(int(self._dll.joyGetNumDevs())):
            if self._read(index) is None:
                continue  # empty slot or unplugged device: no evidence, no entry
            caps = JOYCAPSW()
            if self._dll.joyGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(JOYCAPSW)) != self._JOYERR_NOERROR:
                continue
            slots[index] = {
                "vendorId": int(caps.wMid),
                "productId": int(caps.wPid),
                "name": caps.szPname,
                "axes": max(0, min(int(caps.wNumAxes), 6)),
            }
        return slots

    def _look_for_joysticks(self, now):
        if now < self._next_presence:
            return
        self._next_presence = now + PRESENCE_S
        try:
            seen = self._present() if self._present is not None else None
        except Exception:  # noqa: BLE001 - Raw Input failed: treat as "cannot tell"
            seen = None
        if seen is not None:
            seen = frozenset(seen)
            if not seen:
                self._seen, self._slots, self._probed_at = seen, {}, None
                return
            if seen != self._seen:
                self._seen, self._slots = seen, None  # plugged in, out or another one: find the slots again
                return
        if self._slots == {} and (self._probed_at is None or now - self._probed_at >= REPROBE_S):
            self._slots = None  # Windows has a joystick but WinMM showed none (or Raw Input is unknown)

    def step(self, now=None):
        """One look: whether a joystick is there (every 2 s, no WinMM), its slots once, then its axes."""
        now = self._clock() if now is None else now
        self._look_for_joysticks(now)
        if self._slots is None:
            self._slots, self._probed_at = self._probe(), now
        devices = []
        for index, caps in list(self._slots.items()):
            axes = self._read(index)
            if axes is None:
                self._slots.pop(index, None)  # unplugged: found again when it is back
                continue
            devices.append(
                {
                    "vendorId": caps["vendorId"],
                    "productId": caps["productId"],
                    "name": caps["name"],
                    "channels": [int(v) for v in axes[: caps["axes"]]],
                }
            )
        with self._lock:
            self._snapshot = (now, devices)

    def _wanted(self, now):
        with self._lock:
            return self._wanted_at is not None and now - self._wanted_at <= WANTED_S

    def _run(self):
        while not self._stop.is_set():
            try:
                self.step()
            except Exception:  # noqa: BLE001 - a WinMM failure must not end the reader
                with self._lock:
                    self._snapshot = None
                self._slots, self._probed_at = {}, self._clock()  # looked at again on a plug-in or in 30 s
            now = self._clock()
            if self._slots:
                pause = READ_S if self._wanted(now) else IDLE_READ_S
            else:
                pause = max(0.05, self._next_presence - now)
            self._wake.wait(pause)
            self._wake.clear()

    def stop(self):
        self._stop.set()
        self._wake.set()

    # -- the station's side -------------------------------------------------------------
    def begin(self):
        """The reader's thread, begun at the station's start. ``poll()`` is called by the thread the drone's controls come
        through, so nothing here waits: ``Thread.start()`` waits until the new thread runs (up to 5.24 s, 2026-12-28)."""
        try:
            _thread.start_new_thread(self._run, ())
            self._begun = True
        except thread_start.NO_THREAD as error:  # no memory for a thread now: the next poll() tries again
            job_faults.note("joystick", error)

    def poll(self) -> list[dict[str, Any]]:
        """The joysticks' last values (never older than 0.3 s); never waits for WinMM."""
        now = self._clock()
        with self._lock:
            idle = self._wanted_at is None or now - self._wanted_at > WANTED_S
            self._wanted_at = now
            snapshot = self._snapshot
        if self._threaded:
            if not self._begun:
                self.begin()
            elif idle:
                self._wake.set()  # read at 20×/s from now on
        else:
            self.step(now)
            with self._lock:
                snapshot = self._snapshot
        if snapshot is None or now - snapshot[0] > STALE_S:
            return []
        return [dict(d, channels=list(d["channels"])) for d in snapshot[1]]


RADIO_EVERY_S = 0.01  # the radio thread looks for new frames this often while someone reads them (script: ~30 ms)
RADIO_IDLE_S = 0.2  # nobody reads: the thread only waits


class ThreadedSource:
    """The radio read in its own «radio» thread; ``poll()`` and ``latest()`` only hand over its last look.

    Bench 2026-12-10 (2.1.15): the screen's thread read the radio itself (and listed/opened its USB port there);
    the screen stood 0.5 s and the drone's controls stood with it (ctrlAge 983 ms). Now nothing here waits: the
    camera agent's own control thread takes the channels with ``latest()`` too, so a busy screen never delays them.
    """

    def __init__(self, inner, clock=None, threaded=True):
        self._inner = inner
        self._clock = clock or time.monotonic
        self._threaded = threaded
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._wanted_at = None
        self._snapshot: tuple[float, list] | None = None

    def _look(self):
        try:
            devices = list(self._inner.poll())
        except Exception:  # noqa: BLE001 - a failing source is no radio, never a stopped thread
            devices = []
        with self._lock:
            self._snapshot = (self._clock(), devices)

    def _run(self):
        while not self._stop.is_set():
            now = self._clock()
            with self._lock:
                wanted = self._wanted_at is not None and now - self._wanted_at <= WANTED_S
            if wanted:
                self._look()
            self._wake.wait(RADIO_EVERY_S if wanted else RADIO_IDLE_S)
            self._wake.clear()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def latest(self) -> tuple[float | None, list]:
        """(when the radio thread looked, what it saw); any thread, never waits. Asking keeps the thread reading."""
        now = self._clock()
        with self._lock:
            idle = self._wanted_at is None or now - self._wanted_at > WANTED_S
            self._wanted_at = now
            snapshot = self._snapshot
        if not self._threaded:
            self._look()
            with self._lock:
                snapshot = self._snapshot
        elif self._thread is None:
            with self._lock:
                start = self._thread is None
                if start:
                    self._thread = threading.Thread(target=self._run, name="radio", daemon=True)
            if start:
                thread_start.start(self._thread)
        elif idle:
            self._wake.set()
        if snapshot is None:
            return None, []
        return snapshot[0], [dict(d) for d in snapshot[1]]

    def poll(self) -> list[dict[str, Any]]:
        at, devices = self.latest()
        if at is None or self._clock() - at > STALE_S:
            return []
        return devices

    def recheck(self):
        """«Перевірити пульт»: the reader forgets its pauses; the radio thread looks at once."""
        again = getattr(self._inner, "recheck", None)
        if callable(again):
            again()
        self._wake.set()

    def setWatched(self, on):  # noqa: N802
        """«Пульт» or the instructions are open (controller_serial.RadioSerialSource.setWatched); never waits."""
        tell = getattr(self._inner, "setWatched", None)
        if callable(tell):
            tell(on)

    def stopListing(self):  # noqa: N802
        """The station quits: the look at the other USB ports ends; the radio is read on (never waits)."""
        stop = getattr(self._inner, "stopListing", None)
        if callable(stop):
            stop()

    def diagnosis(self) -> dict[str, Any] | None:
        """Where the radio's USB port is lost (controller_serial.RadioSerialSource.diagnosis); never waits."""
        find = getattr(self._inner, "diagnosis", None)
        if not callable(find):
            return None
        try:
            return find()
        except Exception:  # noqa: BLE001
            return None


def default_source() -> Any:
    """Our radio script over USB serial first (every channel as the radio has it), else the radio as a
    Windows joystick (6 axes); ``None`` when neither can be used."""
    from controller_serial import CombinedSource, MissingSerialModule, RadioSerialSource

    try:
        joystick = WinMMJoystickSource()
        joystick.begin()  # here, not at the first poll(): that is the thread the drone's controls come through
    except (ControllerSourceUnavailable, OSError):
        joystick = None
    try:
        import serial as _pyserial  # noqa: F401

        radio = RadioSerialSource()
    except ImportError:
        # Not silent (2.1.31): the radio's port is still found and the card says this copy cannot read it.
        radio = MissingSerialModule()
    return ThreadedSource(CombinedSource(radio, joystick))
