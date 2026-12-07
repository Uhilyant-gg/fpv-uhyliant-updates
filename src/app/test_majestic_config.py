"""majestic's running settings read on the camera (majestic_config): what ``cli -g`` cannot know on an empty
/etc/majestic.yaml (official OpenIPC 2026-12)."""

import json

import majestic_config as mc
import pytest


class Session:
    def __init__(self, config=None, code=0):
        self.config, self.code, self.ran = config, code, []

    def run(self, command):
        self.ran.append(command)
        if command == mc.COMMAND:
            return self.code, json.dumps(self.config) if self.config is not None else ""
        return 1, ""


def test_values_read_like_cli_prints_them():
    config = mc.parse(
        '{"video0": {"size": "1920x1080", "gopSize": 1.0, "bitrate": 4096, "enabled": true},'
        ' "fpv": {"enabled": false}, "x": 1, "isp": {"exposure": {"value": 7, "min": 1}}}'
    )
    assert mc.value(config, ".video0.size") == "1920x1080"
    assert mc.value(config, ".video0.gopSize") == "1" and mc.value(config, ".video0.bitrate") == "4096"
    assert mc.value(config, ".video0.enabled") == "true" and mc.value(config, ".fpv.enabled") == "false"
    assert mc.value(config, ".isp.exposure") == "7", "a key with its range: its value"
    assert mc.value(config, ".video0.nosuch") is None and mc.value(config, ".nosuch.key") is None
    assert mc.value(config, "video0.size") is None and "x" not in config
    assert mc.parse("") == {} and mc.parse("not json") == {} and mc.parse("[1]") == {}


def test_failed_cli_reads_are_answered_from_majestic_once():
    session = Session({"video0": {"codec": "h265", "size": "2560x1920"}})
    commands = {
        "codec": "cli -g .video0.codec",
        "size": "cli -g .video0.size",
        "usb": "cli -g .usbcam.enabled",
        "two": "cli -g .a.b; cli -g .c.d",
        "release": "cat /etc/os-release",
    }
    answers = {"codec": (1, ""), "size": (0, "1280x720"), "usb": (1, ""), "two": (1, ""), "release": (1, "")}
    out = mc.fill(answers, commands, session)
    assert out["codec"] == (0, "h265") and out["size"] == (0, "1280x720"), "the file's value wins"
    assert out["usb"] == (1, "") and out["two"] == (1, "") and out["release"] == (1, "")
    assert session.ran == [mc.COMMAND]
    assert mc.fill({"size": (0, "1280x720")}, {"size": "cli -g .video0.size"}, Session()) == {"size": (0, "1280x720")}


def test_kept_a_while_per_session_and_asked_again_when_fresh_is_needed():
    session = Session({"video0": {"size": "a"}})
    now = [100.0]
    assert mc.effective(session, clock=lambda: now[0]) == {"video0": {"size": "a"}}
    session.config = {"video0": {"size": "b"}}
    assert mc.effective(session, clock=lambda: now[0])["video0"]["size"] == "a"
    assert mc.effective(session, max_age=0, clock=lambda: now[0])["video0"]["size"] == "b"
    now[0] += mc.MAX_AGE_S + 1
    session.config = {"video0": {"size": "c"}}
    assert mc.effective(session, clock=lambda: now[0])["video0"]["size"] == "c"
    assert mc.effective(Session(code=1)) == {}


def test_set_command_never_takes_a_shell_word():
    assert "'http://127.0.0.1/api/v1/set?video0.size=1280x720'" in mc.set_command(".video0.size", "1280x720")
    for key, value in ((".video0.size", "1;reboot"), (".video0", "1"), (".a.b c", "1"), (".a.b", "$(x)")):
        with pytest.raises(ValueError):
            mc.set_command(key, value)
