"""The simulation's drone scenarios: every place that shows the drone tells the same story.

Owner (2026-12-05): in «Польотний екран з симуляцією» every indicator follows the scenario(s) switched on. The
OSD, «Обладнання», the preflight check, the warnings, the map (flightTrack) and the landing area all read the
same simulated telemetry; these tests check that what they compute from it agrees.
"""

import math

import landing_area
from flight_alerts import DEFAULT_THRESHOLDS, evaluate_alerts
from flight_track import STALE_S, FlightTrackRuntime
from setup_sim import RTL_SPEED, SetupSimRuntime


class Router:
    """What the map's trail reads: the router's telemetry, here the simulation's."""

    def __init__(self, sim):
        self.sim = sim

    @property
    def telemetry(self):
        return self.sim.telemetry


class Flight:
    """A simulation on a fake clock, the map's trail fed from it as the station does (twice a second)."""

    def __init__(self):
        self.now = [0.0]
        self.sim = SetupSimRuntime(clock=lambda: self.now[0])
        self.track = FlightTrackRuntime(Router(self.sim), interval_ms=10**6, clock=lambda: self.now[0])
        self.sim.start()
        self.track.sample()

    def fly(self, seconds, step=0.5):
        for _ in range(int(round(seconds / step))):
            self.now[0] += step
            self.sim._tick()
            self.track.sample()
        return self.sim.telemetry

    @property
    def tel(self):
        return self.sim.telemetry


def _metres(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _codes(tel, gps_seen=True):
    return [a['code'] for a in evaluate_alerts(tel, DEFAULT_THRESHOLDS, {'gpsSeen': gps_seen})]


def _bearing(lat1, lon1, lat2, lon2):
    y = math.sin(math.radians(lon2 - lon1)) * math.cos(math.radians(lat2))
    x = math.cos(math.radians(lat1)) * math.sin(math.radians(lat2)) - math.sin(math.radians(lat1)) * math.cos(
        math.radians(lat2)
    ) * math.cos(math.radians(lon2 - lon1))
    return math.degrees(math.atan2(y, x)) % 360


def _angle(a, b):
    return abs((a - b + 180) % 360 - 180)


def _trail_reaches_the_arrow(flight, blind=False):
    """The map: the trail's last point is where the arrow is, and the trail never jumps (after flying blind
    the trail goes on in a straight line from the last known point: still one line)."""
    points = flight.track.pointsFrom(0)
    last = points[-1]
    assert _metres(last['lat'], last['lon'], flight.track.latitude, flight.track.longitude) < 3
    steps = [_metres(a['lat'], a['lon'], b['lat'], b['lon']) for a, b in zip(points, points[1:])]
    assert blind or max(steps) < 0.5 * 30 + 3, 'one sample apart: never a jump'


def _battery_agrees(tel):
    # OSD «АКБ», «Обладнання» → «Живлення» and the warning read the same numbers.
    assert tel['cellVoltage'] == round(tel['batteryVoltage'] / tel['cellCount'], 2)
    assert tel['consumedMah'] == round(1800 * (100 - tel['batteryRemaining']) / 100)


def test_plain_simulation_every_place_agrees():
    flight = Flight()
    tel = flight.fly(20)
    assert tel['armed'] is True and tel['flightMode'] == 'ACRO' and tel['gpsFix'] == 3
    _battery_agrees(tel)
    # The map's distance and the OSD's «До точки повернення» are one number.
    on_map = _metres(tel['homeLatitude'], tel['homeLongitude'], tel['latitude'], tel['longitude'])
    assert abs(on_map - tel['homeDistance']) <= max(3, 0.01 * on_map)
    back = _bearing(tel['latitude'], tel['longitude'], tel['homeLatitude'], tel['homeLongitude'])
    assert _angle(back, tel['homeBearing']) < 2
    # The preflight check's GPS line needs the age of the GPS data, as a real flight controller gives it.
    assert tel['ages']['gps'] <= 3
    assert _codes(tel) == [], 'a good flight shows no warning'
    _trail_reaches_the_arrow(flight)
    assert flight.track.live
    # The Starlink dish flies on the drone: its own GPS is where the drone is.
    dish = flight.sim.values('starlinkDish')['position']
    assert _metres(dish['lat'], dish['lon'], tel['latitude'], tel['longitude']) < 1
    prediction = landing_area.estimate(dict(tel))
    assert prediction['available'], 'the landing area has the drone’s motion'


def test_low_and_critical_battery():
    flight = Flight()
    flight.fly(5)
    flight.sim.toggleScenario('battery')
    tel = flight.fly(1)
    _battery_agrees(tel)
    alerts = evaluate_alerts(tel, DEFAULT_THRESHOLDS, {'gpsSeen': True})
    assert [a['code'] for a in alerts] == ['battery-remaining-low'] and alerts[0]['text'] == 'Низький заряд: 18%'
    assert tel['cellVoltage'] >= DEFAULT_THRESHOLDS['cellVoltageMin'], 'low, not yet critical'
    flight.sim.toggleScenario('batteryCritical')  # both on: the critical one wins
    tel = flight.fly(1)
    _battery_agrees(tel)
    assert tel['batteryRemaining'] == 8
    alerts = evaluate_alerts(tel, DEFAULT_THRESHOLDS, {'gpsSeen': True})
    assert [a['code'] for a in alerts] == ['cell-voltage-low', 'battery-remaining-low']
    assert f'{tel["batteryVoltage"] / 4:.2f}' in alerts[0]['text']
    assert alerts[0]['level'] == 'critical'


def test_gps_lost_leaves_the_grey_arrow_where_the_trail_ends():
    flight = Flight()
    flight.fly(10)
    flight.sim.toggleScenario('gpsLost')
    tel = flight.fly(STALE_S + 3)
    assert tel['latitude'] is None and tel['homeDistance'] is None and tel['homeBearing'] is None
    assert tel['gpsFix'] == 1 and tel['satellites'] == 4
    # Speed over the ground comes from the GPS: without it neither the OSD nor the landing area has it.
    assert tel['groundSpeed'] is None and tel['velocityNorth'] is None
    assert landing_area.estimate(dict(tel))['reason'] == 'no-motion'
    assert _codes(tel) == ['gps-lost']
    assert flight.track.hasPosition and not flight.track.live and flight.track.lostSeconds >= STALE_S
    _trail_reaches_the_arrow(flight)
    flight.sim.toggleScenario('gpsLost')
    tel = flight.fly(2)
    assert flight.track.live and tel['latitude'] is not None
    _trail_reaches_the_arrow(flight, blind=True)


def test_far_from_home_moves_the_pilot_not_the_drone():
    flight = Flight()
    flight.fly(10)
    near = Flight()
    near.fly(10)
    flight.sim.toggleScenario('far')
    tel, plain = flight.fly(1), near.fly(1)
    assert (tel['latitude'], tel['longitude']) == (plain['latitude'], plain['longitude']), 'the same flight'
    assert tel['homeDistance'] > DEFAULT_THRESHOLDS['homeDistanceMax']
    on_map = _metres(tel['homeLatitude'], tel['homeLongitude'], tel['latitude'], tel['longitude'])
    assert abs(on_map - tel['homeDistance']) <= 0.01 * on_map
    assert _codes(tel) == ['far-from-home']
    assert flight.track.homeLatitude == tel['homeLatitude'], 'the map’s home point is the far one'
    _trail_reaches_the_arrow(flight)


def test_failsafe_flies_home_and_lands():
    flight = Flight()
    start = flight.fly(10)['homeDistance']
    flight.sim.toggleScenario('failsafe')
    tel = flight.fly(10)
    assert tel['flightMode'] == 'RTL' and 'failsafe' in _codes(tel)
    assert abs(tel['homeDistance'] - (start - 10 * RTL_SPEED)) < 2 * RTL_SPEED, 'straight home'
    assert _angle(tel['heading'], tel['homeBearing']) <= 1, 'nose home: the OSD home arrow points ahead'
    assert tel['groundSpeed'] == RTL_SPEED and tel['altitude'] >= 30
    assert landing_area.estimate(dict(tel))['available']
    _trail_reaches_the_arrow(flight)
    tel = flight.fly(start / RTL_SPEED + 30)
    assert tel['homeDistance'] <= 1 and tel['altitude'] == 0 and tel['groundSpeed'] == 0, 'home and down'
    _trail_reaches_the_arrow(flight)


def test_failsafe_far_from_home_heads_for_the_far_home():
    flight = Flight()
    flight.fly(5)
    flight.sim.toggleScenario('far')
    flight.sim.toggleScenario('failsafe')
    before = flight.fly(1)['homeDistance']
    tel = flight.fly(10)
    assert before - tel['homeDistance'] > 8 * RTL_SPEED
    assert set(_codes(tel)) == {'failsafe', 'far-from-home'}
    _trail_reaches_the_arrow(flight)


def test_disarmed_in_the_air_falls_and_the_warning_shows():
    from PySide6.QtCore import QObject, Signal

    from flight_alerts_runtime import FlightAlertsRuntime

    class Telemetry(QObject):
        changed = Signal()

        def __init__(self, sim):
            super().__init__()
            self.sim = sim

        @property
        def telemetry(self):
            return self.sim.telemetry

    class Station(QObject):
        changed = Signal()
        alertThresholds = dict(DEFAULT_THRESHOLDS)

    flight = Flight()
    source = Telemetry(flight.sim)
    alerts = FlightAlertsRuntime(source, Station(), clock=lambda: flight.now[0])
    flight.sim.changed.connect(source.changed)
    flight.fly(10)
    assert alerts.alerts == []
    flight.sim.toggleScenario('disarmed')
    tel = flight.fly(0.5)
    assert tel['armed'] is False and tel['current'] == 0.0
    assert [a['code'] for a in alerts.alerts] == ['disarmed'], 'motors off in the air: the warning'
    tel = flight.fly(6)
    assert tel['altitude'] == 0 and tel['groundSpeed'] == 0, 'nothing holds it up: it is on the ground'
    lat = tel['latitude']
    tel = flight.fly(3)
    assert tel['latitude'] == lat, 'and lies still'
    assert landing_area.estimate(dict(tel))['reason'] == 'on-ground'
    _trail_reaches_the_arrow(flight)
    flight.fly(10)
    assert alerts.alerts == [], 'the warning goes after 15 s, the drone on the ground'


def test_lost_telemetry_ages_grow():
    flight = Flight()
    flight.fly(3)
    flight.sim.toggleScenario('telemetry')
    tel = flight.fly(4)
    assert tel['ages']['gps'] > 3, 'the preflight check sees old GPS data'


PANELS = r"""
from setup_sim import SetupSimRuntime
now = [0.0]
sim = SetupSimRuntime(clock=lambda: now[0])
sim.start()
def fly(seconds):
    for _ in range(int(seconds / 0.5)):
        now[0] += 0.5
        sim._tick()
    return dict(sim.telemetry)
hw = load('HardwarePanel.qml', video={'streamId': 's1', 'state': 'playing', 'width': 1280, 'height': 720}, telemetry=fly(5))
pre = load('PreflightPanel.qml', cameraName='Симуляція', video={'state': 'playing', 'streamId': 'setup'}, telemetry=fly(1))
def show(tel):
    hw.setProperty('telemetry', tel)
    pre.setProperty('telemetry', tel)
    app.processEvents()
    checks = pre.property('checks')
    checks = checks.toVariant() if hasattr(checks, 'toVariant') else checks
    gps = [c for c in checks if c['label'] == 'GPS'][0]
    power, gline = child(hw, 'hardwarePower'), child(hw, 'hardwareGps')
    return power.property('value'), power.property('dot').name(), gline.property('value'), gline.property('dot').name(), gps
green, amber, red = (hw.property(n).name() for n in ('green', 'amber', 'red'))
value, dot, gps_value, gps_dot, gps = show(fly(1))
tel = sim.telemetry
assert dot == green and gps_dot == green and gps['state'] == 'ready', (dot, gps)
assert ('залишок %d%%' % tel['batteryRemaining']) in value and ('спожито %d' % tel['consumedMah']) in value, value
sim.toggleScenario('battery')
value, dot, *_ = show(fly(1))
assert dot == amber and 'залишок 18%' in value and '3,65 В/банку (4S)' in value, (value, dot)
sim.toggleScenario('batteryCritical')
value, dot, *_ = show(fly(1))
assert dot == red and 'залишок 8%' in value, (value, dot)
sim.clearScenarios()
sim.toggleScenario('gpsLost')
value, dot, gps_value, gps_dot, gps = show(fly(1))
assert gps_dot == amber and gps_value.startswith('немає фіксу · супутників 4'), gps_value
assert gps['state'] == 'degraded' and gps['detail'] == 'GPS-фікс відсутній', gps
sim.clearScenarios()
sim.toggleScenario('disarmed')
value, *_ = show(fly(1))
assert '0,0 А' in value, value
print('ok')
"""


def test_hardware_and_preflight_panels_follow_the_drone_scenarios():
    import os
    import subprocess
    import sys
    from pathlib import Path

    from test_flight_bar_panels_qml import SCRIPT

    script = SCRIPT[: SCRIPT.index("bar = load('FlightBar.qml'")] + PANELS
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
    result = subprocess.run(
        [sys.executable, '-c', script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'ok' in result.stdout
