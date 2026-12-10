"""«Картинка» of an Uhiles camera (owner, 2026-12-09): applied live, kept per camera, sent again when the camera comes
back; what the firmware lacks is hidden; never mirror/flip."""

import json
import urllib.parse

import camera_picture as cp
from camera_picture import CameraPicture


class Devices:
    activeId = "cam"


class Connections:
    def __init__(self):
        self.hosts = {"cam": "10.0.0.2"}

    def control_host(self, camera):
        return self.hosts.get(camera, "")


class Camera:
    """The camera's Waybeam through the agent: our uh_picture + uh_flicker + Waybeam's isp.shutterMaxUs."""

    def __init__(self, picture=True):
        self.picture = picture
        self.ours = True
        self.calls = []
        self.levels = {"brightness": None, "contrast": None, "saturation": None}  # None = auto
        self.switches = {"nr3d": None, "wdr": None}
        self.on = {"nr3d": True, "wdr": False}
        self.hz = "50"
        self.shutter = 0
        self.silent = False

    def runs_ours_at(self, host):
        return self.ours and host == "10.0.0.2"

    def status(self):
        st = {"ok": True, "httpStatus": 200}
        for key, value in self.levels.items():
            st[key] = {
                "v": 50 if value is None else value,
                "max": 127 if key == "saturation" else 100,
                "auto": value is None,
            }
        for key, value in self.switches.items():
            st[key] = {"on": self.on[key] if value is None else bool(value), "auto": value is None}
        return st

    def encoder_json(self, host, path):
        assert len(path) <= 64, "the agent passes ≤64 bytes of path"
        assert "mirror" not in path and "flip" not in path
        self.calls.append(path)
        if self.silent:
            return None
        base, _, query = path.partition("?")
        args = dict(urllib.parse.parse_qsl(query, keep_blank_values=True))
        if base == "/api/v1/picture":
            if not self.picture:
                return {"httpStatus": 404}
            for key, value in args.items():
                if key in self.levels:
                    self.levels[key] = None if value == "auto" else int(value)
                elif key in self.switches:
                    self.switches[key] = None if value == "auto" else int(value)
            return self.status()
        if base == "/api/v1/flicker":
            if "hz" in args:
                if args["hz"] not in ("off", "50", "60"):
                    return {"ok": False, "httpStatus": 400}
                self.hz = args["hz"]
            return {"ok": True, "hz": self.hz, "applied": self.hz, "httpStatus": 200}
        if base == "/api/v1/get":
            return {"ok": True, "data": {"field": "isp.shutterMaxUs", "value": self.shutter}, "httpStatus": 200}
        if base == "/api/v1/set":
            self.shutter = int(args["isp.shutterMaxUs"])
            return {"ok": True, "httpStatus": 200}
        return {"httpStatus": 404}


def make(tmp_path, camera=None, **kw):
    camera = camera or Camera()
    pic = CameraPicture(
        Devices(), Connections(), camera, store_path=tmp_path / "pic.json", run_async=False, poll_ms=0, **kw
    )
    return pic, camera


def sets(camera):
    return [c for c in camera.calls if "=" in c]


def test_the_window_shows_what_the_camera_has(tmp_path):
    pic, camera = make(tmp_path)
    assert pic.stateFor("cam")["known"] is False
    pic.watch("cam")
    st = pic.stateFor("cam")
    assert st["known"] and st["keys"] == list(cp.KEYS)
    assert st["brightness"] == "auto" and st["nr3d"] == "auto" and st["nr3dOn"] is True
    assert st["flicker"] == "50" and st["shutter"] == 0
    assert sets(camera) == [], "looking changes nothing"


def test_an_image_before_uh_picture_shows_only_shutter_and_flicker(tmp_path):
    pic, camera = make(tmp_path, Camera(picture=False))
    pic.watch("cam")
    assert pic.stateFor("cam")["keys"] == ["flicker", "shutter"]
    pic.set("cam", "brightness", 70)  # kept for when the camera gets the new image, never sent to this one
    assert not any("brightness" in c for c in camera.calls)
    camera.calls.clear()
    pic.tick()
    assert "/api/v1/picture" not in camera.calls, "a 404 path is not asked again every few seconds"


def test_changes_go_to_the_camera_at_once_and_are_kept(tmp_path):
    pic, camera = make(tmp_path)
    pic.watch("cam")
    pic.set("cam", "brightness", 60)
    pic.set("cam", "saturation", 150)  # % → the SDK's 32 = 1×
    pic.set("cam", "nr3d", 0)
    pic.set("cam", "flicker", "60")
    pic.set("cam", "shutter", 2000)
    assert sets(camera) == [
        "/api/v1/picture?brightness=60",
        "/api/v1/picture?saturation=48",
        "/api/v1/picture?nr3d=0",
        "/api/v1/flicker?hz=60",
        "/api/v1/set?isp.shutterMaxUs=2000",
    ]
    assert camera.levels["saturation"] == 48 and camera.switches["nr3d"] == 0 and camera.shutter == 2000
    st = pic.stateFor("cam")
    assert st["brightness"] == 60 and st["saturation"] == 150 and st["nr3d"] == 0 and st["flicker"] == "60"
    saved = json.loads((tmp_path / "pic.json").read_text(encoding="utf-8"))
    assert saved == {"cam": {"brightness": 60, "saturation": 150, "nr3d": 0, "flicker": "60", "shutter": 2000}}
    pic.set("cam", "brightness", "auto")
    assert sets(camera)[-1] == "/api/v1/picture?brightness=auto" and camera.levels["brightness"] is None


def test_bad_values_are_refused_before_the_camera(tmp_path):
    pic, camera = make(tmp_path)
    pic.watch("cam")
    for key, value in (
        ("brightness", 101),
        ("saturation", -1),
        ("nr3d", 2),
        ("flicker", "55"),
        ("shutter", 3000),
        ("mirror", 1),
        ("flip", True),
    ):
        pic.set("cam", key, value)
    assert sets(camera) == [] and not (tmp_path / "pic.json").exists()


def test_the_saved_look_comes_back_when_the_camera_does(tmp_path):
    pic, camera = make(tmp_path)
    pic.watch("cam")
    pic.set("cam", "contrast", 70)
    pic.set("cam", "wdr", 1)
    pic.unwatch()
    # Reflashed with -n (or set by another station): the camera is back on its own look.
    fresh = Camera()
    pic2, _ = make(tmp_path, fresh)
    pic2.tick()
    assert sets(fresh) == ["/api/v1/picture?contrast=70", "/api/v1/picture?wdr=1"]
    fresh.calls.clear()
    pic2.tick()
    assert fresh.calls == [], "checked once while its agent stays: no polling of a camera nobody looks at"
    # The agent goes away and comes back (power cycle): checked again; it kept the values → nothing sent.
    fresh.ours = False
    pic2.tick()
    fresh.ours = True
    pic2.tick()
    assert fresh.calls and sets(fresh) == []


def test_no_answer_says_so_and_retries_on_the_next_look(tmp_path):
    pic, camera = make(tmp_path)
    pic.watch("cam")
    camera.silent = True
    pic.set("cam", "brightness", 40)
    assert pic.stateFor("cam")["message"] == "Камера не відповіла. Спробуйте ще раз"
    camera.silent = False
    pic._watched_at = -1e9
    pic.tick()
    assert camera.levels["brightness"] == 40 and pic.stateFor("cam")["message"] == ""


def test_not_our_firmware_is_never_asked(tmp_path):
    pic, camera = make(tmp_path)
    camera.ours = False
    pic.watch("cam")
    pic.set("cam", "brightness", 40)
    assert camera.calls == [] and pic.stateFor("cam")["message"] == "Камера не на зв’язку"


def test_reset_all_and_forget(tmp_path):
    pic, camera = make(tmp_path)
    pic.watch("cam")
    pic.set("cam", "brightness", 30)
    pic.set("cam", "shutter", 1000)
    pic.set("cam", "flicker", "off")
    pic.resetAll("cam")
    assert camera.levels["brightness"] is None and camera.shutter == 0 and camera.hz == "50"
    pic.forget("cam")
    assert json.loads((tmp_path / "pic.json").read_text(encoding="utf-8")) == {}
    assert pic.stateFor("cam")["known"] is False


def test_saturation_scale():
    assert cp.saturation_to_camera(100) == 32 and cp.saturation_to_camera(0) == 0 and cp.saturation_to_camera(200) == 64
    assert cp.saturation_to_ui(32) == 100 and cp.saturation_to_ui(127) == 200
    assert not cp.differs("saturation", 101, 100), "the same camera value is no change"


def test_the_block_says_why_it_shows_nothing(tmp_path):
    """«Тести 2.1.3» (2026-12-10): the flight screen's ⚙ had no «Камера» block and said nothing. Now one line says why."""
    pic, camera = make(tmp_path)
    assert pic.stateFor("")["reason"] == "Невідомо, з якої камери цей потік."
    assert "не на зв’язку" in pic.stateFor("stream-uuid")["reason"], "a stream's id has no camera address"
    camera.ours = False
    pic.watch("cam")
    assert "Агент камери ще не відповідає" in pic.stateFor("cam")["reason"]
    camera.ours, camera.silent = True, True
    pic._watched_at = -1e9
    pic.tick()
    assert "не відповіла" in pic.stateFor("cam")["reason"]
    camera.silent = False
    pic._watched_at = -1e9
    pic.tick()
    assert pic.stateFor("cam")["known"], "the agent answers: the controls, no reason"


def test_a_firmware_without_any_of_it_says_so(tmp_path):
    class Old(Camera):
        def encoder_json(self, host, path):
            self.calls.append(path)
            return {"httpStatus": 404}

    pic, camera = make(tmp_path, Old())
    pic.watch("cam")
    assert pic.stateFor("cam")["reason"] == "Прошивка камери не має цих налаштувань: оновіть Uhiles."


def test_what_the_camera_could_not_answer_is_read_again_and_again_when_its_agent_comes_back(tmp_path):
    """2.1.5 on the owner's drone: read while the agent was missing / starting, «Картинка» showed only the shutter and
    anti-flicker and never read again."""
    pic, camera = make(tmp_path)
    picture_silent = {"on": True}
    plain = camera.encoder_json

    def busy_picture(host, path):
        if path.startswith("/api/v1/picture") and picture_silent["on"]:
            camera.calls.append(path)
            return None  # the bridge did not answer this one (camera still starting)
        return plain(host, path)

    camera.encoder_json = busy_picture
    pic.watch("cam")
    pic.unwatch()  # the window closed: only the agent's return or a partial read brings a look now
    assert pic.stateFor("cam")["keys"] == ["flicker", "shutter"]
    picture_silent["on"] = False
    pic.tick()
    assert pic.stateFor("cam")["keys"] == list(cp.KEYS), "a part that did not answer is asked again"
    camera.calls.clear()
    pic.tick()
    assert camera.calls == [], "a whole read is not repeated"

    # The image's uh_picture answered 404 right after a power-on; then the agent went away and came back.
    camera.picture = False
    pic.forget("cam")
    pic.watch("cam")
    pic.unwatch()
    assert pic.stateFor("cam")["keys"] == ["flicker", "shutter"]
    camera.ours = False
    pic.tick()
    camera.picture = True
    camera.ours = True
    camera.calls.clear()
    pic.tick()
    assert "/api/v1/picture" in camera.calls, "the agent came back: a 404 of before is asked again"
    assert pic.stateFor("cam")["keys"] == list(cp.KEYS)
