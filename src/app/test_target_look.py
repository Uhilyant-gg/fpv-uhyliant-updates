"""target_look.py: «Захват цілі» on/off and the held target's box look (owner 2026-12-11), kept station-wide."""

import json
import math

import target_look
from target_look import TargetLook


def test_defaults_are_the_owner_s_corners_one_metre_sixty_percent(tmp_path):
    look = TargetLook(tmp_path / "target-look.json")
    assert look.enabled and look.shape == "corners" and look.metres == 1.0 and look.opacity == 60
    assert look.mode == "track", "«Стежити за ціллю» by default"
    assert [m["key"] for m in look.modeChoices] == ["track", "point"]
    assert [m["name"] for m in look.modeChoices] == ["Стежити за ціллю", "Точка на екрані"]
    assert look.colour == "green" and look.colourHex == "#9cf0b4", "the mark's colour as before"
    assert [c["key"] for c in look.colourChoices] == ["green", "white", "yellow", "cyan", "red"]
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
    look.setColour("cyan")
    look.setMode("point")
    again = TargetLook(path)
    assert (again.shape, again.metres, again.opacity) == ("circle", 4.0, 85)
    assert again.colour == "cyan" and again.colourHex == "#6fe3ff" and again.mode == "point"


def test_bad_values_are_clamped_or_ignored(tmp_path):
    path = tmp_path / "target-look.json"
    path.write_text(
        json.dumps(
            {
                "enabled": "yes",
                "zone": True,
                "mode": "follow",
                "colour": "pink",
                "shape": "star",
                "metres": 99,
                "opacity": 3,
            }
        ),
        encoding="utf-8",
    )
    look = TargetLook(path)
    assert look.enabled and look.mode == "track" and look.colour == "green" and look.shape == "corners"
    look.setColour("purple")
    assert look.colour == "green"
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


def test_the_mode_is_kept_and_a_bad_one_ignored(tmp_path):
    """«Що робить захват» (owner 2026-12-16): kept station-wide, changeable any time; the old zone key is dropped."""
    path = tmp_path / "target-look.json"
    look = TargetLook(path)
    seen = []
    look.changed.connect(lambda: seen.append(look.mode))
    look.setMode("point")
    look.setMode("zone")
    assert look.mode == "point" and seen == ["point"]
    assert json.loads(path.read_text(encoding="utf-8"))["mode"] == "point"
    assert "zone" not in json.loads(path.read_text(encoding="utf-8"))


def test_the_zoom_window_is_x3_in_a_free_corner_and_both_are_kept(tmp_path):
    path = tmp_path / "target-look.json"
    look = TargetLook(path)
    assert look.zoom == 3.0 and look.zoomCorner == "auto"
    assert (look.zoomMin, look.zoomMax) == (2.0, 8.0)
    look.setZoom(5.5)
    look.setZoomCorner("bl")
    look.setZoomCorner("middle")  # not a corner: ignored
    look.setZoom(float("nan"))
    again = TargetLook(path)
    assert again.zoom == 5.5 and again.zoomCorner == "bl"
    again.setZoom(40)
    assert again.zoom == 8.0
    again.setZoom(1)
    assert again.zoom == 2.0
    path.write_text(json.dumps({"zoom": "x", "zoomCorner": 3}), encoding="utf-8")
    bad = TargetLook(path)
    assert bad.zoom == 3.0 and bad.zoomCorner == "auto"


def test_the_zoom_window_place_sticks_like_the_other_windows(tmp_path):
    """Owner 2026-12-17 «вікно зуму не прилягає до країв екрану і не магнітиться до інших вікон»."""
    look = TargetLook(tmp_path / "look.json")
    win = [0.5, 0.0, 0.3, 0.4]  # another window at the top
    # near the area's edge: flush with it
    got = look.zoomSpot(0.004, 0.6, 0.25, 0.3, [], 2.0, False)
    assert (got["x"], got["y"]) == (0.0, 0.6)
    # near the other window's left side: stuck to it
    got = look.zoomSpot(0.245, 0.003, 0.25, 0.3, [win], 2.0, False)
    assert abs(got["x"] - 0.25) < 1e-9 and got["y"] == 0.0
    # dropped over it: the nearest place beside it, never over it
    got = look.zoomSpot(0.45, 0.0, 0.25, 0.3, [win], 2.0, True)
    assert got["x"] + 0.25 <= 0.5 + 1e-9 or got["x"] >= 0.8 - 1e-9 or got["y"] >= 0.4 - 1e-9, got
    # resized: the moving edge stops at the window
    out = look.zoomResize(0.0, 0.0, 0.25, 0.3, 0.0, 0.0, 0.6, 0.3, [win], 2.0)
    assert abs(out["w"] - 0.5) < 1e-9
    # rubbish from QML is left out
    assert look.zoomSpot(0.3, 0.3, 0.2, 0.2, [["a"], None, [0, 0, 0, 0]], 2.0, True) == {"x": 0.3, "y": 0.3}
    # the pilot's place is remembered
    look.setZoomPlace(0.75, 0.7)
    again = TargetLook(tmp_path / "look.json")
    assert (again.zoomCorner, again.zoomX, again.zoomY) == ("place", 0.75, 0.7)


def test_the_zoom_window_closes_the_slit_to_a_facing_window(tmp_path):
    """2.1.36 bench: ≈50 px of slit under the map; the station's own corner lies flush against its neighbour."""
    look = TargetLook(tmp_path / "look.json")
    map_box = [0.7, 0.0, 0.3, 0.3]
    # at the right edge, 0.05 below the map: pulled up flush
    got = look.zoomFlush(0.75, 0.35, 0.25, 0.3, [map_box], 2.0)
    assert abs(got["y"] - 0.3) < 1e-9 and abs(got["x"] - 0.75) < 1e-9, got
    # far from any window: untouched
    assert look.zoomFlush(0.0, 0.6, 0.25, 0.3, [map_box], 2.0) == {"x": 0.0, "y": 0.6}
    # beside a window with a slit: closed along the row
    got = look.zoomFlush(0.38, 0.0, 0.25, 0.3, [map_box], 2.0)
    assert abs(got["x"] - 0.45) < 1e-9, got
    # never into a place that is taken
    assert look.zoomFlush(0.75, 0.35, 0.25, 0.3, [map_box, [0.7, 0.3, 0.3, 0.05]], 2.0)["y"] >= 0.35 - 1e-9


def test_a_resized_zoom_window_keeps_its_shape_unless_shift(tmp_path):
    look = TargetLook(tmp_path / "look.json")
    # dragged by the right edge wider: the height follows (pixel shape 16:9 on a 2:1 area: h = w * 2 / (16/9))
    out = look.zoomKeepShape(0.0, 0.0, 0.4, 0.2, 16 / 9, "r", [], 2.0)
    assert abs(out["h"] - out["w"] * 2 / (16 / 9)) < 1e-6 and out["w"] >= 0.12, out
    assert look.zoomKeepShape(0.1, 0.1, 0.3, 0.3, 0.0, "r", [], 2.0) == {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3}
