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
import found_rows

MAC = "00:11:22:aa:bb:cc"

SAVED = {"id": "s1", "host": "192.168.1.20", "name": "Камера 1", "displayName": "Камера 1", "onboardingState": "ready", "deviceGroup": "01",
         "archived": False, "lost": False, "active": True, "openipcIdentity": {"platform": "ssc30kq"}}
FOUND = {"id": "f1", "host": "192.168.1.21", "name": "OpenIPC 192.168.1.21", "displayName": "Камера · 852560",
         "onboardingState": "found", "deviceGroup": "01", "archived": False, "lost": False,
         "openipcIdentity": {"platform": "ssc30kq", "sensor": "imx335", "firmware": "2.6.06.17", "mac": "00:11:22:aa:bb:cc"}}
NEW = {"host": "192.168.1.50", "name": "192.168.1.50", "openipc": False, "identityVerified": False, "authRequired": True,
       "identity": {"platform": "ssc30kq"}, "mac": "02:aa:bb:cc:dd:ee"}
ROUTER = {"host": "192.168.1.1", "name": "192.168.1.1", "openipc": False, "identityVerified": False, "authRequired": False,
          "identity": {}}

class Devices(QObject):
    changed = Signal()
    manualChanged = Signal()
    foundRows = Property("QVariantList", lambda self: found_rows.rows([SAVED, FOUND], [
        dict(SAVED, openipc=True), dict(FOUND, openipc=True, identityVerified=True, cameraId="e3822a" + "0" * 26, mac=MAC,
             identity={"soc": "ssc30kq", "sensor": "imx335", "firmware": "Uhiles 2.1.54"}, pilot={"id": "b" * 16, "name": "Ноутбук", "armed": False}),
        dict(FOUND, host="10.47.1.1", openipc=True, identityVerified=True, cameraId="e3822a" + "0" * 26, mac=MAC),
        NEW, ROUTER], lambda found: next((x for x in (SAVED, FOUND) if x["host"] == found["host"]), None), "a" * 16), notify=changed)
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

class Home(QObject):
    # camera_home.CameraHome: the found camera is the group's, the one behind a password is this account's.
    changed = Signal()
    revision = Property(int, lambda self: 1, notify=changed)
    @Slot("QVariant", result="QVariantMap")
    def place(self, camera):
        camera = camera.toVariant() if hasattr(camera, "toVariant") else camera
        if camera["host"] == FOUND["host"]:
            return {"mine": False, "title": "Знайдено камеру групи", "why": "…", "short": "Група «Альфа» · камера пілота Грім",
                    "text": "Камера пілота Грім вже у вашій групі «Альфа». Перепрошивати її не треба."}
        return {"mine": True, "title": "Знайдено вашу камеру", "why": "…",
                "text": "Ця камера вже у вашій групі «Бета». Перепрошивати її не треба."}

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
assert not find(root, "otherDevice") and not find(root, "devicesOther"), "routers and PCs are not listed (owner 2026-12-23)"
assert find(root, "devicesSearchText")[0].property("text") == "Знайдено камер: 2 · шукаю знову сам"
assert not find(root, "devicesSearchAgain"), "no «Шукати ще раз»: the search repeats by itself (owner 2026-12-10)"
assert not find(root, "savedCard"), "saved devices are on the home screen only"
# Everything known, one row a camera (owner 2027-01-01, instead of «no technical line» of 2026-12-23).
facts = [f.property("text") for f in find(find(root, "foundCamera")[0], "foundFact") if f.property("visible")]
assert facts == ["SSC30KQ · IMX335 · Uhiles 2.1.54", "Домашня мережа 192.168.1.21 · також через тунель",
                 "Зараз на зв’язку з іншою станцією «Ноутбук»"], facts
assert "перепрошиє з нуля" in find(root, "foundCameraPlan")[0].property("text")
assert find(root, "foundCardPlan")[0].property("text").startswith("Потрібен пароль камери"), find(root, "foundCardPlan")[0].property("text")
shown = texts(root)
for gone in ("Камера 1", "Зробити активною", "Відомості", "Додати вручну"):
    assert gone not in shown, (gone, shown)
assert "Вказати IP вручну" in shown and "Прошити через адаптер" in shown, shown
shot = os.environ.get("DEVICES_PANEL_SHOT")
if shot:
    v.grabWindow().save(shot)
# A camera that is already somebody's (owner's two PCs, 2026-12-28): where it belongs, never «нова» or a reflash.
home = Home()
v2 = QQuickView(); v2.setResizeMode(QQuickView.SizeRootObjectToView)
v2.rootContext().setContextProperty("devicesModel", devices)
v2.rootContext().setContextProperty("cameraHome", home)
v2.setSource(QUrl.fromLocalFile(str(Path("DevicesPanel.qml").resolve())))
v2.setColor("#121a23"); v2.resize(900, 640); v2.show()
for _ in range(8): app.processEvents()
shown = texts(v2.rootObject())
assert "Знайдено камеру групи · E3822A" in shown and "Знайдено вашу камеру" in shown, shown
assert "Група «Альфа» · камера пілота Грім · зараз на зв’язку з іншою станцією «Ноутбук»" in shown, shown
assert "Перепрошивати не треба." in shown and any("«Бета»" in t for t in shown), shown
assert not any("нову камеру" in t or "Нова камера OpenIPC" in t or "перепрошиє" in t for t in shown), shown
assert len(find(v2.rootObject(), "foundCameraAdd")) == 1, "the same one button"
if shot:
    v2.grabWindow().save(shot.replace(".png", "-home.png"))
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
