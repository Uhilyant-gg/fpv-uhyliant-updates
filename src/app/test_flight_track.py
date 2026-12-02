"""The trail tells the map only about new points, so a long flight does not freeze the map (2.0.34)."""

from flight_track import KEEP, FlightTrackRuntime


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


def test_revision_changes_only_when_old_points_change():
    router = Router()
    track = FlightTrackRuntime(router, interval_ms=10**6)
    start = track.revision
    for i in range(KEEP):
        _at(router, 50.0 + i * 0.001)
        track.sample()
    assert track.revision == start
    _at(router, 60.0)
    track.sample()  # over KEEP: the older half thinned, the map redraws the whole line once
    assert track.revision == start + 1 and track.count < KEEP
    track.clear()
    assert track.revision == start + 2 and track.count == 0
