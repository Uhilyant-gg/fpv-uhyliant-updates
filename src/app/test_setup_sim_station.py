"""«Польотний екран з симуляцією», group «Станція» and the parts shown only (REC, LIVE, presets, Кам 2, sound):
every place reads the same simulated value through the station's own code, so they all agree."""

from PySide6.QtCore import QCoreApplication, QObject, QSettings, Signal

import camera_guard as cg
import dvr
import simulation
from backend import Station
from broadcast_runtime import CONTENT_LABELS, TEXT, BroadcastRuntime
from broadcast_encoder import QUALITY_BITRATES
from broadcast_bitrate import mbit_text
from camera_features import CameraFeaturesRuntime
from dvr_runtime import DvrRuntime
from flight_alerts_runtime import FlightAlertsRuntime
from setup_sim import SIM_FREE_LOW_BYTES, SetupSimRuntime
from simulation import NOT_SIMULATED, Simulated
from video_presets import VideoPresetStore, VideoPresetsRuntime

app = QCoreApplication.instance() or QCoreApplication([])


class Settings:
    def __init__(self):
        self.values = {}
        self.sync_status = QSettings.NoError

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value

    def remove(self, key):
        self.values.pop(key, None)

    def sync(self):
        pass

    def status(self):
        return self.sync_status


class Telemetry(Simulated, QObject):
    """The telemetry router's part that matters here: the simulated telemetry while simulating."""

    changed = Signal()

    @property
    def telemetry(self):
        v = self.simulated('telemetry')
        return {} if v is NOT_SIMULATED else v


class Devices(QObject):
    changed = Signal()
    activeId = ''


class Connections:
    def control_host(self, device_id):
        return '10.0.0.5'


def no_shell(host):
    raise AssertionError('the simulation never reaches a camera')


def station_parts(tmp_path):
    now = [0.0]
    sim = SetupSimRuntime(clock=lambda: now[0])
    presets = VideoPresetsRuntime(
        VideoPresetStore(tmp_path / 'p.json'), Devices(), None, lambda h, lines: {'state': 'applied'}, run_async=False
    )
    sim.set_presets(presets.sim_choice)
    parts = {
        'telemetry': Telemetry(),
        'dvr': DvrRuntime(settings=Settings(), default_folder=str(tmp_path)),
        'cameraFeatures': CameraFeaturesRuntime(Devices(), Connections(), no_shell, run_async=False),
        'cameraGuard': cg.CameraGuard(Devices(), Connections(), no_shell, armed=lambda: True, run_async=False),
        'broadcast': BroadcastRuntime(settings=Settings(), encoder_available=True),
        'videoPresets': presets,
    }
    simulation.wire(sim, parts)
    alerts = FlightAlertsRuntime(parts['telemetry'], Station(Settings()))
    alerts.attach(dvr=parts['dvr'], camera=parts['cameraFeatures'])
    return sim, now, parts, alerts


def codes(alerts):
    return {a['code']: a for a in alerts.alerts}


def test_little_disk_space_says_the_same_everywhere(tmp_path):
    sim, now, parts, alerts = station_parts(tmp_path)
    rec = parts['dvr']
    sim.start()
    assert not rec.lowSpace and rec.freeSpaceText == 'вільно 48 ГБ' and 'disk-low' not in codes(alerts)
    sim.toggleScenario('disk')
    assert rec.lowSpace and rec.freeSpaceText == dvr.format_free_space(SIM_FREE_LOW_BYTES) == 'вільно 1,2 ГБ'
    # The warning names the very free space the REC hint and «Обладнання» show.
    assert codes(alerts)['disk-low']['text'] == 'Мало місця для запису: ' + rec.freeSpaceText
    assert rec.canStart, 'as on a real disk with 1,2 ГБ: recording still starts, the warning stays'
    # A recording for show runs and eats the space at the main stream's rate.
    sim.toggleRecording()
    now[0] += 120
    sim._tick()
    assert rec.recording and rec.elapsedText == '02:00' and not rec.canStart
    assert sim._free_bytes() < SIM_FREE_LOW_BYTES and rec.freeSpaceText == dvr.format_free_space(sim._free_bytes())
    assert codes(alerts)['disk-low']['text'] == 'Мало місця для запису: ' + rec.freeSpaceText
    sim.toggleScenario('disk')
    assert not rec.lowSpace and 'disk-low' not in codes(alerts)
    sim.stop()
    assert not rec.simulating and not rec.recording, 'back to the real recorder'


def test_a_hot_camera_shows_one_temperature_everywhere(tmp_path):
    sim, now, parts, alerts = station_parts(tmp_path)
    features, guard = parts['cameraFeatures'], parts['cameraGuard']
    sim.start()
    assert features.features['health']['tempC'] == 58 and 'camera-hot' not in codes(alerts)
    assert sim.values('linkDoctor')['code'] == 'ok' and not sim.linkWarning
    sim.toggleScenario('disk')
    sim.toggleScenario('hot')
    temp = features.features['health']['tempC']
    assert temp >= 90
    # «Обладнання» → «Стан камери», its camera check, the warning on the video and «Зв’язок» agree.
    assert f'чип {temp} °C' in features.healthText
    report = {line['name']: line for line in guard.report}
    assert report['Температура'] == {'name': 'Температура', 'ok': False, 'text': f'{temp} °C'}
    assert guard.reportText.startswith('⚠') and f'{temp} °C' in guard.reportText
    hot = codes(alerts)['camera-hot']
    assert hot['level'] == 'critical' and hot['text'] == f'Камера перегріта: {temp} °C'
    assert 'disk-low' in codes(alerts), 'scenarios combine'
    doctor = sim.values('linkDoctor')
    assert doctor['code'] == 'camera-health' and doctor['level'] == 'warning' and f'{temp} °C' in doctor['text']
    assert sim.linkWarning, 'as with a real camera: its warning turns the link amber'
    # A link problem is said first, as link_doctor does.
    sim.toggleScenario('dropout')
    assert sim.values('linkDoctor')['code'] == 'camera-unreachable'
    sim.toggleScenario('dropout')
    # The check button shows the simulated check; nothing reaches a camera (no_shell would fail).
    guard.check()
    assert not guard.busy and guard.report == sim.values('cameraGuard')['report']
    assert guard._armed_now() is None, 'a real camera is never told a simulated arm state'
    sim.toggleScenario('hot')
    assert 'camera-hot' not in codes(alerts) and features.features['health']['tempC'] == 58
    sim.stop()
    assert guard._armed_now() is True and features.features == {}


def test_the_presets_kam2_and_the_camera_facts_follow_the_chosen_preset(tmp_path):
    sim, now, parts, alerts = station_parts(tmp_path)
    presets = parts['videoPresets']
    sim.start()
    assert presets.label.startswith('Авто · ') and presets.label.endswith(' к/с'), presets.label
    assert presets.chooseFor(0, '7')
    sim._tick()
    c0 = presets.sim_choice(0)
    facts = sim.values('connections')['cameraFacts']['']
    assert facts['video']['fps'] == c0['fps'] and facts['video']['bitrateKbps'] == c0['kbps']
    assert presets.label.startswith('7 · ' + c0['name'])
    assert sim.values('linkMonitor')['fps'] == c0['fps']
    # Кам 2 (the thermal camera on the USB card) in its window: its own preset.
    assert presets.chooseFor(2, '4')
    sim._tick()
    c2 = presets.sim_choice(2)
    assert sim.streams['2'] == {'fps': c2['fps'], 'kbps': c2['kbps']}
    sim.toggleScenario('loss')
    assert 0 < sim.streams['2']['kbps'] < c2['kbps'], 'the link scenarios reach every stream'
    sim.toggleScenario('dropout')
    assert sim.streams['2'] == {'fps': 0, 'kbps': 0}
    sim.stop()
    assert sim.streams == {}


def test_live_and_sound_are_only_shown_and_say_the_stations_words(tmp_path):
    sim, now, parts, alerts = station_parts(tmp_path)
    live = parts['broadcast']
    sim.start()
    sim.toggleBroadcast()
    now[0] += 5
    sim._tick()
    assert live.streaming and live.elapsedText == '00:05'
    # What goes on air and at what bitrate are the pilot's own settings, the same in «Трансляція».
    assert live.contentLabel == CONTENT_LABELS[live.options['content']]
    assert live.bitrateText == mbit_text(QUALITY_BITRATES[live.options['quality']])
    sim.toggleScenario('dropout')
    assert live.streaming and live.status.startswith(TEXT['video-lost'])
    sim.toggleScenario('dropout')
    # The sound line of «Обладнання» follows the sound panel's simulated controls.
    assert sim.audioPlaying and sim.audioText.startswith('звук грає')
    sim.setAudio('muted', True)
    assert not sim.audioPlaying and sim.audioText == 'звук вимкнено на станції'
    sim.setAudio('mic', False)
    assert sim.audioText == 'мікрофон камери вимкнено'
    sim.stop()
    assert not live.streaming and not sim.audioPlaying
