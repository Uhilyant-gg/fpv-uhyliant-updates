import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import QtMultimedia
import QtCore
import Uhyliant.Video

ApplicationWindow {
    id: w
    visible: true
    visibility: Window.Maximized
    flags: Qt.Window | Qt.FramelessWindowHint
    minimumWidth: 1024
    minimumHeight: 640
    color: theme.bg
    title: appWindowTitle
    Theme {
        id: theme
    }
    property color fg: theme.text
    property color sub: theme.textDim
    property color line: theme.line
    property color green: theme.ok
    property color blue: theme.accent
    property color amber: theme.warn
    property color red: theme.bad
    font.family: theme.font
    font.pixelSize: 14
    palette.window: theme.surface
    palette.windowText: theme.text
    palette.text: theme.text
    palette.buttonText: theme.text
    palette.button: theme.surface2
    palette.base: theme.surface
    palette.alternateBase: theme.surface2
    palette.mid: theme.lineStrong
    palette.midlight: theme.hover
    palette.dark: theme.lineStrong
    palette.light: theme.hover
    palette.shadow: theme.scrim
    palette.highlight: theme.accent
    palette.highlightedText: theme.onAccent
    palette.placeholderText: theme.textFaint
    palette.toolTipBase: theme.surface2
    palette.toolTipText: theme.text
    property bool connected: devicesModel.activeName !== ""
    property bool primaryDetached: false
    property bool secondaryDetached: false
    property string displayFallbackNotice: ""
    property string selectedStreamId: streamWorkspace.state.primaryId || ""
    property string secondaryStreamId: streamWorkspace.state.secondaryId || ""
    readonly property bool pipEnabled: videoWorkspaceRuntime.pipEnabled
    property bool setupMode: setupScreen.active
    // The side windows open now, oldest first (SideSheet.qml): the last one is at the right edge, the one before
    // it to its left (owner, 2026-12-05). At most two, and one when two would be narrower than 420 px each.
    property var sideSheets: []
    function sideSheetOpened(sheet) {
        var order = sideSheets.filter(function (s) {
            return s !== sheet;
        });
        order.push(sheet);
        var fits = Math.floor((w.width - 32) / 2) >= 420 ? 2 : 1;
        var older = order.slice(0, Math.max(0, order.length - fits));
        sideSheets = order.slice(order.length - Math.min(order.length, fits));
        for (var i = 0; i < older.length; i++)
            older[i].close();
        w.rememberSheets();
    }
    function sideSheetClosed(sheet) {
        sideSheets = sideSheets.filter(function (s) {
            return s !== sheet;
        });
        w.rememberSheets();
    }
    // The station remembers the screen as the pilot left it (owner, 2026-12-08): what the flight screen had open
    // comes back when it opens again, also after a restart. Never what the station itself closes on the way out.
    readonly property var prefs: typeof uiPreferences !== "undefined" && uiPreferences !== null ? uiPreferences : null
    property bool closingDown: false
    property bool restoringScreen: false
    function rememberSheets() {
        if (!prefs || closingDown || restoringScreen || pages.currentIndex !== 1)
            return;
        prefs.remember("openSheets", sideSheets.map(function (s) {
            return s.objectName;
        }));
    }
    // A block on the flight bar opens its window and closes it again on a second click.
    function toggleSheet(sheet) {
        if (sheet.opened)
            sheet.close();
        else
            sheet.open();
    }
    // The flight screen opens: the side windows, the hidden flight bar and the main video's own Windows window as
    // they were. Settings that act on the drone (control over IP, recording, LIVE) are never among them.
    function restoreFlightScreen() {
        if (!prefs)
            return;
        var ui = prefs.ui;
        w.restoringScreen = true;
        var sheets = {
            "videoPresetsPopup": videoPresetsPopup,
            "hardwarePopup": hardwarePopup,
            "controllerSidePopup": controllerSidePopup,
            "connectionPopup": connectionPopup,
            "starlinkPopup": starlinkPopup
        };
        var names = ui.openSheets || [];
        for (var i = 0; i < names.length; i++)
            if (sheets[names[i]] && !sheets[names[i]].opened)
                sheets[names[i]].open();
        w.restoringScreen = false;
        if (!w.videoFull && ui.flightBarHidden === true)
            w.flightBarHidden = true;
        if (!w.setupMode && ui.mainDetached === true && Qt.application.screens.length > 1)
            w.primaryDetached = true;
    }
    onClosing: closingDown = true
    onPrimaryDetachedChanged: if (prefs && !closingDown && !restoringScreen && pages.currentIndex === 1 && !setupMode)
        prefs.remember("mainDetached", primaryDetached)
    onSetupModeChanged: {
        w.mainSource = -1;
        extraWindows.setDemo(setupMode);
        if (setupMode || w.connected)
            extraWindows.restoreSession();
    }
    // Setting up the flight screen: only the OSD gets still sample numbers (setup_screen.py); everything else
    // (the flight bar, «Зв’язок», «Обладнання», the map) shows what the station really has (owner, 2026-12-05).
    property var t: setupMode ? setupScreen.telemetry : telemetryRuntime.fields
    property var vd: setupMode ? setupScreen.video : videoRuntime.diagnostics
    property var sd: secondaryVideoRuntime.diagnostics
    property var ext: linkDiagnostics.externalNavigation
    property var net: linkDiagnostics.network
    property int videoRecoveryCount: 0
    property int secondaryRecoveryCount: 0
    // Keys 1…0 act on the stream on the big screen (owner, 2026-12-02): the main one, or the window swapped in.
    readonly property int keysChannel: {
        if (mainSource < 0)
            return 0;
        var win = extraWindows.windows[mainSource] || {};
        return win.channel === undefined ? -1 : win.channel;
    }
    function choosePreset(key) {
        if (keysChannel >= 0)
            videoPresets.chooseFor(keysChannel, key);
    }
    function val(v, suffix, digits) {
        return v === undefined || v === null ? "--" : Number(v).toFixed(digits === undefined ? 0 : digits) + (suffix || "");
    }
    function stopPrimary() {
        videoRecovery.stop();
        player.stop();
        player.source = "";
        videoRuntime.stop();
        videoRecoveryCount = 0;
    }
    function stopSecondary() {
        secondaryRecovery.stop();
        secondaryPlayer.stop();
        secondaryPlayer.source = "";
        secondaryVideoRuntime.stop();
        secondaryRecoveryCount = 0;
    }
    // Additional windows (up to three, opened by the pilot with "+"). A window and the main video
    // change places at once: each player keeps its own output and only the outputs move.
    property int mainSource: -1
    function swapWithWindow(i) {
        var win = extraWindows.windows[i];
        if (!win || !win.open || win.detached || win.fullscreen)
            return;
        mainSource = (mainSource === i) ? -1 : i;
        extraWindows.touch(i);
    }
    function swapWindows() {
        var i = extraWindows.lastUsed;
        if (i >= 0)
            swapWithWindow(i);
    }
    Connections {
        target: extraWindows
        function onChanged() {
            if (w.mainSource >= 0) {
                var win = extraWindows.windows[w.mainSource];
                if (!win || !win.open || win.detached || win.fullscreen)
                    w.mainSource = -1;
            }
        }
    }
    function setPip(enabled) {
        var requested = enabled && streamWorkspace.state.pipAvailable;
        videoWorkspaceRuntime.setPipEnabled(requested);
        if (!requested)
            stopSecondary();
        else
            startSecondary();
    }
    function connectDevice(id) {
        var item = null;
        for (var i = 0; i < devicesModel.items.length; i++) {
            if (devicesModel.items[i].id === id) {
                item = devicesModel.items[i];
                break;
            }
        }
        if (!item || item.onboardingState !== "ready")
            return;
        stopPrimary();
        setPip(false);
        devicesModel.setActive(id);
        mainZoom.showView(extraWindows.mainZoom);  // this camera's zoom as the pilot left it
        timelineRuntime.recordEvent("camera-selected");
        streamWorkspace.autoSelect();
        if (devicesModel.activeName !== "" && streamWorkspace.state.primaryId !== "")
            startSelected();
    }
    function disconnectDevice() {
        w.restoringScreen = true;  // the station puts it back: the pilot's choice stays for the next flight
        primaryDetached = false;
        w.restoringScreen = false;
        secondaryDetached = false;
        stopPrimary();
        setPip(false);
        videoWorkspaceRuntime.stopAll();
        devicesModel.clearActive();
        streamWorkspace.autoSelect();
    }
    function openFirmwareFor(deviceId) {
        devices.close();
        firmwarePopup.open();
        Qt.callLater(function () {
            if (firmwarePanelLoader.item)
                firmwarePanelLoader.item.selectDevice(deviceId);
        });
    }
    function openOsdSettings() {
        if (!osdSettingsLoader.active) {
            osdSettingsLoader.active = true;
            Qt.callLater(openOsdSettings);
            return;
        }
        osdSettingsPopup.open();
    }
    function startSelected() {
        stopPrimary();
        if (connected && selectedStreamId !== "" && videoWorkspaceRuntime.preparePrimary(selectedStreamId)) {
            player.source = videoRuntime.url;
            player.play();
        }
        if (pipEnabled)
            startSecondary();
    }
    function startSecondary() {
        stopSecondary();
        if (pipEnabled && connected && secondaryStreamId !== "" && videoWorkspaceRuntime.prepareSecondary(secondaryStreamId)) {
            secondaryPlayer.source = secondaryVideoRuntime.url;
            secondaryPlayer.play();
        }
    }
    function rebuildPlayback() {
        var wasPlaying = player.playbackState === MediaPlayer.PlayingState || videoRuntime.streamId !== "";
        var keepPip = pipEnabled && streamWorkspace.state.pipAvailable;
        stopPrimary();
        stopSecondary();
        if (wasPlaying)
            startSelected();
        if (keepPip && streamWorkspace.state.pipAvailable) {
            videoWorkspaceRuntime.setPipEnabled(true);
            startSecondary();
        }
    }
    function recoverPrimary() {
        if (!connected || videoRuntime.url === "")
            return;
        videoRecoveryCount++;
        videoRecovery.interval = videoRecoveryCount < 10 ? 1000 : 2000;
        player.stop();
        if (videoRuntime.reconnect()) {
            player.source = "";
            player.source = videoRuntime.url;
            player.play();
        } else
            videoRecovery.start();
    }
    function recoverSecondary() {
        if (!pipEnabled || secondaryVideoRuntime.url === "")
            return;
        secondaryRecoveryCount++;
        secondaryRecovery.interval = secondaryRecoveryCount < 10 ? 1000 : 2000;
        secondaryPlayer.stop();
        if (secondaryVideoRuntime.reconnect()) {
            secondaryPlayer.source = "";
            secondaryPlayer.source = secondaryVideoRuntime.url;
            secondaryPlayer.play();
        } else
            secondaryRecovery.start();
    }
    onPipEnabledChanged: if (!pipEnabled) {
        secondaryDetached = false;
        secondaryRecovery.stop();
        secondaryPlayer.stop();
        secondaryPlayer.source = "";
        secondaryRecoveryCount = 0;
    }
    LowLatencyPlayer {
        id: player
        primary: true  // its pulled video gives the link figures and the spares for the video
        videoOutput: primaryDetached ? detachedPrimaryVideoOut : videoOut
        onPlayingChanged: {
            timelineRuntime.observe("primary-video", player.playing ? "playing" : "stopped");
            if (player.playing) {
                videoRecovery.stop();
                videoRecoveryCount = 0;
                videoRuntime.markPlaying();
            } else if (videoRuntime.state === "playing") {
                videoRuntime.markStalled("Основний відеопотік несподівано зупинився.");
                videoRecovery.restart();
            }
        }
        onErrorOccurred: function (error, errorString) {
            videoRuntime.playbackError(errorString);
            if (videoRuntime.streamId !== "")
                videoRecovery.restart();
        }
    }
    property bool dvrVideoAvailable: connected && player.playbackState === MediaPlayer.PlayingState
    onDvrVideoAvailableChanged: dvrRuntime.setVideoAvailable(dvrVideoAvailable)
    Item {
        Component.onCompleted: account.setInFlight(w.connected)
    }
    onConnectedChanged: {
        account.setInFlight(connected);
        if (!connected) {
            dvrRuntime.stop();
            extraWindows.suspend();  // the windows come back as they were when the drone is here again
            w.mainSource = -1;
            connectionsRuntime.resumeListening();
        } else {
            connectionsRuntime.pauseListening();
            // The flight screen as the pilot left it last time (owner, 2026-12-08), also after a restart.
            if (!setupMode) {
                extraWindows.restoreSession();
                mainZoom.showView(extraWindows.mainZoom);
            }
        }
    }
    function attachDvrSink() {
        var sink = player.videoOutput ? player.videoOutput.videoSink : null;
        dvrRuntime.setVideoSink(sink);
        broadcastRuntime.setVideoSink(sink);
        linkMonitor.setVideoSink(sink);
        videoDelay.setVideoSink(sink);
    }
    property bool linkWatchActive: connected
    // The ping to the well-known DNS servers by itself every 30 s on the flight screen (owner, 2026-12-05: «пінг до
    // відомих днс залиш»): the «Інтернет» link of «Зв’язок» shows it, no button.
    Timer {
        objectName: "dnsPingTimer"
        interval: 30000
        repeat: true
        triggeredOnStart: true
        running: w.linkWatchActive && !w.setupMode
        onTriggered: if (!dnsPing.running)
            dnsPing.run()
    }
    // The drone's way on the map is kept for the whole time on the flight screen.
    property bool trackActive: connected
    onTrackActiveChanged: flightTrack.setActive(trackActive)
    onLinkWatchActiveChanged: {
        linkMonitor.setActive(linkWatchActive);
        if (typeof armBlock !== "undefined" && armBlock !== null) armBlock.setActive(linkWatchActive);
        linkDoctor.setActive(linkWatchActive);
        controllerActions.setActive(linkWatchActive);
        starlinkDish.setActive(linkWatchActive);
        cameraAudio.setActive(linkWatchActive);
        blackBox.setActive(linkWatchActive);
        windRuntime.setActive(linkWatchActive);
        mapTiles.setActive(linkWatchActive);
        fcLink.setActive(linkWatchActive);
        // «Зв’язок» as a chain (owner, 2026-12-05): the PC's network is watched for the whole flight, not only while
        // the window is open, so the «ПК» link and the bar can say when the PC's own Wi-Fi or cable is gone.
        pcNetwork.setActive(linkWatchActive);
        udpCheck.setFlying(linkWatchActive);  // the real UDP test (SSH to the camera) only on the ground
        if (linkWatchActive) {
            flightAlerts.resetSession();
            flightSummaryPopup.close();
            flightOkNotice.close();
        } else {
            preflightCheck.stop();
        }
    }
    Connections {
        target: linkDoctor
        function onOutageRecorded(text) {
            blackBox.noteOutage(text);
        }
    }
    Connections {
        target: controllerActions
        function onSwapRequested() {
            // A USB camera's small picture on the drone's camera (our firmware): the camera swaps the two.
            if (typeof cameraPip !== "undefined" && cameraPip !== null && cameraPip.supported && cameraPip.enabled)
                cameraPip.swap();
            else
                w.swapWindows();
        }
        function onActionRequested(key, pos) {
            w.controllerAction(key, pos);
        }
        function onActionValue(key, v) {
            if (key === "zoom")
                mainZoom.setFactor(1 + v * (mainZoom.maxFactor - 1));
        }
    }
    // The controller's switches in flight (the «Пульт» panel): what each one does.
    function controllerAction(key, pos) {
        if (key === "pip") {
            // A USB camera on the drone's camera (our firmware): the switch shows/hides its small picture.
            if (typeof cameraPip !== "undefined" && cameraPip !== null && cameraPip.supported) {
                cameraPip.setEnabled(pos > 0);
                return;
            }
            var src = (extraWindows.sources || []).filter(function (s) {
                return s.kind !== "map";
            })[0];
            if (!src)
                return;
            if (pos > 0 && src.slot < 0)
                extraWindows.open(src.id);
            else if (pos === 0 && src.slot >= 0)
                extraWindows.close(src.slot);
        } else if (key === "ircut") {
            if (pos === 2)
                cameraNight.setNight(true);
            else if (pos === 0)
                cameraNight.setNight(false);
        } else if (key === "preset") {
            if (pos === 0) {
                videoPresets.chooseFor(0, "1");
                return;
            }
            var rows = (videoPresets.presetsFor(0) || []).filter(function (r) {
                return r.key !== "1" && !r.unavailable && !r.heavy;
            });
            if (rows.length)
                videoPresets.chooseFor(0, rows[Math.min(pos - 1, rows.length - 1)].key);
        } else if (key === "rec") {
            var on = dvrRuntime.recording;
            if ((pos === 2) !== on && (pos === 2 || pos === 0)) {
                dvrRuntime.toggle();
            }
        }
    }
    Connections {
        target: linkDoctor
        function onRetryNeeded() {
            w.recoverPrimary();
        }
    }
    Connections {
        target: linkMonitor
        function onRetryNeeded() {
            if (!videoRecovery.running)
                w.recoverPrimary();
        }
    }
    Connections {
        target: player
        function onVideoOutputChanged() {
            w.attachDvrSink();
        }
    }
    property string dvrCameraName: devicesModel.activeName
    onDvrCameraNameChanged: dvrRuntime.setCameraName(dvrCameraName)
    Connections {
        target: dvrRuntime
        function onStatusChanged() {
            if (dvrRuntime.status !== "") {
                dvrNotice.text = dvrRuntime.status;
                dvrNoticeTimer.restart();
            }
        }
    }
    Component.onCompleted: {
        attachDvrSink();
        dvrRuntime.setCameraName(devicesModel.activeName);
        dvrRuntime.setVideoAvailable(dvrVideoAvailable);
    }
    Timer {
        id: dvrNoticeTimer
        interval: 6000
        onTriggered: dvrNotice.text = ""
    }
    LowLatencyPlayer {
        id: secondaryPlayer
        videoOutput: secondaryDetached ? detachedSecondaryVideoOut : secondaryVideoOut
        onPlayingChanged: {
            timelineRuntime.observe("secondary-video", playing ? "playing" : "stopped");
            if (playing) {
                secondaryRecovery.stop();
                secondaryRecoveryCount = 0;
                secondaryVideoRuntime.markPlaying();
            } else if (pipEnabled && secondaryVideoRuntime.state === "playing") {
                secondaryVideoRuntime.markStalled("Додатковий відеопотік несподівано зупинився.");
                secondaryRecovery.restart();
            }
        }
        onErrorOccurred: function (error, errorString) {
            secondaryVideoRuntime.playbackError(errorString);
            if (pipEnabled && secondaryVideoRuntime.streamId !== "")
                secondaryRecovery.restart();
        }
    }
    Connections {
        target: telemetryRuntime.fields
        function onConnectedChanged() {
            timelineRuntime.observe("telemetry", t.connected === true ? "connected" : (t.connected === false ? "lost" : "unknown"));
        }
    }
    Connections {
        target: devicesModel
        function onDiscoveryChanged() {
            timelineRuntime.observe("discovery", devicesModel.scanning ? "scanning" : (devicesModel.discoveryStage === "Готово" ? "completed" : (devicesModel.discoveryStage === "Скасовано" ? "cancelled" : (devicesModel.discoveryStage === "Помилка" ? "failed" : "unknown"))));
        }
    }
    Connections {
        target: devicesModel
        function onDeviceAdded() {
            timelineRuntime.recordEvent("device-added");
        }
        function onDeviceUpdated() {
            timelineRuntime.recordEvent("device-updated");
        }
        function onDeviceRemoved() {
            timelineRuntime.recordEvent("device-removed");
        }
        function onDeviceListRestored() {
            timelineRuntime.recordEvent("device-list-restored");
        }
        function onFirmwarePreparationRequested(deviceId) {
            w.openFirmwareFor(deviceId);
        }
    }
    Connections {
        target: station
        function onOsdSettingsSaved() {
            osdSettingsTimelineTimer.restart();
        }
    }
    Connections {
        target: stationBackup
        function onAutomaticFailure(message) {
            backupFailureText.text = message;
            backupFailurePopup.open();
        }
    }
    Connections {
        target: updater
        function onChanged() {
            timelineRuntime.observe("update", updater.updateState);
        }
    }
    Connections {
        target: firmwareUpdateSession
        function onChanged() {
            var result = firmwareUpdateSession.result;
            timelineRuntime.observe("camera-firmware", result.state);
            if (result.state === "verified" && result.transaction.deviceId && result.verification.ok === true)
                devicesModel.completeFirmwareOnboarding(result.transaction.deviceId, result.verification);
        }
    }
    Connections {
        target: linkDiagnostics
        function onChanged() {
            timelineRuntime.observe("network", net.state === "ready" ? "ready" : (net.state === "degraded" ? "degraded" : (net.state === "error" || net.state === "stale" ? "lost" : "unknown")));
            timelineRuntime.observe("navigation", ext.state === "ready" ? "ready" : (ext.state === "degraded" ? "degraded" : (ext.state === "error" || ext.state === "stale" ? "lost" : "unknown")));
        }
    }
    Connections {
        target: displayRuntime
        function onWindowReturnedToWorkspace(window) {
            if (window === primaryStreamWindow || window === secondaryStreamWindow) {
                if (window === primaryStreamWindow)
                    w.primaryDetached = false;
                else
                    w.secondaryDetached = false;
                w.displayFallbackNotice = "Екран від’єднано. Відеопотік повернуто до основного робочого простору.";
                displayFallbackTimer.restart();
            }
        }
    }
    Timer {
        id: displayFallbackTimer
        interval: 6000
        repeat: false
        onTriggered: w.displayFallbackNotice = ""
    }
    Timer {
        id: osdSettingsTimelineTimer
        interval: 1200
        repeat: false
        onTriggered: timelineRuntime.recordEvent("station-osd-settings-saved")
    }
    Timer {
        id: videoRecovery
        interval: 2000
        repeat: false
        onTriggered: recoverPrimary()
    }
    Timer {
        id: secondaryRecovery
        interval: 2000
        repeat: false
        onTriggered: recoverSecondary()
    }
    Window {
        id: primaryStreamWindow
        visible: connected && primaryDetached
        x: w.x + 40
        y: w.y + 40
        width: Math.min(960, w.width)
        height: Math.min(540, w.height)
        title: "Основний відеопотік · " + devicesModel.activeName
        color: "black"
        onClosing: primaryDetached = false
        onVisibleChanged: if (visible)
            displayRuntime.trackWindow(primaryStreamWindow)
        VideoOutput {
            id: detachedPrimaryVideoOut
            anchors.fill: parent
            fillMode: extraWindows.mainDisplay.fill === true ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
            layer.enabled: extraWindows.mainDisplay.adjusted === true || detachedPrimaryZoom.zoomed || station.videoSharpen === true
            layer.textureSize: detachedPrimaryZoom.layerSize
            layer.smooth: true
            layer.effect: PictureEffect {
                settings: extraWindows.mainDisplay
                zoom: detachedPrimaryZoom.rect
                sourceSize: detachedPrimaryZoom.layerSize
            }
            VideoZoom {
                id: detachedPrimaryZoom
                // A right click sets the zone (owner, 2026-12-07): nothing is drawn here, its window shows it.
                pickEnabled: true
                onPicked: function (fx, fy) {
                    extraWindows.setZone(fx, fy);
                }
            }
        }
        ZoneBrackets {
            objectName: "detachedZoneBrackets"
            video: detachedPrimaryVideoOut
            zoom: detachedPrimaryZoom
            enabled: false
        }
        OsdOverlay {
            anchors.fill: parent
            anchors.margins: 12
            visible: station.osdEnabled
            positions: station.osdElements
            enabledElements: station.osdEnabledElements
            corner: station.osdPosition
            marks: station.osdMarks
            opacityValue: station.osdOpacity
            scaleFactor: station.osdScale
            telemetry: t
            video: vd
            landingZone: landingZoneRuntime
            starlinkAvailable: starlinkDish.available
            starlinkStatus: starlinkDish.status
            starlinkSafety: starlinkDish.safety
        }
        LandingAreaMarker {
            anchors.fill: parent
            active: landingZoneRuntime.enabled
            prediction: landingZoneRuntime.prediction
            heading: Number(t.heading)
            scaleFactor: 1.2
            objectName: "detachedPrimaryLandingMarker"
        }
        // The same icons and buttons as a small window (owner, 2026-12-02); the main video is not closed from here.
        DetachedWindowControls {
            window: primaryStreamWindow
            objectPrefix: "detachedPrimary"
            number: 1
            fill: extraWindows.mainDisplay.fill === true
            showOsd: station.osdSourceMode !== "video"
            osdOn: station.osdEnabled
            showClose: false
            onFitToggled: extraWindows.setDisplay(selectedStreamId, "fill", !fill)
            onOsdToggled: station.setOSDEnabled(!station.osdEnabled)
            onAttachRequested: primaryDetached = false
        }
    }
    Window {
        id: secondaryStreamWindow
        visible: connected && secondaryDetached
        x: w.x + 80
        y: w.y + 80
        width: Math.min(960, w.width)
        height: Math.min(540, w.height)
        title: "Додатковий відеопотік · " + devicesModel.activeName
        color: "black"
        onClosing: secondaryDetached = false
        onVisibleChanged: if (visible)
            displayRuntime.trackWindow(secondaryStreamWindow)
        VideoOutput {
            id: detachedSecondaryVideoOut
            anchors.fill: parent
            fillMode: VideoOutput.PreserveAspectFit
        }
        OsdOverlay {
            anchors.fill: parent
            anchors.margins: 12
            visible: station.osdEnabled
            positions: station.osdElements
            enabledElements: station.osdEnabledElements
            corner: station.osdPosition
            marks: station.osdMarks
            opacityValue: station.osdOpacity
            scaleFactor: station.osdScale
            telemetry: t
            video: sd
            landingZone: landingZoneRuntime
            starlinkAvailable: starlinkDish.available
            starlinkStatus: starlinkDish.status
            starlinkSafety: starlinkDish.safety
        }
        LandingAreaMarker {
            anchors.fill: parent
            active: landingZoneRuntime.enabled
            prediction: landingZoneRuntime.prediction
            heading: Number(t.heading)
            scaleFactor: 1.2
            objectName: "detachedSecondaryLandingMarker"
        }
    }
    property bool flightBarHidden: false
    // The main video on the flight screen (owner, 2026-12-07): fit or fill, and on the whole screen.
    readonly property bool videoFill: typeof uiPreferences !== "undefined" && uiPreferences !== null && uiPreferences.videoFill === true
    readonly property bool canFillVideo: !videoOut.box && !primaryDetached
    function setVideoFill(fill) {
        if (typeof uiPreferences !== "undefined" && uiPreferences !== null)
            uiPreferences.setVideoFill(fill);
    }
    // «На весь екран»: the window on the whole monitor it is on (no frame, over the Windows taskbar) and only the
    // video in it (no panel); again or Esc puts back the window and the panel as they were.
    property bool videoFull: false
    property var videoFullBefore: null
    function rememberVideoFull(full) {
        if (typeof uiPreferences !== "undefined" && uiPreferences !== null)
            uiPreferences.setVideoFullScreen(full);
    }
    function enterVideoFull() {
        if (w.videoFull)
            return;
        w.videoFullBefore = {
            visibility: w.visibility,
            x: w.x,
            y: w.y,
            width: w.width,
            height: w.height,
            barHidden: w.flightBarHidden
        };
        w.videoFull = true;
        w.flightBarHidden = true;
        if (w.visibility !== Window.FullScreen)
            w.showFullScreen();
        w.rememberVideoFull(true);
    }
    function leaveVideoFull() {
        if (!w.videoFull)
            return;
        var before = w.videoFullBefore || ({
                visibility: Window.FullScreen,
                barHidden: false
            });
        w.videoFull = false;  // first: the changes below are not the pilot leaving it some other way
        w.videoFullBefore = null;
        w.flightBarHidden = before.barHidden === true;
        if (before.visibility === Window.Maximized)
            w.showMaximized();
        else if (before.visibility === Window.Windowed) {
            w.showNormal();
            w.x = before.x;
            w.y = before.y;
            w.width = before.width;
            w.height = before.height;
        }
        w.rememberVideoFull(false);
    }
    function toggleVideoFull() {
        if (w.videoFull)
            w.leaveVideoFull();
        else
            w.enterVideoFull();
    }
    // Left another way (the panel shown again with F10 or «▾ Панель», the window made smaller): no longer on.
    onFlightBarHiddenChanged: {
        if (w.videoFull && !w.flightBarHidden) {
            w.videoFull = false;
            w.videoFullBefore = null;
            w.rememberVideoFull(false);
        }
        // The pilot's own choice (F10, «▾ Панель»); «На весь екран» hides it as part of itself.
        if (!w.videoFull && w.prefs && !w.closingDown)
            w.prefs.remember("flightBarHidden", w.flightBarHidden);
    }
    // Arranging the OSD on the flight screen (sidebar "OSD"): drag elements, they stick to each other.
    property bool osdMoving: false
    property var osdMoveStart: ({})
    property var osdUndo: []
    function startOsdMove() {
        osdMoveStart = station.osdElements;
        osdUndo = [];
        osdMoving = true;
    }
    function finishOsdMove(keep) {
        if (!keep)
            station.setOSDElements(osdMoveStart);
        osdMoving = false;
        osdUndo = [];
    }
    function undoOsdMove() {
        if (osdUndo.length === 0)
            return;
        var last = osdUndo[osdUndo.length - 1];
        osdUndo = osdUndo.slice(0, osdUndo.length - 1);
        station.setOSDElements(last);
    }
    Shortcut {
        sequence: "O"
        enabled: pages.currentIndex === 1
        onActivated: station.setOSDEnabled(!station.osdEnabled)
    }
    Shortcut {
        sequences: [StandardKey.Undo]
        enabled: w.osdMoving
        onActivated: w.undoOsdMove()
    }
    Shortcut {
        sequence: "Esc"
        enabled: w.osdMoving
        onActivated: w.finishOsdMove(false)
    }
    Shortcut {
        sequence: "M"
        enabled: pages.currentIndex === 1
        onActivated: cameraAudio.toggleMute()
    }
    // − / + step the bitrate of the stream on the big screen (the flight bar's buttons left it, owner 2026-12-07).
    function stepBitrate(direction) {
        if (keysChannel >= 0 && !videoPresets.busy && !videoPresets.autoFor(keysChannel))
            videoPresets.stepBitrateFor(keysChannel, direction);
    }
    Shortcut {
        sequence: "-"
        enabled: pages.currentIndex === 1
        onActivated: w.stepBitrate(-1)
    }
    Shortcut {
        sequences: ["+", "="]
        enabled: pages.currentIndex === 1
        onActivated: w.stepBitrate(1)
    }
    Shortcut {
        sequence: "1"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("1")
    }
    Shortcut {
        sequence: "2"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("2")
    }
    Shortcut {
        sequence: "3"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("3")
    }
    Shortcut {
        sequence: "4"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("4")
    }
    Shortcut {
        sequence: "5"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("5")
    }
    Shortcut {
        sequence: "6"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("6")
    }
    Shortcut {
        sequence: "7"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("7")
    }
    Shortcut {
        sequence: "8"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("8")
    }
    Shortcut {
        sequence: "9"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("9")
    }
    Shortcut {
        sequence: "0"
        enabled: pages.currentIndex === 1
        onActivated: w.choosePreset("0")
    }
    Shortcut {
        sequence: "Tab"
        enabled: pages.currentIndex === 1
        onActivated: w.swapWindows()
    }
    Shortcut {
        sequence: "Esc"
        // Not while arranging the OSD: there Esc cancels the arranging (two enabled Esc would both do nothing).
        enabled: pages.currentIndex === 1 && !w.osdMoving
        onActivated: {
            // A window on the whole screen goes back first, then the main video.
            var any = false;
            for (var i = 0; i < extraWindows.windows.length; i++)
                if (extraWindows.windows[i].fullscreen) {
                    extraWindows.setFullscreen(i, false);
                    any = true;
                }
            if (!any && w.videoFull)
                w.leaveVideoFull();
        }
    }
    Shortcut {
        sequence: "F10"
        enabled: pages.currentIndex === 1
        onActivated: w.flightBarHidden = !w.flightBarHidden
    }
    Shortcut {
        sequence: "F9"
        enabled: connected
        onActivated: dvrRuntime.toggle()
    }
    // Ctrl+Shift+D opens «Зв’язок» (the station's state and the file for the developer; owner, 2.0.46 tests).
    Shortcut {
        sequence: "Ctrl+Shift+D"
        onActivated: w.openService("")
    }
    Shortcut {
        sequence: "F2"
        enabled: connected
        onActivated: startSelected()
    }
    Shortcut {
        sequence: "F11"
        enabled: pages.currentIndex !== 1
        onActivated: w.visibility = w.visibility === Window.FullScreen ? Window.Maximized : Window.FullScreen
    }
    // The main video (owner, 2026-12-07): F11 = on the whole screen and back, F = «Вписати» / «Заповнити».
    Shortcut {
        objectName: "videoFullShortcut"
        sequence: "F11"
        enabled: pages.currentIndex === 1
        onActivated: w.toggleVideoFull()
    }
    Shortcut {
        objectName: "videoFillShortcut"
        sequence: "F"
        enabled: pages.currentIndex === 1 && w.canFillVideo && !w.osdMoving
        onActivated: w.setVideoFill(!w.videoFill)
    }
    StackLayout {
        id: pages
        objectName: "mainPages"
        currentIndex: !connected && !setupMode ? 0 : 1
        anchors.fill: parent
        HomePanel {
            id: homePanel
            onOpenWhatsNew: whatsNewPopup.open()
            onOpenInstructions: w.openInstructions("")
            onOpenFlightScreenSettings: setupScreen.start()
            onOpenAccount: w.openAccount("profile")
            onOpenServerSettings: w.openAccount("server")
            onAddServer: firstRunWizard.beginServer()
            onAddAccount: firstRunWizard.begin(true)
            windowMaximized: w.visibility === Window.Maximized || w.visibility === Window.FullScreen
            screenCount: Qt.application.screens.length
            onQuitRequested: w.askQuit()
            onMinimizeRequested: w.showMinimized()
            onMaximizeToggleRequested: w.toggleMaximized()
            onMoveToScreenRequested: w.moveToNextScreen()
            onOpenFirmwareFor: function (deviceId) {
                w.openFirmwareFor(deviceId);
            }
            onOpenStationSettings: w.openStationSettings("")
            onOpenVehicleSettings: w.openVehicleSettings("")
            onOpenService: w.openService("")
            onOpenPresets: w.openOsdSettings()
            onOpenRecording: w.openStationSettings("recording")
            onOpenFlights: flightsPopup.open()
            onOpenController: w.openStationSettings("controller")
            onOpenDevices: devices.open()
            onOpenFirmware: w.openService("firmware")
            onOpenUpdate: updatePopup.open()
            onOpenDiagnostics: w.openService("diagnostics")
            onOpenTimeline: w.openService("timeline")
            onOpenOsdSettings: w.openVehicleSettings("osd")
            onOpenBackup: w.openStationSettings("backup")
            onOpenCameraPassword: w.openAccount("cameraPassword")
            // The daily checks run silently (owner, 2026-12-05 «менше кнопок», option А); no window (owner,
            // 2026-12-08): a problem shows on the flight bar's «Обладнання» / «Зв’язок» with its reason.
            onConnectDevice: function (deviceId) {
                if (groupServer.flights[deviceId] || updater.updateRequired || !canFly(deviceId))
                    return;
                setupScreen.stop();
                w.connectDevice(deviceId);
                if (connected)
                    preflightCheck.start();
            }
            onRunNextAction: function (action) {
                if (action === "calibrate-controller") {
                    w.openStationSettings("controller");
                } else if (action === "diagnose") {
                    w.openService("diagnostics");
                } else if (action === "review-firmware") {
                    w.openService("firmware");
                } else if (action === "find-camera") {
                    devices.open();
                } else if (action === "show-video" || action === "connect-camera") {
                    var activeId = "";
                    for (var i = 0; i < devicesModel.items.length; i++) {
                        if (devicesModel.items[i].active && devicesModel.items[i].onboardingState === "ready") {
                            activeId = devicesModel.items[i].id;
                            break;
                        }
                    }
                    if (activeId === "") {
                        activeId = devicesModel.homeItems.length > 0 ? devicesModel.homeItems[0].id : "";
                    }
                    if (activeId !== "")
                        w.connectDevice(activeId);
                    else
                        devices.open();
                } else {
                    devices.open();
                }
            }
        }
        Item {
            objectName: "flightPage"
            FlightBar {
                id: flightBar
                objectName: "flightBar"
                mainTransport: player.transport
                visible: !w.flightBarHidden
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                height: visible ? implicitHeight : 0
                telemetry: telemetryRuntime.fields
                video: videoRuntime.diagnostics
                keysChannel: w.keysChannel
                cameraName: w.setupMode ? "Налаштування екрана" : devicesModel.activeName
                presetName: videoPresets.label
                linkKind: connectionsRuntime.selected[devicesModel.activeId] || ""
                linkKindLabel: linkKind ? connectionsRuntime.labelFor(devicesModel.activeId, linkKind) : ""
                linkStatus: (connectionsRuntime.statuses[devicesModel.activeId] || {})[linkKind] || ({})
                linkHistory: linkMonitor.history
                linkLost: linkMonitor.lost
                linkLostSeconds: linkMonitor.lostSeconds
                linkFps: linkMonitor.fps
                linkWarning: linkDoctor.level === "warning"
                onOpenPresets: videoPresetsPopup.open()  // one list for all the cameras: the window has no streams
                onOpenHardware: w.toggleSheet(hardwarePopup)
                onOpenConnection: w.toggleSheet(connectionPopup)
                onOpenStarlink: w.toggleSheet(starlinkPopup)
                onOpenBroadcastSettings: w.openStationSettings("broadcast")
                onHideRequested: w.flightBarHidden = true
                screenCount: Qt.application.screens.length
                onMoveToScreenRequested: w.moveToNextScreen()
                onOpenOsdSettings: w.openOsdSettings()
                onLeaveFlight: {
                    if (w.setupMode)
                        setupScreen.stop();
                    else if (t.armed !== false && t.connected === true)
                        leaveFlightConfirm.open();
                    else
                        disconnectDevice();
                }
            }
            StreamsSidebar {
                id: streamsSidebar
                objectName: "streamsSidebar"
                visible: !w.flightBarHidden && extraWindows.sources.length > 0
                anchors.left: parent.left
                anchors.top: flightBar.visible ? flightBar.bottom : parent.top
                anchors.bottom: parent.bottom
                width: visible ? implicitWidth : 0
                onOpenLayouts: layoutsPopup.open()
                mainDetached: primaryDetached
                canDetachMain: player.playbackState === MediaPlayer.PlayingState
                onDetachMainRequested: primaryDetached = !primaryDetached
                onOpenAudio: audioPopup.open()
                osdArranging: w.osdMoving
                onArrangeOsd: w.osdMoving ? w.finishOsdMove(true) : w.startOsdMove()
                onOpenOsdSettings: w.openOsdSettings()
                onOpenStreamSettings: function (stream) {
                    // Every stream's ⚙, the main one too, is its «Картинка» (owner, 2026-12-02): presets live on the top bar.
                    streamSettingsContent.stream = stream;
                    streamSettingsPopup.open();
                }
            }
            Popup {
                id: streamSettingsPopup
                objectName: "streamSettingsPopup"
                x: streamsSidebar.width + 6
                y: (flightBar.visible ? flightBar.height : 0) + 6
                padding: 0
                // Half see-through: the video under it stays visible while the picture is set (owner, 2026-12-02).
                background: Rectangle {
                    color: theme.glass
                    border.color: theme.lineStrong
                    radius: 12
                }
                contentItem: StreamSettingsPanel {
                    id: streamSettingsContent
                    onCloseRequested: streamSettingsPopup.close()
                }
            }
            Popup {
                id: audioPopup
                objectName: "audioPopup"
                x: streamsSidebar.width + 6
                y: (flightBar.visible ? flightBar.height : 0) + 6
                padding: 0
                background: Rectangle {
                    color: theme.glass
                    border.color: theme.lineStrong
                    radius: 12
                }
                contentItem: AudioPanel {
                    onCloseRequested: audioPopup.close()
                }
            }
            Popup {
                id: layoutsPopup
                objectName: "layoutsPopup"
                x: streamsSidebar.width + 6
                y: parent.height - height - 12
                padding: 0
                background: Rectangle {
                    color: theme.glass
                    border.color: theme.lineStrong
                    radius: 12
                }
                contentItem: LayoutsPanel {
                    onCloseRequested: layoutsPopup.close()
                }
            }
            Item {
                id: flightArea
                objectName: "flightVideoArea"
                // The additional windows are kept apart and on screen for this shape of the video area.
                readonly property real windowsAspect: width > 0 && height > 0 ? width / height : 1.8
                onWindowsAspectChanged: extraWindows.setAspect(windowsAspect)
                anchors.left: streamsSidebar.right
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.top: flightBar.visible ? flightBar.bottom : parent.top
                clip: true
                Rectangle {
                    anchors.fill: parent
                    color: "black"
                    z: -2
                }
                // Setting up the flight screen (owner, 2026-12-05): a still photo stands in for the camera's video (a
                // field from a drone, tools/build_setup_background.py).
                Image {
                    id: setupPicture
                    objectName: "setupVideo"
                    visible: w.setupMode
                    source: "setup-field.jpg"
                    // Fit or fill like the real video, so the screen is arranged the way it will be flown.
                    fillMode: w.videoFill && !box ? Image.PreserveAspectCrop : Image.PreserveAspectFit
                    asynchronous: true
                    // Swapped with a window (the map on the big screen): the picture takes that window's place, like the video.
                    readonly property var box: videoOut.box
                    clip: box !== null
                    x: box ? box.x : 0
                    y: box ? box.y : 0
                    width: box ? box.width : parent.width
                    height: box ? box.height : parent.height
                    z: box ? videoOut.z : -1
                    // The zone window on the photo too: a right click sets the zone's middle.
                    TapHandler {
                        acceptedButtons: Qt.RightButton
                        enabled: w.setupMode && !setupPicture.box
                        onTapped: function (eventPoint) {
                            var pw = Math.max(setupPicture.paintedWidth, 1), ph = Math.max(setupPicture.paintedHeight, 1);
                            extraWindows.setZone((eventPoint.position.x - (setupPicture.width - pw) / 2) / pw, (eventPoint.position.y - (setupPicture.height - ph) / 2) / ph);
                        }
                    }
                    layer.enabled: w.setupMode && extraWindows.mainDisplay.adjusted === true
                    layer.effect: PictureEffect {
                        settings: extraWindows.mainDisplay
                    }
                }
                // Not mistaken for a real flight (owner, 2026-12-05, option «А»): a small note in a corner, nothing
                // else over the video; «Вийти» and «OSD, пресети, пороги» are on the flight bar.
                Rectangle {
                    objectName: "setupNote"
                    visible: w.setupMode
                    z: 76
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.margins: 10
                    width: setupNoteText.implicitWidth + 16
                    height: setupNoteText.implicitHeight + 8
                    radius: 6
                    color: "#99000000"
                    Text {
                        id: setupNoteText
                        anchors.centerIn: parent
                        text: "Налаштування екрана — дрона немає"
                        color: "#ffd88a"
                        font.pixelSize: 12
                    }
                }
                // What a recording of the flight screen shows: the video, and if chosen the station's OSD and the
                // additional windows. It lies under everything (never seen) and is grabbed at the chosen rate;
                // banners, menus and buttons are not in it.
                Item {
                    id: recordComposite
                    objectName: "recordComposite"
                    anchors.fill: parent
                    z: -3
                    // Recording and broadcasting share one composed picture: the video, and if chosen the
                    // station's OSD and the additional windows.
                    readonly property bool dvrWants: dvrRuntime.recording && dvrRuntime.composed
                    readonly property bool broadcastWants: broadcastRuntime.needsFrames
                    // The pilot's choice: the main stream with the OSD, or everything with all the video windows.
                    readonly property bool bOsd: broadcastWants && broadcastRuntime.withOsd
                    readonly property bool bWindows: broadcastWants && broadcastRuntime.withWindows
                    visible: dvrWants || broadcastWants
                    property bool grabbing: false
                    Rectangle {
                        anchors.fill: parent
                        color: "black"
                    }
                    // A copy of an item leaves out the item's own effect: the main video's picture settings are put on again.
                    ShaderEffectSource {
                        sourceItem: videoOut
                        live: true
                        x: videoOut.x
                        y: videoOut.y
                        width: videoOut.width
                        height: videoOut.height
                        z: videoOut.z
                        layer.enabled: extraWindows.mainDisplay.adjusted === true || station.videoSharpen === true
                        layer.effect: PictureEffect {
                            settings: extraWindows.mainDisplay
                        }
                    }
                    Repeater {
                        model: 3
                        ShaderEffectSource {
                            readonly property Item win: extraRepeater.count > index ? extraRepeater.itemAt(index) : null
                            visible: (recordComposite.dvrWants && dvrRuntime.recordWindows && win !== null && win.visible) || (recordComposite.bWindows && win !== null && win.visible)
                            sourceItem: visible ? win : null
                            live: true
                            x: win ? win.x : 0
                            y: win ? win.y : 0
                            width: win ? win.width : 0
                            height: win ? win.height : 0
                            z: win ? win.z : 0
                        }
                    }
                    ShaderEffectSource {
                        visible: (recordComposite.dvrWants && dvrRuntime.recordOsd && flightOsd.visible && !w.osdMoving) || (recordComposite.bOsd && flightOsd.visible && !w.osdMoving)
                        sourceItem: visible ? flightOsd : null
                        live: true
                        x: flightOsd.x
                        y: flightOsd.y
                        width: flightOsd.width
                        height: flightOsd.height
                        z: flightOsd.z
                    }
                    Timer {
                        interval: Math.max(15, Math.round(1000 / Math.max(recordComposite.dvrWants ? dvrRuntime.composeFps : 0, recordComposite.broadcastWants ? broadcastRuntime.composeFps : 0, 1)))
                        repeat: true
                        running: recordComposite.visible
                        onTriggered: {
                            if (recordComposite.grabbing || recordComposite.width < 2)
                                return;
                            recordComposite.grabbing = true;
                            if (!recordComposite.grabToImage(function (result) {
                                if (recordComposite.dvrWants)
                                    dvrRuntime.pushImage(result.image);
                                if (recordComposite.broadcastWants)
                                    broadcastRuntime.pushImage(result.image);
                                recordComposite.grabbing = false;
                            }))
                                recordComposite.grabbing = false;
                        }
                    }
                }
                VideoOutput {
                    id: videoOut
                    objectName: "mainFlightVideoOutput"
                    // When the pilot swaps it with an additional window, it takes that window's place.
                    readonly property var box: w.mainSource >= 0 && extraRepeater.itemAt(w.mainSource) ? extraRepeater.itemAt(w.mainSource).windowRect : null
                    x: box ? box.x : 0
                    y: box ? box.y : 0
                    width: box ? box.width : parent.width
                    height: box ? box.height : parent.height
                    z: box ? extraRepeater.itemAt(w.mainSource).contentZ : 0
                    // «Вписати» (the whole frame, bars) or «Заповнити» (no bars, edges cut off; never stretched), owner
                    // 2026-12-07. Swapped into a window it keeps the whole frame.
                    fillMode: w.videoFill && !box ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
                    // The main stream's picture settings (its ⚙): brightness, contrast... on the graphics card; the wheel zoom.
                    layer.enabled: extraWindows.mainDisplay.adjusted === true || mainZoom.zoomed || station.videoSharpen === true
                    layer.textureSize: mainZoom.layerSize
                    layer.smooth: true
                    layer.effect: PictureEffect {
                        settings: extraWindows.mainDisplay
                        zoom: mainZoom.rect
                        sourceSize: mainZoom.layerSize
                    }
                    // The wheel must reach its own zoom (owner, 2026-12-04: the main video did not zoom while the
                    // separate windows did); not over the setup photo.
                    VideoZoom {
                        id: mainZoom
                        objectName: "mainVideoZoom"
                        enabled: !w.setupMode
                        // A right click sets the zone (owner, 2026-12-07): nothing is drawn on the main video, the
                        // zone shows in its own window (the side panel's «Зона»). Not while swapped into a window.
                        pickEnabled: !videoOut.box
                        onPicked: function (fx, fy) {
                            extraWindows.setZone(fx, fy);
                        }
                        // Remembered per camera (owner, 2026-12-08), a moment after the wheel stops.
                        onTargetFactorChanged: mainZoomSave.restart()
                        onRxChanged: mainZoomSave.restart()
                        onRyChanged: mainZoomSave.restart()
                        Timer {
                            id: mainZoomSave
                            interval: 500
                            onTriggered: if (w.connected && !w.setupMode && !w.closingDown)
                                extraWindows.setMainZoom(mainZoom.targetFactor, mainZoom.rx, mainZoom.ry)
                        }
                    }
                    // The link is lost: the very last frame stays under the OSD instead of black (the banner says so).
                    Image {
                        objectName: "lastFrame"
                        anchors.fill: parent
                        visible: source.toString() !== "" && !primaryDetached
                        source: linkMonitor.lastFrameUrl
                        fillMode: videoOut.fillMode === VideoOutput.PreserveAspectCrop ? Image.PreserveAspectCrop : Image.PreserveAspectFit
                        cache: false
                        asynchronous: true
                        // Not darkened (owner, 2026-12-05): the last frame as the camera saw it.
                    }
                }
                // Where the zone is (owner, 2026-12-07): corner marks over the main video, never inside its layer.
                ZoneBrackets {
                    objectName: "mainZoneBrackets"
                    video: w.setupMode ? setupPicture : videoOut
                    zoom: w.setupMode ? null : mainZoom
                    enabled: false
                    z: (w.setupMode ? setupPicture.z : videoOut.z) + 0.5
                    opacity: (w.setupMode ? setupPicture.box : videoOut.box) ? 0 : 1
                }
                // The older single second stream keeps an output; its window is replaced by the windows below.
                VideoOutput {
                    id: secondaryVideoOut
                    visible: false
                    width: 1
                    height: 1
                }
                Repeater {
                    id: extraRepeater
                    model: 3
                    ExtraVideoWindow {
                        slot: index
                        win: extraWindows.windows[index] || ({})
                        shownAsMain: w.mainSource === index
                        mainSink: player.videoSink
                        baseZ: 30 + (extraWindows.lastUsed === index ? 12 : index * 4)
                        visible: win.open === true
                        onSwapRequested: function (s) {
                            w.swapWithWindow(s);
                        }
                    }
                }
                // Every top-centre note in one column (owner, 2026-12-07: a banner hid «Прогноз недоступний»):
                // the safety ban first, the flight alert, the link, then the smaller notes; the OSD's landing card
                // goes under the column (flightOsd.topInset), so nothing is ever drawn over another.
                Column {
                    id: topNotes
                    objectName: "topNotes"
                    z: 72
                    anchors.top: parent.top
                    anchors.topMargin: 16
                    anchors.left: parent.left
                    anchors.right: parent.right
                    spacing: 8
                    Rectangle {
                        objectName: "starlinkSafetyBanner"
                        visible: typeof starlinkDish !== "undefined" && starlinkDish !== null && starlinkDish.safety !== undefined && starlinkDish.safety.blocked === true
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: Math.min(parent.width - 32, starlinkSafetyText.implicitWidth + 44)
                        height: 38
                        radius: 9
                        color: "#c0281f"
                        border.color: "#ff8a80"
                        Text {
                            id: starlinkSafetyText
                            objectName: "starlinkSafetyText"
                            anchors.centerIn: parent
                            text: "ЗЛІТ ЗАБОРОНЕНО: " + ((starlinkDish.safety && starlinkDish.safety.text) || "Starlink оновлюється")
                            color: "white"
                            font.pixelSize: 15
                            font.bold: true
                        }
                    }
                    Rectangle {
                        objectName: "flightAlertBanner"
                        visible: flightAlerts.active && !(typeof starlinkDish !== "undefined" && starlinkDish !== null && starlinkDish.safety !== undefined && starlinkDish.safety.blocked === true)
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: Math.min(parent.width - 32, flightAlertText.implicitWidth + 40)
                        height: 48
                        radius: 10
                        color: flightAlerts.level === "critical" ? "#e6731c25" : "#e66b4e08"
                        border.color: flightAlerts.level === "critical" ? theme.overlayBad : theme.overlayWarn
                        border.width: 2
                        Text {
                            id: flightAlertText
                            anchors.centerIn: parent
                            text: (flightAlerts.level === "critical" ? "✕  " : "!  ") + flightAlerts.text
                            color: "white"
                            font.pixelSize: 18
                            font.bold: true
                        }
                    }
                    Rectangle {
                        id: linkBanner
                        objectName: "linkBanner"
                        // Red: lost, with the cause below. Amber: the video plays but the link is getting worse.
                        // Green: back again.
                        readonly property bool warning: !linkMonitor.lost && !linkMonitor.justRestored && linkDoctor.level === "warning" && station.alertThresholds.showLink !== 0
                        visible: (linkMonitor.text !== "" || warning)
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: Math.min(parent.width - 32, linkBannerColumn.implicitWidth + 40)
                        height: linkBannerColumn.implicitHeight + 22
                        radius: 10
                        color: linkMonitor.lost ? "#e6731c25" : (warning ? "#e66b4e08" : "#e60f4a32")
                        border.color: linkMonitor.lost ? theme.overlayBad : (warning ? theme.overlayWarn : theme.overlayOk)
                        border.width: 2
                        Column {
                            id: linkBannerColumn
                            anchors.centerIn: parent
                            spacing: 3
                            Text {
                                objectName: "linkBannerText"
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: (linkMonitor.lost ? "✕  " : (linkBanner.warning ? "!  " : "✓  ")) + (linkBanner.warning ? linkDoctor.text : linkMonitor.text)
                                color: "white"
                                font.pixelSize: 19
                                font.bold: true
                            }
                            Text {
                                objectName: "linkBannerFrozen"
                                anchors.horizontalCenter: parent.horizontalCenter
                                visible: linkMonitor.lost && linkMonitor.lastFrameShown
                                text: "На екрані — останній кадр перед втратою" + (flightBar.linkLostSeconds > 0 ? " · " + flightBar.linkLostSeconds + " с тому" : "")
                                color: "white"
                                font.pixelSize: 14
                            }
                            Text {
                                objectName: "linkBannerCause"
                                anchors.horizontalCenter: parent.horizontalCenter
                                visible: text !== ""
                                text: linkMonitor.lost ? linkDoctor.text : (linkMonitor.justRestored && starlinkDish.lastOutageCause !== "" ? "Причина за даними Starlink: " + starlinkDish.lastOutageCause : "")
                                color: "white"
                                font.pixelSize: 15
                            }
                        }
                    }
                    // Owner, 2026-12-05 («А + Г»): after lost packets the screen keeps the last clean frame until a full
                    // one comes (never smearing). Owner, 2026-12-08 («Б»): the mark only when the picture stands for
                    // over a second (short holds go unnoticed), small and faint, no frame.
                    Timer {
                        id: videoHeldTimer
                        interval: 1000
                        running: linkMonitor.held === true
                        onRunningChanged: if (!running) videoHeld.longHold = false
                        onTriggered: videoHeld.longHold = true
                    }
                    Rectangle {
                        id: videoHeld
                        objectName: "videoHeldMark"
                        property bool longHold: false
                        visible: longHold && linkMonitor.held === true && !linkBanner.visible
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: videoHeldText.implicitWidth + 14
                        height: videoHeldText.implicitHeight + 4
                        radius: height / 2
                        color: "#66000000"
                        opacity: 0.8
                        Text {
                            id: videoHeldText
                            anchors.centerIn: parent
                            text: "⏸ втрати"
                            color: "white"
                            font.pixelSize: 11
                        }
                        HoverHint {
                            text: "Частина пакетів загубилась: на екрані останній чистий кадр, станція вже попросила в камери повний кадр."
                        }
                    }
                    Rectangle {
                        visible: w.displayFallbackNotice !== ""
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: Math.min(parent.width - 32, 620)
                        height: 48
                        radius: 10
                        color: theme.overlay
                        border.color: theme.overlayWarn
                        Text {
                            anchors.fill: parent
                            anchors.margins: 10
                            text: w.displayFallbackNotice
                            color: theme.overlayText
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            wrapMode: Text.WordWrap
                        }
                    }
                }
                Column {
                    objectName: "videoStartOverlay"
                    visible: !w.setupMode && player.playbackState !== MediaPlayer.PlayingState && !primaryDetached && !linkMonitor.lost && videoRuntime.state !== "error"
                    anchors.centerIn: parent
                    spacing: 8
                    Text {
                        objectName: "videoStartText"
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: videoRuntime.state === "stopped" || videoRuntime.state === "" ? "Відео не запущено" : (videoRuntime.state === "reconnecting" || videoRuntime.state === "stalled" ? "Відновлюю відео…" : "Підключаю відео…")
                        color: theme.overlayText
                        font.pixelSize: 20
                        font.bold: true
                    }
                    Button {
                        anchors.horizontalCenter: parent.horizontalCenter
                        visible: videoRuntime.state === "stopped" || videoRuntime.state === ""
                        text: "Запустити відео"
                        enabled: selectedStreamId !== ""
                        onClicked: startSelected()
                    }
                }
                // A video that did not open is told with the common problem template, not as raw text.
                ProblemCard {
                    objectName: "videoProblemCard"
                    visible: player.playbackState !== MediaPlayer.PlayingState && !primaryDetached && !linkMonitor.lost && videoRuntime.state === "error"
                    anchors.centerIn: parent
                    width: Math.min(parent.width - 48, 560)
                    what: "Не вдалося підключитися до пристрою."
                    meaning: "Відео поки не буде."
                    cause: "пристрій ще вмикається або мережа не готова."
                    actionText: "Спробувати ще раз"
                    details: videoRuntime.error
                    onActionRequested: startSelected()
                }
                Column {
                    visible: primaryDetached
                    anchors.centerIn: parent
                    spacing: 8
                    Text {
                        text: "Основний потік відкрито в окремому вікні"
                        color: theme.overlayText
                        font.pixelSize: 18
                    }
                    Button {
                        text: "Повернути до основного екрана"
                        onClicked: primaryDetached = false
                    }
                }
                OsdOverlay {
                    id: flightOsd
                    objectName: "flightOsdOverlay"
                    topInset: topNotes.height > 0 ? topNotes.y + topNotes.height : 0
                    // Above whatever is on the big screen (the main video or a swapped-in window), under the windows;
                    // above the windows while it is being arranged.
                    z: w.osdMoving ? 70 : 2
                    // The whole video area (it already starts right of the side panel): elements go anywhere, to the edge.
                    anchors.fill: parent
                    visible: w.osdMoving || (station.osdEnabled && station.osdSourceMode !== "video" && !primaryDetached) || (station.osdEnabled && landingZoneRuntime.enabled)
                    editing: w.osdMoving
                    source: station.osdSourceMode
                    fontColor: station.osdFontColor
                    outline: station.osdOutline || station.osdFontColor === "auto"
                    thresholds: station.alertThresholds
                    fcActive: fcOsd.active
                    fcFrame: fcOsd.frame
                    fcColumns: fcOsd.columns
                    fcRows: fcOsd.rows
                    fcLook: station.osdFcLook
                    // The controller's OSD covers the main video's picture (a window swapped onto the big screen:
                    // the whole area).
                    videoItem: videoOut.box ? null : (w.setupMode ? setupPicture : videoOut)
                    positions: station.osdElements
                    enabledElements: station.osdEnabledElements
                    corner: station.osdPosition
                    marks: station.osdMarks
                    opacityValue: station.osdOpacity
                    scaleFactor: station.osdScale
                    telemetry: t
                    video: vd
                    landingZone: landingZoneRuntime
                    starlinkAvailable: starlinkDish.available
                    starlinkStatus: starlinkDish.status
                    starlinkSafety: starlinkDish.safety
                    ipLink: ({
                            pingMs: flightBar.droneMs,
                            lossPct: Number(linkDoctor.details.lossPct),
                            jitterMs: Number(linkDoctor.details.jitterMs),
                            kbps: Number(linkDoctor.details.kbps),
                            hasStream: linkDoctor.details.hasStream === true,
                            control: typeof cameraAgent !== "undefined" && cameraAgent !== null && cameraAgent.enabled === true
                        })
                    ipControl: typeof cameraAgent !== "undefined" && cameraAgent !== null ? cameraAgent.link : ({})
                    mapShown: w.mainSource >= 0 && extraWindows.windows[w.mainSource] !== undefined && extraWindows.windows[w.mainSource].kind === "map"
                    onPositionChanged: function (name, x, y) {
                        w.osdUndo = w.osdUndo.concat([station.osdElements]);
                        station.setOSDElementPosition(name, x, y);
                    }
                }
                // While arranging: only the OSD preset, a new preset, a step back and «Готово». Small, so it covers
                // little of the screen; Esc cancels everything, Ctrl+Z steps back.
                Rectangle {
                    objectName: "osdMoveBar"
                    visible: w.osdMoving
                    z: 80
                    // At the top in the centre: the «Режим налаштування» tab stays at the bottom (owner decision).
                    anchors.top: parent.top
                    anchors.topMargin: 8
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: moveRow.implicitWidth + 12
                    height: 36
                    radius: 9
                    color: theme.overlay
                    border.color: theme.overlayOk
                    RowLayout {
                        id: moveRow
                        anchors.centerIn: parent
                        spacing: 4
                        ComboBox {
                            id: presetBox
                            objectName: "osdMovePreset"
                            Layout.preferredWidth: 150
                            Layout.preferredHeight: 28
                            font.pixelSize: 12
                            model: osdPresets.presets.map(function (p) {
                                return p.name;
                            })
                            currentIndex: Math.max(0, osdPresets.presets.findIndex(function (p) {
                                return p.active;
                            }))
                            // Another preset: arranging goes on from it; Esc returns to it as it was.
                            onActivated: function (index) {
                                osdPresets.select(osdPresets.presets[index].id);
                                w.osdMoveStart = station.osdElements;
                                w.osdUndo = [];
                            }
                            contentItem: Text {
                                leftPadding: 8
                                rightPadding: 22
                                text: presetBox.displayText
                                font: presetBox.font
                                color: theme.overlayText
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                            }
                            indicator: Text {
                                x: presetBox.width - width - 8
                                anchors.verticalCenter: parent.verticalCenter
                                text: "▾"
                                color: theme.overlayDim
                                font.pixelSize: 12
                            }
                            background: Rectangle {
                                radius: 6
                                color: presetBox.hovered ? "#22364b" : "#132235"
                                border.color: presetBox.hovered ? "#7897b5" : "#3a4b5e"
                            }
                            HoverHint {
                                text: "Пресет OSD цього пристрою: розстановка зберігається в ньому."
                            }
                        }
                        BarButton {
                            objectName: "osdMoveNewPreset"
                            text: "＋"
                            implicitWidth: 28
                            // A new preset from the OSD as it is now; it is named by itself and can be renamed in the OSD settings.
                            onClicked: {
                                osdPresets.create("");
                                w.osdMoveStart = station.osdElements;
                                w.osdUndo = [];
                            }
                            HoverHint {
                                text: "Новий пресет з цієї розстановки."
                            }
                        }
                        BarButton {
                            objectName: "osdMoveUndo"
                            text: "↶"
                            implicitWidth: 28
                            enabled: w.osdUndo.length > 0
                            onClicked: w.undoOsdMove()
                            HoverHint {
                                text: "Крок назад (Ctrl+Z)."
                            }
                        }
                        BarButton {
                            objectName: "osdMoveDone"
                            text: "Готово"
                            primary: true
                            implicitWidth: 72
                            font.bold: true
                            onClicked: w.finishOsdMove(true)
                            HoverHint {
                                text: "Зберегти. Esc — скасувати все."
                            }
                        }
                    }
                }
                // The main video's own buttons (owner, 2026-12-07, «Б»): top-left, only while the mouse moves over the
                // video; under the small windows, so a window over this corner keeps its own.
                MainVideoTools {
                    id: mainVideoTools
                    z: 29
                    fill: w.videoFill
                    canFill: w.canFillVideo
                    full: w.videoFull
                    hidden: w.osdMoving
                    onFillToggled: w.setVideoFill(!w.videoFill)
                    onFullToggled: w.toggleVideoFull()
                }
                Button {
                    objectName: "flightBarShow"
                    visible: w.flightBarHidden
                    z: 30
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 8
                    text: "▾ Панель"
                    opacity: hovered ? 1 : 0.55
                    onClicked: w.flightBarHidden = false
                    HoverHint {
                        text: "Показати панель (F10)."
                    }
                }
                Rectangle {
                    objectName: "dvrNotice"
                    visible: dvrNotice.text !== ""
                    z: 22
                    anchors.bottom: parent.bottom
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottomMargin: 24
                    width: Math.min(parent.width - 32, dvrNotice.implicitWidth + 32)
                    height: dvrNotice.implicitHeight + 20
                    radius: 10
                    color: theme.overlay
                    border.color: dvrRuntime.statusLevel === "error" ? theme.overlayBad : theme.overlayOk
                    Text {
                        id: dvrNotice
                        anchors.centerIn: parent
                        width: Math.min(implicitWidth, parent.parent.width - 64)
                        text: ""
                        color: theme.overlayText
                        wrapMode: Text.WordWrap
                        horizontalAlignment: Text.AlignHCenter
                    }
                }
            }
        }
    }
    // Calm colours on the dark panel: dark buttons with a thin frame, «Готово» in the panel's green.
    component BarButton: Button {
        id: bb
        property bool primary: false
        implicitHeight: 28
        font.pixelSize: 12
        contentItem: Text {
            text: bb.text
            font: bb.font
            color: bb.primary ? "#06130d" : (bb.enabled ? theme.overlayText : "#6f8092")
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            radius: 6
            color: bb.primary ? (bb.down || bb.hovered ? "#5fe09b" : theme.overlayOk) : (bb.down ? "#2a3a4d" : (bb.hovered ? "#22364b" : "#132235"))
            border.color: bb.primary ? "transparent" : (bb.hovered ? "#7897b5" : "#3a4b5e")
        }
    }
    function openHub(popup, loader, key) {
        if (!loader.active) {
            loader.active = true;
        }
        if (loader.item && key)
            loader.item.select(key);
        popup.open();
    }
    // Each setting lives in one place of the menu: OSD on the flight screen settings, recording in the
    // flight log, the backup in the account; the rest in the station settings.
    function openStationSettings(key) {
        if (key === "osd") {
            openOsdSettings();
            return;
        }
        if (key === "backup") {
            openHub(stationSettingsPopup, stationSettingsContent, "station");
            return;
        }
        openHub(stationSettingsPopup, stationSettingsContent, key === "appearance" ? "" : key);
    }
    property bool accountCameraPassword: false
    function openAccount(key) {
        if (key === "server") {
            serverSettingsContent.active = true;
            serverSettingsPopup.open();
        } else {
            // From the home screen's reminder: «Пароль камер» opens ready for typing.
            accountCameraPassword = key === "cameraPassword";
            accountSettingsContent.active = true;
            accountSettingsPopup.open();
        }
    }
    // Vehicle presets and OSD live in the one Settings section.
    // «Інструкції», with one of them opened (from «Пульт»: the radio one).
    property string instructionsGuide: ""
    function openInstructions(key) {
        instructionsGuide = key;
        instructionsPopup.open();
    }
    function openVehicleSettings(key) {
        openStationSettings(key || "controller");
    }
    // No «Сервіс» any more (owner, 2.0.44 tests): firmware = the camera card button; no «Діагностика» (2.0.46
    // tests): its file for the developer is the «Звіт» line in «Зв’язок».
    function openService(key) {
        if (key === "firmware") {
            firmwarePopup.open();
            return;
        }
        connectionPopup.open();
    }
    CenterPopup {
        id: stationSettingsPopup
        objectName: "stationSettingsPopup"
        maxWidth: 1240
        maxHeight: 900
        fill: theme.glassDense
        onClosed: stationSettingsContent.active = false
        contentItem: Loader {
            id: stationSettingsContent
            objectName: "stationSettingsContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                TabbedHub {
                    anchors.fill: parent
                    anchors.margins: 16
                    title: "Налаштування станції"
                    tabs: [
                        {
                            key: "controller",
                            label: "Пульт",
                            detail: controllerActions.via === "script" ? "Усі канали (скрипт)" : (controllerRuntime.controllerName ? controllerRuntime.controllerName : "Не підключено")
                        },
                        {
                            key: "recording",
                            label: "Запис відео",
                            detail: dvrRuntime.options.format.toUpperCase() + " · " + ({
                                    clean: "чисте відео",
                                    screen: "як на екрані",
                                    custom: "вибраний вміст"
                                })[dvrRuntime.options.content]
                        },
                        {
                            key: "broadcast",
                            label: "Трансляція",
                            detail: broadcastRuntime.destinationSet ? broadcastRuntime.contentLabel + " · " + broadcastRuntime.protocol.toUpperCase() : "Адресу не задано"
                        },
                        {
                            key: "station",
                            label: "Перенесення даних",
                            detail: "Копія у файл і відновлення"
                        }
                    ]
                    pages: ({
                            controller: controllerPage,
                            recording: recordingSettingsPage,
                            broadcast: broadcastPage,
                            station: stationPage
                        })
                    onCloseRequested: stationSettingsPopup.close()

                    Component {
                        id: controllerPage
                        ControllerPanel {
                            onInstructionsRequested: {
                                stationSettingsPopup.close();
                                w.openInstructions("radio");
                            }
                        }
                    }
                    Component {
                        id: recordingSettingsPage
                        RecordingSettingsPanel {}
                    }
                    Component {
                        id: broadcastPage
                        BroadcastSettingsPanel {}
                    }
                    Component {
                        id: stationPage
                        DataTransferPanel {
                            onCloseRequested: stationSettingsPopup.close()
                        }
                    }
                }
            }
        }
    }
    // Flashing a camera that is not on the network (from «+ Додати пристрій»); the owner chose to drop «Сервіс».
    CenterPopup {
        id: flashPopup
        objectName: "flashPopup"
        maxWidth: 1000
        maxHeight: 760
        fill: theme.glassDense
        closePolicy: Popup.NoAutoClose
        onAboutToShow: flashContent.active = true
        onClosed: flashContent.active = false
        contentItem: Loader {
            id: flashContent
            anchors.fill: parent
            anchors.margins: 16
            active: false
            sourceComponent: Component {
                CameraFlashPanel {
                    onCloseRequested: flashPopup.close()
                }
            }
        }
    }
    // «Додавання камери»: one window from «found» to «on the home screen» (camera_add; owner, 2026-12-05).
    CenterPopup {
        id: cameraAddPopup
        objectName: "cameraAddPopup"
        readonly property bool wanted: typeof cameraAdd !== "undefined" && cameraAdd !== null && cameraAdd.shown
        maxWidth: cameraAddContent.item && cameraAddContent.item.adapter ? 1000 : 620
        maxHeight: cameraAddContent.item && cameraAddContent.item.adapter ? 760 : 520
        fill: theme.glassDense
        closePolicy: Popup.NoAutoClose
        onWantedChanged: wanted ? open() : close()
        contentItem: Loader {
            id: cameraAddContent
            anchors.fill: parent
            anchors.margins: 20
            active: cameraAddPopup.wanted
            sourceComponent: Component {
                CameraAddDialog {}
            }
        }
    }
    // Flight log and records: the flights with their data, and the video recording settings.
    CenterPopup {
        id: flightsPopup
        objectName: "flightsPopup"
        maxWidth: 1240
        maxHeight: 860
        onAboutToShow: flightsContent.active = true
        onClosed: flightsContent.active = false
        contentItem: Loader {
            id: flightsContent
            objectName: "flightsContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                TabbedHub {
                    anchors.fill: parent
                    anchors.margins: 16
                    title: "Польотні логи"
                    tabs: [
                        {
                            key: "flights",
                            label: "Польоти",
                            detail: "За днями, найновіші зверху"
                        },
                        {
                            key: "video",
                            label: "Відео",
                            detail: "Записи польотів"
                        },
                        {
                            key: "reports",
                            label: "Звіти",
                            detail: "Станція робить їх сама"
                        }
                    ]
                    pages: ({
                            flights: flightsPage,
                            video: videoRecordingPage,
                            reports: reportsPage
                        })
                    onCloseRequested: flightsPopup.close()
                    Component {
                        id: flightsPage
                        FlightLogPanel {
                            onCloseRequested: flightsPopup.close()
                        }
                    }
                    Component {
                        id: reportsPage
                        ReportsPanel {}
                    }
                    Component {
                        id: videoRecordingPage
                        RecordingPanel {
                            onSettingsRequested: {
                                flightsPopup.close();
                                w.openStationSettings("recording");
                            }
                        }
                    }
                }
            }
        }
    }
    // First setup of the station (account and network); shown once, until an account exists.
    FirstRunWizard {
        id: firstRunWizard
    }
    Timer {
        interval: 400
        running: account.needsSetup
        onTriggered: if (account.needsSetup && !firstRunWizard.opened)
            firstRunWizard.begin(false)
    }
    CenterPopup {
        id: instructionsPopup
        objectName: "instructionsPopup"
        maxWidth: 760
        maxHeight: 820
        // Long texts: a dense background, nothing of the screen behind shows through the words.
        fill: theme.glassDense
        onAboutToShow: instructionsContent.active = true
        onClosed: instructionsContent.active = false
        contentItem: Loader {
            id: instructionsContent
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                InstructionsPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    transport: player.transport
                    openKey: w.instructionsGuide
                    onCloseRequested: instructionsPopup.close()
                }
            }
        }
    }
    CenterPopup {
        id: whatsNewPopup
        objectName: "whatsNewPopup"
        maxWidth: 760
        maxHeight: 760
        contentItem: WhatsNewPanel {
            anchors.fill: parent
            anchors.margins: 16
            onCloseRequested: whatsNewPopup.close()
        }
    }
    // Two separate windows: the account (⚙ next to the account) and the current server (⚙ next to the server).
    CenterPopup {
        id: accountSettingsPopup
        objectName: "accountSettingsPopup"
        maxWidth: 820
        maxHeight: 720
        padding: 20
        onClosed: accountSettingsContent.active = false
        contentItem: Loader {
            id: accountSettingsContent
            objectName: "accountSettingsContent"
            active: false
            sourceComponent: Component {
                AccountPanel {
                    anchors.fill: parent
                    startCameraPassword: w.accountCameraPassword
                    onCloseRequested: accountSettingsPopup.close()
                }
            }
        }
    }
    CenterPopup {
        id: serverSettingsPopup
        objectName: "serverSettingsPopup"
        maxWidth: 980
        maxHeight: 800
        padding: 20
        onClosed: serverSettingsContent.active = false
        contentItem: Loader {
            id: serverSettingsContent
            objectName: "serverSettingsContent"
            active: false
            sourceComponent: Component {
                ServerPanel {
                    anchors.fill: parent
                    onCloseRequested: serverSettingsPopup.close()
                }
            }
        }
    }
    CenterPopup {
        id: osdSettingsPopup
        objectName: "osdSettingsPopup"
        maxWidth: 1180
        maxHeight: 900
        onAboutToShow: osdSettingsLoader.active = true
        contentItem: Loader {
            id: osdSettingsLoader
            objectName: "osdSettingsLoader"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                OsdSettingsPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    onCloseRequested: osdSettingsPopup.close()
                    onArrangeOnScreen: {
                        osdSettingsPopup.close();
                        if (!w.connected && !w.setupMode)
                            setupScreen.start();
                        w.startOsdMove();
                    }
                }
            }
        }
    }
    // No system title bar: leaving the program is a menu item and always asks first.
    function askQuit() {
        quitConfirm.open();
    }
    // Window buttons of the home menu. A smaller window keeps 80 % of its display, centred.
    function toggleMaximized() {
        if (w.visibility === Window.Maximized || w.visibility === Window.FullScreen) {
            var g = w.screen;
            w.showNormal();
            w.width = Math.round(g.width * 0.8);
            w.height = Math.round(g.height * 0.8);
            w.x = g.virtualX + Math.round((g.width - w.width) / 2);
            w.y = g.virtualY + Math.round((g.height - w.height) / 2);
        } else
            w.showFullScreen();
    }
    // The whole screen without the Windows taskbar, always (owner decision); □ or F11 back to a window
    // is remembered until the pilot goes back to the whole screen.
    Settings {
        id: windowPrefs
        location: StandardPaths.writableLocation(StandardPaths.AppLocalDataLocation) + "/window.ini"
        category: "window"
        property bool fullScreen: true
    }
    readonly property bool startFullScreen: windowPrefs.fullScreen
    onVisibilityChanged: function (v) {
        if (v === Window.FullScreen)
            windowPrefs.fullScreen = true;
        else if (v === Window.Maximized || v === Window.Windowed) {
            windowPrefs.fullScreen = false;
            // The window made smaller another way (the home menu's □): the video is no longer on the whole screen.
            if (w.videoFull) {
                w.videoFull = false;
                w.videoFullBefore = null;
                w.flightBarHidden = false;
                w.rememberVideoFull(false);
            }
        }
    }
    // The flight screen opens the way the pilot left it: the video on the whole screen again.
    Connections {
        target: pages
        function onCurrentIndexChanged() {
            if (pages.currentIndex === 1 && !w.videoFull && typeof uiPreferences !== "undefined" && uiPreferences !== null && uiPreferences.videoFullScreen === true)
                w.enterVideoFull();
            if (pages.currentIndex === 1)
                w.restoreFlightScreen();
        }
    }
    function moveToNextScreen() {
        var list = Qt.application.screens;
        if (list.length < 2)
            return;
        var i = 0;
        for (var k = 0; k < list.length; k++)
            if (list[k].name === w.screen.name)
                i = k;
        var next = list[(i + 1) % list.length];
        var wasFull = w.visibility === Window.FullScreen;
        var wasMax = w.visibility !== Window.Windowed;
        w.showNormal();
        w.screen = next;
        w.x = next.virtualX + Math.round((next.width - w.width) / 2);
        w.y = next.virtualY + Math.round((next.height - w.height) / 2);
        if (wasFull)
            w.showFullScreen();
        else if (wasMax)
            w.showMaximized();
    }
    Popup {
        id: quitConfirm
        objectName: "quitConfirm"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(460, w.width - 40)
        padding: 22
        background: Rectangle {
            color: theme.glass
            radius: 14
            border.color: theme.lineStrong
        }
        readonly property bool armed: t.armed === true && t.connected === true
        ColumnLayout {
            width: parent.width
            spacing: 12
            Text {
                text: "Вийти з FPV Uhyliant?"
                color: fg
                font.pixelSize: 22
                font.bold: true
            }
            Text {
                text: quitConfirm.armed ? "Дрон заармлено. Після виходу на станції зникнуть відео й телеметрія; на сам дрон це не впливає." : (connected ? "Відео й телеметрія на станції зупиняться. Запис і чорна скринька збережуться." : "Програму буде закрито.")
                color: quitConfirm.armed ? theme.bad : sub
                wrapMode: Text.Wrap
                Layout.fillWidth: true
                font.pixelSize: 14
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Item {
                    Layout.fillWidth: true
                }
                Button {
                    objectName: "quitCancel"
                    text: "Скасувати"
                    Layout.preferredHeight: theme.target
                    onClicked: quitConfirm.close()
                }
                Button {
                    objectName: "quitAccept"
                    text: "Вийти"
                    font.bold: true
                    Layout.preferredHeight: theme.target
                    onClicked: {
                        quitConfirm.close();
                        w.closingDown = true;
                        w.close();
                    }
                    background: Rectangle {
                        radius: theme.radius
                        color: parent.hovered ? theme.badTint : theme.surface2
                        border.color: theme.bad
                    }
                }
            }
        }
    }
    // «Втрачено» (owner, 2026-12-05): one confirmation, then the station archives the camera and closes its access.
    Dialog {
        id: lostConfirm
        objectName: "lostConfirm"
        modal: true
        anchors.centerIn: Overlay.overlay
        title: "Дрон втрачено?"
        standardButtons: Dialog.Cancel
        // The camera that flew (owner, 2026-12-08: «Втрачено» is in «Підсумок польоту», after the flight screen).
        property string deviceId: ""
        property string deviceName: ""
        function ask(id, name) {
            deviceId = id;
            deviceName = name;
            open();
        }
        Column {
            spacing: 14
            width: 420
            Text {
                objectName: "lostConfirmText"
                width: parent.width
                text: "Камера «" + (lostConfirm.deviceName || "") + "» піде в архів як втрачена. Станція сама:\n• зупинить керування дроном через станцію;\n• запише останню точку дрона, хто й коли натиснув;\n• прибере камеру з мережі групи й перестане приймати її відео;\n• більше не підключатиметься до неї.\nПовернути камеру можна з архіву (її варто перепрошити)."
                color: fg
                wrapMode: Text.Wrap
            }
            Button {
                objectName: "lostConfirmYes"
                text: "Так, втрачено"
                onClicked: {
                    var id = lostConfirm.deviceId;
                    lostConfirm.close();
                    cameraLost.markLost(id);  // the drone's last position: kept from the flight
                    if (connected && devicesModel.activeId === id)
                        disconnectDevice();
                    homePanel.openArchive();  // the archive card says what was done
                }
                contentItem: Text {
                    text: parent.text
                    font: parent.font
                    color: "white"
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 7
                    color: theme.bad
                }
            }
        }
    }
    Dialog {
        id: leaveFlightConfirm
        objectName: "leaveFlightConfirm"
        modal: true
        anchors.centerIn: Overlay.overlay
        title: "Дрон озброєний. Вийти з польоту?"
        standardButtons: Dialog.Yes | Dialog.No
        onAccepted: disconnectDevice()
        Text {
            text: "Відео і телеметрія на станції зупиняться. На сам дрон це не впливає."
            color: fg
            wrapMode: Text.Wrap
            width: 360
        }
    }
    SideSheet {
        id: videoPresetsPopup
        objectName: "videoPresetsPopup"
        onAboutToShow: videoPresetsContent.active = true
        contentItem: Loader {
            id: videoPresetsContent
            objectName: "videoPresetsContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                VideoPresetsPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    onCloseRequested: videoPresetsPopup.close()
                }
            }
        }
    }
    // «Підсумок польоту» (owner, 2026-12-08, points 1, 2, 4, 6, 7): a flight without problems gets no window, only
    // a 5-second notice; otherwise the coloured verdict, one line per real cause, four numbers (flight_verdict.py).
    Connections {
        target: blackBox
        function onFinished() {
            if ((blackBox.lastVerdict.level || "") === "ok") {
                flightOkNotice.open();
                flightOkTimer.restart();
            } else {
                flightSummaryPopup.open();
            }
        }
    }
    Popup {
        id: flightOkNotice
        objectName: "flightOkNotice"
        modal: false
        focus: false
        closePolicy: Popup.NoAutoClose
        x: Math.round((w.width - width) / 2)
        y: 24
        padding: 0
        background: Rectangle {
            radius: 10
            color: theme.glass
            border.color: theme.ok
        }
        contentItem: Row {
            leftPadding: 16
            rightPadding: 16
            topPadding: 10
            bottomPadding: 10
            spacing: 8
            Text {
                text: "✓"
                color: theme.ok
                font.pixelSize: 16
                font.bold: true
            }
            Text {
                objectName: "flightOkNoticeText"
                text: blackBox.lastVerdict.notice || "Політ без проблем"
                color: theme.text
                font.pixelSize: 15
            }
        }
        MouseArea {
            anchors.fill: parent
            onClicked: flightOkNotice.close()
        }
    }
    Timer {
        id: flightOkTimer
        interval: 5000
        onTriggered: flightOkNotice.close()
    }
    Popup {
        id: flightSummaryPopup
        objectName: "flightSummaryPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(600, w.width - 40)
        padding: 18
        readonly property string level: blackBox.lastVerdict.level || "warn"
        readonly property color levelColor: level === "bad" ? theme.bad : level === "ok" ? theme.ok : theme.warn
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        contentItem: ColumnLayout {
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: "Підсумок польоту"
                    color: theme.text
                    font.pixelSize: 20
                    font.bold: true
                }
                Item {
                    Layout.fillWidth: true
                }
                Text {
                    text: (blackBox.lastSummary.camera || "") + (blackBox.lastSummary.started ? " · " + blackBox.lastSummary.started : "")
                    color: theme.textDim
                    font.pixelSize: 13
                }
            }
            // 1. The verdict, coloured.
            Rectangle {
                objectName: "flightSummaryVerdict"
                Layout.fillWidth: true
                implicitHeight: verdictText.implicitHeight + 20
                radius: 9
                color: flightSummaryPopup.level === "bad" ? theme.badTint : flightSummaryPopup.level === "ok" ? theme.okTint : theme.warnTint
                border.color: flightSummaryPopup.levelColor
                Text {
                    id: verdictText
                    anchors.verticalCenter: parent.verticalCenter
                    x: 14
                    text: (flightSummaryPopup.level === "ok" ? "✓ " : "⚠ ") + (blackBox.lastVerdict.title || "")
                    color: flightSummaryPopup.levelColor
                    font.pixelSize: 18
                    font.bold: true
                }
            }
            // 4. The numbers as tiles in one row.
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: blackBox.lastTiles
                    delegate: Rectangle {
                        required property var modelData
                        objectName: "flightSummaryTile"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: tileColumn.implicitHeight + 16
                        radius: 8
                        color: theme.unknownTint
                        Column {
                            id: tileColumn
                            anchors.centerIn: parent
                            spacing: 2
                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: modelData.label
                                color: theme.textDim
                                font.pixelSize: 12
                            }
                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: modelData.value
                                color: theme.text
                                font.pixelSize: 18
                                font.bold: true
                            }
                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: modelData.hint || " "  // a blank line keeps the tiles the same height
                                color: theme.textFaint
                                font.pixelSize: 11
                            }
                        }
                    }
                }
            }
            // 2. What went wrong: one line per real cause, with its time.
            Text {
                visible: (blackBox.lastVerdict.causes || []).length > 0
                text: "Що сталося"
                color: theme.textDim
                font.pixelSize: 13
                font.bold: true
                Layout.topMargin: 2
            }
            Repeater {
                model: blackBox.lastVerdict.causes || []
                delegate: RowLayout {
                    required property var modelData
                    objectName: "flightSummaryCause"
                    Layout.fillWidth: true
                    spacing: 8
                    Rectangle {
                        Layout.alignment: Qt.AlignTop
                        Layout.topMargin: 6
                        width: 8
                        height: 8
                        radius: 4
                        color: modelData.level === "bad" ? theme.bad : theme.warn
                    }
                    Text {
                        text: modelData.text
                        color: theme.text
                        font.pixelSize: 15
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                }
            }
            Text {
                text: "Усі деталі польоту записано в польотні логи."
                color: theme.textDim
                font.pixelSize: 12
                Layout.topMargin: 4
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                // 6. «Втрачено» on the left, away from «Закрити» (owner, 2026-12-08).
                Button {
                    objectName: "flightSummaryLost"
                    readonly property string cameraId: blackBox.lastSummary.cameraId || ""
                    visible: cameraId !== "" && !devicesModel.archivedItems.some(function (d) { return d.id === cameraId; })
                    text: "⚠ Втрачено"
                    font.bold: true
                    onClicked: {
                        flightSummaryPopup.close();
                        lostConfirm.ask(cameraId, blackBox.lastSummary.camera || "");
                    }
                    contentItem: Text {
                        text: parent.text
                        font: parent.font
                        color: "white"
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 7
                        color: parent.hovered ? Qt.darker(theme.bad, 1.2) : theme.bad
                    }
                    HoverHint {
                        text: "Дрон втрачено: станція спершу перепитає, потім зупинить керування через станцію, запише останню точку польоту, відправить камеру в архів і закриє їй доступ."
                    }
                }
                Item {
                    Layout.fillWidth: true
                }
                // The full flight recorder (owner, 2026-12-08, «А»): the timeline and the recorded file.
                Button {
                    objectName: "flightSummaryChart"
                    visible: blackBox.lastHasChart
                    text: "Відкрити графік"
                    onClicked: blackBox.openLastChart()
                    HoverHint {
                        text: "Графік польоту в браузері: кадри, втрати, затримка, керування, батарея, камера; обриви відео позначено червоним."
                    }
                }
                Button {
                    objectName: "flightSummaryOpen"
                    text: blackBox.lastHasChart ? "Показати файл" : "Відкрити папку польоту"
                    onClicked: blackBox.lastHasChart ? blackBox.showLastFile() : blackBox.openLastFlight()
                    HoverHint {
                        text: "Повний запис польоту (recorder.jsonl.gz) у папці польоту, разом із логами камери."
                    }
                }
                Button {
                    objectName: "flightSummaryJournal"
                    text: "Польотні логи"
                    onClicked: {
                        flightSummaryPopup.close();
                        flightsPopup.open();
                    }
                }
                Button {
                    objectName: "flightSummaryClose"
                    text: "Закрити"
                    onClicked: flightSummaryPopup.close()
                }
            }
        }
    }
    SideSheet {
        id: hardwarePopup
        objectName: "hardwarePopup"
        stays: true
        onAboutToShow: hardwareContent.active = true
        contentItem: Loader {
            id: hardwareContent
            objectName: "hardwareContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                HardwarePanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    video: videoRuntime.diagnostics
                    decoder: player.decoder
                    telemetry: telemetryRuntime.fields
                    onCloseRequested: hardwarePopup.close()
                    onOpenFirmwareFor: function (deviceId) {
                        hardwarePopup.close();
                        w.openFirmwareFor(deviceId);
                    }
                    // «Пульт» is a line here (owner, 2026-12-05 «менше кнопок»): its ▸ opens the sticks and switches.
                    onOpenController: {
                        hardwarePopup.close();
                        controllerSidePopup.open();
                    }
                }
            }
        }
    }
    // Opened from the flight bar: a side sheet on the right, never a modal over the centre of the video.
    // «Зв’язок»: the last minute of the link as charts (opened from the link block on the flight bar).
    SideSheet {
        id: controllerSidePopup
        objectName: "controllerSidePopup"
        onAboutToShow: controllerSideContent.active = true
        onClosed: controllerSideContent.active = false
        contentItem: Loader {
            id: controllerSideContent
            objectName: "controllerSideContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                ControllerPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    onCloseRequested: controllerSidePopup.close()
                    onInstructionsRequested: {
                        controllerSidePopup.close();
                        w.openInstructions("radio");
                    }
                }
            }
        }
    }
    // Measuring the video delay: a big square flashes; the camera looks at it.
    Popup {
        id: delayPopup
        objectName: "delayPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(620, w.width - 40)
        height: Math.min(620, w.height - 40)
        closePolicy: Popup.NoAutoClose
        background: Rectangle {
            color: "black"
            radius: 14
        }
        onClosed: videoDelay.stop()
        contentItem: ColumnLayout {
            spacing: 10
            Rectangle {
                objectName: "delaySquare"
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: Math.min(parent.width, parent.height - 120)
                Layout.preferredHeight: Layout.preferredWidth
                color: videoDelay.bright ? "white" : "black"
                border.color: "#333"
            }
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                color: "white"
                font.pixelSize: 15
                text: videoDelay.running ? videoDelay.message + " · " + videoDelay.count + " з " + videoDelay.needed : videoDelay.message
            }
            Button {
                Layout.alignment: Qt.AlignHCenter
                text: videoDelay.running ? "Скасувати" : "Готово"
                onClicked: delayPopup.close()
            }
        }
    }
    SideSheet {
        id: connectionPopup
        objectName: "connectionPopup"
        stays: true
        onAboutToShow: connectionContent.active = true
        onClosed: connectionContent.active = false
        contentItem: Loader {
            id: connectionContent
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                ConnectionPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    transport: player.transport
                    history: flightBar.history
                    outages: flightBar.outages
                    linkLabel: flightBar.linkKindLabel
                    starlink: flightBar.linkKind === "starlink"
                    lastCause: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.lastOutageCause : ""
                    outageList: linkDoctor.outages
                    onCloseRequested: connectionPopup.close()
                    onOpenUdpGuide: {
                        connectionPopup.close();
                        w.openInstructions("udp");
                    }
                    onMeasureDelay: {
                        connectionPopup.close();
                        delayPopup.open();
                        videoDelay.start();
                    }
                    onOpenStarlink: {
                        connectionPopup.close();
                        starlinkPopup.open();
                    }
                }
            }
        }
    }
    SideSheet {
        id: starlinkPopup
        objectName: "starlinkPopup"
        stays: true
        onAboutToShow: starlinkContent.active = true
        contentItem: Loader {
            id: starlinkContent
            objectName: "starlinkContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                StarlinkPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    onCloseRequested: starlinkPopup.close()
                }
            }
        }
    }
    CenterPopup {
        id: firmwarePopup
        objectName: "firmwarePopup"
        maxWidth: 900
        maxHeight: 700
        onAboutToShow: firmwarePanelLoader.active = true
        onOpened: if (firmwarePanelLoader.item)
            firmwarePanelLoader.item.activeDevice()
        edge: theme.warn
        contentItem: Loader {
            id: firmwarePanelLoader
            objectName: "firmwarePanelLoader"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                FirmwareCenter {
                    anchors.fill: parent
                    anchors.margins: 18
                    onCloseRequested: firmwarePopup.close()
                }
            }
        }
    }
    CenterPopup {
        id: updatePopup
        objectName: "updatePopup"
        maxWidth: 740
        maxHeight: 580
        onAboutToShow: updateContent.active = true
        contentItem: Loader {
            id: updateContent
            objectName: "updateContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                UpdatePanel {
                    anchors.fill: parent
                    anchors.margins: 18
                    onCloseRequested: updatePopup.close()
                }
            }
        }
    }
    Popup {
        id: devices
        objectName: "devices"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(960, w.width - 40)
        height: Math.min(660, w.height - 60)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        onAboutToShow: {
            devicesContent.active = true;
            if (!devicesModel.scanning && devicesModel.discovered.length === 0)
                devicesModel.discoverOpenIPC();
        }
        contentItem: Loader {
            id: devicesContent
            objectName: "devicesContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                DevicesPanel {
                    anchors.fill: parent
                    anchors.margins: 18
                    onCloseRequested: devices.close()
                    onFlashRequested: {
                        devices.close();
                        flashPopup.open();
                    }
                }
            }
        }
    }
    Popup {
        id: backupFailurePopup
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(500, w.width - 40)
        padding: 18
        background: Rectangle {
            color: theme.glass
            border.color: theme.bad
            radius: 12
        }
        contentItem: ColumnLayout {
            spacing: 12
            Text {
                id: backupFailureText
                color: fg
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Button {
                text: "Зрозуміло"
                onClicked: backupFailurePopup.close()
            }
        }
    }
}
