"""The station's start, part 4: what QML sees (context properties and the flight controller's OSD picture)."""

from version import DEV_STATION, WINDOW_TITLE


def expose(rt):
    ctx = rt.e.rootContext()
    # The station's logo over the video (owner 2026-12-09), kept for the station (osd_logo).
    from app_paths import ACCOUNT_DATA
    from osd_logo import OsdLogo

    rt.osd_logo = OsdLogo(ACCOUNT_DATA)
    ctx.setContextProperty('osdLogo', rt.osd_logo)
    for name, obj in [
        ('station', rt.s),
        ('devicesModel', rt.d),
        ('videoRuntime', rt.v),
        ('secondaryVideoRuntime', rt.secondary),
        ('videoWorkspaceRuntime', rt.video),
        ('streamWorkspace', rt.streams),
        ('cameraFlash', rt.camera_flash),
        ('cameraCredentials', rt.credentials),
        ('cameraPresets', rt.presets),
        ('cameraPresetExecutor', rt.presetexec),
        ('linkDiagnostics', rt.links),
        ('stationBackup', rt.backup),
        ('dataTransfer', rt.transfer),
        ('cloudAccount', rt.cloud),
        ('keyRotation', rt.key_rotation),
        ('licences', rt.licences),
        ('cameraPasswords', rt.camera_passwords),
        ('pairingRegistry', rt.pairing),
        ('mavlinkRuntime', rt.m),
        ('mspSerial', rt.msp_serial),
        ('crsfSerial', rt.crsf_serial),
        ('telemetryRuntime', rt.telemetry),
        ('vehicleRuntime', rt.vehicle),
        ('timelineRuntime', rt.timeline),
        ('displayRuntime', rt.display_runtime),
        ('updater', rt.u),
        ('diagnosticsRuntime', rt.diag),
        ('controllerRuntime', rt.controller),
        ('flightAlerts', rt.flight_alerts),
        ('controlNotice', rt.control_notice),
        ('dvrRuntime', rt.dvr_runtime),
        ('broadcastRuntime', rt.broadcast),
        ('linkMonitor', rt.link_monitor),
        ('armBlock', rt.arm_block),
        ('hardwareTrends', rt.hardware_trends),
        ('hardwareAutoFix', rt.hardware_autofix),
        ('pcPower', rt.pc_power),
        ('linkDoctor', rt.link_doctor),
        ('linkWatch', rt.link_watch),
        ('linkAutoFix', rt.link_autofix),
        ('cameraFollow', rt.camera_follow),
        ('udpCheck', rt.udp_test),
        ('stationReach', rt.station_reach),
        ('pcNetwork', rt.pc_network),
        ('videoFirewall', rt.video_firewall),
        ('extraWindows', rt.extra_windows),
        ('zoneTracker', rt.zone_runtime),
        ('starlinkDish', rt.starlink_dish),
        ('cameraFeatures', rt.camera_features),
        ('cameraAudio', rt.camera_audio),
        ('blackBox', rt.black_box),
        ('linkTest', rt.link_test),
        ('videoLibrary', rt.video_library),
        ('stationReports', rt.station_reports),
        ('preflightCheck', rt.preflight_check),
        ('gpsSource', rt.gps_source),
        ('dnsPing', rt.dns_ping),
        ('mapMarks', rt.map_marks),
        ('windRuntime', rt.wind_runtime),
        ('landingZoneRuntime', rt.landing_zone_runtime),
        ('flightTimeLeft', rt.flight_time_left),
        ('osdCompass', rt.osd_compass),
        ('mapTiles', rt.map_tiles),
        ('fcLink', rt.fc_link),
        ('controllerActions', rt.controller_actions),
        ('cameraNight', rt.camera_night),
        ('cameraPip', rt.camera_pip),
        ('secondCamera', rt.second_camera),
        ('secondPresets', rt.second_presets),
        ('cameraZone', rt.camera_zone),
        ('targetLook', rt.target_look),
        ('cameraPicture', rt.camera_picture),
        ('usbPicture', rt.usb_picture),
        ('cameraGain', rt.camera_gain),
        ('radioSetup', rt.radio_setup),
        ('videoDelay', rt.video_delay),
        ('fcPortBridge', rt.fc_port_bridge),
        ('cameraGuard', rt.camera_guard),
        ('cameraMetrics', rt.camera_metrics),
        ('cameraAgent', rt.camera_agent),
        ('cameraLost', rt.camera_lost),
        ('wireguardHub', rt.wireguard_hub),
        ('cameraPrepare', rt.camera_prepare),
        ('cameraReflash', rt.camera_reflash),
        ('cameraAdd', rt.camera_add),
        ('videoPresets', rt.video_preset_runtime),
        ('videoFec', rt.video_fec),
        ('connectionsRuntime', rt.connections),
        ('uiPreferences', rt.ui_preferences),
        ('osdPresets', rt.osd_presets),
        ('fcOsd', rt.msp.displayport),
        ('account', rt.account),
        ('changelog', rt.changelog),
        ('groupServer', rt.group),
        ('setupScreen', rt.setup_screen),
        ('flightTrack', rt.flight_track),
    ]:
        ctx.setContextProperty(name, obj)
    ctx.setContextProperty('appWindowTitle', WINDOW_TITLE)
    ctx.setContextProperty('appDevStation', DEV_STATION)
    ctx.setContextProperty('mapTilesDir', str(rt.DATA / 'map-cache'))
    # The flight controller's OSD as one picture, drawn in Qt's image-loading thread (owner, 2026-12-07, «А»).
    # Its look (owner, 2026-12-08): real OSD font sheets (osd_fonts), read in that thread when first needed.
    from osd_displayport import image_provider

    fc_osd_images = image_provider(rt.msp.displayport)
    rt.e.addImageProvider('fcosd', fc_osd_images)
    rt.fc_osd_images = fc_osd_images
    # The station's tiles in the same OSD font (owner 2026-12-09), short Latin lines (OsdOverlay.osdLine).
    from osd_displayport import text_image_provider

    rt.e.addImageProvider('osdtext', text_image_provider(rt.msp.displayport))
    ctx.setContextProperty('osdTextFont', True)
