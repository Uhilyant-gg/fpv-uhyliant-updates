"""The scenario tool without a station, a drone or another PC: what it reads, how it judges, what it leaves behind."""

from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_day import pcs, probe, scenario

FLIGHT = "2026-12-31_10-00-00 Камера"


def record(root, start, rows, name=FLIGHT):
    """A black box's folder as the station writes it."""
    folder = root / "Documents" / "FPV Uhyliant" / "Чорна скринька" / name
    folder.mkdir(parents=True)
    (folder / "flight.json").write_text(json.dumps({"cameraId": "cam1"}), encoding="utf-8")
    (folder / "seconds.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + '{"t": 9', encoding="utf-8")
    with gzip.open(folder / probe.flight_recorder.FILE, "wt", encoding="utf-8") as file:
        file.write(json.dumps({"format": probe.flight_recorder.FORMAT, "startedWall": start}) + "\n")
    return folder


def second(t, **more):
    return {"t": t, "fps": 30, "link": "local", "lost": False, "latencyMs": 6, "fcOk": True, "ctrl": "off"} | more


def read(tmp_path, rows, start=1000.0):
    folder = record(tmp_path, start, rows)
    return probe.flight(folder, start, start + 1000)


def names(rows, ok):
    return [r["name"] for r in rows if r["ok"] is ok]


def test_a_flight_is_read_from_the_black_box(tmp_path):
    rows = [second(t, ctrl="active" if t > 30 else "off") for t in range(60) if t not in (40, 41)]
    found = read(tmp_path, rows)
    assert found["seconds"] == 58 and found["gaps"] == 1 and found["ownLost"] == 0
    assert found["values"]["fps"]["med"] == 30 and found["states"]["link"] == {"local": found["settled"]}
    assert found["roles"] == [[1000.0, "off"], [1031.0, "steers"], [1059.0, "gone"]]
    assert "cam1" not in json.dumps(found), "the camera's id leaves only as a hash"


def test_a_flight_without_a_recorder_is_still_read(tmp_path):
    folder = record(tmp_path, 1000.0, [second(t) for t in range(60)])
    (folder / probe.flight_recorder.FILE).unlink()
    assert probe.flight(folder, time.time() - 100, time.time() + 1)["seconds"] == 60


def test_a_good_flight_and_a_bad_one(tmp_path):
    good = scenario.judge_flight(read(tmp_path / "a", [second(t) for t in range(60)]))
    assert names(good, False) == []
    bad = read(tmp_path / "b", [second(t, lost=t > 50, latencyMs=400, fcOk=t < 40) for t in range(60)])
    faults = names(scenario.judge_flight(bad), False)
    assert faults == ["Затримка мережі", "Відео не зникало", "Телеметрія польотника"]


def test_a_pc_that_only_watches_is_not_blamed_for_no_video(tmp_path):
    found = scenario.judge_flight(read(tmp_path, [second(t, reader=True, lost=True, fps=0) for t in range(60)]))
    assert "Відео, втрати, затримка" in names(found, None)
    assert names(found, False) == []


def test_without_a_single_picture_nothing_about_the_link_is_good(tmp_path):
    found = scenario.judge_flight(read(tmp_path, [second(t, lost=True, fps=0, lossPct=0) for t in range(60)]))
    assert names(found, False) == ["Відео"], "the camera is off: one fault, not several"
    assert {"Шлях зв’язку", "Втрати, затримка"} <= set(names(found, None))


def test_at_home_a_way_round_is_a_fault(tmp_path):
    flight = read(tmp_path, [second(t, link="internet") for t in range(60)])
    assert "Шлях зв’язку" in names(scenario.judge_flight(flight, home=True), False)
    assert "Шлях зв’язку" in names(scenario.judge_flight(flight), True)


def test_nothing_measured_is_never_good():
    assert names(scenario.judge_flight(None), True) == []
    assert scenario.judge_pc({"job": "watch", "notRun": "спить"})[0]["ok"] is None
    assert scenario.code([("ПК", scenario.judge_pc({"notRun": "спить"}))]) == 2
    assert scenario.code([]) == 2


def roles(*pairs):
    return {"flight": {"camera": "x", "roles": [list(p) for p in pairs]}}


def test_handover_is_timed_over_two_clocks():
    results = {
        "A": roles((100, "steers"), (150, "reads"), (200, "gone")),
        "B": roles((3700, "reads"), (3754, "steers"), (3800, "gone")),  # its clock is an hour ahead
    }
    found = scenario.judge_together(results, {"A": 0.0, "B": 3600.0}, handover=True)
    assert names(found, False) == [] and "A → B: без керування 4.0 с" in found[-1]["value"]
    both = scenario.judge_together(results, {"A": 0.0, "B": 3650.0}, handover=True)
    assert names(both, False) == ["Керує лише один ПК"]
    # 20 s without the pilot's commands in both cases (owner 2026-12-31), and a few for the press itself.
    for gap, ok in ((21, True), (24, True), (31, False)):
        left = {
            "A": roles((100, "steers"), (150, "gone")),
            "B": roles((100, "reads"), (150 + gap, "steers"), (300, "gone")),
        }
        assert scenario.judge_together(left, {}, handover=True)[-1]["ok"] is ok
    silent = {"A": roles((100, "off"), (200, "gone")), "B": roles((100, "off"), (200, "gone"))}
    assert names(scenario.judge_together(silent, {}, handover=True), None) == [
        "Керує лише один ПК",
        "Передача керування",
    ]


def started(**more):
    close = {"ms": 900, "code": 0, "forced": False, "gone": False}
    row = {"firstMs": 5000, "restarts": 0, "overlapS": 0, "close": close, "codes": [0], "reports": []}
    return {"job": "start", "runs": [row | more], "crashes": []}


def test_starts_are_judged():
    assert names(scenario.judge_pc(started()), False) == []
    forced = {"ms": 30000, "code": None, "forced": True, "gone": False}
    assert names(scenario.judge_pc(started(firstMs=None, close=forced)), False) == [
        "Запуск 1: вікно",
        "Запуск 1: закриття",
    ]
    assert names(scenario.judge_pc(started(codes=[3221225477])), False) == ["Запуск 1: закриття"]
    assert names(scenario.judge_pc(started(left=True)), False) == ["Запуск 1: тимчасові дані"]
    assert names(scenario.judge_pc(started() | {"crashes": ["0xc0000005 у x.dll"]}), False) == ["Журнал збоїв Windows"]


def test_windows_log_counts_only_this_station_since_the_start():
    def event(at, app, pid="0x10"):
        return (
            f"<Event xmlns='x'><System><Provider Name='Application Error'/><TimeCreated SystemTime='{at}'/></System>"
            f"<EventData><Data Name='AppName'>{app}</Data><Data Name='ModuleName'>q.dll</Data>"
            f"<Data Name='ExceptionCode'>c0000005</Data><Data Name='ProcessId'>{pid}</Data></EventData></Event>"
        )

    xml = (
        event("2026-12-31T10:00:05.1Z", "FPV-Uhyliant.exe")
        + event("2026-12-31T09:00:00.1Z", "FPV-Uhyliant.exe")
        + event("2026-12-31T10:00:06.1Z", "other.exe")
        + event("2026-12-31T10:00:07.1Z", "python.exe", "0x22")
    )
    from datetime import UTC, datetime

    began = datetime(2026, 12, 31, 10, tzinfo=UTC).timestamp()
    assert probe.crashes_in(xml, began, {0x22}) == ["c0000005 у q.dll"] * 2


def test_nothing_private_passes():
    text = r"a@b.ua at 192.168.1.9, fe80::1:2:3:4, 50.4501234 30,5234567 C:\Users\Іван\x at 12:30:45"
    assert probe.hide(text) == r"<пошта> at <адреса>, <адреса>, <число> <число> C:\Users\<ім’я>\x at 12:30:45"


class FakeTrial(probe.Trial):
    """The test mode's answers: ``stuck`` never closes, ``armed`` refuses all but its state."""

    def __init__(self, page="home", stuck="", armed=False):
        super().__init__("nothing")
        self.page, self.stuck, self.armed, self.open, self.dark, self.did = page, stuck, armed, [], False, []

    def ask(self, do, name=None, **more):
        self.did.append((do, name))
        if self.armed and do != "state":
            return {"ok": False, "why": "мотори"}
        if do == "state":
            return {"ok": True, "page": self.page} | (
                {"why": "мотори"} if self.armed else {"windows": list(self.open), "dark": self.dark}
            )
        if do == "open":
            self.open.append(name)
        if do == "close" and name != self.stuck:
            self.open.remove(name)
        if do == "press":
            self.dark = not self.dark
        return {"ok": True}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(probe, "SEEN_S", 0)
    monkeypatch.setattr(probe, "STEP_S", 0)


def test_every_window_is_opened_and_closed_and_the_look_put_back():
    trial = FakeTrial()
    found = probe.try_windows(trial)
    assert trial.open == [] and trial.dark is False
    assert names(scenario.judge_windows(found), False) == []
    assert {"account", "devices", "station:osd", "світла/темна тема"} <= {r["name"] for r in found["rows"]}
    assert not {"hardware", "setup"} & {r["name"] for r in found["rows"]}


def test_motors_on_or_unknown_leaves_the_windows_alone():
    trial = FakeTrial(page="flight", armed=True)
    assert names(scenario.judge_windows(probe.try_windows(trial)), None) == ["Вікна"]
    assert {do for do, _ in trial.did} == {"state"}


def test_a_window_that_stays_is_a_fault_and_ends_the_round(monkeypatch):
    until = probe.Trial.until
    monkeypatch.setattr(probe.Trial, "until", lambda self, ready, _seconds: until(self, ready, 0.05))
    found = probe.try_windows(FakeTrial(stuck="station:osd"))
    assert found["rows"][-1]["name"] == "station:osd" and found["rows"][-1]["closeMs"] is None
    assert names(scenario.judge_windows(found), False)[-1] == "Вікно station:osd"


def test_the_first_run_wizard_is_put_off_also_when_its_button_comes_late():
    class Opening(FakeTrial):
        early = 2  # the button is not on the screen yet: the first presses are refused

        def ask(self, do, name=None, **more):
            if (do, name) != ("press", "wizardLater"):
                return super().ask(do, name, **more)
            self.early -= 1
            if self.early < 0:
                self.open.remove("firstRunWizard")
            return {"ok": self.early < 0}

    trial = Opening()
    trial.open.append("firstRunWizard")
    found = probe.try_windows(trial)
    assert trial.open == [] and names(scenario.judge_windows(found), False) == []


def test_on_empty_data_the_wizard_is_waited_for_before_the_windows(monkeypatch):
    trial, waited = FakeTrial(), []
    monkeypatch.setattr(probe, "Trial", lambda _mark: trial)
    monkeypatch.setattr(
        trial, "until", lambda ready, seconds: waited.append(ready({"windows": ["firstRunWizard"]})) or (1, 1)
    )
    monkeypatch.setattr(probe, "try_windows", lambda _trial: {"rows": len(waited)})
    monkeypatch.setattr(probe, "close_station", lambda _stations: {})
    monkeypatch.setattr(probe, "reports", lambda *_: [])
    exe, data = Path(sys.executable), Path("nothing")
    monkeypatch.setattr(probe.subprocess, "Popen", lambda *_a, **_k: SimpleNamespace(pid=0))
    assert probe._one_start({"windows": True}, exe, data)["windows"]["rows"] == 2
    waited.clear()
    monkeypatch.setattr(probe, "_camera_shown", lambda *_: 1)
    assert probe._one_start({"windows": True, "signed": "x"}, exe, data)["windows"]["rows"] == 1


def test_only_its_own_processes_are_ended():
    sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
    mine, other = subprocess.Popen(sleeper), subprocess.Popen(sleeper)
    try:
        stations = probe.Stations(root=mine.pid)
        end = time.monotonic() + 10
        while not stations.look() and time.monotonic() < end:
            time.sleep(0.05)
        assert mine.pid in {p.pid for p in stations.look()}
        assert stations.met[mine.pid].used()[1] > 0
        probe.end_by_force(stations)
        mine.wait(10)
        assert other.poll() is None and stations.look() == []
    finally:
        mine.kill()
        other.kill()


def test_the_start_file_of_the_other_pc_is_put_back(tmp_path, monkeypatch):
    start_file = tmp_path / "trial.cmd"
    start_file.write_text("theirs", encoding="utf-8")
    seen = []

    def schtasks(args, **_):
        seen.append(start_file.read_text(encoding="utf-8"))
        inner = json.loads((tmp_path / "inner.json").read_text(encoding="utf-8"))
        Path(inner["started"]).write_text("1")
        Path(inner["out"]).write_text('{"job": "start"}')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(probe.subprocess, "run", schtasks)
    job = {"folder": str(tmp_path), "startFile": str(start_file), "task": "T", "limit": 5, "job": {"do": "start"}}
    assert probe.desk(job) == {"job": "start"}
    assert "probe.py" in seen[0] and start_file.read_text(encoding="utf-8") == "theirs"
    # Cut in the middle last time: their own text is in the kept copy, and comes back first.
    start_file.with_name("trial.cmd.kit-kept").write_text("theirs", encoding="utf-8")
    start_file.write_text("ours", encoding="utf-8")
    monkeypatch.setattr(probe.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=1))
    assert "notRun" in probe.desk(job)
    assert start_file.read_text(encoding="utf-8") == "theirs"


def test_the_other_pc_is_asked_only_by_its_known_key():
    ssh = {"user": "u", "key": "k", "knownHosts": "h", "alias": "second"}
    options = pcs.Remote({"name": "B", "ssh": ssh, "folder": "C:/x"})._options()
    assert {"StrictHostKeyChecking=yes", "BatchMode=yes", "HostKeyAlias=second"} <= set(options)
    assert pcs.quoted("a'b") == "'a''b'"


def test_a_pc_that_cannot_be_reached_does_not_stop_the_other(tmp_path, monkeypatch, capsys):
    def gone(self):
        raise pcs.Unreachable("спить")

    settings = tmp_path / "pcs.json"
    ssh = {"user": "u", "key": "k", "knownHosts": "h"}
    settings.write_text(
        json.dumps({"pcs": [{"name": "A"}, {"name": "B", "ssh": ssh, "folder": "x"}]}), encoding="utf-8"
    )
    monkeypatch.setattr(pcs.Remote, "prepare", gone)
    load = {"failed": "не міряю"}
    monkeypatch.setattr(pcs.Local, "do", lambda self, job: {"job": "watch", "load": load, "crashes": [], "reports": []})
    asked = ["watch", "--settings", str(settings), "--out", str(tmp_path), "--seconds", "1"]
    assert scenario.main(asked) == 2
    said = capsys.readouterr().out
    assert "B: Перевірка цього ПК — спить" in said and "A: Журнал збоїв Windows" in said
    assert re.search(r"Лишається для рук власника", said)


def test_the_next_trial_number_needs_no_new_settings(tmp_path):
    for age, name in ((200, "data-rc9"), (100, "data-rc10")):
        inner = tmp_path / name / "FPV-Uhyliant-Trial" / "FPV-Uhyliant"
        inner.mkdir(parents=True)
        os.utime(inner, (time.time() - age,) * 2)
    pattern = str(tmp_path / "data-*")
    assert [p.name for p in probe.places([pattern])] == ["data-rc10", "data-rc9"]
    assert len(probe.data_folders({"data": [pattern], "only": True})) == 2
    assert probe.places(["", None]) == []


def test_a_station_that_is_not_there_is_not_started(tmp_path):
    assert "notRun" in probe.start({"exe": str(tmp_path / "no.exe"), "folder": str(tmp_path)})


def test_the_kit_starts_alone_on_another_pc(tmp_path):
    """The other PC has only what is copied there: a module the station's code began to import must come along."""
    for file in pcs.KIT:
        shutil.copy(file, tmp_path)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"} | {"PYTHONUTF8": "1"}
    done = subprocess.run(
        [sys.executable, str(tmp_path / "probe.py"), "clock"], input="?\n", capture_output=True, text=True, env=env
    )
    assert done.returncode == 0, done.stderr
    assert abs(float(done.stdout.split()[0]) - time.time()) < 60
