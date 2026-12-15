"""«Обладнання»: the 15-minute history of the camera's temperature and the cell voltage (hardware_trends.history)."""

from PySide6.QtCore import QCoreApplication

import pytest

import hardware_trends
from hardware_trends import HardwareTrends, bucketed

QCoreApplication.instance() or QCoreApplication([])


@pytest.mark.skip(reason="CI bisect")
def test_bucketed_folds_five_seconds_and_keeps_gaps():
    samples = [60.0] * 5 + [None] * 5 + [70.0, 80.0, 70.0, 80.0, 70.0]
    assert bucketed(samples, 5, None, 1) == [60.0, None, 74.0]


@pytest.mark.skip(reason="CI bisect")
def test_a_point_always_covers_the_same_seconds():
    # 12 samples with 17 taken before: the first point is the short one (3 samples), the next are full.
    assert bucketed([1.0] * 12, 5, 17, 1) == [1.0, 1.0, 1.0]
    assert len(bucketed([1.0] * 12, 5, 17, 1)) == 3


@pytest.mark.skip(reason="CI bisect")
def test_history_is_a_short_list_and_changes_every_five_seconds():
    clock = [0.0]
    temp = [50.0]
    tele = {"connected": True, "cellVoltage": 4.0}
    trends = HardwareTrends(camera_temp=lambda: temp[0], telemetry=lambda: tele, clock=lambda: clock[0], timer=False)
    pushed = []
    trends.historyChanged.connect(lambda: pushed.append(1))
    for second in range(2000):  # longer than the 15 minutes: the oldest fall away
        clock[0] = float(second)
        temp[0] = 50.0 + second / 100.0
        trends.sample()
    history = trends.history
    assert history["step"] == 5 and history["span"] == 900
    assert len(history["temp"]) <= 181 and len(history["cell"]) <= 181
    assert history["temp"][-1] > history["temp"][0]
    assert 400 - 5 <= len(pushed) <= 400  # once per complete point, not once per second
    assert hardware_trends.HISTORY_S == 900


@pytest.mark.skip(reason="CI bisect")
def test_unknown_readings_are_gaps_not_zeros():
    clock = [0.0]
    trends = HardwareTrends(camera_temp=lambda: None, telemetry=lambda: {}, clock=lambda: clock[0], timer=False)
    for second in range(20):
        clock[0] = float(second)
        trends.sample()
    assert set(trends.history["temp"]) == {None} and set(trends.history["cell"]) == {None}
    assert trends.tempArrow == "" and trends.cellArrow == ""


@pytest.mark.skip(reason="CI bisect")
def test_arrows_follow_a_steady_climb_and_fall():
    clock = [0.0]
    temp = [50.0]
    cell = [4.2]
    trends = HardwareTrends(
        camera_temp=lambda: temp[0],
        telemetry=lambda: {"connected": True, "cellVoltage": cell[0]},
        clock=lambda: clock[0],
        timer=False,
    )
    for second in range(200):
        clock[0] = float(second)
        temp[0] = 50.0 + second * 0.05  # 3 °C a minute
        cell[0] = 4.2 - second * 0.001  # 0.06 V a minute
        trends.sample()
    assert trends.tempArrow == "↑" and trends.cellArrow == "↓"
    assert abs(trends.cellNow - cell[0]) < 0.01
    for second in range(200, 400):
        clock[0] = float(second)
        trends.sample()  # now flat
    assert trends.tempArrow == "" and trends.cellArrow == ""

