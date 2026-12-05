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
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from connection_profiles import status_entry
from demo_track import DemoTrack
from link_doctor import diagnose, outage_side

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
# The link scenarios, one set of numbers for every place that shows them (the flight bar, the OSD, «Зв’язок»,
# the advice, the banners): the simulated camera is reached «Через Starlink», like the real one.
LINK_KIND = 'starlink'
LOSS_PCT = 6.0  # «Втрати пакетів»
WEAK_LOSS_PCT = 2.0  # «Слабкий сигнал»: noise and stripes on the video are packets lost on the way
LATENCY_MS = 190  # «Висока затримка»: the ping to the drone
GOOD_MS = 48
RESTORED_SHOWN_S = 3.0  # «Зв’язок відновлено» after «Обрив відео», as link_monitor.RESTORED_SHOWN_S

AUDIO_DEFAULT = {'muted': False, 'volume': 70, 'mic': True, 'micVolume': 60, 'rate': 8000}
TRACK = Path(__file__).resolve().parent / 'demo' / 'demo-track.json'


def _mmss(seconds):
    seconds = int(max(0, seconds))
    return f'{seconds // 60:02d}:{seconds % 60:02d}'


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
        home_lat, home_lon = f['homeLatitude'], f['homeLongitude']
        lat, lon = f['latitude'], f['longitude']
        east, north = f['east'], f['north']  # from home
        if self._has('far'):  # the same flight, the pilot 2.4 km away
            home_lat, home_lon = self._track.latlon(-1700, -1700)
            east, north = east + 1700, north + 1700
        distance = math.hypot(east, north)
        bearing = math.degrees(math.atan2(-east, -north)) % 360
        gps = not self._has('gpsLost')
        lost = self._has('dropout')
        # The flight controller's data come through the camera: «Обрив відео» (the camera does not answer) stops them too.
        stale = self._has('telemetry') or lost
        mode = 'RTL' if self._has('failsafe') else 'ACRO'
        current = (
            0.0 if self._has('disarmed') else round(16 + 0.7 * (f['groundSpeed'] - 15) + 3 * max(0.0, f['climb']), 1)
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
            'altitude': round(f['up'], 1),
            'relativeAltitude': round(f['up'], 1),
            'groundSpeed': round(f['groundSpeed'], 1),
            'velocityNorth': round(f['velocityNorth'], 2),
            'velocityEast': round(f['velocityEast'], 2),
            'velocityDown': round(-f['climb'], 2),
            'climb': round(f['climb'], 2),
            'heading': int(f['heading']) % 360,
            'yaw': int(f['yaw']) % 360,
            'homeDistance': int(distance) if gps else None,
            'homeBearing': int(bearing) if gps else None,
            'latitude': round(lat, 7) if gps else None,
            'longitude': round(lon, 7) if gps else None,
            'homeLatitude': round(home_lat, 7),
            'homeLongitude': round(home_lon, 7),
            'roll': round(f['roll'], 1),
            'pitch': round(f['pitch'], 1),
            'rssi': 28 if self._has('weak') else (40 if lost else 80),
            'rssiDbm': -104 if self._has('weak') else (-98 if lost else -62),
            'linkQuality': 42 if self._has('weak') else (35 if lost else (76 if self._has('loss') else 98)),
            'freshness': {k: False for k in fields} if stale else {},
            'health': 'stale' if stale else 'ok',
        }
        if not stale:
            self._last_fresh = tel
        return tel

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
            verdict = {'code': 'starlink', 'level': 'warning', 'text': 'Starlink: перешкода в небі'}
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
        obstructed = self._has('obstruction')
        update = self._has('dishUpdate')
        progress = min(100, int(self._since_on('dishUpdate') * 100 / 60)) if update else 0
        latency = 160 if self._has('latency') else 38
        status = {
            'state': 1,
            'stateText': 'оновлення ПЗ' if update else ('перешкода в небі' if obstructed else 'на зв’язку'),
            'latencyMs': latency + int(4 * math.sin(self._elapsed())),
            'dropPct': 6.0 if self._has('loss') else (3.5 if obstructed else 0.4),
            'downMbps': 142.3,
            'upMbps': 17.8,
            'obstructedPct': 14.0 if obstructed else 1.2,
            'currentlyObstructed': obstructed,
            'alerts': [],
            'softwareUpdateState': 2 if update else 1,
            'softwareUpdateText': 'встановлюється' if update else 'встановлено',
            'softwareUpdateProgress': progress,
            'updateRequiresReboot': False,
            'uptimeS': 3600 + int(self._elapsed()),
            'software': 'симуляція',
            'snrAboveNoise': not obstructed,
            'snrPersistentlyLow': False,
            'gpsValid': True,
            'gpsSats': 14,
            'azimuthDeg': 181.4,
            'elevationDeg': 64.0,
            'tiltDeg': 3.2,
            'dishYawDeg': 181.4,
            'dishYawAltDeg': 178.6,
            'dishPitchDeg': -2.1,
            'dishRollDeg': 1.4,
            'attitudeConverged': True,
            'attitudeText': 'впевнена',
            'attitudeUncertaintyDeg': 1.2,
            'ethSpeedMbps': 100,
        }
        safety = {
            'blocked': update,
            'reason': 'updating' if update else '',
            'text': f'Оновлення Starlink {progress}%' if update else '',
            'progress': progress,
            'rebootRequired': False,
            'updating': update,
            'stableSeconds': 60,
        }
        return {
            'available': True,
            'status': status,
            'reason': '',
            'position': {'lat': self._track.home_lat, 'lon': self._track.home_lon, 'alt': 150},
            'safety': safety,
            'lastOutageCause': 'перешкода в небі (дерева, будівлі, корпус дрона)' if obstructed else '',
            'skyMap': _sim_sky_map(obstructed),
            'mount': {'angle': 35, 'source': 'auto', 'autoAngle': 35, 'samples': 40, 'needed': 40},
            'droneHeading': -1.0,  # the teaching flight has the flight controller's heading
            'dishHeading': 181.4,
            'quality': self._starlink_quality(obstructed, latency),
        }

    def _starlink_quality(self, obstructed, latency):
        # 5 minutes in 5-second points: a dip now and then; an obstruction or loss pulls it down.
        t = int(self._elapsed())
        series = []
        for k in range(60):
            moment = t - (59 - k) * 5
            dip = (moment // 5) % 23 == 0
            bad = (obstructed or self._has('loss')) and k >= 50
            q = 55 if bad else (80 if dip else 97 + (moment % 3))
            series.append(
                {
                    'q': min(100, q),
                    'drop': round(100 - min(100, q), 1),
                    'ms': latency,
                    'blocked': obstructed and k >= 50,
                }
            )
        last = series[-12:]
        return {
            'pct': round(sum(p['q'] for p in last) / len(last)),
            'series': series,
            'downMbps': 3.1,
            'upMbps': 0.4,
            'mb': 131.3,
            'flightMb': round(0.44 * self._elapsed(), 1),
        }

    def _compute(self):
        lost = self._has('dropout')
        latency = self._drone_ms()
        rec = self._rec_at is not None
        live = self._live_at is not None
        hot = self._has('hot')
        tel = self._telemetry()
        doctor = self._link_doctor()
        self._follow_outage(doctor)
        outages = self._demo_outages() + self._outages
        # The delay in two parts and the advice from the very numbers shown elsewhere (link_doctor._update_advice).
        split = (
            None
            if lost
            else link_advice.delay_split(latency, doctor['details'].get('smoothingMs', 0), 0, self.decode_ms())
        )
        return {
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
                        'video': {'codec': 'h265', 'size': '1280x720', 'fps': 30, 'bitrateKbps': 4096, 'gopS': 1},
                    }
                },
                'zerotierState': 'ok',
                'zerotierText': '',
            },
            'cameraGuard': {
                'message': 'Перевірено о 12:00 (симуляція)',
                'report': [
                    {'name': 'Прошивка', 'ok': True, 'text': '2.6.03.01'},
                    {'name': 'Вільне місце', 'ok': True, 'text': '2 МБ'},
                    {'name': 'Відео-сервіс', 'ok': True, 'text': 'працює'},
                    {'name': 'Сторож камери', 'ok': True, 'text': 'працює'},
                    {'name': 'Пам’ять камери', 'ok': True, 'text': 'без помилок'},
                    {'name': 'Температура', 'ok': not hot, 'text': '92 °C' if hot else '58 °C'},
                ],
            },
            'cameraFeatures': {
                'features': {
                    'health': {'videoService': True, 'tempC': 92 if hot else 58},
                    'usb': {
                        'supported': True,
                        'device': 'AV2USB (тепловізор)',
                        'thermal': True,
                        'enabled': True,
                        'controls': ['bitrate', 'size', 'fps', 'gopSize'],
                        'modes': [
                            {'size': '352x288', 'fps': 25},
                            {'size': '640x480', 'fps': 25},
                            {'size': '720x576', 'fps': 25},
                        ],
                    },
                },
                'healthText': 'ПЕРЕГРІВ · чип 92 °C — дайте камері охолонути'
                if hot
                else 'відеосервіс працює · чип 58 °C · навантаження 0,4',
                'usbText': 'AV2USB (тепловізор): камера кодує, потік на бічній панелі · режими карти захоплення: '
                '352x288 25 к/с, 640x480 25 к/с, 720x576 25 к/с · станція змінює: бітрейт, розмір, кадри, повний кадр',
            },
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
            'videoPresets': {'label': 'Авто'},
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
            'dvr': {
                'recording': rec,
                'canStart': not self._has('disk'),
                'elapsedText': _mmss(self._clock() - self._rec_at) if rec else '',
                'freeSpaceText': 'вільно 0,4 ГБ' if self._has('disk') else 'вільно 48,2 ГБ',
                'lowSpace': self._has('disk'),
                'composed': False,
                'status': '',
                'statusLevel': '',
            },
            'broadcast': {
                'destinationSet': True,
                'destinationMasked': 'rtmp://a.rtmp.youtube.com/live2/•••',
                'protocol': 'rtmp',
                'needsFrames': False,
                'contentLabel': 'відео з OSD',
                'active': live,
                'streaming': live,
                'canStart': True,
                'status': 'Трансляція йде (симуляція: нічого не надсилається).' if live else '',
                'statusLevel': 'ok' if live else '',
                'elapsedText': _mmss(self._clock() - self._live_at) if live else '',
                'bitrateText': '2,5 Мбіт/с',
            },
        }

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
        return any(self._has(k) for k in ('loss', 'latency', 'weak', 'obstruction'))

    @Property('QVariantList', notify=changed)
    def linkHistory(self):
        return list(self._history)

    @Property(str, notify=changed)
    def starlinkText(self):
        if self._has('dropout'):
            return ''  # the dish is reached through the camera: starlinkDish says «не відповідає» by itself
        if self._has('dishUpdate'):
            return 'оновлюється'
        return 'перешкода в небі' if self._has('obstruction') else 'на зв’язку'

    @Property(str, notify=changed)
    def alertText(self):
        return ' · '.join(ALERTS[k] for k in self._on)

    @Property('QVariantMap', notify=changed)
    def audio(self):
        return dict(self._audio)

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
