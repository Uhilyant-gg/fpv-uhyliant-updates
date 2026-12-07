"""The flight screen's floating windows never lie over each other (window_layout.py)."""

import random

import pytest

import window_layout as wl

WIDE = 1366 / 680  # a laptop's flight area under the flight bar, right of the side panel


def open_windows(count, aspect=WIDE, w=wl.DEFAULT_WIDTH):
    rects = []
    for _ in range(count):
        spot = wl.next_spot(rects, w, aspect)
        if spot is None:
            rects.append((1 - w - wl.MARGIN, wl.MARGIN, w))
            rects = wl.settle(rects, aspect, order=list(range(len(rects) - 1)))
        else:
            rects.append(spot)
    return rects


@pytest.mark.parametrize("count", [1, 2, 3, 4])
def test_new_windows_go_into_free_space_top_right_then_down(count):
    rects = open_windows(count)
    assert wl.no_overlaps(rects, WIDE)
    assert abs(rects[0][0] + rects[0][2] - (1 - wl.MARGIN)) < 1e-9 and abs(rects[0][1] - wl.MARGIN) < 1e-9
    if count >= 2:
        assert abs(rects[1][0] - rects[0][0]) < 1e-9 and rects[1][1] > rects[0][1], "right under the first"


def test_a_full_column_goes_on_in_a_new_column_to_its_left_from_the_top():
    rects = open_windows(4)
    left = [r for r in rects if r[0] < rects[0][0]]
    assert left and abs(left[0][1] - wl.MARGIN) < 1e-9 and abs(left[0][0] + left[0][2] + wl.GAP - rects[0][0]) < 1e-9


def test_the_zone_starts_bottom_right_and_keeps_the_top_right_corner_free():
    x, y, w = wl.next_spot([], 0.3, WIDE, from_bottom=True)
    assert abs(x + w - (1 - wl.MARGIN)) < 1e-9 and abs(y + wl.height(w, WIDE) - (1 - wl.MARGIN)) < 1e-9
    second = wl.next_spot([(x, y, w)], 0.3, WIDE, from_bottom=True)
    assert second[1] < y and wl.no_overlaps([(x, y, w), second], WIDE), "the next one above it"


def test_the_owners_screenshot_map_dropped_over_the_zone():
    """2026-12-07: the map lay over the lower half of the zone. Dropped there, the map stays; the zone moves away."""
    zone = (0.69, 0.0, 0.31)
    rects = [zone, (0.69, 0.6, 0.31)]
    out = wl.drop(1, (0.69, 0.33, 0.31), rects, WIDE, old=rects[1])
    assert wl.no_overlaps(out, WIDE)
    assert abs(out[1][1] - 0.33) < 0.03, "the dropped map is where the pilot put it (snapped)"


def test_dropped_right_onto_another_they_swap():
    a, b = (0.69, 0.01, 0.3), (0.69, 0.6, 0.3)
    out = wl.drop(1, a, [a, b], WIDE, old=b)
    assert out[1][:2] == pytest.approx(a[:2]) and out[0][:2] == pytest.approx(b[:2]), "the other takes the old place"


def test_dropped_partly_over_another_the_other_moves_aside_not_over_a_third():
    rects = open_windows(3)
    x, y, w = rects[0]
    out = wl.drop(2, (x - 0.1, y + 0.05, w), rects, WIDE, old=rects[2])
    assert wl.no_overlaps(out, WIDE)
    assert out[2][0] == pytest.approx(x - 0.1, abs=wl.SNAP) and out[2][1] == pytest.approx(y + 0.05, abs=wl.SNAP * WIDE)


def test_a_drop_with_no_room_to_move_the_others_goes_to_the_nearest_free_place():
    aspect = 1.0
    rects = wl.tile(3, aspect, cap=0.6)
    out = wl.drop(2, rects[0], rects, aspect, old=rects[2])
    assert wl.no_overlaps(out, aspect)


def test_a_drop_snaps_to_the_edges_and_to_the_neighbour():
    a = (0.5, 0.1, 0.3)
    out = wl.drop(1, (0.5 + 0.005, 0.1 + wl.height(0.3, WIDE) + wl.GAP + 0.008, 0.2), [a, (0.0, 0.7, 0.2)], WIDE)
    assert out[1][0] == pytest.approx(0.5) and out[1][1] == pytest.approx(0.1 + wl.height(0.3, WIDE) + wl.GAP)
    edge = wl.drop(0, (0.995 - 0.3, 0.004, 0.3), [a], WIDE)
    assert edge[0][:2] == pytest.approx((0.7, 0.0))


def test_resizing_never_reaches_the_neighbour_or_leaves_the_area():
    top, under = (0.69, 0.01, 0.3), (0.69, 0.01 + wl.height(0.3, WIDE) + wl.GAP, 0.3)
    limit = wl.max_width(0, 0.99, 0.01, [top, under], WIDE)
    assert limit == pytest.approx(0.3, abs=1e-6), "it touches the window right under it already"
    alone = wl.max_width(0, 0.99, 0.01, [top], WIDE)
    assert alone == pytest.approx(wl.widest(WIDE)) or 0.01 + wl.height(alone, WIDE) <= 1 + 1e-9
    left = (0.3, 0.01, 0.2)
    grow = wl.max_width(0, 0.99, 0.01, [top, left], WIDE)
    assert 0.99 - grow >= 0.5 + wl.GAP - 1e-6


@pytest.mark.parametrize("aspect", [0.6, 1.0, 1.3, WIDE, 3.0, 5.0])
def test_a_new_shape_of_the_area_keeps_every_window_apart_and_on_it(aspect):
    rects = open_windows(3, WIDE)
    out = wl.settle(rects, aspect)
    assert wl.no_overlaps(out, aspect)


def test_no_room_makes_every_window_smaller_together_then_tiles():
    aspect = 4.0  # a very low area: three 0.3-wide windows cannot stand side by side at that size
    out = wl.settle([(0.1, 0.0, 0.3), (0.5, 0.0, 0.3), (0.7, 0.0, 0.3)], aspect)
    assert wl.no_overlaps(out, aspect) and all(r[2] < 0.3 for r in out)
    tiled = wl.tile(4, 0.5)
    assert wl.no_overlaps(tiled, 0.5) and len({round(r[2], 6) for r in tiled}) == 1


def test_a_window_that_has_room_stays_where_it_is():
    rects = [(0.05, 0.5, 0.25), (0.69, 0.01, 0.3)]
    assert wl.settle(rects, WIDE) == rects


def test_saved_places_that_overlap_are_fixed_and_the_last_used_keeps_its_place():
    rects = [(0.1, 0.1, 0.3), (0.12, 0.15, 0.3), None]
    out = wl.settle(rects, WIDE, order=[1, 0])
    assert out[1] == rects[1] and out[2] is None and wl.no_overlaps(out, WIDE)


def test_random_drops_never_leave_an_overlap():
    rng = random.Random(7)
    for aspect in (1.0, WIDE, 2.6):
        rects = open_windows(3, aspect)
        for _ in range(300):
            i = rng.randrange(3)
            out = wl.drop(
                i, (rng.uniform(-0.1, 1), rng.uniform(-0.1, 1), rng.uniform(0.05, 0.8)), rects, aspect, old=rects[i]
            )
            assert wl.no_overlaps(out, aspect), (aspect, rects, out)
            rects = out


def test_free_drop_stays_exactly_or_stops_next_to_the_neighbour_which_never_moves():
    a = (0.6, 0.1, 0.3)
    out = wl.free_drop(1, (0.1234, 0.4321, 0.2), [a, (0.0, 0.7, 0.2)], WIDE)
    assert out[1] == pytest.approx((0.1234, 0.4321, 0.2)) and out[0] == a
    out = wl.free_drop(1, (0.45, 0.15, 0.2), [a, (0.0, 0.7, 0.2)], WIDE)
    assert out[0] == a and wl.no_overlaps(out, WIDE)
    assert out[1][0] + 0.2 + wl.GAP == pytest.approx(0.6) and out[1][1] == pytest.approx(0.15), "against its left side"


def test_random_free_drops_never_overlap_and_never_move_the_others():
    rng = random.Random(11)
    for aspect in (1.0, WIDE, 2.6):
        rects = open_windows(3, aspect)
        for _ in range(300):
            i = rng.randrange(3)
            out = wl.free_drop(i, (rng.uniform(-0.1, 1), rng.uniform(-0.1, 1), rng.uniform(0.05, 0.8)), rects, aspect)
            assert wl.no_overlaps(out, aspect)
            assert all(out[j] == rects[j] for j in range(3) if j != i), "the others never move"
            rects = out
