from __future__ import annotations

from pathlib import Path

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


def test_only_uhiles_is_left():
    assert own_firmware.OURS == "uhyliant"
    assert not hasattr(own_firmware, "OFFICIAL") and not hasattr(own_firmware, "CHOICES"), "owner, 2026-12-08"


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
    assert not own_firmware.firmware_pin.release_ok('OPENIPC_VERSION="2.6.12.05-lite"\n')  # only Uhiles (2026-12-08)


def test_reflash_with_ours_writes_the_station_key_and_id_before_the_flash(tmp_path, monkeypatch):
    import test_flash_mark as tfm
    from camera_reflash import CameraReflash

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    key = station_ssh_key.StationSshKey(Vault())
    fetched = []

    class Acquisition(tfm.Acquisition):
        def fetch_own_bytes(self, platform):
            fetched.append(platform)
            return Path(self.path).read_bytes()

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
        ssh_key=key,
        run_async=False,
        sleep=lambda s: None,
    )
    reflash.start("c1", ground=True)
    assert fetched == ["ssc30kq"] and reflash.stateFor("c1")["state"] == "done"
    env = next(c for c in camera.ran if c.startswith("fw_setenv uh_keys"))
    assert key.public_line() in env and "uh_id 'c1'" in env
    upgrade = next(i for i, c in enumerate(camera.ran) if "sysupgrade" in c)
    assert camera.ran.index(env) < upgrade, "the key is in U-Boot before the flash"


def test_an_update_of_ours_to_ours_keeps_the_overlay(tmp_path, monkeypatch):
    """Owner, 2026-12-07: an update never wipes (no -n): the key, the id, the network and WireGuard stay on the camera,
    it comes back by itself; nothing is noted as a pending wiped flash."""
    import test_flash_mark as tfm
    from camera_reflash import UPDATE, UPGRADE, CameraReflash

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.2.1-x"}})
    marks = tfm.registry(tmp_path)

    def flash(release):
        camera = tfm.Camera(mark=marks.make([tfm.MAC]), camera_id="c1", release=release)
        devices = tfm.Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
        reflash = CameraReflash(
            devices,
            tfm.Passwords(),
            camera.shell,
            tfm.Acquisition(tfm.package(tmp_path)),
            marks,
            ssh_key=station_ssh_key.StationSshKey(Vault()),
            run_async=False,
            sleep=lambda s: None,
        )
        reflash._acq.fetch_own_bytes = lambda platform: Path(reflash._acq.path).read_bytes()
        reflash.start("c1", ground=True)
        assert reflash.stateFor("c1")["state"] == "done"
        return camera

    updated = flash(OURS_RELEASE.replace("0.1.0-x", "0.2.0-y"))
    assert any(UPDATE in c for c in updated.ran) and not any(UPGRADE in c for c in updated.ran)
    # Not noted as a wipe; only its token, so a camera back at another address is found (camera_add refind).
    assert not updated.flashing and marks.pending_for("c1", [tfm.MAC]).get("token")
    # From the official firmware it is still a flash from scratch (-n).
    wiped = flash(OFFICIAL_RELEASE)
    assert any(UPGRADE in c for c in wiped.ran) and wiped.flashing


def test_reflash_with_ours_stops_without_a_station_key(tmp_path, monkeypatch):
    import test_flash_mark as tfm
    from camera_reflash import CameraReflash

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})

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
        ssh_key=station_ssh_key.StationSshKey(Off()),
        run_async=False,
    )
    reflash.start("c1", ground=True)
    assert reflash.stateFor("c1")["state"] == "failed" and "ключа" in reflash.stateFor("c1")["text"]
    assert not any("sysupgrade" in c for c in camera.ran)


OFFICIAL_RELEASE = 'OPENIPC_VERSION="2.6.12.05-lite"\nBUILD_OPTION=lite\n'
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
    assert prepared["video"] and prepared["agent"] and prepared["guard"]
    assert passwords.calls == [], "no password is set on our firmware"
    assert own_firmware_check_ran(camera)


def test_our_image_with_the_id_from_its_first_start_is_still_taken_as_wiped(tmp_path, monkeypatch):
    """Our image's S02uhfirstboot writes uh_id (put in U-Boot by this station before its flash) into
    /etc/uhyliant-id: the flashed camera already carries this record's id, and is still marked and prepared."""
    import test_flash_mark as tfm

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    binary = tmp_path / "uhagent-armv7"
    binary.write_bytes(b"\x7fELF uhagent")
    marks = tfm.registry(tmp_path)
    marks.add_pending("c1", [tfm.MAC], "network")
    camera = tfm.Camera(camera_id="c1", release=OURS_RELEASE)
    prep, devices, _ = tfm.prepare(binary, camera, marks)
    prep.check()
    prepared = devices.prepared.get("c1") or {}
    assert prepared.get("ours") and prepared["flash"]["trust"] == "own", prep.states
    # The official firmware with an id already there is not a wiped camera (no mark, no pending match).
    marks2 = tfm.registry(tmp_path / "b")
    marks2.add_pending("c1", [tfm.MAC], "network")
    official = tfm.Camera(camera_id="c1", release=OFFICIAL_RELEASE)
    prep2, devices2, _ = tfm.prepare(binary, official, marks2)
    prep2.check()
    assert devices2.prepared == {}


def own_firmware_check_ran(camera):
    import camera_prepare

    return camera_prepare.OURS_CHECK in camera.ran and camera_prepare.VIDEO_COMMAND in camera.ran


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


class FakeHub:
    """wireguard_hub.WireGuardHub as camera_prepare uses it."""

    def __init__(self, ready=True):
        self._ready = ready
        self.state = "ready" if ready else "absent"
        self.points = ["93.184.216.34:51847", "192.168.1.2:51847"]
        self.hub_key = "A" * 43 + "="
        self.is_settled = True
        self.added = {}

    def ready(self):
        return self._ready

    def settled(self):
        return self.is_settled

    def signature(self):
        return "sig-" + ",".join(self.points)

    def address_of(self, camera_id):
        return "10.47.1.0" if camera_id in self.added else ""

    def camera_config(self, camera_id, key, has=None):
        import wireguard_hub

        self.has = has

        self.added[camera_id] = key
        return wireguard_hub.camera_config("10.47.1.0", self.hub_key, self.points)


def with_uhwg(camera, key="B" * 43 + "="):
    """The camera answers uhwg like our image: its public key, and keeps the config it is given."""
    shell = camera.shell

    def wrapped(host, user, password):
        session = shell(host, user, password)
        run = session.run

        def uhwg_run(command):
            if command == "/usr/bin/uhwg pubkey":
                camera.ran.append(command)
                return 0, key
            if command.startswith("cat /etc/uhyliant/wg.conf"):
                camera.ran.append(command)
                return 0, getattr(camera, "wg_conf", "")
            if command.endswith(("| /usr/bin/uhwg set && /usr/bin/uhwg restart", "| /usr/bin/uhwg set")):
                camera.ran.append(command)
                camera.wg_conf = "\n".join(p.strip("'") for p in command.split(" | ")[0].split()[2:]) + "\n"
                return 0, ""
            return run(command)

        session.run = uhwg_run
        return session

    camera.shell = wrapped
    return camera


def test_our_camera_gets_the_hub_and_is_told_again_when_the_hub_moves(tmp_path, monkeypatch):
    import test_flash_mark as tfm

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    binary = tmp_path / "uhagent-armv7"
    binary.write_bytes(b"\x7fELF uhagent")
    marks = tfm.registry(tmp_path)
    marks.add_pending("c1", [tfm.MAC], "network")
    camera = with_uhwg(tfm.Camera(release=OURS_RELEASE))
    hub = FakeHub()
    prep, devices, _ = tfm.prepare(binary, camera, marks, wireguard=hub)
    prep.check()
    wg = devices.prepared["c1"]["wireguard"]
    assert wg == {"state": "ok", "address": "10.47.1.0", "sig": hub.signature()}
    assert hub.added == {"c1": "B" * 43 + "="}
    assert hub.has == "", "the hub is told which rendezvous id the camera held (none: a new camera)"
    assert "endpoint=93.184.216.34:51847" in camera.wg_conf and "address=10.47.1.0/16" in camera.wg_conf
    # On the home screen; the hub's public address changes: the camera is told again, but the link the video goes
    # over is NOT restarted (uhwg reads its endpoints at every try; owner's drone 2026-12-11: each restart = 5–10 s
    # without video and telemetry).
    item = devices.items[0]
    item["openipcIdentity"] = {"prepared": devices.prepared["c1"]}
    item["onboardingState"] = "ready"
    restarts = sum(c.endswith("uhwg restart") for c in camera.ran)
    assert restarts == 1  # the first config: the link is started
    hub.points = ["198.51.100.9:51847"]
    prep.check()  # the 5-minute look at the camera comes first
    prep.check()
    assert devices.prepared["c1"]["wireguard"]["sig"] == hub.signature()
    assert "endpoint=198.51.100.9:51847" in camera.wg_conf
    assert sum(c.endswith("uhwg restart") for c in camera.ran) == restarts
    assert camera.ran[-1].endswith("| /usr/bin/uhwg set")
    # A new hub key (another hub PC): that one needs the link started again.
    item["openipcIdentity"] = {"prepared": devices.prepared["c1"]}
    hub.hub_key = "C" * 43 + "="
    hub.points = ["198.51.100.10:51847"]
    prep._wg_next.clear()
    prep.check()
    prep.check()
    assert "hub_key=" + hub.hub_key in camera.wg_conf
    assert sum(c.endswith("uhwg restart") for c in camera.ran) == restarts + 1


def test_our_camera_is_not_told_the_hubs_provisional_addresses_at_the_start(tmp_path, monkeypatch):
    """Before the station's first reach check the hub knows only its LAN address: the camera's config (with the public
    one too) is left alone, so the station's start never touches the tunnel the video goes over."""
    import test_flash_mark as tfm

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    binary = tmp_path / "uhagent-armv7"
    binary.write_bytes(b"\x7fELF uhagent")
    marks = tfm.registry(tmp_path)
    marks.add_pending("c1", [tfm.MAC], "network")
    camera = with_uhwg(tfm.Camera(release=OURS_RELEASE))
    hub = FakeHub()
    prep, devices, _ = tfm.prepare(binary, camera, marks, wireguard=hub)
    prep.check()
    item = devices.items[0]
    item["openipcIdentity"] = {"prepared": devices.prepared["c1"]}
    item["onboardingState"] = "ready"
    written = list(camera.ran)
    hub.is_settled = False
    hub.points = ["192.168.1.2:51847"]  # the station started again: only the LAN address so far
    prep._wg_next.clear()
    prep.check()
    prep.check()
    assert [c for c in camera.ran[len(written) :] if "uhwg" in c] == []


def test_our_camera_without_a_hub_is_still_ready(tmp_path, monkeypatch):
    import test_flash_mark as tfm

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    binary = tmp_path / "uhagent-armv7"
    binary.write_bytes(b"\x7fELF uhagent")
    marks = tfm.registry(tmp_path)
    marks.add_pending("c1", [tfm.MAC], "network")
    camera = with_uhwg(tfm.Camera(release=OURS_RELEASE))
    prep, devices, _ = tfm.prepare(binary, camera, marks, wireguard=FakeHub(ready=False))
    prep.check()
    assert devices.prepared["c1"]["wireguard"] == {"state": "no-hub"} and devices.prepared["c1"]["video"]
    assert "/usr/bin/uhwg pubkey" not in camera.ran


def test_release_ok_takes_the_virtual_image_of_ours_only_from_a_virtual_camera():
    virtual = "BUILD_OPTION=uhyliant\nUHYLIANT_VERSION=0.1-virtual\n"
    assert own_firmware.firmware_pin.VIRTUAL_OWN == {"version": "0.1-virtual"}
    assert own_firmware.firmware_pin.release_ok(virtual, virtual=True)
    assert not own_firmware.firmware_pin.release_ok(virtual), "never from a real camera"
    assert not own_firmware.firmware_pin.release_ok(virtual.replace("0.1-virtual", "0.0-other"), virtual=True)


def test_reflash_with_ours_takes_the_virtual_camera_s_image_of_ours(tmp_path, monkeypatch):
    """The virtual camera offers an image of ours too: chosen «Наша», the station sends that one (with the key in
    U-Boot), never our real release or the official one."""
    import test_flash_mark as tfm
    from camera_reflash import CameraReflash

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    key = station_ssh_key.StationSshKey(Vault())
    asked = []
    test = str(tfm.package(tmp_path))

    class Acquisition(tfm.Acquisition):
        def fetch_own_bytes(self, platform):
            raise AssertionError("the virtual camera's own image is used")

        def fetch_package(self, platform, sensor):
            raise AssertionError("the official firmware must not be fetched")

    def test_package(host, ours=False):
        asked.append((host, ours))
        return test

    camera = tfm.Camera()
    devices = tfm.Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    reflash = CameraReflash(
        devices,
        tfm.Passwords(),
        camera.shell,
        Acquisition(tfm.package(tmp_path)),
        tfm.registry(tmp_path),
        test_package=test_package,
        ssh_key=key,
        run_async=False,
        sleep=lambda s: None,
    )
    reflash.start("c1", ground=True)
    assert asked == [("192.168.1.10", True)] and reflash.stateFor("c1")["state"] == "done"
    assert any(c.startswith("fw_setenv uh_keys") for c in camera.ran), "our image still gets the station's key"


def test_a_camera_already_on_the_pinned_image_is_not_flashed_again(tmp_path, monkeypatch):
    """Audit 2.1.37: the same image is never written again (the version is the image); an older Uhiles still updates."""
    import test_flash_mark as tfm
    from camera_reflash import TEXT, CameraReflash

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    marks = tfm.registry(tmp_path)
    camera = tfm.Camera(mark=marks.make([tfm.MAC]), camera_id="c1", release=OURS_RELEASE)
    devices = tfm.Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    reflash = CameraReflash(
        devices,
        tfm.Passwords(),
        camera.shell,
        tfm.Acquisition(tfm.package(tmp_path)),
        marks,
        ssh_key=station_ssh_key.StationSshKey(Vault()),
        run_async=False,
        sleep=lambda s: None,
    )
    reflash.start("c1", ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and state["text"] == TEXT["same"].format(version="0.1.0-x")
    assert not camera.files and not any("sysupgrade" in c or "fw_setenv" in c for c in camera.ran)
    assert not marks.pending_for("c1", [tfm.MAC])


def test_back_to_the_stock_firmware_wipes_uhiles_and_says_the_login(tmp_path, monkeypatch):
    """Owner, 2026-12-21: «Повернути стандартну прошивку» — the official OpenIPC build of the chip, the camera wiped
    (no station key, no id, no flash mark noted), its passwords stay logins only, the licence stays with the camera."""
    import test_flash_mark as tfm
    from camera_reflash import UPGRADE, CameraReflash

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.2.1-x"}})
    marks = tfm.registry(tmp_path)
    camera = tfm.Camera(mark=marks.make([tfm.MAC]), camera_id="c1", release=OURS_RELEASE.replace("0.1.0-x", "0.2.1-x"))
    devices = tfm.Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    fetched, wiped = [], []

    class Passwords(tfm.Passwords):
        def flashed_stock(self, device_id):
            wiped.append(device_id)

    state = {"armed": True, "flying": False}
    reflash = CameraReflash(
        devices,
        Passwords(),
        camera.shell,
        tfm.Acquisition(tfm.package(tmp_path)),
        marks,
        armed=lambda: state["armed"],
        flying=lambda device_id: state["flying"],
        ssh_key=station_ssh_key.StationSshKey(Vault()),
        run_async=False,
        sleep=lambda s: None,
    )
    reflash._acq.fetch_own_bytes = lambda platform: pytest.fail("Uhiles must not be fetched")
    reflash._acq.fetch_stock_bytes = lambda platform: fetched.append(platform) or Path(reflash._acq.path).read_bytes()

    class Cloud:  # camera_release: told only once the stock image is really on the camera
        calls = []

        def stock_written(self, device_id, macs, chip):
            self.calls.append((device_id, list(macs)))
            return "Звільнити її може лише власник."

        def uhiles_written(self, *args):
            pytest.fail("not Uhiles")

    reflash.cloud_release = Cloud()
    reflash.restoreStock("c1")
    assert reflash.stateFor("c1")["text"].startswith("Дрон може бути в польоті") and not camera.ran
    state.update(armed=False, flying=True)
    reflash.restoreStock("c1")
    assert "летять" in reflash.stateFor("c1")["text"] and not camera.ran
    state["flying"] = False
    reflash.restoreStock("c1")
    done = reflash.stateFor("c1")
    assert done["state"] == "done" and done["stock"] and fetched == ["ssc30kq"], done
    assert "root" in done["text"] and "Ліцензія лишається" in done["text"] and "безкоштовно" in done["text"]
    assert any(UPGRADE in c for c in camera.ran), "wiped (-n): Uhiles's keys and settings go"
    assert not any(c.startswith("fw_setenv uh_keys") for c in camera.ran), "no station key for the official firmware"
    assert not marks.pending_for("c1", [tfm.MAC]), "never prepared: it waits in «Пристрої» for «Додати»"
    assert wiped == ["c1"]
    assert [c[0] for c in Cloud.calls] == ["c1"] and tfm.MAC in Cloud.calls[0][1], "after the flash, never on a refusal"
    assert done["text"].endswith("Звільнити її може лише власник.")


def test_the_stock_pin_is_our_mirror_then_openipc_s_own_release():
    import firmware_download

    pin = own_firmware.firmware_pin.stock("SSC30KQ")
    assert pin and len(pin["sha256"]) == 64 and pin["size"] > 0
    assert firmware_download.allowed_url(pin["url"], stock=True)
    assert firmware_download.allowed_url(pin["mirror"], stock=True) and "fpv-uhyliant-releases" in pin["mirror"]
    assert pin["mirror"].rsplit("/", 1)[1] == pin["url"].rsplit("/", 1)[1], "the same file"
    assert not firmware_download.allowed_url(pin["mirror"]), "the Uhiles download never takes a stock file"
    assert not firmware_download.allowed_url(pin["url"]), "the Uhiles download never takes OpenIPC's file"
    assert own_firmware.firmware_pin.stock("hi3516ev300") is None, "another chip: only by wire"
