"""busy_pc: what it counts and when it refuses to load the PC (the measure itself is run by hand)."""

import sys

import pytest

from virtual_camera import busy_pc


def test_gaps_count_the_silence_at_both_ends():
    got = busy_pc.gaps([0.5, 1.0, 1.02, 1.04, 9.0], 1.0, 2.0)
    assert got["n"] == 3 and got["maxMs"] == 960 and got["over200ms"] == 1
    assert busy_pc.gaps([], 0.0, 3.0)["maxMs"] == 3000, "nothing came at all"


def test_the_real_station_is_recognised():
    assert busy_pc.station_runs(["explorer.exe", "FPV-Uhyliant.exe"])
    assert not busy_pc.station_runs(["FPV-Uhyliant-Launcher.exe", "python.exe"])


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_no_load_while_the_station_runs_and_never_for_long(monkeypatch):
    monkeypatch.setattr(busy_pc, "run", lambda *a: pytest.fail("the load was started"))
    monkeypatch.setattr(busy_pc, "station_runs", lambda: True)
    with pytest.raises(SystemExit):
        busy_pc.main([])
    monkeypatch.setattr(busy_pc, "station_runs", lambda: False)
    with pytest.raises(SystemExit):
        busy_pc.main(["--seconds", "100"])


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_load_leaves_enough_memory_unless_told_otherwise(monkeypatch):
    seen = []
    monkeypatch.setattr(busy_pc, "station_runs", lambda: False)
    monkeypatch.setattr(busy_pc, "run", lambda *a: seen.append(a) or {})
    monkeypatch.setattr("psutil.Process.nice", lambda *a: None)
    busy_pc.main(["--hogs", "0", "--variants", "flight"])
    assert seen[0][4] == busy_pc.KEEP_FREE_MB >= 1500
    with pytest.raises(SystemExit):
        busy_pc.main(["--hogs", "0", "--leave-mb", "10"])


def test_the_video_and_the_controls_never_get_the_same_port():
    for _ in range(200):
        video, control = busy_pc.free_ports()
        with control:
            assert not video <= control.getsockname()[1] <= video + 11
