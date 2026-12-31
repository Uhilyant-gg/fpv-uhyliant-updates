"""A hidden password of its own for every camera (owner 2026-12-21): set on the ground, never locking the station out."""

import json
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication

import camera_setup
from camera_passwords import ALPHABET, PREFIX, CameraPasswords, change_command, merge_gens, new_password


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


def gens(vault, key="c1"):
    return [g["p"] for g in record(vault, key).get("gens", [])]


def test_every_camera_gets_its_own_password_and_only_it_once_set():
    # Owner, 2026-12-21: a separate hidden random password per camera (was one for all).
    camera, other = Camera(), Camera()
    runtime, vault, changes = make(camera)
    assert runtime.logins(HOST) == [("root", "12345")]

    assert runtime.ensure_now("c1", HOST)
    APP.processEvents()
    first = gens(vault)[-1]
    assert camera.password == first and len(first) == 20 and changes == ["c1"]
    assert record(vault)["on"] == first, "the camera's note: which one it has"
    assert runtime.logins(HOST) == [("root", first)], "no factory password tried any more"
    assert runtime.logins("fd00::1") == [("root", first)], "the tunnel address is the same camera"
    assert runtime.first_login(HOST) == ("root", first)
    assert station(vault) == [], "no shared password is made"

    runtime._shell = other.shell
    assert runtime.ensure_now("c2", "192.168.1.11")
    second = gens(vault, "c2")[-1]
    assert other.password == second != first, "two cameras, two different passwords"
    camera.commands.clear()
    runtime._shell = camera.shell
    assert runtime.ensure_now("c1", HOST)
    assert not any("chpasswd" in c for c in camera.commands), "set once"
    assert set(runtime.export()["cameras"]) == {"c1", "c2"} and runtime.count == 2


def test_the_password_is_stored_before_any_camera_is_changed_and_a_failed_change_keeps_the_old_login():
    camera = Camera()
    camera.fail_change = True
    runtime, vault, changes = make(camera)
    assert not runtime.ensure_now("c1", HOST)
    assert camera.password == "12345" and changes == [] and "on" not in record(vault)
    own = gens(vault)[-1]
    assert runtime.logins(HOST) == [("root", own), ("root", "12345")]
    camera.fail_change = False
    assert runtime.ensure_now("c1", HOST) and camera.password == own, "the same password tried again"


def test_a_camera_on_the_old_shared_password_gets_its_own_on_the_ground():
    camera = Camera("Shared2345678")
    runtime, vault, _ = make(camera)
    vault.put(PREFIX + "station", json.dumps({"gens": [{"p": "Shared2345678", "at": 1}]}).encode())
    vault.put(PREFIX + "c1", json.dumps({"on": "Shared2345678", "at": 1}).encode())
    assert runtime.own_state("c1", HOST) == "stale", "an older password: its own one now"
    assert runtime.ensure_now("c1", HOST)
    assert camera.password == gens(vault)[-1] != "Shared2345678"
    assert ("root", "Shared2345678") in runtime.logins(HOST), "the old one stays a login"
    assert runtime.own_state("c1", HOST) == "ok"


def test_lost_only_that_camera_gets_a_new_password_and_it_is_changed_on_the_ground():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.ensure_now("c1", HOST)
    runtime._shell = Camera().shell
    runtime.ensure_now("c2", "192.168.1.11")
    runtime._shell = camera.shell
    old, other = gens(vault)[-1], gens(vault, "c2")
    assert runtime.rotate_camera("c1")
    new = gens(vault)[-1]
    assert new != old and gens(vault) == [old, new] and gens(vault, "c2") == other, "the others keep theirs"
    assert runtime.own_state("c1", HOST) == "stale"
    assert runtime.logins(HOST)[:2] == [("root", old), ("root", new)], "the old one still logs in"
    assert runtime.ensure_now("c1", HOST)
    assert camera.password == new and runtime.own_state("c1", HOST) == "ok"
    camera.password = "12345"  # reflashed
    assert runtime.own_state("c1", HOST) == "refused"
    assert runtime.own_state("c1", "192.168.1.250") == "unreachable"


def test_log_out_others_gives_every_camera_a_new_one_and_the_group_server_too():
    runtime, vault, _ = make(Camera())
    runtime.ensure_now("c1", HOST)
    asked = []
    runtime.group_rotate = lambda device_id: asked.append(device_id) or True
    before = gens(vault)
    assert runtime.rotate_all() and asked == [], "outside a group: this PC only"
    assert len(gens(vault)) == 2 and gens(vault)[0] == before[0] and len(gens(vault, "c2")) == 1
    runtime._group_network = lambda: "8056c2e21c000001"
    assert runtime.rotate_all() and asked == [""], "in a group: the group's server makes the group cameras' ones"
    assert runtime.rotate_camera("c2") and asked == ["", "c2"]


def test_in_a_group_the_groups_password_for_the_camera_is_used_and_this_pcs_kept_as_a_login():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.ensure_now("c1", HOST)
    mine = gens(vault)[-1]
    network = []
    runtime._group_network = lambda: network[0] if network else ""
    body = {"gens": [{"p": "OldShared2345", "at": 1}], "cameras": {"c1": [{"p": "Grp2345678", "at": 5}], "x;": []}}
    assert not runtime.set_group("", body)
    assert runtime.set_group("8056c2e21c000001", body)
    assert runtime.target("c1") == mine, "outside that group this PC's own"
    network.append("8056c2e21c000001")
    assert runtime.target("c1") == "Grp2345678" and runtime.own_state("c1", HOST) == "stale"
    assert runtime.ensure_now("c1", HOST) and camera.password == "Grp2345678"
    assert runtime.logins(HOST)[:3] == [("root", "Grp2345678"), ("root", mine), ("root", "OldShared2345")]
    assert not runtime.set_group("8056c2e21c000001", body), "nothing new"
    # c2 has none in the group yet: proposed (the server keeps the first one it hears).
    assert runtime.group_proposals() == {}
    runtime.target("c2")
    assert list(runtime.group_proposals()) == ["c2"]
    # An older group server sends its gens list only.
    assert runtime.set_group("8056c2e21c000001", [{"p": "OldShared9999", "at": 2}])
    assert ("root", "OldShared9999") in runtime.logins(HOST)


def test_a_copy_adds_passwords_and_restore_of_a_lost_camera_gives_it_a_new_one():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.ensure_now("c1", HOST)
    own = gens(vault)[-1]
    copy = {
        "station": [{"p": "Wxder2345", "at": 1}, {"p": "bad;", "at": 2}],
        "cameras": {"c2": "Wther2345", "c1": {"gens": [{"p": "Older2345", "at": 0}], "on": "x"}},
    }
    assert runtime.restore(copy) == 3
    assert station(vault) == ["Wxder2345"]
    assert record(vault, "c2")["on"] == "Wther2345", "a copy made before 2026-12-21"
    assert gens(vault) == ["Older2345", own] and record(vault)["on"] == own, "older ones only: its own stays newest"
    assert runtime.restore(copy) == 0
    runtime.rotate("c1")
    assert gens(vault)[-1] != own and record(vault)["on"] == own, "a new one, put on it at its next check"


def test_another_pc_of_the_account_opens_every_camera_with_no_question():
    camera, other = Camera(), Camera()
    one, vault_one, _ = make(camera)
    one.ensure_now("c1", HOST)
    one._shell = other.shell
    one.ensure_now("c2", "192.168.1.11")
    items = one.cloud_items(["c1", "c2"])
    assert set(items) == {"secret:camera-on:c1", "secret:camera-on:c2"}
    two, vault_two, _ = make(Camera())
    for key, value in items.items():
        assert two.cloud_apply(key, value)
    two._shell = camera.shell
    assert two.logins(HOST)[0] == ("root", camera.password) and two.own_state("c1", HOST) == "ok"
    two._shell = other.shell
    assert two.logins("192.168.1.11")[0] == ("root", other.password)
    # Both PCs add one at once: each keeps both and they agree on the newest.
    one.rotate_camera("c1")
    two.rotate_camera("c1")
    a, b = one.cloud_items(["c1"]), two.cloud_items(["c1"])
    one.cloud_apply("secret:camera-on:c1", b["secret:camera-on:c1"])
    two.cloud_apply("secret:camera-on:c1", a["secret:camera-on:c1"])
    assert gens(vault_one) == gens(vault_two) and len(gens(vault_one)) == 3
    assert one.target("c1") == two.target("c1")
    assert not two.cloud_apply("secret:camera-on:bad id", {"gens": []})


def test_merge_keeps_every_password_once_oldest_first():
    assert merge_gens([{"p": "Aaaaaaaa1", "at": 2}], [{"p": "Bbbbbbbb1", "at": 1}, {"p": "Aaaaaaaa1", "at": 2}]) == [
        {"p": "Bbbbbbbb1", "at": 1},
        {"p": "Aaaaaaaa1", "at": 2},
    ]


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
    assert not runtime.ensure_now("c1", HOST) and not runtime.rotate_camera("c1") and not runtime.rotate_all()
    assert camera.password == "12345" and runtime.logins(HOST) == [("root", "12345")]


def test_a_camera_deleted_from_the_archive_takes_its_passwords_with_it():
    runtime, vault, _ = make(Camera())
    runtime.ensure_now("c1", HOST)
    runtime.forget("c1")
    runtime.forget("station")
    assert record(vault) == {}


def test_a_new_camera_s_first_setup_password_is_its_own_stored_before_it_is_shown():
    """Official OpenIPC 2026-12+: no factory password; a person types the camera's password once on its page."""
    camera = Camera()
    runtime, vault, _ = make(camera)
    first = runtime.claim_password("c1")
    assert len(first) == 20 and gens(vault) == [first]
    assert runtime.claim_password("c2") != first, "one password per camera"
    assert runtime.claim_password("c1") == first
    assert runtime.logins(HOST)[0] == ("root", first)
    camera.password = first  # the person saved it on the camera's page
    assert runtime.ensure_now("c1", HOST)
    assert record(vault)["on"] == first and not any("chpasswd" in c for c in camera.commands)


def test_back_to_stock_firmware_drops_the_note_and_keeps_the_logins():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.ensure_now("c1", HOST)
    own = gens(vault)[-1]
    runtime.flashed_stock("c1")
    assert "on" not in record(vault) and gens(vault) == [own]
    assert ("root", "12345") in runtime.logins(HOST), "the factory login is tried again"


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
    # a camera that holds the group's station lists knows this PC by its OWN key (it may have dropped the account's)
    runtime.pc_key = station_ssh_key.StationSshKey(KeyStore(), station_ssh_key.PC_KEY_NAME)
    account = runtime.first_login(HOST)[1]
    runtime._devices.items[0]["openipcIdentity"]["prepared"]["peers"] = {"state": "ok"}
    own = runtime.first_login(HOST)[1]
    blob = lambda login: login.pkey.get_base64()  # noqa: E731
    assert isinstance(own, station_ssh_key.KeyLogin) and blob(own) != blob(account)
    assert blob(own) == station_ssh_key.key_blob(runtime.pc_key.public_line())
    order = lambda: [blob(login) for _, login in runtime.logins(HOST)]  # noqa: E731
    assert order() == [blob(own), blob(account)], "station lists: this PC's own key first, the account's after it"
    assert [blob(x) for _, x in runtime.refind_logins("c1", key_only=True)] == order()
    del runtime._devices.items[0]["openipcIdentity"]["prepared"]["peers"]
    assert order() == [blob(account), blob(own)], "a camera without station lists knows only the account's key"
    runtime.pc_key = None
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


def test_a_password_the_person_knows_logs_in_once_and_the_camera_then_gets_its_own():
    # Owner, 2026-12-07 («б»): the typed password is only for logging in; «Підготовка» puts the camera's own on it.
    camera = Camera("my pass!7")
    runtime, vault, changes = make(camera)
    assert runtime.try_login("c1", HOST, "wrong") == "refused" and "login" not in record(vault)
    assert runtime.try_login("c1", "192.168.1.250", "my pass!7") == "unreachable"
    assert runtime.try_login("c1", HOST, "my pass!7") == "ok" and record(vault)["login"] == "my pass!7"
    assert ("root", "my pass!7") in runtime.logins(HOST)
    assert runtime.ensure_now("c1", HOST)
    assert camera.password == gens(vault)[-1] and "login" not in record(vault), "used once, then forgotten"


def test_the_account_window_counts_the_cameras_with_their_own_password():
    camera = Camera()
    runtime, vault, _ = make(camera)
    assert runtime.coverage == {"on": 0, "total": 2, "keyOnly": 0}
    assert runtime.ensure_now("c1", HOST)
    APP.processEvents()
    assert runtime.coverage == {"on": 1, "total": 2, "keyOnly": 0}, "c2 gets its own at its next check"
    runtime._devices.items.append({"id": "old", "archived": 1})
    assert runtime.coverage["total"] == 2, "an archived camera is not counted"
    assert not hasattr(runtime, "setOwnPassword"), "nobody sets a camera password by hand (owner 2026-12-21)"


def test_a_new_password_made_within_the_same_second_is_still_the_newest():
    runtime, vault, _ = make(Camera())
    runtime._clock = lambda: 1000
    for _ in range(5):
        first = runtime.target("c1")
        assert runtime.rotate_camera("c1")
        assert runtime.target("c1") != first and gens(vault)[-1] == runtime.target("c1")


def test_a_password_just_put_on_the_camera_is_tried_at_once_despite_its_earlier_refusal(monkeypatch):
    """Virtual camera e2e 2026-12-21: the new password was refused a moment before the change, and the refusal pause
    (camera_setup, 15 s) made the check right after the change fail."""
    mark = camera_setup._login_mark(HOST, "root", "NewPass2345")
    camera_setup._note_refused(mark)
    assert camera_setup._refused_recently(mark)
    camera_setup.forget_refused(HOST, "root", "NewPass2345")
    assert not camera_setup._refused_recently(mark)
    camera_setup.forget_refusals()
    forgotten = []
    monkeypatch.setattr(camera_setup, "forget_refused", lambda *a: forgotten.append(a))
    camera = Camera()
    runtime, vault, _ = make(camera)
    assert runtime.ensure_now("c1", HOST) and forgotten == [(HOST, "root", gens(vault)[-1])]


def test_one_refused_station_key_does_not_stop_the_next_one(monkeypatch, tmp_path):
    """Trial 2.1.54 on the owner's camera, 2026-12-26: the PC's own key was refused, the pause then counted for EVERY key,
    the account's was never tried: «Камера не відповідає на своїй адресі» and no flight, with the camera on."""
    import paramiko
    import station_ssh_key

    tried = []

    class Client:
        def __init__(self):
            self.keys = paramiko.HostKeys()

        def get_host_keys(self):
            return self.keys

        def set_missing_host_key_policy(self, policy):
            pass

        def connect(self, host, pkey=None, **_):
            tried.append(pkey.get_base64() if pkey is not None else "password")
            if tried[-1] != taken:
                raise paramiko.AuthenticationException()

        def save_host_keys(self, path):
            pass

        def get_transport(self):
            return None

        def close(self):
            pass

    class KeyStore:
        available = True

        def __init__(self):
            self.data = {}

        def get(self, key):
            return self.data.get(key)

        def put(self, key, value):
            self.data[key] = bytes(value)

    store = KeyStore()
    pc = station_ssh_key.StationSshKey(store, station_ssh_key.PC_KEY_NAME).login()
    account = station_ssh_key.StationSshKey(store).login()
    taken = account.pkey.get_base64()
    monkeypatch.setattr(paramiko, "SSHClient", Client)
    monkeypatch.setattr(camera_setup, "HOST_PINS", None)
    monkeypatch.setattr(camera_setup, "sleep", lambda _s: None)
    monkeypatch.setattr(camera_setup.camera_pace, "needs_look", lambda _host: False)

    def login():
        return camera_setup.with_camera(
            HOST,
            [("root", pc), ("root", account)],
            lambda h, u, p: camera_setup.CameraShell(h, u, p, tmp_path / "known"),
            lambda _session: {"state": "done"},
        )

    assert login()["state"] == "done" and tried == [pc.pkey.get_base64(), taken]
    assert login()["state"] == "done" and tried[2:] == [taken], "the refused key itself keeps its pause"
    # The key the camera took is offered first from now on, also when the refused one's pause is over.
    camera_setup._refused.clear()
    assert login()["state"] == "done" and tried[3:] == [taken]
    runtime, _vault, _ = make(Camera())
    runtime.pc_key = SimpleNamespace(login=lambda: pc)
    runtime.ssh_key = SimpleNamespace(login=lambda: account)
    runtime._devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True, "peers": {"state": "ok"}}}
    assert runtime.first_login(HOST)[1] is account, "a login with one try uses the key that worked"
    camera_setup.forget_refusals()
    assert runtime.first_login(HOST)[1] is pc

    # The tools that open one shell (the controls among them) go on to the next key by themselves.
    (user, secret), *others = runtime.shell_logins(HOST)
    assert secret is pc
    before = len(tried)
    with camera_setup.CameraShell(HOST, user, secret, tmp_path / "known", other_logins=others) as opened:
        assert opened.password is account
    assert tried[before:] == [pc.pkey.get_base64(), taken]

    # In a worker thread many old keys do not add up to a long wait (review: ten keys were 55 s), and another
    # round after them still waits its turn.
    waits = []
    monkeypatch.setattr(camera_setup, "sleep", waits.append)
    keys = [station_ssh_key.StationSshKey(KeyStore()).login() for _ in range(9)]

    def rounds():
        for _ in range(2):
            camera_setup.with_camera(
                HOST,
                [("root", k) for k in (keys if _ == 0 else [pc])],
                lambda h, u, p: camera_setup.CameraShell(h, u, p, tmp_path / "known"),
                lambda _session: {"state": "done"},
            )
            if _ == 0:
                assert waits == []

    failures = []

    def guarded():
        try:
            rounds()
        except AssertionError as error:
            failures.append(error)

    camera_setup.forget_refusals()  # the refused key's own pause from the step above is not what is measured here
    before = len(tried)
    thread = threading.Thread(target=guarded)
    thread.start()
    thread.join(20)
    assert not failures and len(tried) - before == 10 and len(waits) == 1 and waits[0] <= 1.0

    # The inspector's own loop is such a round too; passwords after a refused key wait their turn as before.
    import camera_inspect

    def shell(h, u, p):
        return camera_setup.CameraShell(h, u, p, tmp_path / "known")

    for logins, expected in ([("root", k) for k in keys], 0), ([("root", pc), ("root", "aaa"), ("root", "bbb")], 2):
        camera_setup.forget_refusals()
        waits.clear()
        before = len(tried)
        pool = camera_inspect.InspectorPool(lambda _host, logins=logins: logins, shell)
        thread = threading.Thread(target=pool.inspect, args=(HOST,))
        thread.start()
        thread.join(20)
        assert len(tried) - before == len(logins) and len(waits) == expected, waits


def test_the_cameras_cloud_pass_is_kept_with_its_password_and_goes_to_every_pc_of_the_account():
    """Plan «акаунти і групи», step 4: the camera's own pass to the cloud (camera_pass)."""
    import camera_pass

    one, vault_one, _ = make(Camera())
    assert one.cloud_pass("c1", create=False) == {}
    first = one.cloud_pass("c1")
    assert camera_pass.valid(first["current"]) and first["previous"] == []
    assert one.cloud_pass("c1") == first, "made once"
    # every change of the camera's password makes a new pass; the old one stays «previous» (the camera still has it)
    one.rotate_camera("c1")
    second = one.cloud_pass("c1")
    assert second["current"] != first["current"] and second["previous"] == [first["current"]]
    assert one.cloud_pass("c2", create=False) == {}, "only cameras that had one"
    # another PC of the account: the same pass, and the newer one wins on both
    two, _, _ = make(Camera())
    items = one.cloud_items(["c1"])
    assert items["secret:camera-on:c1"]["pass"] == second["current"]
    assert two.cloud_apply("secret:camera-on:c1", items["secret:camera-on:c1"])
    assert two.cloud_pass("c1") == second
    one._clock = lambda: 2_000_000_000
    one.rotate_camera("c1")
    two.cloud_apply("secret:camera-on:c1", one.cloud_items(["c1"])["secret:camera-on:c1"])
    one.cloud_apply("secret:camera-on:c1", two.cloud_items(["c1"])["secret:camera-on:c1"])
    assert one.cloud_pass("c1") == two.cloud_pass("c1")
    assert two.cloud_pass("c1")["previous"][-2:] == [first["current"], second["current"]]


# --- trial 2.1.54-rc1, faults 1 and 10: the tools that open one shell (Starlink, temperature…) offered a password to a
# camera that takes the station's key only, for as long as its address belonged to no record ---------------------------
LAN, TUNNEL = "192.168.1.10", "10.47.1.1"


def key_station(tmp_path, wireguard=None, ours=True, pins=False):
    """The station's real connections and passwords for one camera (and an archived one)."""
    import connection_profiles
    import station_ssh_key
    from connections_runtime import ConnectionsRuntime
    from test_connections import FakeDevices, Prober

    class KeyStore:
        available = True

        def __init__(self):
            self.data = {}

        def get(self, key):
            return self.data.get(key)

        def put(self, key, value):
            self.data[key] = bytes(value)

    devices = FakeDevices()
    devices.items = [
        {"id": "c1", "name": "A", "host": LAN, "openipcIdentity": {"prepared": {"ours": True}} if ours else {}},
        {"id": "gone", "name": "B", "host": "192.168.1.99", "archived": True},
    ]
    connections = ConnectionsRuntime(
        devices,
        connection_profiles.ConnectionStore(tmp_path / "c.json"),
        prober=Prober(),
        run_async=False,
        listen=False,
        sdp_folder=tmp_path / "sdp",
        wireguard=wireguard,
    )
    passwords = CameraPasswords(Vault(), devices, connections, Camera().shell)
    passwords.ssh_key = station_ssh_key.StationSshKey(KeyStore())
    return passwords, connections, devices


def kinds(logins):
    return ["key" if hasattr(secret, "pkey") else "password" for _user, secret in logins]


def test_the_shell_at_the_tunnel_address_the_agent_answers_on_uses_the_key(tmp_path):
    """The tunnel address is known only from the agent's answers (the hub is another station's, or this PC's hub is not
    ready): 11 min 40 s without Starlink, one refused password every 16 s."""
    passwords, connections, _devices = key_station(tmp_path)
    assert kinds(passwords.shell_logins(LAN)) == ["key"]
    connections.note_agent_path("c1", TUNNEL)
    assert passwords.device_for(TUNNEL) == "c1"
    assert kinds(passwords.shell_logins(TUNNEL)) == ["key"]
    assert kinds(passwords.shell_logins(LAN)) == ["key"], "the LAN address stays the camera's too"


def test_an_agents_address_is_believed_only_for_a_while_and_never_for_an_archived_camera(tmp_path):
    import connections_runtime

    passwords, connections, devices = key_station(tmp_path)
    connections.note_agent_path("c1", TUNNEL)
    host, at = connections._agent_path["c1"]
    connections._agent_path["c1"] = (host, at - connections_runtime.AGENT_HOST_KEPT_S - 1)
    assert passwords.device_for(TUNNEL) == "", "an address given to another camera since"
    connections.note_agent_path("gone", TUNNEL)
    assert passwords.device_for(TUNNEL) == ""


def test_both_tunnel_addresses_belong_to_the_camera_whichever_is_in_use(tmp_path):
    hub = SimpleNamespace(
        state="ready",
        camera_host=lambda d: "10.64.0.9" if d == "c1" else "",
        address_of=lambda d: TUNNEL if d == "c1" else "",
        direct_of=lambda d: "10.64.0.9" if d == "c1" else "",
        own_address=lambda: "10.47.0.1",
    )
    passwords, _connections, _devices = key_station(tmp_path, wireguard=hub)
    assert passwords.device_for(TUNNEL) == passwords.device_for("10.64.0.9") == "c1"


def test_an_address_of_no_record_still_gets_the_key(tmp_path):
    """The station does not know whose the address is (a search just moved the record): never a password alone."""
    passwords, _connections, _devices = key_station(tmp_path)
    for unknown in ("10.47.1.7", "192.168.1.77"):
        assert kinds(passwords.shell_logins(unknown)) == ["key", "password"], "the key first, wherever it is"


def test_another_firmware_keeps_its_one_login(tmp_path):
    passwords, _connections, _devices = key_station(tmp_path, ours=False)
    assert kinds(passwords.shell_logins(LAN)) == ["password"]


def test_the_dish_shell_logs_in_with_the_key_over_the_tunnel(tmp_path, monkeypatch):
    passwords, connections, _devices = key_station(tmp_path)
    opened = []
    monkeypatch.setattr(
        camera_setup,
        "CameraShell",
        lambda host, user, secret, known, other_logins=(): opened.append((host, user, secret, known, other_logins)),
    )
    shell = passwords.shell_opener(tmp_path / "known")
    connections.note_agent_path("c1", TUNNEL)
    for host in (LAN, TUNNEL):
        shell(host)
    assert [(h, u, k, o) for h, u, s, k, o in opened] == [(h, "root", tmp_path / "known", []) for h in (LAN, TUNNEL)]
    assert kinds([(u, s) for _h, u, s, _k, _o in opened]) == ["key", "key"]
    passwords.ssh_key = None
    with pytest.raises(camera_setup.SetupError) as refused:
        shell(TUNNEL)
    assert refused.value.args[0] == "no-access" and len(opened) == 2, "no key: the camera is not even asked"


def test_a_tunnel_address_left_in_a_record_yields_to_the_hubs_book(tmp_path):
    """Camera c1 was once found only in the tunnel; the address is camera c2's now: c2's logins and host key."""
    book = {"c2": TUNNEL}
    hub = SimpleNamespace(state="ready", address_of=lambda d: book.get(d, ""), own_address=lambda: "10.47.0.1")
    passwords, _connections, devices = key_station(tmp_path, wireguard=hub)
    devices.items[0]["host"] = TUNNEL
    devices.items.append({"id": "c2", "name": "C", "host": "192.168.1.12"})
    assert passwords.device_for(TUNNEL) == "c2"
    book.clear()
    assert passwords.device_for(TUNNEL) == "c1", "nobody else's: the record is all there is"


class Flaky(Vault):
    """Reads of these records fail so many times, the next ones succeed."""

    def __init__(self):
        super().__init__()
        self.fails = {}

    def get(self, key):
        if self.fails.get(key, 0) > 0:
            self.fails[key] -= 1
            raise OSError("the key store did not answer")
        return super().get(key)


@pytest.mark.parametrize("fails", [1, 2, 3, 4, 5])
def test_a_record_that_could_not_be_read_is_never_written_over(fails):
    """Audit 2026-12-31: failed reads looked like «no password», and a new record took the place of the camera's."""
    camera = Camera()
    runtime, _, _ = make(camera)
    vault = runtime._vault = Flaky()
    assert runtime.ensure_now("c1", HOST)
    runtime.cloud_pass("c1")
    kept = record(vault)
    theirs = {"gens": [{"p": "B" * 20, "at": 5}]}
    for change in (
        lambda: runtime.ensure_now("c1", HOST),
        lambda: runtime.target("c1"),
        lambda: runtime.cloud_pass("c1"),
        lambda: runtime.rotate_camera("c1"),
        lambda: runtime.cloud_apply("secret:camera-on:c1", theirs),
        lambda: runtime.restore({"cameras": {"c1": theirs}}),
        lambda: runtime.try_login("c1", HOST, camera.password),
        lambda: runtime.flashed_stock("c1"),
    ):
        vault.fails[PREFIX + "c1"] = fails
        change()
        vault.fails.clear()
        now = record(vault)
        old = {g["p"] for g in kept["gens"]}
        assert old <= {g["p"] for g in now["gens"]}, "no password is lost"
        assert kept["pass"] in [now["pass"]] + now.get("passOld", []), "nor the pass"
        assert camera.password in {g["p"] for g in now["gens"]}
        kept = now


def test_the_old_shared_passwords_are_not_written_over_after_a_failed_read():
    runtime, _, _ = make(Camera())
    vault = runtime._vault = Flaky()
    assert runtime.cloud_apply("secret:camera-station", [{"p": "A" * 20, "at": 1}])
    vault.fails[PREFIX + "station"] = 1
    assert not runtime.cloud_apply("secret:camera-station", [{"p": "B" * 20, "at": 2}])
    assert station(vault) == ["A" * 20]
    assert runtime.cloud_apply("secret:camera-station", [{"p": "B" * 20, "at": 2}])
    assert set(station(vault)) == {"A" * 20, "B" * 20}


def test_a_groups_record_that_could_not_be_read_gives_no_password_of_its_own():
    runtime, _, _ = make(Camera())
    vault = runtime._vault = Flaky()
    runtime._group_network = lambda: "net"
    assert runtime.set_group("net", {"cameras": {"c1": [{"p": "G" * 20, "at": 1}]}})
    vault.fails[PREFIX + "group"] = 1
    assert runtime.target("c1") == "" and PREFIX + "c1" not in vault.items
    assert runtime.target("c1") == "G" * 20
