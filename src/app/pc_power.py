"""The PC stays on for the whole flight (owner, 2026-12-10: «ПК не засинає в польоті: поки йде політ — Windows не
засинає, не перезавантажується на оновлення, не вимикає екран»).

From «Почати політ» until «Вийти» (`setFlying`):
- sleep, hibernation, the display turning off or dimming and the screen saver: the shared `keep_awake.PowerHold`
  («flight», with the display), shared with the broadcast so neither gives back the other's hold;
- a restart Windows asks for (Windows Update, «Перезавантажити» from the Start menu, another program): the main window
  answers WM_QUERYENDSESSION with FALSE and gives Windows the reason «Іде політ» (`ShutdownBlockReasonCreate`), so the
  restart screen names the station. A FORCED restart (an administrator's or a policy's, `shutdown /f`) cannot be
  refused by any program: that is why a restart Windows is waiting for is shown before the flight;
- the station goes before the PC's other programs (`pc_priority`): a busy PC must not hold the controls and the video;
- Windows may not take the station's memory away when the PC runs out of it (`pc_memory`);
- nothing in the system settings is changed: Windows Update's active hours and pausing updates need an administrator
  (HKLM), so the station does not touch them; nor the power plan (a laptop on battery, closing its lid).

A restart Windows is waiting for is read from the registry (readable without an administrator) every minute, and
the home screen says «Windows чекає перезавантаження — краще перезавантажте ПК до польоту».
The process ending (also a crash) gives every hold back by itself: Windows ties them to the thread and the window.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Property, QAbstractNativeEventFilter, QCoreApplication, QObject, QTimer, Signal, Slot

import flight_recorder
import keep_awake
import pc_memory
import pc_priority

NAME = 'flight'
REASON = 'Іде політ'
WM_QUERYENDSESSION = 0x0011
WM_ENDSESSION = 0x0016
PENDING_EVERY_MS = 60_000

# A restart Windows waits for: keys that exist only then (readable by a plain user, HKLM).
PENDING_KEYS = (
    r'SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired',
    r'SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending',
)


def restart_pending(keys=PENDING_KEYS) -> bool:
    """Windows has installed something and waits to restart (False when not Windows or not readable)."""
    if sys.platform != 'win32':
        return False
    try:
        import winreg
    except ImportError:
        return False
    for key in keys:
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ))
            return True
        except OSError:
            continue
    return False


class ShutdownBlock:
    """`ShutdownBlockReasonCreate` / `Destroy` on a window: the reason Windows shows on its restart screen."""

    def __init__(self, user32=None):
        self._user32 = user32 if user32 is not None else self._default()

    @staticmethod
    def _default():
        if sys.platform != 'win32':
            return None
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            user32.ShutdownBlockReasonCreate.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
            user32.ShutdownBlockReasonCreate.restype = wintypes.BOOL
            user32.ShutdownBlockReasonDestroy.argtypes = [wintypes.HWND]
            user32.ShutdownBlockReasonDestroy.restype = wintypes.BOOL
            return user32
        except Exception:
            return None

    @property
    def supported(self) -> bool:
        return self._user32 is not None

    def block(self, hwnd: int, reason: str) -> bool:
        if self._user32 is None or not hwnd:
            return False
        try:
            return bool(self._user32.ShutdownBlockReasonCreate(int(hwnd), str(reason)))
        except Exception:
            return False

    def unblock(self, hwnd: int) -> bool:
        if self._user32 is None or not hwnd:
            return False
        try:
            return bool(self._user32.ShutdownBlockReasonDestroy(int(hwnd)))
        except Exception:
            return False


def answer(message: int, blocking: bool, wparam: int = 0):
    """What the station answers Windows: 0 (FALSE: «не зараз») to WM_QUERYENDSESSION while flying; None = Qt's own."""
    if blocking and message == WM_QUERYENDSESSION:
        return 0
    return None


class EndSessionFilter(QAbstractNativeEventFilter):
    """Sees every Windows message of the station's windows before Qt; refuses «may Windows end?» while flying."""

    def __init__(self, on_refused=None, on_ending=None):
        super().__init__()
        self.blocking = False
        self._on_refused = on_refused
        self._on_ending = on_ending

    def nativeEventFilter(self, eventType, message):
        # Installed only while flying (PcPowerRuntime), so the cost of a Python call per message stays in the flight.
        try:
            address = int(message)  # a shiboken VoidPtr: its truth value is not the address
            if not self.blocking or not address:
                return False, 0
            if bytes(eventType) not in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
                return False, 0
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(address)
            if msg.message not in (WM_QUERYENDSESSION, WM_ENDSESSION):
                return False, 0
            result = answer(msg.message, self.blocking, msg.wParam)
            if result is not None:
                if self._on_refused is not None:
                    self._on_refused(int(msg.lParam or 0))
                return True, result
            if self.blocking and msg.message == WM_ENDSESSION and msg.wParam and self._on_ending is not None:
                self._on_ending()  # Windows ends anyway (a forced restart): the recorder notes it
        except Exception:
            pass
        return False, 0


class PcPowerRuntime(QObject):
    """`pcPower` in QML: the flight's hold on the PC and what «Обладнання» → «ПК» and the home screen say."""

    changed = Signal()

    def __init__(
        self,
        hold: keep_awake.PowerHold | None = None,
        shutdown_block: ShutdownBlock | None = None,
        pending=restart_pending,
        window=None,
        event=flight_recorder.event,
        check_every_ms: int = PENDING_EVERY_MS,
        defer=None,
        filters=None,
        priority=None,
        memory=None,
    ):
        super().__init__()
        self._hold = hold if hold is not None else keep_awake.shared()
        self._block = shutdown_block if shutdown_block is not None else ShutdownBlock()
        self._pending_of = pending
        self._window = window  # () -> the main window's handle (int), set by main
        self._event = event
        # The flight recorder starts in the same QML change: its «on» event goes after it (next turn of the loop).
        self._defer = defer if defer is not None else (lambda fn: QTimer.singleShot(0, self, fn))
        self.filter = EndSessionFilter(on_refused=self._refused, on_ending=self._ending)
        self._filters = filters  # the application (install/removeNativeEventFilter); None = QCoreApplication's
        self._filter_on = False
        self._priority = priority if priority is not None else pc_priority.FlightPriority()
        self._memory = memory if memory is not None else pc_memory.FlightMemory(on_change=self._memory_changed)
        self._flying = False
        self._held = False
        self._blocked_hwnd = 0
        self._pending = False
        self._refusals = 0
        self._timer = QTimer(self)
        self._timer.setInterval(check_every_ms)
        self._timer.timeout.connect(self.checkPending)

    def start(self):
        """Watches for a restart Windows waits for (now and every minute)."""
        self.checkPending()
        self._timer.start()

    def set_window(self, window):
        self._window = window

    # --- what QML shows ---------------------------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def flying(self):
        return self._flying

    @Property(bool, notify=changed)
    def held(self):
        return self._held

    @Property(bool, notify=changed)
    def supported(self):
        return self._hold.supported

    @Property(bool, notify=changed)
    def restartPending(self):
        return self._pending

    @Property(str, notify=changed)
    def level(self):
        """«Обладнання» → «ПК»: ok / warn / off (not flying or not Windows)."""
        if not self._flying or not self._hold.supported:
            return 'off'
        if not self._held or self._pending:
            return 'warn'
        return 'ok'

    @Property(str, notify=changed)
    def text(self):
        if not self._hold.supported:
            return 'не Windows: сон не заборонено'
        if not self._flying:
            return 'засинає як звичайно (не в польоті)'
        if not self._held:
            return 'Windows не дала заборонити сон — ПК може заснути'
        if self._pending:
            return 'не засне · Windows чекає перезапуску: перезапустіть після польоту'
        return 'не засне й не перезапуститься під час польоту'

    @Property(str, notify=changed)
    def brief(self):
        """The flight bar's short reason (≤26 characters) when the line is amber."""
        if not self._held:
            return 'ПК: може заснути'
        return 'ПК: чекає перезапуску' if self._pending else ''

    @Property(str, notify=changed)
    def pendingText(self):
        return 'Windows чекає перезапуску — краще перезапустіть ПК до польоту' if self._pending else ''

    # --- the flight -------------------------------------------------------------------------------------------------
    @Slot(bool)
    def setFlying(self, flying):
        flying = bool(flying)
        if flying == self._flying:
            return
        self._flying = flying
        if flying:
            self._take()
        else:
            self._give_back()
        self.changed.emit()

    @Slot()
    def checkPending(self):
        try:
            pending = bool(self._pending_of())
        except Exception:
            pending = False
        if pending == self._pending:
            return
        self._pending = pending
        if pending and self._flying:
            self._event('pc-restart-pending', 'Windows чекає перезапуску')
        self.changed.emit()

    def shutdown(self):
        """The station quits: everything given back (also when a flight was still on)."""
        self._timer.stop()
        self.setFlying(False)

    def _hwnd(self) -> int:
        try:
            return int(self._window() or 0) if self._window is not None else 0
        except Exception:
            return 0

    def _take(self):
        priority = self._priority.take()
        self._held = bool(self._hold.hold(NAME, display=True))
        hwnd = self._hwnd()
        blocked = self._block.block(hwnd, REASON)
        self._blocked_hwnd = hwnd if blocked else 0
        self.filter.blocking = True
        self._set_filter(True)
        self._refusals = 0
        self.checkPending()
        try:
            memory = self._memory.take()  # last: nothing in it may cost the flight the holds above
        except Exception:  # noqa: BLE001
            memory = {}
        held, pending = self._held, self._pending

        def note():
            self._event(
                'pc-hold',
                'ПК не засне під час польоту' if held else 'Windows не дала заборонити сон',
                held=held,
                display=True,
                restartBlocked=blocked,
                restartPending=pending,
                priority=priority,
                memory=memory,
            )

        self._defer(note)

    def _set_filter(self, on: bool):
        if on == self._filter_on:
            return
        app = self._filters
        if app is None:
            if sys.platform != 'win32':
                return  # no Windows messages elsewhere
            app = QCoreApplication.instance()
            if app is None:
                return
        try:
            (app.installNativeEventFilter if on else app.removeNativeEventFilter)(self.filter)
            self._filter_on = on
        except Exception:
            pass

    def _give_back(self):
        self._priority.give_back()
        self._memory.give_back()
        self.filter.blocking = False
        self._set_filter(False)
        if self._blocked_hwnd:
            self._block.unblock(self._blocked_hwnd)
            self._blocked_hwnd = 0
        was = self._held
        self._hold.release(NAME)
        self._held = False
        if was:
            self._event('pc-release', 'ПК знову може засинати', refusals=self._refusals)

    def _memory_changed(self, told: dict):
        """In flight, from pc_memory's own thread (at «Вийти» the recorder is closed before the holds are given back)."""
        text = f'Пам’ять станції, яку Windows не забере: {told["keptMb"]} МБ'
        self._event('pc-memory', text, **told)

    def _refused(self, lparam: int):
        self._refusals += 1
        self._event('pc-restart-refused', 'Windows хотіла перезапустити ПК — станція не дала: іде політ', flags=lparam)

    def _ending(self):
        self._event('pc-ending', 'Windows однаково завершує роботу (примусово)')
