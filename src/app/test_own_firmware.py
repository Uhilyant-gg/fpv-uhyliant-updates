from __future__ import annotations

import pytest

import own_firmware
import station_ssh_key


class Vault:
    available = True

    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = bytes(value)


def test_choice_defaults_to_official_and_is_remembered(tmp_path):
    path = tmp_path / "firmware-choice.json"
    choice = own_firmware.FirmwareChoice(path)
    assert choice.choice == "official" and choice.label == "Офіційна OpenIPC"
    assert choice.setChoice("uhyliant") and own_firmware.FirmwareChoice(path).choice == "uhyliant"
    assert not choice.setChoice("divinus") and choice.choice == "uhyliant"
    path.write_text("{broken", encoding="utf-8")
    assert own_firmware.FirmwareChoice(path).choice == "official"


def test_ours_is_installed_only_when_chosen_and_pinned(tmp_path, monkeypatch):
    choice = own_firmware.FirmwareChoice(tmp_path / "c.json")
    choice.setChoice("uhyliant")
    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {})
    assert not choice.installs_ours("ssc30kq")
    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"variant": "uhyliant"}})
    assert choice.installs_ours("SSC30KQ") and not choice.installs_ours("ssc338q")
    choice.setChoice("official")
    assert not choice.installs_ours("ssc30kq")


def test_is_ours_reads_the_release_mark():
    assert own_firmware.is_ours({"BUILD_OPTION": "uhyliant", "UHYLIANT_VERSION": "0.1.0-abc"})
    assert not own_firmware.is_ours({"BUILD_OPTION": "uhyliant"})
    assert not own_firmware.is_ours({"BUILD_OPTION": "lite", "UHYLIANT_VERSION": "x"})


def test_env_command_carries_the_station_key_and_id_and_checks_them():
    line = station_ssh_key.StationSshKey(Vault()).public_line()
    command = own_firmware.env_command([line], "cam-01")
    assert command.startswith(f"fw_setenv uh_keys '{line}' && fw_setenv uh_id 'cam-01'")
    assert command.endswith(f"[ \"$(fw_printenv -n uh_keys)\" = '{line}' ]")
    for bad_id in ("", "a b", "x';reboot;'", "a" * 65):
        with pytest.raises(ValueError):
            own_firmware.env_command([line], bad_id)
    with pytest.raises(ValueError):
        own_firmware.env_command(["ssh-ed25519 AAAA'; reboot"], "cam-01")


def test_release_ok_takes_only_the_pinned_version_of_ours(monkeypatch):
    ours = 'OPENIPC_VERSION=2.6.12.06\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION=0.1.0-8a30714\n'
    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {})
    assert not own_firmware.firmware_pin.release_ok(ours)
    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-8a30714"}})
    assert own_firmware.firmware_pin.release_ok(ours)
    assert not own_firmware.firmware_pin.release_ok(ours.replace("8a30714", "1234567"))
    assert own_firmware.firmware_pin.release_ok('OPENIPC_VERSION="2.6.12.05-lite"\n')  # the official pin still is


def test_reflash_with_ours_writes_the_station_key_and_id_before_the_flash(tmp_path, monkeypatch):
    import test_flash_mark as tfm
    from camera_reflash import CameraReflash

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    choice = own_firmware.FirmwareChoice(tmp_path / "choice.json")
    choice.setChoice("uhyliant")
    key = station_ssh_key.StationSshKey(Vault())
    fetched = []

    class Acquisition(tfm.Acquisition):
        def fetch_own(self, platform):
            fetched.append(platform)
            return str(self.path)

        def fetch_package(self, platform, sensor):
            raise AssertionError("the official firmware must not be fetched")

    camera = tfm.Camera()
    devices = tfm.Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    logins = []

    def shell(host, user, password):
        logins.append(password)
        return camera.shell(host, user, password)

    reflash = CameraReflash(
        devices,
        tfm.Passwords(),
        shell,
        Acquisition(tfm.package(tmp_path)),
        tfm.registry(tmp_path),
        firmware_choice=choice,
        ssh_key=key,
        run_async=False,
        sleep=lambda s: None,
    )
    reflash.start("c1")
    assert fetched == ["ssc30kq"] and reflash.stateFor("c1")["state"] == "done"
    env = next(c for c in camera.ran if c.startswith("fw_setenv uh_keys"))
    assert key.public_line() in env and "uh_id 'c1'" in env
    upgrade = next(i for i, c in enumerate(camera.ran) if "sysupgrade" in c)
    assert camera.ran.index(env) < upgrade, "the key is in U-Boot before the flash"


def test_reflash_with_ours_stops_without_a_station_key(tmp_path, monkeypatch):
    import test_flash_mark as tfm
    from camera_reflash import CameraReflash

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    choice = own_firmware.FirmwareChoice(tmp_path / "choice.json")
    choice.setChoice("uhyliant")

    class Off:
        available = False

    camera = tfm.Camera()
    devices = tfm.Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    reflash = CameraReflash(
        devices,
        tfm.Passwords(),
        camera.shell,
        tfm.Acquisition(tfm.package(tmp_path)),
        tfm.registry(tmp_path),
        firmware_choice=choice,
        ssh_key=station_ssh_key.StationSshKey(Off()),
        run_async=False,
    )
    reflash.start("c1")
    assert reflash.stateFor("c1")["state"] == "failed" and "ключа" in reflash.stateFor("c1")["text"]
    assert not any("sysupgrade" in c for c in camera.ran)


OURS_RELEASE = "OPENIPC_VERSION=2.6.12.06\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION=0.1.0-x\n"


def test_a_camera_with_ours_is_marked_and_checked_but_nothing_is_installed(tmp_path, monkeypatch):
    import test_flash_mark as tfm

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    binary = tmp_path / "uhagent-armv7"
    binary.write_bytes(b"\x7fELF uhagent")
    marks = tfm.registry(tmp_path)
    marks.add_pending("c1", [tfm.MAC], "network")
    camera = tfm.Camera(release=OURS_RELEASE)  # wiped by our flash
    prep, devices, passwords = tfm.prepare(binary, camera, marks)
    prep.check()
    prepared = devices.prepared["c1"]
    assert prepared["ours"] and prepared["password"] == "key" and prepared["flash"]["trust"] == "own"
    assert prepared["video"] and prepared["agent"] and prepared["guard"] and prepared["zerotier"] == "none"
    assert passwords.calls == [], "no password is set on our firmware"
    assert not tfm.installed(camera) and own_firmware_check_ran(camera)


def own_firmware_check_ran(camera):
    import camera_prepare

    return camera_prepare.OURS_CHECK in camera.ran and "pidof waybeam >/dev/null" in camera.ran


def test_a_camera_with_another_build_of_ours_needs_a_flash(tmp_path, monkeypatch):
    import test_flash_mark as tfm

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.2.0-y"}})
    binary = tmp_path / "uhagent-armv7"
    binary.write_bytes(b"\x7fELF uhagent")
    marks = tfm.registry(tmp_path)
    camera = tfm.Camera(mark=marks.make([tfm.MAC]), camera_id="c1", release=OURS_RELEASE)
    prep, devices, _ = tfm.prepare(binary, camera, marks)
    prep.check()
    assert devices.prepared == {} and prep.flashFor("c1")["way"] == "network"
