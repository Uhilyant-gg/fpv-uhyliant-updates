"""The «Позиція» and «Положення антени» cards of the Starlink window tell one story (owner, 2.1.31: «позиції немає,
хоча координати є»). Answers shaped as the owner's dish sends them (firmware 2026.11, read 2026-12-16, position
replaced): GPS switched off, the position from the Starlink satellites, the azimuth below zero, roll near ±180°."""

import math
import struct

import pytest

import starlink_dish as sd
import test_starlink_recorded as recorded
from test_starlink_dish import f32, field, msg, vint


def answer(source=None, sigma=None, lat=48.5, lon=35.0):
    lla = b"".join(field(n, 1, struct.pack("<d", v)) for n, v in ((1, lat), (2, lon), (3, 120.0)))
    body = msg(1, lla)
    if source is not None:
        body += vint(3, source)
    if sigma is not None:
        body += field(4, 1, struct.pack("<d", sigma))
    return sd.location(sd.decode(msg(1017, body)))


@pytest.mark.parametrize(
    "position, gps_valid, word, level, source",
    [
        (answer(4, 4.0), True, "є", "ok", "GPS антени"),
        (answer(5, 0.33), False, "є · від Starlink", "ok", "супутники Starlink"),
        (answer(5, 120.0), False, "приблизна", "warn", "супутники Starlink"),
        (answer(4, 45.0), True, "приблизна", "warn", "GPS антени"),
        (answer(), True, "є", "ok", "GPS антени"),
        (answer(2, 8.0), False, "є · без GPS", "ok", "антена, без GPS"),
        (answer(), False, "приблизна", "warn", "антена, без GPS"),
        (None, True, "немає", "warn", ""),
        ({}, False, "немає", "warn", ""),
    ],
)
def test_position_state(position, gps_valid, word, level, source):
    assert sd.position_state(position, {"gpsValid": gps_valid}) == {"word": word, "level": level, "source": source}


def test_the_azimuth_is_a_compass_bearing():
    """The dish says −62°: shown (and used) as 298°, not thrown away as «not known»."""
    status = sd.status(sd._message(sd.decode(recorded.STATUS_2026_11), 2004))
    assert status["azimuthDeg"] == 298.0
    assert sd.status(sd.decode(f32(1011, -30.0)))["azimuthDeg"] == 330.0


def test_roll_of_a_dish_facing_up_is_its_lean_not_180():
    status = sd.status(sd._message(sd.decode(recorded.STATUS_2026_11), 2004))
    assert status["dishRollDeg"] == 19.8 and status["dishPitchDeg"] == 0.6
    for lean, shown in ((-160.0, 20.0), (160.0, -20.0), (180.0, 0.0), (10.0, 10.0)):
        half = math.radians(lean) / 2
        assert sd.dish_attitude(math.cos(half), math.sin(half), 0.0, 0.0)["rollDeg"] == shown
