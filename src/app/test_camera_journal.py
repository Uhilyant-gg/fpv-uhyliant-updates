import json

import pytest

import camera_journal as cj
import camera_pace
from camera_blackbox import CameraBlackBox
from station_reports import StationReports

HOST = "192.168.0.9"


@pytest.fixture(autouse=True)
def fresh():
    cj.clear()
    camera_pace.reset()
    yield
    cj.clear()
    camera_pace.reset()


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_describe_hides_secrets_and_keeps_uart_probe():
    assert "57600" in cj.describe("stty -F /dev/ttyS3 57600 raw -echo")
    hidden = cj.describe("echo 'root:Sup3rSecret' | chpasswd")
    assert "Sup3rSecret" not in hidden and "приховано" in hidden
    assert "AAAA" not in cj.describe("echo ssh-ed25519 AAAAC3Nza >> /root/.ssh/authorized_keys")
    assert "abc" not in cj.describe("wget --password=abc http://x")
    assert len(cj.describe("x" * 500)) <= 160


def test_ring_keeps_one_line_per_action_and_the_last_ones():
    clock = Clock()
    cj.note(HOST, "stty -F /dev/ttyS3 57600", "код 0", clock=clock)
    for i in range(3):
        clock.t += 1
        cj.note(HOST, "cat /proc/loadavg", f"код {i}", clock=clock)
    rows = cj.recent(HOST)
    assert [r["action"] for r in rows] == ["stty -F /dev/ttyS3 57600", "cat /proc/loadavg"]
    assert rows[-1]["count"] == 3 and rows[-1]["result"] == "код 2"
    for i in range(cj.RING + 5):
        cj.note(HOST, f"a{i}", clock=clock)
    assert len(cj.recent(HOST, 999)) == cj.RING


class FakeSession:
    def __init__(self, uptime="12.5 3.0", lastboot="", log=""):
        self.uptime, self.lastboot, self.log, self.commands = uptime, lastboot, log, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, command):
        self.commands.append(command)
        if "uptime" in command:
            return 0, self.uptime
        if cj.LASTBOOT in command:
            return 0, self.lastboot
        if "logread" in command:
            return 0, self.log
        return 1, ""


def make_box(tmp_path, session, answers):
    reports = StationReports(tmp_path / "reports", tmp_path / "crash")
    clock = Clock()
    box = CameraBlackBox(reports, lambda host: session, knock=lambda host: answers.pop(0), run_async=False, clock=clock)
    return box, reports, clock


def agent_answers(clock):
    cj.heard(HOST, agent=True, state={"tempC": 71.5, "load": 3.2, "uptimeS": 400, "sent": {"0": 4000.0}}, clock=clock)


def read_report(reports):
    files = sorted((reports.folder).glob("*.json"))
    assert len(files) == 1
    return json.loads(files[0].read_text(encoding="utf-8"))


def test_camera_gone_then_back_after_a_restart_with_its_log(tmp_path):
    lastboot = "format=1\nreason=watchdog\ncrash=1\nram=1\nflash=0\n---\n== Збій ядра ==\nUnable to handle kernel"
    session = FakeSession(uptime="20.1 5.0", lastboot=lastboot)
    box, reports, clock = make_box(tmp_path, session, [False, False, True])
    told = []
    box.cameraEvent.connect(lambda kind, data: told.append((kind, dict(data))))
    agent_answers(clock)
    clock.t += 1
    cj.note(HOST, "stty -F /dev/ttyS3 57600 raw", "код 0", answered=True, clock=clock)
    box.tick()
    clock.t += cj.SILENT_S + 0.5
    box.tick()  # silent: knock → no answer → report
    report = read_report(reports)
    assert report["kind"] == "camera-lost" and report["problem"] is True
    assert report["lastActions"][-1]["action"].startswith("stty -F /dev/ttyS3 57600")
    assert report["lastState"]["tempC"] == 71.5 and "71.5 °C" in report["lastState"]["text"]
    assert "57600" in report["summary"]
    clock.t += cj.PROBE_EVERY_S
    box.tick()  # still gone
    clock.t += cj.PROBE_EVERY_S
    box.tick()  # answers → read uptime + last boot log
    report = read_report(reports)
    assert "перезапускалася" in report["summary"] and "сторожовий таймер" in report["summary"]
    assert "збою ядра" in report["summary"]
    assert report["returned"]["restarted"] is True
    assert report["returned"]["lastBoot"]["reason"] == "watchdog"
    assert "Unable to handle kernel" in report["returned"]["lastBoot"]["text"]
    # «Підсумок польоту» hears it too: «камера зависла і перезапустилась сама».
    assert [k for k, _ in told] == ["lost", "back"] and told[0][1] == {"host": HOST, "expected": False}
    assert (told[1][1]["restarted"], told[1][1]["reason"], told[1][1]["host"]) == (True, "watchdog", HOST)


def test_back_without_restart_takes_the_log_since(tmp_path):
    session = FakeSession(uptime="5000.0 1.0", log="Dec  7 15:46 kern.err ttyS3 overrun")
    box, reports, clock = make_box(tmp_path, session, [False])
    agent_answers(clock)
    box.tick()
    clock.t += cj.SILENT_S + 1
    box.tick()
    clock.t += 3
    agent_answers(clock)  # the agent answers again (no knock needed)
    box.tick()
    report = read_report(reports)
    assert "без перезапуску" in report["summary"]
    assert "overrun" in report["returned"]["log"]


def test_old_firmware_restart_says_no_log_kept(tmp_path):
    session = FakeSession(uptime="15.0 1.0", lastboot="")
    box, reports, clock = make_box(tmp_path, session, [False, True])
    agent_answers(clock)
    box.tick()
    clock.t += cj.SILENT_S + 1
    box.tick()
    clock.t += cj.PROBE_EVERY_S
    box.tick()
    assert "ця прошивка його ще не зберігає" in read_report(reports)["summary"]


def test_only_the_agent_went_quiet_no_report(tmp_path):
    box, reports, clock = make_box(tmp_path, FakeSession(), [True])
    agent_answers(clock)
    box.tick()
    clock.t += cj.SILENT_S + 1
    box.tick()
    assert not list(reports.folder.glob("*.json"))
    clock.t += 60
    box.tick()  # not watched again until the agent answers again: no more knocks (the list would be empty)
    assert "агент мовчить" in cj.recent(HOST)[-1]["action"]


def test_after_a_station_reboot_it_is_expected(tmp_path):
    box, reports, clock = make_box(tmp_path, FakeSession(), [False])
    agent_answers(clock)
    cj.note(HOST, "sync; reboot", "код 0", answered=True, clock=clock)
    box.tick()
    clock.t += cj.SILENT_S + 1
    box.tick()
    report = read_report(reports)
    assert report["expected"] is True and report["problem"] is False
    assert report["summary"].startswith("Очікувано")


def test_gives_up_after_an_hour(tmp_path):
    box, reports, clock = make_box(tmp_path, FakeSession(), [False] * 5)
    agent_answers(clock)
    box.tick()
    clock.t += cj.SILENT_S + 1
    box.tick()
    clock.t += cj.GIVE_UP_S + 10
    box.tick()
    assert "не повернулась за годину" in read_report(reports)["summary"]


def test_a_slow_login_does_not_make_the_restart_look_newer(tmp_path, monkeypatch):
    """Bench 2.1.46: seen 2 s before «▶», told 6 s later with the old uptime: as if the camera restarted in the flight."""
    box, _reports, clock = make_box(tmp_path, FakeSession(lastboot="format=1\nreason=power-on\n---\n"), [])
    monkeypatch.setattr(camera_pace, "clock", clock)
    told, waiting = [], []
    box.cameraEvent.connect(lambda _kind, data: told.append(dict(data)))
    monkeypatch.setattr(box, "_run", waiting.append)  # the login that reads why it restarted
    camera_pace.note_uptime(HOST, 300)
    box.tick()
    clock.t += 100
    camera_pace.note_uptime(HOST, 12)
    box.tick()
    clock.t += 6
    waiting.pop()()
    assert [d["uptimeS"] for d in told] == [18]


def test_a_restart_no_agent_told_is_seen_by_the_boot_time_once_for_both_addresses(tmp_path, monkeypatch):
    # 2.1.2, 2026-12-09 22:54: the agent's start timed out, the camera hung and the watchdog restarted it; only the
    # uptime read at the next login told it, and «Підсумок польоту» said nothing.
    lastboot = "format=1\nreason=watchdog\ncrash=0\nram=0\nflash=1\n---\n"
    box, reports, clock = make_box(tmp_path, FakeSession(lastboot=lastboot), [])
    monkeypatch.setattr(camera_pace, "clock", clock)
    told = []
    box.cameraEvent.connect(lambda kind, data: told.append((kind, dict(data))))
    camera_pace.note_uptime(HOST, 300)  # a login read its uptime
    camera_pace.note_uptime("10.47.1.0", 300)  # the same camera over WireGuard
    box.tick()
    clock.t += 40
    camera_pace.note_uptime(HOST, 340)  # still the same boot
    box.tick()
    assert told == []
    clock.t += 60
    camera_pace.note_uptime(HOST, 20)  # restarted
    box.tick()
    camera_pace.note_uptime("10.47.1.0", 21)  # the other address tells the same restart
    box.tick()
    assert told == [
        (
            "back",
            {"host": HOST, "restarted": True, "reason": "watchdog", "uptimeS": 20, "unseen": True, "expected": False},
        )
    ]
    # No «Камера зникла» (it was never seen gone), but «Камера перезапустилась» with the reason («Тести 2.1.13» п. 2).
    report = read_report(reports)
    assert report["kind"] == "camera-restart" and report["problem"] is True
    assert "сторожовий таймер" in report["summary"] and report["reason"] == "watchdog"


def test_a_restart_while_the_station_was_closed_is_in_the_reports_at_the_next_start(tmp_path, monkeypatch):
    # «Тести 2.1.13» item 2: the station closed, Uhiles 0.2.20 restarted the camera after 3 min without it, the station
    # started again and found the camera: «Звіти» said nothing.
    boots = tmp_path / "camera-boots.json"
    wall = Clock()
    wall.t = 1_000_000.0
    lastboot = "format=1\nreason=guard\n---\nno station for 189 s: reboot"
    clock = Clock()
    monkeypatch.setattr(camera_pace, "clock", clock)
    reports = StationReports(tmp_path / "reports", tmp_path / "crash", wall=wall)

    def box_now():
        return CameraBlackBox(
            reports,
            lambda host: FakeSession(lastboot=lastboot),
            knock=lambda h: True,
            run_async=False,
            clock=clock,
            boots_file=boots,
            wall=wall,
        )

    first = box_now()
    camera_pace.note_uptime(HOST, 600)
    first.tick()
    assert boots.is_file() and not list(reports.folder.glob("*.json"))
    # The station closes; 5 min later it starts again (a new process: camera_pace forgot), the camera up 100 s.
    camera_pace.reset()
    wall.t += 300
    clock.t = 50.0
    told = []
    second = box_now()
    second.cameraEvent.connect(lambda kind, data: told.append(kind))
    camera_pace.note_uptime(HOST, 100)
    second.tick()
    report = read_report(reports)
    assert report["kind"] == "camera-restart" and report["unwatched"] is True and report["reason"] == "guard"
    assert "поки станцію було закрито" in report["summary"] and "станції не було 3 хв" in report["summary"]
    assert report["problem"] is False  # planned by the camera
    assert told == []  # no flight of this run to tell
    # The same boot at a third start: nothing new.
    camera_pace.reset()
    wall.t += 60
    third = box_now()
    camera_pace.note_uptime(HOST, 160)
    third.tick()
    assert len(list(reports.folder.glob("*.json"))) == 1


def test_a_restart_whose_reason_cannot_be_read_is_still_reported(tmp_path, monkeypatch):
    class Refused:
        def __enter__(self):
            raise OSError("no login")

        def __exit__(self, *exc):
            return False

    clock = Clock()
    monkeypatch.setattr(camera_pace, "clock", clock)
    reports = StationReports(tmp_path / "reports", tmp_path / "crash")
    box = CameraBlackBox(reports, lambda host: Refused(), knock=lambda h: True, run_async=False, clock=clock)
    camera_pace.note_uptime(HOST, 300)
    box.tick()
    clock.t += 60
    camera_pace.note_uptime(HOST, 5)
    box.tick()
    report = read_report(reports)
    assert "причину прочитати не вдалося (OSError)" in report["summary"] and report["problem"] is True


def test_a_restart_after_the_stations_reboot_is_expected(tmp_path, monkeypatch):
    box, _reports, clock = make_box(tmp_path, FakeSession(), [])
    monkeypatch.setattr(camera_pace, "clock", clock)
    told = []
    box.cameraEvent.connect(lambda kind, data: told.append((kind, dict(data))))
    camera_pace.note_uptime(HOST, 300)
    box.tick()
    clock.t += 30
    cj.note(HOST, "sync; reboot", "код 0", answered=True, clock=clock)
    clock.t += 30
    camera_pace.note_uptime(HOST, 15)
    box.tick()
    assert told[0][1]["expected"] is True and told[0][1]["reason"] == ""


def test_a_reboot_the_camera_log_calls_a_command_is_expected_in_the_flight_event(tmp_path, monkeypatch):
    # Bench 2.1.36 row 16: the report said «перезавантаження командою», the flight's event said unexpected.
    lastboot = "format=1\nreason=reboot\n---\n"
    box, reports, clock = make_box(tmp_path, FakeSession(lastboot=lastboot), [])
    monkeypatch.setattr(camera_pace, "clock", clock)
    told = []
    box.cameraEvent.connect(lambda kind, data: told.append((kind, dict(data))))
    camera_pace.note_uptime(HOST, 300)
    box.tick()
    clock.t += 60
    camera_pace.note_uptime(HOST, 10)
    box.tick()
    assert told[0][1]["expected"] is True and told[0][1]["reason"] == "reboot"
    assert read_report(reports)["problem"] is False


def test_the_stations_own_reboot_stays_expected_after_the_camera_answers(tmp_path, monkeypatch):
    # The window of the station's reboot closed when the camera answered, before its boot was read (bench 2.1.36).
    box, _reports, clock = make_box(tmp_path, FakeSession(), [])
    monkeypatch.setattr(camera_pace, "clock", clock)
    told = []
    box.cameraEvent.connect(lambda kind, data: told.append((kind, dict(data))))
    agent_answers(clock)
    camera_pace.note_uptime(HOST, 300)
    box.tick()
    cj.restart_begins("cam", (HOST,), clock=clock)
    cj.restart_ends("cam", clock=clock)
    clock.t += cj.GONE_S + 20
    box.tick()  # gone, still the station's own restart
    agent_answers(clock)
    clock.t += 1
    box.tick()  # back: the window closes
    assert cj.restarting(clock=clock) == (set(), set())
    camera_pace.note_uptime(HOST, 12)  # its boot is read after that
    box.tick()
    assert told[-1][0] == "back" and told[-1][1]["expected"] is True and told[-1][1]["reason"] == ""


def _hang_after_an_ordered_restart(box, clock, agent):
    """The station restarts the camera, it comes back, and 16 s later it hangs: the watchdog restarts it. agent: its
    agent answers at this address (else only its uptime is read here: the agent answers at the other one)."""

    def answers():
        cj.heard(HOST, agent=agent, clock=clock)

    box._wall = lambda: 1_000_000.0 + clock.t
    answers()
    camera_pace.note_uptime(HOST, 300)
    box.tick()
    clock.t += 10
    cj.restart_begins("cam", (HOST,), clock=clock)
    cj.note(HOST, "sync; reboot", "код 0", answered=True, clock=clock)
    cj.restart_ends("cam", clock=clock)
    clock.t += cj.GONE_S + 12
    box.tick()  # gone, the station's own restart
    camera_pace.note_uptime(HOST, 8)
    answers()
    clock.t += 1
    box.tick()  # back
    clock.t += 16
    answers()
    box.tick()
    if agent:
        clock.t += cj.SILENT_S + 1
        box.tick()  # silent, no knock is answered: «Камера зникла»
        clock.t += 5
    clock.t += 20  # the watchdog restarted it
    camera_pace.note_uptime(HOST, 12)


HUNG = "format=1\nreason=watchdog\ncrash=0\nram=0\nflash=1\n---\n"


def test_a_hang_soon_after_the_stations_own_restart_is_not_expected(tmp_path, monkeypatch):
    """Bench 2.1.47, bug 4: «Очікувано (станція перезапускала камеру) · … сторожовий таймер (камера зависла …)»."""
    box, reports, clock = make_box(tmp_path, FakeSession(lastboot=HUNG), [])
    monkeypatch.setattr(camera_pace, "clock", clock)
    told = []
    box.cameraEvent.connect(lambda _kind, data: told.append(dict(data)))
    _hang_after_an_ordered_restart(box, clock, agent=False)
    box.tick()
    written = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(reports.folder.glob("*.json"))]
    hang = written[-1]
    assert hang["kind"] == "camera-restart" and hang["reason"] == "watchdog"
    assert "Очікувано" not in hang["summary"] and hang["expected"] is False and hang["problem"] is True, hang["summary"]
    assert [d["expected"] for d in told] == [True, False], "the first boot was ordered, the second was not"


def test_a_camera_lost_soon_after_the_stations_own_restart_is_not_expected(tmp_path, monkeypatch):
    box, reports, clock = make_box(tmp_path, FakeSession(uptime="12.0 1.0", lastboot=HUNG), [False] * 5)
    monkeypatch.setattr(camera_pace, "clock", clock)
    _hang_after_an_ordered_restart(box, clock, agent=True)
    written = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(reports.folder.glob("*.json"))]
    gone = [r for r in written if r["kind"] == "camera-lost"]
    assert len(gone) == 1 and gone[0]["expected"] is False and gone[0]["problem"] is True, gone
    assert "Очікувано" not in gone[0]["summary"]


def test_an_ordered_restart_read_minutes_later_is_still_expected(tmp_path, monkeypatch):
    box, reports, clock = make_box(tmp_path, FakeSession(), [])
    monkeypatch.setattr(camera_pace, "clock", clock)
    cj.heard(HOST, clock=clock)
    camera_pace.note_uptime(HOST, 300)
    box.tick()
    cj.restart_begins("cam", (HOST,), clock=clock)
    cj.note(HOST, "sync; reboot", "код 0", answered=True, clock=clock)
    cj.restart_ends("cam", clock=clock)
    clock.t += cj.GONE_S + 12
    box.tick()
    cj.heard(HOST, clock=clock)
    clock.t += 1
    box.tick()  # back
    clock.t += cj.BACK_KEPT_S + 20
    camera_pace.note_uptime(HOST, cj.BACK_KEPT_S + 28)  # its uptime is read only now
    box.tick()
    assert read_report(reports)["expected"] is True


def test_station_restart_is_said_while_the_camera_boots_and_a_moment_after():
    clock = Clock()
    assert cj.station_restart(clock=clock) is None
    cj.restart_begins("cam", (HOST,), clock=clock)
    cj.restart_ends("cam", clock=clock)
    clock.t += 20
    assert cj.station_restart(clock=clock) == 20
    cj.restarting(clock=clock)  # gone
    clock.t += 10
    cj.heard(HOST, agent=True, clock=clock)
    clock.t += 1
    assert cj.restarting(clock=clock)[1] == {HOST}  # back
    assert cj.station_restart(clock=clock) is not None and cj.restarted_by_station(HOST, clock=clock)
    clock.t += cj.SHOWN_AFTER_BACK_S + 1
    assert cj.station_restart(clock=clock) is None and cj.restarted_by_station(HOST, clock=clock)
    clock.t += cj.BACK_KEPT_S
    assert not cj.restarted_by_station(HOST, clock=clock)


def test_a_planned_reboot_seen_later_at_the_cameras_other_address_is_not_a_new_restart(tmp_path, monkeypatch):
    # Bench 2026-12-18: the station's own reboot (told at the LAN address), the station restarted, and 11 h later the
    # WireGuard address's boot was reported «перезапустилась, поки станцію було закрито», problem.
    boots = tmp_path / "camera-boots.json"
    wall, clock = Clock(), Clock()
    wall.t = 1_000_000.0
    monkeypatch.setattr(camera_pace, "clock", clock)
    reports = StationReports(tmp_path / "reports", tmp_path / "crash", wall=wall)

    class Refused:
        def __enter__(self):
            raise OSError("no login")

        def __exit__(self, *exc):
            return False

    def box_now(session):
        return CameraBlackBox(
            reports,
            lambda host: session,
            knock=lambda h: True,
            run_async=False,
            clock=clock,
            boots_file=boots,
            wall=wall,
        )

    first = box_now(FakeSession(lastboot="format=1\nreason=reboot\n---\n"))
    camera_pace.note_uptime(HOST, 300)
    camera_pace.note_uptime("10.47.1.1", 300)
    first.tick()
    clock.t += 60
    wall.t += 60
    camera_pace.note_uptime(HOST, 10)  # the station's own reboot, told at the LAN address
    first.tick()
    assert read_report(reports)["problem"] is False
    # The station restarts (a new process); much later the camera is seen at its WireGuard address, no login works.
    camera_pace.reset()
    clock.t = 50.0
    wall.t += 11 * 3600
    second = box_now(Refused())
    camera_pace.note_uptime("10.47.1.1", 11 * 3600 + 10)
    second.tick()
    assert len(list(reports.folder.glob("*.json"))) == 1, "the same boot: no second report"


def test_a_restart_told_by_camera_gone_is_not_told_again_by_its_boot(tmp_path, monkeypatch):
    lastboot = "format=1\nreason=watchdog\n---\n"
    box, _reports, clock = make_box(tmp_path, FakeSession(uptime="20.1 5.0", lastboot=lastboot), [False, True])
    monkeypatch.setattr(camera_pace, "clock", clock)
    told = []
    box.cameraEvent.connect(lambda kind, data: told.append(kind))
    agent_answers(clock)
    camera_pace.note_uptime(HOST, 400)
    box.tick()
    clock.t += cj.SILENT_S + 1
    box.tick()  # gone
    clock.t += cj.PROBE_EVERY_S
    box.tick()  # back, restarted: the black box reads uptime 20 (camera_pace too)
    for _ in range(3):
        clock.t += 1
        camera_pace.note_uptime(HOST, 20 + clock.t - 1000)
        box.tick()
    assert told == ["lost", "back"]


def test_parse_lastboot_without_header():
    assert cj.parse_lastboot("just text") == {"text": "just text"}


def test_camera_shell_notes_logins_and_commands(tmp_path):
    import camera_setup

    class Stream:
        def __init__(self, data=b"ok"):
            self.data = data
            self.channel = type("C", (), {"exit_status_ready": lambda s: True, "recv_exit_status": lambda s: 0})()

        def read(self):
            return self.data

    class Client:
        def connect(self, *a, **k):
            pass

        def exec_command(self, command, timeout=None):
            return None, Stream(), None

        def close(self):
            pass

    with camera_setup.CameraShell(HOST, "root", "pw", tmp_path / "kh", client_factory=Client) as shell:
        shell.run("stty -F /dev/ttyS3 115200 raw")
    actions = [r["action"] for r in cj.recent(HOST)]
    assert actions[0] == "SSH: вхід паролем"
    assert actions[1].startswith("stty -F /dev/ttyS3 115200")
    assert cj.last_heard(HOST) > 0


def lost_reports(reports):
    return sorted(reports.folder.glob("*camera-lost.json"))


def run(box, clock, seconds):
    for _ in range(int(seconds)):
        clock.t += 1
        box.tick()


def test_the_stations_own_update_is_never_a_lost_camera_and_a_later_loss_is(tmp_path):
    # Bench 2.1.32: updating E3822A from ⚙ made two «Камера зникла» (the LAN and the WireGuard address).
    lan, wg = HOST, "10.47.1.1"
    answers = []
    box, reports, clock = make_box(tmp_path, FakeSession(), answers)
    box._knock = lambda host: False
    told = []
    box.cameraEvent.connect(lambda kind, data: told.append(kind))
    for host in (lan, wg):
        cj.heard(host, agent=True, device="E3822A", clock=clock)
    box.tick()
    cj.restart_begins("E3822A", (lan,), clock=clock)
    run(box, clock, 40)  # flashing: silent at both addresses
    cj.restart_ends("E3822A", clock=clock)
    run(box, clock, 60)  # the camera boots
    cj.heard(lan, agent=True, device="E3822A", clock=clock)  # back on the LAN only
    run(box, clock, 1)
    for _ in range(30):
        cj.heard(lan, agent=True, device="E3822A", clock=clock)
        run(box, clock, 1)
    assert lost_reports(reports) == [] and told == []
    run(box, clock, cj.SILENT_S + 2)  # the power pulled afterwards: a real loss
    assert len(lost_reports(reports)) == 1 and told == ["lost"]


def test_a_camera_that_never_comes_back_is_told_and_another_camera_is_not_covered(tmp_path):
    other = "192.168.0.10"
    box, reports, clock = make_box(tmp_path, FakeSession(), [])
    box._knock = lambda host: False
    cj.heard(HOST, agent=True, device="E3822A", clock=clock)
    cj.heard(other, agent=True, device="CDA2F2", clock=clock)
    box.tick()
    cj.restart_begins("E3822A", (HOST,), clock=clock)
    run(box, clock, cj.SILENT_S + 2)
    assert [json.loads(p.read_text(encoding="utf-8"))["camera"]["host"] for p in lost_reports(reports)] == [other]
    cj.restart_ends("E3822A", clock=clock)
    run(box, clock, cj.RESTART_BACK_S - 2)
    assert len(lost_reports(reports)) == 1
    run(box, clock, 4)
    assert len(lost_reports(reports)) == 2


def test_a_reboot_that_never_reached_the_camera_covers_nothing(tmp_path):
    box, reports, clock = make_box(tmp_path, FakeSession(), [])
    box._knock = lambda host: False
    agent_answers(clock)
    box.tick()
    cj.restart_begins("E3822A", (HOST,), clock=clock)
    cj.restart_ends("E3822A", sent=False, clock=clock)
    run(box, clock, cj.SILENT_S + 2)
    assert len(lost_reports(reports)) == 1


def test_an_ordered_restart_is_calm_only_until_the_camera_is_back_or_its_time_runs_out():
    # Bench 2.1.44, bug 3: an ordered restart looked like a failure; it must be calm, but never hide a real loss.
    clock = Clock()
    assert not cj.restart_pending("cam", clock=clock)
    cj.restart_begins("cam", (HOST,), clock=clock)
    cj.restart_ends("cam", clock=clock)
    clock.t += 3
    cj.heard(HOST, agent=True, clock=clock)  # still up: it has not gone down yet
    assert cj.restart_pending("cam", clock=clock)
    clock.t += 20
    assert cj.restart_pending("cam", clock=clock)  # gone
    assert not cj.restart_pending("other", clock=clock), "another camera's silence is a real one"
    clock.t += 40
    cj.heard(HOST, agent=True, clock=clock)
    assert not cj.restart_pending("cam", clock=clock), "back"

    cj.clear()
    cj.restart_begins("cam", (HOST,), clock=clock)
    cj.restart_ends("cam", clock=clock)
    clock.t += cj.RESTART_CALM_S - 1
    assert cj.restart_pending("cam", clock=clock) and cj.station_restart(clock=clock, device="cam") is not None
    clock.t += 2
    assert not cj.restart_pending("cam", clock=clock), "it did not come back: the real alarm"
    assert cj.station_restart(clock=clock, device="cam") is None


def test_another_cameras_restart_never_calms_the_flown_ones_loss():
    clock = Clock()
    cj.restart_begins("other", ("192.168.0.77",), clock=clock)
    clock.t += 10
    assert cj.station_restart(clock=clock, device="cam") is None
    assert cj.station_restart(clock=clock, device="other") == 10 and cj.station_restart(clock=clock) == 10


def test_a_camera_switched_on_while_the_station_is_open_is_not_told_as_a_closed_station(tmp_path, monkeypatch):
    # Bench 2.1.44, bug 8: the station was open, the camera got its power, the report said «поки станцію було закрито».
    clock, wall = Clock(), Clock()
    wall.t = 1_700_000_000.0
    monkeypatch.setattr(camera_pace, "clock", clock)
    reports = StationReports(tmp_path / "reports", tmp_path / "crash", wall=wall)
    boots = tmp_path / "camera-boots.json"
    boots.write_text(json.dumps({HOST: wall.t - 90_000}), encoding="utf-8")  # an earlier run saw an older boot
    box = CameraBlackBox(
        reports,
        lambda host: FakeSession(lastboot="format=1\nreason=power-on\ncrash=0\nram=0\nflash=1\n---\n"),
        knock=lambda h: True,
        run_async=False,
        clock=clock,
        boots_file=boots,
        wall=wall,
    )
    clock.t += 60
    wall.t += 60
    camera_pace.note_uptime(HOST, 11)
    box.tick()
    report = read_report(reports)
    assert "закрито" not in report["summary"] and report["reason"] == "power-on"
    assert report["unwatched"] is True and report["problem"] is False, "still nothing to worry about"


@pytest.mark.parametrize("wait", (0, 12))
def test_a_restart_is_a_restart_however_long_who_flies_was_asked(tmp_path, monkeypatch, wait):
    """Review of PR 1089: the camera had been up 12 s longer by then, and its restart was told as a broken link."""
    session = FakeSession(lastboot="format=1\nreason=watchdog\n---\n")
    box, _reports, clock = make_box(tmp_path, session, [False])
    box._knock = lambda host: False
    monkeypatch.setattr(camera_pace, "clock", clock)
    camera_pace.reset()
    told = []
    box.cameraEvent.connect(lambda kind, data: told.append((kind, data.get("restarted"))))
    agent_answers(clock)
    box.tick()
    boot = clock.t + 4
    for _ in range(25):
        clock.t += 1
        box.tick()
    back = clock.t
    box.leave_alone = lambda host: clock.t - back <= wait
    for _ in range(18):
        clock.t += 1
        session.uptime = f"{clock.t - boot} 1"
        cj.heard(HOST, agent=True, state={}, clock=clock)
        box.tick()
    assert ("back", True) in told and ("back", False) not in told


@pytest.mark.parametrize("word, logins", [("flown", 0), ("soon free", 1), ("free", 1)])
def test_why_a_camera_restarted_is_not_read_while_another_station_flies_it(tmp_path, monkeypatch, word, logins):
    """Review of PR 1089: a new boot time made this station log in to a camera another one was flying."""
    clock, opened = Clock(), []
    monkeypatch.setattr(camera_pace, "clock", clock)
    camera_pace.reset()
    session = FakeSession(lastboot="format=1\nreason=watchdog\n---\n")
    box, reports, _c = make_box(tmp_path, session, [True])
    box._clock, shell_for = clock, box._shell_for
    box._shell_for = lambda host: opened.append(host) or shell_for(host)
    held = [word != "free"]
    box.leave_alone = lambda host: held[0]
    camera_pace.note_uptime(HOST, 600)
    box.tick()
    clock.t += 60
    camera_pace.note_uptime(HOST, 20)
    box.tick()
    assert len(opened) == (word == "free")
    clock.t += 5
    held[0] = word == "flown"
    box.tick()
    clock.t += 12
    box.tick()
    box.tick()
    report = read_report(reports)
    assert len(opened) == logins and report["kind"] == "camera-restart"
    assert ("керує інша станція" in json.dumps(report, ensure_ascii=False)) == (word == "flown")
