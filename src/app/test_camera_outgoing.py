"""Where Uhiles sends its video (Waybeam's outgoing.server) and the camera forgetting it at power-off."""

import shutil
import subprocess
from pathlib import Path

import pytest

import camera_outgoing as co
import camera_temp
import flight_alerts

JSON_CLI = """
import json, sys
args = sys.argv[1:]
path = args[args.index("-i") + 1]
data = json.load(open(path))
if args[0] == "-g":
    node = data
    for part in args[1].strip(".").split("."):
        node = node[part]
    print(json.dumps(node))
else:
    try:
        value = json.loads(args[2])
    except ValueError:
        value = args[2]
    *head, last = args[1].strip(".").split(".")
    node = data
    for part in head:
        node = node[part]
    node[last] = value
    json.dump(data, open(path, "w"))
"""


# Waybeam's /api/v1/set as the camera's wget meets it: applies the keys, saves the whole config to the file (like the
# real one), answers {"ok":true,...}; STATE: «up» answers, «starting N» refuses (its API not up yet) until the N-th
# call, «stopped» never answers (and pidof finds no Waybeam). A key outside Waybeam's live «outgoing» group answers reinit_pending, as the real one does.
WGET = """
import json, sys, urllib.parse
config, state, calls = sys.argv[1], sys.argv[2], sys.argv[3]
url = sys.argv[-1]
if url == "http://127.0.0.1/request/idr":  # a full frame asked: noted, never counted as an API call
    open(config + ".idr", "a").write("idr ")
    print('{"ok":true}')
    sys.exit(0)
n = int(open(calls).read() or 0) + 1 if __import__("os").path.exists(calls) else 1
open(calls, "w").write(str(n))
mode = open(state).read().split()
if mode[0] == "stopped" or (mode[0] == "starting" and n < int(mode[1])):
    sys.exit(4)
path, _, query = url.partition("?")
assert path == "http://127.0.0.1/api/v1/set", path
data = json.load(open(config))
restart = False
for key, value in urllib.parse.parse_qsl(query):
    section, name = key.split(".", 1)
    data.setdefault(section, {})[name] = {"true": True, "false": False}.get(value, value)
    restart = restart or not key.startswith("outgoing.")
json.dump(data, open(config, "w"))
print(json.dumps({"ok": True, "data": {"reinit_pending": True} if restart else {"applied": []}}, separators=(",", ":")))
"""


@pytest.fixture
def camera(tmp_path):
    """A shell with Waybeam's file, its API (wget), pidof and an S95waybeam that only counts what it was asked."""
    import json
    import os
    import sys

    config = tmp_path / "waybeam.json"
    config.write_text(
        json.dumps(
            {"outgoing": {"enabled": False, "server": ""}, "video0": {"bitrate": 4096, "resilience": "uhyliant"}}
        )
    )
    bin_dir, init = tmp_path / "bin", tmp_path / "init.d"
    bin_dir.mkdir()
    init.mkdir()
    py = Path(sys.executable).as_posix()
    state, calls, restarts = tmp_path / "state", tmp_path / "calls", tmp_path / "restarts"
    state.write_text("up")
    (tmp_path / "json_cli.py").write_text(JSON_CLI)
    (tmp_path / "wget.py").write_text(WGET)
    files = {
        bin_dir / "json_cli": f'#!/bin/sh\nexec "{py}" "{(tmp_path / "json_cli.py").as_posix()}" "$@"\n',
        bin_dir / "wget": f'#!/bin/sh\nexec "{py}" "{(tmp_path / "wget.py").as_posix()}" "{config.as_posix()}"'
        f' "{state.as_posix()}" "{calls.as_posix()}" "$@"\n',
        bin_dir / "pidof": f'#!/bin/sh\ngrep -qv stopped "{state.as_posix()}"\n',
        bin_dir / "sleep": "#!/bin/sh\ntrue\n",
        init / "S95waybeam": f'#!/bin/sh\necho "$1" >> "{restarts.as_posix()}"\n',
    }
    for f, text in files.items():
        f.write_text(text)
        f.chmod(0o755)

    def sh(command, check=True):
        command = command.replace(co.OWN_CONFIG, config.as_posix()).replace("/etc/init.d/", init.as_posix() + "/")
        env = {"PATH": bin_dir.as_posix() + ":" + os.environ.get("PATH", "")}
        done = subprocess.run(["sh", "-c", command], capture_output=True, text=True, env=env)
        if check and done.returncode:
            raise subprocess.CalledProcessError(done.returncode, command, done.stdout, done.stderr)
        return done.stdout if check else done.returncode

    sh.config, sh.state, sh.calls = config, state, calls
    sh.restarts = lambda: restarts.read_text().split() if restarts.exists() else []
    sh.data = lambda: json.loads(config.read_text())
    idr = Path(config.as_posix() + ".idr")
    sh.idr = lambda: len(idr.read_text().split()) if idr.exists() else 0
    return sh


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_our_firmware_gets_the_address_live_and_keeps_it_in_waybeam_json(camera):
    """Uhiles: Waybeam's outgoing.server, set through its live API (saved to the file by Waybeam); never a restart."""
    import json

    assert co.parse(camera(co.READ_COMMAND)) == {"servers": [], "target": ""}, "forgotten at power-on: no destination"
    camera(co.set_command("udp://10.0.0.9:5601"))
    data = camera.data()
    assert data["outgoing"] == {"enabled": True, "server": "udp://10.0.0.9:5601"} and data["video0"]["bitrate"] == 4096
    assert camera.restarts() == [], "never a Waybeam restart: it wedged the MI pipeline (2026-12-09, watchdog resets)"
    assert co.parse(camera(co.READ_COMMAND)) == {"servers": ["udp://10.0.0.9:5601"], "target": "udp://10.0.0.9:5601"}
    camera(co.set_command("udp://[2001:db8::7]:5600"))
    assert camera.data()["outgoing"]["server"] == "udp://[2001:db8::7]:5600", "IPv6 arrives whole (percent-encoded)"
    data = camera.data()
    data["outgoing"]["enabled"] = False
    camera.config.write_text(json.dumps(data))
    assert co.parse(camera(co.READ_COMMAND))["target"] == "", "switched off = sends nowhere"
    camera.config.unlink()
    assert camera(co.READ_COMMAND) == "", "not Uhiles: nothing read"
    assert camera(co.set_command("udp://10.0.0.9:5601"), check=False) != 0
    assert camera.restarts() == []


@pytest.mark.skipif(not Path("/proc/uptime").exists(), reason="needs Linux")
def test_the_video_of_another_stations_flight_is_never_moved(camera, tmp_path, monkeypatch):
    """Owner 2026-12-31. On two PCs a station that had just restarted took the picture of the one that flew."""
    note = tmp_path / "uhagent.armed"
    monkeypatch.setattr(co, "PILOT_NOTE", note.as_posix())
    me, other = "aaaa000011112222", "bbbb000011112222"
    up = int(float(Path("/proc/uptime").read_text().split()[0]))
    camera(co.set_command("udp://10.0.0.1:5600", me))
    for pilot, at, code in (
        (other, up, co.FOREIGN_CODE),
        (me, up, 0),
        ("", up, 0),  # that station is gone
        (other, up - 60, 0),  # the agent that wrote it is gone
    ):
        note.write_text(f"armed=0\nat={at}\nfly=1\npilot={pilot}\n")
        before = camera.data()["outgoing"]["server"]
        assert camera(co.set_command("udp://10.0.0.9:5601", me), check=False) == code, (pilot, at)
        after = camera.data()["outgoing"]["server"]
        assert after == (before if code else "udp://10.0.0.9:5601")
        camera(co.set_command("udp://10.0.0.1:5600"))
    note.write_text(f"armed=0\nat={up}\nfly=1\n")
    assert (
        camera(co.set_command("udp://10.0.0.9:5601", me), check=False) == 0
    ), "an agent before 2.1.54 has no such line"


def test_a_push_refused_for_another_station_is_no_fault():
    import camera_setup

    class Shell:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def run(self, command):
            return (co.FOREIGN_CODE if "uh_p=" in command else 0), ""

    out = camera_setup.configure_push("10.0.0.2", "10.0.0.9", 5600, [("root", "x")], lambda *_a: Shell(), me="ab12")
    assert out["state"] == "foreign" and "інша станція" in out["message"]


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_waybeam_still_starting_is_waited_for_and_never_restarted(camera):
    camera.state.write_text("starting 3")  # its API answers from the third try
    assert camera(co.set_command("udp://10.0.0.9:5601"), check=False) == 0
    assert camera.data()["outgoing"]["server"] == "udp://10.0.0.9:5601"
    assert camera.restarts() == []


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_waybeam_that_does_not_answer_fails_without_a_restart(camera):
    camera.state.write_text("starting 99")
    assert camera(co.set_command("udp://10.0.0.9:5601"), check=False) == 4
    assert int(camera.calls.read_text()) == co.API_TRIES, "a few tries, then the station tries again later"
    camera.state.write_text("stopped 99")
    camera.calls.unlink()
    assert camera(co.set_command("udp://10.0.0.9:5601"), check=False) == 3, "Waybeam not running: nothing started"
    assert int(camera.calls.read_text()) == 1
    assert camera.data()["outgoing"] == {"enabled": False, "server": ""}
    assert camera.restarts() == []


def test_the_write_is_live_only():
    """Only Waybeam's live «outgoing» keys, through its API; no init script, no json_cli write, no other key (any key
    outside the live groups — video0.size, resilience, audio — makes Waybeam respawn itself)."""
    import urllib.parse

    command = co.set_command("udp://10.0.0.9:5601")
    assert "restart" not in command and "init.d" not in command and "json_cli -s" not in command
    query = command.split(co.API + "?", 1)[1].split("'", 1)[0]
    assert dict(urllib.parse.parse_qsl(query)) == {"outgoing.server": "udp://10.0.0.9:5601", "outgoing.enabled": "true"}


def test_only_a_plain_udp_target_reaches_the_shell():
    for bad in ("udp://x:5600'; reboot; '", "rtmp://a/b", "udp://x", ""):
        with pytest.raises(ValueError):
            co.set_command(bad)


def test_every_kind_of_entry_is_read():
    text = (
        "outgoing:\n  servers:\n    - url: udp://1.1.1.1:5600\n      enabled: false\n"
        "    - rtmps://dc4-1.rtmp.t.me/s/key\n    - udp://2.2.2.2:5600  # the station\n"
    )
    assert co.parse(text) == {
        "servers": ["udp://1.1.1.1:5600", "rtmps://dc4-1.rtmp.t.me/s/key", "udp://2.2.2.2:5600"],
        "target": "udp://2.2.2.2:5600",
    }


def test_overheat_is_amber_from_80_and_red_from_90():
    # Owner, 2026-12-06.
    assert (camera_temp.WARM_C, camera_temp.HOT_C) == (80, 90)
    assert len(camera_temp.COMMAND) <= 127, "fits the agent's temp_cmd"

    def level(temp):
        alerts = flight_alerts._station_alerts({"cameraTempC": temp})
        return alerts[0]["level"] if alerts else ""

    assert level(79) == "" and level(80) == "warning" and level(89.9) == "warning" and level(90) == "critical"


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_the_new_destination_gets_a_full_frame_at_once(camera):
    """Owner's drone 2026-12-10 (power cycle in flight): the stream reached the station mid-way and Uhiles sends a full
    frame only when asked; the ask waited for an agent not up yet (picture 9 s after the camera answered). The write
    asks Waybeam for one in the same login, only once the address was taken."""
    camera(co.set_command("udp://10.0.0.9:5601"))
    assert camera.idr() == 1
    camera.state.write_text("stopped")
    assert camera(co.set_command("udp://10.0.0.9:5602"), check=False) == 3
    assert camera.idr() == 1, "not taken: no full frame asked"
