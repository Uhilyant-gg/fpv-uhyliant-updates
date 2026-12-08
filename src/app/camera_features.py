"""What the camera can send besides its main picture, found by the station itself.

Every few seconds (also in flight) the station asks the camera, over its own SSH
session, a fixed set of read-only questions:

* is the camera's second stream (video1) on;
* is a USB video device (a capture card or a UVC camera, e.g. a thermal one)
  plugged into the camera, and can this firmware encode it (majestic "usbcam");
* does the firmware have sound, is the microphone on, at what sample rate.

Streams that exist appear on the flight screen's side panel by themselves and
disappear when they are gone. A USB device that the firmware can encode is
switched on by the station (the camera's own encoder compresses it, so the
station controls its bitrate); this restarts the camera's video for a moment,
so it is done only while the drone is not armed.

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
import majestic_config
import own_firmware

POLL_MS = 15000
AGENT_POLL_S = 60.0  # while the camera's agent answers (temperature and CPU come from it 2×/s)

READ_COMMANDS = {
    "release": "cat /etc/os-release",
    "video1": "cli -g .video1.enabled",
    "usbEnabled": "cli -g .usbcam.enabled",
    "usbCodec": "cli -g .usbcam.codec",
    # What the firmware lets the station set for the USB device (the presets of the thermal camera).
    "usbBitrate": "cli -g .usbcam.bitrate",
    "usbSize": "cli -g .usbcam.size",
    "usbFps": "cli -g .usbcam.fps",
    "usbGopSize": "cli -g .usbcam.gopSize",
    # The modes the capture card gives (size × frames), when the firmware has v4l2-ctl.
    "usbModes": "v4l2-ctl --list-formats-ext -d /dev/video0 2>/dev/null",
    # Names of the USB video devices plugged into the camera (the sensor is not one of them).
    "usbDevices": "cat /sys/class/video4linux/*/name",
    "audioEnabled": "cli -g .audio.enabled",
    "audioRate": "cli -g .audio.srate",
    "audioVolume": "cli -g .audio.volume",
    # The camera's own health: chip temperature, load average (kept, never shown or warned on: on the SSC30KQ the
    # vendor's kernel threads in D state keep it at 12–13 with the CPU 40 % idle), is the video service running.
    # The real CPU busy % comes from our agent (take_agent_report).
    "temp": camera_temp.COMMAND,
    "load": "cat /proc/loadavg",
    # majestic on the official firmware, Waybeam on ours (own_firmware: no majestic there).
    "videoService": "pidof majestic waybeam",
}

# Real CPU busy % (from the agent) held this long at or above CPU_WARN_PCT = the camera is overloaded.
CPU_WARN_PCT = 90
CPU_WARN_S = 5.0

# RTSP paths of majestic: the second stream, and the USB camera encoded by the camera.
SECOND_PATH = "/stream=1"
USB_PATH = "/stream=3"
RTSP_PORT = 554
AUTO_PATHS = (SECOND_PATH, USB_PATH)

AUDIO_RATES = (8000, 16000, 48000)
# The reload's exit code is not an error (majestic re-reads its settings).
RELOAD = "killall -1 majestic"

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


def _number(code_text):
    code, text = code_text
    try:
        return int(float(text.strip())) if code == 0 else None
    except ValueError:
        return None


def read_answers(session) -> dict:
    """READ_COMMANDS on the camera; a majestic key at its default (not in /etc/majestic.yaml on the official firmware
    2026-12, so ``cli -g`` answers nothing) is answered by majestic itself (majestic_config)."""
    release = session.run(READ_COMMANDS["release"])
    if is_ours(release):
        # Our firmware (own_firmware): Waybeam, no majestic and no `cli` there — the majestic keys (sound, usbcam,
        # video1) would only fail over SSH every 15 s (2026-12-07, owner's camera). The USB picture-in-picture and
        # the health come from the agent and the plain commands below.
        commands = {k: c for k, c in READ_COMMANDS.items() if k != "release" and not c.startswith("cli ")}
        answers = {k: session.run(c) for k, c in commands.items()}
        answers["release"] = release
        return answers
    answers = {"release": release}
    answers.update({k: session.run(c) for k, c in READ_COMMANDS.items() if k != "release"})
    return majestic_config.fill(answers, READ_COMMANDS, session)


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
    usb_enabled = _flag(get("usbEnabled"))
    usb_codec = get("usbCodec")[1].strip().lower() if get("usbCodec")[0] == 0 else ""
    usb_supported = usb_enabled is not None
    usb_name = devices[0] if devices else ""
    usb_modes_found = usb_modes(get("usbModes")[1]) if get("usbModes")[0] == 0 else []
    usb_controls = [
        name
        for name, key in (("bitrate", "usbBitrate"), ("size", "usbSize"), ("fps", "usbFps"), ("gopSize", "usbGopSize"))
        if get(key)[0] == 0 and get(key)[1].strip() not in ("", "null")
    ]

    audio_enabled = _flag(get("audioEnabled"))
    rate = _number(get("audioRate"))
    volume_code, volume_text = get("audioVolume")
    volume = _number(get("audioVolume"))
    # The FPV build of majestic has no sound at all; other builds answer the audio keys.
    audio_supported = variant != "fpv" and audio_enabled is not None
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
        "second": _flag(get("video1")) is True,
        "usb": {
            "supported": usb_supported,
            "device": usb_name,
            "thermal": bool(_THERMAL.search(usb_name)),
            "enabled": usb_enabled is True,
            "codec": usb_codec,
            "controls": usb_controls,
            "modes": usb_modes_found,
        },
        "audio": {
            "supported": audio_supported,
            "enabled": audio_supported and audio_enabled is True,
            "rate": rate if rate in AUDIO_RATES else (rate or 8000),
            "volume": volume if volume is not None else ("auto" if volume_code == 0 and volume_text.strip() else None),
        },
    }


def streams_for(features: dict) -> list[dict]:
    """The camera's additional streams that exist right now."""
    streams = []
    if features.get("second"):
        streams.append({"name": "Другий потік", "kind": "sub", "path": SECOND_PATH, "port": RTSP_PORT})
    usb = features.get("usb") or {}
    if usb.get("supported") and usb.get("enabled") and usb.get("device"):
        name = "Тепловізор" if usb.get("thermal") else "USB-камера"
        streams.append(
            {
                "name": name,
                "kind": "thermal" if usb.get("thermal") else "usb",
                "path": USB_PATH,
                "port": RTSP_PORT,
                # Its presets go to the same camera when the firmware lets the station set them.
                "controls": list(usb.get("controls") or []),
            }
        )
    return streams


def usb_needs_enabling(features: dict) -> bool:
    usb = features.get("usb") or {}
    return bool(usb.get("supported") and usb.get("device") and not usb.get("enabled"))


def usb_enable_commands() -> list[str]:
    # "transcode": the camera's own encoder compresses the USB picture, so the station sets its bitrate.
    return ["cli -s .usbcam.enabled true", "cli -s .usbcam.codec transcode", RELOAD]


def audio_commands(enabled=None, volume=None, rate=None) -> list[str]:
    """Commands for the camera's microphone, from checked values only."""
    lines = []
    if enabled is not None:
        lines.append(f"cli -s .audio.enabled {'true' if enabled else 'false'}")
    if volume is not None:
        lines.append(f"cli -s .audio.volume {max(1, min(100, int(volume)))}")
    if rate is not None:
        if int(rate) not in AUDIO_RATES:
            raise ValueError("rate")
        lines.append(f"cli -s .audio.srate {int(rate)}")
    return lines + [RELOAD] if lines else []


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
    """The USB video state in plain words (hardware panel)."""
    usb = features.get("usb") or {}
    if not features:
        return "ще не перевірено"
    if not usb.get("device"):
        return "не підключено" if usb.get("supported") else "не підключено · ця прошивка не кодує USB-відео"
    name = usb["device"]
    if not usb.get("supported"):
        return f"{name}: прошивка камери не вміє кодувати USB-відео (вміють Goke gk7205v200/v500 з OTG)"
    if not usb.get("enabled"):
        return f"{name}: увімкну, коли дрон не заармлено"
    controls = {"bitrate": "бітрейт", "size": "розмір", "fps": "кадри", "gopSize": "повний кадр"}
    can = [controls[c] for c in usb.get("controls") or [] if c in controls]
    modes = ", ".join(f"{m['size']} {m['fps']} к/с" for m in usb.get("modes") or [])
    return (
        f"{name}: камера кодує, потік на бічній панелі · "
        + (f"режими карти захоплення: {modes}" if modes else "режими карти захоплення камера не повідомила")
        + " · "
        + (f"станція змінює: {', '.join(can)}" if can else "якість змінювати прошивка не дає")
    )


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
    """Our image's version from /etc/os-release: {version, trusted (the pinned one), update (a newer pinned label)};
    {} on any other firmware (connections_runtime's camera facts name those)."""
    if not is_ours(release_answer):
        return {}
    text = release_answer[1]
    version = firmware_pin.parse_release(text).get("UHYLIANT_VERSION", "")
    update = firmware_pin.update_for(text) or {}
    return {"version": version, "trusted": firmware_pin.release_ok(text), "update": update.get("label", "")}


def software_text(features: dict) -> str:
    """«Обладнання» → «ПЗ камери» on our firmware: «Uhiles 0.2.1 · перевірена» / «… · є нова v0.2.2»; "" otherwise."""
    soft = (features or {}).get("software") or {}
    if not soft.get("version"):
        return ""
    short = soft["version"].split("-")[0]
    if soft.get("update"):
        newer = str(soft["update"]).removeprefix(firmware_pin.OWN_NAME + " ")
        return f"{firmware_pin.OWN_NAME} {short} · є нова {newer}"
    return f"{firmware_pin.OWN_NAME} {short} · " + ("перевірена" if soft.get("trusted") else "не перевірена")


def audio_text(features: dict) -> str:
    audio = features.get("audio") or {}
    if not features:
        return "ще не перевірено"
    if features.get("ours"):
        return "у прошивці Uhiles звуку немає"
    if features.get("variant") == "fpv":
        return "у прошивці FPV звуку немає (потрібна Lite або Ultimate)"
    if not audio.get("supported"):
        return "камера не повідомила про мікрофон"
    if not audio.get("enabled"):
        return "мікрофон камери вимкнено"
    return f"мікрофон увімкнено · {audio.get('rate', 8000) // 1000} кГц"


class CameraFeaturesRuntime(QObject):
    changed = Signal()
    _read = Signal(str, object)
    _applied = Signal(str, object)

    def __init__(
        self,
        devices,
        connections,
        shell_for,
        may_restart_video=lambda: True,
        run_async=True,
        poll_ms=POLL_MS,
        clock=time.monotonic,
    ):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._shell_for = shell_for
        self._may_restart = may_restart_video
        self._run_async = run_async
        self._clock = clock
        self._busy = False
        self._session = None
        self._session_host = ""
        self._lock = threading.Lock()
        self._features: dict = {}
        self._device = getattr(devices, "activeId", "") or ""
        self._message = ""
        self._usb_tried_at = -1e9
        self._read_at = -1e9
        self._cpu_high_since = None
        self._read.connect(self._apply)
        self._applied.connect(self._apply_done)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.poll)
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
    def audioText(self):
        return audio_text(self._features)

    @Property(str, notify=changed)
    def softwareText(self):
        return software_text(self._features)

    @Property(bool, notify=changed)
    def softwareUpdate(self):
        return bool(((self._features.get("software") or {}).get("update")))

    @Property(bool, notify=changed)
    def audioSupported(self):
        return bool((self._features.get("audio") or {}).get("supported"))

    @Property(bool, notify=changed)
    def micEnabled(self):
        return bool((self._features.get("audio") or {}).get("enabled"))

    @Property(int, notify=changed)
    def micRate(self):
        return int((self._features.get("audio") or {}).get("rate") or 8000)

    @Property(int, notify=changed)
    def micVolume(self):
        volume = (self._features.get("audio") or {}).get("volume")
        return volume if isinstance(volume, int) else -1

    @Property(str, notify=changed)
    def healthText(self):
        return health_text(self._features)

    def warning(self) -> str:
        """For the link doctor: a camera problem while the video plays."""
        return health_warning(self._features) if self._fresh() else ""

    def video_service_down(self) -> bool:
        """For the link doctor: the camera is up but its video service is not."""
        return self._fresh() and ((self._features.get("health") or {}).get("videoService") is False)

    def _fresh(self) -> bool:
        every = self._timer.interval() / 1000
        if camera_journal.agent_alive(self._host()):
            every = max(every, AGENT_POLL_S)
        return self._clock() - self._read_at <= 2.5 * every

    @Property(str, notify=changed)
    def message(self):
        return self._message

    # --- control ---------------------------------------------------------------
    @Slot()
    def start(self):
        self._timer.start()
        self.poll()

    @Slot()
    def stop(self):
        self._timer.stop()
        self._close()

    def _camera_changed(self):
        device = getattr(self._devices, "activeId", "") or ""
        if device != self._device:
            self._device, self._features, self._message = device, {}, ""
            self._close()
            self.changed.emit()
            if device and self._timer.isActive():
                self.poll()

    def _host(self):
        device_id = getattr(self._devices, "activeId", "") or ""
        return self._connections.control_host(device_id) if device_id else ""

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, name="camera-features", daemon=True).start()
        else:
            work()

    def _with_session(self, host, action):
        with self._lock:
            if self._session is None or self._session_host != host:
                self._close_locked()
                self._session = self._shell_for(host).__enter__()
                self._session_host = host
            session = self._session
        try:
            return action(session)
        except Exception:
            self._close()
            raise

    def _close(self):
        with self._lock:
            self._close_locked()

    def _close_locked(self):
        if self._session is not None:
            try:
                self._session.__exit__(None, None, None)
            except Exception:
                pass
        self._session, self._session_host = None, ""

    @Slot()
    def poll(self):
        host = self._host()
        device = getattr(self._devices, "activeId", "") or ""
        if self._busy or not host or not device:
            return
        if self._features and camera_journal.agent_alive(host) and self._clock() - self._read_at < AGENT_POLL_S - 0.5:
            return  # the agent tells health 2×/s; the rest (USB, audio, firmware) once a minute (owner's camera, 2026-12-08)
        self._busy = True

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
        at ≥ CPU_WARN_PCT %; an agent without the CPU figure (older build) never makes it."""
        report = report or {}
        if not self._features or (report.get("tempC") is None and report.get("cpuBusy") is None):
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
        for key in ("tempC", "cpuBusy"):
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
        self._read_at = self._clock()
        sync = getattr(self._devices, "syncAutoStreams", None)
        if sync is not None:
            sync(device, streams_for(result), list(AUTO_PATHS))
        self.changed.emit()
        if usb_needs_enabling(result) and self._may_restart() and self._clock() - self._usb_tried_at > 60:
            self._usb_tried_at = self._clock()
            self._send(device, usb_enable_commands(), "USB-відео увімкнено на камері")

    def _send(self, device, lines, done_text):
        host = self._host()
        if not host or not lines:
            return
        self._message = "Застосовую на камері…"
        self.changed.emit()

        def work():
            def action(session):
                for line in lines:
                    code, _ = session.run(line)
                    if code != 0 and line != RELOAD:
                        return False
                return True

            try:
                ok = self._with_session(host, action)
            except Exception:
                ok = False
            self._applied.emit(device, (ok, done_text))

        self._run(work)

    def _apply_done(self, device, result):
        ok, done_text = result
        self._message = done_text if ok else "Камера не прийняла зміну"
        self.changed.emit()
        if ok:
            QTimer.singleShot(3000, self.poll)

    # --- the camera's microphone ------------------------------------------------------
    @Slot(bool)
    def setMicEnabled(self, on):
        if self.audioSupported:
            self._send(
                self._device, audio_commands(enabled=bool(on)), "Мікрофон увімкнено" if on else "Мікрофон вимкнено"
            )

    @Slot(int)
    def setMicVolume(self, volume):
        if self.audioSupported:
            self._send(self._device, audio_commands(volume=volume), "Гучність мікрофона змінено")

    @Slot(int)
    def setMicRate(self, rate):
        if self.audioSupported and int(rate) in AUDIO_RATES:
            self._send(self._device, audio_commands(rate=rate), "Якість звуку змінено")
