"""The station's start, part 2: the cameras (logins and passwords, WireGuard hub, connections, preparation, flashing,
adding, Starlink, features, guard, metrics, the flight controller link, the agent, «Втрачено», extra windows, the zone,
video presets, key frames, «Захист від втрат», night, picture-in-picture, video delay)."""

import camera_inspect
import camera_setup
import group_in_air
import low_latency_player
import push_video
import video_presets
import video_starved
import who_flies
from app_paths import ACCOUNT_DATA, PERSONAL_DATA
from connection_profiles import ConnectionStore
from connections_runtime import ConnectionsRuntime
from link_doctor import LinkDoctor
from PySide6.QtGui import QGuiApplication
from rtp_relay import RtpRelay
from startup_objects import publish
from version import VERSION
from windows_secret_store import WindowsCredentialSecretStore


def build(rt):
    (
        DATA,
        account,
        acquisition,
        app,
        backup,
        controller_actions,
        credentials,
        crsf,
        d,
        dvr_runtime,
        flash_marks,
        flight_alerts,
        group,
        link_monitor,
        m,
        msp,
        osd_presets,
        s,
        secondary,
        streams,
        telemetry,
        transfer,
        v,
        x,
    ) = (
        rt.DATA,
        rt.account,
        rt.acquisition,
        rt.app,
        rt.backup,
        rt.controller_actions,
        rt.credentials,
        rt.crsf,
        rt.d,
        rt.dvr_runtime,
        rt.flash_marks,
        rt.flight_alerts,
        rt.group,
        rt.link_monitor,
        rt.m,
        rt.msp,
        rt.osd_presets,
        rt.s,
        rt.secondary,
        rt.streams,
        rt.telemetry,
        rt.transfer,
        rt.v,
        rt.x,
    )

    def station_logins():
        # The station's old logins: the typed one, then the factory password.
        return [(credentials.username or 'root', credentials.secret())] + list(camera_setup.DEFAULT_CREDENTIALS)

    def logins_for(host):
        # SSH: the camera's own password only once it has one (camera_passwords), else the station's old logins.
        return camera_passwords.logins(host)

    station_id = {'of': lambda: ''}  # this station's id on a camera: known once the camera agent is built (below)

    def configure_camera(host, address, port):
        return camera_setup.configure_push(
            host,
            address,
            port,
            logins_for(host),
            lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
            me=station_id['of'](),
        )

    inspector = camera_inspect.InspectorPool(
        logins_for,
        lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
    )

    # The group's WireGuard hub on this PC (wireguard_hub): the group's only network (ZeroTier removed 2026-12-08);
    # cameras with our own firmware fly over the internet through it. A member station joins the server PC's hub.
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
    # The group's server is this hub, its members' stations its clients.
    group.wireguard_hub = wireguard_hub
    wireguard_hub.changed.connect(group.changed)
    account.this_hub_key = wireguard_hub.own_key

    connections = ConnectionsRuntime(
        d,
        ConnectionStore(ACCOUNT_DATA / 'connections.json'),
        camera_setup=configure_camera,
        camera_inspect=inspector.inspect,
        camera_inspect_close=inspector.close_all,
        listen=not x.first_run_acceptance_smoke,
        sdp_folder=ACCOUNT_DATA / 'push-video',
        relay=RtpRelay,
        # «Адреса станції» follows the PC's own address (owner, 2026-12-05, ★2).
        address_watch=None if x.first_run_acceptance_smoke else (push_video.lan_address, push_video.public_ip_https),
        wireguard=wireguard_hub,
    )
    # This PC changed network (seen within 2 s): «Адреса станції» and our cameras' video target follow at once.
    wireguard_hub.networkChanged.connect(connections.pcNetworkChanged)
    wireguard_hub.wayChanged.connect(connections.wgWayChanged)

    group.attach(d, connections)
    # Nothing deletes a camera that is flown now, by this station or by another pilot of the group.
    d.flown = lambda did: 'ви' if rt.account.inFlight and did == d.activeId else group.flown_by(did)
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
        # In a group: the group cameras' passwords, from the group server (one per camera, 2026-12-21).
        group_network=lambda: group._main_network() or '',
    )
    group.camera_passwords = camera_passwords
    # Each saved camera's SSH key, whatever address it is found at (audit 2026-12-15, B2).
    camera_setup.HOST_PINS = camera_setup.HostPins(ACCOUNT_DATA / 'camera_host_pins.json', camera_passwords.device_for)

    # In a group the group's server makes the group cameras' new passwords («Втрачено», «Вийти на всіх інших ПК»).
    camera_passwords.group_rotate = group.rotate_camera_password
    station_ssh = rt.station_ssh  # Uhiles takes the station's key only (made before the adapter flashing)
    camera_passwords.ssh_key = station_ssh
    camera_passwords.pc_key = group.pc_key  # this PC's own key, for a camera with station lists
    import route_discovery as _rd

    def read_ours(host):
        # The search and «Вказати IP» recognise our «Uhiles» (only SSH, the station's key): a read-only login.
        keys = camera_passwords.key_logins()
        if not keys:
            return None
        answer = camera_setup.with_camera(
            host,
            keys,
            lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
            lambda session: {'state': 'done', 'text': session.run(_rd.OURS_COMMAND)[1]},
        )
        return answer.get('text') if answer.get('state') == 'done' else None

    _rd.OURS_PROBE = read_ours
    backup.camera_secrets = camera_passwords
    import route_discovery
    import virtual_camera_link
    from camera_prepare import CameraPreparation
    import camera_flash_backup
    from camera_reflash import CameraReflash

    def forget_camera_key(host):
        return camera_setup.forget_host(ACCOUNT_DATA / 'camera_known_hosts', host)

    def armed_or_unknown_in_flight():
        # While a camera is flown and the flight controller says nothing, «maybe armed» counts as armed (audit 3.10):
        # the camera is never touched then (preparation, flashing).
        armed = (telemetry.telemetry or {}).get('armed')
        return True if armed is None and rt.account.inFlight else armed

    # A changed tunnel address re-creates the Windows tunnel (seconds without any link): never while a drone is flown.
    wireguard_hub.flying = lambda: bool(armed_or_unknown_in_flight()) or bool(rt.account.inFlight)
    rt.account.changed.connect(lambda: wireguard_hub.flight_opened(rt.account.inFlight))
    wireguard_hub.over_tunnel = lambda: connections.over_tunnel(d.activeId) if d.activeId else None
    wireguard_hub.video_outside = lambda: connections.video_outside(d.activeId)
    wireguard_hub.heard_outside = lambda: connections.heard_outside(d.activeId)
    wireguard_hub.others_fly = group.others_fly  # … by any PC of this group: their link goes over this hub

    from camera_touch import CameraTouch

    # «May this camera be touched?»: this drone, the group's flights, the notes of every station on the camera itself.
    camera_touch = CameraTouch(
        armed=armed_or_unknown_in_flight, flown_by=group.flown_by, station=lambda: camera_guard._me()
    )

    # «Прошити цією станцією» over the network: the whole firmware, old settings wiped (owner, 2026-12-05).
    camera_reflash = CameraReflash(
        d,
        camera_passwords,
        lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
        acquisition,
        flash_marks,
        forget_host=forget_camera_key,
        armed=armed_or_unknown_in_flight,
        host_for=connections.control_host,
        prepare_again=lambda device_id: camera_prepare.again(device_id),
        touch=camera_touch,
        station=lambda: camera_guard._me(),
        # The virtual camera's own test firmware, for it only (tools/virtual_camera/firmware.py).
        test_package=lambda host, ours=False: (
            virtual_camera_link.test_package(host, DATA / 'firmware-cache', ours=ours)
            if virtual_camera_link.enabled()
            else ''
        ),
        ssh_key=station_ssh,
        # The whole old flash on the PC before «Прошивка з нуля», next to the black box (camera_flash_backup).
        backup_root=lambda: camera_flash_backup.default_root(getattr(getattr(rt, 'black_box', None), 'folder', None)),
    )

    # «Вийти на всіх інших ПК» (owner 2026-12-21): new station keys and cameras' password, each camera on the ground.
    from key_rotation import KeyRotation

    key_rotation = KeyRotation(
        WindowsCredentialSecretStore(),
        DATA / 'key-rotation.json',
        d,
        passwords=camera_passwords,
        ssh_key=station_ssh,
        marks=flash_marks,
    )
    # «Підготовка камери» right after flashing: own password, agent, guard, then on the home screen by itself.
    camera_prepare = CameraPreparation(
        d,
        camera_passwords,
        lambda h, u, p: camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts'),
        armed=armed_or_unknown_in_flight,
        group_active=camera_in_group,
        station_keys=group.station_keys,
        host_for=connections.control_host,
        timer=not x.first_run_acceptance_smoke,
        marks=flash_marks,
        forget_host=forget_camera_key,
        busy=camera_reflash.busy,
        setup_check=route_discovery.setup_pending,
        is_virtual=lambda host: virtual_camera_link.enabled() and virtual_camera_link.fetch_state(host) is not None,
        wireguard=wireguard_hub,
        rotation=key_rotation,
        # «▶» waits for a camera that has just come online until its firmware is checked; a running flight never does.
        presence=lambda device_id: connections.presence.get(device_id, 'offline'),
        flying=lambda device_id: bool(rt.account.inFlight) and device_id == d.activeId,
        touch=camera_touch,
        access=lambda device_id, key, box: group.camera_access(device_id, key, box),
        access_sig=lambda device_id: group.camera_access_sig(device_id),
    )
    group.access_notes = camera_prepare.access_notes
    camera_prepare.stationAdded.connect(lambda _device_id, _who: group.changed.emit())
    connections.changed.connect(camera_prepare.look)
    rt.account.changed.connect(camera_prepare.look)  # «Вийти»: a camera that restarted in flight is checked now
    # «Додавання камери»: one window from «found» to «on the home screen» (owner, 2026-12-05).
    import camera_refind
    from camera_add import CameraAdd
    from PySide6.QtGui import QDesktopServices

    def camera_shell(h, u, p):
        return camera_setup.CameraShell(h, u, p, ACCOUNT_DATA / 'camera_known_hosts')

    def refind_camera(device_id, token, cancel):
        # After the station's own flash: the camera wherever it came back (this PC's networks, its mDNS name).
        from devices_routeaware import interfaces

        targets = route_discovery.plan_targets(
            interfaces(), route_discovery.system_routes(), camera_refind.mdns_hosts()
        )

        def logins(_h):
            # By the record, not by the address: Uhiles takes the station's key only (2026-12-10: the refind tried
            # only passwords, 22 refused logins on the owner's camera after «Оновити», never found it).
            return camera_passwords.refind_logins(device_id, key_only=bool(camera_prepare.updateFor(device_id)))

        return camera_refind.find(
            token,
            targets,
            logins,
            camera_shell,
            route_discovery._tcp_open,
            cancel,
            setup_check=route_discovery.setup_pending,
        )

    # A camera with two copies of the firmware decides about a new one itself: followed until it has (camera_copies).
    from camera_copies import CopiesWatch

    camera_copies = CopiesWatch(
        lambda device_id, host: camera_passwords.with_factory(host),
        camera_shell,
        connections.control_host,
        # What is known is the flown camera's drone; about any other one this station knows nothing.
        armed=lambda device_id: armed_or_unknown_in_flight() if device_id == d.activeId else None,
        station=lambda: camera_guard._me(),  # its note on the camera, one file a station
    )
    camera_reflash.copies = camera_prepare.copies = camera_copies
    camera_copies.changed.connect(camera_prepare.changed)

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
        on_ours=lambda: wireguard_hub.setUpAlone()
        if wireguard_hub.state == 'absent' and wireguard_hub.canInstall
        else None,
        log_path=DATA / 'camera-updates.log',
        times_path=DATA / 'camera-update-times.json',
    )
    camera_add.copies = camera_copies
    camera_copies.changed.connect(camera_add._update)
    transfer.camera_passwords = camera_passwords
    camera_passwords.changed.connect(transfer.changed)
    # The pilot's cloud account (owner 2026-12-21): the account, cameras and settings on every PC he signs in on.
    import meet
    from cloud_runtime import CloudAccount
    from cloud_station import StationData

    cloud_vault = WindowsCredentialSecretStore()

    def station_idle():
        # Changes from another PC are applied (and the station restarts) only on the home screen.
        return (
            s.canInstallUpdate()[0]  # never armed, recording, broadcasting or flying
            and not camera_add.shown  # a camera being added, between its flash steps too
            and not account.inFlight
            and not d.activeId
            and not rt.camera_flash.busy
            and not rt.u.busy
            and not any(camera_reflash.busy(item['id']) for item in d.items)
        )

    import armed_memory

    armed_drone = armed_memory.of_station(telemetry, account, d, group)
    telemetry.changed.connect(armed_drone.note)
    drone_armed = armed_drone.flies

    def restart_allowed():
        # An account or a group change starts the station again: never in flight, with an armed drone (also one left at
        # home with «Вийти») or while a camera is being written. Nor while another PC of the group flies over this one:
        # the hub, the group's server and the router's port go away with the station.
        return not (
            account.inFlight
            or group.why_others()
            or drone_armed()
            or rt.camera_flash.busy
            or any(camera_reflash.busy(item['id']) for item in d.items)
        )

    rt.restart_allowed = restart_allowed
    account.droneArmed = drone_armed
    account.droneSilent = armed_drone.silent
    group.flight_over = armed_drone.over
    account.othersFly = group.why_others
    cloud = CloudAccount(
        account,
        StationData(account, d, s, camera_passwords, cloud_vault, invite=lambda: group.inviteCode),
        cloud_vault,
        '' if x.first_run_acceptance_smoke else meet.base_url(),
        DATA / 'cloud-pc.json',
        idle=station_idle,
    )
    cloud.on_logout_others, cloud.sign_out = key_rotation.start, key_rotation
    cloud.this_station = group.this_node
    d.changed.connect(cloud.soon)
    camera_passwords.changed.connect(cloud.soon)
    account.changed.connect(cloud.soon)
    # Firmware licences (owner 2026-12-21): asked only right before a NEW camera is written, never in a flight.
    from licences import Licences

    licences = Licences(
        '' if x.first_run_acceptance_smoke else meet.base_url(), cloud.current_session, d, DATA / 'licences.json'
    )
    cloud.changed.connect(licences.follow)
    # The group in the cloud (plan step 3): membership, roles and the code; this PC's hub follows it on the ground.
    from cloud_groups import CloudGroup

    group.cloud = CloudGroup(
        '' if x.first_run_acceptance_smoke else meet.base_url(),
        cloud.current_session,
        ACCOUNT_DATA / 'cloud-group.json',
        idle=station_idle,
    )
    # A found camera that is already the account's or the group's is said so, never «нова» and never flashed over.
    from camera_home import CameraHome

    rt.camera_home = CameraHome(account, cloud.homes, lambda: group.cloud.group)
    cloud.homesChanged.connect(rt.camera_home.refresh)
    group.cloud.changed.connect(lambda: cloud.keep_group(group.cloud.group))
    group.cloud.changed.connect(rt.camera_home.refresh)
    camera_add.belongs = rt.camera_home.place
    cloud.changed.connect(group._cloud_follow)  # signed in later (or again): the group follows at once
    cloud.signedIn.connect(group.cloud.signed_in)
    key_rotation.follow(group.cloud.settled, lambda: account.inFlight, lambda: account.personId, group.cloud.unfinished)

    def file_invite(code):
        # The invitation code typed at the first start: once the account is in the cloud, the join request goes out by
        # itself (the owner or an admin approves; the group then appears in «Сервери»).
        if not account.createServer('member', code):
            group.setUp(account.lastCreatedId, '')

    cloud.on_invite = file_invite
    camera_reflash.licence = licences.use
    rt.camera_flash.licence = licences.use
    rt.camera_flash.network_copies = lambda: camera_flash_backup.default_root(
        getattr(getattr(rt, 'black_box', None), 'folder', None)
    )
    # «Повернути стандартну прошивку» frees the camera in the cloud too (owner 2026-12-22): sent once the stock image is
    # really on it; no internet or no sign-in = kept here and sent at the next sign-in or start.
    from camera_release import CameraRelease

    camera_release = CameraRelease(
        '' if x.first_run_acceptance_smoke else meet.base_url(),
        cloud.current_session,
        d,
        DATA / 'camera-release.json',
        group=lambda: group.cloud.group,
        proof=lambda: group.cloud.proof() if callable(getattr(group.cloud, 'proof', None)) else '',
    )
    camera_reflash.cloud_release = camera_release
    rt.camera_flash.cloud_release = camera_release
    cloud.changed.connect(camera_release.flush_later)
    camera_release.flush_later()
    # This account's cameras are in its cloud group by themselves (owner 2026-12-22): looked at after every read of the
    # group and every change of the cameras, only while the station is idle on the ground.
    from cloud_cameras import CloudCameras

    group.cloud_cameras = camera_release.cameras = CloudCameras(
        group.cloud,
        d,
        ACCOUNT_DATA / 'cloud-cameras.json',
        idle=station_idle,
        adders=group.camera_adders,
        releasing=camera_release.waiting,
    )
    group.cloud_cameras.changed.connect(group.changed)
    group.cloud.changed.connect(group.cloud_cameras.look)
    group.cloud.changed.connect(camera_prepare._soon)  # the group's list of stations changed: the cameras get it
    group.cloud.left.connect(camera_prepare.hurry)  # a station left the group: its cameras ask the cloud at once
    d.changed.connect(group.cloud_cameras.soon)
    d.deviceForgotten.connect(group.cloud_cameras.forgotten)
    # «Видалити акаунт назавжди»: this PC's part of the account's groups comes down with it.
    cloud.on_delete, account.let_go = group.leave_all_job, group.let_go
    cloud.before_delete, cloud.before_leave = group.account_flies, group.flies_now
    from starlink_runtime import StarlinkRuntime

    dish_shell = camera_passwords.shell_opener(ACCOUNT_DATA / 'camera_known_hosts')
    from starlink_runtime import open_direct

    # The dish next to the PC and the Starlink router are read straight from this PC (owner 2026-12-11, p5, M10).
    starlink_dish = StarlinkRuntime(
        d,
        connections,
        dish_shell,
        telemetry=telemetry,
        mount_path=ACCOUNT_DATA / 'starlink-mount.json',
        ground_open=open_direct,
        router_open=open_direct,
    )
    from camera_features import CameraFeaturesRuntime

    def not_armed():
        # Unknown while the flight controller talks counts as maybe armed (audit 2026-12-04); with no flight
        # controller data at all the station may still look for its port and restart the camera's video.
        tel = telemetry.telemetry or {}
        armed = tel.get('armed')
        return armed is False or (armed is None and tel.get('connected') is not True)

    camera_features = CameraFeaturesRuntime(d, connections, dish_shell)
    from camera_audio import AudioRuntime

    # The camera's microphone (owner, 2026-12-09): heard on this PC, in the recording and in the broadcast.
    camera_audio = AudioRuntime(
        d,
        connections,
        store_path=ACCOUNT_DATA / 'camera-audio.json',
        # «Звук» says why a camera sends none: an image before Uhiles 0.2.8…
        firmware_version=lambda: ((camera_features.features or {}).get('software') or {}).get('version', ''),
        # …or the sound switched off in Waybeam's settings (audio.enabled false).
        audio_enabled=lambda: ((camera_features.features or {}).get('audio') or {}).get('enabled'),
    )
    camera_features.changed.connect(camera_audio.changed)  # the version / audio.enabled read again: «Звук» anew
    camera_audio.pcm.connect(dvr_runtime.pushAudio)
    camera_audio.pcm.connect(rt.broadcast.pushAudio)
    from camera_guard import CameraGuard

    # Our small guard on the camera: network watchdog, Wi-Fi off after ARM, integrity check.
    camera_guard = CameraGuard(
        d,
        connections,
        dish_shell,
        armed=lambda: (telemetry.telemetry or {}).get('armed'),
        on_ground=not_armed,
        memory=ACCOUNT_DATA / 'camera-guard.json',
        touch=camera_touch,
        station=lambda: camera_agent._me(),  # the id its agent has on the camera
    )
    if not x.first_run_acceptance_smoke:
        camera_features.start()
        camera_guard.start()
    link_doctor = LinkDoctor(link_monitor, d, connections, starlink=starlink_dish, camera=camera_features)
    from camera_metrics import CameraMetrics

    camera_metrics = CameraMetrics(d, connections)  # what the camera really sends (the agent's report)
    if not x.first_run_acceptance_smoke:
        camera_metrics.start()
    flight_alerts.attach(camera=camera_features)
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
    from station_reach import StationReach

    # «Адреса станції» works by itself (owner 2026-12-10, «А»): the station opens the camera's port on the router
    # (UPnP / PCP / NAT-PMP), keeps it and gives it back at exit, has the camera send a test packet to the public
    # address, and says in plain words why not.
    station_reach = StationReach(
        connections,
        d,
        send_udp_probe,
        timer=not x.first_run_acceptance_smoke,
        outside=wireguard_hub.send_from_outside,  # the check from outside: a TURN relay, as the group server's port
    )
    connections.set_reach(station_reach)
    wireguard_hub.networkChanged.connect(station_reach.networkChanged)
    app._runtime_refs = app._runtime_refs + (station_reach,)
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
    armed_drone.whose = lambda: fc_link.stream_device or d.activeId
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
        # The running agent's key: a station closed or crashed in flight takes the controls back at its next start.
        vault=WindowsCredentialSecretStore(),
    )
    fc_port_bridge.agent_on = lambda: camera_agent.enabled
    # Another station flies the camera: this one logs in to it only for what it cannot watch without.
    camera_agent.group_flown = group.flying_now
    # A group of this PC the station is not on goes only when none of its cameras is flown over this PC's hub.
    group.ask_camera = lambda address: group_in_air.ask_camera(address, dish_shell, camera_agent.own_id())
    armed_drone.elsewhere.only_watches = camera_agent.video_elsewhere  # a drone only watched here is not ours
    armed_drone.alive_at = lambda c: camera_agent._status_at if c == camera_agent._device else 0.0
    armed_drone.arm_on = lambda c: (
        camera_agent.enabled and c == camera_agent._device and camera_agent._arm_switch_on()
    )
    # A camera that has only just started names nobody: that is no word about a pilot.
    armed_drone.elsewhere.flown_elsewhere = lambda c: (
        camera_agent.flown_word(c) == 'fresh' and not camera_agent.flown_unsure(c)
    )
    camera_agent.group_unsure = group.flyer_unknown
    group.holds_controls = lambda c: who_flies.holds(camera_agent, c)
    camera_agent.changed.connect(group.controlsChanged)
    connections.listed_elsewhere = camera_agent.listed_elsewhere
    connections.leave_alone = fc_link.leave_alone = camera_prepare.leave_alone = camera_agent.leave_alone
    connections.flown_by_other = camera_prepare.flown_by_other = camera_agent.flown_by_other
    connections.being_asked = camera_prepare.being_asked = camera_agent.being_asked
    camera_agent.through_open_session = inspector.through_open
    camera_agent.release_told = camera_prepare.release_told
    camera_agent.flyer_told = camera_prepare.flyer_told
    camera_prepare.flown_word = camera_agent.flown_word
    camera_prepare.ask_who_flies = camera_agent.ask_who_flies
    camera_reflash.flown_by_other = camera_agent.flown_by_other  # nobody flashes a drone in the air
    camera_guard.flown_by_other = camera_agent.flown_by_other  # ... or restarts its camera
    camera_guard.restart_held = camera_agent.restart_held
    camera_guard.answers_here = camera_agent.answers_here
    camera_reflash.flown_unsure = camera_guard.flown_unsure = camera_prepare.flown_unsure = camera_agent.flown_unsure
    camera_reflash.note_flown = camera_guard.note_flown = camera_agent.note_flown
    camera_guard.pilot_notes = camera_agent.pilot_notes
    starlink_dish.flown_elsewhere = camera_features.flown_elsewhere = camera_agent.flown_elsewhere
    starlink_dish.flyer_unknown = camera_features.flyer_unknown = camera_agent.flyer_unknown
    camera_agent.station_node = camera_prepare.own_node  # the name a camera takes this station away by
    # One pilot among the group's stations: only it gets the camera's video; the others see «Керує станція X».
    connections.video_owner = camera_agent.video_mine
    station_id['of'] = camera_agent.own_id
    d.own_station = camera_agent.own_id  # «Пристрої»: another station on the camera is said, this one is not
    # The camera's video paused on the home screen (camera_agent.pause_video): its chips stay green meanwhile.
    connections.video_paused = camera_agent.video_paused

    def agent_path_ms(device_id, host):
        # The agent measures every way to the camera each 5 s, also the ones it does not use (bench 2.1.48, bug 4: the
        # chosen one was knocked once in 5 minutes and its number stood still).
        return camera_agent.path_ms(device_id, host)

    connections.agent_path_ms = agent_path_ms

    def agent_path_age(_device_id, host):
        return camera_agent.path_age(host)

    connections.agent_path_age = agent_path_age
    camera_agent.pilot_name = lambda: account.displayName
    camera_reflash.copies.follow = camera_agent.follow_trial
    camera_features.copies_text = camera_reflash.copies.textFor
    camera_reflash.copies.changed.connect(camera_features.changed)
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
        shell=dish_shell,
        host_for=connections.control_host,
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
    video_preset_runtime = video_presets.VideoPresetsRuntime(
        video_presets.VideoPresetStore(ACCOUNT_DATA / 'video-presets.json'),
        d,
        connections,
        # Uhiles: the presets are kept on the camera, its agent takes the number of the chosen one (and runs «Авто»).
        camera_agent,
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
        camera_agent.encoder_call,
        lambda: connections.control_host(d.activeId) if d.activeId else '',
        text=camera_agent.encoder_text,
    )
    app._runtime_refs = app._runtime_refs + (key_frame,)
    import rtp_relay

    def video_damaged(relay):
        # A broken frame was hidden (owner, 2026-12-05, «А + Г»): only the active camera's video asks its camera.
        if d.activeId and connections.relay_for(d.activeId) is relay:
            wait = getattr(relay, 'key_wait_s', None)
            key_frame.damaged(wait() if wait is not None else 0.0)

    rtp_relay.DAMAGE['listener'] = video_damaged

    def video_paused():
        relay = connections.relay_for(d.activeId) if d.activeId else None
        return relay.paused() if relay is not None and hasattr(relay, 'paused') else (False, False)

    link_monitor.paused = video_paused

    def video_restarts():
        relay = connections.relay_for(d.activeId) if d.activeId else None
        return getattr(relay, 'stream_restarts', 0) if relay is not None else 0

    link_monitor.restarts = video_restarts
    from video_fec_runtime import VideoFec

    # «Захист від втрат» (owner, 2026-12-05): spare packets for the video, by the active preset, every second.
    video_fec = VideoFec(d, connections, camera_agent, video_preset_runtime, starlink=starlink_dish)
    video_fec.start()
    app._runtime_refs = app._runtime_refs + (video_fec,)
    from camera_night import CameraNight

    camera_night = CameraNight(
        d,
        connections,
        camera_agent.encoder_call,
        camera_agent.encoder_json,
    )
    from camera_pip import CameraPip

    # The drone camera's USB camera as its second camera, «Камера 2 · USB» (owner 2026-12-16): its own stream, sent only
    # while its window is open in flight; its preset, device and name kept per camera and given back when heard again.
    camera_pip = CameraPip(d, connections, camera_agent, store_path=ACCOUNT_DATA / 'camera-thermal.json')
    d.deviceForgotten.connect(camera_pip.forget)
    from second_camera import SecondCamera

    # «Камеру 2 не видно» (owner 2026-12-22): a drone that had one and does not see it any more, home and in flight.
    second_camera = SecondCamera(d, ACCOUNT_DATA / 'second-camera.json')
    d.deviceForgotten.connect(second_camera.forget)
    connections.usbVideoRead.connect(second_camera.look)
    camera_pip.answered.connect(second_camera.look_pip)
    camera_pip.remembers = second_camera.had  # the flight bar says when a camera 2 this drone had is not there
    second_camera.changed.connect(camera_pip.changed)
    from camera_thermal import ThermalRuntime

    # The USB camera's own stream (owner 2026-12-16): its own window (extra_windows) and its own file beside the
    # recording; camera_pip asks the camera for it whenever this station can show it.
    camera_thermal = ThermalRuntime(
        d, connections, ACCOUNT_DATA / 'push-video', look_ms=0 if x.first_run_acceptance_smoke else 1000
    )
    camera_thermal.pip = camera_pip
    camera_pip.thermal = camera_thermal
    camera_thermal.changed.connect(camera_pip.changed)  # «Обладнання» / «Зв’язок»: what really arrives
    extra_windows.attach_thermal(camera_thermal)
    from second_presets import SecondPresets

    # Camera 2's own presets (owner 2026-12-16): the same ladder as the main camera, its own «Авто», chosen from its row.
    second_presets = SecondPresets(camera_pip, video_preset_runtime)
    second_presets.on_big = (
        camera_agent.set_camera_two_big
    )  # the camera on the full screen comes first (owner 2026-12-24)
    camera_thermal.attach_dvr(dvr_runtime)
    from camera_zone import CameraZone

    # «Захват цілі» with the camera (owner 2026-12-16): right click / the radio's switch, a followed target (the camera's
    # tracker, the station's beside it) or a fixed point; the camera's encoder gives the frame more bits (ROI).
    camera_zone = CameraZone(d, connections, camera_agent, tracker=zone_runtime)
    camera_zone.switch_holds = controller_actions.switchHoldsCapture  # a stale target: kept only if the switch says so

    def _zone_mode(_mode=''):
        # the station's tracker follows the ground only while a followed target is held
        zone_runtime.set_active(camera_zone.wants_tracking(), *camera_zone.aim_point())

    camera_zone.trackingChanged.connect(_zone_mode)
    _zone_mode()
    from target_look import TargetLook

    # «Захват цілі» on/off, what it does and the held target's frame (owner 2026-12-11/16): the pilot's, station-wide.
    target_look = TargetLook(ACCOUNT_DATA / 'target-look.json')
    target_look.released.connect(lambda: camera_zone.clearTarget() if camera_zone.hasTarget else None)

    def _look_to_zone():
        camera_zone.setMode(target_look.mode)  # «Що робить захват»: a held target goes on in the new mode
        camera_zone.setCaptureOn(target_look.enabled)  # the camera's own tracker kept armed while a click may come

    target_look.changed.connect(_look_to_zone)
    _look_to_zone()
    from camera_picture import CameraPicture

    # «Картинка» of an Uhiles camera (owner, 2026-12-09): brightness … WDR, kept per camera, applied live and again
    # whenever its agent comes back.
    camera_picture = CameraPicture(d, connections, camera_agent, store_path=ACCOUNT_DATA / 'camera-picture.json')
    d.deviceForgotten.connect(camera_picture.forget)
    from usb_picture import UsbPicture

    # Camera 2's picture (owner 2026-12-17): the USB device's own settings, adapted to it, kept per device.
    usb_picture = UsbPicture(camera_pip, connections, camera_agent, store_path=ACCOUNT_DATA / 'usb-picture.json')
    d.deviceForgotten.connect(usb_picture.forget)
    camera_pip.changed.connect(usb_picture.changed)  # another device or camera: the rows follow at once
    from camera_gain import CameraGain

    # «Чіткість відео» follows the camera's gain (Тести 2.1.3: in the dark it doubled the sensor's noise).
    camera_gain = CameraGain(d, connections, camera_agent, poll_ms=0 if x.first_run_acceptance_smoke else 5000)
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
    link_doctor.set_kbps = lambda: video_starved.set_kbps(video_preset_runtime)
    if not x.first_run_acceptance_smoke:
        decode_probe.start()

    radio_setup = RadioSetup()
    app._runtime_refs = app._runtime_refs + (
        camera_night,
        camera_pip,
        second_camera,
        camera_thermal,
        second_presets,
        camera_zone,
        target_look,
        camera_picture,
        usb_picture,
        camera_gain,
        radio_setup,
        video_delay,
        decode_probe,
    )
    v.host_resolver = connections.host_for
    secondary.host_resolver = connections.host_for
    # Another station of this PC lets the video port go for a flight (O9). An armed drone left with «Вийти» is flown too
    # (as in restart_allowed): its pilot opens the flight again and needs his picture. Only the flown camera's port is kept.
    from video_port_desk import VideoPortDesk

    video_port_desk = VideoPortDesk(
        connections,
        lambda: rt.account.inFlight or drone_armed(),
        flown=lambda: ([d.activeId] if rt.account.inFlight else []) + ([armed_drone.device()] if drone_armed() else []),
    )
    video_port_desk.open()
    v.push_resolver = video_port_desk.url_for
    dvr_runtime.recordingChanged.connect(lambda: s.setRecordingActive(dvr_runtime.recording))
    # An update restarts the station: never on an armed drone, during a broadcast, or while a camera is flown.
    s.addUpdateBlocker('автопілот озброєний', lambda: drone_armed() and not armed_drone.silent())
    s.addUpdateBlocker(armed_drone.silent, armed_drone.silent)
    s.addUpdateBlocker('активна трансляція', lambda: rt.broadcast.active)
    s.addUpdateBlocker('триває політ', lambda: rt.account.inFlight)
    # The camera would stay half written (O18); «working» is one step's state, both end by their own time limits.
    s.addUpdateBlocker('прошивається камера', lambda: rt.camera_flash.busy or camera_reflash.writing())
    # Their drone's link and the handover go over this PC (audit 2026-12-31, U1).
    s.addUpdateBlocker('летить інша станція групи (або це ще перевіряється)', group.why_others)
    publish(rt, locals())
