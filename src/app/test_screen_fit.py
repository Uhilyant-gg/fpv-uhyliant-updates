"""The station's size on each screen (audit 2.1.48, U9; small displays 2026-12-31)."""

import math
import sys

import pytest

import screen_fit
from screen_fit import DESIGN, POINT_MM, apply, factor_for, pitch_mm, scale_factors

TASKBAR = 48


def points(width, height, scale, factor):
    used = factor if factor is not None else scale
    return width / used, (height - TASKBAR) / used


@pytest.mark.parametrize(
    "width,height,scale",
    [
        (1366, 768, 1.25),  # the audit's cases: 1093×614 points before the taskbar
        (1920, 1080, 1.75),
        (1920, 1080, 2.0),
        (1920, 1200, 2.25),
        (2560, 1440, 2.5),
        (3840, 2160, 3.5),
        (1280, 720, 1.25),
        (1280, 800, 1.5),
    ],
)
def test_a_display_too_small_in_points_gets_a_scale_the_window_fits(width, height, scale):
    factor = factor_for(width, height - TASKBAR, scale)
    assert factor is not None and 1.0 <= factor < scale
    w, h = points(width, height, scale, factor)
    assert w >= DESIGN[0] and h >= DESIGN[1], "the right and the bottom edge are on the screen"
    assert min(w - DESIGN[0], h - DESIGN[1]) < 12, "no smaller than it has to be"


@pytest.mark.parametrize(
    "width,height,scale",
    [(1920, 1080, 1.0), (1920, 1080, 1.25), (1920, 1080, 1.5), (2560, 1440, 2.0), (3840, 2160, 3.0)],
)
def test_a_display_with_room_keeps_the_scale_windows_gave_it(width, height, scale):
    assert factor_for(width, height - TASKBAR, scale) is None


def display(width, height, inches, scale, taskbar=TASKBAR):
    """factor_for() of a display of this size in pixels and inches, its taskbar (points) taken off."""
    dpi = round(math.hypot(width, height) / inches)
    free = height - round(taskbar * scale)
    return factor_for(width, free, scale, pitch=pitch_mm(dpi, dpi, width, height))


@pytest.mark.parametrize(
    "width,height,inches,scale,factor",
    [
        (1920, 1080, 14.0, 1.5, 1.25),  # the owner's second PC: «помітно, на 17 %»
        (1920, 1080, 13.9, 1.5, 1.25),
        (1920, 1080, 15.6, 1.5, 1.25),
        (1920, 1080, 17.3, 1.5, 1.25),
        (1920, 1080, 13.3, 1.5, 1.31),  # smaller glass: a point stays 0.20 mm
        (2880, 1800, 14.0, 2.0, 1.92),
        (1920, 1080, 14.0, 1.75, 1.24),
        (1366, 768, 14.0, 1.25, 1.0),
        (1366, 768, 15.6, 1.25, 1.0),
    ],
)
def test_a_small_display_gets_more_room_but_a_point_stays_readable(width, height, inches, scale, factor):
    assert display(width, height, inches, scale) == factor
    used_mm = factor * 25.4 / round(math.hypot(width, height) / inches)
    assert used_mm >= POINT_MM * 0.98


@pytest.mark.parametrize(
    "width,height,inches,scale",
    [
        (1920, 1080, 15.6, 1.25),  # the owner's first PC
        (1920, 1080, 23.8, 1.0),
        (1920, 1080, 14.0, 1.0),
        (1920, 1080, 14.0, 1.25),
        (1366, 768, 14.0, 1.0),  # Qt cannot go under 1
        (2560, 1440, 27.0, 1.5),
        (3840, 2160, 27.0, 2.0),
    ],
)
def test_a_display_with_the_room_stays_as_windows_has_it(width, height, inches, scale):
    assert display(width, height, inches, scale) is None


def test_the_window_fitting_is_stronger_than_the_points_size():
    assert display(1920, 1080, 10.1, 2.0) == 1.53  # 0.20 mm would be 1.73: the window would stick out


@pytest.mark.parametrize(
    "dpi_x,dpi_y,width,height",
    [
        (0, 0, 1920, 1080),  # not told
        (305, 305, 1920, 1080),  # 16×9 cm written instead of the size: 7 inches
        (30, 30, 1920, 1080),  # a television's or a projector's 1600×900 mm
        (141, 90, 1920, 1080),  # pixels that are not square
        (141, 141, 0, 0),
    ],
)
def test_a_size_that_cannot_be_believed_leaves_only_the_fitting_rule(dpi_x, dpi_y, width, height):
    assert pitch_mm(dpi_x, dpi_y, width, height) == 0.0
    assert factor_for(1920, 1008, 1.5, pitch=pitch_mm(dpi_x, dpi_y, width, height)) is None


def test_a_believable_size_is_millimetres_a_pixel():
    assert pitch_mm(157, 157, 1920, 1080) == pytest.approx(0.1618, abs=1e-4)
    assert pitch_mm(92, 92, 1920, 1080) == pytest.approx(0.2761, abs=1e-4)


def test_each_of_two_displays_is_judged_by_its_own_size():
    monitors = [
        dict(names=["\\\\.\\DISPLAY1"], width=1920, height=1008, scale=1.5, pitch=pitch_mm(157, 157, 1920, 1080)),
        dict(names=["\\\\.\\DISPLAY2"], width=1920, height=1032, scale=1.0, pitch=pitch_mm(92, 92, 1920, 1080)),
    ]
    assert scale_factors(monitors) == {"\\\\.\\DISPLAY1": 1.25}


def test_a_display_with_fewer_real_pixels_than_the_design_gets_no_scale_under_one():
    assert factor_for(1024, 600 - TASKBAR, 1.0) is None  # nothing to take off: Main.qml shrinks the window instead
    assert factor_for(1024, 600 - TASKBAR, 1.25) == 1.0
    assert factor_for(0, 0, 1.0) is None and factor_for(1920, 1080, 0) is None


def test_only_the_small_display_is_changed_and_both_its_names_are_given():
    monitors = [
        {"names": ["\\\\.\\DISPLAY1"], "width": 1920, "height": 1032, "scale": 2.0},  # a laptop panel at 200 %
        {"names": ["\\\\.\\DISPLAY6", "DELL P2417H"], "width": 1920, "height": 1032, "scale": 1.0},
    ]
    assert scale_factors(monitors) == {"\\\\.\\DISPLAY1": 1.61}
    monitors[1].update(width=1366, height=728, scale=1.25)
    assert scale_factors(monitors) == {"\\\\.\\DISPLAY1": 1.61, "\\\\.\\DISPLAY6": 1.13, "DELL P2417H": 1.13}
    env = {}
    assert apply(env, monitors) == "\\\\.\\DISPLAY1=1.61;\\\\.\\DISPLAY6=1.13;DELL P2417H=1.13"
    assert env == {"QT_SCREEN_SCALE_FACTORS": "\\\\.\\DISPLAY1=1.61;\\\\.\\DISPLAY6=1.13;DELL P2417H=1.13"}
    # two monitors of one model: the smaller factor, so the window fits on either
    twins = [
        dict(names=["A", "X"], width=1920, height=1032, scale=2.0),
        dict(names=["B", "X"], width=1366, height=728, scale=1.5),
    ]
    assert scale_factors(twins)["X"] == 1.13


def test_nothing_is_set_when_every_display_has_room_or_a_scale_is_already_chosen():
    roomy = [{"names": ["A"], "width": 1920, "height": 1032, "scale": 1.25}]
    small = [{"names": ["A"], "width": 1920, "height": 1032, "scale": 2.0}]
    env = {}
    assert apply(env, roomy) == "" and env == {}
    for own in ("QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS", "QT_ENABLE_HIGHDPI_SCALING"):
        env = {own: "1"}
        assert apply(env, small) == "" and env == {own: "1"}, "a developer's or a test's own scale stays"

    def broken():
        raise OSError("no displays")

    assert apply({}, None) == "" or sys.platform == "win32"
    old, screen_fit.windows_monitors = screen_fit.windows_monitors, broken
    try:
        assert apply({}) == "", "a display that cannot be asked never stops the start"
    finally:
        screen_fit.windows_monitors = old


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own display list")
def test_this_pcs_displays_are_read():
    monitors = screen_fit.windows_monitors()
    assert monitors, "at least one display"
    for monitor in monitors:
        assert monitor["names"] and monitor["names"][0].startswith("\\\\.\\DISPLAY")
        assert monitor["width"] >= 640 and monitor["height"] >= 400 and 1.0 <= monitor["scale"] <= 5.0
        assert monitor["pitch"] == 0.0 or 0.03 < monitor["pitch"] < 0.7


def test_the_station_asks_before_qt_reads_the_displays():
    from pathlib import Path

    source = Path(__file__).with_name("main.py").read_text(encoding="utf-8")
    assert 0 < source.index("screen_fit.apply()") < source.index("app = QGuiApplication(sys.argv)")
    qml = Path(__file__).with_name("Main.qml").read_text(encoding="utf-8")
    assert "minimumWidth: Math.min(1024" in qml and "minimumHeight: Math.min(640" in qml
