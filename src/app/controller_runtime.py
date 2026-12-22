"""Qt bridge for RC controller onboarding: status, live inputs and the setup wizard.

Polling only runs while the controller panel is open, so an idle station does
not touch the joystick API. All state shown to the operator comes from a fresh
observation; a saved profile never makes the controller "ready" on its own.
"""

from __future__ import annotations

import time
from typing import Any

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from controller_mapping import MappingWizard
from controller_onboarding import ControllerOnboarding

POLL_INTERVAL_MS = 50
IDLE_OBSERVE_INTERVAL_MS = 5000
# After the start the radio is looked for this long before the station says there is none: its thread opens the USB port
# and waits for the first frame (up to 2 s), and the next slow look was 5 s later. A station reopened in flight said
# «пульт не підключено» all that time (bench 2.1.45).
FIRST_LOOK_S = 3.0
FIRST_LOOK_EVERY_MS = 500
# The radio's own thread sleeps while nobody reads (controller_discovery.WANTED_S), so at home each slow look got what
# the previous one had woken it for, 5 s old = no radio; at «▶» the station said «пульт не підключено» until the next
# slow look (bench 2.1.46). A look that finds nothing wakes the thread; the second one, a moment later, decides.
SECOND_LOOK_MS = 700

_SUMMARIES = {
    "controller-observed-inputs-and-restored": "Пульт підключено, налаштування відновлено.",
    "controller-script-ready": "Пульт підключено через наш скрипт: станція бачить усі канали.",
    "controller-profile-unavailable": "Пульт підключено. Налаштуйте його один раз — далі він відновлюватиметься сам.",
    "controller-not-observed": "Пульт не знайдено. Підключіть його кабелем USB і виберіть на пульті «USB Serial (VCP)» (див. «Інструкції» → «Пульт»).",
    "controller-input-unavailable": "Пульт видно, але він не передає сигнали стіків. Увімкніть режим джойстика на пульті.",
    "controller-source-unavailable": "Пульти недоступні на цьому комп'ютері.",
    "controller-source-failed": "Не вдалося прочитати пульт. Перепідключіть його.",
    "controller-identity-ambiguous": "Підключено два однакові пульти. Залиште один, щоб уникнути плутанини.",
    "controller-identity-unavailable": "Не вдалося визначити пульт. Перепідключіть його.",
    "controller-selection-required": "Підключено кілька пультів. Залиште один для налаштування.",
    "controller-input-outside-calibration": "Стіки виходять за межі налаштування. Налаштуйте пульт повторно.",
    "controller-input-invalid": "Пульт передає некоректні значення. Перепідключіть його.",
    "controller-profile-store-invalid": "Збережені налаштування пульта пошкоджено. Налаштуйте пульт повторно.",
    "controller-profile-store-write-failed": "Не вдалося зберегти налаштування пульта. Перевірте доступ до диска.",
    "controller-observation-stale": "Дані пульта застаріли. Перепідключіть його.",
    "controller-calibration-in-progress": "Налаштування пульта триває.",
}

_STEP_ERRORS = {
    "controller-mapping-no-movement": "Рух не помічено. Відхиліть стік до упору й утримуйте.",
    "controller-mapping-ambiguous-movement": "Рухається кілька каналів одночасно. Рухайте лише один стік.",
    "controller-mapping-channel-reused": "Цей канал уже призначено іншій осі. Рухайте інший стік.",
    "controller-calibration-samples-insufficient": "Покрутіть стіки ще трохи, потім натисніть «Готово».",
    "controller-calibration-range-invalid": "Діапазон стіка замалий. Покрутіть стіки до упору.",
    "controller-calibration-center-invalid": "Центр стіка поза діапазоном. Почніть налаштування заново.",
    "controller-calibration-interrupted": "Пульт від'єднано під час налаштування. Почніть заново.",
    "controller-input-invalid": "Пульт передає некоректні значення.",
}


def human_summary(reason_code: str) -> str:
    return _SUMMARIES.get(reason_code, "Стан пульта невідомий.")


def human_step_error(reason_code: str) -> str:
    return _STEP_ERRORS.get(reason_code, "Крок не вдався. Спробуйте ще раз.")


class ControllerRuntime(QObject):
    changed = Signal()

    def __init__(self, onboarding: ControllerOnboarding, interval_ms: int = POLL_INTERVAL_MS, clock=time.monotonic):
        super().__init__()
        self._clock = clock
        self._seen = False  # a radio was seen since the start: from now on a missing one is said at once
        self._looking_since: float | None = None
        self.onboarding = onboarding
        self._state: dict[str, Any] = {"health": "unknown", "reasonCode": "controller-not-observed", "controller": None}
        self._channels: list[float] = []
        self._wizard: MappingWizard | None = None
        self._step_error = ""
        self._active = False
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)
        # Slow background observation so plugging a radio in is noticed without
        # opening the panel; skipped while the fast panel polling runs.
        self._idle = QTimer(self)
        self._idle.setInterval(IDLE_OBSERVE_INTERVAL_MS)
        self._idle.timeout.connect(self._idle_observe)
        self._first = QTimer(self)
        self._first.setInterval(FIRST_LOOK_EVERY_MS)
        self._first.timeout.connect(self._first_look)
        self._second = QTimer(self)
        self._second.setSingleShot(True)
        self._second.setInterval(SECOND_LOOK_MS)
        self._second.timeout.connect(self._second_look)

    # -- polling --------------------------------------------------------------
    def _tick(self):
        if self._wizard is not None:
            result = self.onboarding.sample()
            if not result.get("calibration", {}).get("active"):
                self._abort_wizard(result.get("reasonCode", "controller-calibration-interrupted"), result)
                return
            self._channels = list(result.get("channels") or [])
            self._wizard.observe(self._channels)
            self.changed.emit()
            return
        self._apply(self.onboarding.refresh())

    def _apply(self, state: dict[str, Any]):
        self._state = state
        if self._looking_since is None:
            self._looking_since = self._clock()
        if state.get("reasonCode", "") != "controller-not-observed":
            self._seen = True
        self.changed.emit()

    def _abort_wizard(self, reason: str, state: dict[str, Any] | None = None):
        self._wizard = None
        self._step_error = human_step_error(reason)
        if state is not None:
            self._state = state
        self.changed.emit()

    # -- QML API ----------------------------------------------------------------
    @Slot()
    def activate(self):
        self._active = True
        self._timer.start()
        self._tick()

    def startIdleObservation(self):
        self._idle.start()
        self.observe()
        if self._searching():
            self._first.start()

    def stopIdleObservation(self):
        self._idle.stop()
        self._first.stop()
        self._second.stop()

    def _searching(self) -> bool:
        """The first look for the radio is not over: neither found nor missing."""
        return not self._seen and (self._looking_since is None or self._clock() - self._looking_since < FIRST_LOOK_S)

    def _first_look(self):
        if not self._searching():
            self._first.stop()
        self._second_look()

    def _idle_observe(self):
        if self._timer.isActive() or self._wizard is not None:
            return
        state = self.onboarding.refresh()
        if state.get("reasonCode", "") == "controller-not-observed":
            self._second.start()
        else:
            self._apply(state)

    def _second_look(self):
        if not self._timer.isActive():
            self.observe()

    @Slot()
    def observe(self):
        """Take one fresh observation without starting continuous polling."""
        if self._wizard is None:
            self._apply(self.onboarding.refresh())

    @Slot()
    def deactivate(self):
        self._active = False
        self._timer.stop()
        if self._wizard is not None:
            self.cancelWizard()

    @Slot()
    def startWizard(self):
        self._step_error = ""
        result = self.onboarding.begin_calibration()
        if not result.get("calibration", {}).get("active"):
            self._abort_wizard(result.get("reasonCode", "controller-not-observed"), result)
            return
        self._wizard = MappingWizard()
        if not self._timer.isActive():
            self._timer.start()
        self._tick()

    @Slot()
    def nextStep(self):
        if self._wizard is None:
            return
        try:
            self._wizard.advance(self._channels)
        except ValueError as exc:
            self._step_error = human_step_error(str(exc))
            self.changed.emit()
            return
        self._step_error = ""
        if self._wizard.done:
            mapping = dict(self._wizard.mapping)
            self._wizard = None
            result = self.onboarding.finish_calibration(mapping)
            if not result.get("restored"):
                self._step_error = human_step_error(result.get("reasonCode", ""))
            self._apply(result)
            return
        self.changed.emit()

    @Slot()
    def cancelWizard(self):
        self._wizard = None
        self._step_error = ""
        self._apply(self.onboarding.cancel_calibration())

    @Slot()
    def forgetProfile(self):
        controller = self._state.get("controller") or {}
        if controller.get("id"):
            self._apply(self.onboarding.forget_profile(controller["id"]))

    # -- properties -------------------------------------------------------------
    @Property(str, notify=changed)
    def health(self):
        return "attention" if self._wizard is not None else self._state.get("health", "unknown")

    @Property(str, notify=changed)
    def summary(self):
        if self._wizard is not None:
            return human_summary("controller-calibration-in-progress")
        reason = self._state.get("reasonCode", "")
        if reason == "controller-not-observed":
            if self._searching():
                return "Шукаю пульт…"
            from controller_serial import diagnosis_text

            find = getattr(self.onboarding.source, "diagnosis", None)
            try:
                text = diagnosis_text(find()) if callable(find) else ""
            except Exception:  # noqa: BLE001
                text = ""
            if text:
                return "Пульт: " + text + "."
        return human_summary(reason)

    @Property(bool, notify=changed)
    def absent(self):
        """No radio seen on this PC (owner 2026-12-12: «Обладнання» → «Пульт» amber: the station only watches)."""
        return (
            self._wizard is None
            and self._state.get("reasonCode", "") == "controller-not-observed"
            and not self._searching()
        )

    @Property(str, notify=changed)
    def controllerName(self):
        controller = self._state.get("controller") or {}
        return controller.get("name") or ""

    @Property(bool, notify=changed)
    def restored(self):
        return bool(self._state.get("restored"))

    @Property(bool, notify=changed)
    def canConfigure(self):
        return self._wizard is None and "calibrate-controller" in (self._state.get("safeActions") or [])

    @Property(bool, notify=changed)
    def canForget(self):
        return self._wizard is None and bool(self._state.get("restored"))

    @Property("QVariantMap", notify=changed)
    def controls(self):
        return dict(self._state.get("controls") or {}) if self._state.get("restored") else {}

    @Property("QVariantList", notify=changed)
    def channels(self):
        return list(self._channels)

    @Property(bool, notify=changed)
    def wizardActive(self):
        return self._wizard is not None

    @Property(str, notify=changed)
    def wizardStep(self):
        return self._wizard.step if self._wizard is not None else ""

    @Property(str, notify=changed)
    def wizardPrompt(self):
        return self._wizard.prompt if self._wizard is not None else ""

    @Property(str, notify=changed)
    def stepError(self):
        return self._step_error

    @Property(bool, notify=changed)
    def active(self):
        return self._active
