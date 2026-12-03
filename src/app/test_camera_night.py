from camera_night import CameraNight


class Devices:
    activeId = "cam"


class Connections:
    def __init__(self, host="10.0.0.2"):
        self.host = host

    def control_host(self, camera):
        return self.host


def make(answer="applied", host="10.0.0.2"):
    calls = []

    def call(h, path):
        calls.append(path)
        return {"state": answer}

    return CameraNight(Devices(), Connections(host), call, run_async=False, sleep=lambda s: None), calls


def test_day_and_night():
    night, calls = make()
    assert night.mode == ""
    night.setNight(True)
    assert calls == ["/night/on"] and night.mode == "night" and "чорно-біла" in night.message
    night.setNight(False)
    assert night.mode == "day"


def test_unstick_flips_and_ends_in_day():
    night, calls = make()
    night.unstick()
    assert calls == ["/night/on", "/night/off", "/night/on", "/night/off"] and night.mode == "day"


def test_old_firmware_and_no_camera():
    night, calls = make("unsupported")
    night.setNight(True)
    assert night.mode == "" and "не вміє" in night.message and not night.busy
    night, calls = make(host="")
    night.setNight(True)
    assert calls == [] and night.message == "Камера не на зв’язку"
