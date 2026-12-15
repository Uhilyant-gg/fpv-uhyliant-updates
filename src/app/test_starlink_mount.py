"""The dish's angle to the drone's nose: found in level flight, a typed one wins, kept per camera."""

import starlink_mount as sm


def tel(heading=90.0, speed=10.0, roll=2.0, pitch=-3.0, **more):
    return {'connected': True, 'heading': heading, 'groundSpeed': speed, 'roll': roll, 'pitch': pitch, **more}


def test_direction_of_travel_from_gps_first_else_the_flight_controllers_heading():
    assert sm.drone_heading(tel(heading=370)) == 10
    t = {'connected': True, 'velocityNorth': 0.0, 'velocityEast': 8.0, 'heading': 0}
    assert round(sm.drone_heading(t)) == 90, "no compass: a heading of 0 is not where the drone flies"
    assert sm.drone_heading({'connected': True, 'velocityNorth': 1.0, 'velocityEast': 1.0}) is None, "too slow"
    assert sm.drone_heading({'connected': False, 'heading': 10}) is None


def test_only_level_and_fast_flight_counts():
    assert sm.level_and_fast(tel())
    assert not sm.level_and_fast(tel(speed=3))
    assert sm.level_and_fast(tel(pitch=-15)), "a multirotor leans forward to fly"
    assert not sm.level_and_fast(tel(roll=35))
    assert not sm.level_and_fast(tel(pitch=-30))


def test_angle_once_the_samples_agree_also_across_north():
    est = sm.MountEstimator()
    for i in range(sm.MIN_SAMPLES - 1):
        heading = (i * 37) % 360
        est.add((heading + 350 + (i % 3 - 1)) % 360, heading)  # the dish 350° (−10°) from the nose, ±1°
    assert est.angle() is None, "not enough yet"
    est.add((10 + 350) % 360, 10)
    assert est.angle() == 350


def test_scattered_samples_give_no_angle():
    est = sm.MountEstimator()
    for i in range(sm.MIN_SAMPLES * 2):
        est.add((i * 53) % 360, 0)
    assert est.angle() is None


def test_store_keeps_manual_and_auto_per_camera(tmp_path):
    path = tmp_path / 'mount.json'
    store = sm.MountStore(path)
    store.set('c1', 'auto', 35, 'yaw')
    store.set('c1', 'manual', -90)
    again = sm.MountStore(path)
    assert again.get('c1') == {'manual': 270, 'auto': 35, 'autoSource': 'yaw'}
    assert again.get('c2') == {'manual': None, 'auto': None, 'autoSource': None}
    (tmp_path / 'bad.json').write_text('not json')
    assert sm.MountStore(tmp_path / 'bad.json').get('c1') == {'manual': None, 'auto': None, 'autoSource': None}


def test_the_dish_heading_comes_from_its_attitude_while_it_is_sure():
    status = {'dishYawDeg': 10.0, 'dishYawAltDeg': 350.0, 'azimuthDeg': 120.0, 'attitudeConverged': True}
    assert sm.dish_headings(status) == {'yaw': 10.0, 'yawAlt': 350.0, 'boresight': 120.0}
    assert sm.preferred_source(status, None) == 'yaw'
    assert sm.preferred_source(status, 'yawAlt') == 'yawAlt', 'the reading that followed the flight'
    unsure = dict(status, attitudeConverged=False)
    assert sm.dish_headings(unsure) == {'boresight': 120.0}
    assert sm.preferred_source(unsure, 'yaw') == 'boresight'
    assert sm.preferred_source({}, None) is None
    assert sm.level_and_fast({'groundSpeed': 8}, dish_tilt=(5, 3))
    assert not sm.level_and_fast({'groundSpeed': 8}, dish_tilt=(40, 3)), 'no FC attitude: the dish says it leans'


def test_flight_controller_heading_is_trusted_only_when_it_matches_the_gps_direction():
    check = sm.HeadingCheck()
    east = {'connected': True, 'groundSpeed': 10.0, 'velocityNorth': 0.0, 'velocityEast': 10.0, 'roll': 3, 'pitch': -15}
    for _ in range(sm.HeadingCheck.NEEDED - 1):
        check.observe({**east, 'heading': 95})
    assert check.trusted is None, "not enough yet"
    check.observe({**east, 'heading': 88})
    assert check.trusted is True
    check.observe({**east, 'groundSpeed': 1.0, 'velocityEast': 1.0, 'heading': 0})  # hovering: not counted
    assert check.trusted is True
    for _ in range(sm.HeadingCheck.WINDOW):
        check.observe({**east, 'heading': 0})  # no compass: stuck at north while flying east
    assert check.trusted is False


DISH = {'dishYawDeg': 50.0, 'dishYawAltDeg': 310.0, 'attitudeConverged': True, 'azimuthDeg': 80.0, 'tiltDeg': 30.0}


def test_typed_angle_turns_the_azimuth_the_starlink_app_shows():
    # Owner 2026-12-15: the dish turned 35° clockwise from the nose, the app says 80° → the nose points at 45°.
    saved = {'manual': 35, 'auto': None, 'autoSource': None}
    assert sm.heading_source(DISH, saved) == 'boresight'
    assert sm.drone_heading_from_dish(DISH, saved) == 45.0
    # Across north: 10° − 35° = 335°.
    assert sm.drone_heading_from_dish(dict(DISH, azimuthDeg=10.0), saved) == 335.0


def test_flat_dish_azimuth_is_not_used():
    saved = {'manual': 35, 'auto': None, 'autoSource': None}
    flat = dict(DISH, tiltDeg=3.0)
    assert not sm.boresight_usable(flat)
    assert sm.heading_source(flat, saved) == 'yaw'  # its attitude instead
    assert sm.drone_heading_from_dish(flat, saved) == 15.0
    assert not sm.boresight_usable(dict(DISH, elevationDeg=85.0))
    only_azimuth = {'azimuthDeg': 80.0, 'tiltDeg': 2.0}
    assert sm.heading_source(only_azimuth, saved) is None
    assert sm.drone_heading_from_dish(only_azimuth, saved) is None


def test_learned_angle_turns_the_reading_it_was_learned_with():
    saved = {'manual': None, 'auto': 20, 'autoSource': 'yawAlt'}
    assert sm.heading_source(DISH, saved) == 'yawAlt'
    assert sm.drone_heading_from_dish(DISH, saved) == 290.0
    assert sm.drone_heading_from_dish(DISH, {'manual': None, 'auto': None, 'autoSource': None}) is None
