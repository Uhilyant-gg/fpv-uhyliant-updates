"""What the camera can send besides its main picture, found by the station itself.

Every few seconds (also in flight) the station asks the camera, over its own SSH
session, a fixed set of read-only questions:

* which Uhiles build runs (its version, a newer pinned one);
* is a USB video device (a capture card or a UVC camera, e.g. a thermal one) plugged into the camera (Uhiles shows
  it as a small picture in the main one: camera_pip);
* the camera's own health: chip temperature, load, is the video encoder running.

Uhiles (the only firmware, owner 2026-12-08) has no sound and no second stream.

Only fixed commands, or commands built from checked numbers, are sent.
"""

from __future__ import annotations

import re
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_journal
import camera_temp
import firmware_pin
import own_firmware
import thread_start

POLL_MS = 15000
AGENT_POLL_S = 60.0  # while the camera's agent answers (temperature and CPU come from it 2×/s)
SERVICE_AGAIN_S = (
    5.0  # «the video service does not run»: it is started again within seconds (uhwbwatch), so asked again
)
LOST_POLL_S = 10.0  # while the video is lost (link_doctor): the service may be the cause

READ_COMMANDS = {
    "release": "cat /etc/os-release",
    # The modes the capture card gives (size × frames), when the firmware has v4l2-ctl.
    "usbModes": "v4l2-ctl --list-formats-ext -d /dev/video0 2>/dev/null",
    # Names of the USB video devices plugged into the camera (the sensor is not one of them).
    "usbDevices": "cat /sys/class/video4linux/*/name",
    # The camera's own health: chip temperature, load average (kept, never shown or warned on: on the SSC30KQ the
    # vendor's kernel threads in D state keep it at 12–13 with the CPU 40 % idle), is the video service running.
    # The real CPU busy % comes from our agent (take_agent_report).
    "temp": camera_temp.COMMAND,
    "load": "cat /proc/loadavg",
    # Waybeam, Uhiles' encoder.
    "videoService": "pidof waybeam",
    # Does Waybeam send the microphone's sound at all (audio.enabled in its settings): «Звук» tells «вимкнено в
    # прошивці» from «немає мікрофона» by it.
    "audio": "json_cli -g .audio.enabled -i /etc/waybeam.json",
}

# Real CPU busy % (from the agent) held this long at or above CPU_WARN_PCT = the camera is overloaded.
CPU_WARN_PCT = 90
CPU_WARN_S = 5.0

_THERMAL = re.compile(r"thermal|infiray|topdon|p2 ?pro|seek|flir|hikmicro|guide|ircam|tc00\d|t2l|mini2", re.I)


def _flag(code_text):
    code, text = code_text
    if code != 0:
        return None
    text = text.strip().lower()
    if text in ("true", "1", "yes", "on"):
        return True
    if text in ("false", "0", "no", "off"):
        return False
    return None


def read_answers(session) -> dict:
    """READ_COMMANDS on the camera (plain commands only: Uhiles has no majestic and no `cli`)."""
    release = session.run(READ_COMMANDS["release"])
    answers = {k: session.run(c) for k, c in READ_COMMANDS.items() if k != "release"}
    answers["release"] = release
    return answers


def is_ours(release_answer) -> bool:
    """The (exit code, output) of `cat /etc/os-release`: our own image (BUILD_OPTION=uhyliant + UHYLIANT_VERSION)."""
    code, text = release_answer if isinstance(release_answer, tuple) and len(release_answer) == 2 else (1, "")
    return code == 0 and own_firmware.is_ours(firmware_pin.parse_release(text))


def parse_features(answers: dict) -> dict:
    """``answers`` maps a READ_COMMANDS key to (exit code, output)."""

    def get(key):
        value = answers.get(key)
        return value if isinstance(value, tuple) and len(value) == 2 else (1, "")

    release = dict(re.findall(r'^([A-Z_]+)="?([^"\n]*)"?$', get("release")[1], re.M)) if get("release")[0] == 0 else {}
    variant = release.get("BUILD_OPTION", "").strip().lower()

    code, names = get("usbDevices")
    devices = [line.strip() for line in names.splitlines() if line.strip()] if code == 0 else []
    usb_name = devices[0] if devices else ""
    usb_modes_found = usb_modes(get("usbModes")[1]) if get("usbModes")[0] == 0 else []
    temp_code, temp_text = get("temp")
    try:
        temp = round(float(temp_text.strip().split()[0]), 1) if temp_code == 0 and temp_text.strip() else None
    except ValueError:
        temp = None
    if temp is not None and not -40 <= temp <= 150:
        temp = None
    load_code, load_text = get("load")
    try:
        load = float(load_text.split()[0]) if load_code == 0 and load_text.strip() else None
    except ValueError:
        load = None
    service_code, service_text = get("videoService")
    # pidof answers 1 with no output when neither encoder is running.
    service = bool(service_text.strip()) if service_code in (0, 1) else None
    return {
        "variant": variant,
        "ours": is_ours(get("release")),
        "software": software_of(get("release")),
        "health": {"tempC": temp, "load": load, "videoService": service},
        "audio": {"enabled": _flag(get("audio"))},
        "usb": {
            "device": usb_name,
            "thermal": bool(_THERMAL.search(usb_name)),
            "modes": usb_modes_found,
        },
    }


# An analog picture (PAL/NTSC) through a capture card: larger modes only upscale it, so they are not used.
ANALOG_MAX = (720, 576)


def usb_modes(text: str) -> list[dict]:
    """The capture card's modes from `v4l2-ctl --list-formats-ext`: [{size, fps}], up to the analog size."""
    modes, size = [], None
    for line in (text or "").splitlines():
        found = re.search(r"Size:\s*Discrete\s+(\d+)x(\d+)", line)
        if found:
            w, h = int(found.group(1)), int(found.group(2))
            size = f"{w}x{h}" if w <= ANALOG_MAX[0] and h <= ANALOG_MAX[1] else None
            continue
        fps = re.search(r"\(([\d.]+)\s*fps\)", line)
        if fps and size:
            mode = {"size": size, "fps": int(round(float(fps.group(1))))}
            if mode not in modes:
                modes.append(mode)
    return sorted(modes, key=lambda m: (int(m["size"].split("x")[0]), m["fps"]))


def usb_text(features: dict) -> str:
    """The USB video device in plain words (hardware panel); Uhiles shows it as a small picture (camera_pip)."""
    usb = features.get("usb") or {}
    if not features:
        return "ще не перевірено"
    if "usb" not in features:
        return "ще не перевірено"  # a station that only watches: the camera's health alone is known
    if not usb.get("device"):
        return "не підключено"
    modes = ", ".join(f"{m['size']} {m['fps']} к/с" for m in usb.get("modes") or [])
    return f"{usb['device']}" + (f" · режими: {modes}" if modes else "")


def health_text(features: dict) -> str:
    """The camera's own state in a line (hardware panel)."""
    health = (features or {}).get("health") or {}
    if not health:
        return "ще не перевірено"
    parts = []
    if health.get("videoService") is False:
        parts.append("відеосервіс не працює")
    elif health.get("videoService"):
        parts.append("відеосервіс працює")
    if health.get("tempC") is not None:
        parts.append(f"чип {health['tempC']:g} °C".replace(".", ","))
    if health.get("cpuBusy") is not None:
        parts.append(f"процесор {health['cpuBusy']} %")
    return " · ".join(parts) or "камера не повідомила свій стан"


def health_warning(features: dict) -> str:
    """A camera problem that spoils the video while it still plays (for «Зв’язок»), or empty.

    Not the temperature (owner, 2026-12-07: it was said three times): that is one flight alert
    («camera-hot», flight_alerts) and a line in «Обладнання», never the link's problem.
    """
    health = (features or {}).get("health") or {}
    if health.get("cpuOverloaded"):
        return "Камера перевантажена · можливі посмикування відео"
    return ""


def software_of(release_answer) -> dict:
    """Our image's version from /etc/os-release: {version, trusted (the pinned one), update (a newer pinned label),
    newer (the camera's build is newer than this station's pin)};
    {} on any other firmware (connections_runtime's camera facts name those)."""
    if not is_ours(release_answer):
        return {}
    text = release_answer[1]
    version = firmware_pin.parse_release(text).get("UHYLIANT_VERSION", "")
    update = firmware_pin.update_for(text) or {}
    return {
        "version": version,
        "trusted": firmware_pin.release_ok(text),
        "update": update.get("label", ""),
        "newer": bool(firmware_pin.newer_for(text)),
    }


def version_words(version: str) -> str:
    """The camera's own version as the pilot reads it: «2.1.49»; a build that is no release says so with what it
    reports of itself («пробна збірка 7378eac», bench 2.1.50: «Uhiles 0.0.0» for «0.0.0-dev-7378eac»)."""
    head, _, tail = str(version or "").partition("-")
    if head.strip("0.") or not head:
        return firmware_pin.words(version) or head  # a trial build keeps its «-rc2»
    build = tail.removeprefix("dev").strip("-")
    return "пробна збірка" + (f" {build}" if build else "")


def software_text(features: dict) -> str:
    """«Обладнання» → «ПЗ камери» on our firmware: «Uhiles 0.2.1 · перевірена» / «… · є нова v0.2.2»; "" otherwise."""
    soft = (features or {}).get("software") or {}
    if not soft.get("version"):
        return ""
    short = version_words(soft["version"])
    if soft.get("update"):
        newer = str(soft["update"]).removeprefix(firmware_pin.OWN_NAME + " ")
        return f"{firmware_pin.OWN_NAME} {short} · є нова {newer}"
    if soft.get("newer"):
        return f"{firmware_pin.OWN_NAME} {short} · новіша, ніж знає станція: оновіть станцію"
    return f"{firmware_pin.OWN_NAME} {short} · " + ("перевірена" if soft.get("trusted") else "не перевірена")


WHO_AGAIN_MS = 500


class CameraFeaturesRuntime(QObject):
    changed = Signal()
    _read = Signal(str, object)

    def __init__(
        self,
        devices,
        connections,
        shell_for,
        run_async=True,
        poll_ms=POLL_MS,
        clock=time.monotonic,
    ):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._shell_for = shell_for
        self._run_async = run_async
        self._clock = clock
        self._busy = False
        self._session = None
        self._session_host = ""
        # Sessions made before the last camera change are closed (in a thread: _close_soon).
        self._gen = 0
        self._session_gen = 0
        self._lock = threading.Lock()
        self._features: dict = {}
        self._device = getattr(devices, "activeId", "") or ""
        # (camera id) -> True while another station flies it: nothing is asked. Every login costs the camera's one core a
        # second or two, and the pilot's second video falls from 25 to 5 fps (bench, 2027-01-01).
        self.flown_elsewhere = lambda device_id: False
        self.flyer_unknown = lambda device_id: False  # True: who flies it is being read, asked again in a moment
        self.copies_text = None  # camera_copies.CopiesWatch.textFor: «є запасна копія»
        self._read_at = self._asked_at = self._answer_from = -1e9
        self._cpu_high_since = None
        self._read.connect(self._apply)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.poll)
        self._again = QTimer(self)
        self._again.setSingleShot(True)
        self._again.setInterval(int(SERVICE_AGAIN_S * 1000))
        self._again.timeout.connect(self.poll)
        self._who = QTimer(self)
        self._who.setSingleShot(True)
        self._who.setInterval(WHO_AGAIN_MS)
        self._who.timeout.connect(self.poll)
        for name in ("changed",):
            signal = getattr(devices, name, None)
            if signal is not None:
                signal.connect(self._camera_changed)

    # --- what QML shows -------------------------------------------------------
    @Property("QVariantMap", notify=changed)
    def features(self):
        return dict(self._features)

    @Property(str, notify=changed)
    def usbText(self):
        return usb_text(self._features)

    @Property(str, notify=changed)
    def softwareText(self):
        text = software_text(self._features)
        copies = self.copies_text(self._device) if text and self.copies_text is not None else ""
        return f"{text} · {copies}" if copies else text

    @Property(bool, notify=changed)
    def softwareUpdate(self):
        return bool(((self._features.get("software") or {}).get("update")))

    @Property(str, notify=changed)
    def healthText(self):
        return health_text(self._features)

    def warning(self) -> str:
        """For the link doctor: a camera problem while the video plays."""
        return health_warning(self._features) if self._fresh() else ""

    def video_service_down(self) -> bool:
        """For the link doctor: the camera is up but its video service is not."""
        return self._fresh() and self._service_no()

    def _service_no(self) -> bool:
        return (self._features.get("health") or {}).get("videoService") is False

    def answer_age(self) -> float:
        """Seconds since the last answered questions were asked: older than a loss, they say nothing about it."""
        return self._clock() - self._answer_from

    def ask_lost(self):
        """The video is lost: ask now, not in a minute (at most every LOST_POLL_S)."""
        if self._timer.isActive() and self._clock() - self._asked_at >= LOST_POLL_S:
            self._ask()

    def _fresh(self) -> bool:
        every = self._timer.interval() / 1000
        if camera_journal.agent_alive(self._host()):
            every = max(every, AGENT_POLL_S)
        return self._clock() - self._read_at <= 2.5 * every

    # --- control ---------------------------------------------------------------
    @Slot()
    def start(self):
        self._timer.start()
        self.poll()

    @Slot()
    def stop(self):
        self._timer.stop()
        self._again.stop()
        self._who.stop()
        self._close_soon()

    def _camera_changed(self):
        device = getattr(self._devices, "activeId", "") or ""
        if device != self._device:
            self._device, self._features = device, {}
            self._close_soon()
            self.changed.emit()
            if device and self._timer.isActive():
                self.poll()

    def _host(self):
        device_id = getattr(self._devices, "activeId", "") or ""
        return self._connections.control_host(device_id) if device_id else ""

    def _told(self, question, device) -> bool:
        try:
            return bool(question(device))
        except Exception:  # noqa: BLE001 - not known: asked as ever
            return False

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, name="camera-features", daemon=True).start()
        else:
            work()

    def _with_session(self, host, action):
        gen = self._gen  # a login that began before a camera change belongs to the old camera
        with self._lock:
            if self._session is None or self._session_host != host:
                self._close_locked()
                self._session = self._shell_for(host).__enter__()
                self._session_host = host
                self._session_gen = gen
            session = self._session
        try:
            return action(session)
        except Exception:
            self._close()
            raise

    def _close(self):
        with self._lock:
            self._close_locked()

    def _close_soon(self):
        """From the screen's thread (camera change, «Вийти»): the session made so far closes in a thread of its own.
        Тести 2.1.3: «Вийти» stood 1.4 s here — the lock was held by a login to the camera (_with_session). A session
        made after this call (the next camera's) is kept."""
        self._gen += 1
        want = self._gen

        def work():
            with self._lock:
                if self._session is not None and self._session_gen < want:
                    self._close_locked()

        if self._run_async:
            thread_start.start(threading.Thread(target=work, name="camera-features-close", daemon=True))
        else:
            work()

    def _close_locked(self):
        if self._session is not None:
            try:
                self._session.__exit__(None, None, None)
            except Exception:
                pass
        self._session, self._session_host = None, ""

    @Slot()
    def poll(self):
        recent = self._clock() - self._read_at < AGENT_POLL_S - 0.5
        if self._features and recent and not self._service_no() and camera_journal.agent_alive(self._host()):
            return  # the agent tells health 2×/s; the rest (USB, audio, firmware) once a minute (owner's camera, 2026-12-08)
        self._ask()

    def _ask(self):
        host = self._host()
        device = getattr(self._devices, "activeId", "") or ""
        if self._busy or not host or not device:
            return
        if self._told(self.flyer_unknown, device):
            if self._timer.isActive():
                self._who.start()
            return
        if self._told(self.flown_elsewhere, device):
            if self._service_no():  # the former pilot's last answer: nobody corrects it here any more
                health = {k: v for k, v in self._features["health"].items() if k != "videoService"}
                self._features = {**self._features, "health": health}
                self.changed.emit()
            return  # (a station that becomes the pilot asks with the timer's next tick)
        self._busy, self._asked_at = True, self._clock()

        def work():
            try:
                answers = self._with_session(host, read_answers)
                result = parse_features(answers)
            except Exception:
                result = None
            self._read.emit(device, result)

        self._run(work)

    def take_agent_report(self, report):
        """Our agent on the camera sends the chip's temperature and the real CPU busy % 2×/s: «Обладнання» and
        the warnings follow them between the slower SSH readings. «Перевантажена» only after CPU_WARN_S seconds
        at ≥ CPU_WARN_PCT %; an agent without the CPU figure (older build) never makes it. A station that only
        watches has nothing but this report: it comes without a login."""
        report = report or {}
        watches = not self._features and bool(self._device) and self._told(self.flown_elsewhere, self._device)
        if not (self._features or watches) or (report.get("tempC") is None and report.get("cpuBusy") is None):
            return
        health = dict(self._features.get("health") or {})
        busy = report.get("cpuBusy")
        now = self._clock()
        if busy is None or busy < CPU_WARN_PCT:
            self._cpu_high_since = None
        elif self._cpu_high_since is None:
            self._cpu_high_since = now
        overloaded = self._cpu_high_since is not None and now - self._cpu_high_since >= CPU_WARN_S
        changed = bool(health.get("cpuOverloaded")) != overloaded
        health["cpuOverloaded"] = overloaded
        for key in ("tempC", "cpuBusy", "heatLevel"):
            if report.get(key) is not None and health.get(key) != report[key]:
                health[key] = report[key]
                changed = True
        if changed:
            self._features = dict(self._features, health=health)
            self.changed.emit()

    def _apply(self, device, result):
        self._busy = False
        if result is None or device != (getattr(self._devices, "activeId", "") or ""):
            return
        self._features = result
        self._read_at, self._answer_from = self._clock(), self._asked_at
        if self._service_no() and self._timer.isActive():
            self._again.start()
        self.changed.emit()
