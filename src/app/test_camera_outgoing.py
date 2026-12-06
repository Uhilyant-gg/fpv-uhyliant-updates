"""«Адреса станції» in majestic's outgoing.servers (2026-08+) and the camera forgetting it at power-off."""

import shutil
import subprocess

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
