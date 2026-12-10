"""«Збільшення: Авто» of the zone (zone_autozoom.py, owner 2026-12-10)."""

import numpy as np
import pytest

import zone_tracker
from zone_autozoom import DEFAULT_SIZE, HOLD_S, STEP_S, AutoZoom, wanted_zoom


class Clock:
    def __init__(self):
        self.t = 50.0

    def __call__(self):
        return self.t


def test_the_target_takes_about_a_third_of_the_window():
    for size in (0.06, 0.08, 0.1, 0.125, 0.15):
        zoom = wanted_zoom(size)
        assert 2.0 <= zoom <= 6.0 and zoom * 2 == int(zoom * 2)  # half steps
        if 2.0 < zoom < 6.0:
            assert abs(size * zoom - 1 / 3) < 0.05  # the target's share of the window's width
    assert wanted_zoom(0.01) == 6.0 and wanted_zoom(0.5) == 2.0  # ×2…×6
    assert wanted_zoom(0) == wanted_zoom(DEFAULT_SIZE) == 2.5  # unknown size: the tracked patch's


def test_a_fast_target_gets_a_wider_window():
    assert wanted_zoom(0.04) == 6.0
    assert wanted_zoom(0.04, speed=0.25) == 4.0
    assert wanted_zoom(0.04, speed=2.0) == 2.0


def test_a_new_target_jumps_at_once_then_moves_slowly_without_pumping():
    clock = Clock()
    auto = AutoZoom(clock)
    assert auto.step(0.0, 0.0, 4.0) is None  # the size not measured yet: waits a moment
    assert auto.step(0.06, 0.0, 4.0) == 5.5  # measured: at once
    zoom = 5.5
    # the wanted zoom wobbles by half a step: nothing moves
    for i in range(40):
        clock.t += 0.1
        assert auto.step(0.06 if i % 2 else 0.065, 0.0, zoom) is None
    # it really changed (the target got closer): first it must stay so for HOLD_S, then half a step every STEP_S
    steps = []
    start = clock.t
    for _ in range(80):
        clock.t += 0.1
        new = auto.step(0.15, 0.0, zoom)
        if new is not None:
            steps.append((round(clock.t - start, 1), new))
            zoom = new
    assert [z for _, z in steps] == [5.0, 4.5, 4.0, 3.5, 3.0, 2.5, 2.0]
    assert steps[0][0] >= HOLD_S
    assert all(b[0] - a[0] >= STEP_S - 1e-9 for a, b in zip(steps, steps[1:]))


def test_a_short_change_never_moves_the_window():
    clock = Clock()
    auto = AutoZoom(clock)
    auto.step(0.06, 0.0, 4.0)
    for _ in range(int(HOLD_S / 0.1) - 2):
        clock.t += 0.1
        assert auto.step(0.15, 0.0, 5.5) is None
    clock.t += 0.1
    assert auto.step(0.06, 0.0, 5.5) is None  # back before HOLD_S: forgotten
    for _ in range(5):
        clock.t += 0.1
        assert auto.step(0.15, 0.0, 5.5) is None


@pytest.mark.parametrize("radius", [4, 8, 14])
def test_the_tracker_measures_the_clicked_targets_size(radius):
    rng = np.random.default_rng(3)
    frame = rng.normal(80, 4, (180, 320))
    yy, xx = np.mgrid[:180, :320]
    frame[(yy - 90) ** 2 + (xx - 160) ** 2 <= radius * radius] += 90
    size = zone_tracker.target_size(frame, 160, 90)
    assert 1.2 * radius <= size <= 3.3 * radius  # its diameter, roughly
    tracker = zone_tracker.ZoneTracker()
    tracker.aim(0.5, 0.5)
    tracker.update(frame.astype(np.float32))
    assert tracker.size == pytest.approx(size / 320)


def test_plain_ground_has_no_size():
    frame = np.random.default_rng(4).normal(80, 0.5, (180, 320))
    assert zone_tracker.target_size(frame, 160, 90) == 0.0
