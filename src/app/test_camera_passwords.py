"""A password of its own for every camera: set on the ground, never locking the station out."""

import json

import pytest
from PySide6.QtCore import QCoreApplication

import camera_setup
from camera_passwords import ALPHABET, PREFIX, CameraPasswords, change_command, new_password


class Vault:
    available = True

    def __init__(self):
        self.items = {}

    def put(self, key, value):
        assert key.startswith(PREFIX)
        self.items[key] = bytes(value)

    def get(self, key):
        return self.items.get(key)

    def delete(self, key):
        self.items.pop(key, None)


class Camera:
    """The camera's SSH: one root password; a change may be cut off before it is checked."""

    def __init__(self, password="12345"):
        self.password = password
        self.commands = []
        self.fail_change = False

    def shell(self, host, user, password):
        camera = self

        class Session:
            def __enter__(self):
                if host.endswith(".250"):
                    raise camera_setup.SetupError("unreachable")
                if user != "root" or password != camera.password:
                    raise camera_setup.SetupError("no-access")
                return self

            def __exit__(self, *a):
                return False

            def run(self, command):
                camera.commands.append(command)
                if "chpasswd" in command:
                    if camera.fail_change:
                        return 1, ""
                    camera.password = command.split("'")[3]
                return 0, ""

        return Session()


class Devices:
    def __init__(self, items):
        self.items = items

    @property
    def homeItems(self):
        return [x for x in self.items if not x.get("archived")]


class Connections:
    def __init__(self, hosts):
        self.hosts = hosts

    def control_host(self, device_id):
        return self.hosts.get(device_id, "")

    def _host(self, device_id, kind):
        return "fd00::1" if kind == "cloud" and device_id == "c1" else ""


APP = QCoreApplication.instance() or QCoreApplication([])
HOST = "192.168.1.10"


def make(camera):
    vault = Vault()
    devices = Devices([{"id": "c1", "host": HOST}, {"id": "c2", "host": "192.168.1.11"}])
    changes = []
    runtime = CameraPasswords(vault, devices, Connections({"c1": HOST}), camera.shell, on_change=changes.append)
    return runtime, vault, changes


def record(vault, key="c1"):
    raw = vault.get(PREFIX + key)
    return json.loads(raw) if raw else {}


def station(vault):
    return [g["p"] for g in record(vault, "station").get("gens", [])]


def test_one_password_for_every_camera_and_only_it_once_set():
    # Owner, 2026-12-06: option «Б» — one strong password for all of the owner's cameras.
    camera, other = Camera(), Camera()
    runtime, vault, changes = make(camera)
    assert runtime.logins(HOST) == [("root", "12345")]

    assert runtime.ensure_now("c1", HOST)
    APP.processEvents()
    shared = station(vault)[-1]
    assert camera.password == shared and len(shared) == 20 and changes == ["c1"]
    assert record(vault) == {"on": shared, "at": record(vault)["at"]}, "the camera's note: which one it has"
    assert runtime.logins(HOST) == [("root", shared)], "no factory password tried any more"
    assert runtime.logins("fd00::1") == [("root", shared)], "the ZeroTier address is the same camera"
    assert runtime.first_login(HOST) == ("root", shared)

    runtime._shell = other.shell
    assert runtime.ensure_now("c2", "192.168.1.11")
    assert other.password == shared and station(vault) == [shared], "the same password on the second camera"
    camera.commands.clear()
    runtime._shell = camera.shell
    assert runtime.ensure_now("c1", HOST)
    assert not any("chpasswd" in c for c in camera.commands), "set once"
    assert runtime.export()["cameras"] == {"c1": shared, "c2": shared} and runtime.count == 2


def test_the_password_is_stored_before_any_camera_is_changed_and_a_failed_change_keeps_the_old_login():
    camera = Camera()
    camera.fail_change = True
    runtime, vault, changes = make(camera)
    assert not runtime.ensure_now("c1", HOST)
    assert camera.password == "12345" and changes == [] and record(vault) == {}
    shared = station(vault)[-1]
    assert runtime.logins(HOST) == [("root", shared), ("root", "12345")]
    camera.fail_change = False
    assert runtime.ensure_now("c1", HOST) and camera.password == shared, "the same password tried again"


def test_lost_a_new_password_and_cameras_that_missed_it_are_known_and_changed_when_they_answer():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.ensure_now("c1", HOST)
    old = station(vault)[-1]
    assert runtime.own_state("c1", HOST) == "ok"
    assert runtime.new_station_password()
    new = station(vault)[-1]
    assert new != old and station(vault) == [old, new]
    assert runtime.own_state("c1", HOST) == "stale"
    assert runtime.logins(HOST) == [("root", old), ("root", new)], "the old one still logs in"
    assert runtime.ensure_now("c1", HOST)
    assert camera.password == new and runtime.own_state("c1", HOST) == "ok"
    camera.password = "12345"  # reflashed
    assert runtime.own_state("c1", HOST) == "refused"
    assert runtime.own_state("c1", "192.168.1.250") == "unreachable"


def test_in_a_group_the_groups_password_is_used_and_the_stations_kept_as_a_login():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.ensure_now("c1", HOST)
    mine = station(vault)[-1]
    network = []
    runtime._group_network = lambda: network[0] if network else ""
    assert not runtime.set_group("", [{"p": "Grp2345678", "at": 1}])
    assert runtime.set_group("8056c2e21c000001", [{"p": "Grp2345678", "at": 1}, {"p": "bad pass;", "at": 2}])
    assert runtime.current() == mine, "outside that group the station's own"
    network.append("8056c2e21c000001")
    assert runtime.current() == "Grp2345678" and runtime.own_state("c1", HOST) == "stale"
    assert runtime.ensure_now("c1", HOST) and camera.password == "Grp2345678"
    assert runtime.logins(HOST) == [("root", "Grp2345678"), ("root", mine)]
    assert not runtime.set_group("8056c2e21c000001", [{"p": "Grp2345678", "at": 1}]), "nothing new"


def test_a_copy_adds_passwords_as_older_ones_and_restore_of_a_lost_camera_drops_its_note():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.ensure_now("c1", HOST)
    shared = station(vault)[-1]
    copy = {"station": [{"p": "Wxder2345", "at": 1}, {"p": "bad;", "at": 2}], "cameras": {"c2": "Wther2345", "c1": "x"}}
    assert runtime.restore(copy) == 2
    assert station(vault) == ["Wxder2345", shared], "older ones only: the current one stays"
    assert record(vault, "c2")["on"] == "Wther2345" and record(vault)["on"] == shared
    assert runtime.restore(copy) == 0
    runtime.rotate("c1")
    assert record(vault) == {} and runtime.logins(HOST)[0] == ("root", shared)


def test_passwords_are_safe_in_a_shell():
    password = new_password()
    assert all(c in ALPHABET for c in password)
    assert f"'{password}'" in change_command(password)
    with pytest.raises(ValueError):
        change_command("a'; reboot")


def test_without_credential_manager_nothing_changes():
    camera = Camera()
    runtime, vault, _ = make(camera)
    vault.available = False
    assert not runtime.ensure_now("c1", HOST)
    assert camera.password == "12345" and runtime.logins(HOST) == [("root", "12345")]


def test_a_camera_deleted_from_the_archive_leaves_only_its_note_behind():
    runtime, vault, _ = make(Camera())
    runtime.ensure_now("c1", HOST)
    runtime.forget("c1")
    runtime.forget("station")
    assert record(vault) == {} and station(vault), "the shared password stays"


def test_a_new_camera_s_first_setup_password_is_the_shared_one_stored_before_it_is_shown():
    """Official OpenIPC 2026-12+: no factory password; a person types the station's password on the camera's page."""
    camera = Camera()
    runtime, vault, _ = make(camera)
    first = runtime.claim_password("c1")
    assert len(first) == 20 and station(vault) == [first]
    assert runtime.claim_password("c2") == first, "one password for every camera"
    assert runtime.logins(HOST)[0] == ("root", first)
    camera.password = first  # the person saved it on the camera's page
    assert runtime.ensure_now("c1", HOST)
    assert record(vault)["on"] == first and not any("chpasswd" in c for c in camera.commands)


def test_the_station_key_comes_first_only_for_a_camera_with_our_firmware():
    import station_ssh_key

    runtime, _vault, _ = make(Camera())
    assert all(not isinstance(p, station_ssh_key.KeyLogin) for _, p in runtime.logins(HOST))

    class KeyStore:
        available, data = True, {}

        def get(self, key):
            return self.data.get(key)

        def put(self, key, value):
            self.data[key] = bytes(value)

    runtime.ssh_key = station_ssh_key.StationSshKey(KeyStore())
    assert isinstance(runtime.logins(HOST)[-1][1], station_ssh_key.KeyLogin)
    assert isinstance(runtime.with_factory(HOST)[-1][1], station_ssh_key.KeyLogin)
    runtime._devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    assert isinstance(runtime.logins(HOST)[0][1], station_ssh_key.KeyLogin)
    assert isinstance(runtime.with_factory(HOST)[0][1], station_ssh_key.KeyLogin)
    # Our firmware takes the key only: no password is ever tried there (each refused try costs the camera).
    assert len(runtime.logins(HOST)) == 1 and len(runtime.with_factory(HOST)) == 1
    assert isinstance(runtime.first_login(HOST)[1], station_ssh_key.KeyLogin), "the Starlink/FC/agent shell too"
    runtime.ssh_key = None
    assert runtime.logins(HOST) == [] and runtime.first_login(HOST) is None, "no key: nothing tried at all"


def test_a_camera_the_search_recognised_as_uhiles_takes_only_the_key_even_without_prepared():
    """Owner's camera after «Оновити» 2026-12-10: the search saw the new Uhiles build and dropped «prepared»; the station
    then tried passwords (and the refind only passwords) on a key-only camera: 22 refused logins, never found."""
    import station_ssh_key

    class KeyStore:
        available, data = True, {}

        def get(self, key):
            return self.data.get(key)

        def put(self, key, value):
            self.data[key] = bytes(value)

    runtime, _vault, _ = make(Camera())
    runtime.ssh_key = station_ssh_key.StationSshKey(KeyStore())
    runtime._devices.items[0]["openipcIdentity"] = {"firmware": "Uhiles 0.2.16"}  # no «prepared»
    assert runtime.key_only("c1") and not runtime.key_only("c2")
    for logins in (runtime.logins(HOST), runtime.with_factory(HOST), runtime.refind_logins("c1")):
        assert len(logins) == 1 and isinstance(logins[0][1], station_ssh_key.KeyLogin)
    # The refind goes by the record: an address no record has yet still gets the key only.
    assert runtime.device_for("192.168.1.77") == ""
    assert [type(p) for _, p in runtime.refind_logins("c1")] == [station_ssh_key.KeyLogin]
    # Another firmware's camera keeps its passwords (the key last).
    others = runtime.refind_logins("c2")
    assert isinstance(others[-1][1], station_ssh_key.KeyLogin) and len(others) > 1


def test_the_owners_own_password_goes_on_every_camera_and_no_copy_is_asked():
    # Owner, 2026-12-07: one password of his own for all cameras for now (typed in «Акаунт», never in the code).
    camera = Camera()
    runtime, vault, changes = make(camera)
    runtime.ensure_now("c1", HOST)
    random_one = station(vault)[-1]
    told = []
    runtime.on_own = told.append
    assert runtime.setOwnPassword("short1") != "" and not runtime.ownPassword
    assert runtime.setOwnPassword("with space1") != ""
    assert runtime.setOwnPassword("Owner01234") == "" and runtime.ownPassword and told == ["Owner01234"]
    assert runtime.current() == "Owner01234" and runtime.own_state("c1", HOST) == "stale", "changed at its next check"
    assert runtime.ensure_now("c1", HOST) and camera.password == "Owner01234"
    assert runtime.logins(HOST)[0] == ("root", "Owner01234") and ("root", random_one) in runtime.logins(HOST)
    assert runtime.new_station_password() and runtime.current() == "Owner01234", "«Втрачено» keeps the owner's"
    runtime.may_set_own = lambda: False
    assert "власник групи" in runtime.setOwnPassword("Other01234") and runtime.current() == "Owner01234"


def test_a_password_the_person_knows_logs_in_once_and_the_camera_then_gets_the_station_s():
    # Owner, 2026-12-07 («б»): the typed password is only for logging in; «Підготовка» puts the station's on it.
    camera = Camera("my pass!7")
    runtime, vault, changes = make(camera)
    assert runtime.try_login("c1", HOST, "wrong") == "refused" and "login" not in record(vault)
    assert runtime.try_login("c1", "192.168.1.250", "my pass!7") == "unreachable"
    assert runtime.try_login("c1", HOST, "my pass!7") == "ok" and record(vault)["login"] == "my pass!7"
    assert ("root", "my pass!7") in runtime.logins(HOST)
    assert runtime.ensure_now("c1", HOST)
    assert camera.password == station(vault)[-1] and "login" not in record(vault), "used once, then forgotten"


def test_the_account_window_counts_the_cameras_with_the_current_password():
    camera = Camera()
    runtime, vault, _ = make(camera)
    assert runtime.coverage == {"on": 0, "total": 2, "keyOnly": 0}
    assert runtime.ensure_now("c1", HOST)
    APP.processEvents()
    assert runtime.coverage == {"on": 1, "total": 2, "keyOnly": 0}, "c2 gets it at its next check"
    runtime._devices.items.append({"id": "old", "archived": 1})
    assert runtime.coverage["total"] == 2, "an archived camera is not counted"
