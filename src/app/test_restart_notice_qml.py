"""The words before a restart by itself (main.watch_restart) are seen on every page (review of 1070: they were inside the
flight page, and the station restarts mostly from its home screen)."""

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

app = QGuiApplication(sys.argv)
engine = QQmlApplicationEngine()
engine.loadData('''
import QtQuick
import QtQuick.Window
Window {
    width: 640; height: 400; visible: true
    QtObject { id: theme; property color overlay: "black"; property color warn: "orange"; property color overlayText: "white" }
    RestartNotice { anchors.bottom: parent.bottom; anchors.horizontalCenter: parent.horizontalCenter }
}
'''.encode(), QUrl.fromLocalFile(str(Path("Scene.qml").resolve())))
root = engine.rootObjects()[0]
notice = root.findChild(QObject, "restartNotice")
assert not notice.property("visible")
notice.say("Станція зараз перезапуститься: групу змінено на іншому ПК, і ці слова довші за одне вікно станції.")
app.processEvents()
assert notice.property("visible") and 100 < notice.property("width") <= 640 - 32 and notice.property("height") > 20
assert "перезапуститься" in notice.findChild(QObject, "restartNoticeText").property("text")
print("ok")
"""


def test_the_notice_shows_what_it_is_told():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=HERE, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert done.returncode == 0 and "ok" in done.stdout, done.stdout + done.stderr


def test_it_stands_over_all_pages_not_inside_one():
    text = (HERE / "Main.qml").read_text(encoding="utf-8")
    pages = text.index('objectName: "mainPages"')
    end = pages + re.search(r"(?m)^    }$", text[pages:]).start()
    assert len(re.findall(r"(?m)^    RestartNotice \{", text[end:])) == 1 and "RestartNotice {" not in text[:end]
    assert "restartNotice.say(text)" in text.split("function sayRestart(text)", 1)[1][:80]
