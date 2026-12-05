"""«Додавання камери» (owner, 2026-12-05, option «А»): one window from «found» to «on the home screen».

A camera a search finds (new, deleted and found again, or one that lost the station's trust) waits in «Пристрої»
with one «Додати». The window then runs by itself, step after step:

  1. «Перевірка камери»  — camera_prepare reads the camera (the station's signed mark, its id);
  2. «Прошивка з нуля»   — only when the camera is not flashed by this station / its group: ONE question first
                          («Камеру буде прошито з нуля, все на ній зітреться. Продовжити?»), then camera_reflash over
                          the network; when that cannot work the window itself shows the adapter / programmer steps
                          (CameraFlashPanel) and goes on when the flashed camera is found;
  3. «Підготовка»       — camera_prepare: mark, own password, agent, guard, «forget», id (the camera is on the home
                          screen meanwhile with «Готую камеру…»);
  4. «Перевірка відео»;
  5. «Камера на головному екрані».

A failure says a short reason and offers ONE action (try again / flash with the adapter / close); the camera goes
back to «Пристрої». Nothing is asked that the station can find out itself.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

STEPS = (
    ("check", "Перевірка камери"),
    ("flash", "Прошивка з нуля"),
    ("prepare", "Підготовка: пароль, агент, сторож, ID"),
    ("video", "Перевірка відео"),
    ("home", "Камера на головному екрані"),
)
QUESTION = "Камеру буде прошито з нуля, все на ній зітреться. Продовжити?"
WAIT_S = 360.0  # after a flash: the camera writes it (1–3 min) and boots again
CHECK_S = 90.0  # the first look at the camera
TICK_MS = 3000

TEXT = {
    "check": "Перевіряю камеру…",
    "confirm": "Камеру прошила не ця станція (і не станція вашої групи). Щоб їй довіряти, станція прошиє її сама.",
    "confirm-adapter": "По мережі цю камеру прошити не можна. Станція покаже, як прошити її через адаптер або програматор.",
    "reboot": "Камера записує прошивку й перезапускається (1–3 хв)…",
    "prepare": "Готую камеру: пароль, агент, сторож, ID…",
    "video": "Перевіряю відео…",
    "done": "✓ Камера на головному екрані",
    "adapter": "Прошийте камеру через адаптер або програматор. Після прошивки станція знайде її й продовжить сама.",
}
FAIL = {
    "unreachable": "Камера не відповідає. Перевірте живлення й мережу.",
    "no-video": "Камера не віддає відео.",
    "no-access": "Станція не може увійти на камеру.",
    "not-flashed": "Камера не прошилась з нуля.",
    "archived-other": "На цій адресі відповідає камера з архіву.",
    "gone": "Камеру більше не видно в списку пристроїв.",
    "failed": "Не вдалося підготувати камеру.",
}
ACTION = {"retry": "Спробувати ще раз", "adapter": "Прошити через адаптер", "close": "Закрити"}


class CameraAdd(QObject):
    changed = Signal()

    def __init__(self, devices, prepare, reflash, clock=time.monotonic, timer=True, wait_s=WAIT_S):
        super().__init__()
        self._devices, self._prepare, self._reflash = devices, prepare, reflash
        self._clock, self._wait_s = clock, wait_s
        self._shown = False
        self._id = ""
        self._host = ""
        self._phase = ""  # check / confirm / flash / reboot / prepare / video / done / failed / adapter
        self._adapter_way = False  # the question leads to the adapter, not to the network flash
        self._skipped_flash = False
        self._flashed = False
        self._failed_at = ""  # the step that failed
        self._reason = ""
        self._action = ""
        self._deadline = 0.0
        prepare.changed.connect(self._update)
        prepare.progress.connect(self._progress)
        reflash.changed.connect(self._update)
        devices.changed.connect(self._update)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        if timer:
            self._timer.start()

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
    def asking(self):
        return self._phase == "confirm"

    @Property(str, notify=changed)
    def question(self):
        return QUESTION

    @Property(str, notify=changed)
    def text(self):
        if self._phase == "failed":
            return self._reason
        if self._phase == "confirm":
            return TEXT["confirm-adapter" if self._adapter_way else "confirm"]
        if self._phase == "flash":
            return str((self._reflash.stateFor(self._id) or {}).get("text") or "Прошиваю камеру…")
        return TEXT.get(self._phase, "")

    @Property(str, notify=changed)
    def action(self):
        return self._action if self._phase == "failed" else ""

    @Property(str, notify=changed)
    def actionText(self):
        return ACTION.get(self.action, "")

    @Property("QVariantList", notify=changed)
    def steps(self):
        order = [key for key, _ in STEPS]
        current = {
            "check": "check",
            "confirm": "flash",
            "flash": "flash",
            "reboot": "flash",
            "adapter": "flash",
            "prepare": "prepare",
            "video": "video",
            "done": "home",
            "failed": self._failed_at or "check",
        }.get(self._phase, "check")
        at = order.index(current)
        out = []
        for index, (key, title) in enumerate(STEPS):
            if self._phase == "done" or index < at:
                state = "ok"
            elif index == at:
                state = "fail" if self._phase == "failed" else ("ask" if self._phase == "confirm" else "work")
            else:
                state = "wait"
            if key == "flash" and self._skipped_flash and state == "ok":
                state = "skip"
            out.append({"key": key, "title": title, "state": state})
        return out

    # --- the person's buttons ---------------------------------------------------------------------------
    @Slot(str)
    def start(self, device_id):
        """«Додати»: opens the window for this camera and starts at once (the check is read-only)."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None:
            return
        self._id, self._host, self._shown = device_id, str(item.get("host") or ""), True
        self._skipped_flash = self._flashed = self._adapter_way = False
        if self._added(item):
            self._set("done")
            return
        self._deadline = self._clock() + CHECK_S
        self._set("check")
        self._prepare.drive(device_id)

    @Slot()
    def confirm(self):
        """«Так, прошити»."""
        if self._phase != "confirm":
            return
        if self._adapter_way:
            self._set("adapter")
            return
        self._flash()

    @Slot()
    def act(self):
        """The ONE action of a failure."""
        action = self.action
        if action == "retry":
            if self._failed_at == "flash" and not self._flashed:
                self._flash()
            else:
                self.start(self._id)
        elif action == "adapter":
            self._set("adapter")
        elif action == "close":
            self.close()

    @Slot()
    def close(self):
        """Hides the window. While the camera is being flashed or prepared that goes on (the home screen says
        «Готую камеру…»); before or after, the camera stays in «Пристрої»."""
        if self._phase in ("check", "confirm", "adapter", "failed"):
            self._give_back()
            self._phase = ""
        self._shown = False
        self.changed.emit()

    @Slot(str)
    def adapterFlashed(self, device_id):
        """The adapter / programmer panel found the camera it flashed: preparation goes on by itself (also when
        that panel was opened on its own from «Пристрої»)."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or self._added(item):
            return
        if self._phase not in ("adapter", "failed", "") and self._id != device_id:
            return
        self._id, self._host = device_id, str(item.get("host") or "")
        self._flashed = True
        self._skipped_flash = False
        self._prepare_now()
        self._set("prepare")  # flashed and booted already: no waiting for a reboot

    # --- the steps ---------------------------------------------------------------------------------------
    def _item(self):
        return next((x for x in self._devices.items if x.get("id") == self._id), {})

    @staticmethod
    def _added(item) -> bool:
        prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
        return item.get("onboardingState") == "ready" and bool(prepared) and not item.get("archived")

    def _set(self, phase):
        self._phase = phase
        self.changed.emit()

    def _fail(self, step, reason, action):
        self._failed_at, self._reason, self._action = step, reason, action
        self._give_back()
        self._set("failed")

    def _give_back(self):
        """Back to «Пристрої» with «Додати»: nothing half-added stays on the home screen."""
        self._prepare.release(self._id)
        if self._item().get("onboardingState") == "adding":
            self._devices.set_onboarding(self._id, "found")

    def _flash(self):
        self._flashed = False
        self._set("flash")
        self._reflash.start(self._id)
        self._update()

    def _prepare_now(self):
        self._deadline = self._clock() + self._wait_s
        self._set("prepare" if not self._flashed else "reboot")  # first: set_onboarding below calls _update
        self._devices.set_onboarding(self._id, "adding")
        self._prepare.drive(self._id)

    def _progress(self, device_id, what):
        if device_id != self._id or self._phase in ("", "done", "failed"):
            return
        if what == "checked":
            if self._phase == "check":
                self._skipped_flash = True
            if self._phase in ("check", "reboot", "prepare"):
                self._set("prepare")
                self._devices.set_onboarding(self._id, "adding")
        elif what == "video":
            self._set("video")

    @Slot()
    def tick(self):
        """After a flash the camera is away for a while: preparation is tried again until it answers."""
        if self._phase not in ("check", "reboot", "prepare", "video") or not self._id:
            return
        if self._prepare.busy_with(self._id) or self._reflash.busy(self._id):
            return
        if self._phase == "check":
            if self._clock() >= self._deadline:  # never looked at (not in this PC's networks, no agent build)
                self._fail("check", FAIL["unreachable"], "retry")
            return
        state = (self._prepare.states or {}).get(self._id, "")
        if state in ("failed", "needs-flash", "no-access") and self._clock() < self._deadline:
            self._prepare.again(self._id)
        else:
            self._update()

    def _update(self):
        if not self._id or self._phase in ("", "done", "failed", "confirm", "adapter"):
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
        if self._added(item):
            self._prepare.release(self._id)
            self._set("done")
            return
        if self._phase == "flash":
            job = self._reflash.stateFor(self._id) or {}
            if job.get("state") == "done":
                self._flashed = True
                self._prepare_now()
            elif job.get("state") == "failed":
                if job.get("adapter"):
                    self._adapter_way = True
                    self._set("adapter")
                else:
                    self._fail("flash", str(job.get("text") or FAIL["failed"]), "retry")
            else:
                self.changed.emit()  # the flash's own progress text
            return
        if self._prepare.busy_with(self._id):
            return
        state = (self._prepare.states or {}).get(self._id, "")
        late = self._clock() >= self._deadline
        if self._phase == "check":
            if state == "needs-flash" or state == "no-access":
                way = (self._prepare.flashFor(self._id) or {}).get("way", "network")
                self._adapter_way = state == "no-access" or way == "adapter"
                self._set("confirm")
            elif state == "failed":
                self._fail("check", FAIL["unreachable"], "retry")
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
        elif state in ("failed", "needs-flash", "no-access") and late:
            if state == "failed":
                self._fail("prepare", FAIL["failed"], "retry")
            else:
                self._fail("flash", FAIL["not-flashed"], "adapter")
