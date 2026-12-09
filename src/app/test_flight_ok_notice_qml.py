"""Тести 2.1.3, small items: «Політ … без проблем» loads without Qt's warning about anchors inside its Row, still
closes on a click; «Вийти» closes the flight bar's side sheets («Обладнання» stayed open on the home screen)."""

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import QObject, QPointF, Qt, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest

warnings = []
qInstallMessageHandler(lambda kind, context, message: warnings.append(message))
app = QGuiApplication(sys.argv)
engine = QQmlEngine()
wrapper = '''
import QtQuick
Window {
    id: w
    width: 800; height: 600; visible: true
    QtObject { id: theme; property color glass: "#202020"; property color ok: "green"; property color text: "white" }
    QtObject { id: blackBox; property var lastVerdict: ({notice: "Політ 8 хв · без проблем"}) }
    FlightOkNotice { id: n }
}
'''
component = QQmlComponent(engine)
component.setData(wrapper.encode(), QUrl.fromLocalFile(str(Path("Wrapper.qml").resolve())))
root = component.create()
assert root is not None, [e.toString() for e in component.errors()]
notice = root.findChild(QObject, "flightOkNotice")
assert notice is not None
notice.open()
for _ in range(20):
    app.processEvents()
assert notice.property("opened"), "the notice opens"
bad = [m for m in warnings if "anchors" in m or "FlightOkNotice" in m]
assert not bad, bad
x = notice.property("x") + notice.property("width") / 2
y = notice.property("y") + notice.property("height") / 2
QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, QPointF(x, y).toPoint())
for _ in range(20):
    app.processEvents()
assert not notice.property("visible"), "a click closes it"
print("ok")
"""


def test_flight_ok_notice_has_no_anchor_warning_and_closes_on_a_click():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=HERE, env=env, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout + result.stderr


def test_leaving_the_flight_closes_the_flight_bars_sheets():
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    body = re.search(r"function disconnectDevice\(\) \{(.*?)\n    \}", main, re.S).group(1)
    assert "closeFlightSheets();" in body
    sheets = re.search(r"function closeFlightSheets\(\) \{(.*?)\n    \}", main, re.S).group(1)
    for sheet in ("hardwarePopup", "connectionPopup", "controllerSidePopup", "videoPresetsPopup", "starlinkPopup"):
        assert sheet in sheets, sheet
        assert re.search(r"id: " + sheet + r"\b", main), sheet
