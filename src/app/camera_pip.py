"""The USB camera of the drone's camera as its second camera, «Камера 2 · USB» (owner 2026-12-16).

Any UVC USB video device plugged into the drone's camera (an analogue grabber with a thermal or a day camera behind
it, a digital USB thermal core, a USB camera): the camera finds and names it itself (``devices`` in GET
/api/v1/pip, through our agent's encoder bridge) and sends it as a SECOND H.265 stream of its own (``stream=1``, the
video's port + 1; camera_thermal receives it). The station shows it as one more camera of that drone in the side
panel, «Камера 2 · USB» or its name with «· USB», with everything a camera window has (open, close, move, resize, full
screen, swap with the main video).

Owner decisions of 2026-12-16:

- «видали з прошивки камери накладення відео юсб камери одним потоком»: no picture-in-picture composed on the camera
  any more (no corner, size, swap or «Показ»; no 30-fps cap). The second stream cannot be set up = the camera says
  why and the station shows «не надсилає» with the reason; nothing is composed instead. A camera whose older firmware
  still composes it (``active``) is told ``enabled=0`` once on connect.
- «якщо значок не зелений, то потік камера не надсилає … це для збереження трафіку»: the camera sends the USB stream
  only while its window is open in flight. Closed window, «Вийти» or another camera flown = ``hold=1`` (it stops
  reading, encoding and sending; the device and every setting stay), opened in flight = ``hold=0``. The tile is green
  only while the camera sends.
- «в налаштуваннях камери юсб те ж саме що і в основній камері»: its ⚙ is the same «Картинка» window as the main
  camera's, with what applies to it (the preset Авто/Мінімум/Баланс/Максимум, its name, «Антитуман»); the device is
  picked by itself (the first one the camera can use), another one only when several are plugged in.

NOT verified on the real SSC30KQ (test day: the camera's CPU, UVC cameras and capture cards).
"""

from __future__ import annotations

import math
import threading
import time
import urllib.parse
from pathlib import Path

import encoder_access
import json_store
from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

PATH = "/api/v1/pip"
POLL_MS = 3000
# Camera 2 of the drone being flown is expected and its picture is not here (power-on, a restart, an outage): looked at
# this often, for HURRY_S at most (owner 2026-12-24: both cameras back as fast as possible).
HURRY_MS = 1000
HURRY_S = 60.0
RESEND_S = 2.0  # a choice the camera did not answer goes again at the first look after this
NO_USB_S = 5.0  # no USB camera plugged in: asked again only this often (a camera that had one: at every look)
NO_PIP_S = 300.0  # a firmware without the USB camera (404) is asked again only after this
# Right after the camera (or its agent) starts, its bridge may answer 404 before it is up (bench 2.1.36 row 16: camera 2
# came back 5 min after an in-flight reboot): a 404 this soon is «not ready yet», asked again every PIP_RETRY_S.
PIP_BOOT_S = 60.0
PIP_RETRY_S = 1.0
# A 404 from a camera that started long ago (bench 2.1.50, proven by the flight's black box: the camera's video program
# was started anew, its first answer 9 s later was 404, and camera 2 was not asked for the next 301 s): asked again
# after these pauses, each ask costs the camera one local request; after the last one every NO_PIP_S as before. A good
# answer or a camera that is back starts the row anew.
PIP_RETRY_STEPS = (1.0, 1.0, 2.0, 2.0, 3.0, 6.0, 12.0, 24.0, 48.0, 96.0)
STATION_KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0")
SAVED_KEYS = ("preset", "dev")  # what the station keeps per camera and gives back
PRESETS = ("auto", "min", "bal", "max")
PRESET_TEXT = {"auto": "Авто", "min": "Мінімум", "bal": "Баланс", "max": "Максимум"}
# «Авто 2» (owner 2026-12-17): the station's own name; the camera gets «auto» with «Авто 2»'s limits.
AUTO2 = "auto2"
# Camera 2's steps (owner 2026-12-17: the station's one set, second_presets.py): «k<kbit/s>», any bitrate the station's
# step has. A firmware that says "anyKbps" (Uhiles 2.1.34) takes it as it is; one that only says "ladder" (fw#65) has
# the older seven (OLD_LADDER) and gets the nearest of them; one without the ladder the nearest of its own four.
LADDER = ("k100", "k200", "k300", "k600", "k1024", "k1946", "k3482", "k6144")  # the station's default steps
OLD_LADDER = ("k100", "k300", "k600", "k1200", "k2560", "k4096", "k6144")
STEP_KBPS = (64, 20000)


def _kbps(step: str) -> int:
    return int(step[1:]) if isinstance(step, str) and step[:1] == "k" and step[1:].isdigit() else 0


def valid_choice(preset) -> bool:
    """«auto», «auto2», the older four or a step «k<kbit/s>»."""
    return preset in PRESETS + (AUTO2,) or STEP_KBPS[0] <= _kbps(preset) <= STEP_KBPS[1]


def nearest_step(preset: str, steps) -> str:
    """A ladder step as a firmware with these steps takes it: the same, else the nearest (by ratio)."""
    kbps = _kbps(preset)
    names = [s for s in steps if _kbps(s)]
    if not kbps or not names or preset in names:
        return preset
    return min(names, key=lambda s: abs(math.log(_kbps(s) / kbps)))


def older_preset(preset: str) -> str:
    """A ladder step as a firmware without the ladder takes it: the nearest of «Мінімум / Баланс / Максимум»."""
    kbps = _kbps(preset)
    if not kbps:
        return "auto" if preset == AUTO2 else preset
    return "min" if kbps <= 300 else ("bal" if kbps <= 600 else "max")


KIND_TEXT = {"grabber": "Аналогова камера (граббер)", "thermal": "Тепловізор USB", "camera": "USB-камера"}
WHY_TEXT = {
    "mjpeg": "дає лише MJPG завеликого розміру",
    "h264": "дає лише H.264 — передати його як є камера не вміє",
    "format": "невідомий формат картинки",
}
# After the camera's restart its USB device may answer nothing until its port is started anew (bench 2.1.48, bug 2; the
# camera does it by itself, only while the drone is disarmed: uhusb).
USB_STUCK = "usb-stuck"
USB_STUCK_TEXT = "USB-камера не відповідає"
USB_STUCK_TODO = "Камера повертає її сама, поки дрон роззброєний. Якщо за хвилину не повернулась — вимкніть і ввімкніть живлення дрона."
# The camera tried all that reaches a USB device over its wires and gave up (firmware 2.1.50, uhusb «state=power»). A
# device with its own power (the owner's thermal camera: its own BEC) is not restarted by the camera's plug, so the
# true remedy is said, once and calmly, not «камера повертає її сама» for ever.
USB_POWER = "usb-power"
USB_POWER_TEXT = "USB-камера не відповідає"
USB_POWER_TODO = "Камера дрона спробувала все, що могла. Вимкніть і ввімкніть живлення USB-камери (або всього дрона)."
# Deaf in flight (owner 2026-12-23: «якщо пропаде в польоті, то потрібно відновлювати теж»): the camera resets the USB
# device's own port, a few times («usb-air»), then once a minute («usb-later»). Calm words, never an order to cut the
# power in flight, never red.
USB_AIR = "usb-air"
USB_AIR_TEXT = "USB-камера не відповідає · камера дрона пробує повернути її"
USB_AIR_TODO = "Камера дрона пробує повернути її сама. Основне відео й керування це не зачіпає."
USB_LATER = "usb-later"
USB_LATER_TEXT = "USB-камера не відповідає · повернеться після посадки або перезапуску її живлення"
USB_LATER_TODO = "Повернеться після посадки або після перезапуску її живлення. Основне відео й керування працюють."
USB_DEAF = {
    USB_STUCK: (USB_STUCK_TEXT, USB_STUCK_TODO),
    USB_POWER: (USB_POWER_TEXT, USB_POWER_TODO),
    USB_AIR: (USB_AIR_TEXT, USB_AIR_TODO),
    USB_LATER: (USB_LATER_TEXT, USB_LATER_TODO),
}
# Camera 2 of the flown drone is not there (owner 2026-12-23, bench 2.1.50: the flight bar said «Усе працює» and its
# button vanished without a word). The flight bar's ONE message, amber, never red: the main video flies the drone. Facts
# only, no order to the pilot.
LOST_GONE = "gone"  # the camera says no USB video device is plugged in
LOST_SILENT = "silent"  # the camera does not answer about its USB camera (its video program restarts)
LOST_TEXT = {
    USB_STUCK: "Камера 2 не відповідає · камера дрона пробує повернути її",
    USB_AIR: "Камера 2 не відповідає · камера дрона пробує повернути її",
    USB_LATER: "Камера 2 не відповідає · повернеться після посадки або перезапуску її живлення",
    USB_POWER: "Камера 2 не відповідає · повернеться після перезапуску її живлення",
    LOST_GONE: "Камеру 2 не видно · дрон не бачить її USB-плату",
    LOST_SILENT: "Камера 2: чекаю відповіді камери дрона",
}
# The same in its window and its button's hint, after «не надсилає: ».
LOST_WHY = {
    USB_STUCK: "USB-камера не відповідає, камера дрона пробує повернути її",
    USB_AIR: "USB-камера не відповідає, камера дрона пробує повернути її",
    USB_LATER: "USB-камера не відповідає, повернеться після посадки або перезапуску її живлення",
    USB_POWER: "USB-камера не відповідає, повернеться після перезапуску її живлення",
    LOST_GONE: "дрон не бачить її USB-плату",
    LOST_SILENT: "камера дрона ще не відповіла про неї",
}
LOST_SURE_S = 8.0  # «not seen» / «no answer» must hold this long (second_camera.SURE_S); a deaf device is said at once
USB_BOOT_S = 40.0  # a camera that started a moment ago may not have its USB devices up yet (second_camera.BOOT_S)
NAME_MAX = 24
CAMERA_LABEL = "Камера 2"  # the side panel's name when the device has none of its own
SILENT_S = 15.0  # the camera says it sends, nothing comes for this long: «не доходить» (no fallback)

# The camera's reason codes (uh_pip.c) → what the operator reads after «не надсилає: ».
PROBLEMS = {
    "format": "ця USB-камера дає лише {format}: потрібна камера або карта захоплення з форматом YUYV, NV12 чи MJPG",
    # one code, three cases (firmware 2.1.50): it may still be starting, or it is started and quiet (the camera keeps it
    # started and waits; it restarts a quiet stream itself only on the ground and never for a device that dies of it)
    "usb-stream": "USB-пристрій ще не дає картинки: камера чекає на неї",
    "encoder": "камера не змогла запустити кодування другого відео (пробує знову кожні 30 с)",
    "venc": "камера не змогла запустити кодування другого відео",
    "stream": "камера не змогла запустити друге відео",
    "memory": "камері не вистачило пам’яті для другого відео",
    "thread": "камера не змогла запустити друге відео",
    "mjpeg-bad": "USB-камера шле пошкоджені кадри, перевірте її кабель",
}
# A USB camera that gives only MJPG (owner 2026-12-22): the drone's camera decodes it itself since the firmware that
# tells what a device «offers»; an older one refuses it.
MJPG_OLD_FIRMWARE = "ця USB-камера дає лише MJPG: його вміє новіша прошивка камери, оновіть її"
MJPG_TOO_BIG = "ця USB-камера дає лише MJPG завеликого розміру"
# Since the firmware that says why camera 2 is slowed («slow» in its answer, owner 2026-12-24) it is never paused for the
# link or the processor: fewer frames, told as information. Only an overheated chip stops it. The «пауза» texts are what
# an older firmware really does.
HEAT_STOP = "зупинено — камера дрона перегрілась; повернеться саме, коли охолоне"
PAUSE_LINK = "пауза — слабкий канал, основне відео має перевагу; повернеться саме"
# Decoding takes the camera's processor: the main video, the controls and the chip's heat come first (uh_mjpeg_gov).
PAUSE_CAMERA = {
    "cpu": "пауза — процесор камери зайнятий основним відео; повернеться саме",
    "heat": "пауза — камера гаряча, основне відео має перевагу; повернеться саме",
}
FEWER_FRAMES = {
    "link": "кадрів менше: слабкий канал, основне відео має перевагу",
    "cpu": "кадрів менше: процесор камери береже основне відео",
    "heat": "кадрів менше: камера гаряча",
}


def clean(saved: dict) -> dict:
    """A stored camera's settings, only the valid ones (the old corner / size / «Показ» / on-off are dropped)."""
    out = {}
    if valid_choice(saved.get("preset")):
        out["preset"] = saved["preset"]
    if saved.get("key") in STATION_KEYS:
        out["key"] = saved["key"]  # the station's key of that preset («1»…«0»)
    if isinstance(saved.get("dev"), str) and dev_id_ok(saved["dev"]):
        out["dev"] = saved["dev"]
    names = saved.get("names")
    if isinstance(names, dict):
        names = {k: v.strip()[:NAME_MAX] for k, v in names.items() if dev_id_ok(k) and isinstance(v, str) and v.strip()}
        if names:
            out["names"] = names
    return out


def dev_id_ok(dev: str) -> bool:
    """A USB vendor:product id as the camera gives it ("534d:2109"), or "" (the first one it can use)."""
    if dev == "":
        return True
    head, _, tail = dev.partition(":")
    hexa = set("0123456789abcdef")
    return len(head) == 4 and len(tail) == 4 and set(head + tail) <= hexa


def device_name(dev: dict, names: dict | None = None) -> str:
    """What the pilot reads for a USB device: his own name for it, else its kind and the device's own name."""
    own = (names or {}).get(str(dev.get("id") or ""))
    if own:
        return own
    kind = str(dev.get("kind") or "")
    label = str(dev.get("name") or "").strip()
    if kind == "grabber":
        return KIND_TEXT["grabber"]
    if kind in KIND_TEXT:
        return f"{KIND_TEXT[kind]} ({label})" if label else KIND_TEXT[kind]
    return label or CAMERA_LABEL


def problem_text(state: dict) -> str:
    code = str(state.get("error") or "")
    if not code or code == "no-usb":
        return ""
    if code in USB_DEAF:
        return USB_DEAF[code][0]
    usb = state.get("usb") or {}
    if code == "format" and usb.get("format") == "MJPG":
        return MJPG_TOO_BIG if "offers" in state else MJPG_OLD_FIRMWARE
    return PROBLEMS.get(code, "друге відео не працює ({code})").format(format=usb.get("format") or "?", code=code)


def mjpg_state(state: dict | None) -> dict:
    """What the camera says about decoding an MJPG-only USB camera: {half, fps, ms, bad, why}; {} = not such a one."""
    found = (state or {}).get("mjpg")
    return found if isinstance(found, dict) else {}


def never_paused(state: dict | None) -> bool:
    """The firmware slows camera 2 for a weak link or a busy processor and stops it only when the chip overheats."""
    return "slow" in (state or {})


def slow_text(state: dict | None) -> str:
    """Why camera 2 has fewer frames now (information, no fault); "" = all of them."""
    state = state or {}
    why = state["slow"] if never_paused(state) else mjpg_state(state).get("why")
    return FEWER_FRAMES.get(str(why or ""), "")


def pause_text(state: dict) -> str:
    """Why the camera holds camera 2's stream: its chip is overheated; an older firmware: the link (its level 0), or
    its own processor and heat (MJPG only)."""
    if never_paused(state):
        return HEAT_STOP
    held = mjpg_state(state)
    if state.get("level") != 0 and held and not held.get("fps"):
        return PAUSE_CAMERA.get(str(held.get("why") or ""), PAUSE_CAMERA["cpu"])
    return PAUSE_LINK


def usb_text(usb: dict) -> str:
    parts = []
    if usb.get("width") and usb.get("height"):
        parts.append(f"{usb['width']}×{usb['height']}")
    if usb.get("fps"):
        parts.append(f"{usb['fps']} к/с")
    if usb.get("format"):
        parts.append(str(usb["format"]))
    return " · ".join(parts)


class CameraPip(QObject):
    changed = Signal()
    answered = Signal(str, object)  # camera id, what the camera said about its USB camera (second_camera)
    # camera id, the camera's state (or None), message, the keys that were sent (None = only a look)
    _got = Signal(str, object, str, object)

    def __init__(
        self, devices, connections, agent, store_path=None, run_async=True, poll_ms=POLL_MS, clock=time.monotonic
    ):
        super().__init__()
        self._clock = clock
        self._path = Path(store_path) if store_path else None
        self._saved: dict[str, dict] = {
            k: clean(v) for k, v in json_store.read_json_dict(self._path).items() if isinstance(v, dict) and clean(v)
        }
        self._synced: set[str] = set()  # cameras given their saved settings since they were heard again
        self._resend_at: dict[str, float] = {}  # camera -> its last choice had no answer: not again before this
        self._absent: dict[str, float] = {}
        self._up_at: dict[str, float] = {}  # camera -> when the station could reach its agent again (not before)
        self._reachable = ""  # the camera whose agent the last look reached
        self._asked_at = -1e9
        self._devices = devices
        self._connections = connections
        self._agent = agent
        self._run_async = run_async
        self._camera = ""
        self._state: dict | None = None
        self._busy = False
        self._polling = False
        self._misses = 0
        self._before: dict | None = None
        self._message = ""
        self.thermal = None  # camera_thermal.ThermalRuntime: receives the second stream
        self.auto_limits = None  # second_presets: mode → {minKbps, maxKbps} of camera 2's «Авто 1» / «Авто 2»
        # second_presets: (the station key kept for the camera, its kept preset) → the preset by the station's set now
        # (owner 2026-12-17: the station is the one source — a step edited while the camera was away goes on return)
        self.station_preset = None
        self._had_usb: set[str] = set()  # cameras seen with a USB device: another one may be plugged in any moment
        self._shown = False  # its window is open on the flight screen (extra_windows)
        self._flown = ""  # the camera flown at the last look (its flight's end holds its USB stream)
        self._composed_off: set[str] = set()  # older firmware told once to stop composing (enabled=0)
        self._refused: dict[str, int] = {}  # camera -> 404 answers in a row past its start (PIP_RETRY_STEPS)
        self.remembers = None  # second_camera.had: camera id -> this drone had a camera 2 (kept across restarts)
        self._lost = ""  # why the flown drone's camera 2 is not there, once it is sure (LOST_TEXT's key)
        self._lost_since = None  # since when it is not there
        self._got.connect(self._take)
        self._timer = QTimer(self)
        self._poll_ms = poll_ms
        self._waiting_since = None  # since when the flown drone's camera 2 is expected and shows nothing (HURRY_S)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.refresh)
        if poll_ms > 0:
            self._timer.start()

    # --- what QML shows -----------------------------------------------------------------------
    def _usb(self) -> dict:
        return (self._state or {}).get("usb") or {}

    @Property(bool, notify=changed)
    def available(self):
        """Our firmware answers and a USB video device is plugged into the camera: «Камера 2 · USB» is listed."""
        return bool(self._state and self._usb().get("present"))

    def _known(self, camera) -> bool:
        """This drone had a camera 2: seen since the station started, or remembered (second_camera)."""
        if not camera:
            return False
        if camera in self._had_usb:
            return True
        try:
            return bool(callable(self.remembers) and self.remembers(camera))
        except Exception:  # noqa: BLE001 - a memory that cannot be read is no camera 2
            return False

    @Property(bool, notify=changed)
    def listed(self):
        """«Камера 2 · USB» keeps its button and window: it is there, or the flown drone had one and it is gone, deaf or
        not answered about (its button dimmed, the reason in its hint and window) — it never vanishes without a word."""
        return self.available or (self._flying(self._camera) and self._known(self._camera))

    def _lost_code(self) -> str:
        camera = self._camera
        if self.available or not self._flying(camera) or not self._known(camera):
            return ""
        if encoder_access.only_looks(self._agent):
            return ""  # the camera tells its pilot's station alone: not heard here is no fault
        state = self._state
        if state is None:
            return LOST_SILENT
        if state.get("error") in USB_DEAF:
            return state["error"]
        if self._usb().get("present") is False:
            uptime = self._uptime(camera)
            return "" if uptime is not None and uptime < USB_BOOT_S else LOST_GONE
        return ""

    def _judge_lost(self) -> bool:
        """One look at «camera 2 is not there»; True = what the pilot is told changed."""
        code, now = self._lost_code(), self._clock()
        if not code:
            self._lost_since = None
        elif self._lost_since is None:
            self._lost_since = now
        sure = code in USB_DEAF or (code != "" and now - self._lost_since >= LOST_SURE_S)
        shown = code if sure else ""
        if shown == self._lost:
            return False
        self._lost = shown
        return True

    @Property(str, notify=changed)
    def lostText(self):
        """The flight bar's amber message while the flown drone's camera 2 is not there; "" when it is, or was never."""
        return LOST_TEXT.get(self._lost, "")

    @Property(str, notify=changed)
    def lostWhy(self):
        """The same for its window and its button's hint."""
        return "не надсилає: " + LOST_WHY[self._lost] if self._lost in LOST_WHY else ""

    @Property(bool, notify=changed)
    def noDevice(self):
        """The camera itself says that no USB video device is plugged in (False also while it is not known)."""
        return bool(self._state) and self._usb().get("present") is False

    @Property(str, notify=changed)
    def usbTrouble(self):
        """A USB device is plugged in and does not answer the camera at all: the top bar says it until it is back."""
        return USB_STUCK_TEXT if (self._state or {}).get("error") in USB_DEAF else ""

    @Property(str, notify=changed)
    def usbTroubleTodo(self):
        """What to do about usbTrouble: wait while the camera still tries, the device's power once it gave up."""
        return USB_DEAF.get((self._state or {}).get("error"), USB_DEAF[USB_STUCK])[1]

    @Property(bool, notify=changed)
    def supported(self):
        return bool(self.available and self._usb().get("supported"))

    @Property(str, notify=changed)
    def usbName(self):
        return str(self._usb().get("name") or "USB-камера").strip() or "USB-камера"

    @Property(str, notify=changed)
    def usbInfo(self):
        return usb_text(self._usb())

    def _names(self) -> dict:
        return dict((self._saved.get(self._camera) or {}).get("names") or {})

    def _devices_list(self) -> list:
        devices = (self._state or {}).get("devices")
        return [d for d in devices if isinstance(d, dict)] if isinstance(devices, list) else []

    def _active_device(self) -> dict:
        usb = self._usb()
        for dev in self._devices_list():
            if usb.get("id") and dev.get("id") == usb.get("id"):
                return dev
        return {
            "id": usb.get("id", ""),
            "name": usb.get("name", ""),
            "kind": usb.get("kind", ""),
            "fmt": usb.get("format", ""),
        }

    @Property("QVariantList", notify=changed)
    def devices(self):
        """Every USB video device the camera found (its ⚙ lists them only when there are several)."""
        names = self._names()
        active = self._usb().get("id", "")
        out = []
        for dev in self._devices_list():
            dims = f"{dev.get('w')}×{dev.get('h')}" if dev.get("w") and dev.get("h") else ""
            info = " · ".join(
                str(x) for x in (dims, f"{dev['fps']} к/с" if dev.get("fps") else "", dev.get("fmt")) if x
            )
            out.append(
                {
                    "id": str(dev.get("id") or ""),
                    "name": device_name(dev, names),
                    "kind": str(dev.get("kind") or ""),
                    "ok": bool(dev.get("ok")),
                    "why": "" if dev.get("ok") else "Не підтримується: " + self._why_not(str(dev.get("why") or "")),
                    "info": info,
                    "active": bool(active) and dev.get("id") == active,
                    "renamable": dev.get("kind") == "grabber",
                }
            )
        return out

    def _why_not(self, code: str) -> str:
        if code == "mjpeg" and "offers" not in (self._state or {}):
            return "дає лише MJPG — його вміє новіша прошивка камери, оновіть її"
        return WHY_TEXT.get(code, "невідомий формат")

    @Property(bool, notify=changed)
    def hasDevices(self):
        """The camera told its list of USB devices."""
        return bool(self._devices_list())

    @Property(str, notify=changed)
    def deviceName(self):
        """The used device's name (the recording's label)."""
        return device_name(self._active_device(), self._names()) if self.available else ""

    @Property(str, notify=changed)
    def label(self):
        """The side panel's and the window's name: «Камера 2 · USB», or the device's name with «· USB»."""
        if not self.available:
            return ""
        dev = self._active_device()
        own = self._names().get(str(dev.get("id") or ""))
        if own:
            return f"{own} · USB"
        if str(dev.get("kind") or "") == "thermal":
            return "Тепловізор · USB"
        return f"{CAMERA_LABEL} · USB"

    @Property(str, notify=changed)
    def preset(self):
        state = self._state or {}
        held = state.get("preset")
        return held if valid_choice(held) and held != AUTO2 else "auto"

    @Property(bool, notify=changed)
    def hasPreset(self):
        return "preset" in (self._state or {})

    @Property(bool, notify=changed)
    def ladder(self):
        """This firmware takes camera 2's steps as the station has them (any bitrate, Uhiles 2.1.34)."""
        return (self._state or {}).get("anyKbps") is True

    @Property(bool, notify=changed)
    def autoLimits(self):
        """This firmware takes «Авто»'s bitrate limits for camera 2 (amin / amax, Uhiles 2.1.34)."""
        return "amax" in (self._state or {})

    @staticmethod
    def _steps(state: dict) -> tuple:
        """The steps an older firmware has ((): it has only its four)."""
        return OLD_LADDER if state.get("ladder") is True else ()

    def wire(self, preset: str, state: dict | None = None) -> dict:
        """The station's choice as this camera's firmware takes it: {"preset": …} and for «Авто 1» / «Авто 2» the
        limits («auto_limits(mode)» from second_presets) where the firmware takes them."""
        state = self._state if state is None else state
        state = state or {}
        if preset in ("auto", AUTO2):
            query = {"preset": "auto"}
            limits = self.auto_limits(2 if preset == AUTO2 else 1) if callable(self.auto_limits) else None
            if limits and "amax" in state:
                query.update(amin=int(limits["minKbps"]), amax=int(limits["maxKbps"]))
            return query
        if state.get("anyKbps") is True:
            return {"preset": preset}
        steps = self._steps(state)
        return {"preset": nearest_step(preset, steps) if steps else older_preset(preset)}

    @Property(str, notify=changed)
    def wantedPreset(self):
        """The pilot's choice for camera 2 (a ladder step even where the firmware holds its nearest one)."""
        return str((self._saved.get(self._camera) or {}).get("preset") or self.preset)

    def _stream(self) -> dict | None:
        stream = (self._state or {}).get("stream")
        return stream if isinstance(stream, dict) else None

    @Property(bool, notify=changed)
    def canStream(self):
        """The camera can send it as its own stream (and this station show it)."""
        return self._stream() is not None and self.thermal is not None

    @Property(bool, notify=changed)
    def streamOn(self):
        """The camera has its second stream running (held or not)."""
        stream = self._stream()
        return bool(stream and stream.get("on") and self.supported)

    @Property(bool, notify=changed)
    def held(self):
        return bool((self._state or {}).get("hold"))

    @Property(bool, notify=changed)
    def sending(self):
        """The camera sends the USB stream now (the tile green): on, not held, not stopped by the camera itself."""
        stream = self._stream() or {}
        return bool(self.streamOn and not self.held and not stream.get("paused"))

    @Property(str, notify=changed)
    def cannotWhy(self):
        """Why no picture will come (an unsupported device, a fault, an old firmware): camera 2's open window says it too,
        it was only black (bench 2.1.46, a USB camera with MJPG only). "" when it sends, waits, rests or starts."""
        if not self.available:
            return self.lostWhy
        if self.sending:
            return ""
        if not self.supported:
            return "не надсилає: " + (problem_text(self._state or {}) or "цей USB-пристрій не підтримується")
        problem = problem_text(self._state or {})
        if problem:
            return "не надсилає: " + problem
        if self._stream() is None:
            return "не надсилає: прошивка камери не вміє друге відео окремим потоком — оновіть її"
        return ""

    @Property(str, notify=changed)
    def pauseWhy(self):
        """Why the camera itself holds camera 2 now (its heat; an older firmware also for a weak link and its
        processor); it comes back by itself."""
        paused = self.available and self.streamOn and not self.held and (self._stream() or {}).get("paused")
        return pause_text(self._state or {}) if paused and not self.cannotWhy else ""

    @Property(str, notify=changed)
    def notSendingWhy(self):
        """Why the camera does not send it now (the tile's hint), "" while it sends."""
        if not self.available:
            return self.lostWhy
        if self.sending:
            return ""
        if self.cannotWhy:
            return self.cannotWhy
        if (self._stream() or {}).get("paused"):
            return pause_text(self._state or {})
        if self.held or not self._shown:
            return "не надсилає: вікно закрите, трафік зберігається"
        return "не надсилає: камера ще запускає друге відео"

    @Property(str, notify=changed)
    def streamInfo(self):
        """What the second stream really carries now: «25 к/с · 400 кбіт/с · 720×576», or the pause."""
        stream = self._stream() or {}
        if not stream.get("on"):
            return ""
        if stream.get("paused"):
            return pause_text(self._state or {})
        parts = []
        if stream.get("fps"):
            parts.append(f"{round(float(stream['fps']))} к/с")
        kbps = stream.get("kbpsReal") or stream.get("kbps")
        if kbps:
            parts.append(f"{round(float(kbps))} кбіт/с")
        if stream.get("w") and stream.get("h"):
            parts.append(f"{stream['w']}×{stream['h']}")
        fewer = slow_text(self._state)
        if fewer:
            parts.append(fewer)
        return " · ".join(parts)

    @Property(str, notify=changed)
    def summary(self):
        """«Обладнання»: the USB camera's line — is it sent and what really arrives at this station."""
        if not self.available:
            return ""
        if not self.sending:
            return self.notSendingWhy
        thermal = self.thermal
        got = []
        if thermal is not None and getattr(thermal, "live", False):
            got.append(f"{round(float(thermal.fps))} к/с")
            got.append(f"{int(thermal.kbps)} кбіт/с")
        else:
            got.append("не доходить")
        stream = self._stream() or {}
        if stream.get("w") and stream.get("h"):
            got.append(f"{stream['w']}×{stream['h']}")
        breaks = int(getattr(thermal, "breaks", 0) or 0) if thermal is not None else 0
        if breaks:
            got.append(f"обривів: {breaks}")
        fewer = slow_text(self._state)
        if fewer:
            got.append(fewer)
        return "надсилає · " + " · ".join(got)

    @Property(bool, notify=changed)
    def lagging(self):
        """Sent and not arriving, or stopped by the camera («Обладнання» amber); a slowed one is no fault."""
        stream = self._stream() or {}
        thermal = self.thermal
        live = thermal is not None and getattr(thermal, "live", False)
        return bool(stream.get("on") and stream.get("paused")) or bool(self.sending and not live)

    @Property(int, notify=changed)
    def receivedKbps(self):
        """What arrives of the second stream now (kbit/s): «Зв’язок» adds it to the video's."""
        thermal = self.thermal
        return int(getattr(thermal, "kbps", 0) or 0) if thermal is not None else 0

    @Property(str, notify=changed)
    def cameraId(self):
        return self._camera

    @Property(str, notify=changed)
    def deviceId(self):
        """The USB device in use, "vvvv:pppp" ("" = none or not a USB device): camera 2's picture settings follow it."""
        return str(self._usb().get("id") or "") if self.available else ""

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        """What the last command came to; the camera's own trouble only when the status line does not say it already."""
        return self._message or ("" if self.cannotWhy or not self._state else problem_text(self._state))

    # --- actions ------------------------------------------------------------------------------
    def set_shown(self, on: bool):
        """extra_windows: its window opened / closed. Closed = the camera stops sending it (hold=1); opened in flight =
        it sends again (hold=0)."""
        on = bool(on)
        if on == self._shown:
            return
        self._shown = on
        self.changed.emit()
        camera = self._camera
        if camera and not self._busy and self._state is not None:
            self._follow_hold(camera)

    @Slot(str)
    def setPreset(self, preset):
        if valid_choice(preset) and self.hasPreset:
            self._keep(preset=preset)
            query = self.wire(preset)
            self._choose(query)

    def _choose(self, query):
        """The pilot's choice, already kept: sent now; while another request is on its way, given to the camera with
        that one's answer (the last choice wins; bench 2.1.51: it was dropped and the panel showed what the camera
        did not have)."""
        if self._busy:
            self._synced.discard(self._camera)
            self._resend_at.pop(self._camera, None)
            self.changed.emit()
            return
        self._send(query, dict(query), fail_text="Камера не відповіла. Пробую ще раз")

    def keep_key(self, key: str):
        """The station's key of camera 2's preset («1»…«0»), kept with it: its preset follows the set's edits."""
        self._keep(key=str(key))

    @Property(str, notify=changed)
    def stationKey(self):
        """The station's key kept for this camera ("" = none: an older choice, read from its preset)."""
        return str((self._saved.get(self._camera) or {}).get("key") or "")

    @Slot(str, str)
    def choosePreset(self, camera, preset):
        """The choice for a camera's USB stream, connected or not: given to the camera when it is heard."""
        if not camera or not valid_choice(preset):
            return
        if camera == self._camera and self.hasPreset:
            self.setPreset(preset)
            return
        self._saved[camera] = {**self._saved.get(camera, {}), "preset": preset}
        self._synced.discard(camera)
        self._store()
        self.changed.emit()

    @Slot(str)
    def setDevice(self, dev):
        """Several devices plugged in: this one is used (one at a time)."""
        if dev_id_ok(dev) and self.hasDevices:
            self._keep(dev=dev)
            self._choose({"dev": dev})

    @Slot(str)
    def setName(self, name):
        """The camera's own name in its ⚙ (as the main camera's «Назва»): kept for the used device."""
        dev = str(self._active_device().get("id") or "")
        self.rename(dev, name)

    @Slot(str, str)
    def rename(self, dev, name):
        """The pilot's own name for a device (a grabber cannot tell a thermal camera from a day one); "" = its own."""
        if not dev_id_ok(dev) or not dev:
            return
        names = self._names()
        name = str(name or "").strip()[:NAME_MAX]
        if name:
            names[dev] = name
        else:
            names.pop(dev, None)
        self._keep(names=names)
        self.changed.emit()

    @Property(str, notify=changed)
    def ownName(self):
        """The pilot's name for the used device ("" = none)."""
        return self._names().get(str(self._active_device().get("id") or ""), "")

    def forget(self, camera):
        """The camera was removed from the station: its USB camera's settings go too."""
        if self._saved.pop(camera, None) is not None:
            self._store()
        self._synced.discard(camera)

    def saved(self, camera) -> dict:
        return dict(self._saved.get(camera) or {})

    @Slot()
    def refresh(self):
        hurry = self._hurry()
        if self._poll_ms > 0:
            wanted = min(self._poll_ms, HURRY_MS) if hurry else self._poll_ms
            if self._timer.interval() != wanted:
                self._timer.setInterval(wanted)
        if self._judge_lost():
            self.changed.emit()  # «not there» became sure between two answers
        if self._busy or self._polling:
            return
        target = self._target()
        if target is None:
            return
        camera, host = target
        if self._clock() - self._absent.get(camera, -1e9) < NO_PIP_S:
            return
        if (
            self._state is not None
            and not self._usb().get("present")
            and camera not in self._had_usb
            and not hurry
            and self._clock() - self._asked_at < NO_USB_S
        ):
            return
        self._polling = True
        self._asked_at = self._clock()
        self._run(camera, lambda: self._agent.encoder_json(host, PATH), "")

    # --- inside -------------------------------------------------------------------------------
    def _hurry(self) -> bool:
        """The flown drone had a camera 2, its window is open and no picture comes: looked at every second, for
        HURRY_S from when it began to be missed (then the usual pace: a load on the link for nothing)."""
        camera = getattr(self._devices, "activeId", "") or ""
        had = bool(camera) and (camera in self._had_usb or bool(callable(self.remembers) and self.remembers(camera)))
        if not had or not self._shown or self.thermal is None or getattr(self.thermal, "live", False):
            self._waiting_since = None
            return False
        if self._waiting_since is None or self._waiting_since[0] != camera:
            self._waiting_since = (camera, self._clock())
        return self._clock() - self._waiting_since[1] < HURRY_S

    def _target(self):
        # The flown camera, else the one whose ⚙ is open on the home screen.
        watched = getattr(self._agent, "watched", None)
        active = getattr(self._devices, "activeId", "") or ""
        if self._flown and active != self._flown:
            self._hold_after_flight(self._flown)
        self._flown = active
        camera = active or (watched() if callable(watched) else "") or ""
        host = self._connections.control_host(camera) if camera else ""
        if camera != self._camera:
            self._camera = camera
            self._state = None
            self._message = ""
            self.changed.emit()
        if not encoder_access.may_ask(self._agent, host):
            self._synced.discard(camera)  # heard again later: its saved settings are given back
            self._reachable = ""
            if self._state is not None:
                self._state = None
                self.changed.emit()
            return None
        if self._reachable != camera:
            self._reachable = camera
            self._up_at[camera] = self._clock()
        return camera, host

    def _uptime(self, camera):
        """How long the camera runs (s), by its agent's figures; None = not known."""
        report_for = getattr(self._agent, "report_for", None)  # the agent's figures for this camera only
        report = report_for(camera) if callable(report_for) else None
        uptime = report.get("uptimeS") if isinstance(report, dict) else None
        return uptime if isinstance(uptime, (int, float)) else None

    def _booting(self, camera) -> bool:
        """The camera or its agent started a moment ago: its pip may not answer yet (a 404 is no «old firmware»)."""
        if self._clock() - self._up_at.get(camera, -1e9) < PIP_BOOT_S:
            return True
        uptime = self._uptime(camera)
        return uptime is not None and uptime < PIP_BOOT_S

    def _retry_after_404(self, camera) -> float:
        """When a camera that answered 404 is asked again: every PIP_RETRY_S while it starts; past that the video
        program may have been started anew (it answers 404 until its USB part is up), so a few more asks with growing
        pauses, then «a firmware without it»: every NO_PIP_S."""
        if self._booting(camera):
            return PIP_RETRY_S
        tries = self._refused.get(camera, 0)
        if tries >= len(PIP_RETRY_STEPS):
            return NO_PIP_S
        self._refused[camera] = tries + 1
        return PIP_RETRY_STEPS[tries]

    @Slot(str, "QVariantMap")
    def cameraEvent(self, kind, data):
        """camera_blackbox: a camera that is back (restarted or not) is asked about camera 2 again at once."""
        if kind != "back":
            return
        self._absent.clear()
        self._refused.clear()
        self._waiting_since = None
        self._asked_at = -1e9
        QTimer.singleShot(0, self, self.refresh)

    def _keep(self, **values):
        """The operator's choice, kept for this camera (given back when it is heard again)."""
        camera = self._camera
        if not camera or not (self.supported or self.hasDevices):
            return
        saved = {**self._saved.get(camera, {}), **values}
        if saved != self._saved.get(camera):
            self._saved[camera] = saved
            self._store()

    def _store(self):
        if self._path is None:
            return
        try:
            json_store.write_json_atomic(self._path, {k: v for k, v in self._saved.items() if v}, indent=1)
        except OSError:
            pass  # kept on the camera anyway; tried again at the next change

    def _give_back(self, camera):
        """Once each time the camera is heard again: what the operator chose and the camera does not have."""
        self._synced.add(camera)
        state = self._state or {}
        if not (state.get("usb") or {}).get("present"):
            self._synced.discard(camera)  # nothing plugged in: given back once it is
            return
        query = {}
        saved = self._saved.get(camera) or {}
        if "preset" in saved and callable(self.station_preset):
            now = self.station_preset(str(saved.get("key") or ""), saved["preset"])
            if valid_choice(now) and now != saved["preset"]:
                self._keep(preset=now)  # the station's set changed while the camera was away
        for key, value in (self._saved.get(camera) or {}).items():
            if key not in SAVED_KEYS:
                continue
            wanted = self.wire(value, state) if key == "preset" else {key: value}
            if any(k in state and state.get(k) != v for k, v in wanted.items()):
                query.update(wanted)
        if query:
            self._send(query, dict(query), fail_text="")

    def _flying(self, camera) -> bool:
        return bool(camera) and camera == (getattr(self._devices, "activeId", "") or "")

    def _stop_composing(self, camera) -> bool:
        """An older firmware (Uhiles ≤ 2.1.31) composes the USB picture into the main video (``active``) while its own
        stream is not on. Owner 2026-12-16: no composed picture any more. It is told ``enabled=0`` once only when it
        has no second stream at all, or the stream was asked for and the camera says why it cannot (``error``) — never
        in the seconds the stream is still opening (``enabled=0`` there switches the USB camera off altogether, bench
        2.1.31). A USB camera left switched off (by an older station) while its stream can run is switched on again."""
        state = self._state or {}
        stream = self._stream()
        if "enabled" not in state:
            return False  # Uhiles ≥ 2.1.32: nothing is composed, no switch
        can_stream = stream is not None and self.thermal is not None
        if not state.get("enabled"):
            if can_stream and camera not in self._composed_off and not stream.get("error"):
                self._composed_off.add(camera)
                self._send({"enabled": 1}, {"enabled": True}, fail_text="")
                return True
            return False
        if not state.get("active") or camera in self._composed_off:
            return False
        if can_stream and not (stream.get("wanted") and stream.get("error")):
            return False  # its own stream is (being) set up: it stops composing by itself
        self._composed_off.add(camera)
        self._send({"enabled": 0}, {"enabled": False, "active": False}, fail_text="")
        return True

    def _hold_after_flight(self, camera):
        """«Вийти»: the flown camera stops its USB stream at once (hold=1), whatever is looked at next. A firmware
        without ``hold`` answers 400: nothing changes there."""
        host = self._connections.control_host(camera)
        if not encoder_access.may_ask(self._agent, host):
            return
        if camera == self._camera and self._state is not None and "hold" not in self._state:
            return  # a firmware without it (Uhiles ≤ 2.1.31)
        self._run(camera, lambda: self._agent.encoder_json(host, PATH + "?hold=1"), "")

    def _follow_hold(self, camera):
        """Sent only while this camera flies AND its window is open (hold=0); held otherwise (hold=1)."""
        state = self._state or {}
        if "hold" not in state or not (state.get("usb") or {}).get("present"):
            return  # a firmware without it, or nothing plugged in
        hold = not (self._flying(camera) and self._shown)
        if bool(state.get("hold")) != hold:
            self._send({"hold": 1 if hold else 0}, {"hold": hold}, fail_text="")

    def _follow_stream(self, camera):
        """Ask for the USB camera's own stream whenever this station can show it (never composed instead)."""
        stream = self._stream()
        if stream is None or self.thermal is None:
            return  # a firmware without it (Uhiles ≤ 2.1.30) or nothing to show it in
        want = bool(self.supported and self.thermal.can_receive(camera))
        step = self.thermal.port_step(camera) if want else int(stream.get("pdelta") or 1)
        if want != bool(stream.get("wanted")) or step != int(stream.get("pdelta") or 1):
            self._send(
                {"stream": 1 if want else 0, "pdelta": step},
                {"stream": {**stream, "wanted": want, "pdelta": step}},
                fail_text="",
            )

    def _send(self, query: dict, optimistic: dict, fail_text="Камера не відповіла. Спробуйте ще раз"):
        if self._busy or not (self.supported or (set(query) <= {"dev", "enabled"} and self.available)):
            return
        target = self._target()
        if target is None:
            self._message = "Камера не на зв’язку"
            self.changed.emit()
            return
        camera, host = target
        self._busy = True
        self._message = ""
        self._before = self._state
        self._state = {**(self._state or {}), **optimistic}
        self.changed.emit()
        path = PATH + "?" + urllib.parse.urlencode(query)
        self._run(camera, lambda: self._agent.encoder_json(host, path), fail_text, sent=tuple(query))

    def _run(self, camera, call, fail_text, sent=None):
        def work():
            try:
                state = call()
            except Exception:
                state = None
            if state is not None and state.get("httpStatus") == 404:
                self._got.emit(camera, {"httpStatus": 404}, fail_text, sent)
            elif state is not None and state.get("httpStatus") == 400:
                self._got.emit(camera, {"httpStatus": 400}, "Камера не прийняла це значення", sent)
            elif state is None or not state.get("ok"):
                self._got.emit(camera, None, fail_text, sent)
            else:
                self._got.emit(camera, state, "", sent)

        if self._run_async:
            threading.Thread(target=work, name="camera-pip", daemon=True).start()
        else:
            work()

    def _take(self, camera, state, message, sent=None):
        was_busy = sent is not None
        if was_busy:
            self._busy = False
        else:
            self._polling = False
            if self._busy:
                return  # asked before the change now on its way: that one's answer tells the camera's state
        refused = state is not None and state.get("httpStatus") == 400
        if refused:
            state = None
        elif was_busy and set(sent) & set(SAVED_KEYS) and (state is None or state.get("httpStatus") == 404):
            # No answer to the pilot's choice: what is kept is given to the camera again, once it is heard.
            self._synced.discard(camera)
            self._resend_at[camera] = self._clock() + RESEND_S
        if camera != self._camera:
            return
        if state is not None and state.get("httpStatus") == 404:
            # Just started: asked again in PIP_RETRY_S; its video program started anew: a few asks with growing pauses;
            # else a firmware without it, asked again in NO_PIP_S.
            retry = self._retry_after_404(camera)
            self._absent[camera] = self._clock() - NO_PIP_S + retry
            state = None
            self._state = None
            if was_busy:
                self._message = message
            self._judge_lost()
            self.changed.emit()
            return
        if state is not None:
            self.answered.emit(camera, state)
            was_there = self.available
            self._state = state
            self._message = ""
            self._misses = 0
            self._refused.pop(camera, None)
            if self.available:
                self._had_usb.add(camera)
            if (
                camera not in self._synced
                and camera in self._saved
                and self._clock() >= self._resend_at.get(camera, -1e9)
            ):
                self._give_back(camera)
            if self.available != was_there and not self._busy:
                # a device plugged in or out: its window opens or closes first, or the camera is asked to hold a stream
                # whose window opens a moment later (hold=1, hold=0: a second without a picture)
                self.changed.emit()
            for step in (
                self._stop_composing,
                self._follow_hold,  # the stream held / let go before it is asked for
                self._follow_stream,
            ):
                if self._busy:
                    break
                step(camera)
            if self._busy:
                self._judge_lost()
                self.changed.emit()
                return
        elif was_busy:
            self._message = message
            self._state = self._before  # what the camera had before; asked again at once
            QTimer.singleShot(0, self, self.refresh)
        else:
            # A poll without an answer: one lost packet keeps the controls, three in a row hide them.
            self._misses += 1
            if self._misses >= 3:
                self._state = None
                self._synced.discard(camera)
        self._judge_lost()
        self.changed.emit()
