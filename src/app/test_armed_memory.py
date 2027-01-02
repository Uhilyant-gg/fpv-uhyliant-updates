"""An armed drone that is heard no more flies on (third review of PR 1088)."""

from __future__ import annotations

from types import SimpleNamespace

import armed_memory


class Station:
    def __init__(self):
        self.now, self.active, self.elsewhere = 1000.0, "c1", ""
        self.telemetry = SimpleNamespace(telemetry={})
        self.drone = armed_memory.ArmedMemory(
            self.telemetry, lambda: self.active, lambda device: self.elsewhere == device, lambda: self.now
        )

    def says(self, armed, at=None):
        self.telemetry.telemetry = {"armed": armed, "connected": armed is not None, "armedAt": at}
        self.drone.note()


def test_armed_then_unknown_is_still_flying():
    station = Station()
    assert not station.drone.flies(), "nothing was heard: nothing is known to fly"
    station.says(True)
    station.active = ""  # «Вийти» with the motors on: the data end 3 s later
    station.says(None)
    station.now += 600
    assert station.drone.flies() and station.drone.device() == "c1"


def test_it_ends_when_seen_disarmed_or_flown_by_another_station_or_at_last_by_itself():
    station = Station()
    station.says(True)
    station.says(None)
    station.active = "c2"
    station.says(False)
    assert station.drone.flies(), "another drone on the ground says nothing about the first"
    station.active = "c1"
    station.says(False)
    assert not station.drone.flies() and station.drone.device() == ""
    station.says(None)
    assert not station.drone.flies()

    station.says(True)
    station.says(None)
    station.elsewhere = "c1"
    assert not station.drone.flies()
    station.elsewhere = ""
    assert not station.drone.flies(), "the other station has it since"

    station.says(True)
    station.says(None)
    station.now += armed_memory.LONGEST_S + 1
    assert not station.drone.flies(), "not for ever"


def test_a_drone_another_station_flies_is_not_remembered():
    """Fourth review, N3: its data are seen here too, and this station waited an hour for a flight that is not its own."""
    station = Station()
    station.elsewhere = "c1"
    station.says(True)
    assert not station.drone.flies() and station.drone.device() == "", "not while its data come"
    station.says(None)
    station.elsewhere = ""
    assert not station.drone.flies(), "nor after them"
    station.says(True)
    station.elsewhere = "c1"  # handed over in flight
    station.says(True)
    station.elsewhere = ""
    station.says(None)
    assert not station.drone.flies()


def test_the_mark_stays_with_the_camera_whose_data_it_was():
    """Fourth review, N6: another camera is opened and the screen still shows the last word of the first one."""
    station = Station()
    station.says(True, at=999.9)
    station.active, station.now = "c2", 1002.0
    station.says(True, at=999.9)
    assert station.drone.device() == "c1" and station.drone.flies()
    station.active, station.now = "c3", 1002.5
    station.says(True, at=999.9)
    assert station.drone.device() == "c1", "nor with the one after it"
    station.now = 1003.0
    station.says(False, at=1002.9)
    assert station.drone.flies() and station.drone.device() == "c1", "the other one is on the ground, not the first"
    station.says(True, at=1003.1)
    assert station.drone.device() == "c3", "its own word"


class Group:
    """The station as startup wires it, in a group whose server answers what the test says."""

    def __init__(self, tmp_path, monkeypatch):
        import group_runtime
        from account import AccountRuntime
        from test_group_runtime import CODE

        self.now = [5000.0]
        monkeypatch.setattr(group_runtime.time, "monotonic", lambda: self.now[0])
        self.account = AccountRuntime(tmp_path / "accounts.json")
        self.account.createAccount("member", "Сокіл", "s@x.com", "", CODE)
        self.group = group_runtime.GroupRuntime(self.account, tmp_path / "g.json", serve=False, run_async=False)
        monkeypatch.setattr(self.group, "_in_group", lambda: True)
        self.group._sync = SimpleNamespace(apply=lambda *a, **k: None, drop=lambda *a, **k: None, sent=None)
        self.devices = SimpleNamespace(activeId="", items=[{"id": "c1", "name": "Беркут"}, {"id": "c2", "name": ""}])
        self.telemetry = SimpleNamespace(telemetry={})
        self.drone = armed_memory.of_station(
            self.telemetry, self.account, self.devices, self.group, clock=lambda: self.now[0]
        )

    def watched(self, who):
        """who(camera): the camera agent's word that another station flies it and this one only looks."""
        self.drone.elsewhere.only_watches = who

    def says(self, armed):
        self.telemetry.telemetry = {"armed": armed, "armedAt": self.now[0] if armed is not None else None}
        self.drone.note()

    def listed(self, pilot="", refused=""):
        cameras = [{"id": "c1", "flyingBy": pilot, "flyingNode": "n2" if pilot else ""}]
        self.group._on_synced({"cameras": cameras, "refused": refused})

    def open(self, camera="c1"):
        self.devices.activeId = camera
        self.account.setInFlight(True)

    def leave(self):
        self.account.setInFlight(False)
        self.devices.activeId = ""
        self.says(None)


def test_an_old_list_never_takes_our_armed_drone_away(tmp_path, monkeypatch):
    """Fifth review: the group's server went away 600 s ago and its last list names another pilot."""
    station = Group(tmp_path, monkeypatch)
    station.listed("Орел")
    station.now[0] += 600
    station.open()
    station.says(True)
    assert station.drone.flies() and station.drone.device() == "c1"
    station.leave()
    assert station.drone.flies(), "nor after «Вийти»"
    station.now[0] += 300
    assert station.drone.flies()
    station.says(True)  # heard from the home screen
    assert station.drone.flies()


def test_a_takeover_the_group_has_not_followed_yet_is_our_flight(tmp_path, monkeypatch):
    station = Group(tmp_path, monkeypatch)
    station.listed("Орел")
    station.open()
    station.says(True)
    station.listed("Орел", refused="Орел")  # 409: his lock still lasts
    station.says(True)
    assert station.drone.flies() and not station.drone.silent()
    station.now[0] += 20
    station.leave()
    assert station.drone.flies(), "the list is from our flight"
    station.now[0] += 15
    station.listed("Орел")  # his old lock has not ended yet: this says nothing about now
    assert station.drone.flies()
    station.now[0] += 60
    station.listed("")
    assert station.drone.flies(), "nobody else has it"


def test_a_drone_handed_over_is_the_other_pilots(tmp_path, monkeypatch):
    station = Group(tmp_path, monkeypatch)
    station.open()
    station.says(True)
    station.leave()
    station.now[0] += 60
    assert station.drone.flies()
    station.listed("Орел")
    assert not station.drone.flies() and station.drone.device() == ""
    station.says(True)  # his drone, its data seen here on the home screen
    assert not station.drone.flies()


def test_a_viewer_who_left_is_not_held_by_the_drone_he_watched(tmp_path, monkeypatch):
    """Sixth review: he leaves with the motors on, the pilot lands within 45 s and the list names nobody any more."""
    station = Group(tmp_path, monkeypatch)
    station.watched(lambda camera: camera == "c1")
    for listed in ("Орел", ""):  # the group may not have followed the pilot yet
        station.listed(listed)
        station.open()
        station.says(True)
        assert not station.drone.flies()
        station.now[0] += 5
        station.leave()
        station.now[0] += 20
        station.listed("")
        station.says(None)
        assert not station.drone.flies() and station.drone.device() == "" and not station.drone.silent()


def test_a_pilot_who_handed_over_and_looks_on_is_a_viewer_and_one_who_took_over_is_not(tmp_path, monkeypatch):
    station = Group(tmp_path, monkeypatch)
    watching = [False]
    station.watched(lambda camera: watching[0])
    station.open()
    station.says(True)
    assert station.drone.flies()
    watching[0] = True
    station.now[0] += 5
    station.says(True)
    assert not station.drone.flies()
    watching[0] = False  # the controls are his again
    station.now[0] += 5
    station.says(True)
    station.leave()
    watching[0] = True  # after his flight it tells nothing: the drone is still the one he left armed
    assert station.drone.flies()


def left_after_watching(tmp_path, monkeypatch, armed=True):
    station = Group(tmp_path, monkeypatch)
    station.watched(lambda camera: station.account.inFlight and camera == "c1")
    station.listed("Орел")
    station.open()
    station.says(armed)
    station.now[0] += 5
    station.leave()
    assert station.drone.elsewhere("c1") is (armed is not False)
    return station


def test_the_flight_he_watched_ends_when_the_drone_is_seen_disarmed(tmp_path, monkeypatch):
    station = left_after_watching(tmp_path, monkeypatch)
    station.listed("")
    station.devices.activeId = "c1"  # heard from the home screen
    station.says(False)
    assert not station.drone.elsewhere("c1")
    station.now[0] += 5
    station.says(True)
    assert station.drone.flies() and station.drone.device() == "c1", "armed again, and no other pilot is known"


def test_a_landing_seen_while_watching_ends_it_too(tmp_path, monkeypatch):
    station = Group(tmp_path, monkeypatch)
    station.watched(lambda camera: station.account.inFlight)
    station.open()
    station.says(True)
    station.says(False)
    assert station.drone.elsewhere("c1"), "the pilot still has it: this station looks on"
    station.leave()
    assert not station.drone.elsewhere("c1")


def test_the_flight_he_watched_ends_by_a_list_from_after_it_that_names_nobody(tmp_path, monkeypatch):
    station = left_after_watching(tmp_path, monkeypatch)
    station.now[0] += 20
    station.listed("")
    assert station.drone.elsewhere("c1"), "the group may not have followed the pilot yet"
    station.now[0] += 60
    assert station.drone.elsewhere("c1"), "no list from after that"
    station.listed("Орел")
    assert station.drone.elsewhere("c1")
    station.listed("")
    station.now[0] += 600
    assert station.drone.elsewhere("c1"), "the group's server went away meanwhile: not known is not nobody"
    station.listed("")
    assert not station.drone.elsewhere("c1")


def test_two_threads_may_end_the_flight_he_watched_at_once(tmp_path, monkeypatch):
    """Review of PR 1098: the screen's thread and a worker asked together, and the second one broke off."""
    group = SimpleNamespace(flown_since=lambda *_: "", flying_now=lambda _c: "")
    elsewhere = armed_memory.Elsewhere(SimpleNamespace(inFlight=False), SimpleNamespace(activeId=""), group)
    elsewhere._ours["c1"] = None

    def nobody(*_):
        elsewhere._ours.pop("c1", None)  # the other thread was here first
        return True

    group.nobody_flies_since = nobody
    assert elsewhere("c1") is False


def test_without_any_word_the_flight_he_watched_is_not_for_ever(tmp_path, monkeypatch):
    station = left_after_watching(tmp_path, monkeypatch)
    monkeypatch.setattr(station.group, "_in_group", lambda: False)
    station.now[0] += armed_memory.LONGEST_S - 10
    assert station.drone.elsewhere("c1")
    station.now[0] += 20
    assert not station.drone.elsewhere("c1")


def test_the_cameras_own_word_about_another_pilot_is_believed(tmp_path, monkeypatch):
    """A station outside the group flies it: no list names him, the camera does (who_flies, PR 1089)."""
    station = left_after_watching(tmp_path, monkeypatch)
    station.drone.elsewhere.flown_elsewhere = lambda camera: True
    station.now[0] += 100
    station.listed("")
    assert station.drone.elsewhere("c1"), "the group names nobody, the camera does"
    assert station.drone.elsewhere("c2"), "one never opened here too"
    station.devices.activeId = "c2"
    station.says(True)
    assert not station.drone.flies(), "his drone holds nothing back here"

    station.open("c1")
    station.watched(lambda camera: False)
    station.says(True)
    station.leave()
    assert station.drone.flies(), "ours, left armed: without a pilot it looks the same to the camera"


def test_the_owners_own_server_says_nobody_only_once_it_has_listened(tmp_path, monkeypatch):
    station = left_after_watching(tmp_path, monkeypatch)
    monkeypatch.setattr(type(station.account), "mode", "owner")
    station.group._state = SimpleNamespace(
        ready=False, node_id="n1", flown_by=lambda camera, but="": "", has_stations=lambda: True
    )
    station.group._clock = lambda: station.now[0]
    station.group._listening_from = station.now[0]
    station.now[0] += 60
    assert station.drone.elsewhere("c1"), "its server is not open"
    station.group._state.ready = True
    assert not station.drone.elsewhere("c1")


def test_not_known_whether_we_steered_is_our_drone(tmp_path, monkeypatch):
    def broken(camera):
        raise RuntimeError

    for who in (None, broken, lambda camera: False):
        station = Group(tmp_path, monkeypatch)
        if who is not None:
            station.watched(who)
        station.open()
        station.says(True)
        station.leave()
        assert station.drone.flies()


def test_the_silent_drone_is_named_as_on_the_home_screen(tmp_path, monkeypatch):
    station = Group(tmp_path, monkeypatch)
    station.open()
    station.says(True)
    assert station.drone.silent() == ""
    station.leave()
    text = station.drone.silent()
    assert "«Беркут»" in text and "мовчить" in text and "закрийте й відкрийте станцію" in text
    station.now[0] += 1
    station.open("c2")
    station.says(None)
    station.now[0] += 1
    station.says(True)
    station.leave()
    assert station.drone.device() == "c2" and station.drone.silent() == armed_memory.SILENT, "no name: none is made up"

    from backend import Station as Backend

    blockers = SimpleNamespace(_update_blockers=[], _armed=False, _recording=False, _streaming=False)
    Backend.addUpdateBlocker(blockers, station.drone.silent, station.drone.silent)
    assert armed_memory.SILENT in Backend.canInstallUpdate(blockers)[1]


def test_a_blocker_whose_words_fail_still_holds_the_update():
    from backend import Station as Backend

    def broken():
        raise RuntimeError

    for active in (lambda: True, broken):
        blockers = SimpleNamespace(_update_blockers=[], _armed=False, _recording=False, _streaming=False)
        Backend.addUpdateBlocker(blockers, broken, active)
        allowed, why = Backend.canInstallUpdate(blockers)
        assert not allowed and "станція зайнята" in why


def test_the_drone_that_is_silent_is_told_with_both_ways_out(tmp_path):
    """Fourth review, N4: «вимкніть мотори» helps nobody whose drone lies there with its battery off."""
    from account import AccountRuntime

    station = Station()
    assert not station.drone.silent()
    station.says(True)
    assert station.drone.flies() and not station.drone.silent(), "it is heard: seen armed now"
    station.says(None)
    assert station.drone.silent()
    text = armed_memory.SILENT
    assert "мовчить" in text and "відкрийте цю камеру ще раз" in text and "закрийте й відкрийте станцію" in text

    account = AccountRuntime(tmp_path / "accounts.json")
    account.createPerson("Сокіл", "s@x.com", "sokil-pass")
    account.droneArmed, account.droneSilent = station.drone.flies, station.drone.silent
    for why in (
        account.whyNotSwitch(),  # another server, and «Видалити акаунт назавжди»
        account.switchAccount(account.personId, ""),
        account.removePerson(account.personId, "sokil-pass"),
    ):
        assert why == text + "."
    station.says(True)
    assert "Мотори увімкнено" in account.whyNotSwitch()


def test_the_update_says_the_same_about_a_silent_drone():
    from source_text import startup_text

    source = startup_text()
    assert "addUpdateBlocker('автопілот озброєний', lambda: drone_armed() and not armed_drone.silent())" in source
    assert "addUpdateBlocker(armed_drone.silent, armed_drone.silent)" in source
    assert "armed_drone = armed_memory.of_station(telemetry, account, d, group)" in source
    assert "account.droneSilent = armed_drone.silent" in source
    assert "armed_drone.elsewhere.only_watches = camera_agent.video_elsewhere" in source
    assert "armed_drone.elsewhere.flown_elsewhere = lambda c: (" in source
    assert "camera_agent.flown_word(c) == 'fresh' and not camera_agent.flown_unsure(c)" in source
    assert "armed_drone.whose = lambda: fc_link.stream_device or d.activeId" in source, "whose data the readers hear"


def test_every_step_that_restarts_the_station_or_gives_the_port_asks_it():
    from source_text import startup_text

    source = startup_text()
    assert "drone_armed = armed_drone.flies" in source and "telemetry.changed.connect(armed_drone.note)" in source
    assert "account.droneArmed = drone_armed" in source and "or drone_armed()" in source
