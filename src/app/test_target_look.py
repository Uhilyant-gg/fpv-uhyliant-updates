"""target_look.py: «Захват цілі» on/off and the held target's box look (owner 2026-12-11), kept station-wide."""

import json
import math

import target_look
from target_look import TargetLook


def test_defaults_are_the_owner_s_corners_one_metre_sixty_percent(tmp_path):
    look = TargetLook(tmp_path / "target-look.json")
    assert look.enabled and look.shape == "corners" and look.metres == 1.0 and look.opacity == 60
    # 1 m at 40 m through 120°: 0.0125 / tan(60°) ≈ 0.72 % of the width, ≈14 px of 1920
    assert abs(look.sideFraction - 0.0125 / math.tan(math.radians(60))) < 1e-9
    assert round(look.pxFor(1920)) == 14
    assert look.pxFor(800) == 12, "never under 12 px"


def test_size_grows_with_the_metres_and_every_choice_is_kept(tmp_path):
    path = tmp_path / "target-look.json"
    look = TargetLook(path)
    look.setShape("circle")
    look.setMetres(4)
    look.setOpacity(85)
    assert round(look.pxFor(1920)) == round(4 * 0.0125 / math.tan(math.radians(60)) * 1920) == 55
    again = TargetLook(path)
    assert (again.shape, again.metres, again.opacity) == ("circle", 4.0, 85)
    again.reset()
    assert (again.shape, again.metres, again.opacity) == ("corners", 1.0, 60)


def test_bad_values_are_clamped_or_ignored(tmp_path):
    path = tmp_path / "target-look.json"
    path.write_text(json.dumps({"enabled": "yes", "shape": "star", "metres": 99, "opacity": 3}), encoding="utf-8")
    look = TargetLook(path)
    assert look.enabled and look.shape == "corners"
    assert look.metres == target_look.METRES_MAX and look.opacity == target_look.OPACITY_MIN
    look.setMetres(float("nan"))
    look.setShape("square")
    assert look.metres == target_look.METRES_MAX and look.shape == "corners"
    look.setMetres(0.01)
    assert look.metres == target_look.METRES_MIN


def test_switching_capture_off_releases_the_target_and_is_kept(tmp_path):
    path = tmp_path / "target-look.json"
    look = TargetLook(path)
    released = []
    look.released.connect(lambda: released.append(1))
    look.toggle()
    assert not look.enabled and released == [1]
    look.setEnabled(False)
    assert released == [1], "only a real change releases"
    assert not TargetLook(path).enabled
    look.toggle()
    assert look.enabled and released == [1], "switching on releases nothing"
