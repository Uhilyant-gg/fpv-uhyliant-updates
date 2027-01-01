"""The station's own window opens as the pilot left it (owner, 2026-12-08: «станція має пам'ятати, як вікна були
розташовані в останній сесії»): on which display, the whole screen / maximised / a window of its size and place.

Kept in window.ini next to the QML's own «fullScreen» (section [window]); written a moment after each change, so a
crash or a power cut keeps it too. A display that is gone (another monitor, another resolution) = the main display,
and a window that no longer fits is made to fit (80 % of the display, centred, when it is too big).
"""

import logging
from pathlib import Path

from PySide6.QtCore import QObject, QRect, QSettings, QTimer
from PySide6.QtGui import QGuiApplication, QWindow

FULL, MAXIMIZED, WINDOWED = 'full', 'max', 'window'
MIN_SIZE = (640, 400)


def read(path) -> dict:
    s = QSettings(str(path), QSettings.Format.IniFormat)
    s.beginGroup('window')
    mode = str(s.value('mode', '') or '')
    if mode not in (FULL, MAXIMIZED, WINDOWED):
        # Before 2.0.65 only «fullScreen» was kept: a window then meant maximised.
        full = s.value('fullScreen', True)
        mode = FULL if str(full).lower() not in ('false', '0') else MAXIMIZED
    out = {'mode': mode, 'screen': str(s.value('screen', '') or '')}
    try:
        out['rect'] = tuple(int(s.value(k)) for k in ('x', 'y', 'width', 'height'))
    except (TypeError, ValueError):
        out['rect'] = None
    s.endGroup()
    return out


def write(path, saved: dict):
    s = QSettings(str(path), QSettings.Format.IniFormat)
    s.beginGroup('window')
    s.setValue('mode', saved['mode'])
    s.setValue('screen', saved.get('screen', ''))
    rect = saved.get('rect')
    if rect:
        for key, value in zip(('x', 'y', 'width', 'height'), rect):
            s.setValue(key, int(value))
    s.setValue('fullScreen', saved['mode'] == FULL)  # what the QML's Settings reads
    s.endGroup()
    s.sync()


def fit(rect, area):
    """A window's place (x, y, w, h) inside a display's free area (x, y, w, h): kept when it fits, moved in when it
    sticks out, 80 % of the display and centred when it is bigger than the display."""
    ax, ay, aw, ah = area
    if not rect:
        rect = (0, 0, aw + 1, ah + 1)
    x, y, w, h = rect
    if w > aw or h > ah or w < MIN_SIZE[0] or h < MIN_SIZE[1]:
        w, h = max(min(aw, MIN_SIZE[0]), round(aw * 0.8)), max(min(ah, MIN_SIZE[1]), round(ah * 0.8))
        return (ax + (aw - w) // 2, ay + (ah - h) // 2, w, h)
    return (min(max(x, ax), ax + aw - w), min(max(y, ay), ay + ah - h), w, h)


def restore(window, path):
    """Show the station's window as it was left; returns the mode it opened in. The window is made hidden (Main.qml), so
    whatever goes wrong here it is still shown, maximised."""
    try:
        return _restore(window, path)
    except Exception:  # noqa: BLE001 - never a station running with no window
        logging.exception('window place not restored')
        window.showMaximized()
        return MAXIMIZED


def _restore(window, path):
    saved = read(path)
    screens = QGuiApplication.screens()
    screen = (next((s for s in screens if s.name() == saved['screen']), None) if saved['screen'] else None) or (
        QGuiApplication.primaryScreen()
    )
    if screen is not None:
        _place(window, screen, saved['rect'])
    _show(window, saved['mode'])
    return saved['mode']


def _place(window, screen, rect):
    """The window's plain place on this display."""
    window.setScreen(screen)
    g = screen.availableGeometry()
    window.setGeometry(QRect(*fit(rect, (g.x(), g.y(), g.width(), g.height()))))


def _show(window, mode):
    if mode == FULL:
        window.showFullScreen()
    elif mode == WINDOWED:
        window.showNormal()
    else:
        window.showMaximized()


class WindowMemory(QObject):
    """Writes the window's state a moment after it changes (a drag gives many changes: one write). A child of the
    window: lives as long as it does.

    It also brings the window back from a minimise as it was: Qt's showMinimized() (the station's own button) forgets
    «the whole screen», and Windows brings a maximised window back where its plain place is, which may be another
    display (bench 2.1.53, F5)."""

    BACK_MS = 50  # the display and the size come a moment after the state

    def __init__(self, window, path, delay_ms=600):
        super().__init__(window)
        self._window = window
        self._path = Path(path)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self.save)
        for signal in (
            window.visibilityChanged,
            window.screenChanged,
            window.xChanged,
            window.yChanged,
            window.widthChanged,
            window.heightChanged,
        ):
            signal.connect(self._later)
        self._shown = self.state()  # as it was seen last, not minimised
        self._minimized = False
        self._back = QTimer(self)
        self._back.setSingleShot(True)
        self._back.setInterval(self.BACK_MS)
        self._back.timeout.connect(self._bring_back)
        window.visibilityChanged.connect(self._watch)

    def _watch(self, *_):
        v = self._window.visibility()
        if v == QWindow.Visibility.Minimized:
            self._minimized = True
            self._back.stop()
        elif v != QWindow.Visibility.Hidden and self._minimized:
            self._minimized = False
            self._back.start()

    def _bring_back(self):
        """After a minimise: the same display, and never less than it was (whole screen > maximised > a window)."""
        now, was = self.state(), self._shown
        if now is None or was is None:
            return
        less = [WINDOWED, MAXIMIZED, FULL]
        lower = less.index(now['mode']) < less.index(was['mode'])
        screens = {s.name(): s for s in QGuiApplication.screens()}
        moved = was['screen'] in screens and now['screen'] != was['screen']
        if not (lower or moved):
            return
        screen = screens.get(was['screen']) or self._window.screen()
        if screen is not None:
            _place(self._window, screen, was.get('rect') or read(self._path)['rect'])
        _show(self._window, was['mode'] if lower else now['mode'])

    def _later(self, *_):
        self._timer.start()

    def state(self) -> dict | None:
        v = self._window.visibility()
        if v == QWindow.Visibility.FullScreen:
            mode = FULL
        elif v == QWindow.Visibility.Maximized:
            mode = MAXIMIZED
        elif v == QWindow.Visibility.Windowed:
            mode = WINDOWED
        else:
            return None  # minimised / hidden: keep what was there
        screen = self._window.screen()
        out = {'mode': mode, 'screen': screen.name() if screen is not None else ''}
        if mode == WINDOWED:  # the size and place of a plain window; a full one keeps the last plain one
            g = self._window.geometry()
            out['rect'] = (g.x(), g.y(), g.width(), g.height())
        return out

    def save(self):
        state = self.state()
        if state is not None and not self._back.isActive():
            self._shown = state
            write(self._path, state)
