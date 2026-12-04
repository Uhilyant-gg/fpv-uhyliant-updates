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
    property bool setupMode: setupSim.active
    onSetupModeChanged: {
        w.mainSource = -1;
        extraWindows.setDemo(setupMode);
    }
    property var t: setupMode ? setupSim.telemetry : telemetryRuntime.telemetry
    property var vd: setupMode ? setupSim.video : videoRuntime.diagnostics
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
    function demoSync(p) {
        // The teaching streams are three cameras of one flight: each player keeps to the shared clock.
        if (setupSim.paused || !extraWindows.demo || extraWindows.demoClock <= 0 || p.duration <= 0)
            return;
        var want = (Date.now() - extraWindows.demoClock) % p.duration;
        var off = Math.abs(p.position - want);
        if (off > 400 && off < p.duration - 400)
            p.position = want;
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
        timelineRuntime.recordEvent("camera-selected");
        streamWorkspace.autoSelect();
        if (devicesModel.activeName !== "" && streamWorkspace.state.primaryId !== "")
            startSelected();
    }
    function disconnectDevice() {
        primaryDetached = false;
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
            extraWindows.closeAll();
            w.mainSource = -1;
            connectionsRuntime.resumeListening();
        } else
            connectionsRuntime.pauseListening();
    }
    function attachDvrSink() {
        var sink = player.videoOutput ? player.videoOutput.videoSink : null;
        dvrRuntime.setVideoSink(sink);
        broadcastRuntime.setVideoSink(sink);
        linkMonitor.setVideoSink(sink);
        videoDelay.setVideoSink(sink);
    }
    property bool linkWatchActive: connected
    // The drone's way on the map is kept for the whole time on the flight screen (real or simulated).
    property bool trackActive: (connected) || setupMode
    onTrackActiveChanged: flightTrack.setActive(trackActive)
    onLinkWatchActiveChanged: {
        linkMonitor.setActive(linkWatchActive);
        linkDoctor.setActive(linkWatchActive);
        controllerActions.setActive(linkWatchActive);
        starlinkDish.setActive(linkWatchActive);
        cameraAudio.setActive(linkWatchActive);
        blackBox.setActive(linkWatchActive);
        windRuntime.setActive(linkWatchActive);
        mapTiles.setActive(linkWatchActive);
        fcLink.setActive(linkWatchActive);
        if (linkWatchActive) {
            flightAlerts.resetSession();
            flightSummaryPopup.close();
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
                if (setupMode)
                    setupSim.toggleRecording();
                else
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
        target: telemetryRuntime
        function onChanged() {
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
            layer.enabled: extraWindows.mainDisplay.adjusted === true || detachedPrimaryZoom.zoomed
            layer.textureSize: detachedPrimaryZoom.textureSize(width, height)
            layer.smooth: true
            layer.effect: PictureEffect {
                settings: extraWindows.mainDisplay
                zoom: detachedPrimaryZoom.rect
            }
            VideoZoom {
                id: detachedPrimaryZoom
            }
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
        enabled: pages.currentIndex === 1
        onActivated: {
            for (var i = 0; i < extraWindows.windows.length; i++)
                if (extraWindows.windows[i].fullscreen)
                    extraWindows.setFullscreen(i, false);
        }
    }
    Shortcut {
        sequence: "F10"
        enabled: pages.currentIndex === 1
        onActivated: w.flightBarHidden = !w.flightBarHidden
    }
    Shortcut {
        sequence: "F9"
        enabled: (connected) || setupMode
        onActivated: setupMode ? setupSim.toggleRecording() : dvrRuntime.toggle()
    }
    // Service tools (diagnostics, camera firmware, hardware check) are not in the menu: Ctrl+Shift+D.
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
        onActivated: w.visibility = w.visibility === Window.FullScreen ? Window.Maximized : Window.FullScreen
    }
    StackLayout {
        id: pages
        objectName: "mainPages"
        currentIndex: !connected && !setupMode ? 0 : 1
        anchors.fill: parent
        HomePanel {
            onOpenWhatsNew: whatsNewPopup.open()
            onOpenInstructions: w.openInstructions("")
            onOpenFlightScreenSettings: setupSim.start()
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
            onOpenPreflightFor: function (deviceId) {
                devicesModel.setActive(deviceId);
                streamWorkspace.autoSelect();
                preflightPopup.open();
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
            onOpenPreflight: preflightPopup.open()
            onOpenTimeline: w.openService("timeline")
            onOpenOsdSettings: w.openVehicleSettings("osd")
            onOpenBackup: w.openStationSettings("backup")
            onConnectDevice: function (deviceId) {
                if (groupServer.flights[deviceId] || updater.updateRequired || !canFly(deviceId))
                    return;
                setupSim.stop();
                w.connectDevice(deviceId);
                if (connected)
                    preflightPopup.open();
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
                visible: !w.flightBarHidden
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                height: visible ? implicitHeight : 0
                telemetry: t
                video: vd
                keysChannel: w.keysChannel
                cameraName: w.setupMode ? "Симуляція" : devicesModel.activeName
                presetName: videoPresets.label
                linkKind: w.setupMode ? "starlink" : (connectionsRuntime.selected[devicesModel.activeId] || "")
                linkKindLabel: {
                    var k = linkKind;
                    var types = connectionsRuntime.types;
                    for (var i = 0; i < types.length; i++)
                        if (types[i].key === k)
                            return types[i].label;
                    return "";
                }
                linkStatus: w.setupMode ? ({
                        state: "available",
                        label: "48 мс"
                    }) : ((connectionsRuntime.statuses[devicesModel.activeId] || {})[linkKind] || ({}))
                linkHistory: w.setupMode ? setupSim.linkHistory : linkMonitor.history
                starlinkText: w.setupMode ? setupSim.starlinkText : ""
                linkLost: w.setupMode ? setupSim.linkLost : linkMonitor.lost
                linkLostSeconds: w.setupMode ? setupSim.linkLostSeconds : linkMonitor.lostSeconds
                linkFps: w.setupMode ? setupSim.linkFps : linkMonitor.fps
                linkWarning: w.setupMode ? setupSim.linkWarning : linkDoctor.level === "warning"
                onOpenPresets: videoPresetsPopup.open()  // one list for all the cameras: the window has no streams
                onOpenHardware: hardwarePopup.open()
                onOpenController: controllerSidePopup.open()
                onOpenConnection: connectionPopup.open()
                onOpenStarlink: starlinkPopup.open()
                onOpenBroadcastSettings: w.openStationSettings("broadcast")
                onHideRequested: w.flightBarHidden = true
                onLeaveFlight: {
                    if (w.setupMode)
                        setupSim.stop();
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
                // Setting up the flight screen: a picture that moves stands in for the camera's video.
                Image {
                    objectName: "setupVideo"
                    visible: w.setupMode && !setupSim.videoEffect.lost
                    source: "setup-view.jpg"
                    fillMode: Image.PreserveAspectCrop
                    // Swapped with a window (the map on the big screen): the picture takes that window's place, like the video.
                    readonly property var box: videoOut.box
                    clip: box !== null
                    width: box ? box.width : parent.width * 1.12
                    height: box ? box.height : parent.height * 1.12
                    z: box ? videoOut.z : -1
                    property real phase: 0
                    x: box ? box.x : -parent.width * 0.06 + Math.sin(phase) * parent.width * 0.05
                    y: box ? box.y : -parent.height * 0.06 + Math.cos(phase * 0.7) * parent.height * 0.04
                    NumberAnimation on phase {
                        running: w.setupMode && !setupSim.paused
                        from: 0
                        to: Math.PI * 2
                        duration: 24000
                        loops: Animation.Infinite
                    }
                }
                // The main teaching stream: a real FPV flight that loops, over the picture (which stays if the file is missing).
                Item {
                    id: setupDemo
                    objectName: "setupDemoVideo"
                    readonly property string url: w.setupMode ? extraWindows.demoUrl("demo-main") : ""
                    // A bad simulated link: the picture holds, then goes; lost packets make it stutter.
                    // The simulated link and this stream's simulated preset (a weak one: a softer picture).
                    readonly property var effect: Object.assign({}, setupSim.videoEffect, {
                        soft: (setupSim.videoEffect.softs || {})["0"] || 0
                    })
                    readonly property bool hold: setupSim.paused || effect.frozen === true
                    onHoldChanged: if (url !== "") {
                        if (hold)
                            setupDemoPlayer.pause();
                        else {
                            setupDemoPlayer.play();
                            w.demoSync(setupDemoPlayer);
                        }
                    }
                    visible: url !== "" && effect.lost !== true
                    readonly property var box: videoOut.box
                    x: box ? box.x : 0
                    y: box ? box.y : 0
                    width: box ? box.width : parent.width
                    height: box ? box.height : parent.height
                    z: box ? videoOut.z : -0.5
                    clip: true
                    Rectangle {
                        anchors.fill: parent
                        color: "black"
                    }
                    MediaPlayer {
                        id: setupDemoPlayer
                        source: setupDemo.url
                        loops: MediaPlayer.Infinite
                        videoOutput: setupDemoOut
                        onSourceChanged: if (source.toString() !== "")
                            play()
                        else
                            stop()
                        onMediaStatusChanged: if (mediaStatus === MediaPlayer.BufferedMedia)
                            w.demoSync(setupDemoPlayer)
                    }
                    Timer {
                        interval: 3000
                        repeat: true
                        running: setupDemoPlayer.playing
                        onTriggered: w.demoSync(setupDemoPlayer)
                    }
                    Timer {
                        // lost packets: the picture sticks for a moment now and then
                        interval: 350 + Math.random() * 700
                        repeat: true
                        running: setupDemo.effect.stutter === true && !setupDemo.hold
                        onTriggered: {
                            interval = 350 + Math.random() * 700;
                            setupDemoPlayer.pause();
                            stutterResume.restart();
                        }
                        onRunningChanged: if (!running && !setupDemo.hold && setupDemo.url !== "")
                            setupDemoPlayer.play()
                    }
                    Timer {
                        id: stutterResume
                        interval: 160
                        onTriggered: if (!setupDemo.hold)
                            setupDemoPlayer.play()
                    }
                    VideoOutput {
                        id: setupDemoOut
                        anchors.fill: parent
                        fillMode: VideoOutput.PreserveAspectCrop
                        layer.enabled: extraWindows.mainDisplay.adjusted === true || Number(setupDemo.effect.blocks) > 0 || Number(setupDemo.effect.noise) > 0 || Number(setupDemo.effect.soft) > 0 || demoZoom.zoomed
                        layer.textureSize: demoZoom.textureSize(width, height)
                        layer.smooth: true
                        layer.effect: PictureEffect {
                            settings: extraWindows.mainDisplay
                            signal: setupDemo.effect
                            zoom: demoZoom.rect
                        }
                        VideoZoom {
                            id: demoZoom
                            objectName: "demoVideoZoom"
                        }
                    }
                    // The licence of the teaching video asks to name its author.
                    Text {
                        anchors.left: parent.left
                        anchors.bottom: parent.bottom
                        anchors.margins: 6
                        text: "Навчальне відео: Chauncy Earl, CC BY 3.0"
                        color: "#ccf4f7fb"
                        font.pixelSize: 10
                        style: Text.Outline
                        styleColor: "#99000000"
                    }
                }
                // Clearly not a real flight: the banner, the scenarios to see every warning, and leaving. «▾»
                // slides it down out of the way; a small tab at the bottom brings it back.
                Rectangle {
                    id: setupBanner
                    objectName: "setupBanner"
                    visible: w.setupMode
                    property bool hidden: false
                    onVisibleChanged: if (!visible)
                        hidden = false  // every new setup starts with the banner shown
                    z: 76
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: hidden ? parent.height + 4 : parent.height - height - 14
                    Behavior on y {
                        NumberAnimation {
                            duration: 200
                            easing.type: Easing.OutCubic
                        }
                    }
                    width: Math.min(parent.width - 24, setupColumn.implicitWidth + 28)
                    height: setupColumn.implicitHeight + 18
                    radius: 10
                    color: "#c43a2a05"  // half see-through, like everything over the video
                    border.color: theme.overlayWarn
                    border.width: 2
                    ColumnLayout {
                        id: setupColumn
                        anchors.centerIn: parent
                        spacing: 6
                        RowLayout {
                            spacing: 8
                            Layout.alignment: Qt.AlignHCenter
                            Text {
                                text: "СИМУЛЯЦІЯ — дані не справжні"
                                color: "white"
                                font.pixelSize: 15
                                font.bold: true
                            }
                            SimButton {
                                objectName: "setupPause"
                                text: setupSim.paused ? "▶ Далі" : "❚❚ Пауза"
                                on: setupSim.paused
                                onClicked: setupSim.togglePause()
                                ToolTip.visible: hovered
                                ToolTip.text: setupSim.paused ? "Продовжити політ" : "Зупинити політ (пауза)"
                            }
                            SimButton {
                                objectName: "setupTour"
                                text: "Показати все по черзі"
                                on: setupSim.touring
                                onClicked: setupSim.toggleTour()
                                ToolTip.visible: hovered
                                ToolTip.text: "Сценарії змінюються самі кожні 15 с"
                            }
                            SimButton {
                                objectName: "setupClear"
                                text: "Усе добре"
                                on: setupSim.activeScenarios.length === 0
                                onClicked: setupSim.clearScenarios()
                            }
                            SimButton {
                                objectName: "setupDone"
                                text: "Вийти"
                                onClicked: setupSim.stop()
                            }
                            SimButton {
                                objectName: "setupHide"
                                text: "▾"
                                font.pixelSize: 15
                                Accessible.name: "Сховати вниз"
                                ToolTip.visible: hovered
                                ToolTip.text: "Сховати вниз, щоб не заважала"
                                onClicked: setupBanner.hidden = true
                            }
                        }
                        // The scenarios in groups; each is switched on and off by itself, so they combine.
                        GridLayout {
                            columns: 2
                            columnSpacing: 8
                            rowSpacing: 4
                            Layout.alignment: Qt.AlignHCenter
                            Repeater {
                                model: setupSim.groups
                                delegate: Item {
                                    id: groupItem
                                    required property var modelData
                                    required property int index
                                    Layout.row: index
                                    Layout.column: 0
                                    implicitWidth: groupLabel.implicitWidth
                                    implicitHeight: 26
                                    Text {
                                        id: groupLabel
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: groupItem.modelData.label
                                        color: "#ffd88a"
                                        font.pixelSize: 12
                                        font.bold: true
                                    }
                                }
                            }
                            Repeater {
                                model: setupSim.groups
                                delegate: Flow {
                                    id: groupFlow
                                    required property var modelData
                                    required property int index
                                    Layout.row: index
                                    Layout.column: 1
                                    Layout.preferredWidth: Math.min(640, setupBanner.parent.width - 140)
                                    spacing: 4
                                    Repeater {
                                        model: setupSim.scenarios.filter(function (x) {
                                            return x.group === groupFlow.modelData.key;
                                        })
                                        delegate: SimButton {
                                            required property var modelData
                                            objectName: "setupScenario-" + modelData.key
                                            on: setupSim.activeScenarios.indexOf(modelData.key) >= 0
                                            text: modelData.label
                                            onClicked: setupSim.toggleScenario(modelData.key)
                                        }
                                    }
                                }
                            }
                        }
                        Text {
                            visible: setupSim.alertText !== ""
                            text: setupSim.alertText
                            color: "#ffd88a"
                            font.pixelSize: 13
                            wrapMode: Text.Wrap
                            horizontalAlignment: Text.AlignHCenter
                            Layout.maximumWidth: 760
                            Layout.alignment: Qt.AlignHCenter
                        }
                    }
                }
                // The hidden banner's tab: still clearly the setup mode; a press brings the banner back.
                Rectangle {
                    objectName: "setupTab"
                    visible: w.setupMode && setupBanner.hidden
                    z: 76
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.bottom
                    width: tabText.implicitWidth + 28
                    height: 30
                    radius: 8
                    color: "#ee3a2a05"
                    border.color: theme.overlayWarn
                    border.width: 2
                    Text {
                        id: tabText
                        anchors.centerIn: parent
                        text: "Симуляція ▴"
                        color: "white"
                        font.pixelSize: 13
                        font.bold: true
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: setupBanner.hidden = false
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
                        layer.enabled: extraWindows.mainDisplay.adjusted === true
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
                    fillMode: VideoOutput.PreserveAspectFit
                    // The main stream's picture settings (its ⚙): brightness, contrast... on the graphics card; the wheel zoom.
                    layer.enabled: extraWindows.mainDisplay.adjusted === true || mainZoom.zoomed
                    layer.textureSize: mainZoom.textureSize(width, height)
                    layer.smooth: true
                    layer.effect: PictureEffect {
                        settings: extraWindows.mainDisplay
                        zoom: mainZoom.rect
                    }
                    // In the simulation the teaching video lies under this output: the wheel must reach its own zoom
                    // (owner, 2026-12-04: the main video did not zoom while the separate windows did).
                    VideoZoom {
                        id: mainZoom
                        objectName: "mainVideoZoom"
                        enabled: !w.setupMode
                    }
                    // The link is lost: the last frame stays under the OSD instead of black (the banner says so).
                    Image {
                        objectName: "lastFrame"
                        anchors.fill: parent
                        visible: source.toString() !== "" && !primaryDetached
                        source: linkMonitor.lastFrameUrl
                        fillMode: Image.PreserveAspectFit
                        cache: false
                        asynchronous: true
                        Rectangle {
                            anchors.fill: parent
                            color: "#40000000"
                        }
                    }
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
                        baseZ: 30 + (extraWindows.lastUsed === index ? 12 : index * 4)
                        visible: win.open === true
                        onSwapRequested: function (s) {
                            w.swapWithWindow(s);
                        }
                    }
                }
                Rectangle {
                    id: linkBanner
                    objectName: "linkBanner"
                    // Red: lost, with the cause below. Amber: the video plays but the link is getting worse.
                    // Green: back again.
                    readonly property bool warning: !linkMonitor.lost && !linkMonitor.justRestored && linkDoctor.level === "warning" && station.alertThresholds.showLink !== 0
                    visible: (linkMonitor.text !== "" || warning)
                    z: 71
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: parent.top
                    anchors.topMargin: flightAlerts.active ? 72 : 16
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
                            visible: linkMonitor.lost && linkMonitor.lastFrameUrl !== ""
                            text: "На екрані — останній кадр перед втратою"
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
                Rectangle {
                    objectName: "starlinkSafetyBanner"
                    visible: typeof starlinkDish !== "undefined" && starlinkDish !== null && starlinkDish.safety !== undefined && starlinkDish.safety.blocked === true
                    z: 72
                    anchors.top: parent.top
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.topMargin: 16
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
                    z: 70
                    anchors.top: parent.top
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.topMargin: 16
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
                    visible: w.displayFallbackNotice !== ""
                    z: 20
                    anchors.top: parent.top
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.topMargin: 16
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
                    fcLines: fcOsd.lines
                    fcColumns: fcOsd.columns
                    fcRows: fcOsd.rows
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
    component SimButton: Button {
        property bool on: false
        font.pixelSize: 12
        font.bold: on
        background: Rectangle {
            radius: 7
            color: parent.on ? "#55ffffff" : (parent.hovered ? "#33ffffff" : "#1fffffff")
            border.color: parent.on ? "white" : "transparent"
        }
        contentItem: Text {
            text: parent.text
            font: parent.font
            color: "white"
            leftPadding: 8
            rightPadding: 8
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: Text.AlignHCenter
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
    function openAccount(key) {
        if (key === "server") {
            serverSettingsContent.active = true;
            serverSettingsPopup.open();
        } else {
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
    // No «Сервіс» any more (owner, 2.0.44 tests): firmware = the camera card button, diagnostics in the station settings.
    function openService(key) {
        if (key === "firmware") {
            firmwarePopup.open();
            return;
        }
        openStationSettings("diagnostics");
    }
    Popup {
        id: stationSettingsPopup
        objectName: "stationSettingsPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(1240, w.width - 40)
        height: Math.min(900, w.height - 48)
        background: Rectangle {
            color: theme.glassDense
            border.color: theme.lineStrong
            radius: 14
        }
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
                        },
                        {
                            key: "diagnostics",
                            label: "Діагностика",
                            detail: "Стан і файл для пошуку проблем"
                        }
                    ]
                    pages: ({
                            controller: controllerPage,
                            recording: recordingSettingsPage,
                            broadcast: broadcastPage,
                            station: stationPage,
                            diagnostics: diagnosticsPage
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
                    // The camera check report (before / after an update) is one button under the diagnostics.
                    Component {
                        id: diagnosticsPage
                        ColumnLayout {
                            spacing: 10
                            property bool inHub: true
                            DiagnosticsPanel {
                                inHub: true
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                            }
                            Button {
                                objectName: "serviceHardwareE2E"
                                text: "Перевірка камери на обладнанні (звіт до й після прошивки)"
                                Layout.preferredHeight: theme.target
                                onClicked: {
                                    stationSettingsPopup.close();
                                    hardwareE2EPopup.open();
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    // Flashing a camera that is not on the network (from «+ Додати пристрій»); the owner chose to drop «Сервіс».
    Popup {
        id: flashPopup
        objectName: "flashPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(1000, w.width - 40)
        height: Math.min(760, w.height - 48)
        background: Rectangle {
            color: theme.glassDense
            border.color: theme.lineStrong
            radius: 14
        }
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
    Popup {
        id: recordingPopup
        objectName: "recordingPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(720, w.width - 40)
        height: Math.min(420, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        onAboutToShow: recordingContent.active = true
        contentItem: Loader {
            id: recordingContent
            objectName: "recordingContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                RecordingPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    onCloseRequested: recordingPopup.close()
                    onSettingsRequested: {
                        recordingPopup.close();
                        w.openStationSettings("recording");
                    }
                }
            }
        }
    }
    Popup {
        id: controllerPopup
        objectName: "controllerPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(720, w.width - 40)
        height: Math.min(560, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        onAboutToShow: controllerContent.active = true
        onClosed: controllerContent.active = false
        contentItem: Loader {
            id: controllerContent
            objectName: "controllerContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                ControllerPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    onCloseRequested: controllerPopup.close()
                    onInstructionsRequested: {
                        controllerPopup.close();
                        w.openInstructions("radio");
                    }
                }
            }
        }
    }
    // Flight log and records: the flights with their data, and the video recording settings.
    Popup {
        id: flightsPopup
        objectName: "flightsPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(1240, w.width - 40)
        height: Math.min(860, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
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
                        }
                    ]
                    pages: ({
                            flights: flightsPage,
                            video: videoRecordingPage
                        })
                    onCloseRequested: flightsPopup.close()
                    Component {
                        id: flightsPage
                        FlightLogPanel {
                            onCloseRequested: flightsPopup.close()
                        }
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
    Popup {
        id: instructionsPopup
        objectName: "instructionsPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(760, w.width - 40)
        height: Math.min(820, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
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
                    openKey: w.instructionsGuide
                    onCloseRequested: instructionsPopup.close()
                }
            }
        }
    }
    Popup {
        id: whatsNewPopup
        objectName: "whatsNewPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(760, w.width - 40)
        height: Math.min(760, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        contentItem: WhatsNewPanel {
            anchors.fill: parent
            anchors.margins: 16
            onCloseRequested: whatsNewPopup.close()
        }
    }
    // Two separate windows: the account (⚙ next to the account) and the current server (⚙ next to the server).
    Popup {
        id: accountSettingsPopup
        objectName: "accountSettingsPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(820, w.width - 40)
        height: Math.min(720, w.height - 48)
        padding: 20
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        onClosed: accountSettingsContent.active = false
        contentItem: Loader {
            id: accountSettingsContent
            objectName: "accountSettingsContent"
            active: false
            sourceComponent: Component {
                AccountPanel {
                    anchors.fill: parent
                    onCloseRequested: accountSettingsPopup.close()
                }
            }
        }
    }
    Popup {
        id: serverSettingsPopup
        objectName: "serverSettingsPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(980, w.width - 40)
        height: Math.min(800, w.height - 48)
        padding: 20
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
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
    Popup {
        id: backupPopup
        objectName: "backupPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(700, w.width - 40)
        height: Math.min(600, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        onAboutToShow: backupContent.active = true
        onClosed: if (backupContent.item)
            backupContent.item.clearSensitiveFields()
        contentItem: Loader {
            id: backupContent
            objectName: "backupContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                DataTransferPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    onCloseRequested: backupPopup.close()
                }
            }
        }
    }
    Popup {
        id: osdSettingsPopup
        objectName: "osdSettingsPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(1180, w.width - 40)
        height: Math.min(900, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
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
                            setupSim.start();
                        w.startOsdMove();
                    }
                }
            }
        }
    }
    Popup {
        id: preflightPopup
        objectName: "preflightPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(860, w.width - 40)
        height: Math.min(640, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        onAboutToShow: {
            preflightContent.active = true;
            controllerRuntime.observe();
            if (devicesModel.activeId !== "" && !linkTest.running)
                linkTest.start();
        }
        onClosed: {
            linkTest.stop();
        }
        contentItem: Loader {
            id: preflightContent
            objectName: "preflightContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                PreflightPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    cameraName: devicesModel.activeName
                    linkKind: flightBar.linkKind
                    linkLabel: flightBar.linkKindLabel
                    linkStatus: flightBar.linkStatus
                    video: vd
                    telemetry: t
                    network: net
                    navigation: ext
                    nextAction: homeDashboard.nextAction
                    osdEnabled: station.osdEnabled
                    controllerHealth: controllerRuntime.health
                    controllerDetail: controllerRuntime.summary
                    onCloseRequested: preflightPopup.close()
                    onOpenOsdSettings: function () {
                        preflightPopup.close();
                        w.openOsdSettings();
                    }
                    onOpenDiagnostics: function () {
                        preflightPopup.close();
                        diagnostics.open();
                    }
                    onOpenFirmwareFor: function (deviceId) {
                        preflightPopup.close();
                        w.openFirmwareFor(deviceId);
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
        else if (v === Window.Maximized || v === Window.Windowed)
            windowPrefs.fullScreen = false;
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
    Popup {
        id: videoPresetsPopup
        objectName: "videoPresetsPopup"
        modal: false
        x: w.width - width - 12
        y: (flightBar.visible ? flightBar.height : 0) + 8
        width: Math.min(theme.sideSheet, w.width - 40)
        height: Math.min(900, w.height - (flightBar.visible ? flightBar.height : 0) - 20)
        background: Rectangle {
            color: theme.glassDense
            border.color: theme.lineStrong
            radius: 14
        }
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
    Connections {
        target: blackBox
        function onFinished() {
            flightSummaryPopup.open();
        }
    }
    Popup {
        id: flightSummaryPopup
        objectName: "flightSummaryPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(560, w.width - 40)
        padding: 18
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        contentItem: ColumnLayout {
            spacing: 8
            Text {
                text: "Підсумок польоту"
                color: theme.text
                font.pixelSize: 20
                font.bold: true
            }
            Text {
                text: (blackBox.lastSummary.camera || "") + (blackBox.lastSummary.started ? " · " + blackBox.lastSummary.started : "")
                color: theme.textDim
                font.pixelSize: 13
            }
            Repeater {
                model: blackBox.lastSummaryLines
                delegate: Text {
                    required property string modelData
                    text: "• " + modelData
                    color: theme.text
                    font.pixelSize: 15
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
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
                Button {
                    objectName: "flightSummaryOpen"
                    text: "Відкрити папку польоту"
                    onClicked: blackBox.openLastFlight()
                }
                Button {
                    objectName: "flightSummaryJournal"
                    text: "Польотні логи"
                    onClicked: {
                        flightSummaryPopup.close();
                        flightsPopup.open();
                    }
                }
                Item {
                    Layout.fillWidth: true
                }
                Button {
                    objectName: "flightSummaryClose"
                    text: "Закрити"
                    onClicked: flightSummaryPopup.close()
                }
            }
        }
    }
    Popup {
        id: hardwarePopup
        objectName: "hardwarePopup"
        modal: false
        x: w.width - width - 12
        y: (flightBar.visible ? flightBar.height : 0) + 8
        width: Math.min(theme.sideSheet, w.width - 40)
        height: Math.min(900, w.height - (flightBar.visible ? flightBar.height : 0) - 20)
        background: Rectangle {
            color: theme.glassDense
            border.color: theme.lineStrong
            radius: 14
        }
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
                    video: vd
                    telemetry: t
                    onCloseRequested: hardwarePopup.close()
                    onOpenFirmwareFor: function (deviceId) {
                        hardwarePopup.close();
                        w.openFirmwareFor(deviceId);
                    }
                    onOpenPreflight: {
                        hardwarePopup.close();
                        preflightPopup.open();
                    }
                }
            }
        }
    }
    // Opened from the flight bar: a side sheet on the right, never a modal over the centre of the video.
    // «Зв’язок»: the last minute of the link as charts (opened from the link block on the flight bar).
    Popup {
        id: controllerSidePopup
        objectName: "controllerSidePopup"
        modal: false
        x: w.width - width - 12
        y: (flightBar.visible ? flightBar.height : 0) + 8
        width: Math.min(theme.sideSheet, w.width - 40)
        height: Math.min(900, w.height - (flightBar.visible ? flightBar.height : 0) - 20)
        background: Rectangle {
            color: theme.glassDense
            border.color: theme.lineStrong
            radius: 14
        }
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
    Popup {
        id: connectionPopup
        objectName: "connectionPopup"
        modal: false
        x: w.width - width - 12
        y: (flightBar.visible ? flightBar.height : 0) + 8
        width: Math.min(theme.sideSheet, w.width - 40)
        height: Math.min(900, w.height - (flightBar.visible ? flightBar.height : 0) - 20)
        background: Rectangle {
            color: theme.glassDense
            border.color: theme.lineStrong
            radius: 14
        }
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
                    history: flightBar.history
                    outages: flightBar.outages
                    linkLabel: flightBar.linkKindLabel
                    starlink: flightBar.linkKind === "starlink"
                    lastCause: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.lastOutageCause : ""
                    outageList: linkDoctor.outages
                    onCloseRequested: connectionPopup.close()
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
    Popup {
        id: starlinkPopup
        objectName: "starlinkPopup"
        modal: false
        x: w.width - width - 12
        y: (flightBar.visible ? flightBar.height : 0) + 8
        width: Math.min(theme.sideSheet, w.width - 40)
        height: Math.min(900, w.height - (flightBar.visible ? flightBar.height : 0) - 20)
        background: Rectangle {
            color: theme.glassDense
            border.color: theme.lineStrong
            radius: 14
        }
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
    Popup {
        id: diagnostics
        objectName: "diagnostics"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(860, w.width - 40)
        height: Math.min(640, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
        onAboutToShow: diagnosticsContent.active = true
        contentItem: Loader {
            id: diagnosticsContent
            objectName: "diagnosticsContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                DiagnosticsPanel {
                    anchors.fill: parent
                    anchors.margins: 16
                    onCloseRequested: diagnostics.close()
                }
            }
        }
    }
    Popup {
        id: firmwarePopup
        objectName: "firmwarePopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(900, w.width - 40)
        height: Math.min(700, w.height - 48)
        onAboutToShow: firmwarePanelLoader.active = true
        onOpened: if (firmwarePanelLoader.item)
            firmwarePanelLoader.item.activeDevice()
        background: Rectangle {
            color: theme.glass
            border.color: theme.warn
            radius: 14
        }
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
    Popup {
        id: hardwareE2EPopup
        objectName: "hardwareE2EPopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(760, w.width - 40)
        height: Math.min(600, w.height - 48)
        onOpened: hardwareE2ERuntime.reset()
        onAboutToShow: hardwareE2EContent.active = true
        background: Rectangle {
            color: theme.glass
            border.color: theme.warn
            radius: 14
        }
        contentItem: Loader {
            id: hardwareE2EContent
            objectName: "hardwareE2EContent"
            anchors.fill: parent
            active: false
            sourceComponent: Component {
                HardwareE2EPanel {
                    anchors.fill: parent
                    anchors.margins: 18
                    onCloseRequested: hardwareE2EPopup.close()
                }
            }
        }
    }
    Popup {
        id: updatePopup
        objectName: "updatePopup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(740, w.width - 40)
        height: Math.min(580, w.height - 48)
        background: Rectangle {
            color: theme.glass
            border.color: theme.lineStrong
            radius: 14
        }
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
                    onActivateDevice: function (deviceId) {
                        devices.close();
                        connectDevice(deviceId);
                    }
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
