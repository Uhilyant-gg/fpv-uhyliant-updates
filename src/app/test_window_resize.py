"""Free resize of the flight screen's windows (owner 2026-12-16): any proportions, a lock on each window (locked by
default), edges stick to the area and to the other windows, size, place and lock are remembered per window."""

import pytest

import window_layout as wl
from test_extra_windows import make, no_overlaps

WIDE = 1366 / 680


# --- the geometry ----------------------------------------------------------------------------------------------------
def test_one_edge_moves_alone_and_the_proportions_change():
    out = wl.resize((0.4, 0.3, 0.2, 0.2), (0.4, 0.3, 0.35, 0.2), [], WIDE)
    assert out == pytest.approx((0.4, 0.3, 0.35, 0.2))


def test_a_corner_moves_two_edges():
    out = wl.resize((0.4, 0.3, 0.2, 0.2), (0.3, 0.3, 0.3, 0.5), [], WIDE)
    assert out == pytest.approx((0.3, 0.3, 0.3, 0.5))


def test_a_moving_edge_sticks_to_the_edge_of_the_area():
    out = wl.resize((0.5, 0.3, 0.2, 0.2), (0.5, 0.3, 0.496, 0.2), [], WIDE)
    assert out[0] + out[2] == pytest.approx(1.0)
    out = wl.resize((0.5, 0.3, 0.2, 0.2), (0.5, 0.008, 0.2, 0.492), [], WIDE)
    assert out[1] == pytest.approx(0.0) and out[1] + out[3] == pytest.approx(0.5)


def test_a_moving_edge_sticks_to_another_windows_edge():
    other = (0.7, 0.0, 0.3, 0.6)
    under = (0.3, 0.8, 0.2, 0.2)
    out = wl.resize((0.2, 0.0, 0.2, 0.2), (0.2, 0.0, 0.496, 0.596), [other, under], WIDE)
    assert out[0] + out[2] == pytest.approx(0.7), "flush against the neighbour's left side"
    assert out[3] == pytest.approx(0.6), "level with the neighbour's bottom"


def test_a_resize_never_goes_over_a_neighbour():
    other = (0.6, 0.0, 0.4, 0.5)
    out = wl.resize((0.2, 0.1, 0.2, 0.2), (0.2, 0.1, 0.7, 0.2), [other], WIDE)
    assert out[0] + out[2] == pytest.approx(0.6)


def test_a_window_cannot_shrink_to_nothing():
    out = wl.resize((0.4, 0.3, 0.3, 0.3), (0.69, 0.59, 0.01, 0.01), [], WIDE)
    assert out[2] == pytest.approx(wl.MIN_WIDTH) and out[3] == pytest.approx(wl.height(wl.MIN_WIDTH, WIDE))
    assert out[0] + out[2] == pytest.approx(0.7) and out[1] + out[3] == pytest.approx(0.6), "the still corner stays"


def test_the_snap_distance_is_about_ten_pixels():
    assert 8 <= wl.SNAP * 1366 <= 12


def test_a_free_shape_keeps_its_height_through_drop_and_settle():
    a, b = (0.0, 0.0, 0.2, 0.7), (0.5, 0.0, 0.4, 0.3)
    out = wl.drop(0, (0.1, 0.1, 0.2, 0.7), [a, b], WIDE, old=a)
    assert out[0] == pytest.approx((0.1, 0.1, 0.2, 0.7))
    assert wl.settle(out, WIDE) == out
    low = wl.settle(out, 4.0)
    assert wl.no_overlaps(low, 4.0) and len(low[0]) == 4


# --- the runtime -----------------------------------------------------------------------------------------------------
def place_of(rt, i):
    return tuple(round(rt.windows[i][k], 4) for k in ("x", "y", "w", "h"))


def test_every_window_is_locked_by_default_and_a_locked_one_does_not_resize(tmp_path):
    rt, _ = make(tmp_path)
    i = rt.open("thermal")
    assert rt.windows[i]["locked"] is True
    before = dict(rt.windows[i])
    rt.resize(i, 0.2, 0.2, 0.5, 0.5)
    assert rt.windows[i]["w"] == before["w"] and rt.windows[i]["h"] is None


def test_an_unlocked_window_takes_any_shape(tmp_path):
    rt, _ = make(tmp_path)
    i = rt.open("thermal")
    rt.setLocked(i, False)
    rt.resize(i, 0.2, 0.2, 0.25, 0.6)
    assert place_of(rt, i) == (0.2, 0.2, 0.25, 0.6)


def test_each_window_keeps_its_own_lock_size_and_place_across_a_restart(tmp_path):
    rt, _ = make(tmp_path)
    a, b = rt.open("thermal"), rt.open("map")
    rt.setLocked(b, False)
    rt.resize(b, 0.05, 0.1, 0.3, 0.8)
    rt.place(a, 0.7, 0.0, rt.windows[a]["w"])
    want = place_of(rt, b)
    again, _ = make(tmp_path)
    assert again.restoreSession() == 2
    by_id = {w["streamId"]: (i, w) for i, w in enumerate(again.windows) if w["open"]}
    assert by_id["thermal"][1]["locked"] is True and by_id["map"][1]["locked"] is False
    assert place_of(again, by_id["map"][0]) == want


def test_a_closed_window_comes_back_with_its_size_and_lock(tmp_path):
    rt, _ = make(tmp_path)
    i = rt.open("map")
    rt.setLocked(i, False)
    rt.resize(i, 0.05, 0.1, 0.3, 0.8)
    rt.close(i)
    i = rt.open("map")
    assert place_of(rt, i) == (0.05, 0.1, 0.3, 0.8) and rt.windows[i]["locked"] is False


def test_the_live_resize_stops_at_the_neighbour(tmp_path):
    rt, _ = make(tmp_path)
    a, b = rt.open("thermal"), rt.open("map")
    wa, wb = rt.windows[a], rt.windows[b]
    start = (wa["x"], wa["y"], wa["w"], rt._height(wa["w"]))
    got = rt.resized(a, *start[:3], start[3], start[0], start[1], start[2], 0.95)
    assert got["y"] + got["h"] == pytest.approx(wb["y"], abs=1e-5)
    assert no_overlaps(rt)


# --- the target zoom window ------------------------------------------------------------------------------------------
def test_the_zoom_window_keeps_its_lock_and_size(tmp_path):
    from target_look import TargetLook

    look = TargetLook(tmp_path / "look.json")
    assert look.zoomLocked is True and (look.zoomW, look.zoomH) == (0.0, 0.0), "locked, its own size"
    look.setZoomSize(0.4, 0.5)
    assert look.zoomW == 0.0, "locked: the size stays"
    look.setZoomLocked(False)
    look.setZoomSize(0.4, 0.5)
    again = TargetLook(tmp_path / "look.json")
    assert again.zoomLocked is False and (again.zoomW, again.zoomH) == (0.4, 0.5)


# --- only these windows ----------------------------------------------------------------------------------------------
def test_only_the_video_map_and_zoom_windows_can_be_resized():
    """Owner 2026-12-16: the data windows («Зв'язок», «Обладнання», Starlink, «Пульт») are not resizable."""
    from pathlib import Path

    here = Path(__file__).resolve().parent
    users = {
        p.name
        for p in here.glob("[!_]*.qml")
        if p.name != "ResizeHandles.qml" and "ResizeHandles {" in p.read_text(encoding="utf-8")
    }
    assert users == {"ExtraVideoWindow.qml", "TargetZoom.qml"}
    for p in here.glob("[!_]*.qml"):
        if p.name != "ResizeHandles.qml":
            text = p.read_text(encoding="utf-8")
            assert not any(c in text for c in ("SizeHorCursor", "SizeVerCursor", "SizeFDiagCursor")), p.name
            assert "SizeBDiagCursor" not in text, p.name
