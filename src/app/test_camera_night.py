from camera_night import CameraNight


class Devices:
    activeId = "cam"


class Connections:
    def __init__(self, host="10.0.0.2"):
        self.host = host

    def control_host(self, camera):
        return self.host


class Camera:
    """Uhiles' picture module as the agent passes it on: v0.2.13+ answers «mono», older images do not."""

    def __init__(self, mono=True, answers=True):
        self.mono = mono
        self.answers = answers
        self.gray = False

    def __call__(self, host, path):
        if not self.answers:
            return None
        assert path.startswith("/api/v1/picture?mono=")
        if not self.mono:
            return {"ok": True, "brightness": {"v": 50, "max": 100, "auto": True}, "httpStatus": 200}
        self.gray = path.endswith("=on")
        return {"ok": True, "mono": {"on": self.gray, "auto": False}, "httpStatus": 200}


def make(answer="applied", host="10.0.0.2", camera=None):
    calls = []

    def call(h, path):
        calls.append(path)
        return {"state": answer}

    camera = camera if camera is not None else Camera()
    night = CameraNight(Devices(), Connections(host), call, camera, run_async=False, sleep=lambda s: None)
    return night, calls


def test_day_and_night():
    camera = Camera()
    night, calls = make(camera=camera)
    assert night.mode == ""
    night.setNight(True)
    assert calls == ["/night/on"] and night.mode == "night" and camera.gray
    assert night.message == "Ніч: шторку прибрано, картинка чорно-біла"
    night.setNight(False)
    assert night.mode == "day" and not camera.gray and night.message == "День: шторка на місці, картинка кольорова"


def test_night_says_only_what_the_camera_did():
    """Тести 2.1.3: the filter clicked, the picture stayed in colour, the station said «чорно-біла»."""
    night, _ = make(camera=Camera(mono=False))  # Uhiles ≤ 0.2.12: no colour-to-grey
    night.setNight(True)
    assert night.mode == "night" and "чорно-біла" not in night.message and "оновіть Uhiles" in night.message
    night.setNight(False)
    assert night.message == "День: шторка на місці"
    night, _ = make(camera=Camera(answers=False))  # the picture module did not answer
    night.setNight(True)
    assert night.message == "Ніч: шторку прибрано, але чорно-білою картинку камера не зробила"
    night, _ = make(camera=Camera(mono=False))
    night._picture = lambda h, p: {"httpStatus": 404}  # before v0.2.8: no picture module at all
    night.setNight(True)
    assert "оновіть Uhiles" in night.message


def test_unstick_flips_and_ends_in_day():
    camera = Camera()
    camera.gray = True
    night, calls = make(camera=camera)
    night.unstick()
    assert calls == ["/night/on", "/night/off", "/night/on", "/night/off"] and night.mode == "day"
    assert not camera.gray and night.message == "Шторку клацнуто кілька разів, камера в денному режимі"


def test_old_firmware_and_no_camera():
    night, calls = make("unsupported")
    night.setNight(True)
    assert night.mode == "" and "Uhiles" in night.message and not night.busy
    night, calls = make(host="")
    night.setNight(True)
    assert calls == [] and night.message == "Камера не на зв’язку"


def test_the_camera_settings_window_picks_its_camera():
    """«День / Ніч / Клацнути» moved to the camera ⚙ (owner 2026-12-10): that camera, also with none flown."""
    seen = []

    class Hosts:
        def control_host(self, camera):
            seen.append(camera)
            return "10.0.0.7" if camera == "other" else ""

    class NoneFlown:
        activeId = ""

    calls = []
    night = CameraNight(
        NoneFlown(),
        Hosts(),
        lambda h, p: calls.append((h, p)) or {"state": "applied"},
        Camera(),
        run_async=False,
        sleep=lambda s: None,
    )
    night.setNightFor("other", True)
    assert seen == ["other"] and calls == [("10.0.0.7", "/night/on")] and night.mode == "night"
    night.unstickFor("other")
    assert night.mode == "day"
