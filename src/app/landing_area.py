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

GOOD = 'good'
DEGRADED = 'degraded'
UNAVAILABLE = 'unavailable'

REASONS = {
    'no-telemetry': 'немає телеметрії',
    'no-motion': 'немає даних про рух',
    'no-height': 'невідома висота над поверхнею',
    'stale': 'дані телеметрії застаріли',
    'invalid': 'дані телеметрії некоректні',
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


def estimate(sample, wind=None, wind_kind=None):
    """A landing-area estimate for one telemetry sample.

    `sample` keys: connected, relativeAltitude, altitude, velocityNorth, velocityEast,
    velocityDown, climb, groundSpeed, hdop, satellites, freshness.
    `wind`: {'speedMs', 'fromDeg'} or None. `wind_kind`: 'measured', 'forecast' or None.
    """
    sample = sample if isinstance(sample, dict) else {}
    freshness = sample.get('freshness') if isinstance(sample.get('freshness'), dict) else {}
    if sample.get('connected') is not True:
        return _unavailable('no-telemetry')

    for field in ('velocityNorth', 'velocityEast', 'relativeAltitude'):
        if freshness.get(field) is False:
            return _unavailable('stale')
    if freshness.get('position') is False:
        return _unavailable('stale')

    for field in ('velocityNorth', 'velocityEast', 'relativeAltitude', 'altitude', 'velocityDown', 'climb'):
        raw = sample.get(field)
        if raw is not None and _finite(raw) is None:
            return _unavailable('invalid')

    north_raw, east_raw = sample.get('velocityNorth'), sample.get('velocityEast')
    north, east = _finite(north_raw), _finite(east_raw)
    if north is None or east is None:
        return _unavailable('no-motion' if north_raw is None and east_raw is None else 'invalid')
    speed = math.hypot(north, east)
    if speed > MAX_HORIZONTAL_MPS:
        return _unavailable('invalid')

    relative = _finite(sample.get('relativeAltitude'))
    approximate_height = False
    if relative is not None:
        if relative <= 0:
            return _unavailable('on-ground')
        height = relative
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

    velocity_sigma = VELOCITY_SIGMA_FRACTION * speed + VELOCITY_SIGMA_MPS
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
    return {
        'available': True,
        'confidence': DEGRADED if degraded else GOOD,
        'reason': '',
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
        'assumptions': _assumptions(wind_known, wind_kind, approximate_height, vertical_known),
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
