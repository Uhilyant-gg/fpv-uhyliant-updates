"""«Камеру прошито нами»: the signed mark, the group's trust, preparation only for trusted cameras, the network
reflash and the adapter path noting the flash."""

import hashlib
from pathlib import Path
import json

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_copies
import camera_identity
import camera_prepare
import camera_refind
import camera_reflash
import camera_setup
import firmware_pin
import flash_mark
import nor_layout as nl
from camera_prepare import VERSION, CameraPreparation
from camera_reflash import PACKAGE, CameraReflash
from group_server import GroupServerState

APP = QCoreApplication.instance() or QCoreApplication([])
MAC = "00:11:22:33:44:55"
OTHER_MAC = "00:11:22:33:44:66"


class Vault:
    available = True

    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = bytes(value)


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def registry(tmp_path, name="a", group="", clock=None):
    return flash_mark.FlashRegistry(Vault(), tmp_path / f"{name}.json", clock=clock or Clock(), group_id=lambda: group)


# --- the mark -------------------------------------------------------------------------------------------
def test_own_mark_is_trusted_and_survives_a_restart(tmp_path):
    vault = Vault()
    reg = flash_mark.FlashRegistry(vault, tmp_path / "r.json", clock=Clock())
    mark = reg.make([MAC])
    assert flash_mark.parse(flash_mark.text_of(mark)) == mark
    assert reg.trust(mark, [MAC]) == "own"
    again = flash_mark.FlashRegistry(vault, tmp_path / "r.json", clock=Clock())
    assert again.public() == reg.public() and again.trust(mark, [MAC]) == "own"


def test_no_foreign_copied_or_edited_mark_is_trusted(tmp_path):
    mine, theirs = registry(tmp_path, "mine"), registry(tmp_path, "theirs")
    assert mine.trust({}, [MAC]) == "none"
    foreign = theirs.make([MAC])
    assert mine.trust(foreign, [MAC]) == "foreign"
    own = mine.make([MAC])
    assert mine.trust(own, [OTHER_MAC]) == "forged"  # copied onto another camera
    assert mine.trust(dict(own, at=own["at"] + 1), [MAC]) == "forged"  # edited
    assert mine.trust(dict(own, macs=[OTHER_MAC]), [OTHER_MAC]) == "forged"  # MAC swapped in the file
    assert mine.trust(dict(foreign, pub=mine.public()), [MAC]) == "forged"  # someone else's mark under our key


def test_a_group_stations_mark_is_trusted_only_in_that_group(tmp_path):
    reg = registry(tmp_path, "me", group="net1")
    other = registry(tmp_path, "other", group="net1")
    mark = other.make([MAC])
    assert reg.trust(mark, [MAC]) == "foreign"
    reg.synced("net1", [], {"keys": [other.public()], "marks": []})
    assert reg.trust(mark, [MAC]) == "group"
    outside = registry(tmp_path, "outside", group="")
    outside._data["group"] = dict(reg._data["group"])
    assert outside.trust(mark, [MAC]) == "foreign"  # the group's keys count only while in that group


def test_pending_flash_matches_by_record_or_mac_and_expires(tmp_path):
    clock = Clock()
    reg = registry(tmp_path, clock=clock)
    reg.add_pending("c1", [MAC], "network")
    assert reg.pending_for("c1")["way"] == "network"
    assert reg.pending_for("", [MAC.upper()])
    assert not reg.pending_for("c2", [OTHER_MAC])
    clock.now += flash_mark.PENDING_S + 1
    assert not reg.pending_for("c1", [MAC])
    reg.add_pending("", [], "uart")  # no MAC known: only a camera found soon after
    assert reg.pending_for("c9", [OTHER_MAC])
    clock.now += flash_mark.PENDING_ANY_S + 1
    assert not reg.pending_for("c9", [OTHER_MAC])


# --- the group server --------------------------------------------------------------------------------------
def group_state(tmp_path):
    state = GroupServerState(tmp_path / "group.json", clock=Clock(), vault=Vault())
    state.data["mainNetwork"] = "net1"
    state.data["members"] = {"aa": {"role": "owner", "callsign": "A"}, "bb": {"role": "pilot", "callsign": "B"}}
    return state


def test_group_server_shares_keys_and_keeps_a_removed_stations_cameras(tmp_path):
    state = group_state(tmp_path)
    b = registry(tmp_path, "b", group="net1")
    mark = b.make([MAC])
    b.marked(mark)
    code, trust = state.put_flash("bb", b.outgoing())
    assert code == 200 and b.public() in trust["keys"] and flash_mark.digest(mark) in trust["marks"]
    assert state.put_flash("zz", b.outgoing())[0] == 403  # not a member
    # A mark not made with the member's own key is never registered.
    c = registry(tmp_path, "c", group="net1")
    state.put_flash("bb", {"pub": b.public(), "marks": [c.make([MAC])]})
    assert len(state.flash_trust()["marks"]) == 1
    # The station is removed: its key goes, the mark it registered stays (the camera stays in the group).
    assert state.remove("bb")
    trust = state.flash_trust()
    assert b.public() not in trust["keys"] and flash_mark.digest(mark) in trust["marks"]
    me = registry(tmp_path, "me", group="net1")
    me.synced("net1", [], trust)
    assert me.trust(mark, [MAC]) == "group"
    assert me.trust(b.make([OTHER_MAC]), [OTHER_MAC]) == "foreign"  # its new marks are not


# --- «Підготовка камери» ---------------------------------------------------------------------------------
class Devices(QObject):
    changed = Signal()

    def __init__(self, items):
        super().__init__()
        self.items = items
        self.prepared = {}

    def mark_prepared(self, did, info):
        self.prepared[did] = info

    def note_camera_identity(self, did, mac="", macs=(), prepared=None, chip=""):
        pass

    def unprepare(self, did):
        self.prepared.pop(did, None)

    def take_host(self, did, host, other_id):
        self.took = (did, host, other_id)
        for item in self.items:
            if item["id"] == did:
                item["host"] = host


class Passwords:
    def __init__(self):
        self.calls = []
        self.logged = []

    def has_own(self, did):
        return False

    def ensure_now(self, did, host):
        self.calls.append(did)
        return True

    def logins(self, host):
        return [("root", "own")]

    def with_factory(self, host):
        return [("root", "own"), ("root", "12345")]


PINNED_RELEASE = 'NAME=Uhiles\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION="{}"\n'.format(
    firmware_pin.OWN["ssc30kq"]["version"]
)
OFFICIAL_RELEASE = 'NAME="OpenIPC"\nOPENIPC_VERSION=2.6.12.05\nBUILD_OPTION=lite\n'


class Camera:
    """A camera's shell: its id, MACs, flash mark, «flashing» note and files."""

    def __init__(self, mark=None, camera_id="", flashing=False, macs=(MAC,), release=PINNED_RELEASE, upgrade_log=None):
        self.mark = flash_mark.text_of(mark) if mark else ""
        self.release = release  # /etc/os-release: the station's pinned build unless a test says otherwise
        self.camera_id, self.flashing, self.macs = camera_id, flashing, list(macs)
        self.files, self.ran = {}, []
        self.env = {}  # U-Boot's settings (fw_printenv / fw_setenv): a flash never wipes them
        self.soc = "ssc30kq"  # what the camera names as its chip (camera_reflash.CHIP_COMMAND)
        self.sensor = "env imx335"  # what the loader and the running driver say
        # sysupgrade: None = it flashes and the camera reboots (the session drops); a text = it refuses with it
        self.upgrade_log = upgrade_log

    def shell(self, host, user, password):
        camera = self

        class Session:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def put(self, path, data, mode):
                camera.files[path] = bytes(data)

            def run(self, command):
                camera.ran.append(command)
                if command == flash_mark.READ_COMMAND:
                    return 0, f"mark {camera.mark}\nflashing {'yes' if camera.flashing else 'no'}"
                if command == flash_mark.FLASHING_COMMAND:
                    camera.flashing = True
                    return 0, ""
                if command.startswith("printf '%s\\n' '{"):
                    camera.mark = command.split("'")[3]
                    return 0, ""
                if command == camera_identity.READ_COMMAND:
                    lines = [f"id {camera.camera_id}"] + [f"mac eth{i} {m}" for i, m in enumerate(camera.macs)]
                    return 0, "\n".join(lines)
                if command.startswith("printf '%s\\n' "):
                    camera.camera_id = command.split()[2]
                    return 0, ""
                if command.startswith("pidof uhagent"):
                    return 1, ""
                if command.startswith(f"fw_setenv {camera_refind.VAR} "):
                    camera.env[camera_refind.VAR] = command.split()[2]
                    return 0, camera.env[camera_refind.VAR]
                if command == camera_refind.READ_COMMAND:
                    return 0, camera.env.get(camera_refind.VAR, "")
                if command == firmware_pin.RELEASE_COMMAND:
                    return 0, camera.release
                if command == camera_reflash.CHIP_COMMAND:
                    return 0, camera.soc
                if "sensor" in command and "fw_printenv" in command:
                    return 0, camera.sensor
                if command.startswith("fw_printenv -n ethaddr"):
                    camera.env.setdefault("ethaddr", command.split("fw_setenv ethaddr ")[1].split()[0])
                    return 0, ""
                if "pidof sysupgrade" in command:
                    log = camera.upgrade_log() if callable(camera.upgrade_log) else camera.upgrade_log
                    if log is None:
                        raise ConnectionError("the camera reboots into the new firmware")
                    return 1, log
                if command.startswith("md5sum"):
                    paths = command.split("2>")[0].split()[1:]
                    return 0, "\n".join(hashlib.md5(camera.files[p]).hexdigest() for p in paths if p in camera.files)
                return 0, ""

        return Session()


@pytest.fixture
def binary(tmp_path):
    path = tmp_path / "uhagent-armv7"
    path.write_bytes(b"\x7fELF uhagent")
    return path


def prepare(binary, camera, marks, items=None, **kw):
    # A camera being added («Додавання камери»): one on the home screen never leaves it without a proof (below).
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}, "onboardingState": "adding"}
    devices = Devices(items or [item])
    passwords = Passwords()
    prep = CameraPreparation(
        devices,
        passwords,
        camera.shell,
        run_async=False,
        timer=False,
        marks=marks,
        **kw,
    )
    return prep, devices, passwords


def installed(camera):
    """Uhiles is only checked (its parts are in the image): the check ran = preparation went through."""
    return camera_prepare.OURS_CHECK in camera.ran


def test_own_mark_camera_is_prepared(tmp_path, binary):
    marks = registry(tmp_path)
    camera = Camera(mark=marks.make([MAC]), camera_id="c1")
    prep, devices, passwords = prepare(binary, camera, marks)
    prep.check()
    assert devices.prepared["c1"]["flash"]["trust"] == "own"
    assert passwords.calls == [] and installed(camera), "Uhiles: the station's key, no password set"
    assert prep.flashFor("c1") == {}


def test_group_mark_camera_is_prepared(tmp_path, binary):
    marks = registry(tmp_path, "me", group="net1")
    other = registry(tmp_path, "other", group="net1")
    marks.synced("net1", [], {"keys": [other.public()], "marks": []})
    camera = Camera(mark=other.make([MAC]), camera_id="c1")
    prep, devices, _ = prepare(binary, camera, marks)
    prep.check()
    assert devices.prepared["c1"]["flash"]["trust"] == "group"


@pytest.mark.parametrize("kind", ["none", "foreign", "forged"])
def test_untrusted_camera_must_be_flashed_and_gets_nothing(tmp_path, binary, kind):
    marks = registry(tmp_path)
    mark = {
        "none": None,
        "foreign": registry(tmp_path, "x").make([MAC]),
        "forged": marks.make([OTHER_MAC]),  # a mark copied from another camera
    }[kind]
    camera = Camera(mark=mark)
    prep, devices, passwords = prepare(binary, camera, marks)
    prep.check()
    assert devices.prepared == {} and passwords.calls == [] and not installed(camera)
    block = prep.blockFor("c1")
    assert block["text"] == "Камеру треба прошити цією станцією" and block["flash"] == "network" and block["problem"]
    assert prep.flashFor("c1")["way"] == "network"


def test_camera_prepared_before_the_mark_existed_needs_one_reflash(tmp_path, binary):
    marks = registry(tmp_path)
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {"prepared": {"v": 1}}}
    camera = Camera(camera_id="c1")
    prep, devices, _ = prepare(binary, camera, marks, items=[item])
    assert prep.needs(item)
    prep.check()
    assert prep.blockFor("c1")["flash"] == "network" and not installed(camera)


def test_camera_the_station_cannot_log_into_goes_to_the_adapter(tmp_path, binary):
    marks = registry(tmp_path)

    def refuse(host, user, password):
        raise camera_setup.SetupError("no-access")

    prep, devices, _ = prepare(binary, Camera(), marks)
    prep._shell = refuse
    prep.check()
    assert prep.flashFor("c1")["way"] == "adapter"


def test_after_the_stations_own_flash_the_mark_is_written_then_prepared(tmp_path, binary):
    clock = Clock()
    marks = registry(tmp_path, clock=clock)
    marks.add_pending("c1", [MAC], "network")
    camera = Camera()  # wiped: no id, no mark, no «flashing» note
    forgot = []
    prep, devices, _ = prepare(binary, camera, marks, forget_host=forgot.append)
    prep.check()
    assert forgot == ["192.168.1.10"]
    written = flash_mark.parse(camera.mark)
    assert marks.trust(written, [MAC]) == "own"
    assert devices.prepared["c1"]["flash"]["trust"] == "own" and installed(camera)
    assert camera.ran.index(flash_mark.write_command(written)) < camera.ran.index(camera_identity.READ_COMMAND, 3)
    assert not marks.pending_for("c1", [MAC])


def test_a_flash_that_did_not_wipe_is_not_marked(tmp_path, binary):
    marks = registry(tmp_path)
    marks.add_pending("c1", [MAC], "network")
    camera = Camera(flashing=True)  # the note written before the flash is still there: nothing was wiped
    prep, devices, _ = prepare(binary, camera, marks)
    prep.check()
    assert camera.mark == "" and devices.prepared == {} and prep.flashFor("c1")


# --- the network reflash ---------------------------------------------------------------------------------
class Acquisition:
    def __init__(self, path):
        self.path = path

    def fetch_own(self, platform):
        return str(self.path)

    def fetch_own_bytes(self, platform):
        return Path(self.path).read_bytes()


class Key:
    """The station's SSH key (station_ssh_key): Uhiles takes keys only."""

    def public_line(self):
        return "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIStation station"


def package(tmp_path):
    import io
    import tarfile

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in (("uImage.ssc30kq", b"K" * 1000), ("rootfs.squashfs.ssc30kq", b"R" * 2000)):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    path = tmp_path / "fw.tgz"
    path.write_bytes(buf.getvalue())
    return path


def test_network_reflash_sends_the_firmware_wipes_and_notes_the_flash(tmp_path):
    marks = registry(tmp_path)
    camera = Camera(release=OFFICIAL_RELEASE)  # any other firmware: Uhiles from scratch
    devices = Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    again, forgot = [], []
    firmware = package(tmp_path)
    reflash = CameraReflash(
        devices,
        Passwords(),
        camera.shell,
        Acquisition(firmware),
        marks,
        ssh_key=Key(),
        forget_host=forgot.append,
        prepare_again=again.append,
        run_async=False,
        sleep=lambda s: None,
    )
    reflash.start("c1", ground=True)
    assert camera.files[PACKAGE] == firmware.read_bytes(), "the whole package, as OpenIPC's split layout needs"
    upgrade = next(c for c in camera.ran if "sysupgrade" in c)
    assert f"--archive={PACKAGE}" in upgrade and " -n" in upgrade and " -z" in upgrade and "--kernel" not in upgrade
    assert marks.pending_for("c1", [MAC])["way"] == "network" and camera.flashing
    assert reflash.stateFor("c1")["state"] == "done" and again == ["c1"] and forgot == ["192.168.1.10"]


ESC = chr(27)
SPLIT_REFUSAL = (
    f"{ESC}[1;31mThis camera runs the split NOR layout and upgrades from firmware.bin "
    f"(openipc.ssc30kq-nor-lite-split.tgz), not a separate kernel and rootfs. Nothing was written. Aborting.{ESC}[0m"
    + chr(10)
    + f"{ESC}[1;37mRestarting the services stopped for the upgrade{ESC}[0m"
    + chr(10)
    + "majestic restarted its video"
    + chr(10)
)


def test_network_reflash_says_why_the_camera_refused(tmp_path):
    """Found on the owner's SSC30KQ (2026-12-07): sysupgrade refused and the station waited for a reboot."""
    marks = registry(tmp_path)
    camera = Camera(release=OFFICIAL_RELEASE, upgrade_log=SPLIT_REFUSAL)
    devices = Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    again = []
    reflash = CameraReflash(
        devices,
        Passwords(),
        camera.shell,
        Acquisition(package(tmp_path)),
        marks,
        ssh_key=Key(),
        prepare_again=again.append,
        run_async=False,
        sleep=lambda s: None,
    )
    reflash.start("c1", ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and "Nothing was written" in state["text"] and ESC not in state["text"]
    assert not marks.pending_for("c1") and again == []
    assert any(c.startswith(f"rm -f {flash_mark.FLASHING_FILE}") for c in camera.ran)


def test_network_reflash_that_ends_while_the_camera_answers_did_not_flash(tmp_path):
    marks = registry(tmp_path)
    camera = Camera(
        release=OFFICIAL_RELEASE, upgrade_log="Stopping crond: OK" + chr(10) + "majestic restarted its video" + chr(10)
    )
    devices = Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    now = [0.0]

    def sleep(s):
        now[0] += s

    reflash = CameraReflash(
        devices,
        Passwords(),
        camera.shell,
        Acquisition(package(tmp_path)),
        marks,
        ssh_key=Key(),
        run_async=False,
        sleep=sleep,
        clock=lambda: now[0],
    )
    reflash.start("c1", ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and "majestic restarted its video" in state["text"]
    assert now[0] < 60, "said within a minute, not after five"


def test_network_reflash_refuses_while_armed_and_other_chips(tmp_path):
    marks = registry(tmp_path)
    items = [{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {"platform": "gk7205v300"}}]
    reflash = CameraReflash(Devices(items), Passwords(), Camera().shell, None, marks, run_async=False)
    reflash.start("c1", ground=True)
    assert reflash.stateFor("c1")["adapter"] is True
    items[0]["openipcIdentity"] = {}
    reflash = CameraReflash(Devices(items), Passwords(), Camera().shell, None, marks, armed=lambda: True)
    reflash.start("c1", ground=True)
    assert reflash.stateFor("c1")["state"] == "failed" and not marks.pending_for("c1")


def test_network_reflash_asks_the_camera_its_chip_and_never_assumes_one(tmp_path):
    # Audit 2.1.37 (universality rule): no «SSC30KQ unless told otherwise» — a wrong chip's image can brick a board.
    def flash(soc, known=""):
        camera = Camera(release=OFFICIAL_RELEASE)
        camera.soc = soc
        reflash, marks = make_reflash(tmp_path, camera)
        reflash._devices.items[0]["openipcIdentity"] = {"platform": known} if known else {}
        reflash.start("c1", ground=True)
        wrote = bool(camera.files) or any("sysupgrade --" in c or "fw_setenv" in c for c in camera.ran)
        return reflash.stateFor("c1"), wrote, marks.pending_for("c1", [MAC])

    state, wrote, pending = flash("")
    assert state["state"] == "failed" and state["text"] == camera_reflash.TEXT["chip-unknown"] and state["adapter"]
    assert not wrote and not pending, "nothing sent, nothing written, no flash noted"
    state, wrote, pending = flash("ssc338q")
    assert state["state"] == "failed" and "SSC338Q" in state["text"] and not wrote and not pending
    state, wrote, _ = flash("ssc33x")
    assert state["text"] == camera_reflash.TEXT["chip-unknown"] and not wrote, "only the family: proves nothing"
    assert flash("ssc33x", known="ssc30kq")[0]["state"] == "done", "the family here, the chip learned by the search"
    assert flash("SSC30KQ\n")[0]["state"] == "done"
    assert flash("ssc338q", known="ssc30kq")[1] is False, "the camera's own word wins over an old record"


def test_network_reflash_asks_the_camera_its_sensor_and_refuses_another_one(tmp_path):
    """O48: Uhiles is built for the IMX335. The loader's own word and the driver that runs are asked before anything is
    sent, as the adapter and the programmer do (camera_flash.check_chip)."""

    def flash(said):
        camera = Camera(release=OFFICIAL_RELEASE)
        camera.sensor = said
        reflash, marks = make_reflash(tmp_path, camera)
        reflash.start("c1", ground=True)
        wrote = bool(camera.files) or any("sysupgrade --" in c or "fw_setenv" in c for c in camera.ran)
        return reflash.stateFor("c1"), wrote, marks.pending_for("c1", [MAC])

    for said in (
        "env imx415",
        "env IMX307_mipi",
        "env \ndriver imx415",
        "env imx335\ndriver gc4653",
        "env os04a10",
        "env \ndriver jxf37",
        "env jxf23_mipi",
    ):
        state, wrote, pending = flash(said)
        name = said.split()[-1].split("_")[0].upper()
        assert state["state"] == "failed" and name in state["text"] and "IMX335" in state["text"], said
        assert not wrote and not pending, "nothing sent, nothing written, no flash noted"
    for said in ("", "env ", "env auto", "env imx335", "env imx335_mipi\ndriver imx335", "env \ndriver config"):
        assert flash(said)[0]["state"] == "done", said  # nothing named proves nothing: today's way
    assert flash("env \ndriver imx415\ndriver imx335")[0]["state"] == "done", "several drivers, ours among them"
    # The running driver is the proof: a setting left from another sensor says nothing beside it.
    assert flash("env imx307\ndriver imx335")[0]["state"] == "done"
    assert flash("env imx307\ndriver config")[0]["state"] == "failed", "no sensor's driver: the setting decides"
    # Fourth review: it may be an IMX335 all the same, and there is a way then; what was found is named.
    text = flash("env imx307\ndriver imx307")[0]["text"]
    assert "справді IMX335" in text and "через адаптер або програматор" in text
    text = flash("env imx307\ndriver imx415\ndriver imx335")[0]["text"]
    assert "IMX307" in text and "IMX415" in text


@pytest.mark.parametrize("setting", ["imx307", "imx335_mipi", "auto", ""])
def test_network_reflash_corrects_the_sensor_uhiles_starts(tmp_path, setting):
    """Fourth review, N1: Uhiles starts the driver the setting names. The one that ran is right, so the setting follows it,
    with the settings Uhiles reads at its first start."""

    def ran(said, upgrade_log=None):
        camera = Camera(release=OFFICIAL_RELEASE, upgrade_log=upgrade_log)
        camera.sensor = said
        reflash, _ = make_reflash(tmp_path, camera)
        reflash.start("c1", ground=True)
        return camera.ran

    commands = ran(f"env {setting}\ndriver imx335")
    wrote = [c for c in commands if "fw_setenv sensor" in c]
    assert len(wrote) == 1 and wrote[0].startswith("fw_setenv uh_keys"), "in the step that writes settings already"
    assert "fw_setenv sensor imx335" in wrote[0] and '"$(fw_printenv -n sensor)" = imx335' in wrote[0]
    assert not any("fw_setenv sensor" in c for c in ran("env imx335\ndriver imx335")), "right already: not written"
    # The camera refused the firmware: it goes on with the old one, and with its own setting.
    commands = ran(f"env {setting}\ndriver imx335", SPLIT_REFUSAL)
    assert "fw_setenv sensor " + (setting or "''") in commands


def sensor_press(tmp_path, said, **answers):
    """One press «Оновити»/«Прошити» of a camera that refuses; answers: a part of a command → its code, or an error."""
    camera = Camera(release=OFFICIAL_RELEASE, upgrade_log=SPLIT_REFUSAL)
    camera.sensor = said
    gone = []
    shell = camera.shell

    def over(host, user, password):
        session = shell(host, user, password)
        run = session.run

        def answer(command):
            if gone:
                raise ConnectionError("the link")
            for part, code in answers.items():
                if part in command:
                    camera.ran.append(command)
                    if code == "lost":
                        gone.append(1)
                        raise ConnectionError("the link")
                    return code, ""
            return run(command)

        session.run = answer
        return session

    camera.shell = over
    reflash, _ = make_reflash(tmp_path, camera)
    reflash.start("c1", ground=True)
    return camera, reflash.stateFor("c1")


def test_a_failed_settings_step_puts_the_sensor_back(tmp_path):
    """Fifth review: the setting stayed corrected though nothing was flashed."""
    camera, state = sensor_press(tmp_path, "env imx307\ndriver imx335", uh_keys=1)
    assert state == {"state": "failed", "text": camera_reflash.TEXT["env"]}
    assert "fw_setenv sensor imx307" in camera.ran and not any("sysupgrade --" in c for c in camera.ran)


def test_the_link_lost_after_the_correction_is_said_honestly(tmp_path):
    camera, state = sensor_press(tmp_path, "env imx307\ndriver imx335", **{camera_refind.VAR: "lost"})
    assert state["state"] == "failed" and "не записано" in state["text"]
    assert "сенсор" in state["text"] and "IMX335" in state["text"]
    _, state = sensor_press(tmp_path, "env imx335\ndriver imx335", **{camera_refind.VAR: "lost"})
    assert "сенсор" not in state["text"], "nothing of it was touched"


def test_an_unknown_sensor_is_left_as_it_is_when_no_driver_is_seen(tmp_path):
    """With an empty word the loader probes the sensor itself, which hung the real camera (2026-12-08, 2026-12-09)."""
    for said in ("env auto\ndriver config", "env default", "env ", "env imx335"):
        camera, _ = sensor_press(tmp_path, said)
        assert any(c.startswith("fw_setenv uh_keys") for c in camera.ran), said
        assert not any("fw_setenv sensor" in c for c in camera.ran), said


def test_any_other_fault_before_the_write_puts_the_sensor_back_too(tmp_path, monkeypatch):
    """The camera answers and something else went wrong after its settings were written."""

    def broken(*_):
        raise ValueError("not the link")

    monkeypatch.setattr(camera_refind, "write", broken)
    camera, state = sensor_press(tmp_path, "env imx307\ndriver imx335")
    assert state["state"] == "failed" and "fw_setenv sensor imx307" in camera.ran
    assert not any("sysupgrade --" in c for c in camera.ran)


def test_a_fault_once_the_write_began_leaves_the_sensor_corrected(tmp_path, monkeypatch):
    def broken(*_):
        raise ValueError("not the link")

    monkeypatch.setattr(camera_reflash.CameraReflash, "_upgrade", broken)
    camera, state = sensor_press(tmp_path, "env imx307\ndriver imx335")
    assert state["state"] == "failed" and "fw_setenv sensor imx307" not in camera.ran


# --- the adapter path and the camera's old SSH key --------------------------------------------------------
def test_uart_install_erases_the_old_settings_partition():
    layout = nl.layout_for(16 * nl.MIB, b"k" * 10, b"r" * 10)
    steps = nl.install_commands(layout, "k", b"k" * 10, "r", b"r" * 10, 16 * nl.MIB)
    assert steps[-1] == (f"sf erase {0x70000:#x} {16 * nl.MIB - 0x70000:#x}", None)


def test_forget_host_drops_only_that_cameras_key(tmp_path):
    known = tmp_path / "known_hosts"
    known.write_text("192.168.1.10 ssh-rsa AAA\n192.168.1.11 ssh-rsa BBB\n[192.168.1.10]:22 ssh-rsa CCC\n")
    assert camera_setup.forget_host(known, "192.168.1.10")
    assert known.read_text() == "192.168.1.11 ssh-rsa BBB\n"
    assert not camera_setup.forget_host(known, "192.168.1.99")


def test_registry_file_holds_no_private_key(tmp_path):
    reg = registry(tmp_path)
    reg.marked(reg.make([MAC]) | {"grp": "net1"})
    reg.add_pending("c1", [MAC])
    text = (tmp_path / "a.json").read_text()
    raw = reg._vault.data[flash_mark.KEY_NAME]
    assert flash_mark._b64(raw) not in text and json.loads(text)["pending"]


# --- «Додавання камери» (owner, 2026-12-05): only added cameras are prepared by themselves ----------------------
def test_a_found_camera_is_prepared_only_when_the_add_window_drives_it(tmp_path, binary):
    marks = registry(tmp_path)
    camera = Camera(mark=marks.make([MAC]), camera_id="c1")
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "onboardingState": "found", "openipcIdentity": {}}
    prep, devices, _ = prepare(binary, camera, marks, items=[item])
    seen = []
    prep.progress.connect(lambda did, what: seen.append(what))
    prep.check()
    assert devices.prepared == {} and camera.ran == [], "a found camera is not touched by itself"
    prep.drive("c1")
    prep.check()
    assert devices.prepared["c1"]["flash"]["trust"] == "own" and seen == ["checked", "video"]


def test_an_added_camera_that_lost_its_trust_goes_back_to_devices(tmp_path, binary):
    marks = registry(tmp_path)
    # The camera tells its own MAC, the one its record knows: proven to be this camera, with a foreign mark now.
    identity = {"macs": [MAC]}
    item = {
        "id": "c1",
        "host": "192.168.1.10",
        "deviceGroup": "01",
        "onboardingState": "ready",
        "openipcIdentity": identity,
    }
    prep, devices, _ = prepare(binary, Camera(mark=registry(tmp_path, "x").make([MAC])), marks, items=[item])
    moved = []
    devices.set_onboarding = lambda did, state: moved.append((did, state))
    prep.check()
    assert moved == [("c1", "found")]


@pytest.mark.parametrize("refuse", [False, True])
def test_a_camera_on_the_home_screen_never_leaves_it_for_another_device_on_its_old_address(tmp_path, binary, refuse):
    # Owner's camera, 2026-12-08: a new DHCP address; at the old one another device answered (a foreign SSH key or
    # its own login refused). The record stayed «ready» and the camera is looked for where the PC sees its MAC.
    marks = registry(tmp_path)
    identity = {"macs": [MAC], "prepared": {"v": 3, "ours": True}}
    item = {
        "id": "c1",
        "host": "192.168.1.10",
        "deviceGroup": "01",
        "onboardingState": "ready",
        "openipcIdentity": identity,
    }
    camera = Camera(mark=registry(tmp_path, "x").make([OTHER_MAC]), macs=(OTHER_MAC,))
    table = {"192.168.1.10": MAC, "192.168.1.23": MAC, "192.168.1.31": OTHER_MAC}
    prep, devices, _ = prepare(binary, camera, marks, items=[item], neighbours=lambda: table)
    if refuse:

        def no_login(host, user, password):
            raise camera_setup.SetupError("unsafe")

        prep._shell = no_login
    moved = []
    devices.set_onboarding = lambda did, state: moved.append((did, state))
    prep.check()
    assert moved == [] and prep.states["c1"] == "elsewhere" and prep.flashFor("c1") == {}
    assert not installed(camera) and devices.prepared == {}
    # The MAC stands at two addresses (an old entry): neither is taken for the camera.
    assert getattr(devices, "took", None) is None
    assert prep.blockFor("c1")["problem"] and "шукаю" in prep.blockFor("c1")["text"]
    # Only at its new address: the record follows it and is prepared there at once.
    del table["192.168.1.10"]
    prep._next.clear()
    prep.check()
    assert devices.took == ("c1", "192.168.1.23", "")


def test_a_driven_camera_is_never_retried_by_itself(tmp_path, binary):
    marks = registry(tmp_path)
    clock = Clock()
    prep, devices, _ = prepare(binary, Camera(), marks, clock=clock)
    prep.drive("c1")
    prep.check()
    assert prep.states["c1"] == "needs-flash"
    assert prep._next["c1"] == float("inf")
    clock.now += 10_000
    prep.check()
    assert prep.states["c1"] == "needs-flash"


# --- the camera found again after a network flash (owner, 2026-12-06): a token in U-Boot ----------------------
def test_network_reflash_writes_a_token_and_keeps_the_mac_in_u_boot(tmp_path):
    marks = registry(tmp_path)
    camera = Camera(release=OFFICIAL_RELEASE)
    devices = Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    reflash = CameraReflash(
        devices,
        Passwords(),
        camera.shell,
        Acquisition(package(tmp_path)),
        marks,
        ssh_key=Key(),
        run_async=False,
        sleep=lambda s: None,
    )
    reflash.start("c1", ground=True)
    token = camera.env.get(camera_refind.VAR, "")
    pending = marks.pending_for("c1")
    assert len(token) == 16 and pending["token"] == token and pending["host"] == "192.168.1.10"
    assert camera.env["ethaddr"] == MAC, "the same MAC after the flash: the router gives the same address"
    order = [i for i, c in enumerate(camera.ran) if c.startswith("fw_setenv") or "sysupgrade" in c]
    assert "sysupgrade" in camera.ran[order[-1]], "the token is written before the flash"


def test_ethaddr_already_in_u_boot_is_never_overwritten():
    command = camera_refind.keep_mac_command("00:11:22:33:44:55")
    assert command.startswith("fw_printenv -n ethaddr >/dev/null 2>&1 || fw_setenv ethaddr 00:11:22:33:44:55")
    for bad in ("", "01:00:5e:00:00:01", "zz"):
        with pytest.raises(ValueError):
            camera_refind.keep_mac_command(bad)
    with pytest.raises(ValueError):
        camera_refind.set_command("1; reboot")


@pytest.mark.parametrize("token,marked", [("00112233aabbccdd", True), ("ffffffffffffffff", False)])
def test_only_the_camera_holding_the_token_is_taken_for_the_flashed_one(tmp_path, binary, token, marked):
    marks = registry(tmp_path)
    marks.add_pending("c1", [MAC], "network", token="00112233aabbccdd", host="192.168.1.10")
    camera = Camera(macs=(OTHER_MAC,))  # wiped, and a new MAC after the flash (the owner's SSC30KQ, 2026-12-06)
    camera.env[camera_refind.VAR] = token
    prep, devices, _ = prepare(binary, camera, marks)
    prep.check()
    assert bool(camera.mark) is marked and ("c1" in devices.prepared) is marked
    assert bool(prep.flashFor("c1")) is not marked


def test_a_camera_waiting_for_its_first_setup_gets_nothing(tmp_path, binary):
    marks = registry(tmp_path)
    camera = Camera()
    items = [
        {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}, "onboardingState": "ready"}
    ]
    states = []
    items[0]["openipcIdentity"] = {"macs": [MAC]}
    table = {}
    prep, devices, _ = prepare(
        binary, camera, marks, items=items, setup_check=lambda host: True, neighbours=lambda: table
    )
    devices.set_onboarding = lambda did, state: states.append(state)
    prep.check()
    assert camera.ran == [] and prep.states == {"c1": "elsewhere"} and states == [], "not proven to be this camera"
    table["192.168.1.10"] = MAC  # the PC sees the camera's MAC at this address (and only there)
    prep._next.clear()
    prep.check()
    assert camera.ran == [] and prep.states == {"c1": "needs-claim"}
    assert states == ["found"], "back to «Пристрої»: «Додати» shows the first setup"


# --- only the station's pinned firmware build (owner, 2026-12-06: «інші не приймаються») ------------------------
NEWER_RELEASE = "NAME=Uhiles\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION=9.9.9-newer\n"  # newer than the pin
# Ours by its mark, but a build the station cannot place (no number): not verified, flashed again as before.
OTHER_RELEASE = "NAME=Uhiles\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION=custom-build\n"
VIRTUAL_RELEASE = 'NAME=Uhiles\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION="{}"\n'.format(
    firmware_pin.VIRTUAL_OWN["version"]
)


def test_a_saved_camera_on_another_build_leaves_the_home_screen_and_is_never_flashed_by_itself(tmp_path, binary):
    marks = registry(tmp_path)
    camera = Camera(mark=marks.make([MAC]), camera_id="c1", release=OTHER_RELEASE)
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "onboardingState": "ready", "openipcIdentity": {}}
    prep, devices, passwords = prepare(binary, camera, marks, items=[item])
    moved = []
    devices.set_onboarding = lambda did, state: moved.append((did, state))
    prep.check()
    assert moved == [("c1", "found")], "back to «Пристрої», the record kept"
    assert prep.states["c1"] == "needs-flash" and devices.prepared == {}
    assert prep.flashFor("c1")["reason"].startswith("Прошивка не перевірена")
    assert passwords.calls == [] and not installed(camera)
    assert not any("sysupgrade" in c for c in camera.ran), "never flashed by itself"


def test_a_camera_on_a_newer_uhiles_says_update_the_station_and_is_never_offered_a_flash(tmp_path, binary):
    # Audit 2.1.37: a newer Uhiles than this station pins is our firmware; the station is the old one.
    marks = registry(tmp_path)
    camera = Camera(mark=marks.make([MAC]), camera_id="c1", release=NEWER_RELEASE)
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "onboardingState": "ready", "openipcIdentity": {}}
    prep, devices, passwords = prepare(binary, camera, marks, items=[item])
    moved = []
    devices.set_onboarding = lambda did, state: moved.append((did, state))
    prep.check()
    assert prep.states["c1"] == "station-old" and devices.prepared == {}
    assert moved == [], "stays on the home screen: nothing to add or flash again"
    assert prep.flashFor("c1") == {} and prep.updateFor("c1") == {}, "no wipe, no «Оновити»"
    block = prep.blockFor("c1")
    assert block["state"] == "station-old" and block["problem"] and "flash" not in block, "flight waits, no flash"
    assert block["brief"] == "Оновіть станцію", "the home card's short line; the whole text in the hint and the ⚙"
    assert (
        "Uhiles v9.9.9" in block["text"]
        and "Оновіть станцію" in block["text"]
        and block["text"] == prep.stateText("c1")
    )
    assert passwords.calls == [] and not installed(camera)
    assert not any("sysupgrade" in c for c in camera.ran)
    camera.release = PINNED_RELEASE  # the station was updated (here: the camera got the pinned build)
    prep.again("c1")
    prep.check()
    assert "c1" in devices.prepared and "c1" not in prep.states


def test_newer_for_names_only_a_newer_build_of_ours(monkeypatch):
    monkeypatch.setitem(firmware_pin.OWN, "ssc30kq", dict(firmware_pin.OWN["ssc30kq"], version="2.1.25"))
    ours = "BUILD_OPTION=uhyliant\nUHYLIANT_VERSION={}\n"
    assert firmware_pin.newer_for(ours.format("2.1.26")) == {
        "family": "uhyliant",
        "version": "2.1.26",
        "label": "Uhiles v2.1.26",
    }
    assert firmware_pin.newer_for(ours.format("2.2.0-abc1234"))["label"] == "Uhiles v2.2.0"
    assert firmware_pin.newer_for(ours.format("2.1.25")) is None, "the pinned one"
    assert firmware_pin.newer_for(ours.format("2.1.24")) is None and firmware_pin.update_for(ours.format("2.1.24"))
    assert firmware_pin.newer_for(ours.format("0.0.0-dev-abc1234")) is None, "an untagged build is older"
    assert firmware_pin.newer_for(ours.format("custom")) is None, "no number: not placed, the foreign path"
    assert firmware_pin.newer_for("OPENIPC_VERSION=9.9.9\n") is None and firmware_pin.newer_for("") is None
    assert firmware_pin.newer_for(ours.format("9.9"), virtual=True), "newer than the virtual camera's own image too"


def test_the_virtual_cameras_build_counts_only_for_a_virtual_camera(tmp_path, binary):
    marks = registry(tmp_path)
    camera = Camera(mark=marks.make([MAC]), camera_id="c1", release=VIRTUAL_RELEASE)
    prep, devices, _ = prepare(binary, camera, marks)
    prep.check()
    assert prep.states["c1"] == "needs-flash", "a real camera with that build is not accepted"
    camera = Camera(mark=marks.make([MAC]), camera_id="c1", release=VIRTUAL_RELEASE)
    prep, devices, _ = prepare(binary, camera, marks, is_virtual=lambda host: True)
    prep.check()
    assert devices.prepared["c1"]["fw"] == firmware_pin.TAG


def test_a_camera_checked_against_another_pin_is_checked_again(tmp_path, binary):
    marks = registry(tmp_path)
    prepared = {"v": VERSION, "flash": {"trust": "own"}, "fw": "ssc30kq:2.6.11.20-lite"}
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {"prepared": prepared}}
    prep, _, _ = prepare(binary, Camera(), marks, items=[item])
    assert prep.needs(item)
    assert not prep.needs(dict(item, openipcIdentity={"prepared": dict(prepared, fw=firmware_pin.TAG)}))


def test_only_a_pinned_build_is_accepted_from_os_release():
    assert firmware_pin.release_ok(PINNED_RELEASE)
    assert not firmware_pin.release_ok(OTHER_RELEASE)
    assert not firmware_pin.release_ok(OFFICIAL_RELEASE), "the official OpenIPC firmware is only flashed over"
    assert not firmware_pin.release_ok("")
    assert not firmware_pin.release_ok(VIRTUAL_RELEASE)
    assert firmware_pin.release_ok(VIRTUAL_RELEASE, virtual=True)


def test_a_prepared_camera_updated_by_hand_leaves_the_home_screen_at_the_5_minute_check(tmp_path, binary):
    marks = registry(tmp_path)
    clock = Clock()
    camera = Camera(mark=marks.make([MAC]), camera_id="c1")
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "onboardingState": "ready", "openipcIdentity": {}}
    armed = [False]
    prep, devices, _ = prepare(binary, camera, marks, items=[item], clock=clock, armed=lambda: armed[0])
    moved = []
    devices.set_onboarding = lambda did, state: moved.append((did, state))
    prep.check()
    assert devices.prepared["c1"]["fw"] == firmware_pin.TAG
    item["openipcIdentity"] = {"prepared": devices.prepared["c1"]}
    camera.release = OTHER_RELEASE  # the client updated it by hand
    armed[0] = True
    clock.now += 400
    prep.check()
    assert "c1" in devices.prepared and moved == [], "never while armed"
    armed[0] = False
    prep.check()
    assert "c1" not in devices.prepared, "checked again at the 5-minute check"
    item["openipcIdentity"] = {}
    prep.check()
    assert moved == [("c1", "found")] and prep.states["c1"] == "needs-flash"


def test_a_prepared_camera_that_got_a_newer_uhiles_waits_for_the_station_update(tmp_path, binary):
    # Another station of the group updated the camera: at the 5-minute check this one says «оновіть станцію».
    marks = registry(tmp_path)
    clock = Clock()
    camera = Camera(mark=marks.make([MAC]), camera_id="c1")
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "onboardingState": "ready", "openipcIdentity": {}}
    prep, devices, _ = prepare(binary, camera, marks, items=[item], clock=clock)
    moved = []
    devices.set_onboarding = lambda did, state: moved.append((did, state))
    prep.check()
    item["openipcIdentity"] = {"prepared": devices.prepared["c1"]}
    camera.release = NEWER_RELEASE
    clock.now += 400
    prep.check()
    item["openipcIdentity"] = {}
    prep.check()
    assert moved == [] and prep.states["c1"] == "station-old" and prep.flashFor("c1") == {}
    assert not any("sysupgrade" in c for c in camera.ran)


def test_the_group_server_keeps_a_sealed_password_per_group_camera(tmp_path):
    # Owner, 2026-12-21: one hidden password per camera, the group's server keeps the group cameras' ones.
    state = group_state(tmp_path)
    offered = {"c1": [{"p": "First2345678", "at": 1}], "c2": [{"p": "Second234567", "at": 1}], "bad id": []}
    code, body = state.camera_password("bb", propose=offered)
    assert code == 200 and body["cameras"] == {k: v for k, v in offered.items() if k != "bad id"}
    taken = state.camera_password("aa", propose={"c1": [{"p": "Other2345678", "at": 2}]})[1]
    assert taken["cameras"]["c1"] == offered["c1"], "the first one heard is kept"
    assert state.camera_password("zz")[0] == 403, "not a member"
    state.save()
    assert "First2345678" not in (tmp_path / "group.json").read_text(encoding="utf-8"), "never in the plain file"
    code, body = state.camera_password("bb", rotate=True, camera="c1")  # «Втрачено» on a member's station
    assert code == 200 and body["cameras"]["c1"][0]["p"] == "First2345678" and len(body["cameras"]["c1"]) == 2
    assert body["cameras"]["c2"] == offered["c2"], "only the lost camera's changes"
    assert state.camera_password("bb", rotate=True)[0] == 403, "every camera: the group's owner only"
    code, every = state.camera_password("aa", rotate=True)
    assert code == 200 and all(len(g) >= 2 for g in every["cameras"].values())
    again = GroupServerState(tmp_path / "group.json", vault=state.sealed.vault)
    again.data["members"] = state.data["members"]
    assert again.camera_password("aa")[1]["cameras"] == every["cameras"], "sealed and read back"
    # A station removed from the group knew them all: every group camera gets a new one.
    assert again.remove("bb")
    after = again.camera_password("aa")[1]["cameras"]
    assert all(after[k][-1] != every["cameras"][k][-1] for k in after)


# --- an older build of the pinned family (owner, 2026-12-07 «Б»): «Є нова прошивка · Оновити» on the home card ----------
OLD_RELEASE = "NAME=Uhiles\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION=0.0.1-old\n"
OLD_LABEL = firmware_pin.update_for(OLD_RELEASE)["label"]


def test_a_trial_build_is_older_than_the_release_of_its_number(monkeypatch):
    ours = "BUILD_OPTION=uhyliant\nUHYLIANT_VERSION={}\n"

    def look(pin, camera):
        monkeypatch.setattr(firmware_pin, "OWN", {"ssc30kq": {"version": pin}})
        text = ours.format(camera)
        return bool(firmware_pin.update_for(text)), bool(firmware_pin.newer_for(text))

    assert look("2.1.54", "2.1.54-rc1") == (True, False), "a camera left on the trial build is offered the release"
    assert look("2.1.54-rc10", "2.1.54-rc9") == (True, False)
    assert look("2.1.54-rc1", "2.1.53") == (True, False)
    assert look("2.1.54-rc1", "2.1.54-rc1") == (False, False), "the pinned one itself"
    assert look("2.1.54-rc1", "2.1.54") == (False, True), "the release on the camera: «оновіть станцію»"
    assert look("2.1.53", "2.1.54-rc1") == (False, True)
    monkeypatch.setattr(firmware_pin, "OWN", {"ssc30kq": {"version": "2.1.54"}})
    assert firmware_pin.update_for(ours.format("2.1.54-rc1"))["label"] == "Uhiles v2.1.54"
    monkeypatch.setattr(firmware_pin, "OWN", {"ssc30kq": {"version": "2.1.53"}})
    assert firmware_pin.newer_for(ours.format("2.1.54-rc1"))["label"] == "Uhiles v2.1.54-rc1"
    monkeypatch.setattr(firmware_pin, "OWN", {"ssc30kq": {"version": "2.1.54-rc2"}})
    assert firmware_pin.update_for(ours.format("2.1.54-rc1"))["label"] == "Uhiles v2.1.54-rc2"
    assert camera_copies.short("2.1.54-rc1") == "v2.1.54-rc1" and camera_copies.short("0.2.0-a1261e7") == "v0.2.0"


def test_update_for_finds_only_an_older_build_of_the_same_family(monkeypatch):
    monkeypatch.setitem(firmware_pin.OWN, "ssc30kq", dict(firmware_pin.OWN["ssc30kq"], version="0.2.1-bbbbbbb"))
    ours = "BUILD_OPTION=uhyliant\nUHYLIANT_VERSION={}\n"
    update = firmware_pin.update_for(ours.format("0.2.0-a1261e7"))
    assert update == {"family": "uhyliant", "from": "0.2.0-a1261e7", "to": "0.2.1-bbbbbbb", "label": "Uhiles v0.2.1"}
    assert firmware_pin.update_for(ours.format("0.2.1-bbbbbbb")) is None, "the pinned one itself"
    assert firmware_pin.update_for(ours.format("0.3.0-c")) is None, "a newer one: newer_for, «оновіть станцію»"
    assert firmware_pin.update_for(ours.format("dev")) is None, "unknown"
    assert firmware_pin.update_for(OFFICIAL_RELEASE) is None, "the official firmware: flashed, never «Оновити»"
    assert firmware_pin.update_for("") is None
    # The virtual camera's own image of ours: an older one only for a camera answering as virtual.
    old_virtual = ours.format("0.0-virtual")
    assert firmware_pin.update_for(old_virtual, virtual=True)["to"] == firmware_pin.VIRTUAL_OWN["version"]


def test_uhiles_numbered_as_the_station_is_newer_than_0_2_x(monkeypatch):
    """Owner, 2026-12-15: Uhiles has the station's number (station 2.1.25 ships Uhiles 2.1.25): the jump from 0.2.23
    is an update, the pinned 2.1.25 itself is not, and an untagged build (0.0.0-dev-<hash>) is older than any."""
    monkeypatch.setitem(firmware_pin.OWN, "ssc30kq", dict(firmware_pin.OWN["ssc30kq"], version="2.1.25"))
    ours = "BUILD_OPTION=uhyliant\nUHYLIANT_VERSION={}\n"
    update = firmware_pin.update_for(ours.format("0.2.23-2fdb0b0"))
    assert update["to"] == "2.1.25" and update["label"] == "Uhiles v2.1.25"
    assert firmware_pin.release_ok(ours.format("2.1.25")) and firmware_pin.update_for(ours.format("2.1.25")) is None
    assert firmware_pin.update_for(ours.format("0.0.0-dev-abc1234"))["to"] == "2.1.25"
    assert firmware_pin.update_for(ours.format("2.1.26")) is None, "a newer one is foreign"


def test_a_camera_of_ours_on_an_older_build_stays_home_and_blocks_flight(tmp_path, binary):
    marks = registry(tmp_path)
    clock = Clock()
    camera = Camera(mark=marks.make([MAC]), camera_id="c1", release=OLD_RELEASE)
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "onboardingState": "ready", "openipcIdentity": {}}
    prep, devices, passwords = prepare(binary, camera, marks, items=[item], clock=clock)
    moved = []
    devices.set_onboarding = lambda did, state: moved.append((did, state))
    prep.check()
    assert moved == [], "stays on the home screen"
    assert prep.updateFor("c1")["label"] == OLD_LABEL
    block = prep.blockFor("c1")
    assert block["state"] == "update" and block["text"] == f"Є нова прошивка {OLD_LABEL} · Оновити"
    assert not installed(camera) and not any("sysupgrade" in c for c in camera.ran), "never by itself"
    camera.ran.clear()
    clock.now += 100
    prep.check()
    assert camera.ran == [], "looked at again only in 5 minutes"
    camera.release = PINNED_RELEASE  # updated (by «Оновити», or by hand to the pinned build)
    clock.now += 400
    prep.check()
    assert prep.updateFor("c1") == {} and "c1" in devices.prepared
    item["openipcIdentity"] = {"prepared": devices.prepared["c1"]}
    assert prep.blockFor("c1") == {}, "flight is free again"


def test_the_5_minute_check_keeps_an_older_build_on_the_home_screen(tmp_path, binary):
    marks = registry(tmp_path)
    clock = Clock()
    camera = Camera(mark=marks.make([MAC]), camera_id="c1")
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "onboardingState": "ready", "openipcIdentity": {}}
    prep, devices, _ = prepare(binary, camera, marks, items=[item], clock=clock)
    moved = []
    devices.set_onboarding = lambda did, state: moved.append((did, state))
    prep.check()
    item["openipcIdentity"] = {"prepared": devices.prepared["c1"]}
    camera.release = OLD_RELEASE
    clock.now += 400
    prep.check()
    assert "c1" in devices.prepared and moved == [], "never off the home screen"
    assert prep.blockFor("c1")["state"] == "update" and prep.needs(item)


# --- «Оновити»: the same family with the camera's settings kept (no -n), the wipe only when they do not fit ---------
NO_ROOM = "The new firmware and the saved settings do not fit together. Nothing was written. Use -n to upgrade without the settings."


def make_reflash(tmp_path, camera):
    marks = registry(tmp_path)
    devices = Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    reflash = CameraReflash(
        devices,
        Passwords(),
        camera.shell,
        Acquisition(package(tmp_path)),
        marks,
        ssh_key=Key(),
        run_async=False,
        sleep=lambda s: None,
    )
    return reflash, marks


def test_an_update_keeps_the_cameras_settings(tmp_path):
    camera = Camera(release=OLD_RELEASE)
    reflash, marks = make_reflash(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    upgrades = [c for c in camera.ran if "sysupgrade --archive" in c]
    assert len(upgrades) == 1 and " -n" not in upgrades[0], "keys, host key, id, mark stay on the camera"
    assert not camera.flashing, "not noted as a wipe"
    assert reflash.stateFor("c1")["state"] == "done" and marks.pending_for("c1", [MAC])["token"], "found by its token"


def test_an_update_whose_settings_do_not_fit_wipes_once(tmp_path):
    camera = Camera(release=OLD_RELEASE)
    camera.upgrade_log = lambda: (
        None if any(" -n " in c for c in camera.ran if "sysupgrade --archive" in c) else NO_ROOM
    )
    reflash, _ = make_reflash(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    upgrades = [c for c in camera.ran if "sysupgrade --archive" in c]
    assert len(upgrades) == 2 and " -n" not in upgrades[0] and " -n " in upgrades[1]
    assert camera.flashing and reflash.stateFor("c1")["state"] == "done"


def test_an_update_refused_for_another_reason_is_not_retried(tmp_path):
    camera = Camera(release=OLD_RELEASE, upgrade_log="sysupgrade: error: firmware archive not found")
    reflash, marks = make_reflash(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert len([c for c in camera.ran if "sysupgrade --archive" in c]) == 1
    assert reflash.stateFor("c1")["state"] == "failed" and marks.pending_for("c1", [MAC]) == {}


def test_a_camera_back_from_an_update_with_its_mark_is_prepared_and_the_pending_flash_ends(tmp_path, binary):
    marks = registry(tmp_path)
    marks.add_pending("c1", [MAC], "network", token="00112233aabbccdd", host="192.168.1.10")
    camera = Camera(mark=marks.make([MAC]), camera_id="c1")  # settings kept: its own mark is there
    prep, devices, _ = prepare(binary, camera, marks)
    prep.check()
    assert devices.prepared["c1"]["flash"]["trust"] == "own" and marks.pending_for("c1", [MAC]) == {}


class OldCamera(Camera):
    """OpenIPC's sysupgrade v1.0.48 (the owner's second drone, 2026-12-16): no «split» firmware.bin, so the kernel
    and the root file system go as two files; /proc/mtd gives the partitions they must fit."""

    MTD = (
        'dev:    size   erasesize  name\nmtd0: 00040000 00010000 "boot"\nmtd1: 00010000 00010000 "env"\n'
        'mtd2: {kernel:08x} 00010000 "kernel"\nmtd3: {rootfs:08x} 00010000 "rootfs"\n'
        'mtd4: 005b0000 00010000 "rootfs_data"\n'
    )

    def __init__(self, kernel=0x200000, rootfs=0x800000, **kw):
        super().__init__(release=OFFICIAL_RELEASE, **kw)
        self.sizes = {"kernel": kernel, "rootfs": rootfs}

    def shell(self, host, user, password):
        session = super().shell(host, user, password)
        run, camera = session.run, self

        def old_run(command):
            if command == camera_reflash.OLD_SYSUPGRADE:
                camera.ran.append(command)
                return 0, "parts"
            if command == "cat /proc/mtd":
                camera.ran.append(command)
                return 0, OldCamera.MTD.format(**camera.sizes)
            return run(command)

        session.run = old_run
        return session


def _reflash(tmp_path, camera, marks):
    devices = Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    return CameraReflash(
        devices,
        Passwords(),
        camera.shell,
        Acquisition(package(tmp_path)),
        marks,
        ssh_key=Key(),
        run_async=False,
        sleep=lambda s: None,
    )


def test_an_older_sysupgrade_gets_the_kernel_and_the_file_system_apart(tmp_path):
    marks = registry(tmp_path)
    camera = OldCamera()
    reflash = _reflash(tmp_path, camera, marks)
    reflash.start("c1", ground=True)
    assert camera.files[camera_reflash.KERNEL_FILE] == b"K" * 1000
    assert camera.files[camera_reflash.ROOTFS_FILE] == b"R" * 2000
    assert PACKAGE not in camera.files
    upgrade = next(c for c in camera.ran if "sysupgrade --" in c)
    assert camera_reflash.UPGRADE_PARTS in upgrade and "--archive" not in upgrade
    assert reflash.stateFor("c1")["state"] == "done" and marks.pending_for("c1", [MAC])


def test_an_older_sysupgrade_camera_too_small_for_uhiles_is_not_touched(tmp_path):
    marks = registry(tmp_path)
    camera = OldCamera(kernel=512)
    reflash = _reflash(tmp_path, camera, marks)
    reflash.start("c1", ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and state["text"] == camera_reflash.TEXT["no-fit"]
    assert not camera.files and not any("sysupgrade --" in c for c in camera.ran)
    assert not marks.pending_for("c1") and not camera.env


def test_an_older_sysupgrade_that_aborts_and_reboots_did_not_flash(tmp_path):
    """v1.0.48 reboots the camera after «File … not found. Aborting.»: no «done» for that."""
    marks = registry(tmp_path)
    logs = iter(["Update kernel from /tmp/uImage.ssc30kq\nFile /tmp/uImage.ssc30kq not found. Aborting.\n", None])
    camera = Camera(release=OFFICIAL_RELEASE, upgrade_log=lambda: next(logs))
    reflash = _reflash(tmp_path, camera, marks)
    now = [0.0]
    reflash._clock = lambda: now[0]
    reflash._sleep = lambda s: now.__setitem__(0, now[0] + s)
    camera.upgrade_log = lambda: next(logs)
    original = camera.shell

    def shell(host, user, password):
        session = original(host, user, password)
        run = session.run

        def still_running(command):
            if "pidof sysupgrade" in command:
                log = camera.upgrade_log()
                if log is None:
                    raise ConnectionError("rebooted")
                return 0, log
            return run(command)

        session.run = still_running
        return session

    reflash._shell = shell
    reflash.start("c1", ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and "Aborting" in state["text"]
    assert not marks.pending_for("c1")
