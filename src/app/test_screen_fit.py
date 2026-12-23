"""The window fits the screen at any Windows scale (audit 2.1.48, U9)."""

import sys

import pytest

import screen_fit
from screen_fit import DESIGN, apply, factor_for, scale_factors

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


def test_the_station_asks_before_qt_reads_the_displays():
    from pathlib import Path

    source = Path(__file__).with_name("main.py").read_text(encoding="utf-8")
    assert 0 < source.index("screen_fit.apply()") < source.index("app = QGuiApplication(sys.argv)")
    qml = Path(__file__).with_name("Main.qml").read_text(encoding="utf-8")
    assert "minimumWidth: Math.min(1024" in qml and "minimumHeight: Math.min(640" in qml
