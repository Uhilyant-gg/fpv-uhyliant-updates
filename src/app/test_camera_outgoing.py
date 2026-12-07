"""«Адреса станції» in majestic's outgoing.servers (2026-08+) and the camera forgetting it at power-off."""

import shutil
import subprocess
from pathlib import Path

import pytest

import camera_outgoing as co
import camera_temp
import flight_alerts

OLD = "system:\n  webAdmin: enabled\noutgoing:\n  enabled: true\n  server: udp://1.2.3.4:5600\n# note\nvideo0:\n  codec: h265\n"


@pytest.mark.skipif(shutil.which("sh") is None or shutil.which("awk") is None, reason="needs sh and awk")
def test_the_station_owns_the_outgoing_section(tmp_path):
    config = tmp_path / "majestic.yaml"
    config.write_text(OLD, newline="\n")

    def sh(command):
        command = command.replace(co.CONFIG, config.as_posix())
        return subprocess.run(["sh", "-c", command], capture_output=True, text=True, check=True).stdout

    assert co.parse(sh(co.READ_COMMAND))["target"] == "", "the old single «server» is not a destination any more"
    sh(co.set_command("udp://192.168.1.5:5600"))
    sh(co.set_command("udp://10.0.0.9:5601"))
    text = config.read_text()
    assert text.count("outgoing:") == 1 and "server: udp://1.2.3.4" not in text
    assert "video0:\n  codec: h265" in text and "system:\n  webAdmin: enabled" in text, "the rest is kept"
    assert co.parse(sh(co.READ_COMMAND)) == {"servers": ["udp://10.0.0.9:5601"], "target": "udp://10.0.0.9:5601"}
    sh(co.CLEAR_COMMAND)
    assert "outgoing" not in config.read_text() and co.parse(sh(co.READ_COMMAND))["servers"] == []
    sh(co.CLEAR_COMMAND)  # nothing to forget: nothing changes
    assert "video0:" in config.read_text()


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


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_our_firmware_keeps_the_address_in_waybeam_json(tmp_path):
    """Our image: Waybeam's outgoing.server (its S01uhforget empties it at power-on); the same commands as majestic."""
    import json
    import sys

    config = tmp_path / "waybeam.json"
    config.write_text(
        json.dumps(
            {
                "outgoing": {"enabled": False, "server": ""},
                "video0": {"bitrate": 4096, "resilience": "off", "qpDelta": -12},
            }
        )
    )
    bin_dir, init = tmp_path / "bin", tmp_path / "init.d"
    bin_dir.mkdir()
    init.mkdir()
    (tmp_path / "json_cli.py").write_text(JSON_CLI)
    cli = bin_dir / "json_cli"
    cli.write_text(
        f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "{(tmp_path / "json_cli.py").as_posix()}" "$@"\n'
    )
    restarts = tmp_path / "restarts"
    script = init / "S95waybeam"
    script.write_text(f'#!/bin/sh\necho "$1" >> "{restarts.as_posix()}"\n')
    for f in (cli, script):
        f.chmod(0o755)

    def sh(command):
        command = command.replace(co.OWN_CONFIG, config.as_posix()).replace("/etc/init.d/", init.as_posix() + "/")
        env = {"PATH": bin_dir.as_posix() + ":" + __import__("os").environ.get("PATH", "")}
        return subprocess.run(["sh", "-c", command], capture_output=True, text=True, check=True, env=env).stdout

    assert co.parse(sh(co.READ_COMMAND)) == {"servers": [], "target": ""}, "forgotten at power-on: no destination"
    sh(co.set_command("udp://10.0.0.9:5601"))
    data = json.loads(config.read_text())
    assert data["outgoing"] == {"enabled": True, "server": "udp://10.0.0.9:5601"} and data["video0"]["bitrate"] == 4096
    assert data["video0"]["resilience"] == "uhyliant", "intra refresh: no periodic full frames (owner, 2026-12-07)"
    assert data["video0"]["qpDelta"] == 0, "a full frame asked for is as sharp as the others"
    assert restarts.read_text().split() == ["restart"], "Waybeam restarts to take it"
    assert co.parse(sh(co.READ_COMMAND)) == {"servers": ["udp://10.0.0.9:5601"], "target": "udp://10.0.0.9:5601"}
    data["outgoing"]["enabled"] = False
    config.write_text(json.dumps(data))
    assert co.parse(sh(co.READ_COMMAND))["target"] == "", "switched off = sends nowhere"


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
