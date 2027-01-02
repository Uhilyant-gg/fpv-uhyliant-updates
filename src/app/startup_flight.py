"""The station's start, part 3: the flight (broadcast video, «Авто», the black box and the flight recorder, map,
wind, landing zone, link test, reports, preflight check, «Заборона арму»)."""

import camera_only
import connections_runtime
from app_paths import ACCOUNT_DATA, PERSONAL_DATA
from key_frame import damage_pct
from startup_objects import publish
from version import VERSION, WINDOW_TITLE


def broadcast_video_available(player_state, link_lost):
    """Pushed UDP video keeps the player «playing» when packets stop: the link monitor says it is lost."""
    return str(player_state) == 'playing' and not link_lost


def build(rt):
    (
        DATA,
        app,
        broadcast,
        camera_agent,
        camera_features,
        camera_flash,
        camera_lost,
        camera_prepare,
        connections,
        controller_actions,
        d,
        diag,
        dish_shell,
        dvr_runtime,
        extra_windows,
        fc_link,
        flight_alerts,
        group,
        key_frame,
        link_doctor,
        link_monitor,
        pc_network,
        starlink_dish,
        telemetry,
        v,
        video_fec,
        video_preset_runtime,
        wireguard_hub,
        x,
    ) = (
        rt.DATA,
        rt.app,
        rt.broadcast,
        rt.camera_agent,
        rt.camera_features,
        rt.camera_flash,
        rt.camera_lost,
        rt.camera_prepare,
        rt.connections,
        rt.controller_actions,
        rt.d,
        rt.diag,
        rt.dish_shell,
        rt.dvr_runtime,
        rt.extra_windows,
        rt.fc_link,
        rt.flight_alerts,
        rt.group,
        rt.key_frame,
        rt.link_doctor,
        rt.link_monitor,
        rt.pc_network,
        rt.starlink_dish,
        rt.telemetry,
        rt.v,
        rt.video_fec,
        rt.video_preset_runtime,
        rt.wireguard_hub,
        rt.x,
    )

    def sync_broadcast_video():
        # The broadcast never opens its own connection to the camera: it encodes the main player's
        # frames (or the composed flight screen) and keeps going through a lost signal.
        # A frozen frame is never sent as live: with lost packets the viewers get «Немає сигналу з дрона».
        broadcast.setVideoAvailable(
            broadcast_video_available(v.state, link_monitor.lost or link_monitor.videoElsewhere)
        )

    v.changed.connect(sync_broadcast_video)
    link_monitor.changed.connect(sync_broadcast_video)

    from video_presets import link_loss

    auto_fed = {}  # what «Авто» was last given and the black box keeps: the loss it decides by, not camera 1's own

    def feed_auto():
        # Once a second in flight: how the link behaves, for the "Auto" video preset.
        device_id = d.activeId
        kind = connections.selected.get(device_id, '')
        status = connections.statuses.get(device_id, {}).get(kind, {})
        details = link_doctor.details
        second = getattr(rt, 'camera_thermal', None)
        # Both cameras go over one link: the camera's «Авто» decides by the loss of all their packets.
        auto_fed['linkLossPct'] = link_loss(
            details.get('lossPct', 0),
            details.get('packets', 0),
            getattr(second, 'lossPct', 0),
            getattr(second, 'packets_sent', 0),
        )
        video_preset_runtime.observe(
            {
                'linkLossPct': auto_fed['linkLossPct'],
                'lost': link_monitor.lost or link_monitor.videoElsewhere,  # no figures of a link the video does not use
                'held': link_monitor.held,  # the picture paused (a short outage): see VideoPresetsRuntime.agent_report
                'lossPct': details.get('lossPct', 0),
                'jitterMs': details.get('jitterMs', 0),
                'latencyMs': status.get('latencyMs'),
                'smoothingMs': details.get('smoothingMs', 0),
                # What came in: the presets window measures the link by it («радимо» / «канал не витягне»).
                'kbps': details.get('kbps', 0),
                'fps': link_monitor.fps,
                'starved': link_doctor.starved,  # «ЗАРАЗ» never says a bare «канал добрий» over such a picture
            }
        )
        # Packets come but no picture (a new decoder waits for a full frame): ask the camera for one, every time.
        key_frame.observe(
            0 if link_monitor.lost else damage_pct(details),
            waiting=bool(link_monitor.lost and link_doctor.code == 'no-picture'),
        )

    link_doctor.changed.connect(feed_auto)
    from flight_log import BlackBoxRuntime

    def control_state():
        # The controls over IP: 'active' (on, answered), 'silent' (on, not answered), 'off'.
        link = camera_agent.link
        if not link.get('on'):
            return 'off'
        return (link.get('state') or 'silent') if link.get('answering') else 'silent'

    from flight_verdict import Camera2Watch

    camera2_watch = Camera2Watch()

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
            'link': kind,  # the type of connection the video came by (flight_verdict: the dish matters only on its own)
            'lost': link_monitor.lost,
            'frameSize': link_monitor.frameSize,
            'latencyMs': status.get('latencyMs'),
            'verdictLevel': link_doctor.level,
            'starved': link_doctor.starved,  # the camera sends almost empty frames (video_starved)
            'verdictCode': link_doctor.code,
            'verdictText': link_doctor.text if link_doctor.level != 'ok' else '',
            'preset': video_preset_runtime.label,
            'recording': dvr_runtime.recording,
            'sound': rt.camera_audio.state,
            'windows': extra_windows.openCount,
            'autoReason': video_preset_runtime.autoReason,
            # «Підсумок польоту»: how fast telemetry and the controls came back after each outage (flight_verdict).
            'fcOk': fc_link.alive(),
            'ctrl': control_state(),
        }
        if getattr(camera_agent, 'readOnly', False):
            # Another station of the group flies this camera: no video comes here (owner 2026-12-11), no outage.
            sample['reader'] = True
        if group.serverPingMs > 0:
            sample['serverPingMs'] = group.serverPingMs
        extra = [
            w.get('fps', 0)
            for w in extra_windows.windows
            if w.get('open') and w.get('kind') == 'video' and w.get('streamKind') != 'thermal'
        ]
        if extra:
            sample['extraFps'] = extra
        # The USB camera's second stream (owner 2026-12-16): its own figures and breaks, apart from the video's.
        thermal_state = rt.camera_thermal.state() if getattr(rt, 'camera_thermal', None) is not None else ''
        if thermal_state:
            sample['thermal'] = thermal_state
        if rt.camera_pip.usbTrouble:
            sample['usbStuck'] = True  # the USB camera does not answer the drone's camera (bench 2.1.48, bug 2)
        if thermal_state:
            sample['thermalFps'] = rt.camera_thermal.fps
            sample['thermalKbps'] = rt.camera_thermal.kbps
            # What its window really showed (bench 2.1.33: packets came, 0 frames shown, «Політ без проблем»).
            shown = [
                w.get('fps', 0) for w in extra_windows.windows if w.get('open') and w.get('streamKind') == 'thermal'
            ]
            if shown:
                sample['thermalShownFps'] = shown[0]
        # Camera 2 worked and the camera can no longer run it (bench 2.1.49: «Політ без проблем» over a dead thermal
        # camera): the camera offers no stream then, so the lines above say nothing.
        thermal_open = [
            w.get('fps', 0) for w in extra_windows.windows if w.get('open') and w.get('streamKind') == 'thermal'
        ]
        if camera2_watch.look(
            device_id, bool(thermal_open), thermal_open[0] if thermal_open else 0, rt.camera_pip.cannotWhy
        ):
            sample['thermalStopped'] = True
        if wind_runtime.available:
            sample['windMs'] = wind_runtime.wind.get('speedMs')
            sample['windFromDeg'] = wind_runtime.wind.get('fromDeg')
        # The flight alerts on now: each new one is a cause in «Підсумок польоту» (flight_verdict).
        sample['alerts'] = {
            a['code']: {'level': a.get('level', ''), 'text': a.get('text', '')} for a in flight_alerts.alerts
        }
        for key in ('lossPct', 'cutPackets', 'jitterMs', 'kbps', 'smoothingMs', 'internet', 'hiddenFrames', 'frozenMs'):
            if key in details:
                sample[key] = details[key]
        sample.update(auto_fed)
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
    import threading
    import time

    import psutil

    station_process = psutil.Process()
    station_process.cpu_percent(None)
    # The station's own CPU / RAM / threads, read once a second in a thread of its own: num_threads walks every
    # process of the PC on Windows (audit after the bench run 2026-12-10); the 1-s sample only takes the last values.
    process_stats = {'cpu': None, 'ram': None, 'threads': None, 'pcCpu': None, 'pcFree': None, 'faults': None}

    def read_process_stats():
        faults = at = None
        psutil.cpu_percent(None)  # the first answer has no interval behind it
        while True:
            try:
                with station_process.oneshot():
                    memory, now = station_process.memory_info(), time.perf_counter()
                    total = getattr(memory, 'num_page_faults', None)  # Windows only
                    process_stats.update(
                        cpu=station_process.cpu_percent(None),
                        ram=memory.rss / 1048576,
                        threads=station_process.num_threads(),
                        faults=(total - faults) / (now - at) if total is not None and faults is not None else None,
                    )
                faults, at = total, now
            except psutil.Error:
                process_stats.update(cpu=None, ram=None, threads=None, faults=None)
            try:
                # The whole PC (bench 2.1.52: other programs held the station for seconds, and nothing recorded it).
                process_stats.update(pcCpu=psutil.cpu_percent(None), pcFree=psutil.virtual_memory().available / 1048576)
            except (psutil.Error, OSError):
                process_stats.update(pcCpu=None, pcFree=None)
            time.sleep(1.0)

    threading.Thread(target=read_process_stats, name='station-stats', daemon=True).start()

    def ground_dish_sample():
        # The dish next to the PC (owner 2026-12-11, p5): told apart only when it is not the drone's own dish.
        ground = starlink_dish.ground
        if not ground.get('available') or ground.get('same'):
            return {}
        status = ground.get('status') or {}
        return {
            'gDishMs': status.get('latencyMs'),
            'gDishDropPct': status.get('dropPct'),
            'gDishState': status.get('state'),
            'gDishOutage': status.get('outageText') or None,
        }

    import camera_logs

    seat = camera_logs.Seat(camera_agent.flown_elsewhere)

    def recorder_sample(slow):
        device_id = d.activeId
        link = camera_agent.link
        tel = telemetry.telemetry or {}
        if device_id:
            seat.note(device_id, tel.get('armed'))
        age = controller_actions.channelsAge()
        sample = {
            'fps': link_monitor.fps,
            'lost': link_monitor.lost if link_monitor.watching else None,
            'held': link_monitor.held,
            'ctrl': control_state(),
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
        cpu, ram, threads = process_stats['cpu'], process_stats['ram'], process_stats['threads']
        sample.update(
            {
                'lossPct': details.get('lossPct'),
                'cutPackets': details.get('cutPackets'),
                'linkLossPct': auto_fed.get('linkLossPct'),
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
                'videoPackets': fec.get('packets'),
                'lostRun': fec.get('run'),
                'lostInFrame': fec.get('runInFrame'),
                'lostGapMs': fec.get('runGapMs'),
                'relayRefused': fec.get('refused'),
                'relayFailed': fec.get('failed'),
                'relayCopies': fec.get('copies'),
                'videoVia': connections_runtime.video_via(fec.get('sender')),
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
                'dishOutage': dish.get('outageText') or None if dish else None,
                **ground_dish_sample(),
                'cpuPct': cpu,
                'ramMb': ram,
                'threads': threads,
                'pcCpuPct': process_stats['pcCpu'],
                'pcFreeMb': process_stats['pcFree'],
                'pageFaults': process_stats['faults'],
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
        def nobody_since(camera, moment):
            # Without a group the camera's own word is all there is, and enough; it is not asked for here.
            if group.grouped():
                return group.nobody_flies_since(camera, moment)
            return camera_agent.answers_here(camera) or camera_agent._who.nobody_since(camera, moment)

        known_free = camera_logs.Free(camera_agent, nobody_since)
        # After the flight: the camera's own logs, read-only, over the station's key login (when it answers).
        # The camera may have come back at another address after a hang (2026-12-09): by its id, the live connection
        # first, then its tunnel address, the record's address (a search keeps it current) and where it was seen last.
        device_id = header.get('cameraId') or ''

        def hosts():
            if not device_id:
                return []
            record = next((x for x in d.items if x.get('id') == device_id), {})
            return camera_logs.candidates(
                connections.control_host(device_id),
                *(
                    ()
                    if wireguard_hub.kept
                    else (wireguard_hub.direct_of(device_id), wireguard_hub.address_of(device_id))
                ),
                record.get('host'),
                d.last_seen_address(device_id),
            )

        def free():
            # Not in the middle of this station's next flight either.
            return not d.activeId and known_free(device_id)

        camera_logs.pull(
            folder,
            hosts,
            dish_shell,
            elsewhere=lambda: seat.leave_alone(device_id),
            free=free if seat.waits(device_id) else None,
        )

    import camera_journal
    import camera_photo

    # One login kept between the photos (asked every 10 s while the video is lost), not a new one each time.
    photo_login = camera_photo.KeptLogin(dish_shell)

    def camera_photo_now():
        # A photo from the camera itself in place of the last video frame (owner, 2026-12-09): our firmware only
        # (the station's key login); runs in link_monitor's photo thread. None = the video frame stays.
        device_id = d.activeId
        if not device_id or not connections.oursFor(device_id):
            return None
        host = connections.control_host(device_id)
        if not host:
            return None
        return photo_login.fetch(host)

    link_monitor.photo = camera_photo_now
    # Another station of the group flies the camera: its video goes there, no frames here is no loss. A handover either
    # way is looked at once, not at the monitor's next look.
    link_monitor.expected = lambda: not camera_agent.video_elsewhere(d.activeId)
    camera_agent.changed.connect(link_monitor.pilotChanged)

    def flown_camera_restart():
        """Only the flown camera's own restart explains its silence, never another camera's update."""
        return camera_journal.station_restart(device=d.activeId or '')

    link_monitor.station_restart = flight_alerts.station_restart = flown_camera_restart

    link_tape = None
    import link_recorder

    if link_recorder.wanted():  # a test day's tool, off as a rule
        link_tape = link_recorder.FlightTape(
            camera_agent,
            relay=lambda: connections.relay_for(d.activeId),
            # A station that only watches, or does not know yet who flies, sends the camera nothing.
            host=link_recorder.PilotsHost(camera_agent, lambda: d.activeId, connections.control_host),
            dish=lambda: starlink_dish.status if starlink_dish.available else {},
        )
    black_box = BlackBoxRuntime(
        flight_sample,
        flight_header,
        recorder_sample=recorder_sample,
        after_flight=pull_camera_logs,
        link_tape=link_tape,
        armed_changes=telemetry.take_armed,
    )
    wireguard_hub.networkChanged.connect(lambda: flight_recorder.event('pc-network', 'мережа ПК змінилась'))
    from video_library import VideoLibrary

    video_library = VideoLibrary(dvr_runtime, black_box)
    camera_only.MAKER.warm()  # the picture for the record while the window is minimised: its slow first time is now
    from map_marks import MapMarksRuntime

    map_marks = MapMarksRuntime(PERSONAL_DATA / 'map-marks.json')
    from flight_track import FlightTrackRuntime

    flight_track = FlightTrackRuntime(telemetry)
    camera_lost.watch(flight_track)  # «Втрачено» notes the drone's last position from it, also after the flight
    from wind import WindRuntime

    wind_runtime = WindRuntime(telemetry, fallback=lambda: starlink_dish.position)
    from landing_zone import LandingZoneRuntime

    landing_zone_runtime = LandingZoneRuntime(telemetry, wind_runtime)
    # OSD «Скільки ще летіти» and the compass tape with the map's points (read-only, from the telemetry).
    from flight_time_left import FlightTimeLeftRuntime
    from osd_compass import OsdCompassRuntime

    flight_time_left = FlightTimeLeftRuntime(
        telemetry, lambda: rt.s.alertThresholds, source=lambda: rt.fc_link.stream_device
    )
    osd_compass = OsdCompassRuntime(telemetry, map_marks)
    osd_compass.wind_forecast = lambda: wind_runtime.wind  # the controller's own wind (ArduPilot WIND) comes first
    osd_compass.landing = lambda: landing_zone_runtime.prediction
    # The tape's heading without a compass or GPS on the drone: its Starlink dish less the mount angle.
    osd_compass.dish_heading = lambda: starlink_dish.droneHeading
    osd_compass.fc_trusted = lambda: flight_track.fcHeadingTrusted
    from map_tiles import MapTilesRuntime, default_look_path

    map_tiles = MapTilesRuntime(
        DATA / 'map-tiles',
        telemetry,
        serve=not x.first_run_acceptance_smoke,
        fallback=lambda: starlink_dish.position,
        look_path=default_look_path(),
        qt_cache=DATA / 'map-cache',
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
            for key in ('lossPct', 'cutPackets', 'jitterMs', 'smoothingMs'):
                if key in details:
                    sample[key] = details[key]
        return sample

    from dns_ping import DnsPingRuntime

    dns_ping = DnsPingRuntime()
    link_test = LinkTestRuntime(link_test_sample, probe=lambda: connections.probeSelected(d.activeId))
    # «Польотні логи» → «Звіти» and the silent check at «Почати політ» (owner, 2026-12-05, «менше кнопок»).
    from preflight_check import PreflightCheck
    from station_reports import StationReports

    station_reports = StationReports(
        DATA / 'reports', DATA / 'crash-reports', diagnostics=diag, version=VERSION, background=True
    )
    station_reports.watch_camera_flash(camera_flash)
    station_reports.watch_flight(black_box, link_doctor)
    group.reports = station_reports  # a failed group creation leaves its real reason there
    camera_agent.reports = station_reports  # every handover / takeover of a drone between the group's stations
    # «Камера зникла»: the station's last actions on a camera that stopped answering (owner, 2026-12-07, «А + Б»).
    from camera_blackbox import CameraBlackBox

    camera_black_box = CameraBlackBox(station_reports, dish_shell, boots_file=DATA / 'camera-boots.json')

    def flown_from_another_station(host):
        # An address no saved camera has any more is the open camera's (its tunnel's, after a silence): not «nobody's».
        device_id = rt.connections.device_at(host) or d.activeId
        # ... and with no camera open either it is not known whose it is, so nor who flies it: no login.
        return not device_id or camera_agent.flown_elsewhere(device_id) or camera_agent.leave_alone(device_id)

    camera_black_box.leave_alone = flown_from_another_station
    starlink_dish.outageSeen.connect(black_box.noteStarlink)  # the dishes' outages in «Підсумок польоту» (p2)
    # The dish's update / reboot-required ban (owner 2026-12-16): the station's events and the flight's black box.
    starlink_dish.safetyChanged.connect(black_box.noteStarlinkSafety)
    starlink_dish.safetyChanged.connect(
        lambda e: diag.events.record(
            'starlink', 'warning' if e.get('reason') else 'info', str(e.get('text') or ''), detail=dict(e)
        )
    )
    camera_black_box.cameraEvent.connect(black_box.noteCamera)  # «камера зависла…» in «Підсумок польоту»
    camera_black_box.cameraEvent.connect(flight_alerts.cameraEvent)  # «Камера перезапустилась сама»
    if getattr(rt, 'camera_pip', None) is not None:
        camera_black_box.cameraEvent.connect(rt.camera_pip.cameraEvent)  # back: camera 2 asked for again at once
        rt.second_camera.noted.connect(
            lambda text, found: diag.events.record('camera2', 'info', text, detail=dict(found))
        )
    if not x.first_run_acceptance_smoke:
        camera_black_box.start()
    # Where the drone's coordinates come from; a drone without GPS gets no «GPS: немає фіксу» (owner 2026-12-10).
    from gps_source import GpsSource

    gps_source = GpsSource(
        telemetry=lambda: telemetry.telemetry or {},
        devices=d,
        starlink_position=lambda: starlink_dish.position,
        starlink_seen=lambda: bool(starlink_dish.available),
        starlink_help=lambda: starlink_dish.locationHelp,
        path=ACCOUNT_DATA / 'gps-ignore.json',
        timer=not x.first_run_acceptance_smoke,
    )
    d.deviceForgotten.connect(gps_source.forget)
    flight_alerts.attach(gps=gps_source)  # «GPS втрачено» only for a drone that had GPS, not with Starlink
    flight_track.fallback = gps_source.fallback  # the trail and the take-off point from Starlink without GPS
    # The compass marks and the OSD «ДОДОМУ» from the drone's Starlink dish without a GPS fix.
    osd_compass.fallback = gps_source.fallback
    osd_compass.home_fallback = lambda: (
        (flight_track.homeLatitude, flight_track.homeLongitude) if flight_track.hasHome else None
    )
    # Without a GPS fix the dish's position is the drone's: asked every few seconds, not every 30 s.
    starlink_dish.fast_location = lambda: gps_source.source != 'gps'
    preflight_check = PreflightCheck(
        link_test,
        telemetry=lambda: telemetry.telemetry or {},
        starlink=lambda: starlink_dish.safety,
        reports=station_reports,
        gps_quiet=lambda: gps_source.quiet,
        gps=lambda: gps_source.state,
        cell_low=lambda: rt.s.alertThresholds['cellVoltageMin'],
    )
    preflight_check.problemFound.connect(lambda: black_box.notePreflight(preflight_check.problems))
    # «Заборона арму» (owner, 2026-12-08): a critical problem = red «Обладнання» + the arm switch held low (control on).
    from arm_block import ArmBlock, ArmHold

    arm_block = ArmBlock(
        problems=lambda: preflight_check.problems,
        prepare_block=lambda: camera_prepare.armBlockFor(d.activeId) if d.activeId else {},
        video_lost=lambda: bool(link_monitor.watching and link_monitor.lost),
        telemetry=lambda: telemetry.telemetry or {},
        camera_temp=lambda: ((camera_features.features or {}).get('health') or {}).get('tempC'),
        gps=lambda: gps_source.state,
        starlink=lambda: starlink_dish.safety,
        restarting=lambda: link_monitor.rebooting,
        video_wait=link_monitor.video_wait,
        switches=camera_agent.named_switches,
    )
    camera_agent.arm_hold = ArmHold(arm_block.hold_reason)
    # The message line says when the radio's control starts, stops or is lost (owner 2026-12-16, «5Б»).
    from control_notice import ControlNotice

    control_notice = ControlNotice(
        camera_agent,
        controller_actions.radio_port,
        record=lambda level, text: diag.events.record('control', level, text),
        black_box=black_box.noteControl,
        timer=not x.first_run_acceptance_smoke,
        restarting=lambda: link_monitor.cameraRestarting,
    )
    # «Обладнання» (owner 2026-12-10): trends with an early warning, and the station's own safe fixes.
    from hardware_autofix import HardwareAutoFix
    from hardware_trends import HardwareTrends

    hardware_trends = HardwareTrends(
        cell_low=lambda: rt.s.alertThresholds['cellVoltageMin'],
        camera_temp=lambda: ((camera_features.features or {}).get('health') or {}).get('tempC'),
        telemetry=lambda: telemetry.telemetry or {},
        timer=not x.first_run_acceptance_smoke,
    )
    hardware_autofix = HardwareAutoFix(
        d,
        camera_agent,
        camera_prepare,
        fc_link,
        armed=lambda: (telemetry.telemetry or {}).get('armed'),
        timer=not x.first_run_acceptance_smoke,
    )
    # The PC stays on for the whole flight (owner, 2026-12-10): no sleep, no dark screen, no Windows Update restart.
    from pc_power import PcPowerRuntime

    pc_power = PcPowerRuntime()
    if not x.first_run_acceptance_smoke:
        pc_power.start()
    # «Зв’язок» (owner 2026-12-10): the last minute's graph + «зв’язок погіршується», and the fixes the station
    # makes by itself (firewall once on the ground, the router's port, WireGuard, the PC's new network).
    from link_autofix import LinkAutoFix
    from link_watch import LinkWatch

    link_watch = LinkWatch(link_doctor, link_monitor, d, connections, timer=not x.first_run_acceptance_smoke)
    link_watch.second = getattr(rt, 'camera_thermal', None)  # camera 2's own lines (owner 2026-12-16)
    # «Графіки потоків» (owner 2026-12-16): presets' targets, the group server's ping, the camera's temperature.
    link_watch.presets = getattr(rt, 'video_preset_runtime', None)
    link_watch.second_presets = getattr(rt, 'second_presets', None)
    link_watch.group = getattr(rt, 'group', None)
    link_watch.camera = getattr(rt, 'camera_features', None)
    # The flight bar's «Керування», «Відео», the one message, the line and the tones (owner's design 2026-12-23).
    from link_panel_runtime import LinkPanelRuntime

    link_panel = LinkPanelRuntime(
        link_monitor,
        link_doctor,
        camera_agent.command_watch,
        key=lambda: (connections.selected.get(d.activeId, ''), video_preset_runtime.label),
        store_path=ACCOUNT_DATA / 'link-panel.json',
        timer=not x.first_run_acceptance_smoke,
    )
    link_autofix = LinkAutoFix(
        d,
        connections,
        link_monitor,
        firewall=rt.video_firewall,
        reach=rt.station_reach,
        hub=wireguard_hub,
        follow=rt.camera_follow,
        flying=lambda: link_doctor._active,
        timer=not x.first_run_acceptance_smoke,
    )
    app._runtime_refs = app._runtime_refs + (
        link_watch,
        link_panel,
        link_autofix,
        starlink_dish,
        camera_features,
        arm_block,
        hardware_trends,
        hardware_autofix,
        pc_power,
        black_box,
        link_test,
        station_reports,
        camera_black_box,
        control_notice,
        preflight_check,
        gps_source,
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
    publish(rt, locals())
