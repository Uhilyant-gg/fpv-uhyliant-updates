"""«Додавання камери» (owner, 2026-12-05, option «А»): one window from «found» to «on the home screen».

A camera a search finds (new, deleted and found again, or one that lost the station's trust) waits in «Пристрої»
with one «Додати». The window then runs by itself, step after step:

  1. «Перевірка камери»  — camera_prepare reads the camera (the station's signed mark, its id);
  2. «Прошивка з нуля»   — only when the camera is not flashed by this station / its group: ONE question first,
                          («Камеру буде прошито прошивкою Uhiles з нуля…»; Uhiles is the only firmware the station
                          puts on a camera: owner, 2026-12-08), then camera_reflash over
                          the network; when that cannot work the window itself shows the adapter / programmer steps
                          (CameraFlashPanel) and goes on when the flashed camera is found;
  3. «Підготовка»       — camera_prepare: mark, own password, agent, guard, «forget», id (the camera reaches the home
                          screen only when all of it is done: owner, 2026-12-07);
  4. «Перевірка відео»;
  5. «Камера на головному екрані».

The official OpenIPC firmware (2026-12+) has no factory password (owner, 2026-12-06, option «А»): it waits until
a PERSON accepts its licence and sets a password on its own page (the page itself says no automation may accept
it). The window then shows «Перше налаштування камери»: the password the station made for this camera (copied
with one click), «Відкрити сторінку камери», and waits; once the page is done the station logs in with that
password by itself. After the station's own flash (token in U-Boot: camera_refind) the camera is looked for in
this PC's networks wherever it came back. A camera set up with a password the station does not know: the window
asks to reset it on its page (or the adapter), and goes on by itself.

«Оновити» (owner, 2026-12-07 «Б»): a camera of ours (flashed by this station or its group) on an OLDER build of the
pinned family stays on the home screen with «Є нова прошивка · Оновити»; one press opens this window for it with ONE
question (what happens, ~5 min, props off), then the same network flash with the pinned build of the SAME family (the
token, the station's mark, «Підготовка» afterwards); the camera never leaves the home screen. Only on the ground,
never by itself.

A failure says a short reason and offers ONE action (try again / flash with the adapter / close); the camera goes
back to «Пристрої». Nothing is asked that the station can find out itself.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

import camera_copies
import camera_refind
import camera_reflash
import camera_sensor
import update_timing
from camera_prepare import KEY_TROUBLES

STEPS = (
    ("check", "Перевірка камери"),
    ("flash", "Прошивка з нуля"),
    ("claim", "Перше налаштування камери"),
    ("prepare", "Підготовка камери"),
    ("video", "Перевірка відео"),
    ("trial", "Перевірка нової прошивки"),  # only a camera with two copies of the firmware (camera_copies)
    ("home", "Камера на головному екрані"),
)
QUESTION = "Камеру буде прошито прошивкою Uhiles з нуля, усе на ній зітреться. Дрон має стояти на землі. Продовжити?"
QUESTION_ADAPTER = "Камеру буде прошито прошивкою Uhiles з нуля, все на ній зітреться. Продовжити?"
PLATFORM = "ssc30kq"
WAIT_S = 420.0  # after a flash: the camera writes it and boots again (owner's SSC30KQ, 2026-12-10: ~4 min)
CHECK_S = 90.0  # the first look at the camera
TICK_MS = 3000
CLOCK_MS = 1000  # the seconds in «Камера перезапускається · N с» move on so often
REFIND_AFTER_S = 40.0  # after a flash: the camera is looked for elsewhere (quietly) when its address does not answer
REFIND_EVERY_S = 15.0
# The usual time from the flash's hand-off to the camera answering again (owner's update 2026-12-10: ~4 min: SSH goes
# at sysupgrade's RAM hand-off, the writing goes on, then the boot). Only after it the window says the camera is late
# and that it is looked for elsewhere; before, the search runs without alarming anyone.
REBOOT_EXPECT_S = 240.0
LOG_LINES = 200  # camera-updates.log keeps the newest lines only
LOOK_AGAIN_S = 15.0  # a camera silent at the first look is looked at again by itself this often (window open)
RESET_EVERY_S = 10.0  # waiting for a reset on the camera's page: looked at again so often

TEXT = {
    "confirm": "Камеру прошила не ця станція (і не станція вашої групи). Щоб їй довіряти, станція прошиє її сама. "
    "Спершу вона збереже повну копію старої флешки камери на цей ПК.",
    "confirm-adapter": "По мережі цю камеру прошити не можна. Станція покаже, як прошити її через адаптер або програматор.",
    "done": "✓ Камера на головному екрані",
    "adapter": "Прошийте камеру через адаптер або програматор. Після прошивки станція знайде її й продовжить сама.",
    "claim": "Камера з новою прошивкою OpenIPC чекає першого налаштування. Його робить людина на сторінці камери: "
    "прочитайте й прийміть ліцензію, вставте пароль станції в обидва поля й збережіть. Далі станція продовжить сама.",
    "reset": "Камеру вже налаштовано з паролем, якого станція не знає. Скиньте її до заводських налаштувань на її "
    "сторінці — станція побачить це й продовжить сама. Або прошийте її через адаптер.",
    "reset-claim": "Камера не приймає пароль станції: на її сторінці, мабуть, вписано інший. Скиньте її до заводських "
    "налаштувань на її сторінці й вставте пароль станції ще раз — далі станція продовжить сама.",
    "login": "Камеру вже налаштовано з паролем, якого станція не знає. Введіть пароль камери — станція увійде й "
    "продовжить сама.",
    "refind": "Шукаю камеру в мережі: після прошивки вона могла отримати іншу адресу…",
}
# After the flash (owner, 2026-12-08: «потрібно відображати реальні дії камери»): what happens, with the seconds.
AFTER = {
    "silent": "Камера ще не відповідає за адресою {host} · {s} с",
    "found": "Камеру знайдено за адресою {host}",
}
DETAIL = {
    "refind": "Шукаю її в мережах цього ПК і за іменем {mdns}: роутер міг дати їй іншу адресу, станція впізнає її за "
    "міткою, записаною перед прошивкою.",
    "wait": "Станція чекає, поки вона відповість. Перевірте живлення камери й мережу.",
}
# What camera-updates.log says for each step (the developer reads it on the owner's PC: how long each one took).
STEP_LOG = {
    "flash": "запис почато",
    "flashed": "камера пішла на перезапуск",
    "offline": "не відповідає",
    "failed": "не відповідає",
    "elsewhere": "шукаю за іншою адресою",
    "backup": "копію флешки збережено",
    "checked": "відповіла",
    "video": "перевірка відео",
    "trial": "камера перевіряє нову прошивку",
    "done": "готово",
}
FAIL = {
    "unreachable": "Камера не відповідає. Перевірте живлення й мережу.",
    "no-video": "Камера не віддає відео.",
    "no-access": "Станція не може увійти на камеру.",
    "not-flashed": "Камера не прошилась з нуля.",
    "archived-other": "На цій адресі відповідає камера з архіву.",
    "gone": "Камеру більше не видно в списку пристроїв.",
    "failed": "Не вдалося підготувати камеру.",
    "other-camera": "На цій адресі інша камера, не та, що прошивалась.",
    "no-vault": "Немає сховища паролів Windows: станції ніде зберегти пароль камери.",
}
LOGIN = {
    "refused": "Пароль не підійшов.",
    "unreachable": "Камера не відповідає. Перевірте живлення й мережу.",
    "no-vault": "Немає сховища паролів Windows: станції ніде зберегти пароль камери.",
}
UPDATE_QUESTION = "Оновити прошивку камери до {label}?"
UPDATE_TEXT = (
    "Станція сама запише нову прошивку по мережі й підготує камеру знову (≈5 хв). Камера перезапуститься, налаштування "
    "на ній буде записано заново. Дрон має стояти на землі: зніміть пропелери й не вимикайте живлення."
)
# Nothing named the camera's sensor, and Uhiles starts only the one driver (camera_sensor.to_correct).
NO_SENSOR = (
    "Сенсор цієї камери невідомий, а прошивка Uhiles лише для IMX335. Після прошивки може не бути картинки, а в рідкому "
    "випадку камера не вийде на зв’язок, і знадобиться програматор."
)
UPDATE_STEPS = {"flash": "Оновлення прошивки", "home": "Камера готова до польоту"}
# The window's steps while the station flashes over the network (owner, 2026-12-10, option «А»: plain Ukrainian, each
# with its state; done = with the seconds it took, the current one with a bar and the time left): (name while waiting
# or failed, while running, when done). The flash is three steps once it started (send / write / reboot); before it
# (the question) and on the adapter's way it is ONE step, «Прошивка з нуля» / «Оновлення прошивки».
FLASH_STEPS = ("send", "write", "reboot")
TITLES = {
    "check": ("Перевірка камери", "Перевіряю камеру…", "Камеру перевірено"),
    "send": ("Передача прошивки на камеру", "Передаю прошивку на камеру…", "Прошивку передано на камеру"),
    "write": ("Запис прошивки", "Записую прошивку…", "Прошивку записано"),
    "reboot": ("Перезапуск камери", "Камера перезапускається…", "Камера перезапустилась"),
    "prepare": ("Підготовка камери", "Готую камеру…", "Камеру підготовлено"),
    "video": ("Перевірка відео", "Перевіряю відео…", "Відео перевірено"),
    "trial": ("Перевірка нової прошивки", "Камера перевіряє нову прошивку…", "Нову прошивку підтверджено"),
}
TIMED = (
    "send",
    "write",
    "reboot",
    "prepare",
    "video",
    "trial",
)  # steps with a bar, a time left and the seconds they took
POWER = "⚠ Не вимикайте живлення камери"
CLOSE_WAIT = "Ще нічого не прошивається. Закриєте вікно — прошивання не почнеться."
STILL_ENDS = "Попереднє прошивання ще закінчується. Зачекайте кілька секунд і натисніть ще раз. "
CLOSE_NOTE = {
    True: "Вікно можна закрити: оновлення продовжиться, станція сама все доробить.",
    False: "Вікно можна закрити: станція сама все доробить, камера з’явиться на головному екрані.",
}
# After the update's flash: back and prepared within 7 min, else said with one action (the owner's camera needed ~4 min
# on 2026-12-10, so the old 4 min nearly said «не повернулась» about a camera that was fine).
UPDATE_WAIT_S = 420.0
NOT_BACK = (
    "Камера не повернулась після оновлення за 7 хв. Перевірте живлення камери й мережу — станція шукає її й на інших "
    "адресах."
)
ARMED = "Дрон може бути в польоті: оновлювати прошивку можна лише на землі."
FLOWN = "На цій камері зараз летять: оновити прошивку можна після посадки."
ACTION = {"retry": "Спробувати ще раз", "adapter": "Прошити через адаптер", "close": "Закрити"}
# Before «Прошивка з нуля» the station saves the whole old flash on the PC (camera_flash_backup, owner 2026-12-16).
BACKUP_SAVED = "Копію старої флешки камери збережено на ПК: {folder}"


class CameraAdd(QObject):
    changed = Signal()

    _checked = Signal(str, "QVariantMap")  # (kind, answer) from a background look at the camera

    def __init__(
        self,
        devices,
        prepare,
        reflash,
        clock=time.monotonic,
        timer=True,
        wait_s=WAIT_S,
        passwords=None,
        shell=None,
        marks=None,
        setup_check=lambda host: None,
        refind=None,
        open_url=None,
        copy_text=None,
        run_async=True,
        on_ours=None,
        log_path=None,
        times_path=None,
    ):
        self.belongs = (
            None  # main: a camera's record -> where it already is ({}: nowhere), camera_home.CameraHome.place
        )
        super().__init__()
        # How long each step took before (DATA/camera-update-times.json): the bar's estimate (update_timing).
        self._times = update_timing.StepTimes(times_path)
        self._net_flash = False  # the network flash started: the flash is shown as send / write / reboot
        self._step_key, self._step_at = "", 0.0  # the timed step running now, since when
        self._took = {}  # step -> seconds it took in this flash
        self._log_path = log_path  # DATA/camera-updates.log: one line per flash, the seconds of each step
        self._timeline = []  # [(seconds since the flash started, step)]
        self._timeline_at = 0.0
        self._logged_state = ""
        # «Наша (тестова)» chosen: the group's WireGuard hub is set up meanwhile (one «Так» from Windows, the person
        # is at the PC now), so the camera can fly over the internet once it is added (wireguard_hub).
        self._on_ours = on_ours
        self._devices, self._prepare, self._reflash = devices, prepare, reflash
        self._passwords, self._shell, self._marks = passwords, shell, marks
        self._setup_check = setup_check  # route_discovery.setup_pending: True = waits for its first setup
        self._refind = refind  # (device id, token, cancel) -> {'host', 'setup'} or {} (camera_refind.find)
        self._open_url, self._copy_text = open_url, copy_text
        self._run_async = run_async
        self._claim_host = ""
        self._claim_why = "claim"  # claim / reset / reset-claim: the text of the person's step
        self._claimed = False  # a first setup was done in this add
        self._copied = False
        self._looking = False  # a background look at the camera runs
        self._logging_in = False  # «Увійти»: the typed password is tried in the background
        self._relogin = False  # an added camera that refused the station: its password is asked (start)
        self._failed_time = 0.0
        self._login_error = ""
        self._knows_not = False  # «Не знаю пароль»: the reset / adapter advice instead of the field
        self._access = self._where = ""  # where the camera already is (camera_home), said beside the question
        self._looked_at = -1e9
        self._flashed_at = 0.0
        self._refound = False
        self._found_host = ""  # where the camera answered after the flash (said in the window)
        self._cancel = threading.Event()
        self._checked.connect(self._on_checked)
        self._clock, self._wait_s = clock, wait_s
        self._shown = False
        self._id = ""
        self._host = ""
        self._phase = ""  # check / confirm / flash / reboot / prepare / video / done / failed / adapter
        self._adapter_way = False  # the question leads to the adapter, not to the network flash
        self._skipped_flash = False
        self._flashed = False
        self._still_ends = False  # pressed while the flash the closed window gave up was still ending: nothing began
        self._backup_failed = False  # the copy of the old flash could not be made: the window asks what to do
        self._backup_folder = ""  # where that copy was saved (said in the window, «Відкрити папку»)
        self._updating = False  # «Оновити»: a camera on the home screen gets the pinned build of its family
        self._update_label = ""
        self._failed_at = ""  # the step that failed
        self._reason = ""
        self._action = ""
        self._deadline = 0.0
        prepare.changed.connect(self._update)
        prepare.progress.connect(self._progress)
        reflash.changed.connect(self._update)
        # camera_copies.CopiesWatch (or None); its «changed» is connected to _update where the station starts.
        self.copies = None
        self._on_trial = False  # the camera flashed last has two copies: its new firmware must prove itself
        self._proved = False  # … and has: the only way to «готово»
        self._copies_text = ""  # what the watch says of it meanwhile
        devices.changed.connect(self._update)
        self.changed.connect(self._track)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        self._seconds = QTimer(self)
        self._seconds.setInterval(CLOCK_MS)
        self._seconds.timeout.connect(self._second)
        if timer:
            self._timer.start()
            self._seconds.start()

    # --- what the window shows ------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def shown(self):
        return self._shown

    @Property(str, notify=changed)
    def deviceId(self):
        return self._id

    @Property(str, notify=changed)
    def name(self):
        item = self._item()
        return str(item.get("displayName") or item.get("name") or self._host or "Камера")

    @Property(str, notify=changed)
    def host(self):
        return self._host

    @Property(str, notify=changed)
    def phase(self):
        return self._phase

    @Property(bool, notify=changed)
    def updating(self):
        """This window updates a camera on the home screen («Оновити»), not adding a found one."""
        return self._updating

    @Property(bool, notify=changed)
    def asking(self):
        return self._phase == "confirm"

    @Property(str, notify=changed)
    def question(self):
        if self._updating and not self._adapter_way:
            return UPDATE_QUESTION.format(label=self._update_label or "нової версії")
        return QUESTION_ADAPTER if self._adapter_way else QUESTION

    @Property(str, notify=changed)
    def text(self):
        if self._phase == "failed":
            return self._reason
        if self._phase == "confirm":
            ends = STILL_ENDS if self._still_ends else ""
            if self._updating and not self._adapter_way:
                return ends + UPDATE_TEXT + self._unknown_sensor()
            text = TEXT["confirm-adapter"] if self._adapter_way else TEXT["confirm"] + self._unknown_sensor()
            return ends + (f"{self._where} {text}" if self._where else text)
        if self._phase in ("reboot", "prepare", "video", "trial") and self._copies_text:
            return self._copies_text
        if self._phase in ("check", "flash", "prepare", "video", "trial"):
            return ""  # the step itself says it (with its bar)
        if self._phase == "claim":
            return TEXT["claim"]
        if self._phase == "reset":
            if not self._knows_not:
                return f"{self._access} Або введіть її пароль." if self._access else TEXT["login"]
            return TEXT[self._claim_why if self._claim_why in ("reset", "reset-claim") else "reset"]
        after = self._after()
        if after:
            return after
        if self._phase == "done" and self._updating:
            return f"✓ Прошивку оновлено{' до ' + self._update_label if self._update_label else ''}: камера готова до польоту"
        return "" if self._phase == "reboot" else TEXT.get(self._phase, "")

    @Property(str, notify=changed)
    def detail(self):
        """A grey line under the text: the camera's own words while it writes, or what the station does about it."""
        if self._phase == "flash":
            return ""  # the camera's own (English) lines are never shown: its step is said in Ukrainian
        if self._phase == "reboot":
            if self._found_host or self._seconds_since_flash() < REBOOT_EXPECT_S:
                return ""  # the reboot's own step, with its bar and the power warning, says it
            if self._refind is not None and (self._looking or self._token()):
                return DETAIL["refind"].format(mdns=camera_refind.MDNS_NAMES[0])
            return DETAIL["wait"]
        if self._phase in ("prepare", "video") and self._flashed and self._found_host:
            return AFTER["found"].format(host=self._found_host)
        return ""

    @Property(int, notify=changed)
    def percent(self):
        """How far the camera's current step is (0–100), -1 when it does not say (the window then shows a spinner)."""
        if self._phase != "flash":
            return -1
        try:
            return int((self._reflash.stateFor(self._id) or {}).get("percent", -1))
        except (TypeError, ValueError):
            return -1

    def _seconds_since_flash(self) -> int:
        return max(0, int(self._clock() - self._flashed_at)) if self._flashed else 0

    def _after(self) -> str:
        """After the flash: «записує й перезапускається · N с» (the usual time, the search runs quietly) → «ще не
        відповідає за адресою X» → «знайдено за адресою X» → «перевіряю прошивку»."""
        if not self._flashed or self._phase not in ("reboot", "prepare"):
            return ""
        seconds = self._seconds_since_flash()
        if self._phase == "prepare":
            return ""
        if self._found_host:
            return AFTER["found"].format(host=self._found_host)
        if seconds >= REBOOT_EXPECT_S and self._host:
            return AFTER["silent"].format(host=self._host, s=seconds)
        return ""  # usual: the reboot's step with its bar

    @Slot()
    def _second(self):
        if self._shown and self._phase in ("reboot", "prepare") and self._flashed:
            self.changed.emit()  # the seconds move on

    @Property(str, notify=changed)
    def claimPassword(self):
        """The password the person types on the camera's first-setup page (made and stored by the station)."""
        if self._phase != "claim" or self._passwords is None:
            return ""
        return self._passwords.claim_password(self._id)

    @Property(bool, notify=changed)
    def asksLogin(self):
        """The camera refused every password the station knows: «Введіть пароль камери» + «Не знаю пароль»."""
        return self._phase == "reset" and not self._knows_not

    @Property(bool, notify=changed)
    def loggingIn(self):
        return self._logging_in

    @Property(str, notify=changed)
    def loginError(self):
        return self._login_error

    @Property(str, notify=changed)
    def pageHost(self):
        """The camera's address for «Відкрити сторінку камери» (where it waits for its first setup)."""
        return self._claim_host or self._host

    @Property(bool, notify=changed)
    def copied(self):
        return self._copied

    @Property(str, notify=changed)
    def action(self):
        return self._action if self._phase == "failed" else ""

    @Property(str, notify=changed)
    def actionText(self):
        return ACTION.get(self.action, "")

    @Property(bool, notify=changed)
    def backupFailed(self):
        """The copy of the old flash failed and nothing was written: «Прошити без копії» beside «Спробувати ще раз»."""
        return self._phase == "failed" and self._backup_failed

    @Property(str, notify=changed)
    def backupFolder(self):
        """Where the copy of this camera's old flash was saved in this add ("" = none)."""
        return self._backup_folder

    @Property(str, notify=changed)
    def backupText(self):
        return BACKUP_SAVED.format(folder=self._backup_folder) if self._backup_folder else ""

    @Slot()
    def openBackup(self):
        """«Відкрити папку»: the copy's folder in Explorer."""
        if self._backup_folder and self._open_url is not None:
            self._open_url(QUrl.fromLocalFile(self._backup_folder))

    @Slot()
    def flashWithoutBackup(self):
        """«Прошити без копії»: the person chose it after the copy failed (said why in the window)."""
        if self._phase == "failed" and self._backup_failed and not self._flashed:
            self._flash(no_backup=True)

    def _flash_step(self) -> str:
        """Which of send / write / reboot runs now (the network flash): from camera_reflash's step and the camera's
        own stage (it says «rebooting» while the station still reads its log)."""
        if self._phase == "reboot":
            return "reboot"
        if self._phase != "flash":
            return "write"  # after the flash went: a camera that was not flashed failed at the writing
        job = self._reflash.stateFor(self._id) or {}
        if job.get("stage") == "reboot" or job.get("state") == "done":
            return "reboot"
        return "write" if job.get("step") == "write" else "send"

    def _current(self) -> str:
        current = {
            "check": "check",
            "confirm": "flash",
            "flash": "flash",
            "reboot": "flash",
            "adapter": "flash",
            "claim": "claim",
            "reset": "claim",
            "prepare": "prepare",
            "video": "video",
            "trial": "trial",
            "done": "home",
            "failed": self._failed_at or "check",
        }.get(self._phase, "check")
        if current == "flash" and self._net_flash and self._phase != "failed":
            current = self._flash_step()
        if current in FLASH_STEPS and not self._net_flash:
            current = "flash"
        return current

    def _timed(self) -> str:
        """The timed step running now ("" when none: asking, done, failed)."""
        if self._phase in ("", "done", "failed", "confirm", "adapter", "claim", "reset", "check"):
            return ""
        current = self._current()
        return current if current in TIMED else ""

    @Slot()
    def _track(self):
        """Each change: when a timed step ended (the next one began, or the camera is ready), its seconds are kept for
        the window («· 12 с») and for the next update's estimate (update_timing)."""
        key = self._timed()
        if key == self._step_key:
            return
        now = self._clock()
        if self._step_key and self._phase != "failed" and self._step_key not in self._took:
            seconds = now - self._step_at
            self._took[self._step_key] = seconds
            self._times.record(self._step_key, seconds)
        self._step_key, self._step_at = key, now

    @Property("QVariantList", notify=changed)
    def steps(self):
        """The window's steps: {key, title, state (ok/skip/work/ask/fail/wait), note, sub, bar (0…0.95, -1 none),
        left («~1 хв 20 с» / «ще трохи…»)}."""
        current = self._current()
        keys = []
        for key, _ in STEPS:
            if key == "check" and self._updating:
                continue  # the camera is known: the update starts at its question
            if key == "claim" and not self._claimed and current != "claim":
                continue  # shown only when a first setup comes
            if key == "trial" and not self._on_trial and current != "trial":
                continue
            if key == "flash" and self._net_flash:
                keys += FLASH_STEPS
                continue
            keys.append(key)
        at = keys.index(current) if current in keys else 0
        names = dict(STEPS)
        out = []
        for index, key in enumerate(keys):
            if self._phase == "done" or index < at:
                state = "ok"
            elif index == at:
                asking = self._phase in ("confirm", "claim", "reset")
                state = "fail" if self._phase == "failed" else ("ask" if asking else "work")
            else:
                state = "wait"
            note = ""
            if key in ("flash",) + FLASH_STEPS and current == "claim" and not self._flashed and self._phase != "done":
                state = "wait"  # its first setup comes before any flash of ours
            if key == "flash" and self._skipped_flash and state == "ok":
                state, note = "skip", "не потрібна, камеру прошила ваша станція"
            if key == "claim" and not self._claimed and state == "ok":
                state, note = "skip", "не потрібне"
            titles = TITLES.get(key)
            if titles:
                title = titles[{"work": 1, "ok": 2}.get(state, 0)]
            else:
                title = names[key]
                if self._updating:
                    title = UPDATE_STEPS.get(key, title)
            if state == "ok" and key in self._took:
                title += " · " + update_timing.took_text(self._took[key])
            item = {"key": key, "title": title, "state": state, "note": note, "sub": "", "bar": -1.0, "left": ""}
            if state == "work" and key in TIMED and key == self._step_key:
                percent = -1
                job = (self._reflash.stateFor(self._id) or {}) if key in ("send", "write") else {}
                if key == "send":
                    try:
                        percent = int(job.get("percent", -1))
                    except (TypeError, ValueError):
                        percent = -1
                shown = update_timing.progress(self._clock() - self._step_at, self._times.estimate(key), percent)
                item["bar"], item["left"] = shown["fraction"], shown["left"]
                sub = str(job.get("text") or "")
                if key == "write" and sub and not sub.startswith("Записую прошивку"):
                    item["sub"] = sub  # the camera's real stage, in Ukrainian («Стираю місце під прошивку»)
                elif sub == camera_reflash.TEXT["who-flies"]:
                    item["sub"] = sub
            out.append(item)
        return out

    @Property(bool, notify=changed)
    def powerWarning(self):
        """«⚠ Не вимикайте живлення камери»: while the camera is written, boots, or gets its keys after a flash."""
        return self._phase in ("flash", "reboot") or (self._phase in ("prepare", "video") and self._flashed)

    @Property(str, notify=changed)
    def powerText(self):
        return POWER

    @Property(str, notify=changed)
    def closeNote(self):
        """The window can be closed: the flash runs in its own thread and the station's 3-s tick drives the rest
        whether the window is shown or not (close() only hides it in these phases)."""
        if self._phase in ("flash", "reboot", "prepare", "video", "trial"):
            return CLOSE_WAIT if self._only_waits() else CLOSE_NOTE[self._updating]
        return ""

    def _only_waits(self) -> bool:
        return self._phase == "flash" and self._reflash.waiting(self._id)

    # --- the person's buttons ---------------------------------------------------------------------------
    def _begin(self, item, updating=False, label=""):
        """A new job of the window: nothing of the one before is left, of this camera or of another. Every way in goes
        through here (start, update, adapterFlashed)."""
        self._phase = ""  # nothing is said until the first step
        self._id, self._host = str(item.get("id") or ""), str(item.get("host") or "")
        self._updating, self._update_label = updating, label
        self._skipped_flash = self._adapter_way = self._net_flash = False
        self._claimed = self._copied = self._refound = self._relogin = False
        self._claim_host, self._claim_why = "", "claim"
        self._knows_not, self._login_error = False, ""
        self._access = self._where = ""
        self._backup_folder = ""
        self._failed_at = self._reason = self._action = ""
        self._step_key = ""
        self._timeline = []
        self._new_flash()

    def _new_flash(self):
        """Nothing of an earlier flash, also of an earlier try in the same job."""
        self._flashed = self._backup_failed = self._still_ends = False
        self._on_trial = self._proved = False
        self._copies_text = self._found_host = self._logged_state = ""
        self._took = {}

    @Slot(str)
    def start(self, device_id):
        """«Додати»: opens the window for this camera and starts at once (the check is read-only)."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None:
            return
        self._begin(item)
        self._shown = True
        # An added camera the station can no longer log in to (another password on it: audit 2.1.48, A1) is not
        # «вже додано»: the window asks for its password, as for a new camera («Введіть пароль камери»).
        self._relogin = self._added(item) and self._prep_state() == "no-access"
        if self._relogin:
            self._claim_why, self._looked_at = "reset", self._clock()
            self._set("reset")
            return
        if self._added(item):
            self._set("done")
            return
        self._deadline = self._clock() + CHECK_S
        self._set("check")
        self._prepare.drive(device_id)

    @Slot(str)
    def update(self, device_id):
        """«Оновити» on the home card (owner, 2026-12-07 «Б»): opens the window with ONE question; the flash starts only
        on «Оновити» there. A camera with no update waiting is added / checked as by «Додати»."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None:
            return
        update = self._prepare.updateFor(device_id) or {}
        if not update:
            self.start(device_id)
            return
        self._begin(item, True, str(update.get("label") or ""))
        self._shown = True
        if self._in_the_air():
            return
        self._set("confirm")

    def _theirs(self, item, state) -> str:
        """The camera is the group's or in the account already and another station prepared it: where it belongs is said
        and no flashing is offered. A camera with no mark or other firmware works with no station: flashing it stays
        possible. One that refuses the password is asked for it (it may have been reset), with the same words."""
        code = (self._prepare.flashFor(self._id) or {}).get("code") if state == "needs-flash" else state
        if self._relogin or not callable(self.belongs):
            return ""
        place = self.belongs(item) or {}
        self._access, self._where = (str(place.get(k) or "") for k in ("access", "where"))
        return str(place.get("why") or "") if code in ("foreign", "forged", "unsafe") else ""

    def _in_the_air(self) -> bool:
        """No update now, and the window says why: this station's drone, or another station flies this camera."""
        flown = getattr(self._prepare, "flown_by_other", None)
        unsure = getattr(self._prepare, "flown_unsure", lambda _device: False)
        if self._armed():
            self._fail("flash", ARMED, "close")
        elif (
            callable(flown) and flown(self._id) and not unsure(self._id)
        ):  # unsure: the flash itself waits for the word
            self._fail("flash", FLOWN, "close")
            self._prepare.ask_who_flies(self._id)  # landed meanwhile: the next press knows
        else:
            return False
        return True

    def _armed(self) -> bool:
        armed_now = getattr(self._prepare, "armed_now", None)
        return bool(armed_now()) if callable(armed_now) else False

    @Slot()
    def confirm(self):
        """«Так, прошити» / «Оновити»: Uhiles, the only firmware the station puts on a camera (owner, 2026-12-08),
        over the network or, on the adapter's way, through the adapter / programmer."""
        if self._phase != "confirm":
            return
        if self._adapter_way:
            self._set("adapter")
            return
        if self._updating:
            # The family already on the camera; never while the drone may be flying (checked again here).
            if self._in_the_air():
                return
            self._flash()
            return
        if self._on_ours is not None:
            self._on_ours()
        self._flash()

    @Slot()
    def copyPassword(self):
        """«Скопіювати пароль»: the station's password for this camera to the clipboard."""
        password = self.claimPassword
        if password and self._copy_text is not None:
            self._copy_text(password)
            self._copied = True
            self.changed.emit()

    @Slot()
    def openPage(self):
        """«Відкрити сторінку камери» in the system browser (its first-setup page, or its reset)."""
        host = self.pageHost
        if host and self._open_url is not None:
            self._open_url(QUrl(f"http://{'[' + host + ']' if ':' in host else host}/"))

    @Slot(str)
    def login(self, password):
        """«Увійти»: the password the person knows is tried on the camera; it works = the add goes on."""
        password = str(password or "")
        if self._phase != "reset" or self._logging_in or self._passwords is None:
            return
        if not password:
            self._login_error = "Введіть пароль."
            self.changed.emit()
            return
        self._logging_in, self._login_error = True, ""
        self.changed.emit()
        device_id, host = self._id, self._claim_host or self._host

        def work():
            try:
                state = self._passwords.try_login(device_id, host, password)
            except Exception:  # noqa: BLE001 - no answer
                state = "unreachable"
            self._checked.emit("login", {"device": device_id, "state": state})

        if self._run_async:
            threading.Thread(target=work, name="camera-add-login", daemon=True).start()
        else:
            work()

    @Slot()
    def knowsNot(self):
        """«Не знаю пароль»: how to go on without it (reset on its page, or the adapter)."""
        if self._phase == "reset":
            self._knows_not, self._login_error = True, ""
            self.changed.emit()

    @Slot()
    def backToLogin(self):
        """«Ввести пароль» from the reset advice."""
        if self._phase == "reset":
            self._knows_not = False
            self.changed.emit()

    @Slot()
    def adapter(self):
        """«Прошити через адаптер» beside the reset advice."""
        if self._phase == "reset":
            self._set("adapter")

    @Slot()
    def act(self):
        """The ONE action of a failure."""
        action = self.action
        if action == "retry":
            if self._failed_at in ("flash",) + FLASH_STEPS and not self._flashed:
                if self._updating and self._in_the_air():
                    return
                self._flash()
            elif self._updating and self._flashed:
                self._prepare.again(self._id)
                self._prepare_now()  # flashed already: looked for again (any address), never flashed twice
            elif self._updating:
                self.update(self._id)
            else:
                self.start(self._id)
        elif action == "adapter":
            self._set("adapter")
        elif action == "close":
            self.close()

    @Slot()
    def close(self):
        """Hides the window. While the camera is being flashed or prepared that goes on (the home screen says
        «Готую камеру…»); before or after, the camera stays in «Пристрої». A flash that only waits to know whether
        somebody flies is given up: nothing was begun on the camera."""
        given_up = self._only_waits() and self._reflash.give_up(self._id)
        if given_up or self._phase in ("check", "confirm", "adapter", "failed", "claim", "reset"):
            self._give_back()
            self._phase = ""
        if self._phase in ("", "done"):
            # Nothing runs any more: left true, the camera's ⚙ hid «Оновити» until the station was restarted.
            self._updating = False
        self._shown = False
        self.changed.emit()

    @Slot(str, result=bool)
    def onTrialNow(self, device_id):
        """For the panel's search: on trial after an update over the network, so not the camera flashed by wire."""
        return self.copies is not None and self.copies.on_trial_now(str(device_id or ""))

    @Slot(str)
    def adapterFlashed(self, device_id):
        """The adapter / programmer panel found the camera it flashed: preparation goes on by itself (also when
        that panel was opened on its own from «Пристрої»)."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or self.onTrialNow(device_id):
            return
        same = self._id == device_id
        updating = same and self._updating  # «Оновити» of this camera ended with the adapter
        waits = same and self._on_trial and self._phase not in ("", "done")  # for a trial that is over now
        goes = waits or not self._added(item, updating) and (same or self._phase in ("adapter", "failed", ""))
        if goes:
            folder = self._backup_folder if same else ""
            self._begin(item, updating, self._update_label if same else "")
            self._backup_folder = folder
        if self.copies is not None:
            self.copies.flashed_by_wire(device_id)
        if not goes:
            return
        self._flashed = True
        self._prepare_now()
        self._set("prepare")  # flashed and booted already: no waiting for a reboot

    # --- the steps ---------------------------------------------------------------------------------------
    def _item(self):
        return next((x for x in self._devices.items if x.get("id") == self._id), {})

    def _unknown_sensor(self) -> str:
        named = camera_sensor.plain((self._item().get("openipcIdentity") or {}).get("sensor"))
        return "" if named else " " + NO_SENSOR

    def _added(self, item, updating=None) -> bool:
        updating = self._updating if updating is None else updating
        prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
        ready = item.get("onboardingState") == "ready" and bool(prepared) and not item.get("archived")
        if ready and updating:
            return not self._prepare.updateFor(str(item.get("id") or ""))  # updated and prepared again
        return ready

    def _set(self, phase):
        self._phase = phase
        if phase == "done":
            self._note("done")
            self._write_timeline("")
        self.changed.emit()

    def _fail(self, step, reason, action):
        if step == "flash" and self._net_flash:
            step = self._flash_step()  # which of send / write / reboot it stopped at
        self._failed_at, self._reason, self._action = step, reason, action
        self._failed_time = self._clock()
        self._give_back()
        self._write_timeline(reason)
        self._set("failed")

    # --- how long each step took (camera-updates.log, read by the developer) -----------------------------
    def _note(self, step):
        if self._timeline and step != self._timeline[-1][1]:
            self._timeline.append((max(0, int(self._clock() - self._timeline_at)), step))

    def _note_state(self):
        """camera_prepare's answers while the window waits for the flashed camera: each change once."""
        state = str((self._prepare.states or {}).get(self._id, "") or "")
        if state != self._logged_state and state in STEP_LOG and self._phase in ("reboot", "prepare", "video"):
            self._logged_state = state
            self._note(state)

    def _write_timeline(self, failure):
        timeline, self._timeline = self._timeline, []
        if not timeline or self._log_path is None:
            return
        what = f"оновлення до {self._update_label}" if self._updating else "прошивка з нуля"
        steps = " · ".join(f"{s} с {STEP_LOG.get(k, k)}" for s, k in timeline)
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {self._id} {self._host} {what}: {steps}"
        if failure:
            line += f" · {timeline[-1][0]} с НЕ ВДАЛОСЬ: {failure}"
        try:
            path = Path(self._log_path)
            old = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
            path.write_text("\n".join((old + [line])[-LOG_LINES:]) + "\n", encoding="utf-8")
        except OSError:
            pass  # only a measurement: the window goes on

    def _give_back(self):
        """Back to «Пристрої» with «Додати»: nothing half-added stays on the home screen. A camera being updated
        stays where it is (on the home screen, «Оновити» again)."""
        self._prepare.release(self._id)
        if self._updating:
            return
        if self._item().get("onboardingState") == "adding":
            self._devices.set_onboarding(self._id, "found")

    def _flash(self, no_backup=False):
        self._new_flash()
        if self._reflash.ending(self._id):
            self._still_ends = True
            self._set("confirm")
            return
        self._net_flash = True
        self._timeline, self._timeline_at = [(0, "flash")], self._clock()
        self._set("flash")
        if self._updating:  # the camera's settings kept: its keys, id, mark come back with it (camera_reflash)
            self._reflash.start(self._id, True, ground=True)  # UPDATE_TEXT said «на землі»
        else:
            self._reflash.start(self._id, False, bool(no_backup), ground=True)  # QUESTION did
        self._update()

    def _prepare_now(self):
        self._deadline = self._clock() + (min(self._wait_s, UPDATE_WAIT_S) if self._updating else self._wait_s)
        if self._flashed:
            self._flashed_at = self._clock()
        self._set("prepare" if not self._flashed else "reboot")  # first: set_onboarding below calls _update
        if not self._updating:  # an update keeps the camera on the home screen
            self._devices.set_onboarding(self._id, "adding")
        self._prepare.drive(self._id)

    def _progress(self, device_id, what):
        if device_id != self._id or self._phase in ("", "done", "failed"):
            return
        if what == "checked":
            if self._phase == "check":
                self._skipped_flash = True
            if self._phase == "reboot" and self._flashed and not self._found_host:
                self._found_host = str(self._item().get("host") or self._host)  # answered where it was
            if self._phase in ("check", "reboot", "prepare"):
                if self._flashed:
                    self._note("checked")
                self._set("prepare")
                if not self._updating:
                    self._devices.set_onboarding(self._id, "adding")
        elif what == "video":
            if self._flashed:
                self._note("video")
            self._set("video")

    @Slot()
    def show(self):
        """The window again (the home card's spinner was clicked while an update or an adding runs)."""
        if self._id and not self._shown:
            self._shown = True
            self.changed.emit()

    @Slot()
    def tick(self):
        """After a flash the camera is away for a while: preparation is tried again until it answers."""
        if self._phase == "claim":
            self._look("claim", self._claim_host)
            return
        if self._phase == "reset":
            if self._logging_in:
                return
            if self._claim_host and self._clock() - self._looked_at >= RESET_EVERY_S:
                self._look("claim", self._claim_host)  # found elsewhere after the flash: looked at there
            elif not self._prepare.busy_with(self._id) and self._clock() - self._looked_at >= RESET_EVERY_S:
                self._looked_at = self._clock()
                self._prepare.drive(self._id)  # reset on its page: waits for its first setup, or the old login
            return
        if (
            self._phase == "failed"
            and self._failed_at == "check"
            and self._action == "retry"
            and self._shown
            and not (self._updating or self._flashed)
            and self._clock() - self._failed_time >= LOOK_AGAIN_S
        ):
            # The first, read-only look found the camera silent (still starting, the cable just plugged in): looked at
            # again by itself while the window is open, nothing is flashed for it (audit 2.1.48, A6).
            self.start(self._id)
            return
        if self._phase not in ("check", "reboot", "prepare", "video") or not self._id:
            return
        if self._prepare.busy_with(self._id) or self._reflash.busy(self._id):
            return
        self._note_state()
        if self._phase == "reboot" and self._flashed and self._follow_record():
            return
        if self._phase == "reboot" and self._flashed and self._should_refind():
            self._look("refind", "")
        if self._phase == "check":
            if self._clock() >= self._deadline:  # never looked at (not in this PC's networks, no agent build)
                self._fail("check", FAIL["unreachable"], "retry")
            return
        state = self._prep_state()
        if state in ("failed", "needs-flash", "no-access", *KEY_TROUBLES) and (
            self._clock() < self._deadline or self._watched()
        ):
            self._prepare.again(self._id)
        else:
            self._update()

    def _prep_state(self) -> str:
        """camera_prepare's state for this camera; a camera that does not answer («offline», kept quiet on the home
        screen) is a failed look for this window: it says so and offers «Спробувати ще раз»."""
        state = (self._prepare.states or {}).get(self._id, "")
        return "failed" if state == "offline" else state

    def _update(self):
        if self._prep_state() == "flown" and self._phase in ("check", "prepare", "video"):
            self._fail(self._phase, self._prepare.stateText(self._id), "retry")
            return
        if self._phase == "reset" and self._id and not self._prepare.busy_with(self._id):
            state = self._prep_state()
            if state and state not in ("no-access", "failed"):
                self._phase = "check"  # reset (or set up) on its page: on as a first look
        if not self._id or self._phase in ("", "done", "failed", "confirm", "adapter", "claim", "reset"):
            return
        item = self._item()
        if not item:
            # Another station had named this camera first: the record took that id (camera_prepare.adopt).
            item = next((x for x in self._devices.items if self._host and x.get("host") == self._host), {})
            if not item or item.get("archived"):
                self._fail("check", FAIL["gone"], "close")
                return
            self._id = item["id"]
            self._prepare.drive(self._id)
        if self._copies_say():
            return
        # After «Увійти» on an added camera: «готово» only when the preparation has answered with that password.
        relogin_waits = (
            self._relogin
            and self._phase == "check"
            and self._prep_state() in ("", "no-access")
            and self._clock() < self._deadline
        )
        if self._added(item) and not relogin_waits:
            self._prepare.release(self._id)
            self._set("done")
            return
        if self._phase == "flash":
            job = self._reflash.stateFor(self._id) or {}
            if job.get("state") == "done":
                self._flashed = True
                self._on_trial = bool(job.get("copies"))
                if job.get("backupFolder"):
                    self._backup_folder = str(job["backupFolder"])
                    self._note("backup")
                self._note("flashed")
                self._prepare_now()
            elif job.get("state") == "failed":
                self._backup_folder = str(job.get("backupFolder") or self._backup_folder)
                if job.get("adapter"):
                    self._adapter_way = True
                    self._set("adapter")
                else:
                    self._backup_failed = bool(job.get("backup"))
                    self._fail("flash", str(job.get("text") or FAIL["failed"]), "retry")
            else:
                self.changed.emit()  # the flash's own progress text
            return
        if self._prepare.busy_with(self._id):
            return
        state = self._prep_state()
        late = self._clock() >= self._deadline
        if state == "needs-claim":
            self._claim(str(item.get("host") or self._host))
            return
        if self._phase == "check":
            theirs = self._theirs(item, state)
            if theirs:
                self._fail("check", theirs, "close")
            elif state == "no-access":
                self._claim_why = "reset"
                self._looked_at = self._clock()
                self._set("reset")
            elif state == "needs-flash" and (self._prepare.flashFor(self._id) or {}).get("code") == "no-access":
                # Set up with a password the station does not know (found on the owner's SSC30KQ, 2026-12-07):
                # reset on its page first (it then waits for its first setup), the adapter only beside that.
                self._claim_why = "reset"
                self._looked_at = self._clock()
                self._set("reset")
            elif state == "needs-flash":
                way = (self._prepare.flashFor(self._id) or {}).get("way", "network")
                self._adapter_way = way == "adapter"
                self._set("confirm")
            elif state == "station-old":
                # Our firmware, newer than this station knows: nothing to flash, the station is updated instead.
                self._fail("check", self._prepare.stateText(self._id), "close")
            elif state == "failed":
                self._fail("check", FAIL["unreachable"], "retry")
            elif state in KEY_TROUBLES:  # the camera is fine, Windows gives no key to it: nothing to flash
                self._fail("check", self._prepare.stateText(self._id), "retry")
            elif state == "archived-other":
                self._fail("check", FAIL["archived-other"], "close")
            elif state == "no-video":
                self._fail("video", FAIL["no-video"], "retry")
            return
        # reboot / prepare / video
        if state == "no-video":
            self._fail("video", FAIL["no-video"], "retry")
        elif state == "archived-other":
            self._fail("prepare", FAIL["archived-other"], "close")
        elif late and state in KEY_TROUBLES:
            self._fail("prepare", self._prepare.stateText(self._id), "retry")
        elif late and self._watched():
            pass  # the watch of its two copies says how long to wait, not this window's own clock
        elif self._updating and self._flashed and late and state in ("", "failed", "no-access"):
            # never «зникла» silently: said, with one action
            self._fail("prepare", camera_copies.TEXT["not-back"] if self._on_trial else NOT_BACK, "retry")
        elif state in ("failed", "needs-flash", "no-access") and late:
            if state == "failed":
                self._fail("prepare", FAIL["failed"], "retry")
            else:
                self._fail("flash", FAIL["not-flashed"], "adapter")

    def _copies_say(self) -> bool:
        """A camera with two copies of the firmware decides about the new one itself (camera_copies): prepared here
        meanwhile, but «готово» only once it is confirmed; back on the previous one = said, one press tries again."""
        if not self._on_trial or not self._flashed or self.copies is None:
            return False
        copies = self.copies.stateFor(self._id)
        state = copies.get("state")
        if state == "ok" and not self._proved:
            self._proved = True
            self._deadline = max(self._deadline, self._clock() + CHECK_S)  # only the preparation is left
        # What the steps do not say: it still writes («away» with words), or it does not answer. Followed on either way.
        said = str(copies.get("text") or "") if state in ("away", "not-back") else ""
        if said != self._copies_text:
            self._copies_text = said
            self.changed.emit()
        if self._proved:
            return False
        if state == "failed":
            self._flashed = False  # nothing new on the camera: the retry writes it again
            self._fail("reboot", copies["text"], "retry")
            return True
        if state == "undecided":
            self._fail("trial", copies["text"], "close")
            return True
        if self._phase != "trial" and self._added(self._item()):
            self._prepare.release(self._id)
            self._note("trial")
            self._set("trial")
        return self._phase == "trial"

    def _watched(self) -> bool:
        return self._on_trial and self.copies is not None and bool(self.copies.stateFor(self._id)) and not self._proved

    # --- the first setup (official OpenIPC 2026-12+) and the camera found again after a flash ----------------
    def _token(self) -> str:
        if self._marks is None:
            return ""
        return str((self._marks.pending_for(self._id) or {}).get("token") or "")

    def _claim(self, host):
        if self._passwords is None or not self._passwords.claim_password(self._id):
            self._fail("claim" if self._flashed else "check", FAIL["no-vault"], "close")
            return
        self._claim_host, self._claim_why, self._copied = host, "claim", False
        self._set("claim")

    def _follow_record(self) -> bool:
        """The camera answered at another of its addresses meanwhile: the search recognised it by its id there (Uhiles:
        its own id read with the station's key) and moved this record (owner's camera after «Оновити», 2026-12-10:
        a new DHCP address, the record moved, the window kept searching). The window takes that address and
        «Підготовка» goes on there at once."""
        host = str(self._item().get("host") or "")
        if not host or host == self._host:
            return False
        self._host = self._found_host = host
        self._refound = True
        self._prepare.drive(self._id)
        self.changed.emit()
        return True

    def _should_refind(self) -> bool:
        if self._refind is None or self._looking or not self._token():
            return False
        state = self._prep_state()
        now = self._clock()
        late = now - self._flashed_at >= REFIND_AFTER_S and now - self._looked_at >= REFIND_EVERY_S
        return state in ("failed", "") and late

    def _look(self, kind, host):
        """A look at the camera in the background (SSH and HTTP block): its answer comes back to _on_checked."""
        if self._looking:
            return
        self._looking, self._looked_at = True, self._clock()
        device_id, token = self._id, self._token()

        def work():
            answer = {}
            try:
                if kind == "claim":
                    answer = {"setup": self._setup_check(host)}
                    if answer["setup"] is False and self._passwords is not None and self._shell is not None:
                        answer.update(camera_refind.read(host, self._passwords.own(device_id), self._shell))
                else:
                    answer = dict(self._refind(device_id, token, self._cancel) or {})
            except Exception:  # noqa: BLE001 - looked at again at the next tick
                answer = {}
            self._checked.emit(kind, dict(answer, device=device_id, host=answer.get("host") or host))

        if self._run_async:
            threading.Thread(target=work, name="camera-add-look", daemon=True).start()
        else:
            work()

    def _on_checked(self, kind, answer):
        if kind == "login":
            self._logging_in = False
            if answer.get("device") != self._id or self._phase != "reset":
                self.changed.emit()
                return
            state = str(answer.get("state") or "")
            if state == "ok":
                host = self._claim_host
                self._login_error, self._claim_why = "", "claim"
                if host:
                    self._take(host)  # found elsewhere after a flash: this record takes that address
                    return
                self._deadline = self._clock() + CHECK_S
                self._set("check")
                self._prepare.drive(self._id)
            else:
                self._login_error = LOGIN.get(state, LOGIN["unreachable"])
                self.changed.emit()
            return
        self._looking = False
        if answer.get("device") != self._id:
            return
        host = str(answer.get("host") or "")
        if kind == "refind":
            if self._phase != "reboot" or not host:
                self.changed.emit()
                return
            self._refound = True
            self._found_host = host
            if answer.get("setup"):
                self._claim(host)  # its token is read once the person has set it up
            else:
                self._take(host)
            return
        if self._phase == "reset" and answer.get("setup") is True:
            self._claim(host)  # reset on its page: the station's password once more
            return
        if self._phase != "claim" or answer.get("setup") is not False:
            return  # still on its first-setup page (or no answer yet)
        state = answer.get("state")
        if state == "ok":
            token = self._token()
            if token and answer.get("token") != token:
                self._fail("claim", FAIL["other-camera"], "retry")
                return
            self._claimed = True
            self._take(host)
        elif state == "no-access":
            # Set up with another password than the station's: reset there and paste the station's again.
            self._claim_why = "reset-claim"
            self._set("reset")

    def _take(self, host):
        """The camera answers at ``host``: this record takes the address (a «found» record a search made for it
        there meanwhile is forgotten) and preparation goes on at once."""
        item = self._item()
        if host and host != str(item.get("host") or ""):
            for other in list(self._devices.items):
                if other.get("id") != self._id and other.get("host") == host and not other.get("archived"):
                    if other.get("onboardingState") == "found" and callable(
                        getattr(self._devices, "forgetDevice", None)
                    ):
                        self._devices.forgetDevice(other["id"])
            self._devices.take_host(self._id, host, "")
            self._host = host
        self._claim_host = ""
        self._prepare.drive(self._id)  # first: its answer from before the setup is dropped
        if not self._flashed:
            # Set up before any flash: a first look (is it flashed by this station?) as at «Додати».
            self._deadline = self._clock() + CHECK_S
            self._set("check")
        else:
            self._deadline = self._clock() + self._wait_s
            self._set("prepare")
            if not self._updating:
                self._devices.set_onboarding(self._id, "adding")
