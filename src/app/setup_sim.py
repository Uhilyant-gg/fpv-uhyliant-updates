"""«Польотний екран з симуляцією»: the flight screen without a camera, every value simulated.

Owner decisions (2026-12-01/02): the flight screen with the teaching video (a real FPV flight, a seamless
loop) and data read from that very video (demo_track), marked «СИМУЛЯЦІЯ — дані не справжні», so the OSD,
windows, sound, map, recording and broadcast buttons can be arranged and every warning seen. Scenarios
(link, Starlink, drone, station) are switched on one by one and can be combined; ⏸ stops the flight;
«Показати все по черзі» goes through them by itself.

Every data source of the flight screen takes its values from values(name) while the simulation is on
(see simulation.py), so all of it agrees. Nothing here reaches a camera, a server or the flight log.
"""

from __future__ import annotations

import link_advice
import math
import starlink_dish
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_features
import camera_guard
import dvr
from broadcast_runtime import TEXT as BROADCAST_TEXT
from connection_profiles import status_entry
from demo_track import DemoTrack
from dvr_runtime import LOW_SPACE_BYTES
from link_doctor import SIDE_BY_STARLINK, diagnose, outage_side
from starlink_safety import StarlinkUpdateGate
from video_presets import SIM_USB_MODES, USB_CHANNEL, mbps

# (group, key, label, what the banner says)
SCENARIO_LIST = (
    ('link', 'dropout', 'Обрив відео', 'Відео втрачено — так виглядає обрив зв’язку'),
    ('link', 'loss', 'Втрати пакетів', 'Втрати пакетів 6 % — відео сиплеться й посмикується'),
    ('link', 'latency', 'Висока затримка', 'Затримка 190 мс — картинка запізнюється'),
    ('link', 'weak', 'Слабкий сигнал', 'Слабкий сигнал — шум і смуги на відео'),
    ('link', 'telemetry', 'Обрив телеметрії', 'Дані польотника не надходять — OSD застаріло'),
    ('starlink', 'obstruction', 'Перешкода в небі', 'Перешкода в небі для Starlink'),
    ('starlink', 'dishUpdate', 'Оновлення антени', 'Антена Starlink оновлюється — ЗЛІТ ЗАБОРОНЕНО'),
    ('drone', 'battery', 'Низький заряд', 'Низький заряд батареї'),
    ('drone', 'batteryCritical', 'Критичний заряд', 'Критичний заряд — саджайте дрон'),
    ('drone', 'gpsLost', 'Втрата GPS', 'GPS втрачено — немає позиції на карті'),
    ('drone', 'far', 'Далеко від дому', 'Дрон далеко від дому'),
    ('drone', 'failsafe', 'Повернення додому', 'Failsafe: дрон повертається додому'),
    ('drone', 'disarmed', 'Дрон вимкнено', 'Мотори вимкнено (disarm)'),
    ('station', 'disk', 'Мало місця', 'Мало місця на диску для запису'),
    ('station', 'hot', 'Камера перегріта', 'Камера перегріта'),
)
SCENARIOS = {key: label for _, key, label, _ in SCENARIO_LIST}
GROUPS = (('link', 'Зв’язок'), ('starlink', 'Starlink'), ('drone', 'Дрон'), ('station', 'Станція'))
ALERTS = {key: alert for _, key, _, alert in SCENARIO_LIST}
TOUR_S = 15  # «Показати все по черзі»: each scenario this long
LATENCY_AHEAD_S = 0.8  # «Висока затримка»: the data run ahead of the picture by this much
FAR_OFFSET_M = 1700.0  # «Далеко від дому»: the pilot this far south and west (≈ 2,4 km from the flight)
RTL_SPEED = 15.0  # «Повернення додому»: m/s straight home, then down
RTL_MIN_ALT = 30.0  # it climbs to at least this first
RTL_DESCENT = 2.5  # m/s down over home
FALL_DRAG_S = 1.5  # «Дрон вимкнено»: the forward speed fades with this time constant while it falls
FALL_MAX = 25.0  # m/s, the fastest fall
STEP_MAX_S = 2.0  # one data step moves the drone at most this long (a jumped clock never teleports it)
# How old each group of flight-controller data is (s), as a real flight controller gives it: the preflight
# check's GPS line reads it.
AGES = {'heartbeat': 0.2, 'battery': 0.5, 'gps': 0.2, 'position': 0.1, 'attitude': 0.05, 'radio': 0.2, 'home': 1.0}

# The teaching Starlink dish sits on the drone turned this far from its nose (the angle «learned» in flight):
# its heading, pitch and roll follow the drone's, so the Starlink panel, the sky map and the map agree.
DISH_MOUNT_DEG = 35
DISH_UPDATE_S = 60  # «Оновлення антени»: the dish writes its new software in this long (0…100 %)
OBSTRUCTED_CAUSE = 'перешкода в небі (дерева, будівлі, корпус дрона)'  # as starlink_dish.outage_cause names it
# The link scenarios, one set of numbers for every place that shows them (the flight bar, the OSD, «Зв’язок»,
# the advice, the banners): the simulated camera is reached «Через Starlink», like the real one.
LINK_KIND = 'starlink'
LOSS_PCT = 6.0  # «Втрати пакетів»
WEAK_LOSS_PCT = 2.0  # «Слабкий сигнал»: noise and stripes on the video are packets lost on the way
LATENCY_MS = 190  # «Висока затримка»: the ping to the drone
GOOD_MS = 48
RESTORED_SHOWN_S = 3.0  # «Зв’язок відновлено» after «Обрив відео», as link_monitor.RESTORED_SHOWN_S

AUDIO_DEFAULT = {'muted': False, 'volume': 70, 'mic': True, 'micVolume': 60, 'rate': 8000}

# Group «Станція»: the station's recording disk and the camera's own health. Each value is made once and
# every place shows it through the station's own code (dvr, camera_features, camera_guard), so the REC
# hint, «Обладнання», the warning and the camera check always say the same.
SIM_FREE_BYTES = int(48.2 * 1024**3)
SIM_FREE_LOW_BYTES = int(1.2 * 1024**3)  # «Мало місця»: under LOW_SPACE_BYTES, recording still starts
SIM_CAMERA = {'tempC': 58, 'load': 0.4}
SIM_CAMERA_HOT = {'tempC': 92, 'load': 1.3}  # «Камера перегріта»: over 90 °C
SIM_FIRMWARE = {'firmware': 'OpenIPC', 'variant': 'fpv', 'version': '2.6.03.01'}
TRACK = Path(__file__).resolve().parent / 'demo' / 'demo-track.json'


def _sim_sky_map(obstructed, size=61):
    """A teaching sky map: clear sky round the zenith, a few tracks not seen yet, and with «Перешкода в
    небі» a blocked sector in the south-west (like a tree line or the drone's own body)."""
    cells = []
    c = (size - 1) / 2
    for row in range(size):
        for col in range(size):
            dx, dy = col - c, row - c
            r = math.hypot(dx, dy) / c
            if r > 1:
                cells.append(-1.0)
                continue
            angle = math.degrees(math.atan2(dx, -dy)) % 360  # 0 = north (up), clockwise
            seen = r < 0.85 or int(angle / 25) % 3 != 0  # near the horizon the dish has not looked everywhere yet
            if not seen:
                cells.append(-1.0)
            elif obstructed and 200 <= angle <= 250 and r > 0.45:
                cells.append(0.05)
            else:
                cells.append(round(0.85 + 0.15 * math.cos(angle / 17), 2))
    return {'rows': size, 'cols': size, 'snr': cells, 'frame': 2}


class SetupSimRuntime(QObject):
    changed = Signal()
    resumed = Signal(float)  # ms the flight stood still: the teaching videos move on by as much

    def __init__(self, interval_ms=200, clock=time.monotonic, wall=time.time, track=None, parent=None):
        super().__init__(parent)
        self._clock = clock
        self._wall = wall
        self._track = track or DemoTrack(TRACK)
        self._active = False
        self._on = []  # scenario keys, in the order switched on
        self._since = {}  # key -> when it was switched on (clock)
        self._t0 = 0.0
        self._history = []
        self._flight_start = None  # when the teaching video started (ms since 1970), see set_flight_clock
        self._presets = None  # channel -> the simulated preset of that stream, see set_presets
        self._paused_at = None  # wall time of the pause
        self._paused_clock = None
        self._paused_total = 0.0  # seconds stood still (when no video clock is given)
        self._tour = False
        self._tour_at = 0.0
        self._rec_at = None
        self._live_at = None
        self._audio = dict(AUDIO_DEFAULT)
        self._snap = {}
        self._pose = None  # where the drone is (see _move): the teaching flight, or flying home / falling
        self._outages = []  # «Обрив відео» switched off: recorded like link_doctor records a real outage
        self._outage_from = None  # (clock, wall-clock text) while «Обрив відео» is on
        self._outage_code, self._outage_text = '', ''
        self._restored_at = None
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)
        self._last_second = -1

    # --- control ---------------------------------------------------------------
    @Slot()
    def start(self):
        self._active = True
        self._on, self._since = [], {}
        self._t0 = self._clock()
        self._history = [30] * 60
        self._paused_at = self._paused_clock = None
        self._paused_total = 0.0
        self._tour = False
        self._rec_at = self._live_at = None
        self._data_t = None
        self._last_fresh = None
        self._pose = None
        self._outages, self._outage_from, self._restored_at = [], None, None
        self._timer.start()
        self._refresh()

    @Slot()
    def stop(self):
        self._active = False
        self._timer.stop()
        self._snap = {}
        self._paused_at = self._paused_clock = None
        self._tour = False
        self._rec_at = self._live_at = None
        self.changed.emit()

    @Slot(str)
    def setScenario(self, name):
        """Exactly this one scenario ('good': none)."""
        if name == 'good':
            self.clearScenarios()
        elif name in SCENARIOS:
            self._on = [name]
            self._since = {name: self._clock()}
            self._refresh()

    @Slot(str)
    def toggleScenario(self, name):
        if name not in SCENARIOS:
            return
        if name in self._on:
            self._on.remove(name)
            self._since.pop(name, None)
        else:
            self._on.append(name)
            self._since[name] = self._clock()
        self._tour = False
        self._refresh()

    @Slot()
    def clearScenarios(self):
        self._on, self._since = [], {}
        self._tour = False
        self._refresh()

    @Slot()
    def togglePause(self):
        if self._paused_at is None:
            self._paused_at, self._paused_clock = self._wall(), self._clock()
        else:
            stood = (self._wall() - self._paused_at) * 1000
            self._paused_total += self._clock() - self._paused_clock
            self._paused_at = self._paused_clock = None
            self.resumed.emit(stood)
        self._refresh()

    @Slot()
    def toggleTour(self):
        self._tour = not self._tour
        self._tour_at = self._clock()
        if self._tour:
            self._on, self._since = [SCENARIO_LIST[0][1]], {SCENARIO_LIST[0][1]: self._clock()}
        else:
            self._on, self._since = [], {}
        self._refresh()

    @Slot()
    def toggleRecording(self):
        """REC while simulating: the button and its time only; nothing is written."""
        self._rec_at = None if self._rec_at is not None else self._clock()
        self._refresh()

    @Slot()
    def toggleBroadcast(self):
        """LIVE while simulating: the button and its time only; nothing is sent."""
        self._live_at = None if self._live_at is not None else self._clock()
        self._refresh()

    def set_flight_clock(self, started_ms):
        """The teaching video's start (a function giving ms since 1970): the data follow the very
        moment of the lap the video shows."""
        self._flight_start = started_ms

    def set_presets(self, choice):
        """The simulated presets (video_presets.VideoPresetsRuntime.sim_choice): bitrate, frames and
        sharpness of each stream follow the preset the pilot (or «Авто») picked."""
        self._presets = choice

    def _preset(self, channel):
        try:
            return self._presets(channel) if self._presets else None
        except (AttributeError, KeyError, TypeError):
            return None

    def _tick(self):
        if self._tour and self._clock() - self._tour_at >= TOUR_S:
            keys = [k for _, k, _, _ in SCENARIO_LIST]
            now = self._on[0] if self._on else keys[-1]
            nxt = keys[(keys.index(now) + 1) % len(keys)]
            self._on, self._since = [nxt], {nxt: self._clock()}
            self._tour_at = self._clock()
        second = int(self._clock() - self._t0)
        if second != self._last_second:
            self._last_second = second
            self._history = (self._history + [self._fps()])[-60:]
        self._refresh()

    def _refresh(self):
        self._snap = self._compute() if self._active else {}
        self.changed.emit()

    # --- time -------------------------------------------------------------------
    def _elapsed(self):
        return max(0.0, self._clock() - self._t0)

    def _since_on(self, key):
        return max(0.0, self._clock() - self._since.get(key, self._clock()))

    def _flight_time(self):
        now = self._paused_at if self._paused_at is not None else self._wall()
        started = self._flight_start() if self._flight_start else 0
        if started and started > 0:
            return max(0.0, now - started / 1000.0)
        clock = self._paused_clock if self._paused_clock is not None else self._clock()
        return max(0.0, clock - self._t0 - self._paused_total)

    def _has(self, key):
        return key in self._on

    def _fps(self):
        preset = self._preset(0)
        full = int(preset['fps']) if preset else 30
        if self._has('dropout'):
            return 0
        if self._has('loss'):
            return int(full * 0.6) + int(6 * math.sin(self._elapsed() * 1.7))
        if self._has('weak'):
            return full - 4 + int(3 * math.sin(self._elapsed()))
        return full

    # --- what the screen shows ----------------------------------------------------
    def _telemetry(self):
        t = self._flight_time() + (LATENCY_AHEAD_S if self._has('latency') else 0.0)
        # The drone never flies backwards: when «Висока затримка» ends, the data wait for the picture to
        # catch up instead of jumping 0.8 s back (the trail ran past the arrow on the map, owner 2026-12-02).
        last = getattr(self, '_data_t', None)
        if last is not None and last - LATENCY_AHEAD_S - 0.5 <= t < last:
            t = last
        self._data_t = t
        f = self._track.state(t)
        s = self._elapsed()
        if self._has('batteryCritical'):
            battery, voltage = 8, 13.9
        elif self._has('battery'):
            battery, voltage = 18, 14.6  # under the default 20 % warning
        else:
            battery = max(35, 95 - int(s / 10))
            voltage = round(14.0 + 2.8 * battery / 100, 2)
        # Home in the teaching track's metres: the pilot, or with «Далеко від дому» 2.4 km away (the same flight).
        home_e, home_n = (-FAR_OFFSET_M, -FAR_OFFSET_M) if self._has('far') else (0.0, 0.0)
        home_lat, home_lon = self._track.latlon(home_e, home_n)
        p = self._move(t, f, home_e, home_n)
        lat, lon = self._track.latlon(p['east'], p['north'])
        east, north = p['east'] - home_e, p['north'] - home_n  # from home
        distance = math.hypot(east, north)
        bearing = math.degrees(math.atan2(-east, -north)) % 360
        gps = not self._has('gpsLost')
        lost = self._has('dropout')
        # The flight controller's data come through the camera: «Обрив відео» (the camera does not answer) stops them too.
        stale = self._has('telemetry') or lost
        mode = 'RTL' if self._has('failsafe') else 'ACRO'
        current = (
            0.0 if self._has('disarmed') else round(16 + 0.7 * (p['groundSpeed'] - 15) + 3 * max(0.0, p['climb']), 1)
        )
        fields = (
            'batteryVoltage',
            'batteryRemaining',
            'altitude',
            'groundSpeed',
            'heading',
            'roll',
            'pitch',
            'gpsFix',
            'satellites',
            'homeDistance',
            'latitude',
            'longitude',
            'linkQuality',
            'rssi',
        )
        if stale and getattr(self, '_last_fresh', None):
            # Telemetry lost: the old values stay where they were, marked stale (owner, 2.0.43 tests:
            # the map's arrow went on flying while the trail stopped).
            return dict(self._last_fresh, freshness={k: False for k in fields}, health='stale')
        tel = {
            'connected': True,
            'provider': 'setup',
            'armed': not self._has('disarmed'),
            'flightMode': mode,
            'batteryVoltage': voltage,
            'current': current,
            'batteryRemaining': battery,
            # A 4S 1800 mAh pack: what is drawn follows what is left.
            'consumedMah': round(1800 * (100 - battery) / 100),
            'cellCount': 4,
            'cellVoltage': round(voltage / 4, 2),
            'gpsFix': 3 if gps else 1,
            'satellites': 16 if gps else 4,
            'hdop': 0.8 if gps else 9.9,
            'altitude': round(p['up'], 1),
            'relativeAltitude': round(p['up'], 1),
            # Speed over the ground comes from the GPS: without it the flight controller does not know it.
            'groundSpeed': round(p['groundSpeed'], 1) if gps else None,
            'velocityNorth': round(p['velocityNorth'], 2) if gps else None,
            'velocityEast': round(p['velocityEast'], 2) if gps else None,
            'velocityDown': round(-p['climb'], 2),
            'climb': round(p['climb'], 2),
            'heading': int(p['heading']) % 360,
            'yaw': int(p['heading']) % 360,
            'homeDistance': int(distance) if gps else None,
            'homeBearing': int(bearing) if gps else None,
            'latitude': round(lat, 7) if gps else None,
            'longitude': round(lon, 7) if gps else None,
            'homeLatitude': round(home_lat, 7),
            'homeLongitude': round(home_lon, 7),
            'roll': round(p['roll'], 1),
            'pitch': round(p['pitch'], 1),
            'rssi': 28 if self._has('weak') else (40 if lost else 80),
            'rssiDbm': -104 if self._has('weak') else (-98 if lost else -62),
            'linkQuality': 42 if self._has('weak') else (35 if lost else (76 if self._has('loss') else 98)),
            'freshness': {k: False for k in fields} if stale else {},
            'health': 'stale' if stale else 'ok',
        }
        if not stale:
            self._last_fresh = tel
        return tel

    def _move(self, t, f, home_e, home_n):
        """Where the drone is at data second t (track metres from the pilot, as DemoTrack gives them).

        The teaching flight as the video shows it; with «Повернення додому» it leaves the loop and flies
        straight home (climbing to at least RTL_MIN_ALT first), then comes down over home; with «Дрон вимкнено»
        the motors are off, so it falls from where it was. Both go on from where the drone is, so the map's
        arrow and trail stay one line, and the OSD, map, landing area and warnings show the same moment.
        """
        track = {k: f[k] for k in ('east', 'north', 'up', 'heading', 'roll', 'pitch', 'groundSpeed', 'climb')}
        track.update(velocityNorth=f['velocityNorth'], velocityEast=f['velocityEast'], t=t)
        prev = self._pose
        if prev is None or not (self._has('failsafe') or self._has('disarmed')):
            self._pose = track
            return track
        dt = max(0.0, min(STEP_MAX_S, t - prev['t']))
        pose = dict(prev, t=t)
        if self._has('disarmed'):
            # Motors off: nothing holds it up; the forward speed fades, the fall speeds up, then it lies still.
            fade = math.exp(-dt / FALL_DRAG_S)
            vn, ve = prev['velocityNorth'] * fade, prev['velocityEast'] * fade
            climb = max(-FALL_MAX, min(0.0, prev['climb']) - 9.8 * dt)
            up = prev['up'] + climb * dt
            if up <= 0 or prev['up'] <= 0:
                up, climb, vn, ve = 0.0, 0.0, 0.0, 0.0
            pose.update(
                east=prev['east'] + ve * dt,
                north=prev['north'] + vn * dt,
                up=up,
                climb=climb,
                velocityNorth=vn,
                velocityEast=ve,
                groundSpeed=math.hypot(vn, ve),
            )
        else:
            # Failsafe: straight home at RTL_SPEED, nose home, then down over home and landed.
            de, dn = home_e - prev['east'], home_n - prev['north']
            away = math.hypot(de, dn)
            target_up = max(RTL_MIN_ALT, prev.get('rtlAlt', prev['up']))
            pose['rtlAlt'] = target_up
            climb = 0.0
            if prev['up'] < target_up and away > 1:
                climb = min(5.0, (target_up - prev['up']) / dt) if dt > 0 else 0.0
            step = min(away, RTL_SPEED * dt)
            if away > 1:
                ue, un = de / away, dn / away
                pose['heading'] = math.degrees(math.atan2(ue, un)) % 360
                speed = RTL_SPEED if away > step else (step / dt if dt > 0 else 0.0)
            else:
                ue = un = 0.0
                speed = 0.0
                climb = -RTL_DESCENT if prev['up'] > 0 else 0.0
            up = max(0.0, prev['up'] + climb * dt)
            pose.update(
                east=prev['east'] + ue * step,
                north=prev['north'] + un * step,
                up=up,
                climb=climb if up > 0 else 0.0,
                velocityNorth=un * speed,
                velocityEast=ue * speed,
                groundSpeed=speed,
                roll=0.0,
                pitch=-8.0 if speed > 0 else 0.0,
            )
        self._pose = pose
        return pose

    def _ages(self, tel):
        """How old each group of data is: fresh ones as a flight controller sends them; with lost telemetry
        they grow from the moment it stopped (the preflight check's GPS line reads them)."""
        if tel.get('health') == 'stale':
            gone = self._since_on('telemetry')
            return {k: round(v + gone, 1) for k, v in AGES.items()}
        return dict(AGES)

    def _kbps(self):
        preset = self._preset(0)
        return int(preset['kbps']) if preset else 4096

    def _loss_pct(self):
        """Packets lost on the way, the same number in the flight bar, the OSD, «Зв’язок» and the advice."""
        loss = max(LOSS_PCT if self._has('loss') else 0.0, WEAK_LOSS_PCT if self._has('weak') else 0.0)
        return loss or 0.3

    def _sent_kbps(self):
        """What the camera sends (its /metrics): the preset's bitrate, moving a little like a real encoder."""
        return int(self._kbps() * (1 + 0.06 * math.sin(self._elapsed() / 3)))

    def _drone_ms(self):
        """The ping to the drone (owner, 2026-12-05: «пінг не міняється»): the one number on the flight bar, its
        graph, «Зв’язок», the OSD «Зв’язок по IP» and the delay split. Lost packets are resent and queue up: a
        higher, jumpy ping with spikes; a weak signal: higher still and unsteady."""
        t = self._elapsed()
        ms = GOOD_MS
        if self._has('loss'):
            spike = 35 if int(t * 1.3) % 5 == 0 else 0
            ms = max(ms, round(105 + 25 * math.sin(t * 2.1) + spike))  # ≈ 80…165 ms
        if self._has('weak'):
            spike = 45 if int(t * 1.7) % 4 == 0 else 0
            ms = max(ms, round(160 + 40 * math.sin(t * 1.3) + 15 * math.sin(t * 4.7) + spike))  # ≈ 105…260 ms
        if self._has('latency'):
            ms = max(ms, LATENCY_MS)
        return ms

    def _link_doctor(self):
        if self._has('dropout'):
            # The camera does not answer: no stream at all (as link_doctor.details without a stream).
            base = {
                'internet': True,
                'hasStream': False,
                'lossPct': 0.0,
                'jitterMs': 0.0,
                'kbps': 0,
                'codec': '',
                'keyframeS': None,
                'smoothingMs': 0,
            }
            return dict(diagnose(LINK_KIND, True, internet=True, camera_reachable=False), details=base)
        loss = self._loss_pct()
        jitter = 18.0 if self._has('loss') else 4.0
        if self._has('latency') or self._has('weak'):
            jitter = max(jitter, 45.0)
        base = {
            'internet': True,
            'hasStream': True,
            'lossPct': loss,
            'jitterMs': jitter,
            # What reaches the station: what the camera sends less what is lost on the way.
            'kbps': int(self._sent_kbps() * (1 - loss / 100)),
            'codec': 'H.265',
            'keyframeS': 1.0,
            'smoothingMs': 40,
        }
        # The verdict the real station gives for these numbers (link_doctor.diagnose).
        verdict = diagnose(LINK_KIND, False, base)
        if verdict['code'] == 'ok' and self._has('obstruction'):
            verdict = {
                'code': 'starlink',
                'level': 'warning',
                'text': starlink_dish.warning({'currentlyObstructed': True}),
            }
        return dict(verdict, details=base)

    def _follow_outage(self, doctor):
        """«Обрив відео» on, then off: one outage in «Зв’язок» (when, how long, the side), «Зв’язок відновлено»."""
        if self._has('dropout'):
            if self._outage_from is None:
                self._outage_from = (self._clock(), time.strftime('%H:%M:%S', time.localtime(self._wall())))
                self._outage_code, self._outage_text = doctor['code'], doctor['text']
            return
        if self._outage_from is None:
            return
        started, at = self._outage_from
        # The dish names the cause afterwards when it knows it (starlink_runtime.lastOutageCause).
        cause = 'перешкода в небі (дерева, будівлі, корпус дрона)' if self._has('obstruction') else ''
        self._outages.append(
            {
                'time': at,
                'seconds': max(1, round(self._clock() - started)),
                'side': outage_side(self._outage_code, LINK_KIND, cause),
                'cause': cause or self._outage_text,
                'code': self._outage_code,
                'kind': LINK_KIND,
            }
        )
        del self._outages[:-50]
        self._outage_from = None
        self._restored_at = self._clock()

    def _just_restored(self):
        return self._restored_at is not None and self._clock() - self._restored_at < RESTORED_SHOWN_S

    def _starlink(self):
        """The dish on the drone, one moment of it: every Starlink place (panel, sky map, OSD tiles, flight
        bar, «Зв’язок», the take-off ban) reads these very values, so they agree with each other."""
        obstructed = self._has('obstruction')
        update = self._has('dishUpdate')
        progress = min(100, int(self._since_on('dishUpdate') * 100 / DISH_UPDATE_S)) if update else 0
        base = 160 if self._has('latency') else 38
        latency = base + int(4 * math.sin(self._elapsed()))
        drop = 6.0 if self._has('loss') else (3.5 if obstructed else 0.4)
        # The dish moves with the drone: its place, heading and tilt are the drone's at this moment of the
        # teaching flight (also while the flight controller's GPS or telemetry is lost: the dish has its own).
        t = getattr(self, '_data_t', None)
        f = self._track.state(self._flight_time() if t is None else t)
        heading = f['heading'] % 360
        dish = (heading + DISH_MOUNT_DEG) % 360
        a = math.radians(DISH_MOUNT_DEG)
        pitch, roll = f['pitch'], f['roll']
        tilt = math.hypot(pitch, roll)
        # What the dish moves: the video up to the satellite (the camera's bitrate), a little down.
        down = 0.3
        up = 0.1 if self._has('dropout') else round(self._kbps() * 1.05 / 1000, 1)
        update_state = 4 if update else 1  # WRITING / IDLE, as the dish reports them
        status = {
            'state': 1,
            'stateText': 'оновлення ПЗ' if update else ('перешкода в небі' if obstructed else 'на зв’язку'),
            'latencyMs': latency,
            'dropPct': drop,
            'downMbps': down,
            'upMbps': up,
            'obstructedPct': 14.0 if obstructed else 1.2,
            'currentlyObstructed': obstructed,
            'alerts': [],
            'softwareUpdateState': update_state,
            'softwareUpdateText': starlink_dish.SOFTWARE_UPDATE_TEXT[update_state],
            'softwareUpdateProgress': progress,
            'updateRequiresReboot': False,
            'uptimeS': 3600 + int(self._elapsed()),
            'software': 'симуляція',
            'snrAboveNoise': not obstructed,
            'snrPersistentlyLow': False,
            'gpsValid': True,
            'gpsSats': 14,
            'azimuthDeg': round(dish, 1),
            'elevationDeg': round(90 - tilt),
            'tiltDeg': round(tilt, 1),
            'dishYawDeg': round(dish, 1),
            'dishYawAltDeg': round((360 - dish) % 360, 1),  # the other way of reading the attitude
            'dishPitchDeg': round(pitch * math.cos(a) + roll * math.sin(a), 1),
            'dishRollDeg': round(roll * math.cos(a) - pitch * math.sin(a), 1),
            'attitudeConverged': True,
            'attitudeText': 'впевнена',
            'attitudeUncertaintyDeg': 1.2,
            'ethSpeedMbps': 100,
        }
        # The take-off ban by the station's own rule (a fresh gate: the scenario switched off ends it at once).
        safety = StarlinkUpdateGate(self._clock).observe(True, status)
        return {
            'available': True,
            'status': status,
            'reason': '',
            # The dish flies on the drone: its own GPS is where the drone is (also with «Втрата GPS» on the
            # flight controller; the map falls back to it only when it never had the drone's position).
            'position': self._dish_position(),
            'safety': safety,
            'lastOutageCause': OBSTRUCTED_CAUSE if obstructed else '',
            'skyMap': _sim_sky_map(obstructed),
            'mount': {
                'angle': DISH_MOUNT_DEG,
                'source': 'auto',
                'autoAngle': DISH_MOUNT_DEG,
                'samples': 40,
                'needed': 40,
            },
            'droneHeading': float(round(heading, 1)),  # the dish's heading less the mount angle
            'dishHeading': round(dish, 1),
            'quality': self._starlink_quality(obstructed, base, latency, drop, down, up),
        }

    def _dish_position(self):
        pose = self._pose or {'east': 0.0, 'north': 0.0, 'up': 0.0}
        lat, lon = self._track.latlon(pose['east'], pose['north'])
        return {'lat': round(lat, 7), 'lon': round(lon, 7), 'alt': round(150 + pose['up'])}

    def _starlink_quality(self, obstructed, base, latency, drop, down, up):
        # 5 minutes in 5-second points, newest last: a dip now and then; «Втрати» pulls the last ones down;
        # «Перешкода в небі» blocks the sky from the moment it was switched on (one second of each five).
        t = int(self._elapsed())
        on_at = self._elapsed() - self._since_on('obstruction') if obstructed else None
        series = []
        for k in range(60):
            moment = t - (59 - k) * 5
            dip = (moment // 5) % 23 == 0
            q, point_drop = (80, 20.0) if dip else (97 + (moment % 3), float(3 - moment % 3))
            blocked = obstructed and (k == 59 or moment > on_at)
            if blocked:
                q, point_drop = round(4 * (100 - drop) / 5), drop
            if self._has('loss') and k >= 50:
                q, point_drop = min(q, 55), max(point_drop, 45.0)
            series.append(
                {'q': min(100, q), 'drop': point_drop, 'ms': latency if k == 59 else base, 'blocked': blocked}
            )
        last = series[-12:]
        return {
            'pct': round(sum(p['q'] for p in last) / len(last)),
            'series': series,
            'downMbps': down,
            'upMbps': up,
            'mb': round((down + up) * 300 / 8, 1),
            'flightMb': round((down + up) / 8 * self._elapsed(), 1),
        }

    # --- group «Станція» and the parts shown only (REC, LIVE, Кам 2, sound) ------------------------
    def _free_bytes(self):
        """The recording disk: «Мало місця» leaves 1,2 ГБ; a recording for show eats it at the main stream's rate."""
        free = SIM_FREE_LOW_BYTES if self._has('disk') else SIM_FREE_BYTES
        if self._rec_at is not None:
            free -= int(self._kbps() * 1000 / 8 * max(0.0, self._clock() - self._rec_at))
        return max(0, free)

    def _dvr(self):
        """REC for show, in the words of the station's own recorder (dvr)."""
        rec = self._rec_at is not None
        free = self._free_bytes()
        return {
            'recording': rec,
            'canStart': not rec,
            'elapsedText': dvr.format_duration(self._clock() - self._rec_at) if rec else '',
            'freeSpaceText': dvr.format_free_space(free),
            'lowSpace': free < LOW_SPACE_BYTES,
            'composed': False,
            'status': '',
            'statusLevel': '',
        }

    def _camera_health(self):
        return dict(SIM_CAMERA_HOT if self._has('hot') else SIM_CAMERA, videoService=True)

    def _camera_features(self):
        features = {
            'health': self._camera_health(),
            'usb': {
                'supported': True,
                'device': 'AV2USB (тепловізор)',
                'thermal': True,
                'enabled': True,
                'controls': ['bitrate', 'size', 'fps', 'gopSize'],
                'modes': [dict(m) for m in SIM_USB_MODES],
            },
        }
        return {
            'features': features,
            'healthText': camera_features.health_text(features),
            'usbText': camera_features.usb_text(features),
        }

    def _camera_agent(self, lost):
        """«Керування дроном через станцію» for show (P0.12 step 1): the OSD «Керування по IP» follows the same
        link as the video. The control frames go 50×/s, so the camera's last one is a few ms old; lost packets
        lose control frames too; «Обрив відео» = the camera does not answer. Nothing is switched on the camera."""
        t = self._elapsed()
        if lost:
            link = {'on': True, 'answering': False, 'state': '', 'ageMs': None, 'lossPct': None, 'rttMs': None}
            text = 'камера не відповідає'
        else:
            age = 8 + round(9 * abs(math.sin(t * 3.1)))
            if self._has('weak') and int(t * 1.7) % 4 == 0:
                age += 110  # a few control frames in a row lost: the camera's last one is older
            loss = self._loss_pct() if (self._has('loss') or self._has('weak')) else 0.0
            rtt = self._drone_ms()
            link = {'on': True, 'answering': True, 'state': 'active', 'ageMs': age, 'lossPct': loss, 'rttMs': rtt}
            text = f'керування йде · затримка {rtt} мс · польотник приймає канали ✓'
        agent = 'не відповідає' if lost else f'працює · відповідь {link["rttMs"]} мс'
        return {'enabled': True, 'text': text, 'link': link, 'agentText': agent}

    def _camera_guard(self):
        """«Перевірити камеру»: the camera's answers for show, read by the station's own check."""
        answers = {
            'release': SIM_FIRMWARE['version'],
            'overlay': 'overlay 5120 3072 2048 60% /overlay',
            'majestic': '1234',
            'guard': f'{camera_guard.SCRIPT_MD5}\n567',
            'fsErrors': '0',
            'temp': str(self._camera_health()['tempC']),
            'uptime': str(3600 + int(self._elapsed())),
        }
        return {'message': 'Перевірено о 12:00 (симуляція)', 'report': camera_guard.check_report(answers)}

    @staticmethod
    def _camera_verdict(doctor, health):
        """«Зв’язок» names a hot camera while the link itself is fine, as link_doctor does with a real one."""
        warning = camera_features.health_warning({'health': health})
        if warning and doctor['level'] == 'ok':
            return dict(doctor, code='camera-health', level='warning', text=warning)
        return doctor

    def _stream(self, channel):
        """Frames and kbit/s of a stream in a window (Кам 2...) as they reach the station: its preset, and the
        link scenarios on top, as for Кам 1 (it comes over the same link)."""
        preset = self._preset(channel)
        fps = int(preset['fps']) if preset else 25
        kbps = int(preset['kbps']) if preset else 1024
        if self._has('dropout'):
            return {'fps': 0, 'kbps': 0}
        if self._has('loss'):
            fps, kbps = int(fps * 0.6) + int(3 * math.sin(self._elapsed() * 1.7)), int(kbps * 0.8)
        elif self._has('weak'):
            fps -= 3 - int(2 * math.sin(self._elapsed()))
        return {'fps': max(0, fps), 'kbps': kbps}

    def _preset_label(self):
        """videoPresets.label (the main stream): the preset picked in the simulation, or «Авто»."""
        preset = self._preset(0)
        if not preset:
            return 'Авто'
        if preset.get('auto'):
            return f"Авто · {mbps(preset['kbps'])} Мбіт/с · {preset['fps']} к/с"
        return f"{preset['key']} · {preset['name']} · {mbps(preset['kbps'])} Мбіт/с"

    def _broadcast(self):
        """LIVE for show. What it sends and at what bitrate are the station's own settings (not in here); a lost
        drone signal is said in the station's own words (the broadcast goes on with its card)."""
        live = self._live_at is not None
        status, level = '', ''
        if live:
            status, level = 'Трансляція йде (симуляція: нічого не надсилається).', 'ok'
            if self._has('dropout'):
                status, level = BROADCAST_TEXT['video-lost'] + ' (Симуляція: нічого не надсилається.)', 'info'
        return {
            'destinationSet': True,
            'destinationMasked': 'rtmp://a.rtmp.youtube.com/live2/•••',
            'protocol': 'rtmp',
            'needsFrames': False,
            'active': live,
            'streaming': live,
            'canStart': not live,
            'status': status,
            'statusLevel': level,
            'elapsedText': dvr.format_duration(self._clock() - self._live_at) if live else '',
        }

    def _compute(self):
        lost = self._has('dropout')
        latency = self._drone_ms()
        tel = self._telemetry()
        tel['ages'] = self._ages(tel)
        doctor = self._link_doctor()
        self._follow_outage(doctor)
        outages = self._demo_outages() + self._outages
        # The delay in two parts and the advice from the very numbers shown elsewhere (link_doctor._update_advice).
        split = (
            None
            if lost
            else link_advice.delay_split(latency, doctor['details'].get('smoothingMs', 0), 0, self.decode_ms())
        )
        doctor = self._camera_verdict(doctor, self._camera_health())
        snap = {
            'telemetry': {'telemetry': tel, 'available': not (self._has('telemetry') or lost), 'error': ''},
            'linkMonitor': {
                'lost': lost,
                'lostSeconds': int(self._since_on('dropout')) if lost else 0,
                'justRestored': self._just_restored(),
                'history': list(self._history),
                'frameSize': '1280×720',
                'fps': self._fps(),
                # The teaching video itself holds its last picture (videoEffect.lastFrame): no file of a frame.
                'lastFrameUrl': '',
                'lastFrameShown': lost,
            },
            # What the camera sends; what reaches the station (linkDoctor kbps) is less by the lost packets.
            'cameraMetrics': {'sent': {} if lost else {'0': self._sent_kbps()}},
            'linkDoctor': {
                'code': doctor['code'],
                'level': doctor['level'],
                'text': doctor['text'],
                'details': doctor['details'],
                # Two outages for show in «Зв’язок» and how their side is named, then each «Обрив відео».
                'outages': outages,
                # «Зв’язок»: the delay in two parts and the advice, from the simulated link (R2 ideas 1, 8).
                'delaySplit': split or {},
                'advice': link_advice.advice(
                    doctor['code'], {} if lost else doctor['details'], outages, LINK_KIND, split
                ),
            },
            'starlinkDish': self._dish_through_camera(lost),
            'connections': {
                'selected': {'': LINK_KIND},
                # The ping to the drone: none while the camera does not answer.
                'statuses': {
                    '': {LINK_KIND: status_entry('unavailable') if lost else status_entry('available', latency)}
                },
                'cameraFacts': {
                    '': {
                        'summary': 'OpenIPC fpv · SSC30KQ (симуляція)',
                        'starlinkFromCamera': True,
                        **SIM_FIRMWARE,
                        # «у камері задано» in «Обладнання»: the preset picked for Кам 1.
                        'video': self._camera_video(),
                    }
                },
                'zerotierState': 'ok',
                'zerotierText': '',
            },
            'cameraGuard': self._camera_guard(),
            'cameraAgent': self._camera_agent(lost),
            'cameraFeatures': self._camera_features(),
            'fcLink': {
                'text': ('даних немає · ' if self._has('telemetry') or lost else 'дані надходять · ')
                + 'MAVLink · порт ttyS2 · 115200 · Betaflight',
                'streaming': not (self._has('telemetry') or lost),
            },
            'controller': {
                'health': 'ready',
                'summary': 'Пульт готовий',
                'controllerName': 'RadioMaster TX16S',
                'restored': True,
            },
            'groupServer': {
                'serverPingMs': (160 if self._has('latency') else 41) + int(3 * math.sin(self._elapsed() / 2))
            },
            'videoPresets': {'label': self._preset_label()},
            'dvr': self._dvr(),
            'broadcast': self._broadcast(),
            # Кам 2 and every other stream in a window: its frames and bitrate (the flight bar, «Обладнання»).
            'streams': {str(c): self._stream(c) for c in (1, USB_CHANNEL)},
            # «Зв’язок» → «Мережа ПК» and the DNS check: this PC's side, fine in every link scenario (the link
            # breaks on the drone's side); the DNS servers answer over the PC's own internet.
            'pcNetwork': {
                'state': {
                    'state': 'ready',
                    'text': 'Ethernet 192.168.1.20 · 1000 Мбіт/с',
                    'detail': 'Камера — через Starlink та інтернет, не в мережі цього ПК: так і має бути.',
                    'fix': False,
                }
            },
            'dnsPing': self._dns_ping(),
        }
        self._starlink_outage(snap)
        return snap

    def _starlink_outage(self, snap):
        """«Перешкода в небі»: the outage it caused is the newest in «Зв’язок» (side «тарілка»), and the dish's
        «Останній обрив» names the cause of the newest outage, as the station learns it from the dish."""
        doctor = snap['linkDoctor']
        outages = list(doctor['outages'])
        if self._has('obstruction'):
            began = self._wall() - self._since_on('obstruction')
            outages.append(
                {
                    'time': time.strftime('%H:%M:%S', time.localtime(began)),
                    'seconds': 3,
                    'side': SIDE_BY_STARLINK[OBSTRUCTED_CAUSE],
                    'cause': OBSTRUCTED_CAUSE,
                }
            )
            doctor['outages'] = outages
            # The advice counts every outage of the flight, as the station's own does.
            doctor['advice'] = link_advice.advice(
                doctor['code'], doctor['details'], outages, 'starlink', doctor.get('delaySplit') or None
            )
        cause = outages[-1].get('cause', '') if outages else ''
        snap['starlinkDish']['lastOutageCause'] = cause if cause in SIDE_BY_STARLINK else ''

    def _camera_video(self):
        preset = self._preset(0)
        if not preset:
            return {'codec': 'h265', 'size': '1280x720', 'fps': 30, 'bitrateKbps': 4096, 'gopS': 1}
        return {'codec': 'h265', 'size': preset['size'], 'fps': preset['fps'], 'bitrateKbps': preset['kbps'], 'gopS': 1}

    def _dish_through_camera(self, lost):
        """The dish is read through the camera: while it does not answer (Обрив відео), neither does the dish
        (as starlink_runtime after a failed poll: its last status kept, no headings)."""
        dish = self._starlink()
        if lost:
            dish = dict(
                dish,
                available=False,
                reason='Антена Starlink не відповідає через камеру',
                droneHeading=-1.0,
                dishHeading=-1.0,
            )
        return dish

    @staticmethod
    def _demo_outages():
        return [
            {
                'time': '12:04:51',
                'seconds': 4,
                'side': 'тарілка',
                'cause': 'перешкода в небі (дерева, будівлі, корпус дрона)',
            },
            {
                'time': '12:09:17',
                'seconds': 2,
                'side': 'інтернет / сервер',
                'cause': 'Starlink працював — причина між Starlink і ПК (інтернет, ZeroTier)',
            },
        ]

    def _dns_ping(self):
        import dns_ping

        results = [
            {'name': name, 'host': host, 'ms': 18 + k * 4, 'answered': 3, 'tries': 3}
            for k, (name, host) in enumerate(dns_ping.SERVERS)
        ]
        return {
            'running': False,
            'results': results,
            'summary': dns_ping.summary(results),
            'checkedAt': time.strftime('%H:%M:%S', time.localtime(self._wall())),
        }

    # This PC's own share of the video delay, timed by the station (decode_probe): the simulation shows the real one.
    decode_ms = staticmethod(lambda: 0)

    def values(self, name):
        """The simulated values of one data source (see simulation.wire)."""
        return self._snap.get(name, {})

    @Property(bool, notify=changed)
    def active(self):
        return self._active

    @Property(bool, notify=changed)
    def paused(self):
        return self._paused_at is not None

    @Property(bool, notify=changed)
    def touring(self):
        return self._tour

    @Property(str, notify=changed)
    def scenario(self):
        return self._on[0] if self._on else 'good'

    @Property('QVariantList', notify=changed)
    def activeScenarios(self):
        return list(self._on)

    @Property('QVariantList', constant=True)
    def scenarios(self):
        return [{'key': k, 'label': label, 'group': g} for g, k, label, _ in SCENARIO_LIST]

    @Property('QVariantList', constant=True)
    def groups(self):
        return [{'key': k, 'label': label} for k, label in GROUPS]

    @Property('QVariantMap', notify=changed)
    def telemetry(self):
        return (self._snap.get('telemetry') or {}).get('telemetry') or {}

    @Property('QVariantMap', notify=changed)
    def video(self):
        return {'state': 'lost' if self._has('dropout') else 'playing', 'streamId': 'setup'}

    @Property('QVariantMap', notify=changed)
    def videoEffect(self):
        """How the teaching videos misbehave: blocks (packet loss), noise (weak signal), hold (stutter)."""
        softs = {}
        for channel in (0, 2):  # a weak preset: a softer picture
            preset = self._preset(channel)
            kbps = int(preset['kbps']) if preset else 4096
            softs[str(channel)] = max(0.0, min(0.85, (2048 - kbps) / 1800)) if kbps < 2048 else 0.0
        return {
            'softs': softs,
            'blocks': 1.0 if self._has('loss') else 0.0,
            'noise': 1.0 if self._has('weak') else 0.0,
            'stutter': self._has('loss'),
            # No frames come: every teaching video stands still (no frames are counted on the flight bar)...
            'frozen': self._has('dropout'),
            # ...the other streams' windows go black after a moment...
            'lost': self._has('dropout') and self._since_on('dropout') >= 1.5,
            # ...and the main one keeps its last picture under the OSD, like linkMonitor.lastFrameUrl.
            'lastFrame': self._has('dropout'),
        }

    @Property(int, notify=changed)
    def linkFps(self):
        return self._fps()

    @Property(bool, notify=changed)
    def linkLost(self):
        return self._has('dropout')

    @Property(int, notify=changed)
    def linkLostSeconds(self):
        return int(self._since_on('dropout')) if self._has('dropout') else 0

    @Property(bool, notify=changed)
    def linkWarning(self):
        if (self._snap.get('linkDoctor') or {}).get('code') == 'camera-health':
            return True  # as with a real camera: its warning is the link's (link_doctor)
        return any(self._has(k) for k in ('loss', 'latency', 'weak', 'obstruction'))

    @Property('QVariantList', notify=changed)
    def linkHistory(self):
        return list(self._history)

    @Property(str, notify=changed)
    def starlinkText(self):
        """The flight bar's Starlink word: the very state the dish reports in the simulation."""
        if self._has('dropout'):
            return ''  # the dish is reached through the camera: starlinkDish says «не відповідає» by itself
        return ((self._snap.get('starlinkDish') or {}).get('status') or {}).get('stateText', '')

    @Property(str, notify=changed)
    def alertText(self):
        return ' · '.join(ALERTS[k] for k in self._on)

    @Property('QVariantMap', notify=changed)
    def audio(self):
        return dict(self._audio)

    @Property(str, notify=changed)
    def audioText(self):
        """The sound line of «Обладнання» and the side tile's hint, from the sound panel's simulated controls
        (the words of camera_audio; nothing plays)."""
        if not self._audio['mic']:
            return 'мікрофон камери вимкнено'
        if self._audio['muted']:
            return 'звук вимкнено на станції'
        if self._has('dropout'):
            return 'чекаю звук від камери'
        return f"звук грає · {self._audio['rate'] // 1000} кГц (симуляція: лише для вигляду)"

    @Property(bool, notify=changed)
    def audioPlaying(self):
        return self._active and self._audio['mic'] and not self._audio['muted'] and not self._has('dropout')

    @Property('QVariantMap', notify=changed)
    def streams(self):
        """Кам 2 and other streams in windows: {channel: {fps, kbps}} as they reach the station."""
        return dict(self._snap.get('streams') or {})

    @Slot(str, 'QVariant')
    def setAudio(self, key, value):
        """The sound panel's controls while simulating: they move, nothing else happens."""
        if key not in AUDIO_DEFAULT:
            return
        if isinstance(AUDIO_DEFAULT[key], bool):
            self._audio[key] = bool(value)
        else:
            try:
                self._audio[key] = int(value)
            except (TypeError, ValueError):
                return
        self.changed.emit()
