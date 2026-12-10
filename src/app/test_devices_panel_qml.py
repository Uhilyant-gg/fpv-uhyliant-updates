"""DevicesPanel.qml: search + found cameras only; saved devices live on the home screen (owner, 2026-12-05, «А»)."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import QObject, Property, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView

SAVED = {"id": "s1", "host": "192.168.1.20", "name": "Камера 1", "displayName": "Камера 1", "onboardingState": "ready",
         "archived": False, "lost": False, "active": True, "openipcIdentity": {"platform": "ssc30kq"}}
FOUND = {"id": "f1", "host": "192.168.1.21", "name": "OpenIPC 192.168.1.21", "displayName": "Камера · 852560",
         "onboardingState": "found", "archived": False, "lost": False,
         "openipcIdentity": {"platform": "ssc30kq", "sensor": "imx335", "firmware": "2.6.06.17", "mac": "00:11:22:aa:bb:cc"}}
NEW = {"host": "192.168.1.50", "name": "192.168.1.50", "openipc": False, "identityVerified": False, "authRequired": True,
       "identity": {"platform": "ssc30kq"}, "mac": "02:aa:bb:cc:dd:ee"}
ROUTER = {"host": "192.168.1.1", "name": "192.168.1.1", "openipc": False, "identityVerified": False, "authRequired": False,
          "identity": {}}

class Devices(QObject):
    changed = Signal()
    manualChanged = Signal()
    items = Property("QVariant", lambda self: [SAVED, FOUND], notify=changed)
    homeItems = Property("QVariant", lambda self: [SAVED], notify=changed)
    discovered = Property("QVariant", lambda self: [dict(SAVED), dict(FOUND), NEW, ROUTER, dict(ROUTER, host="192.168.1.5")], notify=changed)
    scanning = Property(bool, lambda self: False, notify=changed)
    scanDone = Property(int, lambda self: 254, notify=changed)
    scanTotal = Property(int, lambda self: 254, notify=changed)
    foundCount = Property(int, lambda self: 3, notify=changed)
    manualBusy = Property(bool, lambda self: False, notify=manualChanged)
    manualStatus = Property(str, lambda self: "", notify=manualChanged)
    manualMessage = Property(str, lambda self: "", notify=manualChanged)
    manualError = Property(str, lambda self: "", notify=manualChanged)
    manualResult = Property("QVariant", lambda self: {}, notify=manualChanged)
    @Slot(str, result="QVariant")
    def onboardingReadiness(self, host):
        return {"ready": host != "192.168.1.50", "stageable": False, "reason": ""}

app = QGuiApplication(sys.argv)
devices = Devices()
v = QQuickView(); v.setResizeMode(QQuickView.SizeRootObjectToView)
v.rootContext().setContextProperty("devicesModel", devices)
v.setSource(QUrl.fromLocalFile(str(Path("DevicesPanel.qml").resolve())))
assert v.status() == QQuickView.Ready, [e.toString() for e in v.errors()]
v.setColor("#121a23"); v.resize(900, 640); v.show()
for _ in range(8): app.processEvents()
def find(item, name, out=None):
    out = [] if out is None else out
    if item.objectName() == name: out.append(item)
    for c in item.childItems(): find(c, name, out)
    return out
def texts(item, out=None):
    out = [] if out is None else out
    t = item.property("text")
    if isinstance(t, str) and item.property("visible"): out.append(t)
    for c in item.childItems(): texts(c, out)
    return out
root = v.rootObject()
assert len(find(root, "foundCamera")) == 1, "the found camera waits with «Додати»"
assert len(find(root, "foundCard")) == 1, "only the camera not saved yet"
assert not find(root, "otherDevice"), "routers and PCs stay folded"
other = find(root, "devicesOther")[0]
assert other.property("visible") and other.property("text").startswith("Є ще 2 пристрої, не схожих на камеру"), other.property("text")
assert find(root, "devicesSearchText")[0].property("text") == "Знайдено камер: 2 · шукаю знову сам"
assert not find(root, "devicesSearchAgain"), "no «Шукати ще раз»: the search repeats by itself (owner 2026-12-10)"
assert not find(root, "savedCard"), "saved devices are on the home screen only"
# The found device described (owner, 2026-12-06, «А»): what it is, what the station will do; unknown said so.
what = find(root, "foundCameraWhat")[0].property("text")
assert what == "SSC30KQ · сенсор IMX335 · прошивка 2.6.06.17 · 192.168.1.21 · MAC 00:11:22:AA:BB:CC", what
assert "перепрошиє з нуля" in find(root, "foundCameraPlan")[0].property("text")
what = find(root, "foundCardWhat")[0].property("text")
assert what == "SSC30KQ · сенсор невідомий · прошивка невідома · 192.168.1.50 · MAC 02:AA:BB:CC:DD:EE", what
assert find(root, "foundCardPlan")[0].property("text").startswith("Потрібен пароль камери"), find(root, "foundCardPlan")[0].property("text")
shown = texts(root)
for gone in ("Камера 1", "Зробити активною", "Відомості", "Додати вручну"):
    assert gone not in shown, (gone, shown)
assert "Вказати IP вручну" in shown and "Прошити через адаптер" in shown, shown
shot = os.environ.get("DEVICES_PANEL_SHOT")
if shot:
    v.grabWindow().save(shot)
root.setProperty("otherOpen", True)
for _ in range(8): app.processEvents()
assert len(find(root, "otherDevice")) == 2, "unfolded on a click"
print("ok")
"""


def test_devices_panel_shows_only_search_and_found_devices():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
