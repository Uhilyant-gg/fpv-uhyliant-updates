"""A key that must be held for a while: in flight R / F9 stop the recording only after 1 s (owner 2026-12-24: one stray
press ended the file). A QML Shortcut knows only the press; the release is seen here, by a filter on the focused window
that is there only while the key is down. A window that loses the focus counts as a release."""

from PySide6.QtCore import Property, QEvent, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

HOLD_MS = 1000


class KeyHold(QObject):
    changed = Signal()
    held = Signal()  # it was down for the whole time

    def __init__(self, parent=None, ms=HOLD_MS):
        super().__init__(parent)
        self._window = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(ms)
        self._timer.timeout.connect(self._done)

    @Property(bool, notify=changed)
    def holding(self):
        return self._window is not None

    @Slot()
    def begin(self):
        """The key went down (the Shortcut's own autoRepeat is off)."""
        window = QGuiApplication.focusWindow()
        if self._window is not None or window is None:
            return
        self._window = window
        window.installEventFilter(self)
        window.destroyed.connect(self.cancel)
        self._timer.start()
        self.changed.emit()

    @Slot()
    def cancel(self):
        window, self._window = self._window, None
        if window is None:
            return
        self._timer.stop()
        try:
            window.removeEventFilter(self)
            window.destroyed.disconnect(self.cancel)
        except (RuntimeError, TypeError):
            pass  # the window is gone
        self.changed.emit()

    def _done(self):
        if self._window is None:
            return
        self.cancel()
        self.held.emit()

    def eventFilter(self, _watched, event):
        kind = event.type()
        if (kind == QEvent.Type.KeyRelease and not event.isAutoRepeat()) or kind == QEvent.Type.FocusOut:
            self.cancel()
        return False
