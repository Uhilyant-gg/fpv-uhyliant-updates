"""«Що нового» (owner 2026-12-10: «перестало відкриватися після оновлення»): a click opens the window and it shows the
history of versions from changelog.py in every state of the updater (none, available, downloading, ready to restart);
«Закрити» closes it; the home menu item is wired to the same window."""

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QPointF, Qt, QUrl, Signal, Slot, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from changelog import HISTORY, Changelog

warnings = []
qInstallMessageHandler(lambda kind, context, message: warnings.append(message))
app = QGuiApplication(sys.argv)


class Updater(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._state = 'current'

    def _get(self):
        return self._state

    updateState = Property(str, _get, notify=changed)
    availableVersion = Property(str, lambda self: '9.9.9', notify=changed)
    currentVersion = Property(str, lambda self: HISTORY[1]['version'], notify=changed)
    progress = Property(int, lambda self: 40, notify=changed)
    releaseNotes = Property('QVariantList', lambda self: ['Нове 1', 'Нове 2'], notify=changed)

    @Slot()
    def download(self):
        pass

    @Slot()
    def install(self):
        pass


updater = Updater()
changelog = Changelog()
engine = QQmlEngine()
engine.rootContext().setContextProperty('updater', updater)
engine.rootContext().setContextProperty('changelog', changelog)
wrapper = '''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
    id: w
    width: 1280; height: 900; visible: true
    Theme { id: theme }
    Button {
        objectName: "menu-whatsnew"
        x: 1000; y: 100; width: 200; height: 60
        text: "Що нового"
        onClicked: whatsNewPopup.open()
    }
    CenterPopup {
        id: whatsNewPopup
        objectName: "whatsNewPopup"
        maxWidth: 760
        maxHeight: 760
        contentItem: WhatsNewPanel {
            anchors.fill: parent
            anchors.margins: 16
            onCloseRequested: whatsNewPopup.close()
        }
    }
}
'''
component = QQmlComponent(engine)
component.setData(wrapper.encode(), QUrl.fromLocalFile(str(Path('Wrapper.qml').resolve())))
root = component.create()
assert root is not None, [e.toString() for e in component.errors()]


def spin():
    for _ in range(30):
        app.processEvents()


def click(item):
    c = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, c.toPoint())
    spin()


def find(name, within=None):
    found = []

    def walk(it):
        for ch in it.childItems():
            if ch.objectName() == name:
                found.append(ch)
            walk(ch)

    # The window's root item holds the content and the overlay (where an open popup lives).
    walk(within or root.contentItem().window().contentItem())
    return found[0] if found else None


popup = root.findChild(QObject, 'whatsNewPopup')
spin()
for state in ('current', 'available', 'download', 'ready'):
    updater._state = state
    updater.changed.emit()
    click(find('menu-whatsnew'))
    assert popup.property('opened'), state
    history = find('whatsNewHistory')
    assert history is not None and history.isVisible() and history.height() > 100, state
    assert history.property('count') == len(HISTORY), (state, history.property('count'))
    first = history.property('contentItem').childItems()
    texts = []

    def collect(it):
        for ch in it.childItems():
            t = ch.property('text')
            if isinstance(t, str):
                texts.append(t)
            collect(ch)

    collect(history)
    assert 'Версія ' + HISTORY[0]['version'] in texts, (state, texts[:5])
    assert any(t == '•  ' + HISTORY[0]['items'][0] for t in texts), state
    update = find('whatsNewUpdate')
    assert update.isVisible() == (state != 'current'), state
    close = [b for b in [find('whatsNewClose')] if b is not None][0]
    click(close)
    assert not popup.property('opened'), state
bad = [m for m in warnings if 'WhatsNewPanel' in m or 'CenterPopup' in m or 'TypeError' in m or 'ReferenceError' in m]
assert not bad, bad
print('ok')
"""


def test_whats_new_opens_and_shows_the_history_in_every_update_state():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QT_QUICK_CONTROLS_STYLE="Basic")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=HERE, env=env, capture_output=True, text=True, timeout=90
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr


def test_the_home_menu_item_opens_the_whats_new_window():
    home = (HERE / "HomePanel.qml").read_text(encoding="utf-8")
    assert re.search(r'action: "whatsnew"', home)
    assert 'if (action === "whatsnew") openWhatsNew()' in home
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    assert "onOpenWhatsNew: whatsNewPopup.open()" in main
    assert re.search(r"id: whatsNewPopup\b", main)
