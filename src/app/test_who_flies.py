"""While one station flies a camera, the logins of any other station to it are counted here, second by second (bench
2.1.54-rc15: a station outside the group was started, and its 9 logins in 5 s took the pilot's second video to 1-6 fps)."""

import json
import re
import time

import camera_agent as ca
import camera_guard
import camera_inspect
import camera_reflash
import firmware_pin
import pytest
import who_flies
from camera_setup import SetupError
from camera_touch import CameraTouch
from PySide6.QtCore import QCoreApplication
from test_control_handover import CamShell, World, pilot_and_reader, station

JOBS = ("address", "facts", "guard", "check", "controller")  # what the home screen does on a camera by itself


class Camera:
    """A camera on the network: its logins by time, and its pilot's station, which goes on talking to its agent."""

    def __init__(self, world):
        self.world, self.logins, self.boot = world, [], 500.0
        self.reachable = self.lets_in = self.pilot_talks = True
        world.uptime = lambda at: int(at - self.boot)

    def shell(self, make, who):
        if not self.reachable:
            raise SetupError("unreachable")
        self.logins.append((self.world.now, who))
        if not self.lets_in:
            raise SetupError("no-access")
        return make()

    def tick(self, now):
        self.world.now = now
        agent = self.world.agent
        if agent is not None and self.pilot_talks and agent.pilot in agent.slots:
            agent.slots[agent.pilot]["heard"] = now

    def since(self, at):
        return [who for when, who in self.logins if when >= at]


class Bench:
    def __init__(self, tmp_path, monkeypatch):
        self.tmp, self.now, self.cameras, self.stations = tmp_path, 1000.0, {}, 0
        monkeypatch.setattr(ca.time, "monotonic", lambda: self.now)

    def wait(self, seconds):
        self.now += seconds
        for camera in self.cameras.values():
            camera.tick(self.now)

    def flown(self, device):
        """A camera station A flies; B has watched it. → (camera, A, B)"""
        folder = self.tmp / device
        folder.mkdir()
        world, (a, *_), (b, *_) = pilot_and_reader(folder)
        for one in (a, b):
            one.wait = self.wait
            one._status_timer.stop()  # real seconds of a busy PC: A would say its own screen over the one the test set
        self.cameras[device] = Camera(world)
        return self.cameras[device], a, b

    def empty(self, device):
        """A camera with no agent of ours running."""
        self.cameras[device] = Camera(World())
        return self.cameras[device]

    def start(self, vault=None, active="", secret=b"b" * 32, done=(), kept=None):
        """A station's start, by its real start(), with what the last one kept. Nothing of it is opened."""
        self.stations += 1
        folder = self.tmp / f"start{self.stations}"
        folder.mkdir()
        first = next(iter(self.cameras.values()))
        c, *_ = station(folder, first.world, "ПК Б", secret, 0x40 + 9 * self.stations)
        shells = {}

        def shell_for(host, who="agent"):
            camera = self.cameras[host]
            if host not in shells:
                shells[host] = CamShell(camera.world)
            return camera.shell(lambda: shells[host], who)

        c._shell_for, c.shell_for = shell_for, shell_for
        c._connections.control_host = lambda d: d if d in self.cameras and self.cameras[d].reachable else ""
        c._devices.activeId, c.wait = active, self.wait
        if vault is not None:
            c._vault = vault
        if kept is not None:
            c._settings_path.write_text(json.dumps(kept), encoding="utf-8")
            c._load()
        c.start()
        c.done = set(done)
        self.run(c, 0)
        return c

    def run(self, c, seconds, every=1):
        """The station's own rounds: the agent's look (5 s), its questions, and each job of the home screen once."""
        end = self.now + seconds
        while True:
            for camera in self.cameras.values():
                camera.tick(self.now)
            if c._reader or c._session:
                c._ask_status()
                c._read_answers()
            if round(self.now) % 5 == 0:
                c._ensure()
            for device, camera in self.cameras.items():
                for job in JOBS:
                    if (device, job) in c.done or not camera.reachable or c.leave_alone(device):
                        continue
                    c.done.add((device, job))
                    try:
                        c.shell_for(device, job)
                    except SetupError:
                        pass
            QCoreApplication.processEvents()
            if self.now >= end:
                return
            self.now += every


@pytest.fixture
def bench(tmp_path, monkeypatch):
    return Bench(tmp_path, monkeypatch)


def test_a_station_that_never_saw_the_camera_asks_once(bench):
    cam, *_ = bench.flown("cam")
    c = bench.start(secret=b"n" * 32)
    bench.run(c, 30)
    assert cam.since(0) == ["agent"] and c.done == set()


def test_a_viewer_started_three_times_in_a_row(bench):
    """Review of 2318d7a7, 1: a viewer keeps no home camera, so nothing asked and nothing waited."""
    cam, _a, c = bench.flown("cam")
    vault = c._vault
    counts = []
    for _ in range(3):
        c.close()
        at = bench.now = bench.now + 10
        c = bench.start(vault)
        bench.run(c, 30)
        assert c.done == set()
        counts.append(len(cam.since(at)))
    assert counts == [1, 1, 1]


def test_a_station_that_flew_it_once_started_three_times_in_a_row(bench):
    """Its parked key is tried first, without a login; the second and the third start no longer have it."""
    cam, _a, b = bench.flown("cam")
    record = {"device": "cam", "host": "cam", "key": "33" * 16, "epoch": 1, "parked": True, "control": "0"}
    b._vault.put(ca.VAULT_KEY, json.dumps(record).encode())
    vault, counts, c = b._vault, [], None
    for _ in range(3):
        if c is not None:
            c.close()
        at = bench.now = bench.now + 10
        c = bench.start(vault)
        bench.run(c, 30)
        assert c.done == set()
        counts.append(len(cam.since(at)))
    assert counts == [2, 1, 1], "the question, and its own key put there to read on without logins"


def test_two_cameras_and_only_one_is_flown(bench):
    """Review of 2318d7a7, 2: any camera the station knows, not only the one it used last."""
    cam, _a, b = bench.flown("cam")
    other = bench.empty("other")
    c = bench.start(b._vault)
    bench.run(c, 30)
    assert cam.since(0) == ["agent"]
    assert sorted(x for x in other.since(0) if x != "agent") == sorted(JOBS), "the free one is prepared as ever"
    assert other.since(0)[0] == "agent" and len(other.since(0)) == 1 + len(JOBS)


def test_the_camera_settings_of_another_camera_are_open(bench):
    cam, _a, b = bench.flown("cam")
    bench.empty("other")
    c = bench.start(b._vault)
    c._watch = "other"
    bench.run(c, 30)
    assert cam.since(0) == ["agent"]


def reader_at_home(bench):
    cam, a, b = bench.flown("cam")
    record = {"device": "cam", "host": "cam", "key": "33" * 16, "epoch": 1, "parked": True, "control": "0"}
    b._vault.put(ca.VAULT_KEY, json.dumps(record).encode())
    c = bench.start(b._vault)
    bench.run(c, 30)
    assert c._reader and c._device == "cam"
    return cam, a, c


def test_this_stations_link_falls_silent_for_long_and_returns(bench):
    """Review of 2318d7a7, 3: all held logins went off the moment the link was back, in mid-flight."""
    cam, _a, c = reader_at_home(bench)
    bench.run(c, 300)  # a long flight: the word comes with the agent's answers, without logins
    at = bench.now
    cam.reachable = False
    cam.world.cut[id(c._sock)] = True
    bench.run(c, 40)
    assert not c._reader and cam.since(at) == []
    cam.reachable = True
    cam.world.cut.clear()
    bench.run(c, 30)
    assert cam.since(at) == [] and c.done == set()
    bench.run(c, 170)
    assert cam.since(at) == ["agent", "agent"] and c._reader, "asked again, and joined again"


def test_a_silence_longer_than_the_word_holds(bench):
    cam, _a, c = reader_at_home(bench)
    at, cam.reachable = bench.now, False
    cam.world.cut[id(c._sock)] = True
    bench.run(c, 400)
    cam.reachable = True
    bench.run(c, 30)
    assert 1 <= len(cam.since(at)) <= 2 and set(cam.since(at)) == {"agent"} and c.done == set()


def test_the_camera_restarts_in_flight(bench):
    cam, _a, c = reader_at_home(bench)
    agent, session, at = cam.world.agent, cam.world.session_file, bench.now
    cam.world.agent, cam.world.session_file, cam.reachable = None, "", False
    bench.run(c, 15)
    cam.reachable, cam.boot = True, bench.now - 10
    bench.run(c, 30)  # nobody is named there until the pilot's station has put its agent back
    assert cam.since(at) == [] and c.done == set()
    cam.world.agent, cam.world.session_file = agent, session
    bench.run(c, 200)
    assert set(cam.since(at)) <= {"agent"} and len(cam.since(at)) <= 2 and c.done == set()


def test_the_word_is_asked_while_the_camera_has_just_restarted_in_flight(bench):
    """The word has run out, and the camera asked names nobody: it restarted after it was last seen flown."""
    cam, *_ = bench.flown("cam")
    c = bench.start(secret=b"n" * 32)
    bench.run(c, 145)
    agent, session = cam.world.agent, cam.world.session_file
    cam.boot, cam.world.agent, cam.world.session_file = bench.now, None, ""
    bench.run(c, 30)
    cam.world.agent, cam.world.session_file = agent, session
    bench.run(c, 100)
    assert c.done == set() and set(cam.since(0)) == {"agent"} and len(cam.since(0)) <= 4


def test_a_way_that_appears_after_half_a_minute(bench):
    """Review of 2318d7a7, 4: the wait is counted from when the camera became reachable."""
    cam, _a, b = bench.flown("cam")
    cam.reachable = False
    c = bench.start(b._vault)
    bench.run(c, 30)
    cam.reachable = True
    bench.run(c, 30)
    assert cam.since(0) == ["agent"] and c.done == set()


def test_a_camera_that_does_not_answer_the_question_is_waited_for_12_s(bench):
    cam = bench.empty("cam")
    cam.reachable = False
    c, tries = bench.start(), []
    cam.reachable = True

    def dead(host, who="agent"):
        tries.append(bench.now)
        raise SetupError("unreachable")

    c._shell_for, began = dead, bench.now
    while c.leave_alone("cam"):
        bench.now += 1
        assert bench.now - began <= who_flies.WAIT_S
    assert bench.now - began == who_flies.WAIT_S and len(tries) <= 5
    bench.now += 1
    assert not c.leave_alone("cam"), "not held again"


def test_nobody_flies(bench):
    """The pilot's station sits on its home screen, or is gone."""
    for name, home, talks in (("home", True, True), ("gone", False, False)):
        cam, a, _b = bench.flown(name)
        cam.world.agent.home, cam.pilot_talks = home, talks
        if not talks:
            cam.world.agent.slots[cam.world.agent.pilot]["heard"] = bench.now - ca.TAKEOVER_S - 1
    c = bench.start(secret=b"n" * 32)
    bench.run(c, 1)
    assert c.done == {(d, j) for d in ("home", "gone") for j in JOBS}, "no delay"


@pytest.mark.parametrize("what", ("foreign", "older", "no-access"))
def test_a_camera_that_cannot_say_is_looked_at_as_before(bench, what):
    """Review of 2318d7a7, 5: another firmware, an agent before 2.1.54, a password that does not fit."""
    if what == "older":
        cam, *_ = bench.flown("cam")
        cam.world.agent.says_who = False
    else:
        cam = bench.empty("cam")
        cam.lets_in = what != "no-access"
    cam.boot = bench.now - 500
    c = bench.start(secret=b"n" * 32)
    bench.run(c, 1)
    assert c.done == {("cam", j) for j in JOBS}
    bench.run(c, 120)
    assert len([x for x in cam.since(0) if x == "agent"]) <= 4


def test_the_camera_opened_here_and_this_stations_own_agent_are_never_held(bench):
    cam, a, b = bench.flown("cam")
    assert not a.leave_alone("cam"), "its pilot"
    c = bench.start(b._vault)
    bench.run(c, 10)
    assert c.leave_alone("cam")
    at = bench.now
    c._devices.activeId = "cam"
    c._active_changed()
    assert not c.leave_alone("cam")
    c._ensure()
    assert c._reader and len(cam.since(at)) <= 2, "joined at once, as ever"


def test_the_images_own_agent_of_a_flown_camera_is_no_word_about_who_flies(bench):
    """This station prepared the camera, so the agent its image starts after a restart in flight answers to it."""
    cam, _a, c = reader_at_home(bench)
    c._end_reader()
    c._session, c._reader, c._boot_agent, c._adopting_until = True, False, True, 0.0
    assert c._has_answer() and c.leave_alone("cam")
    bench.now += who_flies.FLOWN_S[0]
    c._who.heard("cam", False, 500)
    assert not c.leave_alone("cam")


def test_who_took_the_drone_over_is_not_held(bench):
    """Its former pilot's station goes on; this one is the pilot now and its own camera is never «flown by another»."""
    cam, _a, c = reader_at_home(bench)
    assert c.leave_alone("cam")
    c._devices.activeId = "cam"
    c._active_changed()
    cam.world.agent._to(c.own_id())
    for _ in range(4):
        bench.now += 0.5
        cam.tick(bench.now)
        c._ask_status()
        c._read_answers()
    assert not c._reader and not c.leave_alone("cam")
    c._devices.activeId = ""
    c._active_changed()
    assert not c.leave_alone("cam"), "nor on the home screen afterwards"


def test_an_armed_drone_whose_pilot_fell_silent_is_still_flown_and_can_be_taken_over(bench):
    """Review of 68c8be22, 2: after 20 s of silence all five jobs logged in at once, in the very moment a person here may
    be taking the drone over."""
    cam, _a, c = reader_at_home(bench)
    cam.world.agent.armed = True
    bench.run(c, 20)
    at, cam.pilot_talks = bench.now, False
    bench.run(c, 40)
    assert cam.since(at) == [] and c.done == set() and c.pilot_notes("cam")
    assert c._reader and c.canTakeOver, "a person may take it, as ever"
    c._devices.activeId = "cam"
    c._active_changed()
    assert not c.leave_alone("cam") and c.canTakeOver
    c._devices.activeId = ""
    cam.world.agent.armed = False
    bench.run(c, 2)
    assert not c.leave_alone("cam"), "known on the ground and nobody is there: free"


@pytest.mark.parametrize("read", (True, False))
def test_a_silent_pilot_of_a_drone_whose_arm_state_is_not_known_still_flies_for_20_minutes(bench, read):
    """Third review, 1: CRSF never says «armed», and MSP says it only while the pilot asks. Who reads the agent, and who
    reads only the camera's note, take it for flown; a crashed station does not hold the camera for ever."""
    if read:
        cam, _a, c = reader_at_home(bench)
    else:
        cam, *_ = bench.flown("cam")
        c = bench.start(secret=b"n" * 32)
        c._watch = "x"  # another camera's ⚙ is open: nobody here joins this one's agent
    agent = cam.world.agent
    agent.armed, agent.steered = None, True
    bench.run(c, 20)
    at, cam.pilot_talks = bench.now, False
    bench.run(c, 60)
    assert c.done == set() and c.flown_by_other("cam")
    assert cam.since(at) == ([] if read else cam.since(at)[:1]) and set(cam.since(at)) <= {"agent"}
    if read:
        assert c.pilot_notes("cam") and c.canTakeOver, "a person may take it, as ever"
    if not read:  # opened by a person who wants to take it: joined and taken as ever
        d = bench.start(secret=b"m" * 32, active="cam", done={("cam", j) for j in JOBS})
        bench.run(d, 30)
        assert d._reader and d.canTakeOver and not d.leave_alone("cam")
        del cam.logins[-len(cam.since(at)) :]
    last = at if read else 1000  # when this station last knew him heard: the note was read at the start
    bench.run(c, last + who_flies.FLIGHT_S - 10 - bench.now, 5)
    assert c.done == set() and len(cam.since(at)) <= (0 if read else 3)
    bench.run(c, 200, 5)
    assert c.done == {("cam", j) for j in JOBS}, "the end: looked at as ever"
    if read:
        assert c.canTakeOver
        c._devices.activeId = "cam"
        c._active_changed()
        assert c.canTakeOver and not c.leave_alone("cam")


def test_a_pilot_who_left_the_controls_off_and_closed_the_station_does_not_fly(bench):
    cam, _a, c = reader_at_home(bench)
    agent = cam.world.agent
    agent.armed, agent.steered, cam.pilot_talks = None, True, False
    agent.slots[agent.pilot]["heard"] = bench.now - 25
    c._ask_status()
    c._read_answers()
    assert c._heard_flown()
    c._status["control"] = False
    assert not c._heard_flown(), "as the camera's note: fly=0"


def crashed(cam, a):
    """Station A stops with no goodbye: its settings and its key store stay as they are. → its next start's vault"""
    a._ensure_timer.stop()
    kept, secrets = json.loads(a._settings_path.read_text(encoding="utf-8")), a._vault
    return kept, secrets


@pytest.mark.parametrize("armed", (True, None))
def test_the_silent_pilot_is_this_very_station(bench, armed):
    """Closed by a crash in flight and started again: its own drone is not «flown by another»."""
    cam, a, _b = bench.flown("cam")
    agent = cam.world.agent
    agent.armed, agent.steered, cam.pilot_talks = armed, True, False
    kept, secrets = crashed(cam, a)
    assert kept["steering"] is True and secrets.get(ca.VAULT_KEY)
    agent.slots[agent.pilot]["heard"] = bench.now - 25
    c = bench.start(secrets, kept=kept)
    assert not c.leave_alone("cam")
    other = bench.start(secret=b"n" * 32)
    assert other.leave_alone("cam")


@pytest.mark.parametrize("armed", (True, None))
@pytest.mark.parametrize("then", ("nothing", "flew another camera"))
def test_a_station_that_gave_the_drone_away_and_was_restarted_leaves_its_silent_pilot_alone(bench, armed, then):
    """Fourth review, 1: the camera's session still named the station that had started the agent."""
    cam, a, b = bench.flown("cam")
    agent, me = cam.world.agent, a._me()
    a.offerTo(b._me())
    b._ask_status()
    b._read_answers()
    b.acceptOffer()
    b._read_answers()
    a._ask_status()
    a._read_answers()
    assert a.controlRole == "reader" and agent.pilot == b._me()
    cam.world.session_file = re.sub(r"(?m)^owner=.*$", "owner=" + me, cam.world.session_file)  # B could not write it
    kept, secrets = crashed(cam, a)
    assert not kept.get("steering")
    if then != "nothing":
        kept["steering"] = True
        record = {"device": "other", "host": "other", "key": "33" * 16, "epoch": 1}
        secrets.put(ca.VAULT_KEY, json.dumps(record).encode())
    agent.armed, agent.steered, cam.pilot_talks = armed, True, False
    agent.slots[agent.pilot]["heard"] = bench.now - 25
    at = len(cam.logins)
    c = bench.start(secrets, secret=b"a" * 32, kept=kept)
    bench.run(c, 30)
    assert c.leave_alone("cam") and c.done == set()
    assert set(who for _when, who in cam.logins[at:]) == {"agent"} and len(cam.logins) - at <= 2


def test_the_notes_come_back_soon_after_a_long_flight_of_another(bench):
    """Third review, 3: the word holds for 10 minutes then, and a camera without notes restarts its network in 3."""
    from camera_guard import RESTART_NET_S

    cam, *_ = bench.flown("cam")
    c = bench.start(secret=b"n" * 32)
    c._watch = "x"
    bench.run(c, 451)
    assert c.pilot_notes("cam")
    at, cam.pilot_talks = bench.now, False
    cam.world.agent.home = True
    while c.pilot_notes("cam"):
        bench.now += 5
        cam.tick(bench.now)
        assert bench.now - at < RESTART_NET_S
    assert c.flown_by_other("cam"), "the other jobs go by the word"


def test_an_older_agent_is_not_asked_every_45_s(bench):
    """Third review, 4."""
    cam, *_ = bench.flown("cam")
    cam.world.agent.says_who, cam.boot = False, 500.0
    c = bench.start(secret=b"n" * 32, done={("cam", j) for j in JOBS})
    c._watch = "x"
    for _ in range(120):
        bench.run(c, 5)
        c.leave_alone("cam")
    assert cam.since(0) == ["agent"] * 3


@pytest.mark.parametrize("through", ("login", "open session"))
def test_the_login_that_asks_who_flies_reads_the_version_too(bench, through):
    """Third review, 2."""
    cam, *_ = bench.flown("cam")
    cam.world.release = "BUILD_OPTION=uhyliant\nUHYLIANT_VERSION=2.1.1"
    c = bench.start(secret=b"n" * 32, done={("cam", j) for j in JOBS})
    c._who._cameras.clear()
    at, told = len(cam.logins), []
    c.release_told = lambda device, text: told.append((device, text, c.flown_by_other(device)))
    if through == "open session":
        c.through_open_session = lambda host, work: work(CamShell(cam.world))
    c.leave_alone("cam")
    QCoreApplication.processEvents()
    assert told == [("cam", cam.world.release, True)]
    assert len(cam.logins) - at == (1 if through == "login" else 0)


def test_our_camera_without_a_word_is_asked_again_soon_another_firmware_is_not(bench):
    """Review of 68c8be22, 5: its agent did not run for a moment, and for 10 minutes nobody looked who flies it."""
    for name, ours in (("ours", True), ("foreign", False)):
        cam = bench.empty(name)
        cam.boot, cam.world.ours = bench.now - 500, ours
    c = bench.start(secret=b"n" * 32)
    for d in ("ours", "foreign"):
        assert not c.leave_alone(d)
    flown, *_ = bench.flown("x")
    for d in ("ours", "foreign"):
        bench.cameras[d].world.agent = flown.world.agent
    bench.now += 60
    flown.tick(bench.now)
    assert c.leave_alone("ours") and not c.leave_alone("foreign")


def test_the_jobs_wait_for_the_word_but_being_asked_is_not_being_flown(bench):
    """Review of 68c8be22, 1: the two are told apart from memory alone."""
    cam, *_ = bench.flown("cam")
    c = bench.start(secret=b"n" * 32)
    c._who._cameras.clear()
    run, c._run, late = c._run, lambda work, refused: late.append(work), []
    assert not c.being_asked("cam") and not c.flown_by_other("cam"), "nobody wanted to know yet"
    assert c.leave_alone("cam") and c.being_asked("cam") and not c.flown_by_other("cam")
    late.pop()()
    c._run = run
    assert c.leave_alone("cam") and c.flown_by_other("cam") and not c.being_asked("cam")
    at = bench.now
    bench.now += 1000
    assert not c.flown_by_other("cam") and not c.being_asked("cam") and cam.since(at + 1) == [], "looking asks nothing"


class Home:
    """What the home screen does by itself, at its real periods, second by second."""

    def __init__(self, bench, c, monkeypatch, kept=True):
        self.bench, self.c, self.last, self.guard = bench, c, next(iter(bench.cameras)), False
        self.pending, self.looked, self.checked, self.searched = set(bench.cameras), {}, {}, {}
        self.later = set()
        monkeypatch.setattr(camera_inspect, "read_facts", lambda session: {})
        self.pool = camera_inspect.InspectorPool(lambda h: [("root", "x")], lambda h, u, p: c.shell_for(h, "facts"))
        if kept:
            c.through_open_session = self.pool.through_open

    def free(self, device):
        return not (self.c.flown_by_other(device) or self.c.being_asked(device))

    def second(self, t):
        c, now = self.c, self.bench.now
        for d in self.bench.cameras:
            if d in self.pending and self.free(d) and not c.leave_alone(d):  # the video's address
                self.pending.discard(d)
                c.shell_for(d, "address")
            if t % 5 == 0 and not c.leave_alone(d):  # its facts, over one open session
                assert self.pool.inspect(d)["state"] == "read"
            if t % 20 == 0 and d == self.last and not c.pilot_notes(d) and not self.guard:  # the guard's notes
                self.guard = True
                c.shell_for(d, "guard")
            due = now - self.checked.get(d, -1e9) >= 300 or d in self.later
            if (t % 10 == 0 or d in self.later and self.free(d)) and due:  # the check every 5 minutes
                self.later.add(d)
                if not c.leave_alone(d):
                    self.later.discard(d)
                    self.checked[d] = now
                    c.shell_for(d, "check")
        if t % 30 == 0:  # the search of a flight controller, one camera at a time
            for d in self.bench.cameras:
                if now - self.searched.get(d, -1e9) < 600 or c.leave_alone(d):
                    continue
                self.searched[d] = now
                c.shell_for(d, "controller")
                break


JOBS_10_MIN = {"address": 1, "facts": 1, "guard": 1, "check": 2, "controller": 1}


@pytest.mark.parametrize(
    "case, flown, free",
    [
        ("flown", {"agent": 3, "guard": 1}, None),
        ("flown, read by this station", {"agent": 2}, None),
        ("free", None, {"agent": 1, **JOBS_10_MIN}),
        ("flown and free", {"agent": 3, "guard": 1}, {"agent": 1, **JOBS_10_MIN, "guard": 0}),
        ("free and free", None, {"agent": 1, **JOBS_10_MIN}),
        ("free, its open session not used", None, {"agent": 18, **JOBS_10_MIN}),  # what the reviewer's probe counted
    ],
)
def test_the_logins_of_ten_minutes(bench, monkeypatch, case, flown, free):
    """Review of 68c8be22, 4: a flown camera was asked every 150 s, a free one 20 times."""
    vault = None
    if flown:
        _cam, _a, b = bench.flown("cam")
        if "read" in case:
            record = {"device": "cam", "host": "cam", "key": "33" * 16, "epoch": 1, "parked": True, "control": "0"}
            b._vault.put(ca.VAULT_KEY, json.dumps(record).encode())
            vault = b._vault
    for name in ("other",) * case.count("free") if flown else ("one", "two")[: case.count("free")]:
        cam, *_ = bench.flown(name)
        cam.world.agent.home = True  # its pilot's station sits on the home screen
    once = {(d, j) for d in bench.cameras for j in JOBS}  # these run below, at their real periods
    c = bench.start(vault, secret=b"b" * 32 if vault else b"n" * 32, done=once)
    home = Home(bench, c, monkeypatch, kept="not used" not in case)
    for t in range(600):
        home.second(t)
        bench.run(c, 1)
    counts = {d: {who: cam.since(0).count(who) for who in ("agent", *JOBS)} for d, cam in bench.cameras.items()}
    print(case, {d: (sum(n.values()), n) for d, n in counts.items()})
    for d, n in counts.items():
        want = dict(flown if d == "cam" else free)
        if d == "two":
            want["guard"] = 0  # the notes are for the camera used last
        assert n == {who: want.get(who, 0) for who in n}, d


# --- what the camera's note means ---------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "note, flown",
    [
        ("w_armed=1\nw_at=99\nw_fly=1\nw_pilot=a", True),
        ("w_armed=0\nw_at=99\nw_fly=0\nw_pilot=a", True),  # its flight screen is open
        ("w_armed=0\nw_at=99\nw_fly=0\nw_pilot=a\nw_paused=1", False),  # its home screen
        ("w_armed=u\nw_at=99\nw_fly=1\nw_pilot=a\nw_paused=1", True),  # «Авто»'s pause on a weak link
        ("w_armed=1\nw_at=99\nw_fly=0\nw_pilot=", True),  # in the air, its pilot silent
        ("w_armed=0\nw_at=99\nw_fly=0\nw_pilot=", False),
        ("w_armed=u\nw_at=99\nw_fly=1\nw_pilot=", True),  # not known, and he was steering when he fell silent
        ("w_armed=u\nw_at=99\nw_fly=0\nw_pilot=", False),
        ("w_armed=u\nw_at=80\nw_fly=1\nw_pilot=", False),
        ("w_armed=1\nw_at=99\nw_fly=1\nw_pilot=me", False),
        ("w_armed=1\nw_at=80\nw_fly=1\nw_pilot=a", False),  # an agent that no longer runs
        ("w_armed=1\nw_at=99", None),  # before 2.1.54
        ("", None),
    ],
)
def test_the_note(note, flown):
    assert who_flies.judge(f"w_now=100\n{note}\n", "me") == (flown, 100)


def test_an_answer_cut_off_says_nothing():
    assert who_flies.judge("", "me") == (None, None)
    assert who_flies.judge("w_now=20\n", "me") == (False, 20), "just started: its agent has not written yet"


def test_the_rule_is_one_for_the_note_and_for_the_agents_answers():
    assert who_flies.flies(True, False, False), "armed: whatever the silence"
    assert who_flies.flies(None, True, True) and who_flies.flies(False, True, False, steered=True)
    assert who_flies.flies(None, False, False, steered=True), "not known, and steered until the silence"
    assert not who_flies.flies(False, False, True, steered=True) and not who_flies.flies(None, True, False)


def test_a_long_flight_is_asked_about_ever_more_seldom(monkeypatch):
    now, asked = [0.0], []
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    w = who_flies.WhoFlies(lambda d: "h", lambda d, h: (asked.append(now[0]), w.heard(d, flown[0], 5000)))
    flown = [True]
    for now[0] in range(0, 3600, 5):
        assert w.word("a") is True
    assert asked == [0, 150, 450, 1050, 1650, 2250, 2850, 3450]
    flown[0], now[0] = False, 4100
    assert w.word("a") is False
    flown[0], now[0] = True, 4200
    assert w.word("a") is True
    now[0] += 151
    assert w.word("a") is True and asked[-1] == now[0], "a new flight: from the start"


def test_the_words_outlast_the_rounds_that_need_them():
    """The flight controller is searched every 30 s, and «nobody flies» ran out at that very second, every time."""
    import camera_agent
    import fc_link

    assert who_flies.FREE_S > fc_link.SURVEY_TICK_MS / 1000 + 3
    assert who_flies.SILENT_S > who_flies.FREE_S and who_flies.WAIT_S < camera_agent.TAKEOVER_S


def test_one_question_for_all_who_want_to_know(monkeypatch):
    now, asked = [0.0], []
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    w = who_flies.WhoFlies(lambda d: "h", lambda d, h: asked.append(d))
    assert [w.word("a") for _ in range(9)] == [None] * 9 and asked == ["a"]
    w.heard("a", True, 500)
    now[0] = who_flies.FLOWN_S[0] - 1
    assert w.word("a") is True and asked == ["a"]
    now[0] += 2
    assert w.word("a") is None and w.word("a") is None and asked == ["a", "a"], "renewed once, still held meanwhile"
    w.heard("a", False, 700)
    assert w.word("a") is False and not w.flown("a") and w.word("b") is None


@pytest.mark.parametrize(
    "answer",
    (
        (0, "BUILD_OPTION=uhyliant\nUHYLIANT_VERSION=2.1.5"),  # of 2.1.54: the link broke in the middle of a number
        (1, f"BUILD_OPTION=uhyliant\nUHYLIANT_VERSION=2.1.1\n\n{firmware_pin.RELEASE_END}\n"),
        (0, ""),
    ),
)
def test_a_version_that_came_in_part_is_not_believed(bench, answer):
    """Fourth review, 3."""
    cam, *_ = bench.flown("cam")
    cam.world.cut_release = answer
    c, told = bench.start(secret=b"n" * 32, done={("cam", j) for j in JOBS}), []
    c._who._cameras.clear()
    c.release_told = lambda device, text: told.append(text)
    assert c.leave_alone("cam")
    QCoreApplication.processEvents()
    assert told == [] and c.flown_by_other("cam"), "who flies is believed all the same"


def home_card(bench, cam, c):
    """The home screen's card of an outdated camera, with the real answers of the agent side (startup_cameras)."""
    import test_camera_prepare as t

    cam.world.release = t.OLD_RELEASE
    item = t.camera_item(id="cam", openipcIdentity={"prepared": {"v": t.VERSION, "id": "x"}})
    prep, _devices = t.make(
        t.Camera(release=t.OLD_RELEASE), items=[item], presence=lambda d: "online", flying=lambda d: False
    )
    for name in ("leave_alone", "flown_by_other", "being_asked", "flown_word", "ask_who_flies"):
        setattr(prep, name, getattr(c, name))
    c.release_told, c.flyer_told = prep.release_told, prep.flyer_told
    c._who._cameras.clear()
    prep.look()
    return prep


@pytest.mark.parametrize("armed", (True, None))
@pytest.mark.parametrize("gone", (0, 60, 149, 151, 300))
def test_a_person_outside_the_group_opens_the_outdated_camera_and_takes_the_drone(bench, armed, gone):
    """Fourth review, 2: the pilot's station is gone, his drone is in the air, and nobody else could even look."""
    cam, *_ = bench.flown("cam")
    agent = cam.world.agent
    agent.armed, agent.steered = armed, True
    c = bench.start(secret=b"n" * 32, done={("cam", j) for j in JOBS})
    prep = home_card(bench, cam, c)
    prep.check()
    QCoreApplication.processEvents()
    assert prep.updateFor("cam") and not prep.blockFor("cam").get("state")
    bench.run(c, 5)
    cam.pilot_talks = gone == 0
    for _ in range(gone):  # nobody asks the camera meanwhile
        bench.now += 1
        cam.tick(bench.now)
        assert not prep.blockFor("cam").get("state"), "«▶» is never shut meanwhile"
    at, flights = len(cam.logins), []
    prep.flyNow.connect(flights.append)
    waits = prep.askFirst("cam")
    QCoreApplication.processEvents()
    assert waits is (gone > 145) and flights == (["cam"] if waits else []) and len(cam.logins) - at == waits
    c._devices.activeId = "cam"
    c._ready_to_steer = lambda kind=None: ""
    bench.run(c, 10)
    assert c.controlRole == "reader" and c.canTakeOver is (gone > 0)
    c.takeOver()
    bench.run(c, 2)
    assert (agent.pilot == c._me()) is (gone > 0) and c.enabled is (gone > 0)


def test_the_press_hears_that_the_drone_has_landed(bench):
    cam, *_ = bench.flown("cam")
    agent = cam.world.agent
    agent.armed, agent.steered = True, True
    c = bench.start(secret=b"n" * 32, done={("cam", j) for j in JOBS})
    prep, flights = home_card(bench, cam, c), []
    prep.flyNow.connect(flights.append)
    prep.check()
    QCoreApplication.processEvents()
    agent.armed, agent.steered, cam.pilot_talks = False, False, False
    bench.now += 200
    cam.tick(bench.now)
    assert prep.askFirst("cam") is True
    QCoreApplication.processEvents()
    assert flights == [] and prep.blockFor("cam")["state"] == "update"


def wired(c, job):
    """What startup_cameras gives to the flash and to the restart."""
    job.flown_by_other = lambda _device: c.flown_by_other("cam")
    job.flown_unsure = lambda _device: c.flown_unsure("cam")
    job.note_flown = lambda _device, shell, **own: c.note_flown("cam", shell, **own)
    if hasattr(job, "restart_held"):
        job.restart_held, job.answers_here = c.restart_held, c.answers_here
    return job


def flash(tmp_path, monkeypatch, cam, c, name):
    """«Прошити» on this station, the whole way; the camera answers with its real note. → was it written"""
    from test_camera_touch import reflash_of

    folder = tmp_path / name
    folder.mkdir()
    reflash, order = reflash_of(folder, monkeypatch)
    plain = reflash._shell

    def shell(*a):
        session = plain(*a)
        run, real = session.run, CamShell(cam.world).run
        session.run = lambda command: (real if command in (who_flies.COMMAND, ca.READ_SESSION) else run)(command)
        return session

    reflash._shell = shell
    wired(c, reflash).start("c1", ground=True)
    written = "sysupgrade" in order
    assert written or reflash.stateFor("c1")["text"] == camera_reflash.TEXT["flying"]
    return written


def restart(c, cam, confirmed=False, armed=None, note=None):
    """«Перезапустити камеру»: from the ⚙ of the home screen, or confirmed in «Обладнання». → (sent, the guard)"""
    shell = CamShell(cam.world)
    run, ran = shell.run, []

    def answer(command):
        ran.append(command)
        if note and command == who_flies.COMMAND:
            return note()
        return (0, "") if "reboot" in command else run(command)

    shell.run = answer
    guard = camera_guard.CameraGuard(
        c._devices, c._connections, lambda h: shell, lambda: armed, run_async=False, on_ground=lambda: True
    )
    guard._sleep = c.wait
    wired(c, guard)
    guard.rebootConfirmed() if confirmed else guard.rebootFor("cam")
    sent = any("reboot" in x for x in ran)
    assert sent or guard.message == camera_guard.FLOWN_NOTE and not guard.busy and not guard.rebooting
    return sent


@pytest.mark.parametrize("job", ("flash", "restart"))
def test_a_drone_with_no_known_arm_state_whose_pilot_fell_silent_is_not_cut_off(bench, tmp_path, monkeypatch, job):
    """Fifth review, 1 and 2: its note says armed=u, fly=1 and no pilot, and the word about it has run out."""
    cam, a, _b = bench.flown("cam")
    agent = cam.world.agent
    agent.armed, agent.steered, cam.pilot_talks = None, True, False
    kept, secrets = crashed(cam, a)
    agent.slots[agent.pilot]["heard"] = bench.now - 25

    def done(c, name):
        return flash(tmp_path, monkeypatch, cam, c, name) if job == "flash" else restart(c, cam)

    c = bench.start(secret=b"n" * 32, done={("cam", j) for j in JOBS})
    c._who._cameras.clear()
    assert not c.flown_by_other("cam"), "nothing is known before"
    assert not done(c, "silent") and c.flown_by_other("cam")
    bench.now += who_flies.FLIGHT_S - 5
    cam.tick(bench.now)
    assert not done(c, "nearly")
    bench.now += 10
    cam.tick(bench.now)
    assert done(c, "over"), "a crashed station does not hold the camera for ever"
    assert done(c, "again"), "and it stays so"
    bench.now += 1
    own = bench.start(secrets, kept=kept, done={("cam", j) for j in JOBS})
    own._who._cameras.clear()
    agent.slots[agent.pilot]["heard"] = bench.now - 25
    assert done(own, "own"), "this station's own drone"
    own._note_steering(False)
    own._who._cameras.clear()
    assert not done(own, "given away")


@pytest.mark.parametrize("armed", (True, False, None))
def test_nobody_restarts_a_camera_another_station_flies(bench, armed):
    cam, a, b = bench.flown("cam")
    agent = cam.world.agent
    agent.armed, agent.steered = armed, True
    c = bench.start(secret=b"n" * 32, done={("cam", j) for j in JOBS})
    assert c.leave_alone("cam") and not restart(c, cam), "the ⚙ of the home screen"
    c._who._cameras.clear()
    assert not restart(c, cam), "... with nothing known before: the camera's own note"
    for x in (a, b):
        x._devices.activeId = "cam"
    assert b.controlRole == "reader"
    assert not restart(b, cam) and not restart(b, cam, confirmed=True, armed=armed), "who only watches"
    assert b.restartWhy("cam") and c.restartWhy("cam"), "the button is off and says why"
    assert a.restartWhy("cam") == ""
    assert restart(a, cam, confirmed=True, armed=armed), "the pilot's own confirmed restart is as it was"


def test_a_camera_nobody_flies_is_restarted_as_ever(bench):
    cam = bench.empty("cam")
    c = bench.start(done={("cam", j) for j in JOBS})
    assert restart(c, cam) and c.restartWhy("cam") == ""


def may_restart(c, cam):
    """The button and what stands behind it must say the same: «Обладнання» for the camera opened here, else its ⚙."""
    button = c.restartWhy("cam") == ""
    assert restart(c, cam, confirmed=c._devices.activeId == "cam") == button, f"the button says {button}"
    return button


@pytest.mark.parametrize("opened", (False, True))
@pytest.mark.parametrize("pilot", ("at home", "gone"))
def test_a_reader_restarts_the_camera_once_its_pilot_has_landed(bench, pilot, opened):
    """Sixth review, 1: the button stayed off, with an untrue line, for everyone who only read the camera's agent."""
    cam, _a, c = reader_at_home(bench)
    agent = cam.world.agent
    agent.armed = agent.steered = True
    if opened:
        c._devices.activeId = "cam"
    bench.run(c, 30)
    assert c._reader and not may_restart(c, cam), "still flying"
    agent.armed = False
    agent.home, cam.pilot_talks = pilot == "at home", pilot == "at home"
    bench.run(c, 40)
    assert may_restart(c, cam), "landed, motors off"
    if opened and pilot == "at home":
        assert not c._reader, "the drone went to the one who looks, as ever"
        return
    assert c._reader
    agent.armed, agent.home, cam.pilot_talks = True, False, True
    bench.run(c, 30)
    assert not may_restart(c, cam), "took off again"


def test_a_confirmed_restart_in_the_first_seconds_asks_the_camera(bench):
    """Sixth review, 2: the flight screen has just opened, no answer of the agent yet: nothing is known here."""
    cam, _a, _b = bench.flown("cam")
    cam.world.agent.armed = cam.world.agent.steered = True
    c = bench.start(secret=b"n" * 32, done={("cam", j) for j in JOBS})
    c._who._cameras.clear()
    c._foreign.clear()
    c._devices.activeId = "cam"
    assert c.restartWhy("cam") == "", "nothing is known before"
    assert not restart(c, cam, confirmed=True)


@pytest.mark.parametrize("armed", (True, None))
def test_the_pilots_own_confirmed_restart_always_goes(bench, armed):
    cam, a, _b = bench.flown("cam")
    agent = cam.world.agent
    agent.armed, agent.steered = armed, True
    a._devices.activeId = "cam"

    def broken():
        raise OSError("no note")

    for note in (None, broken, lambda: (1, ""), lambda: (0, "w_now=5000\nw_ours=1\nw_at=4999\nw_armed=1\n")):
        assert restart(a, cam, confirmed=True, armed=armed, note=note)
    cam.pilot_talks = False
    kept, secrets = crashed(cam, a)
    agent.slots[agent.pilot]["heard"] = bench.now - 25
    assert restart(a, cam, confirmed=True, armed=armed), "the camera has not heard them for 25 s"
    a._steering = a._enabled = False
    assert restart(a, cam, confirmed=True, armed=armed), "... and they fly with a radio of their own"
    bench.now += 1
    own = bench.start(secrets, active="cam", kept=kept, done={("cam", j) for j in JOBS})
    agent.slots[agent.pilot]["heard"] = bench.now - 25
    assert restart(own, cam, confirmed=True, armed=armed), "their station has restarted"
    radio = bench.start(secrets, active="cam", kept=dict(kept, steering=False), done={("cam", j) for j in JOBS})
    bench.run(radio, 10)
    assert radio._status and not radio._reader
    radio._steering = radio._enabled = False
    agent.slots[agent.pilot]["heard"] = bench.now - 25
    assert restart(radio, cam, confirmed=True, armed=armed), "... and its agent has answered, a radio of their own"


@pytest.mark.parametrize("home", (False, True))
def test_an_old_answer_is_no_proof_that_the_drone_is_still_ours(bench, monkeypatch, home):
    """The pilot's link is gone, another station may have taken the drone, and the camera's note cannot be read: the last
    answer of the agent, however old, let the restart through, into the other pilot's flight."""
    cam, a, _b = bench.flown("cam")
    agent = cam.world.agent
    agent.armed = agent.steered = True
    a._devices.activeId, a.done = "cam", {("cam", j) for j in JOBS}
    bench.run(a, 3)
    agent.steer = bench.now  # his radio worked until the cut
    a._ask_status()
    a._read_answers()
    assert a.answers_here("cam") and not a.flown_unsure("cam")
    if home:
        a._steering = a._enabled = False
        a._devices.activeId = ""
    with monkeypatch.context() as link:
        link.setattr(ca.CameraAgent, "_read_answers", lambda _self: None)
        bench.now += 1
        assert a.answers_here("cam"), "one or two lost answers say nothing"
        bench.now += 3
        assert a.answers_here("cam") is not home, "in the flight screen nobody can take it before TAKEOVER_S"
        bench.now += ca.TAKEOVER_S - 4.5
        a._move_to("10.47.0.5", "another path: no answer there either")
        assert a.answers_here("cam") is not home
        bench.now += 1
        assert not a.answers_here("cam") and a.flown_unsure("cam")
        if not home:
            mute = CamShell(cam.world)
            mute.run = lambda command: (1, "")
            assert (
                a.note_flown("cam", mute) is None
            ), "not known who flies now: asked again, then refused (who_flies.settle)"


@pytest.mark.parametrize("quiet", (0, 12, 25))
def test_a_silent_radio_shortens_the_time_an_old_answer_counts(bench, monkeypatch, quiet):
    """The pilot's radio is silent, then the link goes too: another station may take the drone TAKEOVER_IDLE_S after the last
    channels (pilot_left), and this one still counted as the pilot for TAKEOVER_S after the last answer."""
    cam, a, _b = bench.flown("cam")
    cam.world.agent.armed = cam.world.agent.steered = True
    a._devices.activeId, a.done = "cam", {("cam", j) for j in JOBS}
    bench.run(a, 3)
    a._status = {**a._status, "slots": {**(a._status.get("slots") or {}), "steerMs": quiet * 1000}}
    assert a.answers_here("cam"), "the agent has just said so"
    monkeypatch.setattr(ca.CameraAgent, "_read_answers", lambda _self: None)
    left = max(ca.TAKEOVER_IDLE_S - quiet, ca.ANSWER_MAX_AGE)
    bench.now += left - 0.5
    assert a.answers_here("cam")
    bench.now += 1
    assert not a.answers_here("cam") and a.flown_unsure("cam")


def test_a_station_started_again_is_the_pilot_only_when_its_agent_says_so(bench, monkeypatch):
    """The session kept on disk, the last answer of another camera: no proof, another station may have taken the drone."""
    _cam, a, _b = bench.flown("cam")
    a.done = {("cam", j) for j in JOBS}
    bench.run(a, 3)
    a._devices.activeId = "cam"
    assert a._adopt("cam", a._host)
    assert a._enabled and a._take_word("cam") == "own" and not a.answers_here("cam")
    bench.run(a, 1)
    assert a.answers_here("cam")


def old_agent(cam, monkeypatch):
    """An agent before 2.1.54: neither its answers nor its note name the pilot."""
    cam.world.agent.says_who = False
    cam.boot = 500.0
    run = CamShell.run
    no_keys = f"[ -d {ca.KEYS_DIR} ]"
    monkeypatch.setattr(CamShell, "run", lambda self, x: (3, "") if x.startswith(no_keys) else run(self, x))


@pytest.mark.parametrize("opened", (True, False))
def test_a_camera_flown_through_an_older_agent_is_not_restarted_by_another_station(bench, monkeypatch, opened):
    """Seventh review, 1: nothing there names the pilot, but another station's agent runs on it."""
    cam, a, _b = bench.flown("cam")
    cam.world.agent.armed = cam.world.agent.steered = True
    old_agent(cam, monkeypatch)
    c = bench.start(secret=b"n" * 32, active="cam", done={("cam", j) for j in JOBS})
    bench.run(c, 30)
    assert "cam" in c._foreign and not c._reader
    if not opened:
        c._devices.activeId = ""
    assert c.restartWhy("cam") != ""
    assert not opened or not restart(c, cam, confirmed=True)
    a._devices.activeId = "cam"
    for steering in (True, False):
        a._steering = a._enabled = steering
        assert a.restartWhy("cam") == "" and restart(a, cam, confirmed=True, armed=True), "its own pilot"


@pytest.mark.parametrize("job", ("flash", "restart"))
@pytest.mark.parametrize("armed", (True, None))
def test_an_own_session_is_no_proof_before_the_agent_has_answered(bench, tmp_path, monkeypatch, armed, job):
    """Seventh review, 2: B took the controls over, could not write its name on the camera, and is silent now. A starts
    again and takes up its old session: until the agent names the pilot it says nothing of who flies."""
    cam, a, _b = bench.flown("cam")
    agent = cam.world.agent
    kept, secrets = crashed(cam, a)
    agent.pilot = next(x for x in agent.slots if x != agent.pilot)
    agent.armed, agent.steered, cam.pilot_talks = armed, True, False
    agent.slots[agent.pilot]["heard"] = bench.now - 25

    def refused(c, name):
        agent.slots[agent.pilot]["heard"] = bench.now - 25
        if job == "flash":
            return not flash(tmp_path, monkeypatch, cam, c, name)
        return not restart(c, cam, confirmed=True, armed=armed)

    with monkeypatch.context() as link:
        link.setattr(ca.CameraAgent, "_read_answers", lambda _self: None)  # the first answer is still on its way
        c = bench.start(secrets, active="cam", kept=dict(kept, steering=False), done={("cam", j) for j in JOBS})
        assert c._answers_as_own("cam") and not c._status
        assert refused(c, "before")
    bench.run(c, 5)
    assert c._reader and refused(c, "after")


# --- the camera has just started: nobody is named, and that is no word yet (CI of PR 1089) ---------------------------
WORKS = ("update", "stock", "restart", "confirmed")


def just_started(bench, how):
    """A camera that has been up for 20 s. → (camera, a station at home that knows nothing but the fresh start)"""
    cam, a, c = reader_at_home(bench)
    agent = cam.world.agent
    if how == "the image's own agent is read":
        c._who._cameras.clear()
        agent.boot, agent.armed, agent.steered, agent.home = bench.now - 20, None, False, False
        cam.boot = agent.boot
        c._ask_status()
        c._read_answers()
        assert c._reader and c._heard_flown()
    else:  # flown before it restarted, and its agent has not started yet
        c._end_reader()
        c._session = c._device = ""
        c._foreign.clear()  # its agent is gone with the restart
        cam.boot, cam.world.agent, cam.world.session_file = bench.now - 20, None, ""
        cam.world.ours = True  # the program itself stays on the camera
        c._who.heard("cam", True, at=bench.now - 60)
        c._who.heard("cam", False, 20)
    bench.done = {("cam", j) for j in JOBS}
    return cam, a, agent, c


def waited_work(bench, tmp_path, monkeypatch, cam, c, work, meanwhile=lambda waited: None, **know):
    """Each kind of work that takes a camera away, by its real path and with the real who-flies word. → (done, what the
    screen said at the end, seconds waited, what it said meanwhile). ``know``: armed() = this station's own data, note =
    another station's fresh «armed» note, asked() may raise in place of the camera's answer. The confirmed restart is
    pressed in the flight screen, so the camera is opened here."""
    from test_camera_touch import reflash_of

    began, lines = bench.now, []

    def sleep(seconds):
        if not ready:
            return
        if seconds != 5:  # a flash's own pauses
            return
        bench.now += seconds
        cam.tick(bench.now)
        QCoreApplication.processEvents()
        lines.append(said())
        meanwhile(bench.now - began)
        if c._reader:
            c._ask_status()
            c._read_answers()

    ready = [True]
    armed, note, asked = know.get("armed", lambda: None), know.get("note", False), know.get("asked", lambda: None)
    touch = CameraTouch(armed=armed)

    def answers(other=None):
        real = CamShell(cam.world).run

        def run(command):
            if command.startswith("uh_touch="):
                return 0, "flying" if note else ""
            if command == who_flies.COMMAND:
                asked()
            return (other or real)(command) if command not in (who_flies.COMMAND, ca.READ_SESSION) else real(command)

        return run

    if work in ("restart", "confirmed"):
        shell, ran = CamShell(cam.world), []
        run = answers()
        shell.run = lambda command: ran.append(command) or ((0, "") if "reboot" in command else run(command))
        guard = camera_guard.CameraGuard(
            c._devices, c._connections, lambda h: shell, armed, run_async=False, on_ground=lambda: True, touch=touch
        )
        guard._sleep = sleep
        said = lambda: guard.message  # noqa: E731
        wired(c, guard)
        if work == "confirmed":
            c._devices.activeId = "cam"
            guard.rebootConfirmed()
        else:
            guard.rebootFor("cam")
        return any("reboot" in x for x in ran), guard.message, bench.now - began, lines
    folder = tmp_path / f"{work}{bench.now}"
    folder.mkdir()
    reflash, order = reflash_of(folder, monkeypatch)
    plain = reflash._shell

    def shell_of(*a):
        session = plain(*a)
        session.run = answers(session.run)
        return session

    reflash._touch = touch
    reflash._shell, reflash._sleep, reflash._clock = shell_of, sleep, lambda: bench.now
    said = lambda: reflash.stateFor("c1").get("text", "")  # noqa: E731
    wired(c, reflash)
    if work == "stock":
        reflash._acq.fetch_stock_bytes = reflash._acq.fetch_own_bytes
        reflash.restoreStock("c1")
    else:
        reflash.start("c1", keep=True, ground=True)
    return "sysupgrade" in order, said(), bench.now - began, lines


@pytest.mark.parametrize("how", ("flown before the restart", "the image's own agent is read"))
@pytest.mark.parametrize("work", WORKS)
def test_a_camera_that_has_just_started_is_waited_for_not_called_flown(bench, tmp_path, monkeypatch, how, work):
    cam, _a, _agent, c = just_started(bench, how)
    assert c.flown_by_other("cam"), "the home screen leaves it alone meanwhile, as ever"
    done, said, seconds, lines = waited_work(bench, tmp_path, monkeypatch, cam, c, work)
    assert done, said
    assert 60 <= seconds <= 80, "until a pilot's station would have put its agent back"
    assert lines and set(lines) <= {camera_reflash.TEXT["who-flies"], camera_guard.ASKING_NOTE}


@pytest.mark.parametrize("how", ("flown before the restart", "the image's own agent is read"))
@pytest.mark.parametrize("work", WORKS)
@pytest.mark.parametrize("armed", (True, None, False))
def test_a_pilot_who_appears_meanwhile_stops_it_at_once(bench, tmp_path, monkeypatch, how, work, armed):
    cam, a, agent, c = just_started(bench, how)

    def back(waited):
        if waited == 30:
            cam.world.agent, agent.boot, agent.armed = agent, None, armed
            agent.slots[agent.pilot]["heard"] = bench.now

    done, said, seconds, _ = waited_work(bench, tmp_path, monkeypatch, cam, c, work, back)
    assert not done and seconds == 30
    assert said in (camera_reflash.TEXT["flying"], camera_guard.FLOWN_NOTE)


@pytest.mark.parametrize("work", WORKS)
def test_still_not_known_at_the_end_is_refused_as_not_known(bench, tmp_path, monkeypatch, work):
    """The group never says who flies, or the camera leaves the question without an answer."""
    cam = bench.empty("cam")
    c = bench.start(done={("cam", j) for j in JOBS})
    c._who._cameras.clear()
    c.group_unsure = lambda: True
    done, said, seconds, _ = waited_work(bench, tmp_path, monkeypatch, cam, c, work)
    assert not done and seconds == who_flies.CLEAR_S
    assert said in (camera_reflash.TEXT["flying-unknown"], camera_guard.UNKNOWN_NOTE) and "Невідомо" in said


@pytest.mark.parametrize("work", WORKS)
def test_a_camera_that_was_restarted_and_answers_nothing_is_not_taken(bench, tmp_path, monkeypatch, work):
    """... also when the time of the guess itself is over."""
    cam, _a, _agent, c = just_started(bench, "flown before the restart")
    monkeypatch.setattr(who_flies, "judge", lambda text, me: (None, None))
    done, _said, seconds, _ = waited_work(bench, tmp_path, monkeypatch, cam, c, work)
    assert not done and seconds == who_flies.CLEAR_S


def test_while_a_restart_waits_for_the_word_this_stations_own_flight_is_noted(bench):
    """Up to 150 s: another camera opened here meanwhile gets its «armed» note as ever, and no second restart begins."""
    guard = camera_guard.CameraGuard(
        bench_devices := type("D", (), {"activeId": "other"})(), None, None, lambda: True, run_async=False
    )
    jobs = []
    guard._run, guard._host = jobs.append, lambda: ("h", bench_devices.activeId)
    guard._reboot("cam", "cam", ground=True, confirmed=True)
    guard._finish("asking", None)
    assert guard.busy and guard.doubt == camera_guard.ASKING_NOTE and not guard.rebooting
    guard._reboot("cam", "cam", ground=True, confirmed=True)
    assert len(jobs) == 1
    guard.tick()
    assert len(jobs) == 2, "the note of the flight"
    guard._finish("clear", (True, "cam"))
    assert guard.rebooting and guard.doubt == ""
    guard._finish("reboot", "unknown")
    assert guard.doubt == camera_guard.UNKNOWN_NOTE and not guard.rebooting and guard._busy
    guard._finish("note", ("note", "", True))
    assert not guard.busy


# --- the whole table of who_flies.settle ------------------------------------------------------------------------------
ROWS = {  # what is known: (flash, restart from the ⚙, confirmed restart); «late» = refused after the whole wait
    "its pilot is named": ("no", "no", "no"),
    "its pilot is named, and the question fails": ("no", "no", "no"),
    "the group lists a flight": ("no", "no", "no"),
    "the group lists a flight, and the question fails": ("no", "no", "no"),
    "flown by the last word, no word now": ("no", "no", "no"),
    "another station's armed note": ("no", "no", "go"),
    "flown here": ("go", "go", "go"),
    "flown here, motors run": ("no", "no", "go"),
    "flown here, and the question fails": ("no", "no", "go"),
    "flown here, the station has restarted": ("go", "go", "go"),
    "flown here, the station has restarted, the question fails once": ("no", "no", "go"),
    "flown here, restarted, was steering, not answered yet": ("go", "go", "go"),
    "an old session, nobody has answered, the question fails": ("no", "late", "late"),
    "a fresh start": ("wait", "wait", "wait"),
    "a fresh start, its own agent is read": ("wait", "wait", "wait"),
    "a fresh start, and the question fails": ("no", "late", "late"),
    "a fresh start, empty answers": ("late", "late", "late"),
    "a fresh start, the question fails once": ("no", "wait", "wait"),
    "a fresh start, then its pilot and a failed question": ("at 30", "at 35", "at 35"),
    "a fresh start, then its pilot": ("at 30", "at 30", "at 30"),
    "a fresh start, then the group lists a flight, and the question fails": ("at 30", "at 30", "at 30"),
    "a fresh start, then armed here": ("at 30", "at 30", "at 30"),
    "a fresh start, then opened here": ("wait", "wait", "wait"),
    "the group is not heard": ("late", "late", "late"),
    "just opened, and the question fails": ("no", "late", "late"),
    "nobody is known, the question fails": ("no", "no", "late"),
    "nobody is known, the question fails once": ("no", "no", "go at 5"),
    "nobody is known, empty answers": ("late", "late", "late"),
    "nobody yet, the camera is up for 20 s": ("wait", "wait", "wait"),
    "nobody yet, then its pilot": ("at 30", "at 30", "at 30"),
    "nobody yet, then a failed question": ("at 30", "wait", "wait"),
    "another firmware, up for 20 s": ("go", "go", "go"),
    "an older agent of another station": ("go", "go", "no"),
    "nobody flies": ("go", "go", "go"),
}


def known(bench, monkeypatch, row, opened):
    """→ (camera, the station that wants to take it, what its own data and the camera's answers are, what happens)"""
    know, happens, fail = {}, {}, [False]

    def asked():
        if fail[0]:
            fail[0] = fail[0] == "always" and "always"
            raise TimeoutError("no answer")

    know["asked"] = asked
    if row.startswith("a fresh start"):
        cam, _a, agent, c = just_started(
            bench, "the image's own agent is read" if "own agent" in row else "flown before the restart"
        )

        def pilot():
            cam.world.agent, agent.boot, agent.armed = agent, None, None
            agent.slots[agent.pilot]["heard"] = bench.now

        def listed():
            c.group_flown = lambda d: d == "cam"

        def taken_off():
            know["armed_now"] = True

        def opens():
            c._devices.activeId = "cam"

        know["armed"] = lambda: know.get("armed_now")
        if "then" in row:
            begins = {"its pilot": pilot, "the group": listed, "armed": taken_off, "opened": opens}
            happens[30] = next(begins[x] for x in begins if x in row.split("then ")[1])
        if "empty" in row:
            monkeypatch.setattr(who_flies, "judge", lambda text, me: (None, None))
        if "fails" in row or "failed" in row:
            fail[0] = "once" if "once" in row else "always"
            if "then the group" in row or "then its pilot" in row:
                fail[0], before = False, happens[30]

                def both():
                    before()
                    fail[0] = "once" if "pilot" in row else "always"

                happens[30] = both
    elif row.startswith("flown here") or row.startswith("an old session"):
        cam, c, _b = bench.flown("cam")
        agent = cam.world.agent
        agent.armed, agent.steered = None, True
        know["armed"] = lambda: True if "motors" in row else None
        fail[0] = "once" if "once" in row else "always" if "fails" in row else False
        if "restarted" in row or "old session" in row:
            kept, secrets = crashed(cam, c)
            cam.pilot_talks = False
            agent.slots[agent.pilot]["heard"] = bench.now - 25
            steering = dict(kept, steering="restarted" in row)
            if "has restarted" in row:
                c = bench.start(secrets, active="cam" * opened, kept=steering, done={("cam", j) for j in JOBS})
                c._ask_status()
                c._read_answers()
                assert c._status, "its agent answers it again; the session nobody has answered: «not answered yet»"
            else:
                with monkeypatch.context() as link:
                    link.setattr(ca.CameraAgent, "_read_answers", lambda _self: None)
                    c = bench.start(secrets, active="cam", kept=steering, done={("cam", j) for j in JOBS})
                assert c._answers_as_own("cam") and not c._status
                c._status_timer.stop()  # real seconds of a busy PC: the agent would be asked and answer
    elif row == "an older agent of another station":
        cam, _a, _b = bench.flown("cam")
        cam.world.agent.armed = cam.world.agent.steered = None
        old_agent(cam, monkeypatch)
        c = bench.start(secret=b"n" * 32, active="cam", done={("cam", j) for j in JOBS})
        bench.run(c, 30)
        assert "cam" in c._foreign
    elif row.startswith("its pilot is named"):
        cam, _a, c = reader_at_home(bench)
        cam.world.agent.armed, cam.world.agent.steered = None, True
        c._devices.activeId = "cam" * opened
        bench.run(c, 30)
        fail[0] = "always" if "fails" in row else False
    else:
        cam = bench.empty("cam")
        cam.boot = bench.now - (20 if "20 s" in row or "nobody yet" in row else 900)
        cam.world.ours = "another firmware" not in row
        c = bench.start(done={("cam", j) for j in JOBS})
        c._who._cameras.clear()
        know["note"] = "armed note" in row
        fail[0] = "once" if "once" in row else "always" if "fails" in row else False
        if "empty" in row:
            monkeypatch.setattr(who_flies, "judge", lambda text, me: (None, None))
        if row.endswith("then a failed question"):
            happens[30] = lambda: fail.__setitem__(0, "once")
        if row.endswith("then its pilot"):
            other = bench.flown("other")[0].world.agent
            other.armed, other.steered = None, True

            def comes():
                cam.world.agent = other
                other.slots[other.pilot]["heard"] = bench.now

            happens[30] = comes
        if "the group lists" in row:
            c.group_flown = lambda d: d == "cam"
        if row == "the group is not heard":
            c.group_unsure = lambda: True
        if "last word" in row:
            c._who.heard("cam", True)
        if row.startswith("just opened"):
            monkeypatch.setattr(type(c), "flyer_unknown", lambda _self, d: d == "cam")
    c._devices.activeId = "cam" * opened
    return cam, c, know, happens


@pytest.mark.parametrize("opened", (False, True))
@pytest.mark.parametrize("work", WORKS)
@pytest.mark.parametrize("row", ROWS)
def test_the_whole_table(bench, tmp_path, monkeypatch, row, work, opened):
    """Review of 248b40dc. Opened here (as «Обладнання» always has it) changes nothing: only the pilot's station differs."""
    cam, c, know, happens = known(bench, monkeypatch, row, opened)
    must = ROWS[row][{"restart": 1, "confirmed": 2}.get(work, 0)]
    done, said, seconds, _ = waited_work(
        bench, tmp_path, monkeypatch, cam, c, work, lambda waited: happens.pop(waited, lambda: None)(), **know
    )
    told = (must, said, seconds)
    assert done == (must in ("go", "wait", "go at 5")), told
    if must == "wait":
        assert 60 <= seconds <= 80, told
    else:
        assert seconds == {"late": who_flies.CLEAR_S, "at 30": 30, "at 35": 35, "go at 5": 5}.get(must, seconds), told
        assert must not in ("go", "no") or seconds == 0, told
    if must == "late":
        assert "Невідомо" in said
        assert work in ("update", "stock") or "На землі її можна перезапустити й живленням" in said


def test_the_person_presses_twice(bench):
    """Two waits for one camera: the second press before the first login has ended."""
    jobs = []
    connections = type("C", (), {"control_host": lambda _self, _d: "cam"})()
    guard = camera_guard.CameraGuard(
        type("D", (), {"activeId": "cam"})(), connections, None, run_async=False, on_ground=lambda: True
    )
    guard._run = jobs.append
    guard.rebootFor("cam")
    guard.rebootConfirmed()
    guard.rebootFor("cam")
    assert len(jobs) == 1
    guard._finish("reboot", "flown")
    guard.rebootConfirmed()
    assert len(jobs) == 2


@pytest.mark.parametrize("work", ("update", "stock"))
def test_the_closed_window_ends_the_wait_and_nothing_is_written(bench, tmp_path, monkeypatch, work):
    cam, _a, _agent, c = just_started(bench, "flown before the restart")
    jobs, made = [], camera_reflash.CameraReflash.__init__

    def init(self, *a, **k):
        made(self, *a, **k)
        jobs.append(self)

    monkeypatch.setattr(camera_reflash.CameraReflash, "__init__", init)

    def close(waited):
        if waited == 20:
            assert jobs[-1].waiting("c1") and not jobs[-1].ending("c1")
            assert jobs[-1].give_up("c1") and jobs[-1].ending("c1")

    done, said, seconds, _ = waited_work(bench, tmp_path, monkeypatch, cam, c, work, close)
    assert not done and seconds == 20 and said == camera_reflash.TEXT["closed"]
    assert not jobs[-1].waiting("c1") and not jobs[-1].give_up("c1") and not jobs[-1].ending("c1")


@pytest.mark.parametrize("work", ("restart", "confirmed"))
def test_a_take_off_during_the_last_question_stops_the_restart(bench, tmp_path, monkeypatch, work):
    cam, _a, _agent, c = just_started(bench, "flown before the restart")
    began, armed = bench.now, [None]

    def asked():
        armed[0] = True if bench.now >= began + 70 else None  # after this question's own look at the motors

    done, said, seconds, _ = waited_work(
        bench, tmp_path, monkeypatch, cam, c, work, armed=lambda: armed[0], asked=asked
    )
    assert not done and seconds == 70 and said == camera_guard.ARMED_NOTE


def test_the_flashs_own_restart_adds_no_wait_and_any_other_does(bench, tmp_path, monkeypatch):
    """«Оновити» restarts the camera between its steps: «nobody» was clear right before it."""
    from test_camera_touch import reflash_of

    cam = bench.empty("cam")
    cam.world.ours = True
    c = bench.start(done={("cam", j) for j in JOBS})
    reflash, _order = reflash_of(tmp_path, monkeypatch)
    wired(c, reflash)
    slept = []
    reflash._clock, reflash._sleep = lambda: bench.now, lambda s: slept.append(s) or bench.wait(s)

    def step(press):
        slept.clear()
        assert reflash._flown_now("c1", CamShell(cam.world), press) == ""
        return sum(slept)

    def restarts(after, up):
        bench.wait(after)
        cam.boot = bench.now
        bench.wait(up)

    press = dict(camera_reflash.PRESS)
    assert step(press) == 0
    press["later"] = True
    restarts(20, 40)
    assert step(press) == 0, "its own restart"
    restarts(who_flies.FREE_S + 30, 40)
    assert step(press) == 50, "another one, long after the last clear word"
    press = dict(camera_reflash.PRESS)
    assert step(press) == 0, "the camera is up for 90 s"
    restarts(20, 40)
    assert step(press) == 50, "a restart this job has not made"
    press = dict(camera_reflash.PRESS, later=True)
    restarts(20, 40)
    assert step(press) == 50, "a job that has heard no clear word"


def test_the_cameras_own_nobody_is_read_from_memory(monkeypatch):
    """Without a group the logs of an own flight wait for this word (camera_logs.Free)."""
    now = [1000.0]
    monkeypatch.setattr(who_flies.time, "monotonic", lambda: now[0])
    who = who_flies.WhoFlies(lambda _d: "", lambda *_a: pytest.fail("asked"))
    assert not who.nobody_since("c1", 0)
    who.heard("c1", False, 500)
    assert who.nobody_since("c1", 999) and not who.nobody_since("c1", 1000), "only what was said after the moment"
    now[0] += who_flies.FREE_S
    assert not who.nobody_since("c1", 999), "somebody may have taken off since"
    for flown, up in ((None, 500), (True, 500), (False, 10)):  # no word; flown; just started after a flight
        now[0] += 20
        who.heard("c1", flown, up)
        assert not who.nobody_since("c1", 0)
