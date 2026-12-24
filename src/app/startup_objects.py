"""The station's start, part 1: the core runtimes (station, devices, account, group, video, firmware, copies,
telemetry, updater, diagnostics, controller, alerts, recording, broadcast).

The start used to be one long function in main.py; each part is a piece of it, in the same order. The names a part
makes stay visible to the next parts through ``rt`` (``publish``), as they were in the one function.
"""

import low_latency_player  # noqa: F401 - registers LowLatencyPlayer for QML (import Uhyliant.Video)
from app_paths import ACCOUNT_DATA, PERSONAL_DATA
from automatic_backup import AutomaticBackup
from backend import Station
from camera_credentials import CameraCredentials
from camera_preset_executor import CameraPresetExecutor
from camera_presets import CameraPresets
from controller_discovery import default_source as default_controller_source
from controller_onboarding import ControllerOnboarding
from controller_profile_store import JsonControllerProfileStore
from controller_runtime import ControllerRuntime
from devices_routeaware import Devices
from diagnostic_events import DiagnosticEvents
from diagnostics_runtime import DiagnosticsRuntime
from display_runtime import DisplayRuntime
from dvr_runtime import DvrRuntime
from firmware_download import FirmwareDownload
from flight_alerts_runtime import FlightAlertsRuntime
from link_diagnostics import LinkDiagnostics
from link_monitor import LinkMonitor
from pairing import JsonMetadataStore, PairingRegistry
from settings_presets import PresetStore
from station_backup import StationBackup
from stream_workspace import StreamWorkspace
from telemetry_provider import CrsfProvider, MavlinkProvider, MspProvider, TelemetryRouter
from timeline_runtime import TimelineRuntime
from updater_engine import Updater
from vehicle import VehicleRuntime
from version import DEV_STATION, VERSION
from video import VideoWorkspaceRuntime
from windows_secret_store import WindowsCredentialSecretStore


def build(rt):
    DATA, app, crsf, crsf_serial, e, harness, m, msp, msp_serial, x = (
        rt.DATA,
        rt.app,
        rt.crsf,
        rt.crsf_serial,
        rt.e,
        rt.harness,
        rt.m,
        rt.msp,
        rt.msp_serial,
        rt.x,
    )
    from ui_preferences import UiPreferences

    ui_preferences = UiPreferences(DATA / 'ui-preferences.json')
    s = Station()
    from osd_presets import OsdPresetsRuntime

    d = Devices()
    # The station always starts on the home screen (owner's camera, 2026-12-08): a camera left active opened the flight
    # screen at start with no video receiver started («Відео немає, дані польотника є») and past «Підготовка» /
    # «Оновити». The flight screen opens only through «▶ Політ» / «Почати політ» (Main.qml connectDevice).
    d.clearActive()
    osd_presets = OsdPresetsRuntime(s, PERSONAL_DATA / 'osd-presets.json', d)
    from account import AccountRuntime
    from changelog import Changelog

    account = AccountRuntime(
        None,
        d,
        wizard=not x.first_run_acceptance_smoke,
        vault=WindowsCredentialSecretStore(),
    )
    changelog = Changelog()
    from setup_screen import SetupScreen

    setup_screen = SetupScreen()
    from group_runtime import GroupRuntime

    group = GroupRuntime(
        account,
        ACCOUNT_DATA / 'group-server.json',
        serve=not x.first_run_acceptance_smoke,
        vault=WindowsCredentialSecretStore(),
    )
    harness.mark('restore', detail={'savedDevices': d.count})
    video = VideoWorkspaceRuntime(d)
    v = video.primary
    secondary = video.secondary
    streams = StreamWorkspace(d)
    acquisition = FirmwareDownload(DATA / 'firmware-cache')
    acquisition.prefetch()  # the pinned Uhiles image is ready before it is asked for (also after a station update)
    from camera_flash import CameraFlash

    # Flashing a camera without the network: a USB-UART adapter or a CH341A programmer (owner, 2026-12-04).
    from flash_mark import FlashRegistry

    # Only cameras flashed from scratch by this station (or its group) are prepared (owner, 2026-12-05).
    flash_marks = FlashRegistry(
        WindowsCredentialSecretStore(), ACCOUNT_DATA / 'flash-marks.json', group_id=lambda: group._main_network()
    )
    group.flash_marks = flash_marks
    # Our camera firmware Uhiles (own_firmware), the only one the station puts on a camera (owner, 2026-12-08):
    # the station's SSH key (Uhiles takes keys only).
    from station_ssh_key import StationSshKey

    station_ssh = StationSshKey(WindowsCredentialSecretStore())
    group.ssh_key = station_ssh  # published to the group's server: who may log in to the group's cameras (audit №5)
    from station_ssh_key import PC_KEY_NAME

    # this PC's own key: a camera with station lists knows this station by it (never synced, never in a file)
    group.pc_key = StationSshKey(WindowsCredentialSecretStore(), PC_KEY_NAME)
    camera_flash = CameraFlash(acquisition, DATA / 'camera-backups', marks=flash_marks, ssh_key=station_ssh)
    credentials = CameraCredentials()
    presets = CameraPresets(d)
    presetexec = CameraPresetExecutor(presets)
    links = LinkDiagnostics()
    automatic = AutomaticBackup(ACCOUNT_DATA / 'automatic-backups', WindowsCredentialSecretStore(), d, s)
    preset_store = PresetStore(ACCOUNT_DATA / 'presets.json')
    backup = StationBackup(
        d, automatic, station=s, presets=preset_store, server_dir=ACCOUNT_DATA, personal_dir=PERSONAL_DATA
    )
    from data_transfer import DataTransfer

    transfer = DataTransfer(backup, account, d, preset_store, ACCOUNT_DATA, PERSONAL_DATA)
    pairing = PairingRegistry(metadata_store=JsonMetadataStore(ACCOUNT_DATA / 'pairing-trust.json'))
    telemetry = TelemetryRouter([MavlinkProvider(m), MspProvider(msp), CrsfProvider(crsf)])
    vehicle = VehicleRuntime(telemetry, v)

    def update_guard():
        # An automatic copy of the station's data before an update.
        ok, why = s.canInstallUpdate()
        if ok and not transfer.before_update():
            return False, 'Не вдалося зробити копію даних станції перед оновленням. Перевірте місце на диску.'
        return ok, why

    import app_paths as _paths

    u = Updater(
        x.install_root,
        update_guard,
        # The dev copy never checks, downloads or installs updates: the shared folder is the installed one's.
        network=not x.first_run_acceptance_smoke and not DEV_STATION,
        settings=_paths.settings(_paths.MAIN),  # the station-wide «must update» stays known offline
    )
    diag_events = DiagnosticEvents()
    timeline = TimelineRuntime()
    diag = DiagnosticsRuntime(VERSION, d, links, telemetry, u, diag_events, ACCOUNT_DATA, video)
    app._runtime_refs = (
        e,
        s,
        d,
        video,
        v,
        secondary,
        streams,
        acquisition,
        camera_flash,
        credentials,
        presets,
        presetexec,
        links,
        backup,
        pairing,
        telemetry,
        vehicle,
        u,
        diag_events,
        timeline,
        diag,
        m,
        msp,
        crsf,
        msp_serial,
        crsf_serial,
    )
    harness.mark('application-objects-complete')
    d.streamsChanged.connect(streams.autoSelect)
    streams.autoSelect()
    pairing.reconcile()
    display_runtime = DisplayRuntime(app)
    controller_source = default_controller_source()
    controller_profiles = JsonControllerProfileStore(PERSONAL_DATA / 'controller-profiles.json')
    controller = ControllerRuntime(ControllerOnboarding(controller_source, controller_profiles))
    from controller_actions import ControllerActions

    def controller_sticks(controller_id):
        # The stick channels of the connected radio, so a switch is never assigned to a stick.
        record = controller_profiles.load().get(controller_id) or {}
        return (record.get('profile') or {}).get('mapping') or {}

    controller_actions = ControllerActions(
        controller_source, PERSONAL_DATA / 'controller-actions.json', sticks=controller_sticks
    )
    app._runtime_refs = app._runtime_refs + (display_runtime, controller, controller_actions)
    # The flight controller's own battery warnings become the station's thresholds (unless the pilot typed his own).
    telemetry.changed.connect(lambda: s.noteFcTelemetry(telemetry.telemetry or {}))
    # Its ARM / flight-mode switches: the «Пульт» never puts a station action on them.
    telemetry.changed.connect(lambda: controller_actions.noteFcTelemetry(telemetry.telemetry or {}))
    flight_alerts = FlightAlertsRuntime(telemetry, s)
    dvr_runtime = DvrRuntime()
    # A record left in parts (a crash or a power cut in flight, a join that was interrupted) becomes one file by itself,
    # a moment after the start so the start is not slowed.
    from PySide6.QtCore import QTimer

    QTimer.singleShot(8000, dvr_runtime.joinLeftovers)
    from broadcast_runtime import BroadcastRuntime

    # The broadcast address may carry a password or a stream key: it lives in Credential Manager.
    broadcast = BroadcastRuntime(vault=WindowsCredentialSecretStore())
    link_monitor = LinkMonitor()
    publish(rt, locals())


def publish(rt, names):
    """The names a part made, for the next parts (as one function's locals were)."""
    for name, value in names.items():
        if name != 'rt':
            setattr(rt, name, value)
