"""The trail tells the map only about new points, so a long flight does not freeze the map (2.0.34)."""

from flight_track import DRAW_MAX, FlightTrackRuntime, sparse


class Router:
    telemetry = {}


def _at(router, lat):
    router.telemetry = {'connected': True, 'latitude': lat, 'longitude': 30.0, 'heading': 90}


def test_trail_signal_only_when_a_point_is_added():
    router = Router()
    track = FlightTrackRuntime(router, interval_ms=10**6)
    trail = []
    track.trailChanged.connect(lambda: trail.append(1))
    _at(router, 50.0)
    track.sample()
    track.sample()  # the same place: no new point, the map redraws nothing
    assert track.count == 1 and len(trail) == 1
    _at(router, 50.001)
    track.sample()
    assert track.count == 2 and len(trail) == 2
    assert track.pointsFrom(1) == [{'lat': 50.001, 'lon': 30.0}]


def test_the_whole_trail_is_kept_and_only_the_drawn_line_is_lighter():
    """Owner 2026-12-10 «Б»: the trail of this flight from its very start, nothing dropped; the map stays quick."""
    import time

    router = Router()
    track = FlightTrackRuntime(router, interval_ms=10**6)
    start = track.revision
    for i in range(DRAW_MAX):
        _at(router, 50.0 + i * 0.0001)  # ≈11 m apart
        track.sample()
    assert track.revision == start and track.count == DRAW_MAX, "short flight: every point drawn"
    began = time.monotonic()
    for i in range(DRAW_MAX, 40000):
        _at(router, 50.0 + i * 0.0001)
        track.sample()
    assert time.monotonic() - began < 20
    assert track.keptCount == 40000, "nothing dropped, however long the flight"
    assert track.allPoints()[0] == (50.0, 30.0) and track.allPoints()[-1][0] == 50.0 + 39999 * 0.0001
    assert track.count <= DRAW_MAX and track.revision > start, "the drawn line is redrawn sparser now and then"
    drawn = track.pointsFrom(0)
    assert drawn[0] == {'lat': 50.0, 'lon': 30.0}, "the drawn line still starts where the flight began"
    gap_m = (50.0 + 39999 * 0.0001 - drawn[-1]['lat']) * 111320
    assert 0 <= gap_m < track._draw_m, "and comes within one drawn step of the last point (the map joins the rest)"
    # The link or the telemetry lost: nothing is cleared.
    router.telemetry = {'connected': False}
    track.sample()
    assert track.keptCount == 40000 and track.hasPosition
    track.clear()
    assert track.count == 0 and track.keptCount == 0


def test_sparse_keeps_the_ends():
    pts = [(50.0, 30.0 + i * 1e-6) for i in range(100)]
    out = sparse(pts, 10)
    assert out[0] == pts[0] and out[-1] == pts[-1] and len(out) < 20


def test_recent_keeps_only_the_last_minutes():
    from flight_track import recent

    pts = [(50.0, 30.0 + i * 0.001) for i in range(5)]
    stamps = [0, 100, 200, 300, 400]
    assert recent(pts, stamps, now=400, seconds=0) == pts, "0 = the whole flight"
    assert recent(pts, stamps, now=400, seconds=120) == pts[3:]
    assert recent(pts, stamps, now=1000, seconds=120) == [], "an old trail is gone"
    assert recent([], [], now=5, seconds=120) == []


def test_recent_points_follow_the_clock():
    router, now = Router(), [0.0]
    track = FlightTrackRuntime(router, interval_ms=10**6, clock=lambda: now[0])
    for i in range(4):
        now[0] = i * 100.0
        _at(router, 50.0 + i * 0.001)
        track.sample()
    now[0] = 330.0
    assert len(track.recentPoints(0)) == 4
    assert [p['lat'] for p in track.recentPoints(2)] == [50.003], "only the last 2 minutes"
    assert len(track.recentPoints(10)) == 4
