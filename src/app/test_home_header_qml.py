"""Home header (audit 2.9) and keyboard (2.7): at the smallest window (1024×640) and at 1366×768 the header's right
side stays on screen in every state of the station's update bar, and Esc closes the «☰» menu."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import test_home_connection_qml as base

HEAD = base.SCRIPT[: base.SCRIPT.index("    def check():")]
TAIL = base.SCRIPT[base.SCRIPT.index("    return original_single_shot(delay, verify)") :]

CHECK = r"""    def check():
        callback()
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtQml import QQmlEngine
        from PySide6.QtTest import QTest
        app = QGuiApplication.instance()
        window = next(w for w in app.topLevelWindows() if w.objectName() == '' and w.property('connected') is not None and w.property('primaryDetached') is not None)
        app.processEvents()
        updater = QQmlEngine.contextForObject(one(window, 'homeHeader')).contextProperty('updater')
        def spin():
            for _ in range(15):
                app.processEvents()
            window.grabWindow()
        edge = lambda item: item.mapToItem(window.contentItem(), QPointF(item.width(), 0)).x()
        left = lambda item: item.mapToItem(window.contentItem(), QPointF(0, 0)).x()
        window.showNormal()
        spin()
        for size in ((1024, 640), (1366, 768)):
            window.setGeometry(0, 0, *size)
            spin()
            assert (window.width(), window.height()) == size, (window.width(), window.height())
            for state in ('available', 'download', 'ready', 'error', 'current'):
                updater.state = state
                updater.available = '2.1.99-дуже-довга-версія-для-перевірки'
                updater.p = 57
                updater.changed.emit()
                spin()
                quit_button = one(window, 'windowQuit')
                assert edge(quit_button) <= window.width(), (size, state, edge(quit_button), window.width())
                accounts = one(window, 'homeAccounts')
                for name in ('homeUpdateProgress', 'homeUpdateReady', 'homeUpdateFailed'):
                    block = one(window, name)
                    if block.property('visible'):
                        assert edge(block) <= left(accounts) + 1, (size, state, name, edge(block), left(accounts))
                if state == 'ready':  # its own buttons too, whole (audit 2.1.52: they stood under «Акаунти»)
                    restart, notes = one(window, 'homeUpdateRestart'), one(window, 'homeUpdateNotes')
                    assert restart.width() >= restart.property('implicitWidth') - 1, (size, restart.property('text'), restart.width())
                    for button in (restart, notes):
                        assert not button.isVisible() or edge(button) <= left(accounts) + 1, (size, button.objectName(), edge(button), left(accounts))
                assert edge(one(window, 'mainMenuToggle')) <= left(quit_button) + 1, (size, state)
        window.setGeometry(0, 0, 1024, 640)
        updater.state = 'current'; updater.changed.emit(); spin()
        toggle = one(window, 'mainMenuToggle')
        toggle.clicked.emit()
        spin()
        assert one(window, 'mainMenuDrawer').property('visible'), 'the menu opens'
        QTest.keyClick(window, Qt.Key_Escape)
        spin()
        assert not one(window, 'mainMenuDrawer').property('visible'), 'Esc closes the menu'
        for key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):  # Tab reaches «Меню»: Enter opens it like Space (bench 2.1.39)
            toggle.forceActiveFocus()
            spin()
            QTest.keyClick(window, key)
            spin()
            assert one(window, 'mainMenuDrawer').property('visible'), ('the key opens the menu', key)
            QTest.keyClick(window, Qt.Key_Escape)
            spin()
            assert not one(window, 'mainMenuDrawer').property('visible'), ('Esc closes the menu', key)
        # Banners and the empty card exist and stay quiet while nothing asks for them (one camera, a server, no requests).
        for name in ('homeEmptyCard', 'homeNoServer', 'homeJoinRequest', 'homeRestartPending'):  # the passwords banner depends on the PC's saved keys (visible on the CI runner)
            assert not one(window, name).property('visible'), name
        (root / 'home-connection-tested').write_text('ok')
        window.setProperty('closingDown', True)  # a programmatic quit never asks «Вийти?»
        app.quit()
"""


def test_header_fits_small_windows_and_escape_closes_menu():
    script = HEAD + CHECK + TAIL
    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LOCALAPPDATA=temp)
        result = subprocess.run(
            [sys.executable, "-c", script, temp],
            cwd=str(Path(__file__).parent),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
