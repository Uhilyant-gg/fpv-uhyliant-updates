"""The landing-area estimate: physics, uncertainty and honest refusal."""

import math

import landing_area as la


def sample(**values):
    base = {
        'connected': True,
        'relativeAltitude': 100.0,
        'altitude': None,
        'velocityNorth': 0.0,
        'velocityEast': 0.0,
        'velocityDown': 0.0,
        'climb': None,
        'hdop': 1.0,
        'satellites': 12,
        'freshness': {},
    }
    base.update(values)
    return base


def measured_wind(speed=2.0, from_deg=0.0):
    return ({'speedMs': speed, 'fromDeg': from_deg}, 'measured')


def assert_finite(result):
    for key, value in result.items():
        if isinstance(value, float):
            assert math.isfinite(value), key


def test_zero_horizontal_speed_falls_straight_down():
    result = la.estimate(sample(), *measured_wind())
    assert result['available'] is True
    assert result['distance'] == 0
    assert result['bearing'] == 0
    assert 4.4 <= result['time_s'] <= 4.6
    assert result['semi_major'] >= la.MIN_RADIUS_M


def test_forward_motion_moves_the_area_north():
    result = la.estimate(sample(velocityNorth=10.0), *measured_wind())
    assert result['available'] is True
    assert result['north'] > 40
    assert abs(result['east']) < 0.1
    assert result['bearing'] == 0


def test_sideways_motion_moves_the_area_east():
    result = la.estimate(sample(velocityEast=10.0), *measured_wind())
    assert result['available'] is True
    assert result['east'] > 40
    assert abs(result['north']) < 0.1
    assert 85 <= result['bearing'] <= 95


def test_climbing_extends_the_fall_time():
    level = la.estimate(sample(velocityDown=None, climb=0.0), *measured_wind())
    rising = la.estimate(sample(velocityDown=None, climb=3.0), *measured_wind())
    assert rising['time_s'] > level['time_s']


def test_descending_shortens_the_fall_time():
    falling = la.estimate(sample(velocityDown=3.0), *measured_wind())
    level = la.estimate(sample(), *measured_wind())
    assert falling['time_s'] < level['time_s']


def test_wind_never_moves_the_centre_of_the_area():
    calm = la.estimate(sample(velocityNorth=5.0), None, None)
    tail = la.estimate(sample(velocityNorth=5.0), {'speedMs': 8.0, 'fromDeg': 180.0}, 'measured')
    head = la.estimate(sample(velocityNorth=5.0), {'speedMs': 8.0, 'fromDeg': 0.0}, 'measured')
    cross = la.estimate(sample(velocityNorth=5.0), {'speedMs': 8.0, 'fromDeg': 270.0}, 'measured')
    assert tail['north'] == calm['north'] and tail['east'] == calm['east']
    assert head['north'] == calm['north'] and head['east'] == calm['east']
    assert cross['north'] == calm['north'] and cross['east'] == calm['east']


def test_known_wind_narrows_the_area_and_missing_wind_widens_it():
    calm = la.estimate(sample(velocityNorth=5.0), {'speedMs': 2.0, 'fromDeg': 0.0}, 'measured')
    unknown = la.estimate(sample(velocityNorth=5.0), None, None)
    assert unknown['uncertainty'] > calm['uncertainty']
    assert unknown['confidence'] == la.DEGRADED
    assert any('немає джерела вітру' in note for note in unknown['assumptions'])


def test_measured_wind_allows_a_good_estimate():
    result = la.estimate(sample(), *measured_wind())
    assert result['confidence'] == la.GOOD
    assert result['wind_used'] is True
    assert result['wind_kind'] == 'measured'


def test_forecast_wind_is_only_degraded():
    result = la.estimate(sample(), {'speedMs': 3.0, 'fromDeg': 90.0}, 'forecast')
    assert result['confidence'] == la.DEGRADED
    assert any('прогнозу' in note for note in result['assumptions'])


def test_missing_wind_still_gives_a_rough_area():
    result = la.estimate(sample(), None, None)
    assert result['available'] is True
    assert result['confidence'] == la.DEGRADED
    assert result['wind_used'] is False


def test_stale_telemetry_hides_the_prediction():
    stale = la.estimate(sample(freshness={'velocityNorth': False}), *measured_wind())
    assert stale['available'] is False
    assert stale['reason'] == 'stale'
    assert stale['confidence'] == la.UNAVAILABLE


def test_missing_height_is_unavailable():
    result = la.estimate(sample(relativeAltitude=None, altitude=None), *measured_wind())
    assert result['available'] is False
    assert result['reason'] == 'no-height'


def test_zero_height_means_on_the_ground():
    result = la.estimate(sample(relativeAltitude=0.0, altitude=None), *measured_wind())
    assert result['available'] is False
    assert result['reason'] == 'on-ground'


def test_plain_altitude_is_only_an_approximate_height():
    result = la.estimate(sample(relativeAltitude=None, altitude=60.0), *measured_wind())
    assert result['available'] is True
    assert result['confidence'] == la.DEGRADED
    assert result['approximate_height'] is True


def test_missing_gps_velocity_is_unavailable():
    result = la.estimate(sample(velocityNorth=None, velocityEast=None), *measured_wind())
    assert result['available'] is False
    assert result['reason'] == 'no-motion'


def test_missing_vertical_speed_widens_the_area():
    without = la.estimate(sample(velocityDown=None, climb=None), *measured_wind())
    with_value = la.estimate(sample(velocityDown=0.0), *measured_wind())
    assert without['available'] is True
    assert without['confidence'] == la.DEGRADED
    assert without['vertical_known'] is False
    assert without['uncertainty'] >= with_value['uncertainty']
    assert any('вертикальна швидкість' in note for note in without['assumptions'])


def test_nan_and_infinite_inputs_never_reach_the_result():
    for values in (
        {'velocityNorth': float('nan')},
        {'velocityEast': float('inf')},
        {'relativeAltitude': float('inf')},
        {'climb': float('nan')},
    ):
        result = la.estimate(sample(**values), *measured_wind())
        assert_finite(result)
        assert result['available'] is False


def test_extreme_but_valid_values_stay_finite_and_capped():
    result = la.estimate(
        sample(relativeAltitude=5000.0, velocityNorth=25.0, velocityEast=10.0),
        {'speedMs': 20.0, 'fromDeg': 45.0},
        'measured',
    )
    assert result['available'] is True
    assert_finite(result)
    assert result['semi_major'] <= la.MAX_RADIUS_M
    assert result['semi_minor'] <= la.MAX_RADIUS_M
    assert result['distance'] > 100


def test_no_telemetry_and_invalid_shapes_are_refused():
    assert la.estimate(None)['reason'] == 'no-telemetry'
    assert la.estimate({'connected': False})['reason'] == 'no-telemetry'
    assert la.estimate('not a dict')['reason'] == 'no-telemetry'


def test_uncertainty_is_never_negative():
    for wind in (None, {'speedMs': 0.0, 'fromDeg': 0.0}, {'speedMs': 30.0, 'fromDeg': 90.0}):
        result = la.estimate(sample(velocityNorth=2.0), wind, 'measured' if wind else None)
        assert result['semi_major'] >= la.MIN_RADIUS_M
        assert result['semi_minor'] >= la.MIN_RADIUS_M
        assert result['uncertainty'] >= la.MIN_RADIUS_M


def test_quality_flags_make_a_good_estimate_degraded():
    result = la.estimate(sample(hdop=5.0, satellites=4), *measured_wind())
    assert result['available'] is True
    assert result['confidence'] == la.DEGRADED
