"""A Raspberry Pi is recognised and named, and nothing written for a camera ever runs on it."""

import threading

import pytest

import camera_report
import camera_setup
import device_models as dm

MODEL = "Raspberry Pi 5 Model B Rev 1.0"
PI_MAC, CAMERA_MAC = "2c:cf:67:00:00:01", "02:37:f2:00:00:01"


def test_the_catalogue():
    assert dm.KINDS[dm.CAMERA].supported and not dm.KINDS[dm.RASPBERRY_PI].supported
    assert dm.KINDS[dm.RASPBERRY_PI].delivery == dm.PACKAGE and not dm.KINDS[dm.RASPBERRY_PI].agent
    assert dm.find_pi(MODEL + "\0").soc == "BCM2712" and dm.find_pi(MODEL).h264 == ""
    assert dm.find_pi("Raspberry Pi 4 Model B Rev 1.5").h264 == "1920x1080@30"
    assert dm.find_pi("Raspberry Pi Compute Module 4S Rev 1.0") is None, "another board, not the CM4"
    assert dm.pi_name("Raspberry Pi 3 Model B Plus Rev 1.3") == "Raspberry Pi 3 Model B Plus", "named, not listed"
    for other in ("", "INFINITY6E SSC009B-S01A", "Orange Pi 5", "OpenIPC raspberry pi"):
        assert dm.kind_of_model(other) == dm.pi_name(other) == ""


def test_found_devices():
    assert dm.kind_of_found({"mac": PI_MAC, "camera": True}) == dm.RASPBERRY_PI
    assert dm.kind_of_found({"mac": PI_MAC.upper().replace(":", "-")}) == dm.RASPBERRY_PI
    assert dm.kind_of_found({"mac": PI_MAC, "camera": True, "openipc": True}) == dm.CAMERA, "a camera behind a Pi"
    assert dm.kind_of_found({"mac": CAMERA_MAC, "camera": True}) == dm.CAMERA
    assert dm.kind_of_found({"mac": CAMERA_MAC}) == dm.kind_of_found({}) == ""
    assert dm.is_camera({"deviceGroup": "01"}) and not dm.is_camera({"deviceGroup": "99"})


def client(version, model, ran, unreadable=False):
    class Out:
        def read(self):
            if unreadable:
                raise OSError("gone")
            return model.encode()

    class Transport:
        remote_version = version

    class Client:
        closed = False

        def connect(self, *a, **k):
            pass

        def get_transport(self):
            return Transport()

        def exec_command(self, command, timeout=None):
            ran.append(command)
            return None, Out(), None

        def close(self):
            Client.closed = True

    return Client


def test_no_camera_command_runs_on_a_pi(tmp_path):
    ran = []
    pi = client("SSH-2.0-OpenSSH_9.2p1 Debian-2", MODEL + "\0", ran)

    def shell(h, u, p):
        return camera_setup.CameraShell(h, u, p, tmp_path / "known", client_factory=pi)

    logins = [("root", "12345"), ("root", "other")]
    answer = camera_setup.with_camera("192.168.1.9", logins, shell, lambda s: pytest.fail("ran on a Pi"))
    assert answer["state"] == "not-camera" and "Raspberry Pi" in answer["message"] and pi.closed
    assert ran == [dm.MODEL_COMMAND], "one read, and no second password tried"


@pytest.mark.parametrize(
    "version, model, unreadable, asked",
    [
        ("SSH-2.0-dropbear_2022.83", MODEL, False, 0),  # every camera: no extra command
        ("SSH-2.0-OpenSSH_9.6", "SSC338Q board", False, 1),
        ("SSH-2.0-OpenSSH_9.6", "", True, 1),
    ],
)
def test_a_camera_is_let_in_as_before(tmp_path, version, model, unreadable, asked):
    ran = []
    factory = client(version, model, ran, unreadable)
    with camera_setup.CameraShell("192.168.1.9", "root", "12345", tmp_path / "known", client_factory=factory):
        assert len(ran) == asked


def test_the_search_names_a_pi_and_lists_no_camera(monkeypatch):
    import devices_routeaware
    import route_discovery

    macs = {"192.168.0.2": PI_MAC, "192.168.0.3": PI_MAC[:-1] + "2", "192.168.0.4": CAMERA_MAC}

    def fingerprint(host, cancel):
        ports = {"192.168.0.2": ["TCP 22"], "192.168.0.3": ["TCP 80", "TCP 22"], "192.168.0.4": ["TCP 80"]}[host]
        return {"host": host, "camera": "TCP 80" in ports, "openipc": False, "services": ports}

    monkeypatch.setattr(route_discovery, "fingerprint", fingerprint)
    monkeypatch.setattr(
        route_discovery, "attach_macs", lambda items: [x.update(mac=macs[x["host"]]) or x for x in items]
    )
    found = route_discovery.discover_targets(list(macs), threading.Event())
    assert {x["host"]: x["device"] for x in found} == {
        "192.168.0.2": dm.RASPBERRY_PI,
        "192.168.0.3": dm.RASPBERRY_PI,
        "192.168.0.4": dm.CAMERA,
    }
    assert not any(x["camera"] for x in found if x["device"] == dm.RASPBERRY_PI)
    monkeypatch.setattr(devices_routeaware, "discover_targets", lambda *a: found)
    worker, done = devices_routeaware.DiscoveryWorker(list(macs)), []
    worker.done.connect(lambda items, cancelled, error: done.append(items))
    worker.run()
    assert [x["host"] for x in done[0]] == ["192.168.0.4"]
    assert "192.168.0.2, 192.168.0.3" in worker.note and "Нічого не записано" in worker.note


ANSWER = """@@ chip
@@ cpu
processor\t: 0
processor\t: 1
processor\t: 2
processor\t: 3
@@ memory
MemTotal:         1893404 kB
@@ serial
/dev/ttyAMA0
/dev/ttyACM0
serial0 = /dev/ttyS0
@@ model
Raspberry Pi 4 Model B Rev 1.5
@@ system
PRETTY_NAME="Debian GNU/Linux 13 (trixie)"
64
arm64
note 192.168.7.31 dc:a6:32:01:02:03
@@ video
v4l-subdev0 imx708
video0 unicam-image
video11 bcm2835-codec-encode
usb Thermal Camera
@@ audio
capture pcmC1D0c
"""


def test_the_report_of_a_pi():
    report = camera_report.from_answer(ANSWER)
    assert report["device"] == dm.RASPBERRY_PI and report["name"] == "Raspberry Pi 4 Model B"
    assert report["can"] == {
        "codecs": {"h264": "hardware"},
        "h264Limit": "1920x1080@30",
        "cameras": [{"name": "imx708", "bus": "CSI"}, {"name": "Thermal Camera", "bus": "USB"}],
        "sound": True,
        "serial": ["/dev/ttyACM0", "/dev/ttyAMA0"],
        "waybeam": False,
    }
    text = camera_report.text(report)
    assert "апаратний" in text and "Нічого не записано" in text
    assert "192.168.7.31" not in text and "dc:a6:32" not in text
    five = camera_report.from_answer(ANSWER.replace("Pi 4", "Pi 5").replace("video11 bcm2835-codec-encode\n", ""))
    assert five["can"]["codecs"] == {"h264": "software"} and five["can"]["h264Limit"] == ""


def test_an_address_typed_by_hand_is_named_too():
    from test_devices_routeaware import ErrorState

    import devices_routeaware

    model = ErrorState()
    result = {"host": "192.168.1.50", "camera": True, "mac": PI_MAC}
    devices_routeaware.Devices._on_manual_done(model, result, "")
    assert model._manual_status == "error" and "Raspberry Pi: 192.168.1.50" in model.manualError
    assert not model._manual_result
