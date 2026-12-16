"""Whether the Starlink dish currently forbids a take-off, as a purely local advisory.

The station does not arm, disarm or fly anything: this module only answers "may the pilot consider
the aircraft ready right now?" and gives one plain reason. It reads the dish's own status, keeps a
little state between polls (the dish disappears while it reboots) and clears itself after a stable
connection, so nobody has to press "ready" by hand.

The rules are deterministic and covered by tests; the software-update fields come from the dish
status (SoftwareUpdateStats), with percentages only when the dish reports them.
"""

from __future__ import annotations

import time

UPDATING_STATES = {2, 3, 4, 5}  # FETCHING, PRE_CHECK, WRITING, POST_CHECK
REBOOT_REQUIRED_STATE = 6
FAULTED_STATE = 8
STABLE_SECONDS = 60
RECENT_REBOOT_UPTIME_S = 180

REASONS = {
    'updating': 'Оновлення Starlink',
    'reboot-required': 'Потрібне перезавантаження Starlink',
    'rebooting': 'Starlink перезавантажується',
    'faulted': 'Помилка оновлення Starlink',
}
# The flight bar's one line after «Starlink: » (owner 2026-12-09: «скороти опис, тільки конкретика»).
SHORT = {
    'updating': 'оновлення',
    'reboot-required': 'потрібен рестарт',
    'rebooting': 'перезавантаження',
    'faulted': 'помилка оновлення',
}
# The message line (owner 2026-12-16: «оновлення старлінк та потреба перезапуску забороняють арм. процес оновлення
# показується в строці повідомлень»). On the ground the ban is said; in the air nothing is changed, only told.
MESSAGE = {
    'updating': 'Starlink оновлюється',
    'reboot-required': 'Starlink: потрібен перезапуск',
    'rebooting': 'Starlink перезавантажується',
    'faulted': 'Starlink: помилка оновлення',
}
GROUND_TAIL = ' · арм заборонено'
AIR_TAIL = ' · у повітрі нічого не змінюється, арм заборонено після посадки'


def message(safety, armed=None) -> str:
    """The message line's text for this safety result; "" when nothing forbids. ``armed`` True: the drone flies (the
    station touches nothing then), so the text says the ban starts after the landing."""
    safety = dict(safety or {})
    if safety.get('blocked') is not True:
        return ''
    reason = str(safety.get('reason') or '')
    text = MESSAGE.get(reason, 'Starlink: зліт заборонено')
    if reason == 'updating':
        text = f'{text}: {int(safety.get("progress") or 0)} %'
    return text + (AIR_TAIL if armed is True else GROUND_TAIL)


class StarlinkUpdateGate:
    """Local "take-off forbidden" state driven by the dish's software-update status."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._blocked = False
        self._reason = ''
        self._progress = 0
        self._software = ''
        self._software_changed_at = None
        self._stable_since = None

    def observe(self, available, status=None):
        status = status if isinstance(status, dict) else {}
        now = self._clock()
        software = str(status.get('software') or '')
        if software and software != self._software:
            if self._software:
                self._software_changed_at = now  # a new build arrived
            self._software = software

        if not available:
            # A dish in the middle of an update reboot stops answering; the ban stays.
            if self._blocked and self._reason in ('updating', 'reboot-required', 'rebooting', 'faulted'):
                return self._result()
            self._blocked, self._reason, self._progress = False, '', 0
            return self._result()

        update_state = int(status.get('softwareUpdateState') or 0)
        progress = max(0, min(100, int(status.get('softwareUpdateProgress') or 0)))
        requires_reboot = bool(status.get('updateRequiresReboot'))
        state_text = str(status.get('stateText') or '')
        try:
            uptime = int(status.get('uptimeS') or 0)
        except (TypeError, ValueError):
            uptime = 0

        if update_state in UPDATING_STATES:
            return self._block('updating', progress)
        if requires_reboot or update_state == REBOOT_REQUIRED_STATE:
            return self._block('reboot-required', 100)
        if update_state == FAULTED_STATE:
            return self._block('faulted', progress)
        if state_text == 'завантажується' or 0 < uptime < RECENT_REBOOT_UPTIME_S:
            return self._block('rebooting', 0)
        if (
            self._software_changed_at is not None
            and now - self._software_changed_at < STABLE_SECONDS
            and state_text != 'на зв’язку'
        ):
            return self._block('rebooting', 0)

        if self._blocked:
            if self._stable_since is None:
                self._stable_since = now
            if now - self._stable_since < STABLE_SECONDS:
                return self._result()
            self._blocked, self._reason, self._progress = False, '', 0
            self._stable_since = None
        return self._result()

    def _block(self, reason, progress):
        self._blocked, self._reason, self._progress = True, reason, int(progress)
        self._stable_since = None
        return self._result()

    def _result(self):
        text = short = ''
        if self._blocked:
            text = REASONS.get(self._reason, 'Зліт заборонено')
            short = SHORT.get(self._reason, 'зліт заборонено')
            if self._reason == 'updating':
                text = f'{text} {int(self._progress)}%'
                short = f'{short} {int(self._progress)}%'
        out = {
            'blocked': self._blocked,
            'reason': self._reason,
            'text': text,
            'short': short,
            'progress': int(self._progress) if self._blocked else 0,
            'rebootRequired': self._reason == 'reboot-required',
            'updating': self._reason == 'updating',
            'stableSeconds': STABLE_SECONDS,
        }
        out['message'] = message(out)
        return out
