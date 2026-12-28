"""The look of the windows (owner 2026-12-25): one × at the same distance from the right edge everywhere, a narrow chart
shows «мін · сер · макс» whole on a line of its own."""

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
from PySide6.QtQml import QQmlComponent
from PySide6.QtQuick import QQuickView
app = QGuiApplication(sys.argv)
v = QQuickView(); v.resize(900, 600)
c = QQmlComponent(v.engine())
c.setData('''import QtQuick
import QtQuick.Layouts
Item { width: 900; height: 600
 UnifiedChart { objectName: "narrow"; width: 230; title: "Затримка"; decimals: 1; values: [120.5, 260.4, 1180.9]; spanText: "початок"; endText: "кінець" }
 UnifiedChart { objectName: "wide"; x: 300; width: 560; title: "Затримка"; decimals: 1; values: [120.5, 260.4, 1180.9]; spanText: "початок"; endText: "кінець" }
 Item { objectName: "win16"; y: 300; width: 400; height: 100
  RowLayout { anchors.fill: parent; anchors.margins: 16; Item { Layout.fillWidth: true } CloseButton { objectName: "x16" } } }
 Item { objectName: "win12"; y: 420; width: 400; height: 100
  WindowHeader { anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 } pad: 12; title: "Вікно"; closeName: "x12" } }
}'''.encode(), QUrl.fromLocalFile(str(Path("Host.qml").resolve())))
root = c.create(v.rootContext())
assert root is not None, [e.toString() for e in c.errors()]
root.setParentItem(v.contentItem()); v.show()
for _ in range(10): app.processEvents()
get = lambda top, name: top.findChild(QObject, name)
narrow, wide = get(root, "narrow"), get(root, "wide")
below = get(narrow, "chartStatsBelow")
assert below.property("visible") and below.property("text").count("·") == 2, below.property("text")
assert below.property("contentWidth") <= below.property("width") + 1 and not below.property("truncated")
assert get(narrow, "chartStats").property("text") == ""
assert not get(wide, "chartStatsBelow").property("visible") and get(wide, "chartStats").property("text").startswith("мін ")
assert not get(wide, "chartStats").property("truncated")
assert narrow.property("implicitHeight") > wide.property("implicitHeight")
for name, box in (("x16", "win16"), ("x12", "win12")):
    x, win = get(root, name), get(root, box)
    right = win.property("width") - x.mapToItem(win, x.property("width"), 0).x()
    assert abs(right - 10) < 0.6, (name, right)
print("ok")
"""


def test_a_narrow_chart_and_the_one_close_button():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", PYTHONIOENCODING="utf-8")
    if sys.platform == "win32":  # off the screen Windows gives no fonts: every text would be 0 wide
        env.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
    out = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=HERE, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert out.returncode == 0 and "ok" in out.stdout, out.stdout + out.stderr


def test_no_window_draws_a_close_button_of_its_own():
    for path in HERE.glob("[!_]*.qml"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "closeRequested()" in line and "onClicked" in line:
                assert not re.search(r'text: "✕"', line), f"{path.name}: use CloseButton"
