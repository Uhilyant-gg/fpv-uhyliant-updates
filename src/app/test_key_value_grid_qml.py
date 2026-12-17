"""The shared two-column table (KeyValueGrid.qml, owner 2026-12-17): labels in one column of one width, values start on
one vertical line, «· explanation» follows the main value, and no layout warning from the hover hint."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from PySide6.QtCore import QObject, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtQml import QQmlComponent, QQmlEngine

warnings = []
qInstallMessageHandler(lambda mode, ctx, msg: warnings.append(msg))
app = QGuiApplication([])
engine = QQmlEngine()
HOST = '''
import QtQuick
Item {
 width: 400; height: 300
 KeyValueGrid { objectName: "grid"; rowName: "r"; width: 400; rows: [
  {k: "Висота", v: "12 м · з антени", tip: "підказка"},
  {k: "Дуже довга назва рядка", v: "5 мс"},
  {k: "", v: "без назви"}] }
}
'''
comp = QQmlComponent(engine)
comp.setData(HOST.encode(), QUrl.fromLocalFile(sys.argv[1] + "/Host.qml"))
root = comp.create()
assert root is not None, comp.errors()
app.processEvents()
def walk(n):
    for c in QQuickItem.childItems(n):
        yield c
        yield from walk(c)


rows = [c for c in walk(root) if c.objectName() == "r"]
assert len(rows) == 3, len(rows)
# row (Item) -> its layout -> [label, value]
cells = [QQuickItem.childItems(QQuickItem.childItems(r)[0]) for r in rows]
vx = [c[1].property("x") for c in cells[:2]]
assert vx[0] == vx[1] and vx[0] > 0, vx          # the values of the labelled rows start on one vertical line
assert cells[0][0].property("width") == cells[1][0].property("width"), "one label column width"
assert cells[2][0].property("visible") is False and cells[2][1].property("x") == 0
assert rows[0].property("text") == "12 м · з антени" and rows[2].property("label") == ""
assert not [w for w in warnings if "anchors" in w or "ReferenceError" in w or "TypeError" in w], warnings
print("OK")
"""


def test_key_value_grid_two_columns(tmp_path):
    here = Path(__file__).resolve().parent
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    p = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(here)], capture_output=True, text=True, env=env, cwd=here, timeout=120
    )
    assert p.returncode == 0 and "OK" in p.stdout, p.stdout + p.stderr
