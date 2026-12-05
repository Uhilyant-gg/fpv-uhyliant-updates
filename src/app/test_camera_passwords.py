"""A password of its own for every camera: set on the ground, never locking the station out."""

import json

import pytest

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


def make(camera, **kw):
    vault = Vault()
    devices = Devices([{"id": "c1", "host": "192.168.1.10"}, {"id": "c2", "host": "192.168.1.11"}])
    changes = []
    kw.setdefault("may_change", lambda: True)
    runtime = CameraPasswords(
        vault,
        devices,
        Connections({"c1": "192.168.1.10"}),
        camera.shell,
        on_change=changes.append,
        run_async=False,
        timer=False,
        **kw,
    )
    return runtime, vault, changes


def record(vault, device_id="c1"):
    raw = vault.get(PREFIX + device_id)
    return json.loads(raw) if raw else {}


def test_the_station_sets_a_password_of_its_own_and_logs_in_with_it():
    camera = Camera()
    runtime, vault, changes = make(camera)
    assert runtime.logins("192.168.1.10") == [("root", "12345")]

    runtime.check()

    new = record(vault)["current"]
    assert camera.password == new and new != "12345" and len(new) == 20
    assert "pending" not in record(vault) and changes == ["c1"]
    assert runtime.logins("192.168.1.10")[0] == ("root", new)
    assert runtime.logins("fd00::1")[0] == ("root", new), "the ZeroTier address is the same camera"
    assert runtime.first_login("192.168.1.10") == ("root", new)
    assert runtime.logins("192.168.1.99") == [("root", "12345")], "another camera never gets this password"
    assert runtime.export() == {"c1": new}
    camera.commands.clear()
    runtime.check()
    assert not camera.commands, "set once"


def test_a_failed_change_keeps_the_old_login_and_the_pending_password():
    camera = Camera()
    camera.fail_change = True
    runtime, vault, changes = make(camera)
    runtime.check()
    assert camera.password == "12345" and changes == []
    pending = record(vault)["pending"]
    assert runtime.logins("192.168.1.10") == [("root", pending), ("root", "12345")]
    assert runtime.first_login("192.168.1.10") == ("root", "12345")

    camera.fail_change = False
    runtime.check()
    assert camera.password == pending == record(vault)["current"], "the same new password is tried again"


def test_a_change_cut_off_before_its_check_is_found_working():
    camera = Camera()
    runtime, vault, _ = make(camera)
    vault.put(PREFIX + "c1", json.dumps({"pending": "abcDEF234"}).encode())
    camera.password = "abcDEF234"
    runtime.check()
    assert record(vault) == {"current": "abcDEF234", "changedAt": record(vault)["changedAt"]}
    assert not any("chpasswd" in c for c in camera.commands)


@pytest.mark.parametrize("kw", [{"may_change": lambda: False}, {"in_group": lambda device_id: True}])
def test_not_in_the_air_and_not_in_a_group(kw):
    camera = Camera()
    runtime, vault, _ = make(camera, **kw)
    runtime.check()
    assert camera.password == "12345" and record(vault) == {}


def test_a_copy_adds_passwords_beside_the_own_ones_and_rotate_gives_a_new_one():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.check()
    current = record(vault)["current"]
    assert runtime.restore({"c1": "Wxder2345", "c2": "Wther2345", "c3": "bad pass;"}) == 2
    assert record(vault)["current"] == current and record(vault)["previous"] == "Wxder2345"
    assert record(vault, "c2")["current"] == "Wther2345"
    assert runtime.restore({"c1": current}) == 0

    runtime.rotate("c1")
    assert record(vault) == {"previous": current}
    runtime.check()
    assert record(vault)["current"] not in (current, "Wxder2345") and camera.password == record(vault)["current"]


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
    runtime.check()
    assert camera.password == "12345" and runtime.logins("192.168.1.10") == [("root", "12345")]


def test_preparation_sets_it_now_and_a_reflashed_camera_gets_a_new_one():
    camera = Camera()
    runtime, vault, _ = make(camera)
    assert runtime.ensure_now("c2", "192.168.1.11"), "a camera still being prepared (not on the home screen)"
    first = record(vault, "c2")["current"]
    assert camera.password == first
    assert runtime.ensure_now("c2", "192.168.1.11") and record(vault, "c2")["current"] == first, "works: kept"

    camera.password = "12345"  # reflashed: the factory password again
    assert runtime.ensure_now("c2", "192.168.1.11")
    assert record(vault, "c2")["current"] not in (first, "12345") and camera.password == record(vault, "c2")["current"]
