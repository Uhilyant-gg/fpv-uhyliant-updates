"""Where the drone itself would come down if it lost thrust, as a read-only estimate.

This module is deliberately pure: it takes telemetry numbers and returns numbers. It imports no
Qt, no vehicle runtime and no command interface, so no code path from here can reach the aircraft's
controls. The station only draws the result over the pilot's video.

Model and honest limits:

* The prediction starts from the measured state: the horizontal ground velocity vector and the
  vertical velocity at the moment of the hypothetical loss of thrust. Acceleration is gravity.
* The centre of the area is the inertial continuation of that motion: no drag model is invented,
  because the station does not know the airframe's mass, drag area or attitude behaviour.
* Wind is a vector. A falling body is pushed by it partially, and the station does not know how
  much, so wind never moves the centre: it widens the uncertainty area instead. That is
  conservative and avoids false precision.
* Height above the surface is only known when the flight controller reports it relative to the
  take-off point (`relativeAltitude`). A plain altitude may be above sea level, so it is accepted
  only as a rough height and the prediction is marked degraded. Unknown terrain is never treated as
  zero.
* Without a wind source the area grows by a conservative unknown-wind term. The wind source is a
  separate boundary (`wind` argument and `wind_kind`), so a measured wind can be plugged in later.

Rough estimate without GPS (owner decision 2026-12-17, option А):

* Without a ground velocity vector (no GPS, GPS lost, Betaflight that reports only speed and course) the
  horizontal velocity is guessed from the attitude: a multirotor flies where its thrust is tilted, in ANY
  direction (pitch and roll together). Body tilt vector: forward = -cos(roll)·sin(pitch), right = sin(roll)
  (station convention: pitch > 0 nose up, roll > 0 right wing down, the same as the OSD horizon).
* Steady flight balances the tilted thrust against drag: m·g·tan(tilt) = ½·ρ·CdA·v², so
  v = K·sqrt(tan(tilt)) with K = sqrt(2·g / (ρ·CdA/m)). Mass and drag are unknown on an unknown drone, so K is
  one documented constant (`ROUGH_SPEED_K`, ≈ a 5–7" FPV quad, CdA/m ≈ 0.03 m²/kg) and the speed error is LARGE
  (`ROUGH_VELOCITY_SIGMA_*`): the ring is clearly wider than with GPS.
* Direction on the ground needs a heading. Only a compass makes the attitude yaw a real heading (without one,
  Betaflight's and ArduPilot's yaw is the gyro turned from switch-on), so with a compass the area is placed in
  north/east (`frame` = 'north'); without one it is given relative to the nose (`frame` = 'body': «north» =
  forward, «east» = right) and the video ring, which also looks along the nose, still points the right way.
* Height and vertical speed are taken as in the GPS path (the barometer works without GPS); unknown height or
  missing attitude → unavailable with a clear reason. GPS velocity always wins when it is present and fresh.

All constants below are explicit, documented and covered by tests.
"""

from __future__ import annotations

import math

GRAVITY = 9.81  # m/s^2
POSITION_SIGMA_M = 5.0  # typical GPS position error used for the area
VELOCITY_SIGMA_FRACTION = 0.15  # relative error of the measured ground velocity
VELOCITY_SIGMA_MPS = 0.3  # absolute part of that error
WIND_MODEL_FRACTION = 0.5  # how much of the wind estimate may push an uncontrolled body
UNKNOWN_WIND_MPS = 6.0  # conservative wind speed assumed when no wind source is available
HEIGHT_SIGMA_FRACTION = 0.03  # horizontal effect of an uncertain height (terrain, take-off point)
TIME_SIGMA_FRACTION = 0.08  # timing/model error
MIN_RADIUS_M = 8.0
MAX_RADIUS_M = 5000.0
MAX_HEIGHT_M = 12000.0
MAX_HORIZONTAL_MPS = 120.0
MAX_WIND_MPS = 60.0

# Rough (tilt) model, see the module docstring.
ROUGH_SPEED_K = 25.0  # m/s: v = K·sqrt(tan(tilt)); 10° → ≈ 10,5 m/s, 20° → ≈ 15 m/s, 35° → ≈ 21 m/s
ROUGH_MAX_SPEED_MPS = 40.0  # the model is not trusted beyond this
ROUGH_MAX_TILT_DEG = 60.0  # a steeper tilt is a manoeuvre, not steady flight: counted as this
ROUGH_DEADBAND_DEG = 3.0  # below this the drone is taken as hovering (trim, sensor noise)
ROUGH_VELOCITY_SIGMA_FRACTION = 0.5  # the speed may be half wrong either way
ROUGH_VELOCITY_SIGMA_MPS = 3.0  # absolute part: hovering in unknown wind, unknown trim
TILT_SMOOTH_S = 1.0  # time constant of the tilt low-pass (short corrections do not jump the area)

GOOD = 'good'
DEGRADED = 'degraded'
ROUGH = 'rough'
UNAVAILABLE = 'unavailable'

REASONS = {
    'no-telemetry': 'немає даних польотника',
    'no-attitude': 'немає ні GPS-швидкості, ні нахилу дрона',
    'no-height': 'невідома висота над поверхнею',
    'stale': 'дані польотника застаріли',
    'invalid': 'дані польотника некоректні',
    'on-ground': 'дрон уже на землі',
}


def _finite(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _wind_vector(wind, wind_kind):
    """Wind as a 'toward' vector in m/s: north and east components.

    `wind.fromDeg` is meteorological (the direction the wind blows FROM), so the drift direction is
    the opposite. Explicit here on purpose: mixing "from" and "to" is the classic wind bug.
    """
    if not isinstance(wind, dict):
        return None, None, None
    speed = _finite(wind.get('speedMs'))
    from_deg = _finite(wind.get('fromDeg'))
    if speed is None or from_deg is None:
        return None, None, None
    speed = max(0.0, min(speed, MAX_WIND_MPS))
    toward = math.radians((from_deg + 180.0) % 360.0)
    return speed, speed * math.cos(toward), speed * math.sin(toward)


def smooth(previous, value, dt_s, tau_s=TILT_SMOOTH_S):
    """One step of a first-order low-pass (for roll and pitch): None restarts it at the new value."""
    value = _finite(value)
    previous = _finite(previous)
    dt_s = _finite(dt_s)
    if value is None:
        return None
    if previous is None or dt_s is None or dt_s <= 0 or tau_s <= 0:
        return value
    alpha = 1.0 - math.exp(-dt_s / tau_s)
    return previous + alpha * (value - previous)


def tilt_velocity(roll_deg, pitch_deg):
    """(forward, right, speed) in m/s from the attitude, by the documented steady-flight model."""
    roll, pitch = math.radians(roll_deg), math.radians(pitch_deg)
    forward = -math.cos(roll) * math.sin(pitch)
    right = math.sin(roll)
    horizontal = math.hypot(forward, right)
    vertical = math.cos(roll) * math.cos(pitch)
    tilt = math.degrees(math.atan2(horizontal, vertical))
    if horizontal <= 1e-9 or tilt < ROUGH_DEADBAND_DEG:
        return 0.0, 0.0, 0.0
    tilt = min(tilt, ROUGH_MAX_TILT_DEG)
    speed = min(ROUGH_MAX_SPEED_MPS, ROUGH_SPEED_K * math.sqrt(math.tan(math.radians(tilt))))
    return speed * forward / horizontal, speed * right / horizontal, speed


def _compass_heading(sample, freshness):
    """The nose heading in degrees when a compass makes it real, else None (see the module docstring)."""
    if sample.get('magPresent') is not True:
        return None
    for field in ('yaw', 'heading'):
        if freshness.get(field) is False:
            continue
        value = _finite(sample.get(field))
        if value is not None:
            return value % 360.0
    return None


def estimate(sample, wind=None, wind_kind=None):
    """A landing-area estimate for one telemetry sample.

    `sample` keys: connected, relativeAltitude, altitude, velocityNorth, velocityEast,
    velocityDown, climb, groundSpeed, hdop, satellites, roll, pitch, yaw, heading, magPresent, freshness.
    `wind`: {'speedMs', 'fromDeg'} or None. `wind_kind`: 'measured', 'forecast' or None.
    """
    sample = sample if isinstance(sample, dict) else {}
    freshness = sample.get('freshness') if isinstance(sample.get('freshness'), dict) else {}
    if sample.get('connected') is not True:
        return _unavailable('no-telemetry')

    if freshness.get('relativeAltitude') is False:
        return _unavailable('stale')
    gps_stale = (
        freshness.get('velocityNorth') is False
        or freshness.get('velocityEast') is False
        or freshness.get('position') is False
    )

    for field in ('relativeAltitude', 'altitude', 'velocityDown', 'climb'):
        raw = sample.get(field)
        if raw is not None and _finite(raw) is None:
            return _unavailable('invalid')

    north_raw, east_raw = sample.get('velocityNorth'), sample.get('velocityEast')
    gps_missing = gps_stale or (north_raw is None and east_raw is None)
    frame = 'north'
    heading_ref = None
    if not gps_missing:
        north, east = _finite(north_raw), _finite(east_raw)
        if north is None or east is None:
            return _unavailable('invalid')
        source = 'gps'
    else:
        roll_raw, pitch_raw = sample.get('roll'), sample.get('pitch')
        attitude_stale = freshness.get('roll') is False or freshness.get('pitch') is False
        if attitude_stale or roll_raw is None or pitch_raw is None:
            if gps_stale:
                return _unavailable('stale')
            return _unavailable('no-attitude' if roll_raw is None or pitch_raw is None else 'stale')
        roll, pitch = _finite(roll_raw), _finite(pitch_raw)
        if roll is None or pitch is None or abs(roll) > 180 or abs(pitch) > 90:
            return _unavailable('invalid')
        forward, right, _ = tilt_velocity(roll, pitch)
        heading_ref = _compass_heading(sample, freshness)
        if heading_ref is None:
            frame = 'body'
            north, east = forward, right
        else:
            yaw = math.radians(heading_ref)
            north = forward * math.cos(yaw) - right * math.sin(yaw)
            east = forward * math.sin(yaw) + right * math.cos(yaw)
        source = 'tilt'
    speed = math.hypot(north, east)
    if speed > MAX_HORIZONTAL_MPS:
        return _unavailable('invalid')

    relative = _finite(sample.get('relativeAltitude'))
    approximate_height = False
    # `onGround` (True/False) is the caller's hysteresis verdict; it stops a height that jitters around 0 from
    # flapping the card. Absent (None) = the plain height test below.
    verdict = sample.get('onGround')
    if verdict is True:
        return _unavailable('on-ground')
    if relative is not None:
        if relative <= 0 and verdict is not False:
            return _unavailable('on-ground')
        height = max(relative, 0.0)
    else:
        altitude = _finite(sample.get('altitude'))
        if altitude is None:
            return _unavailable('no-height')
        if altitude <= 0:
            return _unavailable('on-ground')
        height = altitude
        approximate_height = True
    if freshness.get('altitude') is False and approximate_height:
        return _unavailable('stale')
    if height > MAX_HEIGHT_M:
        return _unavailable('invalid')

    down = _finite(sample.get('velocityDown'))
    climb = _finite(sample.get('climb'))
    vertical_known = True
    if down is not None:
        up = -down
    elif climb is not None:
        up = climb
    else:
        up = 0.0
        vertical_known = False
    if up > MAX_HORIZONTAL_MPS:
        return _unavailable('invalid')

    wind_speed, wind_north, wind_east = _wind_vector(wind, wind_kind)
    wind_known = wind_speed is not None
    wind_sigma = (WIND_MODEL_FRACTION * wind_speed) if wind_known else UNKNOWN_WIND_MPS

    disc = up * up + 2.0 * GRAVITY * height
    time_s = (up + math.sqrt(disc)) / GRAVITY
    if not math.isfinite(time_s) or time_s <= 0:
        return _unavailable('invalid')

    drift_north = north * time_s
    drift_east = east * time_s
    distance = math.hypot(drift_north, drift_east)
    bearing = (math.degrees(math.atan2(drift_east, drift_north)) + 360.0) % 360.0 if distance > 0.5 else 0.0

    if source == 'gps':
        velocity_sigma = VELOCITY_SIGMA_FRACTION * speed + VELOCITY_SIGMA_MPS
    else:
        velocity_sigma = ROUGH_VELOCITY_SIGMA_FRACTION * speed + ROUGH_VELOCITY_SIGMA_MPS
    base = POSITION_SIGMA_M + velocity_sigma * time_s
    wind_push = wind_sigma * time_s
    height_term = HEIGHT_SIGMA_FRACTION * height
    time_term = TIME_SIGMA_FRACTION * time_s * max(speed, 1.0)
    along = base + wind_push + height_term + time_term
    cross = base * 0.8 + wind_push * 0.6 + height_term + time_term * 0.4
    semi_major = min(MAX_RADIUS_M, max(MIN_RADIUS_M, along))
    semi_minor = min(MAX_RADIUS_M, max(MIN_RADIUS_M, cross))

    degraded = (
        not wind_known or approximate_height or not vertical_known or wind_kind == 'forecast' or _quality_low(sample)
    )
    confidence = ROUGH if source == 'tilt' else (DEGRADED if degraded else GOOD)
    notes = _assumptions(wind_known, wind_kind, approximate_height, vertical_known)
    if source == 'tilt':
        notes[0] = 'без GPS: швидкість оцінено з нахилу дрона (крен і тангаж), похибка велика'
        if frame == 'body':
            notes.append('немає компаса: напрям — відносно носа дрона, не відносно півночі')
    return {
        'available': True,
        'confidence': confidence,
        'reason': '',
        'source': source,
        'frame': frame,
        'heading_ref': round(heading_ref, 1) if heading_ref is not None else None,
        'north': round(drift_north, 1),
        'east': round(drift_east, 1),
        'distance': round(distance, 1),
        'bearing': round(bearing, 1),
        'time_s': round(time_s, 2),
        'height_m': round(height, 1),
        'horizontal_speed': round(speed, 2),
        'vertical_speed': round(up, 2),
        'semi_major': round(semi_major, 1),
        'semi_minor': round(semi_minor, 1),
        'uncertainty': round(max(semi_major, semi_minor), 1),
        'wind_used': wind_known,
        'wind_kind': wind_kind if wind_known else '',
        'wind_speed': round(wind_speed, 1) if wind_known else None,
        'approximate_height': approximate_height,
        'vertical_known': vertical_known,
        'assumptions': notes,
    }


def _quality_low(sample):
    hdop = _finite(sample.get('hdop'))
    satellites = _finite(sample.get('satellites'))
    if hdop is not None and hdop > 2.5:
        return True
    return satellites is not None and satellites < 8


def _assumptions(wind_known, wind_kind, approximate_height, vertical_known):
    notes = ['центр — інерційне продовження виміряної швидкості, без вигаданої моделі опору']
    notes.append('вітер не зсуває центр, а лише розширює область')
    if not wind_known:
        notes.append('немає джерела вітру: область розширена консервативно')
    elif wind_kind == 'forecast':
        notes.append('вітер узято з прогнозу, а не виміряно на дроні')
    if approximate_height:
        notes.append('висота приблизна: висота над поверхнею невідома')
    if not vertical_known:
        notes.append('вертикальна швидкість невідома: прийнято нуль, область розширена')
    return notes


def _unavailable(reason):
    return {
        'available': False,
        'confidence': UNAVAILABLE,
        'reason': reason,
        'reason_text': REASONS.get(reason, 'прогноз недоступний'),
        'source': '',
        'frame': 'north',
        'heading_ref': None,
        'north': 0.0,
        'east': 0.0,
        'distance': 0.0,
        'bearing': 0.0,
        'time_s': 0.0,
        'height_m': 0.0,
        'horizontal_speed': 0.0,
        'vertical_speed': 0.0,
        'semi_major': 0.0,
        'semi_minor': 0.0,
        'uncertainty': 0.0,
        'wind_used': False,
        'wind_kind': '',
        'wind_speed': None,
        'approximate_height': False,
        'vertical_known': False,
        'assumptions': [],
    }
