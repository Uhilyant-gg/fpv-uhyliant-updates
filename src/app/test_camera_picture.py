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

    def __init__(self, picture=True, nr3d=0):
        self.picture = picture
        self.ours = True
        self.calls = []
        self.levels = {"brightness": None, "contrast": None, "saturation": None}  # None = auto
        self.switches = {"nr3d": nr3d, "wdr": None}  # 3DNR: as the station leaves it (DEFAULTS); None = the bin's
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
    assert st["brightness"] == "auto" and st["nr3d"] == 0 and st["nr3dOn"] is False
    assert st["flicker"] == "50" and st["shutter"] == 0
    assert sets(camera) == [], "looking changes nothing"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def look(pic, clock, seconds=10.0):
    clock.now += seconds
    pic._watched_at = -1e9
    pic.tick()


def test_an_image_before_uh_picture_shows_only_shutter_and_flicker(tmp_path):
    clock = Clock()
    pic, camera = make(tmp_path, Camera(picture=False), clock=clock)
    pic.watch("cam")
    assert pic.stateFor("cam")["keys"] == ["flicker", "shutter"]
    pic.set("cam", "brightness", 70)  # kept for when the camera gets the new image, never sent to this one
    assert not any("brightness" in c for c in camera.calls)
    for _ in range(7):  # «not here» for a minute: believed
        look(pic, clock)
    camera.calls.clear()
    look(pic, clock)
    assert "/api/v1/picture" not in camera.calls, "a path the firmware lacks is not asked again every few seconds"


def test_changes_go_to_the_camera_at_once_and_are_kept(tmp_path):
    pic, camera = make(tmp_path)
    pic.watch("cam")
    pic.set("cam", "brightness", 60)
    pic.set("cam", "saturation", 150)  # % → the SDK's 32 = 1×
    pic.set("cam", "nr3d", 0)
    pic.set("cam", "flicker", "60")  # no choice any more: always 50 (owner, 2026-12-10)
    pic.set("cam", "shutter", 2000)
    assert sets(camera) == [
        "/api/v1/picture?brightness=60",
        "/api/v1/picture?saturation=48",
        "/api/v1/picture?nr3d=0",
        "/api/v1/set?isp.shutterMaxUs=2000",
    ]
    assert camera.levels["saturation"] == 48 and camera.switches["nr3d"] == 0 and camera.shutter == 2000
    st = pic.stateFor("cam")
    assert st["brightness"] == 60 and st["saturation"] == 150 and st["nr3d"] == 0 and st["flicker"] == "50"
    saved = json.loads((tmp_path / "pic.json").read_text(encoding="utf-8"))
    assert saved == {
        "cam": {"brightness": 60, "saturation": 150, "nr3d": 0, "shutter": 2000},
        cp.CAPABILITIES: {"cam": list(cp.KEYS)},
    }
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
    assert sets(camera) == []
    assert "cam" not in json.loads((tmp_path / "pic.json").read_text(encoding="utf-8")), "no choice kept"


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
    assert json.loads((tmp_path / "pic.json").read_text(encoding="utf-8")) == {}, "its capabilities go too"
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
    assert "Прошивка камери ще не відповідає" in pic.stateFor("cam")["reason"]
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


def test_a_failed_look_never_hides_a_row(tmp_path):
    """Owner's recording (2.1.5, 2026-12-10): «Яскравість/Контраст/Насиченість», 3DNR and WDR came and went every few
    seconds — one look got 503 «busy» from the encoder bridge for /api/v1/picture and the rows vanished."""
    pic, camera = make(tmp_path)
    pic.watch("cam")
    assert pic.stateFor("cam")["keys"] == list(cp.KEYS)
    real = camera.encoder_json

    def busy(host, path):
        if path.startswith("/api/v1/picture"):
            camera.calls.append(path)
            return {"ok": False, "httpStatus": 503}
        return real(host, path)

    camera.encoder_json = busy
    pic._watched_at = -1e9
    pic.tick()
    st = pic.stateFor("cam")
    assert st["keys"] == list(cp.KEYS) and st["brightness"] == "auto" and st["nr3dOn"] is False, "kept as known"
    camera.silent = True  # and no answer at all
    pic._watched_at = -1e9
    pic.tick()
    assert pic.stateFor("cam")["keys"] == list(cp.KEYS)
    # The station restarts while the camera is busy: the rows are there from the first moment.
    camera.silent = False
    pic2, _ = make(tmp_path, camera)
    assert pic2.stateFor("cam")["keys"] == list(cp.KEYS), "remembered in camera-picture.json"


def test_rows_go_only_when_the_firmware_has_no_such_path(tmp_path):
    clock = Clock()
    pic, camera = make(tmp_path, clock=clock)
    pic.watch("cam")
    camera.picture = False  # reflashed with an image before uh_picture: 404, not «busy»
    look(pic, clock)
    assert pic.stateFor("cam")["keys"] == list(cp.KEYS), "one «not here» is not believed (just after a boot)"
    for _ in range(6):
        look(pic, clock)
    assert pic.stateFor("cam")["keys"] == ["flicker", "shutter"], "«not here» for a minute: gone"
    saved = json.loads((tmp_path / "pic.json").read_text(encoding="utf-8"))
    assert saved[cp.CAPABILITIES] == {"cam": ["flicker", "shutter"]}


def test_the_last_click_wins_whatever_order_the_answers_come_in(tmp_path):
    """Owner's recording: «Найдовша витримка» went Авто → 1/500 → 1/250 → 1/120 → Авто under quick clicks. The last
    click shows at once, «застосовую…» until the camera took it; a stale answer never flips it back."""
    pic, camera = make(tmp_path)
    pic.watch("cam")
    real = camera.encoder_json
    clicks = iter([4000, 8333])

    def slow(host, path):
        answer = real(host, path)
        if path.startswith("/api/v1/set"):
            nxt = next(clicks, None)
            if nxt is not None:  # the pilot clicks again while the camera is still taking the previous value
                pic.set("cam", "shutter", nxt)
                st = pic.stateFor("cam")
                assert st["shutter"] == nxt and "shutter" in st["applying"], "shown at once, marked as being applied"
        if path.startswith("/api/v1/get"):  # a stale read-back: the camera still says the first value
            return {"ok": True, "data": {"field": "isp.shutterMaxUs", "value": 2000}, "httpStatus": 200}
        return answer

    camera.encoder_json = slow
    pic.set("cam", "shutter", 2000)
    assert sets(camera) == [
        "/api/v1/set?isp.shutterMaxUs=2000",
        "/api/v1/set?isp.shutterMaxUs=4000",
        "/api/v1/set?isp.shutterMaxUs=8333",
    ], "in the order clicked, the last one last"
    st = pic.stateFor("cam")
    assert st["shutter"] == 8333 and st["applying"] == [] and st["failed"] == {}, "the stale 2000 never shows"
    assert camera.shutter == 8333
    # The stale read-back makes the next look send the pilot's choice again, never take the camera's.
    camera.encoder_json = real
    pic._watched_at = -1e9
    pic.tick()
    assert pic.stateFor("cam")["shutter"] == 8333 and camera.shutter == 8333


def test_a_refused_choice_stays_with_its_reason_and_is_tried_again(tmp_path):
    pic, camera = make(tmp_path)
    pic.watch("cam")
    real = camera.encoder_json
    camera.refuse = True

    def refusing(host, path):
        if camera.refuse and path.startswith("/api/v1/set?isp.shutterMaxUs="):
            camera.calls.append(path)
            return {"ok": False, "httpStatus": 503}
        return real(host, path)

    camera.encoder_json = refusing
    pic.set("cam", "shutter", 2000)
    assert sets(camera).count("/api/v1/set?isp.shutterMaxUs=2000") == 1, "not hammered in a loop"
    pic.set("cam", "wdr", 1)  # the next click also tries the refused one once more
    st = pic.stateFor("cam")
    assert st["shutter"] == 2000 and st["failed"] == {"shutter": "камера зайнята, пробую ще раз"}, "the choice stays"
    assert st["applying"] == [] and camera.switches["wdr"] == 1, "the other click still went"
    camera.refuse = False
    pic._watched_at = -1e9
    pic.tick()
    st = pic.stateFor("cam")
    assert camera.shutter == 2000 and st["shutter"] == 2000 and st["failed"] == {}


def test_lamps_are_always_50_hz(tmp_path):
    """Owner (2026-12-10): «мерехтіння лампи не потрібна функція, просто вистав 50 і прибери налаштування на станції».
    Every camera of ours gets 50 Hz when its agent comes, choices saved or not; a stored 60/off is dropped."""
    (tmp_path / "pic.json").write_text(json.dumps({"cam": {"flicker": "60", "wdr": 1}}), encoding="utf-8")
    camera = Camera()
    camera.hz = "60"  # set so by an older station
    pic, _ = make(tmp_path, camera)
    pic.tick()  # nobody looks at it: still put back when its agent is there
    assert camera.hz == "50" and "/api/v1/flicker?hz=50" in sets(camera)
    pic.set("cam", "flicker", "off")
    assert camera.hz == "50", "no choice from the station"
    assert "flicker" not in json.loads((tmp_path / "pic.json").read_text(encoding="utf-8"))["cam"]
    fresh = Camera()
    fresh.hz = "off"
    pic2, _ = make(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, fresh)
    pic2.tick()
    assert fresh.hz == "50", "a camera with no choices saved gets 50 too"


def test_3dnr_is_off_until_the_pilot_switches_it_on(tmp_path):
    """Owner (2026-12-10, «А»): the camera's 3DNR left stale square blocks over half the frame on fast motion (the
    «мозаїка»; raw captures: gone with 3DNR off). The station switches it off on every camera of ours with no choice
    saved; the pilot may switch it on again, and «Як у камери» brings the station's off back, not the bin's own."""
    camera = Camera(nr3d=None)  # the bin's own: on
    pic, _ = make(tmp_path, camera)
    pic.tick()  # nobody looks: still put right when its agent is there
    assert camera.switches["nr3d"] == 0 and "/api/v1/picture?nr3d=0" in sets(camera)
    assert pic.stateFor("cam")["nr3d"] == 0
    pic.set("cam", "nr3d", 1)
    assert camera.switches["nr3d"] == 1 and pic.stateFor("cam")["nr3d"] == 1, "the pilot's choice wins"
    pic2, again = make(tmp_path, Camera(nr3d=1))
    pic2.tick()
    assert again.switches["nr3d"] == 1, "kept across a restart, never switched off behind the pilot"
    pic2.set("cam", "nr3d", "auto")
    assert again.switches["nr3d"] is None, "«Авто» = the bin's own, when the pilot asks for it"
    pic2.resetAll("cam")
    assert again.switches["nr3d"] == 0 and again.switches["wdr"] is None


def test_a_path_missing_just_after_a_boot_comes_back_with_the_agent(tmp_path):
    """Test session on the real drone (2.1.5): read just after a boot, /api/v1/picture answered 404 once, the window
    showed only the shutter and flicker and never asked again although the camera has them."""
    clock = Clock()
    pic, camera = make(tmp_path, clock=clock)
    camera.picture = False  # Waybeam up, uh_picture not yet
    pic.watch("cam")
    assert pic.stateFor("cam")["keys"] == ["flicker", "shutter"]
    camera.picture = True
    look(pic, clock, 5.0)
    assert pic.stateFor("cam")["keys"] == list(cp.KEYS), "asked at the next look, the rows come"
    # Believed gone after a long «not here»… and asked afresh as soon as the agent comes back (a reboot, a reflash).
    camera.picture = False
    for _ in range(8):
        look(pic, clock)
    assert pic.stateFor("cam")["keys"] == ["flicker", "shutter"]
    camera.picture, camera.ours = True, False
    look(pic, clock)
    camera.ours = True
    look(pic, clock)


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
