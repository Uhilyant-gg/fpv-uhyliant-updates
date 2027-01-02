"""The trial station and the station installed on the same computer are two stations to the camera: one Windows store,
the agent's secrets of the trial its own. Real station objects around the agent stand-in of test_control_handover.py."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src" / "app"), str(ROOT / "tools" / "trial_station")]
import camera_agent as ca  # noqa: E402
import test_control_handover as two  # noqa: E402
import trial_driver  # noqa: E402
import trial_main  # noqa: E402

SECRET = b"p" * 32  # what is kept in Windows for the whole user


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """One computer: ``start(name, folder)`` is a station of it, a trial with its data in ``folder``, else the installed."""
    store, world = two.Vault(), two.World()
    monkeypatch.setattr(two, "Vault", lambda: store)
    made = ca.CameraAgent

    def start(name, folder=None):
        monkeypatch.setattr(ca, "CameraAgent", trial_main.another_station(made, folder) if folder else made)
        # The numbers its keys are made of: other ones for every station, as real chance gives.
        return two.station(tmp_path, world, name, SECRET, 0x11 * (1 + len(list(tmp_path.iterdir()))))

    start.store, start.world = store, world
    return start


def flying(agent):
    agent._ensure()
    two.turn(agent)
    two.turn(agent)
    assert agent.controlRole == "pilot" and agent.enabled
    return agent


def joined(agent, shell):
    agent._ensure()
    agent._read_answers()
    assert agent.controlRole == "reader" and not agent.enabled
    assert not any("start-stop-daemon" in c or "kill" in c for c in shell.ran), "the other one's agent is not touched"


@pytest.mark.parametrize("first, second", ((None, "T"), ("T", None), ("T", "U")))
def test_a_station_started_beside_the_flying_one_only_reads(pc, first, second):
    """The installed one flies and a trial starts, the other way round, a second trial with other data."""
    a = flying(pc("перша", first)[0])
    key, kept = a._key, dict(pc.store.data)
    b, shell, link = pc("друга", second)
    joined(b, shell)
    for _ in range(3):
        two.turn(b)
        b._auto()
        two.turn(a)
    assert pc.world.agent.pilot == a._me() != b._me() and a.controlRole == "pilot" and a.enabled and a._key == key
    assert a.video_mine("cam") and not b.video_mine("cam")
    b.close()
    assert {k: pc.store.data[k] for k in kept} == kept, "the key the flying one comes back with is where it was"
    assert not any("kill" in c for c in shell.ran) and not [d for d in link.sent if d[3] == 1]
    two.turn(a)
    assert a.controlRole == "pilot" and a.enabled


@pytest.mark.parametrize("first, second", ((None, "T"), ("T", None)))
def test_a_station_left_open_at_home_gives_the_drone_to_who_flies(pc, first, second):
    """The trial flew and stays open on its home screen, then the installed one flies the same drone; and back."""
    a = flying(pc("перша", first)[0])
    b, shell, _link = pc("друга", second)
    joined(b, shell)
    two.home(a)
    b._open_at = -1e9
    two.turn(b)
    two.turn(b)
    assert pc.world.agent.pilot == b._me() and b.controlRole == "pilot"
    a._devices.activeId = ""
    for _ in range(3):
        two.turn(a)
    assert a.controlRole == "reader" and pc.world.agent.pilot == b._me(), "the one at home takes nothing back"


def test_a_trial_started_again_is_the_same_station(pc):
    first, *_ = pc("a", "T")
    second, *_ = pc("b", "T")
    other, *_ = pc("c", "U")
    installed, *_ = pc("d")
    assert first._me() == second._me()
    assert len({first._me(), other._me(), installed._me()}) == 3
    assert installed._me() == ca.owner_of(SECRET), "the installed one is who it was"


def test_it_is_named_the_trial_and_lives_without_windows_store():
    class Agent:
        _station_name = "PC-1"

        def __init__(self, vault=None):
            self.vault = vault

    agent = trial_main.another_station(Agent, "T")()
    assert agent._station_name == "PC-1-trial" and agent.vault is None


def test_the_trials_agent_is_made_with_its_own_keys(monkeypatch, tmp_path):
    """own_settings() itself: the station takes the class from camera_agent when it makes its agent."""
    import app_paths
    import single_instance
    import window_memory
    from PySide6.QtCore import QStandardPaths

    for module, name in (
        (app_paths, "ORGANIZATION"),
        (single_instance, "server_name"),
        (window_memory, "restore"),
        (ca, "CameraAgent"),
    ):
        monkeypatch.setattr(module, name, getattr(module, name))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    seen = {}

    class Agent:
        _station_name = "PC-1"

        def __init__(self, vault):
            seen["vault"] = vault

    monkeypatch.setattr(ca, "CameraAgent", Agent)
    try:
        trial_main.own_settings()
    finally:
        QStandardPaths.setTestModeEnabled(False)
    store = two.Vault()
    ca.CameraAgent(vault=store)
    for key in (ca.RESUME_SECRET, ca.VAULT_KEY, ca.BOOT_VAULT):
        seen["vault"].put(key, b"x")
        assert store.get(key) is None and seen["vault"].get(key) == b"x"
        seen["vault"].delete(key)
    assert store.data == {}
    text = (ROOT / "src/app/startup_cameras.py").read_text(encoding="utf-8")
    assert "    from camera_agent import CameraAgent\n" in text, "taken when the agent is made, not at the import"


def test_another_station_is_seen_in_whatever_case(monkeypatch):
    import psutil
    import single_instance

    monkeypatch.setattr(single_instance, "server_name", lambda: "fpv-Station-Ivan-trial")
    monkeypatch.setattr(psutil, "net_connections", lambda kind: [])
    names = []
    monkeypatch.setattr(trial_driver.os, "listdir", lambda folder: names)
    assert trial_driver._other_station() is False
    names.append("FPV-station-IVAN")
    assert trial_driver._other_station() is True


def test_a_restart_of_the_trial_that_falls_while_starting_ends_at_once_too():
    text = Path(trial_main.__file__).read_text(encoding="utf-8")
    assert "    except BaseException:\n        station.fell_while_starting()\n        raise" in text
