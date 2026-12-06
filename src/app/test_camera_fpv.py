"""FPV settings «Підготовка камери» puts on a camera with the official OpenIPC firmware (camera_fpv)."""

import camera_fpv


class Majestic:
    """majestic's ``cli`` on the camera: -g reads (nothing for a key it does not have), -s sets, -d removes."""

    def __init__(self, config):
        self.config = dict(config)
        self.ran = []

    def run(self, command):
        self.ran.append(command)
        parts = command.split()
        if parts[:2] == ["cli", "-g"]:
            value = self.config.get(parts[2])
            return (0, str(value)) if value is not None else (1, "")
        if parts[:2] == ["cli", "-s"]:
            if parts[2] not in self.config:
                return 1, "no such key"
            self.config[parts[2]] = parts[3]
            return 0, ""
        if parts[:2] == ["cli", "-d"]:
            self.config.pop(parts[2], None)
            return 0, ""
        return 0, ""


SURVEILLANCE = {
    ".video0.size": "2560x1920",
    ".video0.gopSize": "4",
    ".isp.slowShutter": "medium",
    ".system.telemetry": "true",
    ".onvif.enabled": "true",
    ".jpeg.enabled": "true",
    ".hls.enabled": "true",
    ".video1.enabled": "true",
    ".watchdog.enabled": "true",
    ".webrtc.iceServers": "stun:stun.cloudflare.com:3478",
}


def test_surveillance_defaults_become_fpv_settings():
    camera = Majestic(SURVEILLANCE)
    result = camera_fpv.apply(camera)
    assert camera.config[".video0.size"] == "1280x720" and camera.config[".video0.gopSize"] == "1"
    assert camera.config[".isp.slowShutter"] == "disabled"
    for key in (".system.telemetry", ".onvif.enabled", ".jpeg.enabled", ".hls.enabled", ".video1.enabled"):
        assert camera.config[key] == "false", key
    assert camera.config[".watchdog.enabled"] == "true", "the watchdog stays on"
    assert ".webrtc.iceServers" not in camera.config, "no public STUN server"
    assert result["missing"] == [".netip.enabled"] and not result["failed"]
    assert camera.ran[-1].startswith("killall -1 majestic"), "majestic reloads its settings once"
    assert camera_fpv.summary(result) == {"ok": True, "missing": [".netip.enabled"]}


def test_nothing_changed_nothing_reloaded_and_unknown_keys_left_alone():
    camera = Majestic({key: value for key, value in camera_fpv.SETTINGS})
    result = camera_fpv.apply(camera)
    assert result["set"] == [] and not any(c.startswith("killall") for c in camera.ran)
    camera = Majestic({})
    result = camera_fpv.apply(camera)
    assert len(result["missing"]) == len(camera_fpv.SETTINGS)
    assert not any(c.startswith(("cli -s", "cli -d")) for c in camera.ran)
