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
    ".fpv.enabled": "false",
    ".mdns.enabled": "true",
    ".system.unsafe": "false",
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
    assert camera.config[".fpv.enabled"] == "true" and camera.config[".mdns.enabled"] == "true"
    assert ".webrtc.iceServers" not in camera.config, "no public STUN server"
    assert ".netip.enabled" in result["missing"] and not result["failed"]
    assert sum(c.startswith("killall -1 majestic") for c in camera.ran) == 1, "majestic reloads its settings once"
    assert camera_fpv.summary(result)["ok"]


def test_the_station_sets_the_camera_s_clock():
    camera = Majestic({})
    camera_fpv.apply(camera, clock=lambda: 1_800_000_000)
    assert camera.ran[-1].startswith('date -u -s "2027-01-15 08:00:00"')


def test_nothing_changed_nothing_reloaded_and_unknown_keys_left_alone():
    camera = Majestic({key: value for key, value in camera_fpv.SETTINGS})
    result = camera_fpv.apply(camera)
    assert result["set"] == [] and not any(c.startswith("killall") for c in camera.ran)
    camera = Majestic({})
    result = camera_fpv.apply(camera)
    assert len(result["missing"]) == len(camera_fpv.SETTINGS)
    assert not any(c.startswith(("cli -s", "cli -d")) for c in camera.ran)


def test_crontab_services_and_ntp_are_switched_off():
    camera = Majestic({})
    camera_fpv.apply(camera)
    assert camera_fpv.OFF_COMMAND in camera.ran and camera_fpv.OFF_CHECK in camera.ran
    for word in ("openwall", "telegram", "ntfy", "sysupgrade"):
        assert word in camera_fpv.CRON_PATTERN


class EmptyYaml:
    """The official firmware 2026-12 (the owner's SSC30KQ, 2026-12-07): /etc/majestic.yaml is EMPTY, majestic runs on
    its built-in defaults and saves only what differs from them; ``cli -g`` answers nothing (exit 1) for a default.
    majestic's API on the camera itself (127.0.0.1, no login) answers every key; /api/v1/set changes one."""

    def __init__(self, defaults, cli_writes=True, api=True):
        self.defaults = {k: dict(v) for k, v in defaults.items()}
        self.file = {}  # ".section.key" -> value: what /etc/majestic.yaml holds
        self.cli_writes = cli_writes
        self.api = api
        self.ran = []

    def running(self):
        out = {k: dict(v) for k, v in self.defaults.items()}
        for key, value in self.file.items():
            section, name = key[1:].split(".", 1)
            out.setdefault(section, {})[name] = value
        return out

    def run(self, command):
        import json
        import re

        self.ran.append(command)
        parts = command.split()
        if parts[:2] == ["cli", "-g"]:
            value = self.file.get(parts[2])
            return (0, str(value)) if value is not None else (1, "")
        if parts[:2] == ["cli", "-s"]:
            if not self.cli_writes:
                return 1, ""
            self.file[parts[2]] = parts[3]
            return 0, ""
        if parts[:2] == ["cli", "-d"]:
            self.file.pop(parts[2], None)
            return 0, ""
        if "/api/v1/config.json" in command:
            return (0, json.dumps(self.running())) if self.api else (1, "")
        match = re.search(r"/api/v1/set\?(\w+)\.(\w+)=([\w.:x-]+)'", command)
        if match:
            section, name, value = match.groups()
            if not self.api or name not in self.defaults.get(section, {}):
                return 1, ""
            self.file[f".{section}.{name}"] = value
            return 0, ""
        return 0, ""


DEFAULTS = {
    "system": {"telemetry": True, "unsafe": False},
    "isp": {"slowShutter": "medium"},
    "video0": {"enabled": True, "codec": "h264", "size": "2560x1920", "fps": 20, "gopSize": 1.0},
    "video1": {"enabled": False},
    "jpeg": {"enabled": True},
    "hls": {"enabled": False},
    "onvif": {"enabled": True},
    "mqtt": {"enabled": False},
    "netip": {"enabled": False},
    "mdns": {"enabled": True},
    "watchdog": {"enabled": True, "timeout": 300},
    "fpv": {"enabled": False},
}


def test_an_empty_majestic_yaml_still_gets_the_fpv_settings():
    """The bug found on the real camera: every key was «missing» (cli knew none of them) and nothing was set."""
    camera = EmptyYaml(DEFAULTS)
    result = camera_fpv.apply(camera)
    running = camera.running()
    assert running["video0"]["size"] == "1280x720" and running["fpv"]["enabled"] == "true"
    assert running["isp"]["slowShutter"] == "disabled" and running["system"]["telemetry"] == "false"
    assert running["onvif"]["enabled"] == "false" and running["jpeg"]["enabled"] == "false"
    assert ".video0.gopSize" in result["ok"], "1.0 from the API is the same as 1"
    assert ".watchdog.enabled" in result["ok"] and ".hls.enabled" in result["ok"]
    assert ".video0.size" not in result["missing"] and ".p2p.enabled" in result["missing"]
    assert ".watchdog.enabled" not in camera.file, "a default is never written into the file"
    assert not result["failed"] and camera_fpv.summary(result)["ok"]
    assert sum("/api/v1/config.json" in c for c in camera.ran) == 1, "majestic is asked once"
    assert sum(c.startswith("killall -1 majestic") for c in camera.ran) == 1


def test_a_key_cli_cannot_write_goes_through_majestic_s_api():
    camera = EmptyYaml(DEFAULTS, cli_writes=False)
    result = camera_fpv.apply(camera)
    assert camera.running()["video0"]["size"] == "1280x720" and not result["failed"]
    assert any("/api/v1/set?video0.size=1280x720" in c for c in camera.ran)


def test_without_majestic_s_api_an_empty_yaml_is_left_as_before():
    camera = EmptyYaml(DEFAULTS, api=False)
    result = camera_fpv.apply(camera)
    assert len(result["missing"]) == len(camera_fpv.SETTINGS) and not camera.file
