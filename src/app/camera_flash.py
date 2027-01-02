"""«Прошивка камери» without the network (owner, 2026-12-04): a USB-UART adapter or a CH341A programmer with a
SOIC-8 clip, step by step for someone who never did it. One step on the screen at a time; the station checks each
step by itself and says plainly what to fix; it saves the camera's own firmware before writing anything.

For now the SigmaStar SSC30KQ (with the IMX335) only. The programmer way is verified on a real camera (2026-12-24, WCH's
driver); the USB-UART way is NOT: the console prompt and the memory split are read from the camera itself and the station
stops when anything does not match.
"""

from __future__ import annotations

import ipaddress
import re
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_sensor
import flash_copies
import nor_layout as nl
from nor_layout import FlashError

PLATFORM = "ssc30kq"
BACKUP_BOOT_SIZE = 0x50000  # the boot loader and its settings: what the console can save in ~2 minutes

UART_STEPS = [
    {
        "key": "need",
        "title": "Що потрібно",
        "body": "• USB-UART адаптер (найпоширеніший — червоний «USB TO TTL» на CP2102; підійде й CH340, FTDI, PL2303)\n"
        "• 3 тонкі дроти й паяльник: на платі SSC30KQ UART — це маленькі площадки, до них треба припаяти дроти\n"
        "• мережевий кабель від камери до цього комп’ютера або до того ж роутера\n"
        "• живлення камери, яке можна вимкнути й увімкнути",
        "check": "",
    },
    {
        "key": "adapter",
        "title": "Вставте адаптер у USB комп’ютера",
        "body": "Станція сама побачить адаптер. Якщо за пів хвилини не побачила — Windows бракує драйвера адаптера "
        "(CP210x або CH340, «VCP-драйвер»): встановіть його з сайту виробника адаптера. Якщо на адаптері є "
        "перемикач 3,3 В / 5 В — поставте 3,3 В.",
        "check": "auto",
    },
    {
        "key": "wires",
        "title": "З’єднайте адаптер з камерою (живлення камери вимкнене)",
        "body": "На тильній стороні модуля SSC30KQ внизу плати, між радіатором і нижнім роз’ємом, є дві "
        "крихітні площадки RX1 і TX1 — припаяйте до них тонкі дроти. GND — нижній контакт лівого роз’єму "
        "(GND / SPEAKER / MIC / GND).\n"
        "• GND адаптера → GND камери\n• TXD адаптера → RX1 камери\n• RXD адаптера → TX1 камери\n"
        "Дріт VCC (3V3 / +5V) НЕ під’єднуйте: камера живиться від свого джерела.",
        "check": "",
    },
    {
        "key": "boot",
        "title": "Увімкніть живлення камери",
        "body": "Натисніть «Почати», потім увімкніть живлення камери. Станція слухає камеру й сама зупинить "
        "її завантаження — більше нічого натискати не треба. Якщо за хвилину нічого не відбулося, поміняйте "
        "місцями дроти TX і RX.",
        "check": "auto",
    },
    {
        "key": "network",
        "title": "Мережевий кабель",
        "body": "Під’єднайте мережевий кабель камери до цього комп’ютера або до того ж роутера, що й комп’ютер. "
        "Станція сама дасть камері адресу й перевірить зв’язок.",
        "check": "button",
    },
    {
        "key": "backup",
        "title": "Збереження рідної прошивки",
        "body": "Станція зберігає завантажувач і налаштування камери, щоб їх можна було повернути "
        "(близько 2 хвилин). Нічого не від’єднуйте.",
        "check": "auto",
    },
    {
        "key": "flash",
        "title": "Прошивка",
        "body": "Станція завантажує прошивку Uhiles, передає її камері й записує; кожну частину перевіряє двічі. "
        "Близько 5 хвилин. Не вимикайте камеру й комп’ютер.\n"
        "Налаштування, ключі й група камери зітруться: станція підготує її заново.",
        "check": "auto",
    },
    {
        "key": "done",
        "title": "Готово",
        "body": "Камера перезапускається з Uhiles. Від’єднайте адаптер; камеру лишіть у тій самій мережі, що й "
        "комп’ютер. Станція сама знайде її й додасть на головний екран (до 4 хвилин).",
        "check": "",
    },
]

CLIP_STEPS = [
    {
        "key": "need",
        "title": "Що потрібно",
        "body": "• програматор CH341A (чорний або зелений) з прищепкою SOIC-8\n"
        "• перемичка на програматорі — на контактах 1 і 2 (режим програмування; цифри видно знизу плати)\n"
        "• камера ВИМКНЕНА й від’єднана від живлення та мережі\n"
        "Це останній спосіб — для камери, яка зовсім не запускається.",
        "check": "",
    },
    {
        "key": "voltage",
        "title": "Програматор має працювати на 3,3 В",
        "body": "Мікросхема пам’яті камери працює від 3,3 В. Чорні CH341A (до версії 1.7) подають на неї сигнали "
        "5 В: зазвичай вона це витримує, але може й зіпсуватися. Найбезпечніше — зелений CH341A з перемикачем "
        "3,3 В / 5 В (поставте 3,3 В) або чорний, дороблений на 3,3 В. Станція не може виміряти напругу сама.",
        "check": "confirm",
    },
    {
        "key": "driver",
        "title": "Вставте програматор у USB",
        "body": "Станція сама побачить програматор. Перший раз Windows потрібен драйвер: натисніть «Поставити "
        "драйвер», завантажте CH341PAR від WCH, запустіть і натисніть INSTALL. Потім вийміть програматор "
        "з USB і вставте знову. Один раз на комп’ютер.",
        "check": "auto",
    },
    {
        "key": "clip",
        "title": "Надіньте прищепку на мікросхему пам’яті",
        "body": "Прищепку вставте в програматор у лівий слот із підписом «25xx». Мікросхема пам’яті на платі "
        "SSC30KQ — 8 ніжок, підпис на кшталт 25Q128; ніжку 1 показує виїмка або точка на корпусі. Червоний "
        "провід прищепки — до ніжки 1. Прищепка має сісти рівно на всі 8 ніжок. Живлення камери — вимкнене.",
        "check": "auto",
    },
    {
        "key": "backup",
        "title": "Збереження рідної прошивки",
        "body": "Станція читає всю мікросхему двічі й звіряє — так видно, що прищепка сидить надійно; копія "
        "зберігається на комп’ютері. Близько 5 хвилин. Не торкайтеся прищепки.",
        "check": "auto",
    },
    {
        "key": "flash",
        "title": "Прошивка",
        "body": "Станція ще раз звіряє мікросхему з копією, записує прошивку Uhiles, а наприкінці перечитує всю "
        "мікросхему. 10–15 хвилин. Не торкайтеся прищепки.\n"
        "Налаштування, ключі й група камери зітруться: станція підготує її заново.",
        "check": "auto",
    },
    {
        "key": "done",
        "title": "Готово",
        "body": "Зніміть прищепку, під’єднайте камеру до тієї самої мережі, що й комп’ютер, і увімкніть живлення. "
        "Станція сама знайде її й додасть на головний екран (до 4 хвилин).",
        "check": "",
    },
]


RESTORED = (
    "Зніміть прищепку, під’єднайте камеру до мережі й увімкніть живлення. На камері тепер усе так, як було в копії, "
    "разом з її налаштуваннями, ключами й групою."
)


# The step «Прошивка» of a camera whose settings name no sensor: nobody but the person can know it.
LOOK_SENSOR = (
    "\nПрошивка Uhiles лише для сенсора IMX335, а ця камера свого сенсора не називає. Перевірте напис на платі: з іншим "
    "сенсором вона лишиться без відео."
)

ASKED_S = 1.0  # after the warning about the sensor appears, a press of the usual button is a late second click


class AskSensor(FlashError):
    """The camera's settings name another sensor, and they may be old: written only after the person's word."""


class ReadAgain(FlashError):
    """The chip is not the one the copy was made of: nothing is written, back to the step of the copy."""


def serial_ports():
    """USB serial adapters now: [{name, label}]."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in list_ports.comports():
        if p.vid is None:
            continue
        if (p.vid, p.pid) == (0x0483, 0x5740):
            continue  # the radio (our TX16S script), not an adapter
        out.append({"name": p.device, "label": f"{p.description or p.device} ({p.device})"})
    return out


def local_ipv4():
    """The PC's own private IPv4 addresses with their networks."""
    try:
        import pc_adapters

        adapters = pc_adapters.read()
    except (ImportError, OSError):
        return []
    out = []
    for adapter in adapters:
        for address, mask in adapter.ipv4:
            ip = ipaddress.ip_address(address)
            if mask and ip.is_private and not ip.is_loopback and not ip.is_link_local:
                out.append((adapter.name, ipaddress.ip_interface(f"{address}/{mask}")))
    return out


def camera_address(pc: ipaddress.IPv4Interface) -> str:
    """An address for the camera next to the PC's: .253 (or .252 when the PC itself is .253)."""
    net = pc.network
    for last in (253, 252, 251):
        candidate = ipaddress.ip_address(int(net.network_address) + last)
        if candidate in net and candidate != pc.ip:
            return str(candidate)
    raise FlashError("Мережа комп’ютера занадто мала для камери")


class CameraFlash(QObject):
    changed = Signal()
    _done = Signal(str, object)

    def __init__(
        self,
        acquisition,
        backup_dir,
        run_async=True,
        serial_open=None,
        spi_open=None,
        ports=serial_ports,
        marks=None,
        ssh_key=None,
    ):
        super().__init__()
        # The station's SSH key (station_ssh_key): Uhiles takes no password, its first start reads this key and the
        # camera's id from U-Boot's settings (uh_keys / uh_id), written here with the boot settings.
        self._ssh_key = ssh_key
        # licences.Licences.use(device_id, macs, ours) -> "" or why not: asked right before a camera is written.
        self.licence = None
        self.cloud_release = None  # camera_release.CameraRelease (or None)
        # flash_mark.FlashRegistry: a camera flashed here is noted (its MAC from the boot settings), so it gets
        # this station's mark when it comes back (owner, 2026-12-05: only cameras flashed by us are trusted).
        self._marks = marks
        self._acq = acquisition
        self._backup_dir = Path(backup_dir)
        self._run_async = run_async
        self._serial_open = serial_open
        self._spi_open = spi_open
        self._ports_fn = ports
        self._way = ""
        self._step = 0
        self._busy = False
        self._message = ""
        self._ok = True
        self._progress = -1.0
        self._log = ""
        self._ports = []
        self._clip_seen = False
        self._no_driver = False  # the programmer is plugged in, Windows has no driver for it
        self._driver_tried = False
        self._confirmed = False
        self._session = None
        self._port = None
        self._env = {}
        self._flash = (None, 0)
        self._backup_path = ""
        self._no_sensor = False  # the camera that was read names no sensor (LOOK_SENSOR)
        self.network_copies = lambda: None  # the folder of the copies read over the network (camera_flash_backup)
        self._clock, self._asked_at = time.monotonic, 0.0
        self._forget_chip()
        self._done.connect(self._finish)
        self._timer = QTimer(self)
        self._timer.setInterval(1500)
        self._timer.timeout.connect(self.refresh)

    # --- QML ----------------------------------------------------------------------------------------------
    @Property(str, notify=changed)
    def way(self):
        return self._way

    @Property("QVariantList", notify=changed)
    def steps(self):
        steps = UART_STEPS if self._way == "uart" else CLIP_STEPS if self._way == "clip" else []
        if self._restored:
            steps = [dict(s, body=RESTORED) if s["key"] == "done" else s for s in steps]
        if self._no_sensor:
            steps = [dict(s, body=s["body"] + LOOK_SENSOR) if s["key"] == "flash" else s for s in steps]
        return [
            dict(s, index=i, state=("done" if i < self._step else "active" if i == self._step else "todo"))
            for i, s in enumerate(steps)
        ]

    @Property(int, notify=changed)
    def step(self):
        return self._step

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(bool, notify=changed)
    def messageOk(self):
        return self._ok

    @Property(float, notify=changed)
    def progress(self):
        return self._progress

    @Property(str, notify=changed)
    def log(self):
        return self._log[-6000:]

    @Property("QVariantList", notify=changed)
    def adapters(self):
        return list(self._ports)

    @Property(bool, notify=changed)
    def programmerSeen(self):
        return self._clip_seen

    @Property(bool, notify=changed)
    def driverMissing(self):
        """The programmer is there, its Windows driver is not."""
        return self._no_driver

    @Property(str, notify=changed)
    def backupPath(self):
        return self._backup_path

    @Property("QVariantList", notify=changed)
    def copies(self):
        """The saved copies of the camera under the clip: each can be written back instead of a new firmware."""
        return [copy.label for copy in self._copies]

    @Property(bool, notify=changed)
    def restored(self):
        """A saved copy was written back: the station knows this camera, there is nothing to look for."""
        return self._restored

    @Property(bool, notify=changed)
    def sensorAsked(self):
        """The warning about the sensor is on the screen: only flashAnyway() confirms it."""
        return self._sensor_asked

    @Slot()
    def flashAnyway(self):
        """«Все одно прошити» under the warning about the sensor."""
        if self._sensor_asked and not self._busy and self._current_key() == "flash":
            self._sensor_yes = True
            self._go_on()

    @Slot(int)
    def restoreCopy(self, index):
        if not self._busy and self._current_key() == "flash" and 0 <= index < len(self._copies):
            copy = self._copies[index]
            self._run("flash", lambda: self._clip_restore(copy))

    @Property(str, notify=changed)
    def suggestion(self):
        """Which way fits what is plugged in now: the programmer wins (it is the rescue)."""
        return "clip" if self._clip_seen else ("uart" if self._ports else "")

    @Slot()
    def open(self):
        self.refresh()
        self._timer.start()

    @Slot()
    def close(self):
        self._timer.stop()
        if not self._busy:
            self._release()

    @Slot()
    def refresh(self):
        try:
            ports = self._ports_fn()
        except Exception:
            ports = []
        try:
            import ch341a

            clip = ch341a.present()
            no_driver = clip and ch341a.driver_missing()
        except Exception:
            clip = no_driver = False
        if (ports, clip, no_driver) != (self._ports, self._clip_seen, self._no_driver):
            self._ports, self._clip_seen, self._no_driver = ports, clip, no_driver
            self._driver_tried = False  # plugged in anew, or its driver came: worth another try
            self.changed.emit()
        if self._busy:
            return
        key = self._current_key()
        if key == "adapter" and self._ports:
            self._advance("Адаптер видно: " + self._ports[0]["label"])
        elif key == "driver":
            self._watch_driver()

    def _watch_driver(self):
        """«Вставте програматор у USB»: says by itself that the driver is missing and goes on by itself when it came.
        One try for each plugging in: the text does not blink."""
        from ch341a import NO_DRIVER

        if self._no_driver:
            if self._message != NO_DRIVER:
                self._say(NO_DRIVER, False)
        elif not self._clip_seen:
            if not self._ok:
                self._say("", True)
        elif not self._driver_tried:
            self._driver_tried = True
            self._run("driver", self._check_programmer)

    @Slot(str)
    def begin(self, way):
        if self._busy or way not in ("uart", "clip"):
            return
        self._release()
        self._way, self._step, self._confirmed = way, 0, False
        self._forget_chip()
        self._say("", True)
        self._progress = -1.0
        self._backup_path = ""
        self.changed.emit()

    @Slot()
    def back(self):
        if self._busy:
            return
        if self._step > 0:
            self._step -= 1
        else:
            self._way = ""
            self._release()
        self._sensor_asked = self._sensor_yes = False
        self._say("", True)

    @Slot()
    def next(self):
        """The pilot's «Далі» / «Спробувати ще раз»: runs the step's check, or moves on. Never the answer to the
        warning about the sensor: the second click of a double click comes here."""
        if self._busy or (self._sensor_asked and self._clock() - self._asked_at < ASKED_S):
            return
        self._go_on()

    def _go_on(self):
        key = self._current_key()
        actions = {
            ("uart", "boot"): self._uart_boot,
            ("uart", "network"): self._uart_network,
            ("uart", "backup"): self._uart_backup,
            ("uart", "flash"): self._uart_flash,
            ("clip", "driver"): self._check_programmer,
            ("clip", "clip"): self._clip_identify,
            ("clip", "backup"): self._clip_backup,
            ("clip", "flash"): self._clip_flash,
        }
        if (self._way, key) == ("uart", "adapter") and not self._ports:
            self._say(
                "Адаптер ще не видно. Вставте його в USB; якщо не з’являється — потрібен драйвер CH340 / CP2102.", False
            )
            return
        if (self._way, key) == ("clip", "voltage") and not self._confirmed:
            self._say("Прочитайте попередження про напругу й позначте «Зрозуміло, продовжити».", False)
            return
        action = actions.get((self._way, key))
        if action is None:
            self._advance("")
        else:
            self._run(key, action)

    @Slot(bool)
    def confirmVoltage(self, yes):
        self._confirmed = bool(yes)
        self.changed.emit()

    @Property(bool, notify=changed)
    def voltageConfirmed(self):
        return self._confirmed

    @Slot()
    def openDriverTool(self):
        """WCH's own CH341 driver from its site (what most guides install): the pilot runs it once."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl("https://www.wch-ic.com/downloads/CH341PAR_EXE.html"))

    @Slot()
    def openBackupFolder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        self._backup_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._backup_dir)))

    # --- the machinery ---------------------------------------------------------------------------------------
    def _current_key(self):
        steps = self.steps
        return steps[self._step]["key"] if 0 <= self._step < len(steps) else ""

    def _forget_chip(self):
        self._now = self._original = (
            b""  # what the chip held when read; what the camera's loader and settings come from
        )
        self._copies = []
        self._no_sensor = False
        self._sensor_asked = self._sensor_yes = False
        self._began = False  # this chip has been written to since it was read
        self._restored = False

    def _say(self, text, ok):
        self._message, self._ok = text, ok
        self.changed.emit()

    def _advance(self, text):
        if self._step < len(self.steps) - 1:
            self._step += 1
        self._driver_tried = False
        self._progress = -1.0
        self._say(text, True)

    def _append_log(self, text):
        self._log = (self._log + text)[-20000:]

    def _set_progress(self, done, total):
        self._progress = done / total if total else -1.0

    def _run(self, key, work):
        self._busy = True
        self._sensor_asked = False
        self._progress = -1.0
        self._say("", True)

        def body():
            try:
                result = ("ok", work())
            except ReadAgain as exc:
                result = ("again", str(exc))
            except AskSensor as exc:
                result = ("ask", str(exc))
            except FlashError as exc:
                result = ("fail", str(exc))
            except Exception as exc:  # anything unexpected stops the step, never half-silently
                result = ("fail", f"Непередбачена помилка: {exc}")
            self._done.emit(key, result)

        if self._run_async:
            threading.Thread(target=body, name="camera-flash", daemon=True).start()
        else:
            body()

    def _finish(self, key, result):
        kind, value = result
        if kind == "info":  # the camera started talking: the wires are right
            self._say("Камера заговорила — зупиняю завантаження…", True)
            return
        self._busy = False
        if kind == "ok":
            if key == self._current_key():
                self._advance(value or "")
            else:
                self._say(value or "", True)
        else:
            if kind == "again":
                self._forget_chip()
                self._step = next(i for i, s in enumerate(self.steps) if s["key"] == "backup")
            self._sensor_asked, self._asked_at = kind == "ask", self._clock()
            self._progress = -1.0
            self._say(value, False)
        self.changed.emit()

    def _release(self):
        if self._port is not None:
            try:
                self._port.close()
            except Exception:
                pass
        self._port = None
        self._session = None
        if getattr(self, "_spi", None) is not None:
            try:
                self._spi.close()
            except Exception:
                pass
            self._spi = None

    def _backup_file(self, chip, suffix):
        self._backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        safe = "".join(c if c.isalnum() else "-" for c in (chip or "chip"))
        return self._backup_dir / f"{PLATFORM}-{safe}-{stamp}-{suffix}.bin"

    def _package(self):
        """Uhiles, the only firmware the station puts on a camera (owner, 2026-12-08)."""
        return nl.unpack_firmware(self._acq.fetch_own_bytes(PLATFORM), PLATFORM)

    def _first_start(self):
        """U-Boot settings Uhiles reads at its first start: the station's key (no password on our image) and a new id
        for the camera. Without the key the camera could never be logged into: nothing is written then. And the sensor
        whose driver Uhiles starts: it knows only the bare name, an old «imx307», «imx335_mipi» or «auto» = no video."""
        import uuid

        import station_ssh_key

        line = self._ssh_key.public_line() if self._ssh_key is not None else ""
        if not line:
            raise FlashError(
                "Windows не відкриває сховище паролів, де лежить ключ станції до камер: прошивку не записую, спробуйте ще раз."
            )
        return {
            "uh_keys": station_ssh_key.env_keys([line]),
            "uh_id": uuid.uuid4().hex,
            "sensor": camera_sensor.SENSOR,
        }

    # --- the console ------------------------------------------------------------------------------------------
    def _uart_boot(self):
        from uboot_console import SerialPort, UbootSession, parse_flash

        if not self._ports:
            raise FlashError("Адаптер не видно: вставте його в USB")
        self._release()
        opener = self._serial_open or SerialPort
        self._port = opener(self._ports[0]["name"])
        self._session = UbootSession(self._port, log=self._append_log)
        self._session.interrupt(90, on_boot=lambda: self._done.emit("boot", ("info", "")))
        chip, size = parse_flash(self._session.run("sf probe 0", 10))
        self._flash = (chip, size)
        self._env = nl.parse_printenv(self._session.run("printenv", 10))
        check_chip(self._env)  # stops here when U-Boot names another chip: Uhiles is built for one
        self._no_sensor = not camera_sensor.plain(self._env.get("sensor"))
        self._sensor_yes = False  # powered on anew: another camera may be on the wires
        nl.check_size(size)
        nl.memory_split(self._env)  # stops here when the memory split is unknown
        return f"Завантажувач зупинено. Пам’ять камери: {chip or 'SPI NOR'}, {size // nl.MIB} МБ."

    def _uart_network(self):
        s = self._session
        candidates = local_ipv4()
        if not candidates:
            raise FlashError("У комп’ютера немає локальної мережі: під’єднайте його до роутера або кабелем до камери")
        last = ""
        for _name, pc in candidates:
            cam = camera_address(pc)
            s.run(f"setenv ipaddr {cam}")
            s.run(f"setenv netmask {pc.netmask}")
            s.run(f"setenv serverip {pc.ip}")
            out = s.run(f"ping {pc.ip}", 15)
            last = out
            if "is alive" in out:
                self._net = (str(pc.ip), cam)
                return f"Зв’язок є: камера {cam}, комп’ютер {pc.ip}."
        raise FlashError(
            "Камера не бачить комп’ютер по мережі. Перевірте кабель (індикатор на гнізді має світитися). "
            + ("" if "alive" in last else "Якщо кабель напряму до ПК — у Windows може бути потрібна адреса вручну.")
        )

    def _uart_backup(self):
        s = self._session
        out = s.run(f"sf read {nl.LOAD_ADDR:#x} 0 {BACKUP_BOOT_SIZE:#x}", 20)
        if not _said_ok(out):
            raise FlashError(
                "Камера не прочитала свій завантажувач (немає «OK» у відповіді): копію не зроблено, нічого не "
                "записано. Натисніть «Спробувати ще раз»."
            )
        data = bytearray()
        chunk = 0x4000
        for off in range(0, BACKUP_BOOT_SIZE, chunk):
            text = s.run(f"md.b {nl.LOAD_ADDR + off:#x} {chunk:#x}", 60)
            data += _parse_md(text, nl.LOAD_ADDR + off, chunk)
            self._set_progress(off + chunk, BACKUP_BOOT_SIZE)
            self.changed.emit()
        if not nl.env_in(bytes(data)):
            raise FlashError(
                "У копії немає налаштувань завантаження камери на звичному місці (0x40000): це інша плата або "
                "копія пошкоджена. Станція нічого не записала. Надішліть розробникам журнал з вікна прошивки."
            )
        path = self._backup_file(self._flash[0], "boot")
        path.write_bytes(bytes(data))
        self._backup_path = str(path)
        return f"Збережено: {path.name}"

    def _uart_flash(self):
        from tftp_server import TftpServer
        from uboot_console import parse_crc, quote

        s = self._session
        if not self._backup_path:
            raise FlashError("Спершу збережіть копію завантажувача камери (попередній крок)")
        self._sensor_ok(self._env)
        self._licence_ok(self._env)
        kernel, rootfs = self._package()
        first_start = self._first_start()
        layout = nl.layout_for(self._flash[1], kernel, rootfs)
        names = {f"uImage.{PLATFORM}": kernel, f"rootfs.squashfs.{PLATFORM}": rootfs}
        # Windows Firewall blocks the camera's download by default: one rule for the station, asked once.
        from firewall_rule import ensure_tftp_allowed

        if ensure_tftp_allowed() == "declined":
            self._append_log("Брандмауер Windows: дозвіл не додано (передача може не пройти).")
        try:
            server = TftpServer(names, host=self._net[0]).start()
        except OSError as exc:
            raise FlashError(
                "Станція не змогла відкрити передачу файлів (порт 69): закрийте інші TFTP-програми й "
                "дозвольте FPV Uhyliant у брандмауері Windows."
            ) from exc
        try:
            commands = nl.install_commands(
                layout, f"uImage.{PLATFORM}", kernel, f"rootfs.squashfs.{PLATFORM}", rootfs, self._flash[1]
            )
            for i, (command, crc) in enumerate(commands):
                timeout = 240 if command.startswith(("tftpboot", "sf erase", "sf write")) else 60
                out = s.run(command, timeout)
                if command.startswith("tftpboot") and "Bytes transferred" not in out:
                    raise FlashError(
                        "Камера не отримала файл з комп’ютера. Брандмауер Windows міг заблокувати передачу: "
                        "дозвольте FPV Uhyliant у брандмауері й натисніть «Спробувати ще раз»."
                    )
                if crc is not None and parse_crc(out) != crc:
                    raise FlashError("Контрольна сума не збіглася — нічого страшного, натисніть «Спробувати ще раз».")
                self._set_progress(i + 1, len(commands))
                self.changed.emit()
        finally:
            server.stop()
        wanted = dict(nl.boot_settings(self._env, layout), **first_start)
        for name, value in wanted.items():
            if self._env.get(name) != value:
                out = s.run(f"setenv {name} {quote(value)}")
                if _said_error(out):
                    raise FlashError(f"Камера не прийняла налаштування «{name}»: {out.strip()[:120]}")
        for name in self._env:
            if name not in wanted:
                s.run(f"setenv {name}")  # no value = removed (what two copies of the firmware kept there)
        out = s.run("saveenv", 30)
        if _said_error(out) or not (_said_ok(out) or "done" in out.lower()):
            raise FlashError(
                "Камера не підтвердила збереження налаштувань завантаження. Не вимикайте її й натисніть "
                "«Спробувати ще раз»: прошивка вже записана, лишилося зберегти налаштування."
            )
        for name in ("bootcmd", "bootargs", "sensor"):
            got = nl.parse_printenv(s.run(f"printenv {name}", 10)).get(name, "").strip()
            if got != wanted[name]:
                raise FlashError(
                    f"Після збереження камера показує інше «{name}», ніж записано. Не вимикайте її й натисніть "
                    "«Спробувати ще раз»."
                )
        self._note_flashed(self._env)
        self._port.write(b"reset\r")
        self._release()
        return "Прошивку записано й перевірено. Камера перезапускається."

    def _sensor_ok(self, env):
        """Here only U-Boot's setting can be read, no running driver: another sensor in it may be left from before
        (camera_sensor), so it is a warning, and the person who sees the board decides."""
        sensor = camera_sensor.other((env or {}).get("sensor"))
        if sensor and not self._sensor_yes:
            raise AskSensor(
                f"У налаштуваннях камери записано сенсор {sensor.upper()}, а прошивка Uhiles лише для IMX335. Запис може "
                "бути старим. Якщо в камері справді IMX335, натисніть «Все одно прошити»; з іншим сенсором вона "
                "лишиться без відео. Поки нічого не записано."
            )

    def _licence_ok(self, env):
        """A new camera spends one licence (licences.py), a bound one nothing; refused = nothing is written."""
        if self.licence is None:
            return
        from camera_identity import normalize_mac

        mac = normalize_mac((env or {}).get("ethaddr", ""))
        refused = self.licence("", [mac] if mac else [], False)
        if refused:
            raise FlashError(refused)
        # Uhiles goes back on the camera: a cloud release still waiting for it is dropped (camera_release).
        hook = getattr(self.cloud_release, "uhiles_written", None)
        if callable(hook):
            try:
                hook("", [mac] if mac else [], "")
            except Exception:  # noqa: BLE001 - only the cloud's note
                pass

    def _note_flashed(self, env):
        """The camera was flashed from scratch here: its MAC (U-Boot's ethaddr; none = only a camera found within
        half an hour matches) is noted, so «Підготовка камери» writes this station's mark onto it."""
        if self._marks is None:
            return
        from camera_identity import normalize_mac

        mac = normalize_mac((env or {}).get("ethaddr", ""))
        self._marks.add_pending("", [mac] if mac else [], self._way or "adapter")

    # --- the programmer -----------------------------------------------------------------------------------------
    def _open_spi(self):
        import ch341a

        if getattr(self, "_spi", None) is None:
            opener = self._spi_open or ch341a.open_programmer
            self._spi = opener()
        return ch341a.SpiNor(self._spi)

    def _check_programmer(self):
        self._open_spi()
        return "Програматор готовий."

    def _clip_identify(self):
        name, size = self._open_spi().identify()
        self._flash = (name, size)
        return f"Мікросхема: {name}, {size // nl.MIB} МБ."

    def _clip_backup(self):
        nor = self._open_spi()
        size = self._flash[1]

        def progress(done, total, half):
            self._set_progress((half * total + done) / (2 * total), 1)
            self.changed.emit()

        first = nor.read(0, size, lambda d, t: progress(d, t, 0))
        second = nor.read(0, size, lambda d, t: progress(d, t, 1))
        if first != second:
            raise FlashError(
                "Два читання не збіглися: прищепка сидить ненадійно. Притисніть її рівніше й спробуйте ще раз."
            )
        if first.count(0xFF) == len(first) or first.count(0) == len(first):
            raise FlashError("Мікросхема читається порожньою: прищепка не дістає до ніжок. Перевірте її.")
        began_before = flash_copies.unfinished(first, self._backup_dir)
        saved = began_before.read_bytes() if began_before else b""
        original = first if nl.env_in(first) or not saved else saved
        check_chip(nl.env_in(original))  # another chip: no step to the writing at all
        path = self._backup_file(self._flash[0], "part" if began_before else "full")
        path.write_bytes(first)
        if path.read_bytes() != first:
            raise FlashError("Копія на диску не збіглася з прочитаним: перевірте диск комп’ютера й спробуйте ще раз.")
        self._now, self._original = first, original
        self._no_sensor = not camera_sensor.plain((nl.env_in(original) or {}).get("sensor"))
        self._backup_path = str(began_before or path)
        self._copies = flash_copies.saved_copies(first, original, self._backup_dir, self.network_copies())
        if began_before:
            return "Минулий запис не дійшов до кінця. Рідна прошивка збережена ще тоді: можна записувати знову."
        return f"Копію збережено: {path.name}"

    def _clip_flash(self):
        env = nl.env_in(self._original)
        check_chip(env)
        self._sensor_ok(env)
        self._licence_ok(env)
        kernel, rootfs = self._package()
        image = nl.compose_image(self._original, kernel, rootfs, self._first_start())
        written = self._put(image)
        self._note_flashed(env)
        return f"Прошивку записано, всю мікросхему звірено ({written} блоків)."

    def _clip_restore(self, copy):
        """A saved copy of this camera back onto its chip, as it was: settings, keys, id."""
        try:
            image = copy.path.read_bytes()
        except OSError as exc:
            raise FlashError("Копію не вдалося прочитати з диска. Виберіть іншу.") from exc
        env = nl.env_in(image)
        if len(image) != len(self._now) or not env or not flash_copies.same_camera(self._original, image):
            raise FlashError("Ця копія не від цієї камери або пошкоджена: нічого не записано. Виберіть іншу.")
        check_chip(env)
        if any(name.startswith("uh_") for name in env):  # Uhiles was on it; the factory's own firmware costs no licence
            self._licence_ok(env)
        self._put(image)
        self._restored = True
        return "Копію записано, всю мікросхему звірено."

    def _put(self, image) -> int:
        """The whole chip = this image. Before the first erase: the chip is still the one the copy was made of; after
        the last block: the whole chip is compared, and what differs is written again (a clip that slips may erase a
        block nobody asked for)."""
        nor = self._open_spi()

        def shown(text):
            self._progress = -1.0
            self._say(text, True)
            return lambda done, total: (self._set_progress(done, total), self.changed.emit())

        nor.check_writable()
        now = nor.read(0, len(image), shown("Звіряю мікросхему з копією…"))
        if now != self._now and not (self._began and flash_copies.same_camera(now, self._original)):
            raise ReadAgain(
                "На мікросхемі не те, що в щойно збереженій копії: прищепка зрушила або вона на іншій камері. Нічого не "
                "записано. Перевірте прищепку й збережіть копію ще раз."
            )
        good = Path(self._backup_path)
        flash_copies.begin(good)
        self._began = True
        written = 0
        for _ in range(3):
            written += nor.write_image(image, now, shown("Записую. Не торкайтеся прищепки й не вимикайте комп’ютер…"))
            now = nor.read(0, len(image), shown("Перечитую всю мікросхему…"))
            if now == image:
                flash_copies.end(good)
                self._began = False
                return written
        raise FlashError(
            "Мікросхема не збіглася із записаним. Камеру не вмикайте: поправте прищепку й натисніть «Спробувати ще раз»."
        )


def check_chip(env) -> None:
    """U-Boot's own «soc» setting (OpenIPC boards keep it) must not name another whole chip: these paths write the
    SSC30KQ image and its memory split, and a wrong one can brick a board (audits 2.1.37 and 2.1.48, universality rule;
    the search refuses the same cameras). The sensor is asked before our image is written (CameraFlash._sensor_ok).
    Nothing or only a family («ssc33x», «auto») proves nothing: the memory split and the settings block are checked
    after."""
    soc = str((env or {}).get("soc", "")).strip().lower()
    if soc and soc != PLATFORM and not soc.endswith("x"):
        raise FlashError(
            f"Чип цієї камери — {soc.upper()}: прошивки Uhiles для нього немає, нічого не записано. "
            "Цей спосіб розрахований лише на SSC30KQ."
        )


def _said_ok(text: str) -> bool:
    """U-Boot's `sf read` / `saveenv` end with "OK" when they worked."""
    return re.search(r"\bOK\b", text or "") is not None and not _said_error(text)


def _said_error(text: str) -> bool:
    return re.search(r"error|fail|unknown command|usage:|not found", text or "", re.I) is not None


def _parse_md(text: str, base: int, size: int) -> bytes:
    """Bytes from U-Boot's `md.b` dump ("21000000: 27 05 19 56 ...    '..V")."""
    out = bytearray()
    expected = base
    for line in text.replace("\r", "").split("\n"):
        head, sep, rest = line.partition(":")
        if not sep:
            continue
        try:
            addr = int(head.strip(), 16)
        except ValueError:
            continue
        if addr != expected:
            raise FlashError("Камера передала копію з пропуском — натисніть «Спробувати ще раз»")
        values = []
        for token in rest.split()[:16]:
            if len(token) != 2:
                break
            try:
                values.append(int(token, 16))
            except ValueError:
                break
        out += bytes(values)
        expected += len(values)
    if len(out) != size:
        raise FlashError("Камера передала неповну копію — натисніть «Спробувати ще раз»")
    return bytes(out)
