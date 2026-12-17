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


def test_missing_gps_velocity_and_attitude_is_unavailable():
    result = la.estimate(sample(velocityNorth=None, velocityEast=None), *measured_wind())
    assert result['available'] is False
    assert result['reason'] == 'no-attitude'
    assert 'нахилу' in la.REASONS[result['reason']]


def no_gps(**values):
    return sample(velocityNorth=None, velocityEast=None, hdop=None, satellites=None, **values)


def test_level_drone_without_gps_falls_straight_down_with_a_rough_area():
    result = la.estimate(no_gps(roll=1.0, pitch=-1.0), *measured_wind())
    assert result['available'] is True
    assert result['confidence'] == la.ROUGH
    assert result['source'] == 'tilt'
    assert result['distance'] == 0, 'inside the deadband: hovering'


def test_nose_down_without_compass_drifts_forward_relative_to_the_nose():
    result = la.estimate(no_gps(roll=0.0, pitch=-20.0), *measured_wind())
    assert result['confidence'] == la.ROUGH
    assert result['frame'] == 'body'
    assert result['heading_ref'] is None
    assert result['north'] > 40 and abs(result['east']) < 0.1
    assert result['bearing'] == 0
    assert any('відносно носа' in note for note in result['assumptions'])


def test_tilt_works_in_any_direction():
    cases = {
        (20.0, 0.0): 90.0,  # right roll → right
        (-20.0, 0.0): 270.0,  # left roll → left
        (0.0, 20.0): 180.0,  # nose up → backwards
        (15.0, -15.0): 45.0,  # forward and right together
        (-15.0, 15.0): 225.0,  # back and left together
    }
    for (roll, pitch), expected in cases.items():
        result = la.estimate(no_gps(roll=roll, pitch=pitch), *measured_wind())
        assert result['available'] is True
        assert abs(((result['bearing'] - expected + 180) % 360) - 180) < 1.5, (roll, pitch, result['bearing'])


def test_compass_turns_the_tilt_into_a_ground_direction():
    east = la.estimate(no_gps(roll=0.0, pitch=-20.0, yaw=90.0, magPresent=True), *measured_wind())
    assert east['frame'] == 'north'
    assert east['heading_ref'] == 90.0
    assert 89 <= east['bearing'] <= 91
    assert east['east'] > 40
    # ArduPilot reports yaw in −180…180; the station's heading field is the fallback.
    south_west = la.estimate(no_gps(roll=0.0, pitch=-20.0, yaw=-135.0, magPresent=True), *measured_wind())
    assert 224 <= south_west['bearing'] <= 226
    by_heading = la.estimate(no_gps(roll=0.0, pitch=-20.0, heading=180.0, magPresent=True), *measured_wind())
    assert 179 <= by_heading['bearing'] <= 181


def test_yaw_without_a_compass_is_not_a_ground_direction():
    result = la.estimate(no_gps(roll=0.0, pitch=-20.0, yaw=90.0, magPresent=False), *measured_wind())
    assert result['frame'] == 'body'
    assert result['bearing'] == 0
    stale = la.estimate(
        no_gps(roll=0.0, pitch=-20.0, yaw=90.0, magPresent=True, freshness={'yaw': False}), *measured_wind()
    )
    assert stale['frame'] == 'body'


def test_rough_speed_model_is_monotonic_and_capped():
    speeds = [la.tilt_velocity(0.0, -tilt)[2] for tilt in (5, 10, 20, 35, 60, 85)]
    assert speeds == sorted(speeds)
    assert 9 < speeds[1] < 12, speeds[1]
    assert speeds[-1] == speeds[-2], 'beyond the max tilt the speed stops growing'
    assert speeds[-1] <= la.ROUGH_MAX_SPEED_MPS
    assert la.tilt_velocity(0.0, -2.0) == (0.0, 0.0, 0.0)


def test_rough_area_is_clearly_wider_than_the_gps_area():
    tilt = la.estimate(no_gps(roll=0.0, pitch=-20.0), *measured_wind())
    gps = la.estimate(sample(velocityNorth=tilt['horizontal_speed']), *measured_wind())
    assert abs(gps['distance'] - tilt['distance']) < 1
    assert tilt['uncertainty'] > gps['uncertainty'] * 1.4


def test_gps_velocity_always_wins_over_tilt():
    result = la.estimate(sample(velocityNorth=10.0, roll=30.0, pitch=0.0), *measured_wind())
    assert result['source'] == 'gps'
    assert result['confidence'] == la.GOOD
    assert result['bearing'] == 0


def test_lost_gps_falls_back_to_tilt():
    result = la.estimate(
        sample(velocityNorth=None, velocityEast=None, roll=0.0, pitch=-15.0, freshness={'velocityNorth': False}),
        *measured_wind(),
    )
    assert result['available'] is True
    assert result['source'] == 'tilt'


def test_stale_or_broken_attitude_is_refused():
    stale = la.estimate(no_gps(roll=0.0, pitch=-15.0, freshness={'pitch': False}), *measured_wind())
    assert stale['reason'] == 'stale'
    for values in ({'roll': float('nan'), 'pitch': 0.0}, {'roll': 0.0, 'pitch': 400.0}):
        result = la.estimate(no_gps(**values), *measured_wind())
        assert result['available'] is False
        assert result['reason'] == 'invalid'
        assert_finite(result)
    assert la.estimate(no_gps(roll=0.0, pitch=None), *measured_wind())['reason'] == 'no-attitude'


def test_rough_estimate_still_needs_a_height():
    result = la.estimate(no_gps(roll=0.0, pitch=-15.0, relativeAltitude=None, altitude=None), *measured_wind())
    assert result['reason'] == 'no-height'
    baro = la.estimate(no_gps(roll=0.0, pitch=-15.0, relativeAltitude=None, altitude=40.0), *measured_wind())
    assert baro['available'] is True
    assert baro['approximate_height'] is True


def test_tilt_low_pass_follows_slowly_and_restarts_on_missing_values():
    assert la.smooth(None, 10.0, 0.5) == 10.0
    half_second = la.smooth(0.0, 10.0, 0.5)
    assert 3.5 < half_second < 4.5
    assert la.smooth(0.0, 10.0, 10.0) > 9.99
    assert la.smooth(5.0, None, 0.5) is None
    assert la.smooth(5.0, 10.0, -1.0) == 10.0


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
