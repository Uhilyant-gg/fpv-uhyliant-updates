"""«May this camera be touched now?» (camera_touch): never while somebody's drone flies with it (audit 2.1.48 F4, F5,
F9, F11): this station's own arm state, the group's flights, the fresh notes every station leaves on the camera."""

import ast
import base64

import pytest

import camera_guard as g
import camera_prepare
import camera_reflash
import camera_touch
import main
import who_flies
import wireguard_hub
from camera_touch import CameraTouch
from test_agent_guard_shell import ID_A, ID_B, Cam, cam  # noqa: F401 - the fixture
from test_camera_guard import Connections, Devices, Shell
from test_camera_prepare import VERSION, Camera, camera_item, make

NOTE = "at={at}\narmed={armed}\nstation=10.0.0.5\nid={id}\n"


# --- the notes: one a station (F9) ----------------------------------------------------------------------------------
def notes(cam):  # noqa: F811
    return {p.name: p.read_text() for p in (cam.path / "tmp").glob("uh_station*")}


def test_every_station_writes_its_own_note_and_the_old_one(cam):  # noqa: F811
    assert cam.run(g.note_command(True, ID_A))[0] == 0
    found = notes(cam)
    assert set(found) == {"uh_station", f"uh_station.{ID_A}"}, "nothing half-written is left"
    for text in found.values():
        assert text.splitlines()[:2] == ["at=1000", "armed=1"] and f"id={ID_A}" in text


def test_a_second_station_never_hides_an_armed_drone(cam):  # noqa: F811
    cam.run(g.note_command(True, ID_A))
    assert cam.run(g.note_command(None, ID_B))[0] == 0
    found = notes(cam)
    assert "armed=u" in found[f"uh_station.{ID_B}"]
    assert (
        "armed=1" in found[f"uh_station.{ID_A}"] and "armed=1" in found["uh_station"]
    ), "older firmware reads this one"
    cam.run(g.note_command(False, ID_A))
    assert "armed=0" in notes(cam)["uh_station"], "its own station says it landed"
    cam.run(g.note_command(None, ID_B))
    assert "armed=u" in notes(cam)["uh_station"]


def test_an_old_armed_note_does_not_stay_forever(cam):  # noqa: F811
    cam.file("uh_station", NOTE.format(at=900, armed=1, id=ID_A))
    cam.run(g.note_command(False, ID_B))
    assert "armed=0" in notes(cam)["uh_station"]


def test_a_note_of_an_older_station_is_kept_while_it_says_armed(cam):  # noqa: F811
    cam.file("uh_station", "at=990\narmed=1\nstation=10.0.0.7\n")
    cam.run(g.note_command(None, ID_B))
    assert "armed=1" in notes(cam)["uh_station"]


# --- the question to the camera -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "files, armed, wanted",
    [
        ({}, None, ""),
        ({f"uh_station.{ID_A}": NOTE.format(at=970, armed=1, id=ID_A)}, None, "flying"),
        ({f"uh_station.{ID_A}": NOTE.format(at=970, armed=1, id=ID_A)}, False, "flying"),
        ({f"uh_station.{ID_A}": NOTE.format(at=930, armed=1, id=ID_A)}, None, ""),  # nobody wrote it for 70 s
        ({f"uh_station.{ID_A}": NOTE.format(at=970, armed="u", id=ID_A)}, None, ""),  # two PCs at home
        ({f"uh_station.{ID_A}": NOTE.format(at=970, armed=0, id=ID_A)}, None, ""),
        ({"uh_station": "at=990\narmed=1\nstation=10.0.0.7\n"}, None, "flying"),  # an older station flies
        ({f"uh_station.{ID_B}": NOTE.format(at=990, armed=1, id=ID_B)}, None, "flying"),  # own, before a restart
        ({f"uh_station.{ID_B}": NOTE.format(at=990, armed=1, id=ID_B)}, False, ""),  # own, landed since
        ({"uh_station": NOTE.format(at=990, armed=1, id=ID_B)}, False, ""),
        ({"uh_station": "at=\narmed=1\n"}, None, ""),
    ],
)
def test_what_the_notes_say(cam, files, armed, wanted):  # noqa: F811
    for name, text in files.items():
        cam.file(name, text)
    assert CameraTouch(armed=lambda: armed, station=lambda: ID_B).look(cam) == wanted


def test_what_is_known_without_the_camera():
    assert CameraTouch(armed=lambda: True).why("c1") == "armed"
    assert CameraTouch(flown_by=lambda d: "Іван" if d == "c1" else "").why("c1") == "flying"
    assert CameraTouch(flown_by=lambda d: "Іван" if d == "c1" else "").why("c2") == ""
    assert CameraTouch(armed=lambda: None).why("c1") == ""


# --- preparation, keys, the tunnel (F4) -----------------------------------------------------------------------------
KEYS = [base64.b64encode(x * 32).decode() for x in (b"a", b"b", b"c")]
OLD = wireguard_hub.camera_config("10.47.1.5", KEYS[0], ["203.0.113.7:51820"])


class HubB:
    """The hub of station B: another key than the one the camera flies through."""

    ready = settled = lambda self: True

    def signature(self):
        return "sigB"

    def address_of(self, device_id):
        return "10.47.1.9"

    def camera_config(self, device_id, key, has=None):
        return wireguard_hub.camera_config("10.47.1.9", KEYS[1], ["198.51.100.4:51820"])


class Flown(Camera):
    """A camera another station's fresh note says «armed» on, from the ``since``-th question on."""

    def __init__(self, since=1, **kw):
        super().__init__(**kw)
        self.asked, self.since = 0, since

    def shell(self, host, user, password):
        session = super().shell(host, user, password)
        run = session.run

        def answer(command):
            if command.startswith("uh_touch="):
                self.asked += 1
                self.ran.append(command)
                return 0, "flying" if self.asked >= self.since else ""
            if command == wireguard_hub.PUBKEY_COMMAND:
                return 0, KEYS[2]
            if wireguard_hub.CAMERA_CONFIG in command:
                return 0, OLD
            return run(command)

        session.run = answer
        return session


READY = {"v": VERSION, "ours": True, "id": True, "wireguard": {"sig": "sigA"}, "flash": {}}


@pytest.mark.parametrize("prepared, since", [(False, 1), (False, 2), (False, 3), (True, 1), (True, 2)])
def test_the_tunnel_of_a_flying_camera_is_never_touched(prepared, since):
    camera = Flown(since)
    item = camera_item(openipcIdentity={"prepared": READY} if prepared else {})
    prep, devices = make(camera, items=[item], wireguard=HubB(), armed=lambda: None)
    for _ in range(3):
        prep.check()
    assert camera.asked >= since and not any("uhwg set" in c for c in camera.ran)
    if since == 1:
        assert not any("uhwg set" in c or c.startswith("printf") for c in camera.ran), "only looked at"


def test_a_flown_camera_is_not_logged_into_and_this_pilot_may_still_watch():
    camera, flown = Camera(), {"c1": "Іван"}
    prep, devices = make(camera, armed=lambda: None, flown_by=lambda d: flown.get(d, ""), presence=lambda d: "online")
    prep.look()
    prep.check()
    assert camera.ran == [] and devices.prepared == {}
    assert prep.blockFor("c1") == {}, "«▶» is free: the flight screen opens as a reader"
    assert "летять" in prep.stateText("c1")
    flown.clear()
    prep._next.clear()
    prep.check()
    assert devices.prepared.get("c1"), "after the landing by itself"


def test_a_flown_camera_seen_only_by_its_note_waits_too():
    camera = Flown()
    prep, devices = make(camera, armed=lambda: None)
    prep.check()
    assert devices.prepared == {} and prep.states["c1"] == "flown" and prep.blockFor("c1") == {}


@pytest.mark.parametrize("work", ["_rekey", "_stamp", "_wg_sync"])
def test_no_other_work_on_a_flown_camera(work):
    camera = Flown()
    prep, _ = make(camera, items=[camera_item(openipcIdentity={"prepared": READY})], wireguard=HubB())
    prep._rekeyed.disconnect(prep._rekey_done)
    getattr(prep, work)("c1", "192.168.1.10")
    assert camera.asked == 1 and len(camera.ran) == 1, "one question, nothing else"


# --- flashing (F5) --------------------------------------------------------------------------------------------------
def reflash_of(tmp_path, monkeypatch, since=99, **touch):
    import test_camera_flash_backup as t

    reflash, camera, order = t.reflash_with_copy(tmp_path, monkeypatch, tmp_path / "r")
    reflash._touch = CameraTouch(**touch)
    asked, plain = [0], reflash._shell

    def shell(*a):
        session = plain(*a)
        run = session.run

        def answer(command):
            if command.startswith("uh_touch="):
                asked[0] += 1
                return 0, "flying" if asked[0] >= since else ""
            return run(command)

        session.run = answer
        return session

    reflash._shell = shell
    return reflash, order


@pytest.mark.parametrize("what", ["start", "restoreStock"])
def test_a_camera_somebody_flies_is_never_flashed(tmp_path, monkeypatch, what):
    reflash, order = reflash_of(tmp_path, monkeypatch, flown_by=lambda d: "Іван")
    getattr(reflash, what)("c1", **({"ground": True} if what == "start" else {}))
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and state["text"] == camera_reflash.TEXT["flying"] and order == []


@pytest.mark.parametrize("what", ["start", "restoreStock"])
@pytest.mark.parametrize("armed", (None, False))
def test_a_camera_flown_by_a_station_outside_the_group_is_never_flashed(tmp_path, monkeypatch, what, armed):
    """Fourth review of PR 1089, 2: nobody flashes a drone in the air, its arm state known or not."""
    reflash, order = reflash_of(tmp_path, monkeypatch, armed=lambda: armed)
    reflash.flown_by_other = lambda d: d == "c1"
    getattr(reflash, what)("c1", **({"ground": True} if what == "start" else {}))
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and state["text"] == camera_reflash.TEXT["flying"] and order == []


@pytest.mark.parametrize("how", ("the word", "the agent's note"))
@pytest.mark.parametrize("since", (1, 2))
def test_a_flight_that_began_while_the_firmware_was_on_its_way(tmp_path, monkeypatch, how, since):
    reflash, order = reflash_of(tmp_path, monkeypatch)
    plain, asked = reflash._shell, [0]

    def shell(*a):
        session = plain(*a)
        run = session.run

        def answer(command):
            if command.startswith("uh_touch="):
                asked[0] += 1
            if command == who_flies.COMMAND and how != "the word" and asked[0] >= since:
                return 0, f"w_now=500\nw_ours=1\nw_armed=u\nw_at=499\nw_fly=1\nw_pilot={ID_B}\n"
            return run(command)

        session.run = answer
        return session

    reflash._shell = shell
    if how == "the word":
        reflash.flown_by_other = lambda d: asked[0] >= since
    reflash.start("c1", ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and state["text"] == camera_reflash.TEXT["flying"]
    assert "sysupgrade" not in order


@pytest.mark.parametrize("since", [1, 2])
def test_the_camera_itself_says_it_flies(tmp_path, monkeypatch, since):
    """since=2: the other station armed while the firmware was on its way."""
    reflash, order = reflash_of(tmp_path, monkeypatch, since=since)
    reflash.start("c1", ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and state["text"] == camera_reflash.TEXT["flying"]
    assert "sysupgrade" not in order


# --- «Перезапустити камеру» (F5) ----------------------------------------------------------------------------------
@pytest.mark.parametrize("known", ["group", "note"])
def test_the_home_screen_never_restarts_a_flown_camera(known):
    shell = Shell({"uh_touch=": (0, "flying")} if known == "note" else {})
    touch = CameraTouch(flown_by=lambda d: "Іван" if known == "group" else "", station=lambda: ID_B)
    guard = g.CameraGuard(
        Devices(),
        Connections(),
        lambda h: shell,
        armed=lambda: None,
        run_async=False,
        on_ground=lambda: True,
        touch=touch,
    )
    guard.rebootFor("cam")
    assert not any("reboot" in c for c in shell.ran)
    assert guard.message == g.FLOWN_NOTE and not guard.busy and not guard.rebooting


def test_the_notes_carry_this_stations_id_and_stay_fresh(tmp_path):
    shell = Shell()
    ids = {"id": ID_B}
    guard = g.CameraGuard(
        Devices(),
        Connections(),
        lambda h: shell,
        run_async=False,
        memory=tmp_path / "m.json",
        station=lambda: ids["id"],
    )
    guard.tick()
    assert f"{g.NOTE}.{ID_B}" in shell.ran[-1]
    assert 2 * g.NOTE_EVERY_MS / 1000 < camera_touch.NOTE_FRESH_S, "one note may get lost"


def test_a_station_without_a_key_store_keeps_one_id_of_its_own(tmp_path):
    def noted():
        shell = Shell()
        g.CameraGuard(
            Devices(), Connections(), lambda h: shell, run_async=False, memory=tmp_path / "m.json", station=lambda: "0"
        ).tick()
        return shell.ran[-1].split(g.NOTE + ".")[1][:16]

    first = noted()
    assert first == noted() and int(first, 16) and first != "0" * 16


# --- a restart asked by the group or an account change (F11) --------------------------------------------------------
class Asks:
    def __init__(self):
        self.slots = []
        self.restartRequested = self
        self.inFlight = False

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self):
        for slot in self.slots:
            slot()


@pytest.mark.parametrize("who", ["account", "group", "cloud"])
def test_the_station_never_restarts_with_an_armed_drone(who):
    class Rt:
        account, group, cloud = Asks(), Asks(), Asks()
        may = False
        restart_allowed = staticmethod(lambda: Rt.may)

    class App:
        quits = 0

        def quit(self):
            self.quits += 1

    app, later = App(), []
    args = main.watch_restart(Rt, app, later=lambda ms, call: later.append(call))
    getattr(Rt, who).emit()
    getattr(Rt, who).emit()
    assert app.quits == 0 and args == [] and len(later) == 1, "one wait, however often it is asked"
    later.pop()()
    assert app.quits == 0 and len(later) == 1
    Rt.may = True
    later.pop()()
    assert app.quits == 1 and args, "restarts by itself once the drone is disarmed"


@pytest.mark.parametrize("who, says", [("account", False), ("group", True), ("cloud", True)])
def test_a_restart_nobody_pressed_here_says_why_first(who, says):
    class Rt:
        account, group, cloud = Asks(), Asks(), Asks()
        may = True
        restart_allowed = staticmethod(lambda: Rt.may)

    class App:
        quits = 0

        def quit(self):
            self.quits += 1

    app, later, said = App(), [], []
    main.watch_restart(Rt, app, later=lambda ms, call: later.append(call), say=said.append)
    getattr(Rt, who).emit()
    getattr(Rt, who).emit()
    if not says:
        assert app.quits and not said, "the person has just pressed it"
        return
    assert app.quits == 0 and len(said) == 1 and "перезапуститься" in said[0] and len(later) == 1
    Rt.may = False  # a flight opened in those seconds goes first
    later.pop()()
    assert app.quits == 0 and len(later) == 1
    Rt.may = True
    later.pop()()
    assert app.quits == 0 and len(said) == 2, "after the landing it is said again"
    later.pop()()
    assert app.quits == 1


def test_what_a_restart_waits_for():
    from test_main_startup_helpers import SOURCE

    tree = ast.parse(SOURCE)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "restart_allowed")
    text = ast.unparse(fn)
    assert "group.others_fly()" in text, "nor under the flight of another PC of the group"
    assert "armed" in text and "camera_reflash.busy" in text and "camera_flash.busy" in text
    assert "rt.restart_allowed = restart_allowed" in SOURCE


def test_the_account_says_so_before_anything_is_changed(tmp_path):
    from account import AccountRuntime

    account = AccountRuntime(tmp_path / "accounts.json")
    account.createPerson("Сокіл", "s@x.com", "sokil-pass")
    account.droneArmed = lambda: True
    assert "Мотори увімкнено" in account.switchAccount(account.personId, "")
    assert "Мотори увімкнено" in account.removePerson(account.personId, "sokil-pass")


def test_the_server_pc_is_not_moved_to_another_server_under_a_flight(tmp_path):
    from account import AccountRuntime

    account = AccountRuntime(tmp_path / "accounts.json")
    account.createPerson("Сокіл", "s@x.com", "sokil-pass")
    account.createAccount("local", "Сокіл", "", "", "")
    other, here, asked, who = account.lastCreatedId, account.activeId, [], ["Орел"]
    assert other != here
    account.restartRequested.connect(lambda: asked.append(1))
    account.othersFly = lambda: who[0]
    for who[0], text in (("Орел", "летить Орел"), ("?", "Ще не відомо")):
        assert not account.switchTo(other) and account.activeId == here and asked == []
        assert text in account.whyNotSwitch()
        assert text in account.switchAccount(account.personId, "") and text in account.removePerson(
            account.personId, ""
        )
    who[0] = ""
    assert account.switchTo(other) and asked == [1]


def test_it_is_wired():
    from test_main_startup_helpers import SOURCE as START

    assert "account.othersFly = group.others_fly" in START
    from test_main_startup_helpers import SOURCE

    assert SOURCE.count("touch=camera_touch") == 3, "preparation, flashing and the guard ask the same helper"
    assert "account.droneArmed" in SOURCE
    assert camera_prepare.TEXT["flown"]


# --- what the camera itself answers (firmware 2.1.49: exit 3 = somebody flies, 4 = no room, 5 = an update) ---
@pytest.mark.parametrize(
    "code, state, words",
    [(3, "armed", "зараз летять"), (4, "full", "немає вільного місця"), (5, "busy", "оновлює прошивку")],
)
def test_a_refusal_of_the_camera_is_said_plainly_and_nothing_else_is_written(tmp_path, code, state, words):
    from types import SimpleNamespace

    import camera_pass
    import camera_prepare
    from test_meet import FakeMeet, Session, make_hub

    class Refuses(Session):
        def run(self, command):
            if "uhwg set" in command or "uhwg token set" in command:
                self.sets += 1
                return code, ""
            return (0, "none\n") if command == camera_pass.HASH_COMMAND else super().run(command)

    hub, _ = make_hub(tmp_path, FakeMeet(), alive=lambda ip: True)
    session = Refuses(True)
    station = SimpleNamespace(
        _wireguard=hub,
        _touch=camera_prepare.CameraTouch(armed=lambda: False),
        _armed=lambda: False,
        _passwords=SimpleNamespace(cloud_pass=lambda device: {"current": camera_pass.new_pass()}),
    )
    step = camera_prepare.CameraPreparation
    assert step._wireguard_step(station, session, "cam-1") == {"state": state}
    assert session.sets == 1, "the camera is no old one: the shorter config is not tried"
    assert step._pass_step(station, session, "cam-1") == {"state": state}
    assert words in camera_prepare.refusal_text({"state": "ok"}, {"state": state})
    assert camera_prepare.refusal_text({"state": "ok"}, {"state": "failed"}, None) == ""


def test_the_refusal_is_shown_until_the_camera_takes_the_settings():
    import camera_prepare

    device = {"id": "cam", "openipcIdentity": {"prepared": {"v": 1}}}

    class Items:
        items = [device]

        def mark_prepared(self, *_):
            pass

    prep = camera_prepare.CameraPreparation.__new__(camera_prepare.CameraPreparation)
    camera_prepare.QObject.__init__(prep)
    prep._devices, prep._refusals, prep._wg_next, prep._busy = Items(), {}, {}, "cam"
    prep._key_notes = {}
    prep._pass_due, prep._soon = lambda *_: False, lambda: None
    prep._wg_done("cam", {"state": "done", "wireguard": {"state": "full"}, "cloudPass": {"state": "old"}})
    assert "немає вільного місця" in prep.preparedFor("cam")["note"]
    prep._wg_done("cam", {"state": "offline"})
    assert prep.preparedFor("cam")["note"], "not asked: nothing new is known"
    prep._wg_done("cam", {"state": "done", "wireguard": {"state": "ok"}, "cloudPass": {"state": "old"}})
    assert "note" not in prep.preparedFor("cam")
