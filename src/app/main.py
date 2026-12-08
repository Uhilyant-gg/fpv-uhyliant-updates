import argparse, json, os, sys, time, traceback
from pathlib import Path

PROCESS_STARTED_AT = time.monotonic()
# FFmpeg in Qt Multimedia opens only whitelisted protocols. Video pushed by the camera
# ("Static IP") arrives as RTP over UDP described by a local SDP file.
os.environ.setdefault('QT_FFMPEG_PROTOCOL_WHITELIST', 'file,crypto,data,rtsp,rtp,udp,tcp')
from version import VERSION, WINDOW_TITLE

DATA = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'FPV-Uhyliant'
# Files of the active account; the station's own files (DATA) stay where they were.
from app_paths import ACCOUNT_DATA, PERSONAL_DATA  # noqa: E402


def write_json_atomic(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(payload), encoding='utf-8')
    os.replace(tmp, path)


def apply_restored_settings(server_dir, personal_dir, apply=None):
    """Settings files of a restored copy are put in place; a failure is logged, never stops the start."""
    if apply is None:
        from station_backup import apply_pending as apply
    try:
        return apply(server_dir, personal_dir)
    except Exception:
        print('restored settings not applied:\n' + traceback.format_exc(), file=sys.stderr, flush=True)
        return 0


def broadcast_video_available(player_state, link_lost):
    """Pushed UDP video keeps the player «playing» when packets stop: the link monitor says it is lost."""
    return str(player_state) == 'playing' and not link_lost


def signal_ok(t):
    if t:
        write_json_atomic(DATA / 'startup-ok.json', {'status': 'ok', 'token': t, 'version': VERSION})


def signal_smoke(path):
    write_json_atomic(
        Path(path), {'status': 'ok', 'version': VERSION, 'pid': os.getpid(), 'timestamp': int(time.time())}
    )


def log_startup():
    DATA.mkdir(parents=True, exist_ok=True)
    try:
        (DATA / 'startup.log').write_text(traceback.format_exc(), encoding='utf-8')
    except Exception:
        pass


def compile_qml_smoke(here):
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    import low_latency_player  # noqa: F401 - Main.qml imports Uhyliant.Video

    engine = QQmlEngine()
    errors = []
    for path in sorted(here.glob('*.qml')):
        component = QQmlComponent(engine)
        component.loadUrl(path.as_uri())
        if component.isError():
            errors.extend(f'{path.name}: {error.toString()}' for error in component.errors())
    if errors:
        raise RuntimeError('QML smoke compile failed:\n' + '\n'.join(errors))


def main():
    a = argparse.ArgumentParser(add_help=False)
    a.add_argument('--self-test', action='store_true')
    a.add_argument('--mavlink-self-test', action='store_true')
    a.add_argument('--smoke-test', action='store_true')
    a.add_argument('--smoke-marker')
    a.add_argument('--install-root')
    a.add_argument('--startup-token')
    a.add_argument('--startup-diagnostics', action='store_true')
    a.add_argument('--startup-marker')
    a.add_argument('--acceptance-report', action='store_true')
    a.add_argument('--first-run-acceptance-smoke', action='store_true')
    x, _ = a.parse_known_args()
    here = Path(__file__).resolve().parent
    from startup_harness import StartupHarness, default_path, read_startup_acceptance, run_import_probes, run_qt_probe

    harness = StartupHarness(x.startup_marker or default_path(DATA), VERSION, PROCESS_STARTED_AT)
    if x.acceptance_report:
        report = read_startup_acceptance(harness.path)
        print(json.dumps(report, ensure_ascii=False, separators=(',', ':')))
        return 0 if report['status'] == 'accepted' else 1
    harness.mark('main-entry')
    harness.mark('launch', detail={'phase': 'process-started'})
    if x.self_test:
        harness.mark('self-test')
        print(json.dumps({'status': 'ok', 'version': VERSION}))
        return 0
    if x.startup_diagnostics:
        try:
            run_import_probes(harness)
            return run_qt_probe(harness, sys.argv)
        except BaseException as exc:
            harness.failed('startup-diagnostics', exc)
            raise
    if x.smoke_test:
        harness.mark('smoke-qtcore-begin')
        from PySide6.QtCore import QCoreApplication

        harness.mark('smoke-qtcore-complete')
        app = QCoreApplication(sys.argv)
        compile_qml_smoke(here)
        signal_smoke(x.smoke_marker or str(DATA / 'smoke-test-ok.json'))
        harness.mark('smoke-complete')
        return 0
    harness.mark('qt-imports-begin')
    from PySide6.QtCore import QUrl, QTimer
    from PySide6.QtGui import QFont, QGuiApplication, QIcon, QWindow
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle

    harness.mark('qt-imports-complete')
    harness.mark('application-imports-begin')
    from backend import Station, HomeDashboard
    from devices_routeaware import Devices
    from updater_engine import Updater
    from video import VideoWorkspaceRuntime
    import low_latency_player  # noqa: F401 - registers LowLatencyPlayer for QML (import Uhyliant.Video)
    from stream_workspace import StreamWorkspace
    from firmware_center import FirmwareCenter
    from firmware_executor import FirmwareExecutor
    from firmware_update_session import FirmwareUpdateSession
    from openipc_firmware_acquisition import OpenIPCFirmwareAcquisition
    from camera_credentials import CameraCredentials
    from camera_presets import CameraPresets
    from camera_preset_executor import CameraPresetExecutor
    from link_diagnostics import LinkDiagnostics
    from diagnostic_events import DiagnosticEvents
    from timeline_runtime import TimelineRuntime
    from display_runtime import DisplayRuntime
    from diagnostics_runtime import DiagnosticsRuntime
    from hardware_e2e_runtime import HardwareE2ERuntime
    from station_backup import StationBackup
    from automatic_backup import AutomaticBackup
    from windows_secret_store import WindowsCredentialSecretStore
    from pairing import JsonMetadataStore, PairingRegistry
    from mavlink_runtime import MavlinkRuntime
    from msp_runtime import MspRuntime
    from crsf_runtime import CrsfRuntime
    from serial_telemetry import MspSerialTransport, CrsfSerialTransport
    from telemetry_provider import CrsfProvider, MavlinkProvider, MspProvider, TelemetryRouter
    from vehicle import VehicleRuntime
    from controller_discovery import default_source as default_controller_source
    from controller_onboarding import ControllerOnboarding
    from controller_profile_store import JsonControllerProfileStore
    from controller_runtime import ControllerRuntime
    from flight_alerts_runtime import FlightAlertsRuntime
    from dvr_runtime import DvrRuntime
    from link_monitor import LinkMonitor
    from link_doctor import LinkDoctor
    import video_presets
    from rtp_relay import RtpRelay
    from connection_profiles import ConnectionStore
    from connections_runtime import ConnectionsRuntime
    import push_video
    from zerotier_local import ZeroTierLocal
    import camera_setup
    import camera_inspect
    from settings_presets import PresetStore

    harness.mark('application-imports-complete')
    DATA.mkdir(parents=True, exist_ok=True)
    qtlog = DATA / 'qt-startup.log'

    def qt_message(kind, context, message):
        line = f'{time.strftime("%Y-%m-%d %H:%M:%S")} {int(kind)} {message}'
        try:
            with qtlog.open('a', encoding='utf-8') as f:
                f.write(line + '\n')
        except Exception:
            pass
        print(line, file=sys.stderr, flush=True)

    harness.mark('qgui-application-begin')
    if sys.platform == 'win32':
        # The station's own name for the Windows taskbar: without it the taskbar shows a plain window
        # icon instead of the program's.
        try:
            import ctypes

            from windows_icon import APP_ID

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except (AttributeError, OSError):
            pass
    app = QGuiApplication(sys.argv)
    app.setFont(QFont('Segoe UI'))
    app.setApplicationName('FPV-Uhyliant')
    app.setApplicationVersion(VERSION)
    # One station per Windows user (owner's PC, 2026-12-07: two ran at once and both logged into the camera while one
    # flashed it): a second start brings the running window to the front and quits.
    from single_instance import SingleInstance

    one_station = SingleInstance(DATA)
    if not one_station.acquire():
        harness.mark('already-running')
        signal_ok(x.startup_token)  # the launcher's start check: the station runs (the earlier one)
        return 0
    # Crash reports in DATA/crash-reports, read by the developer on the pilot's PC (no button, no window).
    import crash_report

    crashes = crash_report.install(app, DATA / 'crash-reports', VERSION)
    harness.mark('qgui-application-complete')
    harness.mark('protocol-runtimes-begin')
    m = MavlinkRuntime(auto_start=False)
    msp = MspRuntime()
    crsf = CrsfRuntime()
    msp_serial = MspSerialTransport(msp)
    crsf_serial = CrsfSerialTransport(crsf)
    harness.mark('protocol-runtimes-complete')
    if x.mavlink_self_test:
        QTimer.singleShot(0, m.start)
        QTimer.singleShot(350, app.quit)
        rc = app.exec()
        crashes.finish()
        m.shutdown()
        msp_serial.stop()
        crsf_serial.stop()
        print(json.dumps({'status': 'ok', 'backend': 'mavlink', 'telemetry': 'not simulated'}))
        return rc
    # The window and taskbar icon: the .ico, else the logo picture (never Windows' plain window icon).
    for icon in (here / 'fpv-uhyliant.ico', here / 'fpv-uhyliant.png'):
        if icon.exists():
            app.setWindowIcon(QIcon(str(icon)))
            break
    harness.mark('application-objects-begin')
    QQuickStyle.setStyle('Basic')
    e = QQmlApplicationEngine()
    from ui_preferences import UiPreferences

    # Settings files of a restored copy are put in place before anything reads them.
    apply_restored_settings(ACCOUNT_DATA, PERSONAL_DATA)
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

    zerotier_local_service = ZeroTierLocal()
    account = AccountRuntime(
        None,
        d,
        legacy_path=ACCOUNT_DATA / 'account.json',
        wizard=not x.first_run_acceptance_smoke,
        vault=WindowsCredentialSecretStore(),
    )
    changelog = Changelog()
    from zerotier_setup import ZeroTierSetup

    zerotier_setup = ZeroTierSetup()
    from setup_screen import SetupScreen

    setup_screen = SetupScreen()
    from group_runtime import GroupRuntime

    group = GroupRuntime(
        account,
        zerotier_local_service,
        ACCOUNT_DATA / 'group-server.json',
        serve=not x.first_run_acceptance_smoke,
        vault=WindowsCredentialSecretStore(),
        zerotier_setup=zerotier_setup,
    )
    harness.mark('restore', detail={'savedDevices': d.count})
    home = HomeDashboard(d)
    video = VideoWorkspaceRuntime(d)
    v = video.primary
    secondary = video.secondary
    streams = StreamWorkspace(d)
    fw = FirmwareCenter(d)
    acquisition = OpenIPCFirmwareAcquisition(fw, DATA / 'firmware-cache')
    from camera_flash import CameraFlash

    # Flashing a camera without the network: a USB-UART adapter or a CH341A programmer (owner, 2026-12-04).
    from flash_mark import FlashRegistry

    # Only cameras flashed from scratch by this station (or its group) are prepared (owner, 2026-12-05).
    flash_marks = FlashRegistry(
        WindowsCredentialSecretStore(), ACCOUNT_DATA / 'flash-marks.json', group_id=lambda: group._main_network()
    )
    group.flash_marks = flash_marks
    camera_flash = CameraFlash(acquisition, DATA / 'camera-backups', marks=flash_marks)
    fwexec = FirmwareExecutor(fw)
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
        network=not x.first_run_acceptance_smoke,
        settings=_paths.settings(_paths.MAIN),  # the station-wide «must update» stays known offline
    )
    diag_events = DiagnosticEvents()
    timeline = TimelineRuntime()
    fwsession = FirmwareUpdateSession(fwexec, d, events=diag_events)
    diag = DiagnosticsRuntime(VERSION, d, links, telemetry, u, diag_events, ACCOUNT_DATA, video)
    hardware_e2e = HardwareE2ERuntime(d, diag, credentials, fw, fwsession)
    app._runtime_refs = (
        e,
        s,
        d,
        home,
        video,
        v,
        secondary,
        streams,
        fw,
        acquisition,
        camera_flash,
        fwexec,
        fwsession,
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
        hardware_e2e,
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
    home.setController(controller)
    flight_alerts = FlightAlertsRuntime(telemetry, s)
    dvr_runtime = DvrRuntime()
    from broadcast_runtime import BroadcastRuntime

    # The broadcast address may carry a password or a stream key: it lives in Credential Manager.
    broadcast = BroadcastRuntime(vault=WindowsCredentialSecretStore())
    link_monitor = LinkMonitor()

    def station_logins():
        # The station's old logins: the typed one, then the factory password.
        return [(credentials.username or 'root', credentials.secret())] + list(camera_setup.DEFAULT_CREDENTIALS)

    def logins_for(host):
        # SSH: the camera's own password only once it has one (camera_passwords), else the station's old logins.
        return camera_passwords.logins(host)

    def http_logins_for(host):
        # The camera's web API: its own password first, the old ones after.
        return camera_passwords.http_logins(host)

    def configure_camera(host, address, port):
        return camera_setup.configure_push(
            host,
            address,
            port,
            logins_for(host),
            lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
        )

    inspector = camera_inspect.InspectorPool(
        logins_for,
        lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
    )

    # The group's WireGuard hub on this PC (wireguard_hub): cameras with our own firmware fly over the internet
    # through it (no ZeroTier on our image, owner 2026-12-06 10Б). A member station joins the server PC's hub.
    import group_server as _group_server
    from wireguard_hub import WireGuardHub

    wireguard_hub = WireGuardHub(
        peers_path=ACCOUNT_DATA / 'wireguard-peers.json',
        member=lambda: group.role == 'member',
        timer=not x.first_run_acceptance_smoke,
        server=group,
        vault=WindowsCredentialSecretStore(),  # the rendezvous' write token (meet.py)
    )
    _group_server.WIREGUARD_REMOVE = wireguard_hub.remove
    _group_server.WIREGUARD_HUB = wireguard_hub
    # A WireGuard group (owner, 2026-12-07): the group's server is this hub, its members' stations its clients.
    group.wireguard_hub = wireguard_hub
    wireguard_hub.changed.connect(group.changed)
    account.this_hub_key = wireguard_hub.own_key

    connections = ConnectionsRuntime(
        d,
        ConnectionStore(ACCOUNT_DATA / 'connections.json'),
        camera_setup=configure_camera,
        camera_inspect=inspector.inspect,
        camera_inspect_close=inspector.close_all,
        zerotier=zerotier_local_service,
        listen=not x.first_run_acceptance_smoke,
        sdp_folder=ACCOUNT_DATA / 'push-video',
        relay=RtpRelay,
        # «Адреса станції» follows the PC's own address (owner, 2026-12-05, ★2).
        address_watch=None if x.first_run_acceptance_smoke else (push_video.lan_address, push_video.public_ip_https),
        wireguard=wireguard_hub,
    )
    # This PC changed network (seen within 2 s): «Адреса станції» and our cameras' video target follow at once.
    wireguard_hub.networkChanged.connect(connections.pcNetworkChanged)

    def join_camera_network(device_id, network):
        # The group's network for a camera, through the station's own network only.
        host = connections.control_host(device_id)
        if not host:
            return {}
        return camera_setup.join_zerotier(
            host,
            network,
            logins_for(host),
            lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
        )

    group.attach(d, connections, join_camera_network)
    from camera_passwords import CameraPasswords

    def camera_in_group(_device_id=''):
        return bool(group._main_network())

    def password_changed(_device_id):
        # A new camera password exists only on this PC: an encrypted copy is made by itself (data_transfer).
        transfer.passwords_changed()

    camera_passwords = CameraPasswords(
        WindowsCredentialSecretStore(),
        d,
        connections,
        lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
        fallback=station_logins,
        on_change=password_changed,
        # In a group: the group's one password, from the group server (owner, 2026-12-06: «Б»).
        group_network=lambda: group._main_network() or '',
    )
    group.camera_passwords = camera_passwords

    def own_camera_password(password):
        # The owner's own camera password becomes the group's too when this station runs the group's server.
        import threading

        threading.Thread(target=group.set_camera_password, args=(password,), daemon=True).start()

    camera_passwords.on_own = own_camera_password
    # A member of a group cannot set it: the group's server keeps the group's one password.
    camera_passwords.may_set_own = lambda: not (group._main_network() and group._account.mode == 'member')
    # Our own camera firmware (own_firmware): the station's SSH key (cameras with ours take keys only). Which firmware
    # a camera gets is asked in «Додавання камери» every time (owner, 2026-12-07).
    from station_ssh_key import StationSshKey

    station_ssh = StationSshKey(WindowsCredentialSecretStore())
    camera_passwords.ssh_key = station_ssh
    import route_discovery as _rd

    def read_ours(host):
        # The search and «Вказати IP» recognise our «Uhiles» (only SSH, the station's key): a read-only login.
        key = station_ssh.login()
        if not key:
            return None
        answer = camera_setup.with_camera(
            host,
            [('root', key)],
            lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
            lambda session: {'state': 'done', 'text': session.run(_rd.OURS_COMMAND)[1]},
        )
        return answer.get('text') if answer.get('state') == 'done' else None

    _rd.OURS_PROBE = read_ours
    backup.camera_secrets = camera_passwords
    from camera_prepare import CameraPreparation
    from camera_reflash import CameraReflash
    import route_discovery
    import virtual_camera_link

    def forget_camera_key(host):
        return camera_setup.forget_host(ACCOUNT_DATA / 'camera_known_hosts', host)

    # «Прошити цією станцією» over the network: the whole firmware, old settings wiped (owner, 2026-12-05).
    camera_reflash = CameraReflash(
        d,
        camera_passwords,
        lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
        acquisition,
        flash_marks,
        forget_host=forget_camera_key,
        armed=lambda: (telemetry.telemetry or {}).get('armed'),
        host_for=connections.control_host,
        prepare_again=lambda device_id: camera_prepare.again(device_id),
        # The virtual camera's own test firmware, for it only (tools/virtual_camera/firmware.py).
        test_package=lambda host, ours=False: virtual_camera_link.test_package(
            host, DATA / 'firmware-cache', ours=ours
        ),
        ssh_key=station_ssh,
    )

    # «Підготовка камери» right after flashing: own password, agent, guard, then on the home screen by itself.
    camera_prepare = CameraPreparation(
        d,
        camera_passwords,
        lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
        armed=lambda: (telemetry.telemetry or {}).get('armed'),
        group_active=camera_in_group,
        host_for=connections.control_host,
        timer=not x.first_run_acceptance_smoke,
        marks=flash_marks,
        forget_host=forget_camera_key,
        busy=camera_reflash.busy,
        setup_check=route_discovery.setup_pending,
        is_virtual=lambda host: virtual_camera_link.fetch_state(host) is not None,
        wireguard=wireguard_hub,
    )
    # «Додавання камери»: one window from «found» to «on the home screen» (owner, 2026-12-05).
    from camera_add import CameraAdd

    import camera_refind
    from PySide6.QtGui import QDesktopServices

    def camera_shell(h, u, p):
        return camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts')

    def refind_camera(device_id, token, cancel):
        # After the station's own flash: the camera wherever it came back (this PC's networks, its mDNS name).
        from devices_routeaware import interfaces

        targets = route_discovery.plan_targets(
            interfaces(), route_discovery.system_routes(), camera_refind.mdns_hosts()
        )

        def logins(h):
            return list(camera_passwords.own(device_id)) + list(camera_passwords.with_factory(h))

        return camera_refind.find(
            token,
            targets,
            logins,
            camera_shell,
            route_discovery._tcp_open,
            cancel,
            setup_check=route_discovery.setup_pending,
        )

    camera_add = CameraAdd(
        d,
        camera_prepare,
        camera_reflash,
        timer=not x.first_run_acceptance_smoke,
        passwords=camera_passwords,
        shell=camera_shell,
        marks=flash_marks,
        setup_check=route_discovery.setup_pending,
        refind=refind_camera,
        open_url=QDesktopServices.openUrl,
        copy_text=lambda text: QGuiApplication.clipboard().setText(text),
        on_ours=lambda: wireguard_hub.install()
        if wireguard_hub.state == 'absent' and wireguard_hub.canInstall
        else None,
    )
    transfer.camera_passwords = camera_passwords
    camera_passwords.changed.connect(transfer.changed)
    from starlink_runtime import StarlinkRuntime

    def dish_shell(host):
        login = camera_passwords.first_login(host)
        if login is None:  # our firmware without the station's key: no password is ever tried there
            raise camera_setup.SetupError('no-access')
        username, password = login
        return camera_setup.CameraShell(host, username, password, ACCOUNT_DATA / 'camera_known_hosts')

    starlink_dish = StarlinkRuntime(
        d, connections, dish_shell, telemetry=telemetry, mount_path=ACCOUNT_DATA / 'starlink-mount.json'
    )
    from camera_audio import AudioRuntime
    from camera_features import CameraFeaturesRuntime

    def not_armed():
        # Unknown while the flight controller talks counts as maybe armed (audit 2026-12-04); with no flight
        # controller data at all the station may still look for its port and restart the camera's video.
        tel = telemetry.telemetry or {}
        armed = tel.get('armed')
        return armed is False or (armed is None and tel.get('connected') is not True)

    camera_features = CameraFeaturesRuntime(d, connections, dish_shell, may_restart_video=not_armed)
    camera_audio = AudioRuntime(
        d, connections, camera_features, logins=http_logins_for, store_path=ACCOUNT_DATA / 'camera-audio.json'
    )
    from camera_guard import CameraGuard

    # Our small guard on the camera: network watchdog, Wi-Fi off after ARM, integrity check.
    camera_guard = CameraGuard(
        d, connections, dish_shell, armed=lambda: (telemetry.telemetry or {}).get('armed'), on_ground=not_armed
    )
    if not x.first_run_acceptance_smoke:
        camera_features.start()
        camera_guard.start()
    link_doctor = LinkDoctor(link_monitor, d, connections, starlink=starlink_dish, camera=camera_features)
    from camera_metrics import CameraMetrics

    camera_metrics = CameraMetrics(d, connections)  # what the camera really sends (majestic /metrics)
    if not x.first_run_acceptance_smoke:
        camera_metrics.start()
    flight_alerts.attach(dvr=dvr_runtime, camera=camera_features)
    from pc_network import PcNetwork

    def active_camera_host():
        return next((str(x.get('host') or '') for x in getattr(d, '_items', []) if x.get('id') == d.activeId), '')

    # A camera with a new address on the local network is found by its MAC (owner, 2026-12-05, ★3).
    from camera_follow import CameraFollow

    camera_follow = CameraFollow(d, connections)
    camera_follow.start()
    pc_network = PcNetwork(camera_host=active_camera_host, rediscover=getattr(d, 'discoverOpenIPC', None))
    app._runtime_refs = app._runtime_refs + (pc_network,)
    from video_firewall import VideoFirewall

    video_firewall = VideoFirewall()
    app._runtime_refs = app._runtime_refs + (video_firewall,)
    # A real test of the camera's UDP to this PC, on the ground (owner, 2026-12-05, ★8).
    import udp_check

    def send_udp_probe(host, address, port, nonce):
        def apply(session):
            code, out = session.run(udp_check.probe_command(address, port, nonce))
            return {'state': 'sent' if code == 0 and out.strip() == '0' else 'no-nc'}

        result = camera_setup.with_camera(
            host,
            logins_for(host),
            lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
            apply,
        )
        return result.get('state') == 'sent'

    udp_test = udp_check.UdpCheck(d, connections, send_udp_probe, firewall=video_firewall)
    if not x.first_run_acceptance_smoke:
        udp_test.start()
    app._runtime_refs = app._runtime_refs + (udp_test,)
    from fc_link import FcLinkRuntime

    fc_link = FcLinkRuntime(
        d,
        connections,
        dish_shell,
        ACCOUNT_DATA / 'fc-link.json',
        mavlink=m,
        msp=msp,
        crsf=crsf,
        router=telemetry,
        may_probe=not_armed,
    )
    link_doctor._fc_link = fc_link
    if not x.first_run_acceptance_smoke:
        fc_link.startSurvey()  # on the ground: finds each home-screen camera's flight controller by itself
    from fc_port_bridge import FcPortBridge

    fc_port_bridge = FcPortBridge(fc_link)
    from camera_agent import CameraAgent

    # Our agent on the camera: status always, the drone's controls over IP only when the pilot turns them on.
    camera_agent = CameraAgent(
        d,
        connections,
        dish_shell,
        fc_link,
        controller_actions,
        telemetry,
        settings_path=ACCOUNT_DATA / 'camera-agent.json',
    )
    fc_port_bridge.agent_on = lambda: camera_agent.enabled
    # The flight controller's data through the agent when it can (no SSH `cat` on the camera); SSH otherwise.
    fc_link.use_agent(camera_agent)
    from camera_lost import CameraLost

    # «Втрачено» on the flight screen: archive with who/when/where, the camera's access closed.
    camera_lost = CameraLost(
        d,
        connections,
        group,
        camera_agent,
        None,  # the track is set below
        telemetry,
        passwords=camera_passwords,
        recheck=camera_prepare.recheck_soon,
        wireguard=wireguard_hub,
    )
    import platform as _platform

    d.archive_author = lambda: {'by': account.displayName, 'pc': _platform.node()}
    # The agent runs on every connected camera (status 2×/s): its bitrate and temperature feed these.
    camera_agent.attach(camera_metrics, camera_features)
    if not x.first_run_acceptance_smoke:
        camera_agent.start()
    app._runtime_refs = app._runtime_refs + (fc_port_bridge, camera_guard, camera_agent, camera_metrics)
    from extra_windows import ExtraWindowsRuntime

    extra_windows = ExtraWindowsRuntime(
        d,
        streams,
        PERSONAL_DATA / 'extra-windows.json',
        host_resolver=connections.host_for,
    )
    # The zone follows the ground the pilot right-clicked (owner, 2026-12-07): tracked in the picture itself.
    import zone_tracker

    zone_runtime = zone_tracker.ZoneTrackerRuntime(app)
    zone_tracker.install(zone_runtime)
    extra_windows.zoneAimed.connect(zone_runtime.aim)

    def _sync_zone_tracking():
        z = extra_windows.zone
        zone_runtime.set_active(extra_windows.zoneOpen, z['x'], z['y'])

    extra_windows.changed.connect(_sync_zone_tracking)
    _sync_zone_tracking()
    video_preset_runtime = video_presets.VideoPresetsRuntime(
        video_presets.VideoPresetStore(ACCOUNT_DATA / 'video-presets.json'),
        d,
        connections,
        lambda host, lines: video_presets.run_on_camera(
            host,
            logins_for(host),
            lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
            lines,
        ),
        usb_info=lambda: camera_features.features.get('usb') or {},
        # Our own firmware: Waybeam's API only on the camera itself, through the agent (camera_agent.encoder_apply).
        api=lambda host, changes, _api=video_presets.CameraApi(): camera_agent.encoder_apply(host, changes)
        or _api.apply(host, http_logins_for(host), changes),
    )
    # «Архів пристроїв» → «Видалити» forgets the camera completely (owner, 2026-12-05, option «Б»).
    for forget in (
        camera_passwords.forget,
        video_preset_runtime.forget,
        osd_presets.forget,
        connections.forget,
        fc_link.forget,
        extra_windows.forget,
    ):
        d.deviceForgotten.connect(forget)
    # A forgotten camera's key comes off the WireGuard hub too (the hub's task may take seconds: not on this thread).
    import threading as _threading

    d.deviceForgotten.connect(
        lambda device_id: _threading.Thread(target=wireguard_hub.remove, args=(device_id,), daemon=True).start()
    )
    from key_frame import KeyFrameRequester

    # A lost packet spoils the picture until the next full frame: the station asks the camera for one at once.
    key_frame = KeyFrameRequester(
        lambda host, path, _api=video_presets.CameraApi(): camera_agent.encoder_call(host, path)
        or _api.call(host, http_logins_for(host), path),
        lambda: connections.control_host(d.activeId) if d.activeId else '',
    )
    app._runtime_refs = app._runtime_refs + (key_frame,)
    import rtp_relay

    def video_damaged(relay):
        # A broken frame was hidden (owner, 2026-12-05, «А + Г»): only the active camera's video asks its camera.
        if d.activeId and connections.relay_for(d.activeId) is relay:
            key_frame.damaged()

    rtp_relay.DAMAGE['listener'] = video_damaged

    def video_paused():
        relay = connections.relay_for(d.activeId) if d.activeId else None
        return relay.paused() if relay is not None and hasattr(relay, 'paused') else (False, False)

    link_monitor.paused = video_paused
    from video_fec_runtime import VideoFec

    # «Захист від втрат» (owner, 2026-12-05): spare packets for the video, by the active preset, every second.
    video_fec = VideoFec(d, connections, camera_agent, video_preset_runtime)
    video_fec.start()
    app._runtime_refs = app._runtime_refs + (video_fec,)
    from camera_night import CameraNight

    camera_night = CameraNight(
        d,
        connections,
        lambda host, path, _api=video_presets.CameraApi(): camera_agent.encoder_call(host, path)
        or _api.call(host, http_logins_for(host), path),
    )
    from camera_pip import CameraPip

    # Picture-in-picture from a USB camera on our own firmware (owner, 2026-12-07): composed on the camera.
    camera_pip = CameraPip(d, connections, camera_agent)
    from camera_refresh import CameraRefresh

    # Intra refresh on our firmware (owner, 2026-12-07): no periodic full frames; a lost packet is healed by the
    # camera's wave while the screen keeps the last clean frame (the relay hides the frames, the player skips them).
    camera_refresh = CameraRefresh(d, connections, camera_agent)
    app._runtime_refs = app._runtime_refs + (camera_refresh,)
    low_latency_player.HOLD['relay'] = lambda: connections.relay_for(d.activeId) if d.activeId else None
    from radio_setup import RadioSetup
    from video_delay import VideoDelayMeter

    video_delay = VideoDelayMeter()
    link_doctor._video_delay = video_delay
    # This PC's own share of the video delay, timed once per station version in the background (R2 idea 1).
    from decode_probe import DecodeProbe

    decode_probe = DecodeProbe(DATA / 'decode-probe.json', VERSION, busy=lambda: bool(link_monitor.fps))
    link_doctor._decode_probe = decode_probe
    if not x.first_run_acceptance_smoke:
        decode_probe.start()

    radio_setup = RadioSetup()
    app._runtime_refs = app._runtime_refs + (camera_night, camera_pip, radio_setup, video_delay, decode_probe)
    v.host_resolver = connections.host_for
    secondary.host_resolver = connections.host_for
    v.push_resolver = connections.push_url_for
    dvr_runtime.recordingChanged.connect(lambda: s.setRecordingActive(dvr_runtime.recording))

    def sync_broadcast_video():
        # The broadcast never opens its own connection to the camera: it encodes the main player's
        # frames (or the composed flight screen) and keeps going through a lost signal.
        # A frozen frame is never sent as live: with lost packets the viewers get «Немає сигналу з дрона».
        broadcast.setVideoAvailable(broadcast_video_available(v.state, link_monitor.lost))

    v.changed.connect(sync_broadcast_video)
    link_monitor.changed.connect(sync_broadcast_video)

    def feed_auto():
        # Once a second in flight: how the link behaves, for the "Auto" video preset.
        device_id = d.activeId
        kind = connections.selected.get(device_id, '')
        status = connections.statuses.get(device_id, {}).get(kind, {})
        details = link_doctor.details
        video_preset_runtime.observe(
            {
                'lost': link_monitor.lost,
                'lossPct': details.get('lossPct', 0),
                'jitterMs': details.get('jitterMs', 0),
                'latencyMs': status.get('latencyMs'),
                'smoothingMs': details.get('smoothingMs', 0),
            }
        )
        key_frame.observe(0 if link_monitor.lost else details.get('lossPct', 0))

    link_doctor.changed.connect(feed_auto)
    from flight_log import BlackBoxRuntime

    def flight_sample():
        # Once a second in flight: what the station sees, for the black box.
        device_id = d.activeId
        kind = connections.selected.get(device_id, '')
        status = connections.statuses.get(device_id, {}).get(kind, {})
        details = link_doctor.details
        tel = telemetry.telemetry or {}
        dish = starlink_dish.status if starlink_dish.available else {}
        sample = {
            'fps': link_monitor.fps,
            'lost': link_monitor.lost,
            'frameSize': link_monitor.frameSize,
            'latencyMs': status.get('latencyMs'),
            'verdictLevel': link_doctor.level,
            'verdictCode': link_doctor.code,
            'verdictText': link_doctor.text if link_doctor.level != 'ok' else '',
            'preset': video_preset_runtime.label,
            'recording': dvr_runtime.recording,
            'windows': extra_windows.openCount,
            'sound': camera_audio.playing,
            'autoReason': video_preset_runtime.autoReason,
        }
        if group.serverPingMs > 0:
            sample['serverPingMs'] = group.serverPingMs
        extra = [w.get('fps', 0) for w in extra_windows.windows if w.get('open') and w.get('kind') == 'video']
        if extra:
            sample['extraFps'] = extra
        if wind_runtime.available:
            sample['windMs'] = wind_runtime.wind.get('speedMs')
            sample['windFromDeg'] = wind_runtime.wind.get('fromDeg')
        # The flight alerts on now: each new one is a cause in «Підсумок польоту» (flight_verdict).
        sample['alerts'] = {
            a['code']: {'level': a.get('level', ''), 'text': a.get('text', '')} for a in flight_alerts.alerts
        }
        for key in ('lossPct', 'jitterMs', 'kbps', 'smoothingMs', 'internet', 'hiddenFrames', 'frozenMs'):
            if key in details:
                sample[key] = details[key]
        for key in (
            'armed',
            'flightMode',
            'batteryVoltage',
            'batteryRemaining',
            'altitude',
            'groundSpeed',
            'heading',
            'satellites',
            'homeDistance',
            'linkQuality',
            'roll',
            'pitch',
        ):
            if tel.get(key) is not None:
                sample[key] = tel[key]
        if dish:
            sample['starlinkLatencyMs'] = dish.get('latencyMs')
            sample['starlinkDropPct'] = dish.get('dropPct')
            sample['starlinkObstructed'] = bool(dish.get('currentlyObstructed'))
        return sample

    def flight_header():
        device_id = d.activeId
        kind = connections.selected.get(device_id, '')
        label = next((t['label'] for t in connections.types if t.get('key') == kind), kind)
        return {'camera': d.activeName, 'cameraId': device_id, 'link': label, 'station': WINDOW_TITLE}

    # The full flight recorder (owner, 2026-12-08, «А»): 10×/s, a cheap dict here, JSON + gzip in its own thread.
    import flight_recorder
    import low_latency_player
    import psutil

    station_process = psutil.Process()
    station_process.cpu_percent(None)

    def recorder_sample(slow):
        device_id = d.activeId
        link = camera_agent.link
        tel = telemetry.telemetry or {}
        age = controller_actions.channelsAge()
        sample = {
            'fps': link_monitor.fps,
            'lost': link_monitor.lost if link_monitor.watching else None,
            'held': link_monitor.held,
            'ctrl': (link.get('state') or 'silent')
            if link.get('on') and link.get('answering')
            else ('silent' if link.get('on') else 'off'),
            'ctrlAgeMs': link.get('ageMs'),
            'ctrlLossPct': link.get('lossPct'),
            'agentRttMs': link.get('rttMs'),
            'radioAgeMs': round(age * 1000) if age is not None else None,
            'armed': tel.get('armed'),
            'vbat': tel.get('batteryVoltage'),
            'cellV': tel.get('cellVoltage'),
            'batPct': tel.get('batteryRemaining'),
            'currentA': tel.get('current'),
            'roll': tel.get('roll'),
            'pitch': tel.get('pitch'),
            'yaw': tel.get('yaw'),
            'rssi': tel.get('rssi'),
            'rssiDbm': tel.get('rssiDbm'),
            'lq': tel.get('linkQuality'),
            **low_latency_player.PRIMARY_STATS.take(),
        }
        if not slow:
            return sample
        kind = connections.selected.get(device_id, '')
        status = connections.statuses.get(device_id, {}).get(kind, {})
        details = link_doctor.details
        report = camera_agent.report_for(device_id)
        fec = video_fec.last_window()
        dish = starlink_dish.status if starlink_dish.available else {}
        pc = pc_network.state
        try:
            with station_process.oneshot():
                cpu = station_process.cpu_percent(None)
                ram = station_process.memory_info().rss / 1048576
                threads = station_process.num_threads()
        except psutil.Error:
            cpu = ram = threads = None
        sample.update(
            {
                'lossPct': details.get('lossPct'),
                'jitterMs': details.get('jitterMs'),
                'kbps': details.get('kbps'),
                'smoothingMs': details.get('smoothingMs'),
                'hiddenFrames': details.get('hiddenFrames'),
                'frozenMs': details.get('frozenMs'),
                'frameSize': link_monitor.frameSize,
                'fecLost': fec.get('lost'),
                'fecRebuilt': fec.get('recovered'),
                'fecUnrebuilt': fec.get('unrecovered'),
                'fecBurst': fec.get('burst'),
                'fec': (video_fec.status or {}).get('state'),
                'pingMs': status.get('latencyMs'),
                'verdict': link_doctor.code,
                'verdictText': link_doctor.text if link_doctor.level != 'ok' else '',
                'internet': details.get('internet'),
                'link': kind,
                'preset': video_preset_runtime.label,
                'armBlock': arm_block.current(),
                'camTempC': report.get('tempC'),
                'camLoad': report.get('load'),
                'camCpu': report.get('cpuBusy'),
                'camUptimeS': report.get('uptimeS'),
                'camKbps': (report.get('sent') or {}).get('0'),
                'pcNet': pc.get('state'),
                'pcNetText': pc.get('text'),
                'dishMs': dish.get('latencyMs'),
                'dishDropPct': dish.get('dropPct'),
                'dishBlocked': dish.get('currentlyObstructed') if dish else None,
                'dishState': dish.get('state') if dish else None,
                'cpuPct': cpu,
                'ramMb': ram,
                'threads': threads,
                'mode': tel.get('flightMode'),
                'mah': tel.get('consumedMah'),
                'cells': tel.get('cellCount'),
                'gpsFix': tel.get('gpsFix'),
                'sats': tel.get('satellites'),
                'lat': tel.get('latitude'),
                'lon': tel.get('longitude'),
                'alt': tel.get('relativeAltitude') if tel.get('relativeAltitude') is not None else tel.get('altitude'),
                'speed': tel.get('groundSpeed'),
                'heading': tel.get('heading'),
                'homeM': tel.get('homeDistance'),
                'fcProto': tel.get('provider'),
            }
        )
        return sample

    def pull_camera_logs(folder, header):
        # After the flight: the camera's own logs, read-only, over the station's key login (when it answers).
        import camera_logs

        device_id = header.get('cameraId') or ''
        camera_logs.pull(folder, lambda: connections.control_host(device_id) if device_id else '', dish_shell)

    black_box = BlackBoxRuntime(
        flight_sample, flight_header, recorder_sample=recorder_sample, after_flight=pull_camera_logs
    )
    wireguard_hub.networkChanged.connect(lambda: flight_recorder.event('pc-network', 'мережа ПК змінилась'))
    from map_marks import MapMarksRuntime

    map_marks = MapMarksRuntime(PERSONAL_DATA / 'map-marks.json')
    from flight_track import FlightTrackRuntime

    flight_track = FlightTrackRuntime(telemetry)
    camera_lost.watch(flight_track)  # «Втрачено» notes the drone's last position from it, also after the flight
    from wind import WindRuntime

    wind_runtime = WindRuntime(telemetry, fallback=lambda: starlink_dish.position)
    from landing_zone import LandingZoneRuntime

    landing_zone_runtime = LandingZoneRuntime(telemetry, wind_runtime)
    from map_tiles import MapTilesRuntime

    map_tiles = MapTilesRuntime(
        DATA / 'map-tiles', telemetry, serve=not x.first_run_acceptance_smoke, fallback=lambda: starlink_dish.position
    )
    from link_test import LinkTestRuntime

    def link_test_sample():
        device_id = d.activeId
        kind = connections.selected.get(device_id, '')
        status = connections.statuses.get(device_id, {}).get(kind, {})
        sample = {'reachable': status.get('state') == 'available', 'latencyMs': status.get('latencyMs')}
        if link_monitor.watching:
            details = link_doctor.details
            sample.update(video=True, fps=link_monitor.fps, lost=link_monitor.lost)
            # Video that arrives is an answer too (a camera that pushes to a static IP is not pinged).
            sample['reachable'] = sample['reachable'] or (not link_monitor.lost and link_monitor.fps > 0)
            if kind == 'static':
                sample.update(latencyMs=None, pushed=True)
            for key in ('lossPct', 'jitterMs', 'smoothingMs'):
                if key in details:
                    sample[key] = details[key]
        return sample

    from dns_ping import DnsPingRuntime

    dns_ping = DnsPingRuntime()
    link_test = LinkTestRuntime(link_test_sample, probe=lambda: connections.probeSelected(d.activeId))
    # «Польотні логи» → «Звіти» and the silent check at «Почати політ» (owner, 2026-12-05, «менше кнопок»).
    from preflight_check import PreflightCheck
    from station_reports import StationReports

    station_reports = StationReports(DATA / 'reports', DATA / 'crash-reports', diagnostics=diag, version=VERSION)
    station_reports.watch_firmware_session(fwsession)
    station_reports.watch_camera_flash(camera_flash)
    station_reports.watch_flight(black_box, link_doctor)
    group.reports = station_reports  # a failed group creation leaves its real reason there
    # «Камера зникла»: the station's last actions on a camera that stopped answering (owner, 2026-12-07, «А + Б»).
    from camera_blackbox import CameraBlackBox

    camera_black_box = CameraBlackBox(station_reports, dish_shell)
    camera_black_box.cameraEvent.connect(black_box.noteCamera)  # «камера зависла…» in «Підсумок польоту»
    if not x.first_run_acceptance_smoke:
        camera_black_box.start()
    preflight_check = PreflightCheck(
        link_test,
        telemetry=lambda: telemetry.telemetry or {},
        starlink=lambda: starlink_dish.safety,
        reports=station_reports,
    )
    preflight_check.problemFound.connect(lambda: black_box.notePreflight(preflight_check.problems))
    # «Заборона арму» (owner, 2026-12-08): a critical problem = red «Обладнання» + the arm switch held low (control on).
    from arm_block import ArmBlock, ArmHold

    arm_block = ArmBlock(
        problems=lambda: preflight_check.problems,
        prepare_block=lambda: camera_prepare.blockFor(d.activeId) if d.activeId else {},
        video_lost=lambda: bool(link_monitor.watching and link_monitor.lost),
    )
    camera_agent.arm_hold = ArmHold(arm_block.current)
    app._runtime_refs = app._runtime_refs + (
        starlink_dish,
        camera_features,
        arm_block,
        camera_audio,
        black_box,
        link_test,
        station_reports,
        camera_black_box,
        preflight_check,
        map_marks,
        wind_runtime,
        map_tiles,
        fc_link,
        flight_alerts,
        dvr_runtime,
        connections,
        link_monitor,
        link_doctor,
    )
    ctx = e.rootContext()
    for name, obj in [
        ('station', s),
        ('homeDashboard', home),
        ('devicesModel', d),
        ('videoRuntime', v),
        ('secondaryVideoRuntime', secondary),
        ('videoWorkspaceRuntime', video),
        ('streamWorkspace', streams),
        ('firmwareCenter', fw),
        ('firmwareAcquisition', acquisition),
        ('cameraFlash', camera_flash),
        ('firmwareExecutor', fwexec),
        ('firmwareUpdateSession', fwsession),
        ('cameraCredentials', credentials),
        ('cameraPresets', presets),
        ('cameraPresetExecutor', presetexec),
        ('linkDiagnostics', links),
        ('stationBackup', backup),
        ('dataTransfer', transfer),
        ('cameraPasswords', camera_passwords),
        ('pairingRegistry', pairing),
        ('mavlinkRuntime', m),
        ('mspSerial', msp_serial),
        ('crsfSerial', crsf_serial),
        ('telemetryRuntime', telemetry),
        ('vehicleRuntime', vehicle),
        ('timelineRuntime', timeline),
        ('displayRuntime', display_runtime),
        ('updater', u),
        ('diagnosticsRuntime', diag),
        ('hardwareE2ERuntime', hardware_e2e),
        ('controllerRuntime', controller),
        ('flightAlerts', flight_alerts),
        ('dvrRuntime', dvr_runtime),
        ('broadcastRuntime', broadcast),
        ('linkMonitor', link_monitor),
        ('armBlock', arm_block),
        ('linkDoctor', link_doctor),
        ('cameraFollow', camera_follow),
        ('udpCheck', udp_test),
        ('pcNetwork', pc_network),
        ('videoFirewall', video_firewall),
        ('extraWindows', extra_windows),
        ('zoneTracker', zone_runtime),
        ('starlinkDish', starlink_dish),
        ('cameraFeatures', camera_features),
        ('cameraAudio', camera_audio),
        ('blackBox', black_box),
        ('linkTest', link_test),
        ('stationReports', station_reports),
        ('preflightCheck', preflight_check),
        ('dnsPing', dns_ping),
        ('mapMarks', map_marks),
        ('windRuntime', wind_runtime),
        ('landingZoneRuntime', landing_zone_runtime),
        ('mapTiles', map_tiles),
        ('fcLink', fc_link),
        ('controllerActions', controller_actions),
        ('cameraNight', camera_night),
        ('cameraPip', camera_pip),
        ('radioSetup', radio_setup),
        ('videoDelay', video_delay),
        ('fcPortBridge', fc_port_bridge),
        ('cameraGuard', camera_guard),
        ('cameraMetrics', camera_metrics),
        ('cameraAgent', camera_agent),
        ('cameraLost', camera_lost),
        ('wireguardHub', wireguard_hub),
        ('cameraPasswords', camera_passwords),
        ('cameraPrepare', camera_prepare),
        ('cameraReflash', camera_reflash),
        ('cameraAdd', camera_add),
        ('videoPresets', video_preset_runtime),
        ('videoFec', video_fec),
        ('connectionsRuntime', connections),
        ('uiPreferences', ui_preferences),
        ('osdPresets', osd_presets),
        ('fcOsd', msp.displayport),
        ('account', account),
        ('changelog', changelog),
        ('groupServer', group),
        ('zerotierSetup', zerotier_setup),
        ('setupScreen', setup_screen),
        ('flightTrack', flight_track),
    ]:
        ctx.setContextProperty(name, obj)
    ctx.setContextProperty('appWindowTitle', WINDOW_TITLE)
    ctx.setContextProperty('mapTilesDir', str(DATA / 'map-cache'))
    # The flight controller's OSD as one picture, drawn in Qt's image-loading thread (owner, 2026-12-07, «А»).
    # Its look (owner, 2026-12-08): real OSD font sheets (osd_fonts), read in that thread when first needed.
    from osd_displayport import image_provider

    fc_osd_images = image_provider(msp.displayport)
    e.addImageProvider('fcosd', fc_osd_images)
    harness.mark('qml-load-begin')
    e.load(QUrl.fromLocalFile(str(here / 'Main.qml')))
    harness.mark('qml-load-complete')

    def shutdown():
        zone_runtime.shutdown()
        # First, while the camera's login still works: stop (on the ground) or forget the camera agent.
        camera_agent.close()
        group.shutdown()
        hardware_e2e.reset()
        credentials.clear()
        dvr_runtime.shutdown()
        broadcast.shutdown()
        connections.stop()
        camera_features.stop()
        camera_audio.setActive(False)
        black_box.setActive(False)
        map_tiles.shutdown()
        fc_link.setActive(False)
        inspector.close_all()
        video.stopAll()
        links.clear()
        pairing.clearPending()
        m.shutdown()
        msp_serial.stop()
        crsf_serial.stop()
        controller.stopIdleObservation()
        controller.deactivate()
        u.shutdown()

    if not e.rootObjects():
        harness.mark('launch', 'error', {'reasonCode': 'qml-root-not-created'})
        shutdown()
        raise RuntimeError('QML root object failed to load')
    app.aboutToQuit.connect(shutdown)

    restart_args = []

    def restart_for_account():
        # Each account has its own data, opened at start: start again with the chosen one. The new
        # process starts only after this one has shut down and saved everything (see the end of main).
        args = list(sys.argv[1:]) if getattr(sys, 'frozen', False) else list(sys.argv)
        if '--startup-token' in args:
            i = args.index('--startup-token')
            del args[i : i + 2]
        restart_args[:] = [args]
        app.quit()

    account.restartRequested.connect(restart_for_account)
    group.restartRequested.connect(restart_for_account)
    root = e.rootObjects()[0]

    def come_to_front():
        if root is None:
            return
        if root.visibility() in (QWindow.Visibility.Minimized, QWindow.Visibility.Hidden):
            root.showNormal()
        root.raise_()
        root.requestActivate()

    one_station.show.connect(come_to_front)
    # The taskbar icon, handed to Windows for every station window (Qt's own did not reach the taskbar).
    from windows_icon import WindowIcons

    window_icons = WindowIcons(here / 'fpv-uhyliant.ico')

    def give_icon(window):
        if window is None:
            return
        try:
            result = window_icons.apply(window.winId())
        except RuntimeError:
            return
        if result != 'already':
            qt_message(0, None, f'taskbar icon for "{window.title()}": {result}')

    if sys.platform == 'win32':
        give_icon(root)
        app.focusWindowChanged.connect(give_icon)

    def start_discovery():
        if x.first_run_acceptance_smoke:
            harness.mark(
                'discovery',
                detail={
                    'mode': 'network-free-packaged-first-run-fixture',
                    'networkRequestsSuppressed': True,
                    'started': False,
                },
            )
            return
        connections.start()
        # A daily automatic copy of the station's data: checked now and every hour.
        transfer.dailyCheck()
        daily = QTimer(app)
        daily.setInterval(3600 * 1000)
        daily.timeout.connect(transfer.dailyCheck)
        daily.start()
        try:
            d.discoverOpenIPC()
            harness.mark('discovery', detail={'started': True, 'savedDevices': d.count})
        except Exception as exc:
            harness.failed('discovery', exc)

    def show_home():
        # As the pilot left it (window_memory): the display, the whole screen / maximised / a window of its size.
        import app_paths as _window_paths
        import window_memory

        window_ini = _window_paths.BASE / 'window.ini'
        window_memory.restore(root, window_ini)
        window_memory.WindowMemory(root, window_ini)  # a child of the window: lives with it
        app.processEvents()
        visible = root.isVisible()
        harness.mark('window-visible', 'ok' if visible else 'error', {'windowVisible': visible})
        start_discovery()
        harness.mark('health', detail={'health': home.health, 'summary': home.summary})
        harness.mark(
            'devices',
            detail={
                'devices': [{'type': item.get('type', '')} for item in d.items],
                'verifiedCount': home.verifiedCount,
            },
        )
        action_available = bool(home.nextAction.get('available'))
        harness.mark(
            'next-action',
            'ok' if action_available else 'error',
            {'available': action_available, 'action': home.nextAction.get('action')},
        )
        if x.first_run_acceptance_smoke:
            QTimer.singleShot(0, app.quit)

    QTimer.singleShot(0, show_home)
    if not x.first_run_acceptance_smoke:
        QTimer.singleShot(500, group.start)
        import threading

        import desktop_shortcut

        # A desktop shortcut with the program's icon, once (in the background: PowerShell is slow).
        threading.Thread(
            target=desktop_shortcut.ensure, args=(x.install_root, DATA / 'desktop-shortcut.json'), daemon=True
        ).start()
    if not x.first_run_acceptance_smoke:
        QTimer.singleShot(0, m.start)
        QTimer.singleShot(1500, controller.startIdleObservation)
    QTimer.singleShot(1200, lambda: signal_ok(x.startup_token))
    QTimer.singleShot(1200, lambda: harness.mark('startup-ready'))
    harness.mark('event-loop-begin')
    code = app.exec()
    crashes.finish()
    # Destroy QML before the Python objects it binds to; otherwise bindings re-evaluate against
    # already-deleted context objects during interpreter teardown ("Cannot read property of null").
    from PySide6.QtCore import QEvent

    for window in e.rootObjects():
        window.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    root = None
    e.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    del e
    if restart_args:
        from PySide6.QtCore import QProcess

        one_station.release()  # the new process must find no station running
        QProcess.startDetached(sys.executable, restart_args[0])
    if not u.stopped():
        # An update check still blocked in the network: Python must not destroy its running QThread
        # (Qt aborts the process then); everything is saved and shut down, so the process ends here.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    return code


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        log_startup()
        raise
