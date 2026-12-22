"""Camera 2's picture settings (owner 2026-12-17): only what the USB device has, applied on the camera, kept per
device and sent again when the agent comes back; brightness/contrast/saturation the device lacks go to this PC."""

import json
import urllib.parse

import usb_picture as up
from usb_picture import UsbPicture

# The E3822A's capture card as read on the drone (2026-12-17).
GRABBER = {
    "br": [0, -128, 127, 1, 0],
    "co": [128, 0, 255, 1, 128],
    "sa": [128, 0, 255, 1, 128],
    "hu": [0, -128, 127, 1, 0],
    "bl": [0, 0, 255, 1, 0],
}
# A UVC webcam: white balance and exposure with their automatic switches, no saturation.
WEBCAM = {
    "br": [128, 0, 255, 1, 128],
    "co": [32, 0, 64, 1, 32],
    "wba": [1, 0, 1, 1, 1],
    "wbt": [4600, 2800, 6500, 10, 4600],
    "ea": [1, 0, 1, 1, 1],
    "ex": [156, 3, 2047, 1, 156],
}


class Pip:
    def __init__(self, dev="534d:0021"):
        self.cameraId = "cam"
        self.available = True
        self.deviceId = dev


class Connections:
    def control_host(self, camera):
        return "10.0.0.2" if camera == "cam" else ""


class Camera:
    """The camera's uh_usbctl through the agent."""

    def __init__(self, controls=GRABBER, dev="534d:0021", firmware=True):
        self.controls = {k: list(v) for k, v in controls.items()}
        self.dev = dev
        self.firmware = firmware
        self.ours = True
        self.silent = False
        self.refuse = set()
        self.calls = []

    def runs_ours_at(self, host):
        return self.ours and host == "10.0.0.2"

    def encoder_json(self, host, path):
        assert len(path) <= 64, "the agent passes ≤64 bytes of path"
        self.calls.append(path)
        if self.silent:
            return None
        base, _, query = path.partition("?")
        if base != "/api/v1/usbctl" or not self.firmware:
            return {"httpStatus": 404}
        refused = False
        for key, value in urllib.parse.parse_qsl(query):
            if key in self.refuse:
                refused = True
                continue
            ctl = self.controls[key]
            ctl[0] = ctl[4] if value == "auto" else int(value)
        if refused:
            return {"ok": False, "error": "refused", "httpStatus": 400}
        answer = {"ok": True, "id": self.dev, "c": self.controls, "httpStatus": 200}
        assert len(json.dumps(answer)) < 1000
        return json.loads(json.dumps(answer))


def make(tmp_path, camera=None, pip=None, **kw):
    camera = camera or Camera()
    pip = pip or Pip(camera.dev)
    pic = UsbPicture(pip, Connections(), camera, store_path=tmp_path / "usb.json", run_async=False, poll_ms=0, **kw)
    return pic, camera, pip


def rows(pic):
    return {r["key"]: r for r in pic.view()["rows"]}


def sets(camera):
    return [c for c in camera.calls if "?" in c]


def test_the_grabber_shows_only_what_it_has_with_ukrainian_names(tmp_path):
    pic, camera, _ = make(tmp_path)
    assert pic.view()["known"] is False, "nothing before the camera answers"
    pic.watch(True)
    view = pic.view()
    assert view["known"] and view["pcKeys"] == [], "brightness, contrast, saturation: on the card itself"
    shown = rows(pic)
    assert list(shown) == ["br", "co", "sa", "hu", "bl"]
    assert [r["label"] for r in shown.values()] == [
        "Яскравість",
        "Контраст",
        "Насиченість",
        "Відтінок",
        "Компенсація засвітки",
    ]
    assert shown["br"]["min"] == -128 and shown["br"]["max"] == 127 and shown["br"]["auto"] is True
    assert sets(camera) == [], "looking changes nothing"


def test_a_value_goes_to_the_camera_and_is_kept_per_device(tmp_path):
    pic, camera, _ = make(tmp_path)
    pic.watch(True)
    pic.set("br", 40)
    assert sets(camera) == ["/api/v1/usbctl?br=40"]
    assert camera.controls["br"][0] == 40
    assert rows(pic)["br"]["value"] == 40 and rows(pic)["br"]["auto"] is False
    saved = json.loads((tmp_path / "usb.json").read_text(encoding="utf-8"))
    assert saved == {"cam": {"534d:0021": {"br": 40}}}
    pic.set("br", 999)
    assert camera.controls["br"][0] == 127, "clamped to the device's range"
    pic.set("br", "auto")
    assert camera.controls["br"][0] == 0 and rows(pic)["br"]["auto"] is True


def test_choices_are_sent_again_when_the_device_forgot_them(tmp_path):
    pic, camera, _ = make(tmp_path)
    pic.watch(True)
    pic.set("co", 200)
    pic.watch(False)
    # the camera restarted with a fresh card (or another station changed it): the station's choice is the truth
    camera2 = Camera()
    again, camera2, _ = make(tmp_path, camera2)
    again.tick()
    assert camera2.controls["co"][0] == 200
    assert sets(camera2) == ["/api/v1/usbctl?co=200"]
    camera2.calls.clear()
    again.tick()
    assert camera2.calls == [], "checked once while the agent stays"


def test_another_device_has_its_own_choices(tmp_path):
    pic, camera, pip = make(tmp_path)
    pic.watch(True)
    pic.set("br", 10)
    camera.controls, camera.dev = {k: list(v) for k, v in WEBCAM.items()}, "046d:0825"
    pip.deviceId = "046d:0825"
    pic.tick()
    assert rows(pic)["br"]["value"] == 128, "the webcam keeps its own"
    assert camera.controls["br"][0] == 128


def test_paired_rows_switch_the_device_automatic_off_and_on(tmp_path):
    camera = Camera(WEBCAM, "046d:0825")
    pic, camera, _ = make(tmp_path, camera)
    pic.watch(True)
    shown = rows(pic)
    assert list(shown) == ["br", "co", "wbt", "ex"], "the automatic switches are the rows' «Авто»"
    assert pic.view()["pcKeys"] == ["pcSaturation"], "only what the webcam lacks goes to this PC"
    assert shown["wbt"]["auto"] is True and shown["wbt"]["autoKey"] == "wba"
    assert shown["ex"]["text"] == "1/64"
    pic.set("ex", 50)
    assert sets(camera) == ["/api/v1/usbctl?ea=0&ex=50"], "the switch off first, in one go"
    assert rows(pic)["ex"]["auto"] is False and rows(pic)["ex"]["text"] == "1/200"
    camera.calls.clear()
    pic.set("ex", "auto")
    assert sets(camera) == ["/api/v1/usbctl?ea=1"], "«Авто»: the device decides, the value is its own"
    assert rows(pic)["ex"]["auto"] is True


def test_a_switch_without_its_value_is_a_switch_row(tmp_path):
    camera = Camera({"wba": [1, 0, 1, 1, 1]}, "1111:2222")
    pic, camera, _ = make(tmp_path, camera)
    pic.watch(True)
    assert rows(pic)["wba"]["kind"] == "switch"
    pic.set("wba", 0)
    assert camera.controls["wba"][0] == 0 and rows(pic)["wba"]["auto"] is False


def test_long_changes_are_split_for_the_agent(tmp_path):
    many = {k: [0, -100000, 100000, 1, 0] for k in ("br", "co", "sa", "hu", "sh", "ga", "gn", "bl", "zo")}
    pic, camera, _ = make(tmp_path, Camera(many, "1111:2222"))
    pic.watch(True)
    with pic._lock:
        pic._saved["cam"] = {"1111:2222": {k: -99999 for k in many}}
    pic._synced.clear()
    pic.watch(True)
    assert all(len(c) <= 64 for c in camera.calls) and len(sets(camera)) >= 2
    assert all(camera.controls[k][0] == -99999 for k in many)
    assert up.chunks({"a": 1}) == [{"a": 1}]


def test_reset_brings_the_device_own_back(tmp_path):
    pic, camera, _ = make(tmp_path)
    pic.watch(True)
    pic.set("br", 50)
    pic.set("hu", 20)
    pic.resetAll()
    assert camera.controls["br"][0] == 0 and camera.controls["hu"][0] == 0
    assert all(r["auto"] for r in rows(pic).values())


def test_a_refusal_is_said_on_its_row_and_the_choice_stays(tmp_path):
    pic, camera, _ = make(tmp_path)
    pic.watch(True)
    camera.refuse = {"sa"}
    pic.set("sa", 10)
    assert rows(pic)["sa"]["failed"] == "камера 2 не прийняла це значення"
    assert pic.view()["message"] == "камера 2 не прийняла це значення"
    camera.refuse = set()
    pic.watch(True)
    assert camera.controls["sa"][0] == 10 and rows(pic)["sa"]["failed"] == ""


def test_an_old_firmware_is_told_to_update_not_half_working(tmp_path):
    camera = Camera(firmware=False)
    pic, camera, _ = make(tmp_path, camera)
    for _ in range(up.NOTFOUND_TIMES):
        pic.watch(True)
    view = pic.view()
    assert view["old"] and view["rows"] == [] and view["pcKeys"] == []
    assert "оновіть її до Uhiles" in view["message"]


def test_a_device_without_controls_gets_the_pc_fallback(tmp_path):
    pic, camera, _ = make(tmp_path, Camera({}, "abcd:0001"))
    pic.watch(True)
    view = pic.view()
    assert view["known"] and view["rows"] == []
    assert view["pcKeys"] == ["pcBrightness", "pcContrast", "pcSaturation"]


def test_a_uvc_camera_with_many_controls(tmp_path):
    full = dict(WEBCAM, sh=[3, 0, 7, 1, 3], gn=[0, 0, 255, 1, 0], ga=[100, 72, 500, 1, 100], sa=[64, 0, 128, 1, 64])
    full.update(fa=[1, 0, 1, 1, 1], fo=[0, 0, 250, 5, 0], zo=[100, 100, 500, 1, 100], bl=[1, 0, 2, 1, 1])
    pic, camera, _ = make(tmp_path, Camera(full, "046d:085e"))
    pic.watch(True)
    assert list(rows(pic)) == ["br", "co", "sa", "sh", "ga", "gn", "bl", "wbt", "ex", "fo", "zo"]
    assert pic.view()["pcKeys"] == [], "the camera has all three itself"
    pic.set("fo", 120)
    assert sets(camera) == ["/api/v1/usbctl?fa=0&fo=120"]
    pic.set("sh", 6)
    assert camera.controls["sh"][0] == 6


def test_nothing_without_camera_2(tmp_path):
    pip = Pip()
    pip.available = False
    pic, camera, _ = make(tmp_path, pip=pip)
    pic.watch(True)
    assert camera.calls == [] and pic.view()["known"] is False


def test_parse_drops_unknown_and_bad_controls():
    got = up.parse({"ok": True, "id": "534d:0021", "c": {"br": [0, -1, 1, 1, 0], "xx": [1, 1, 1, 1, 1], "co": [1, 2]}})
    assert got == {"id": "534d:0021", "c": {"br": {"v": 0, "min": -1, "max": 1, "step": 1, "def": 0}}}
    assert up.parse({"ok": False}) is None and up.parse(None) is None
    assert up.parse({"ok": True, "id": "../x", "c": {}})["id"] == ""


def test_a_swapped_device_never_shows_or_gets_the_other_ones_controls(tmp_path):
    """Card → webcam → card: the rows of the one that is there, a slider never writes to the other one."""
    pic, camera, pip = make(tmp_path)
    pic.watch(True)
    pic.set("br", 10)
    pic.watch(False)
    camera.refuse = {"co"}
    pic.set("co", 5)
    assert rows(pic)["co"]["failed"]
    camera.refuse = set()
    card, webcam = camera.controls, {k: list(v) for k, v in WEBCAM.items()}
    camera.controls, camera.dev = webcam, "046d:0825"
    pip.deviceId = "046d:0825"
    assert not pic.view()["known"] and rows(pic) == {}, "not the card's rows while the webcam's are read"
    pic.set("sa", 1)
    pic.resetAll()
    assert not [c for c in sets(camera) if "sa=" in c]
    pic.tick()
    assert rows(pic)["br"]["value"] == 128 and not rows(pic)["co"]["failed"] and pic.view()["message"] == ""
    camera.controls, camera.dev = card, "534d:0021"
    pip.deviceId = "534d:0021"
    pic.tick()  # both were read before: read again all the same
    assert rows(pic)["br"]["value"] == 10 and "sa" in rows(pic)
