"""Video over UDP through Windows Firewall, done by the station (owner, 2026-12-05).

The station reads (no administrator rights) whether Windows lets the camera's UDP video in to this program.
When it does not, «Зв’язок» and the UDP instruction show «Дозволити UDP»: one press, Windows asks once («Так»),
and the station adds the rule itself. Never asked by itself: a Windows prompt must not pop up over the flight.
"""

from __future__ import annotations

import sys
import threading

from PySide6.QtCore import Property, QObject, Signal, Slot

import firewall_rule

TEXT = {
    'ok': 'Брандмауер Windows пропускає відео по UDP.',
    'missing': 'Брандмауер Windows може не пропускати відео по UDP. Натисніть «Дозволити UDP» — Windows спитає один раз.',
    'busy': 'Windows питає дозвіл — натисніть «Так»…',
    'declined': 'Windows не дала дозволу. Натисніть «Дозволити UDP» ще раз і погодьтеся («Так»).',
    # A real test (udp_check, ★8): the camera sent one UDP packet to this PC and it did not arrive.
    'blocked': 'Брандмауер Windows не пропускає відео по UDP: пробний пакет від камери не дійшов. Натисніть «Дозволити UDP» — Windows спитає один раз.',
    'blocked-again': 'Дозвіл у Windows є, але пробний пакет від камери все одно не доходить: ймовірно, його блокує антивірус або інший брандмауер. Дозвольте цій програмі вхідний UDP у ньому.',
}


class VideoFirewall(QObject):
    changed = Signal()
    _done = Signal(str)

    def __init__(self, check=None, allow=None, platform=None, run_async=True):
        super().__init__()
        self._check = check or firewall_rule.video_rule_state
        self._allow = allow or firewall_rule.allow_video_udp
        self._platform = platform or sys.platform
        self._run_async = run_async
        self._state = 'ok' if self._platform != 'win32' else ''
        self._allowed_after_block = False
        self._done.connect(self._finish)
        if self._platform == 'win32':
            self._start(lambda: self._check(platform=self._platform))

    def _start(self, work):
        def job():
            try:
                result = work()
            except Exception:  # noqa: BLE001 - a failed check is treated as «not known», never as allowed
                result = 'missing'
            self._done.emit(result)

        if self._run_async:
            threading.Thread(target=job, name='video-firewall', daemon=True).start()
        else:
            job()

    def _finish(self, state):
        if state != self._state:
            self._state = state
            self.changed.emit()

    @Property(str, notify=changed)
    def state(self):
        """'' (checking), 'ok', 'missing', 'busy', 'declined', 'blocked', 'blocked-again'."""
        return self._state

    @Property(bool, notify=changed)
    def needed(self):
        """The «Дозволити UDP» button is shown."""
        return self._state in ('missing', 'declined', 'blocked', 'blocked-again')

    def tested(self, result):
        """The real test's answer (udp_check): it outranks the rule read from Windows."""
        if result == 'ok':
            self._allowed_after_block = False
            self._finish('ok')
        elif result == 'blocked' and self._state != 'busy':
            self._finish('blocked-again' if self._allowed_after_block else 'blocked')

    @Property(str, notify=changed)
    def text(self):
        return TEXT.get(self._state, '')

    @Slot()
    def allow(self):
        if self._state == 'busy' or self._platform != 'win32':
            return
        force = self._state in ('blocked', 'blocked-again')
        self._allowed_after_block = self._allowed_after_block or force
        self._finish('busy')
        # After a real block the rule is written again (a disabled one is switched on), not only added when missing.
        self._start(
            lambda: self._allow(platform=self._platform, force=True) if force else self._allow(platform=self._platform)
        )
