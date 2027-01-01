"""One rule for the camera's sensor on every path (third review of PR 1088): the running driver is the proof, U-Boot's
setting may be left from another sensor."""

from __future__ import annotations

import pytest

import camera_flash as cf
import camera_inspect
import camera_reflash
import nor_layout as nl
import route_discovery
import test_camera_flash as tcf
from camera_onboarding import camera_onboarding

SETTING = {"ours": "imx335_mipi", "foreign": "IMX415_mipi", "empty": ""}
DRIVERS = {"ours": ["imx335"], "foreign": ["imx415"], "none": [], "several": ["imx415", "imx335"]}
# What the running camera shows together → the sensor the station works with ("" = not known).
TABLE = {
    ("ours", "ours"): "imx335",
    ("ours", "foreign"): "imx415",
    ("ours", "none"): "imx335",
    ("ours", "several"): "imx335",
    ("foreign", "ours"): "imx335",
    ("foreign", "foreign"): "imx415",
    ("foreign", "none"): "imx415",
    ("foreign", "several"): "imx415",
    ("empty", "ours"): "imx335",
    ("empty", "foreign"): "imx415",
    ("empty", "none"): "",
    ("empty", "several"): "imx335",
}


def answer(setting, drivers):
    return "".join([f"env {SETTING[setting]}\n", *(f"driver {name}\n" for name in DRIVERS[drivers])])


@pytest.mark.parametrize("setting, drivers", TABLE)
def test_a_running_camera_is_judged_the_same_by_every_path(setting, drivers):
    sensor, said = TABLE[setting, drivers], answer(setting, drivers)
    # «Прошити цією станцією» and «Оновити» over the network
    assert camera_reflash.other_sensor(said) == ("imx415" if sensor == "imx415" else "")
    # the search, then «may it be added?»
    found = route_discovery.parse_ours(
        f"BUILD_OPTION=uhyliant\nUHYLIANT_VERSION=2.1.53\n#uh-split#\nid {'a' * 32}\n#uh-split#\nssc30kq\n\n{said}"
    )
    assert found["soc"] == "ssc30kq" and found["sensor"] == sensor
    identity = {"verified": True, "platform": found["soc"], "sensor": found["sensor"], "firmware": "Uhiles 2.1.53"}
    asked = camera_onboarding({"identity": identity})
    assert asked["stageable"] == (sensor == "imx335")
    assert ("IMX415" in asked["reason"].upper()) == (sensor == "imx415")

    # the facts read at preparation
    class Session:
        def run(self, command):
            return 0, said if command == camera_inspect.READ_ONLY_COMMANDS["sensor"] else ""

    assert camera_inspect.read_facts(Session())["sensor"] == sensor


def test_a_camera_that_does_not_name_its_chip_keeps_its_sensor_in_its_place():
    found = route_discovery.parse_ours(
        f"BUILD_OPTION=uhyliant\nUHYLIANT_VERSION=2.1.53\n#uh-split#\nid {'a' * 32}\n#uh-split#\n\n\nenv imx335\n"
    )
    assert (found["soc"], found["sensor"]) == ("", "imx335")


@pytest.mark.parametrize("name, ready", [("imx335", True), ("IMX335_mipi", True), ("imx415_mipi", False)])
def test_the_search_and_the_flashing_know_the_same_names(name, ready):
    identity = {"verified": True, "platform": "ssc30kq", "sensor": name, "firmware": "v1"}
    assert camera_onboarding({"identity": identity})["stageable"] == ready
    import camera_presets

    preset = {"platform": "ssc30kq", "sensor": "imx335"}
    assert camera_presets.compatible(preset, identity) == ready


def clip_wizard(tmp_path, sensor):
    chip = bytearray(tcf.factory_chip(8 * nl.MIB))
    env = {**tcf.ENV, **({"sensor": sensor} if sensor else {})}
    chip[nl.ENV_ADDR : nl.ENV_ADDR + nl.ENV_SIZE] = nl.build_env(env)
    fake = tcf.FakeCh341a(bytes(chip), jedec=0xC84017)
    wiz = cf.CameraFlash(
        tcf.Acq(tmp_path),
        tmp_path / "backups",
        ssh_key=tcf.Key(),
        run_async=False,
        spi_open=lambda: tcf.ch341a.Ch341aSpi(fake),
        ports=lambda: [],
    )
    wiz.begin("clip")
    wiz.next()
    wiz.confirmVoltage(True)
    for _ in range(4):
        wiz.next()
    return wiz, fake, bytes(chip)


@pytest.mark.parametrize("setting", SETTING)
def test_the_programmer_reads_and_restores_whatever_the_setting_says_and_asks_before_ours(tmp_path, setting):
    """The chip of a camera that is off: only the setting can be read, and it may be old."""
    wiz, fake, chip = clip_wizard(tmp_path, SETTING[setting])
    assert wiz.steps[wiz.step]["key"] == "flash" and wiz.backupPath, wiz.message
    wiz.next()
    if setting == "foreign":
        assert wiz.sensorAsked and not wiz.messageOk and "IMX415" in wiz.message and "нічого не записано" in wiz.message
        assert bytes(fake.mem) == chip, "nothing written before the person's word"
        wiz.back()
        wiz.next()  # the copy again
        assert not wiz.sensorAsked
        wiz.next()
        assert wiz.sensorAsked and bytes(fake.mem) == chip, "gone back: asked again"
        wiz.flashAnyway()
    assert not wiz.sensorAsked and wiz.steps[wiz.step]["key"] == "done", wiz.message
    assert bytes(fake.mem) != chip
    assert nl.env_in(bytes(fake.mem))["sensor"] == "imx335", "Uhiles starts the driver this setting names"


@pytest.mark.parametrize("setting", ["IMX307", "imx335_mipi", "auto", ""])
def test_the_console_writes_the_sensor_uhiles_starts(tmp_path, monkeypatch, setting):
    import firewall_rule
    import tftp_server

    class Server:
        def __init__(self, *a, **k):
            pass

        def start(self):
            return self

        def stop(self):
            pass

    monkeypatch.setattr(firewall_rule, "ensure_tftp_allowed", lambda: "ok")
    monkeypatch.setattr(tftp_server, "TftpServer", Server)
    monkeypatch.setattr(nl, "install_commands", lambda *a: [])
    env = {**tcf.ENV, "sensor": setting}
    session = tcf.ConsoleSession(b"", env)
    wiz = tcf.console_wizard(tmp_path, session)
    wiz._env, wiz._backup_path, wiz._net, wiz._port = env, "x", ("192.168.1.10", "192.168.1.11"), tcf.Port()
    wiz._sensor_yes = True
    wiz._uart_flash()
    assert session.saved["sensor"] == "imx335" and "printenv sensor" in session.ran, "written and read back"


def test_a_double_click_does_not_confirm_the_warning(tmp_path):
    """Fourth review, N2: the second click of «Прошити» came after the warning and was taken for the person's word."""
    wiz, fake, chip = clip_wizard(tmp_path, "imx415")
    now = [100.0]
    wiz._clock = lambda: now[0]
    wiz.flashAnyway()
    assert not wiz.sensorAsked and bytes(fake.mem) == chip, "nothing was asked yet"
    ran = []
    run, wiz._run = wiz._run, lambda key, action: ran.append(key) or run(key, action)
    wiz.next()
    now[0] += 0.4
    wiz.next()
    assert wiz.sensorAsked and ran == ["flash"] and bytes(fake.mem) == chip
    now[0] += 5
    wiz.next()
    assert wiz.sensorAsked and bytes(fake.mem) == chip, "the usual button asks again, however late"
    wiz.flashAnyway()
    assert wiz.steps[wiz.step]["key"] == "done" and bytes(fake.mem) != chip


@pytest.mark.parametrize("setting, asks", [("", True), ("auto", True), ("imx335", False), ("imx415", False)])
def test_a_chip_that_names_no_sensor_sends_the_person_to_look_at_the_board(tmp_path, setting, asks):
    """Fifth review: nothing names the sensor, so the step says for which one the firmware is. No button more."""
    wiz, fake, _ = clip_wizard(tmp_path, setting)
    body = wiz.steps[wiz.step]["body"]
    assert wiz.steps[wiz.step]["key"] == "flash" and ("IMX335" in body and "на платі" in body) == asks
    wiz.back()
    wiz._forget_chip()
    assert not any("IMX335" in s["body"] for s in wiz.steps), "another chip: not known yet"


def test_several_drivers_and_a_third_name_say_what_was_found():
    said = "env imx307\ndriver imx415\ndriver imx335\n"
    assert camera_reflash.other_sensor(said) == "imx415", "a driver that is there, not the setting's word"
    import camera_sensor

    found = camera_sensor.found(said)
    assert all(name in found for name in ("IMX307", "IMX415", "IMX335")) and "налаштуванн" in found
    assert camera_sensor.found("env imx307\ndriver imx307\n") == "IMX307"
    assert camera_sensor.found("env \ndriver imx415\n") == "IMX415"


def test_a_camera_named_imx307_when_added_is_sent_to_the_adapter():
    identity = {"verified": True, "platform": "ssc30kq", "sensor": "imx307", "firmware": "v1"}
    reason = camera_onboarding({"identity": identity})["reason"]
    assert "imx307" in reason and "справді IMX335" in reason and "через адаптер або програматор" in reason
    other = camera_onboarding({"identity": {**identity, "platform": "gk7205v300"}})["reason"]
    assert "адаптер" not in other, "another chip: no way helps"


def test_the_cameras_own_copy_goes_back_with_any_sensor_in_it(tmp_path):
    wiz, fake, chip = clip_wizard(tmp_path, "imx415")
    wiz.next()
    assert wiz.sensorAsked
    copy = tcf.cf.flash_copies.SavedCopy(tmp_path / "own.bin", "own")
    copy.path.write_bytes(chip)
    wiz._copies = [copy]
    fake.mem[0x60000] ^= 0xFF
    wiz._now = bytes(fake.mem)
    wiz.restoreCopy(0)
    assert wiz.restored and not wiz.sensorAsked and bytes(fake.mem) == chip, wiz.message


@pytest.mark.parametrize("setting", SETTING)
def test_the_console_goes_on_with_any_setting_and_asks_before_writing(tmp_path, monkeypatch, setting):
    cam = tcf.FakeUboot(env={**tcf.ENV, "soc": "ssc30kq", "sensor": SETTING[setting]})
    ports = [{"name": "COM7", "label": "USB-SERIAL CH340 (COM7)"}]
    wiz = cf.CameraFlash(
        tcf.Acq(tmp_path),
        tmp_path / "b",
        ssh_key=tcf.Key(),
        run_async=False,
        serial_open=lambda name: cam,
        ports=lambda: ports,
    )
    wiz.open()
    wiz.begin("uart")
    wiz.next()
    wiz.refresh()
    wiz.next()
    wiz.next()
    assert wiz.steps[wiz.step]["key"] == "network", wiz.message
    body = next(s["body"] for s in wiz.steps if s["key"] == "flash")
    assert ("IMX335" in body and "на платі" in body) == (setting == "empty")
    wiz._step, wiz._backup_path = [s["key"] for s in wiz.steps].index("flash"), "copy.bin"
    went_on = []
    monkeypatch.setattr(
        wiz, "_licence_ok", lambda env: went_on.append(1) or (_ for _ in ()).throw(nl.FlashError("далі"))
    )
    wiz.next()
    if setting == "foreign":
        assert wiz.sensorAsked and "IMX415" in wiz.message and not went_on
        wiz.flashAnyway()
    assert went_on and not wiz.sensorAsked and wiz.message == "далі"
    wiz.next()
    assert len(went_on) == 2, "confirmed once for this camera"
    wiz.close()
