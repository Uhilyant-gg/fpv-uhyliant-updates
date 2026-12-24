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
    // Laid out for 1024×640 points. A display with fewer gets its own scale before Qt starts (screen_fit.py: Windows
    // scale 125–200 %); one with fewer real pixels than that still gets the whole window: it shrinks to the display.
    minimumWidth: Math.min(1024, Screen.desktopAvailableWidth > 0 ? Screen.desktopAvailableWidth : 1024)
    minimumHeight: Math.min(640, Screen.desktopAvailableHeight > 0 ? Screen.desktopAvailableHeight : 640)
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
    // Alt+F4 / «Закрити» on the taskbar in flight must not drop the control: ask first (the «Вийти» button of
    // QuitConfirm sets closingDown itself and then closes for real). The same with an armed drone left at home (F14).
    onClosing: function (close) {
        if (!closingDown && (connected || (t.connected === true && t.armed === true))) {
            close.accepted = false;
            quitConfirm.open();
            return;
        }
        closingDown = true;
    }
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
    // «Вийти» asks first while the drone is or may be armed (owner 2026-12-10): known armed, or the flight controller
    // was seen in this flight and its data are gone or stale (the drone may still fly). Known disarmed = no question;
    // no flight controller ever seen = nothing to know, it leaves as before.
    function mayBeArmed() {
        if (t.connected === true && t.health !== "stale")
            return t.armed !== false;
        return typeof flightAlerts !== "undefined" && flightAlerts !== null && flightAlerts.telemetrySeen === true;
    }
    property var vd: setupMode ? setupScreen.video : videoRuntime.diagnostics
    // What «Скільки ще летіти» and the compass tape show while setting up the flight screen (no drone).
    readonly property var setupTimeLeft: ({available: true, text: "7:30", osdText: "ЛЕТІТИ 7:30", level: "", rough: false, hint: "Зразок. У польоті — оцінка з батареї польотника."})
    readonly property var setupCompassMarks: [{name: "Дім", kind: "home", bearing: 251, distance: 872, distanceText: "872 м"}, {name: "1", kind: "point", bearing: 20, distance: 1400, distanceText: "1,4 км"}]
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
    // Camera 2 on the full screen: swapped with the main one, or its window opened whole. The camera then gives it the
    // bitrate first and the small one gives way (owner 2026-12-24).
    readonly property bool cameraTwoBig: {
        if (setupMode)
            return false;
        for (var i = 0; i < extraWindows.windows.length; i++) {
            var win = extraWindows.windows[i] || {};
            if (win.open === true && win.channel === 1 && (i === mainSource || win.fullscreen === true))
                return true;
        }
        return false;
    }
    onCameraTwoBigChanged: {
        if (typeof secondPresets !== "undefined" && secondPresets !== null)
            secondPresets.setBig(cameraTwoBig);
    }
    // Another station of the group flies this camera (owner 2026-12-11): this one only looks — the flight's state, no
    // control that would change the drone or the camera (each says who steers), no video (it goes to the pilot only).
    readonly property bool readOnly: !setupMode && typeof cameraAgent !== "undefined" && cameraAgent !== null && cameraAgent.readOnly === true
    readonly property string readOnlyWhy: readOnly ? cameraAgent.readOnlyWhy : ""
    // Camera 2 on the big screen (channel 1): its own presets, the same keys (owner 2026-12-17: one layout for both).
    function choosePreset(key) {
        if (keysChannel < 0 || w.readOnly)
            return;
        if (keysChannel === 1 && typeof secondPresets !== "undefined" && secondPresets !== null)
            secondPresets.choose(key);
        else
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
    // Shift+U: «Камера 2 · USB» and the main video change places (owner 2026-12-16, the generic swap with the main
    // camera); again = back. The capture follows the camera that is big (bigWindow).
    function thermalWindowIndex() {
        for (var i = 0; i < extraWindows.windows.length; i++) {
            var win = extraWindows.windows[i] || {};
            if (win.open === true && win.streamKind === "thermal")
                return i;
        }
        return -1;
    }
    function swapThermal() {
        var i = thermalWindowIndex();
        if (i < 0)
            return;
        if ((extraWindows.windows[i] || {}).fullscreen === true)
            extraWindows.setFullscreen(i, false);
        swapWithWindow(i);
    }
    // The window whose camera is the big view now (swapped), or null: the main camera is big. The capture, the target's
    // frame and its zoom window follow the big view (owner 2026-12-16).
    readonly property Item bigWindow: mainSource >= 0 && extraRepeater.itemAt(mainSource) && (extraWindows.windows[mainSource] || {}).kind !== "map" ? extraRepeater.itemAt(mainSource) : null
    // (on bigWindow itself, not on mainSource: a handler of mainSource may run before this binding has followed it)
    onBigWindowChanged: {
        // Another camera is big: a held target is let go (its place belongs to the other picture), said in a line.
        if (typeof cameraZone !== "undefined" && cameraZone !== null && cameraZone.setOnSecond(bigWindow !== null))
            flightMessages.showCaptureHint("Ціль відпущено: захват тепер на камері " + (bigWindow !== null ? "«" + ((extraWindows.windows[mainSource] || {}).name || "2") + "»" : "1") + ", права кнопка — захопити");
    }
    // U: «Камера 2 · USB» shown or closed (closed = the camera does not send it).
    function toggleUsbCamera() {
        var src = (extraWindows.sources || []).filter(function (s) {
            return s.kind === "thermal";
        })[0];
        if (!src)
            return;
        if (src.slot >= 0)
            extraWindows.close(src.slot);
        else
            extraWindows.open(src.id);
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
    // «▶ Політ» on the home screen and «Підключитися знову» in «Підсумок польоту»: the same start, the same rules.
    function startFlight(deviceId) {
        if (groupServer.flights[deviceId] || updater.updateRequired || !homePanel.canFly(deviceId))
            return;
        setupScreen.stop();
        w.connectDevice(deviceId);
        if (connected) {
            preflightCheck.start();
            w.sayLowSpaceOnce();
        }
    }
    // The flight bar's side sheets belong to the flight: «Вийти» closes them (Тести 2.1.3: «Обладнання» stayed open on
    // the home screen).
    function closeFlightSheets() {
        for (var sheet of [hardwarePopup, connectionPopup, controllerSidePopup, videoPresetsPopup, starlinkPopup])
            if (sheet.opened || sheet.visible)
                sheet.close();
        flightCatcher.closeAll();
    }
    // A window open over the flight screen (FlightCatcher.qml): a click outside it or Esc closes it (owner 2.1.14).
    readonly property bool flightPopupOpen: pages.currentIndex === 1 && flightCatcher.anyOpen
    function disconnectDevice() {
        closeFlightSheets();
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
    // A camera that needs firmware: «Пристрої» → «Додати» flashes Uhiles (the only firmware, owner 2026-12-08).
    function openFirmwareFor(deviceId) {
        devices.open();
    }
    function openOsdSettings() {
        if (!osdSettingsPopup.content.active) {
            osdSettingsPopup.content.active = true;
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
    function recoverPrimary() {
        if (!connected)
            return;
        if (videoRuntime.url === "") {
            // The source was dropped meanwhile (owner's drone 2026-12-10): never give up on the flight's video, the
            // stream is chosen again as at «Почати політ».
            if (selectedStreamId !== "")
                startSelected();
            return;
        }
        videoRecoveryCount++;
        videoRecovery.interval = videoRecoveryCount < 10 ? 1000 : 2000;
        if (player.keepsWaiting()) {
            // Its decoder still listens on this PC's own port (audit 2.1.48 V1): looked at again until the picture is back.
            if (linkMonitor.lost)
                videoRecovery.restart();
            return;
        }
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
        tracked: w.bigWindow === null  // the big view feeds the station's tracker (zone_tracker)
        videoOutput: primaryDetached ? primaryStreamWindow.videoOut : videoOut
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
    // «Пульт» → «Вік команд пульта на дроні»: one second of the control link into its 15-minute history, always (the
    // window shows the history it missed while closed). Reads two numbers; nothing blocks.
    Timer {
        interval: 1000
        repeat: true
        running: typeof controllerActions !== "undefined" && controllerActions !== null && typeof cameraAgent !== "undefined" && cameraAgent !== null
        onTriggered: controllerActions.noteLink(cameraAgent.link || ({}))
    }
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
    // The PC stays on for the flight (owner, 2026-12-10, pc_power): no sleep, no dark screen, no Windows Update restart.
    // Its own handler: whatever the flight's start does, «Вийти» always gives the PC back.
    property bool pcHoldActive: connected && !setupMode
    onPcHoldActiveChanged: {
        if (typeof pcPower !== "undefined" && pcPower !== null) pcPower.setFlying(pcHoldActive)
        // A new station version downloads by itself, never in flight (owner 2026-12-10).
        if (typeof updater !== "undefined" && updater !== null && updater.setFlying) updater.setFlying(pcHoldActive)
    }
    onLinkWatchActiveChanged: {
        linkMonitor.setActive(linkWatchActive);
        if (typeof armBlock !== "undefined" && armBlock !== null) armBlock.setActive(linkWatchActive);
        linkDoctor.setActive(linkWatchActive);
        controllerActions.setActive(linkWatchActive);
        starlinkDish.setActive(linkWatchActive);
        blackBox.setActive(linkWatchActive);
        windRuntime.setActive(linkWatchActive);
        mapTiles.setActive(linkWatchActive);
        fcLink.setActive(linkWatchActive);
        // «Зв’язок» as a chain (owner, 2026-12-05): the PC's network is watched for the whole flight, not only while
        // the window is open, so the «ПК» link and the bar can say when the PC's own Wi-Fi or cable is gone.
        pcNetwork.setActive(linkWatchActive);
        udpCheck.setFlying(linkWatchActive);  // the real UDP test (SSH to the camera) only on the ground
        stationReach.setFlying(linkWatchActive);  // «Адреса станції»: the camera's test packet only on the ground
        if (linkWatchActive) {
            flightAlerts.resetSession();
            flightSummaryPopup.close();
        } else {
            preflightCheck.stop();
            flightAlerts.endSession();  // no «Телеметрію втрачено» on the ground: the FC link stops with the flight
        }
    }
    // Reopened in flight (owner 2026-12-11, «А»): the camera this station left steering answers and its drone is armed →
    // its flight screen opens by itself (presets / OSD / windows as for «Почати політ»); the controls go on only then.
    Connections {
        target: typeof cameraAgent !== "undefined" ? cameraAgent : null
        ignoreUnknownSignals: true
        function onResumeFlight(id) {
            if (!w.connected && !w.setupMode)
                w.connectDevice(id);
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
            // The window used last (e.g. «Камера 2 · USB») and the main video change places.
            if (w.readOnly)
                return;  // the camera is the pilot station's
            w.swapWindows();
        }
        function onActionRequested(key, pos) {
            w.controllerAction(key, pos);
        }
        function onTargetStep(step) {
            w.targetStep(step);
        }
        function onActionValue(key, v) {
            if (key === "zoom")
                mainZoom.setFactor(1 + v * (mainZoom.maxFactor - 1));
        }
    }
    // «Захват цілі» on ONE three-position switch (owner 2026-12-15): entering the middle captures what is under the centre
    // reticle; up releases; down changes nothing. Every move of the switch wins over the last right click (owner
    // 2026-12-16). What a capture does is the ⚙'s «Що робить захват» (followed target or a fixed point on the screen).
    // Nothing on a station that only looks or with the capture switched off.
    function targetStep(step) {
        if (w.readOnly || typeof cameraZone === "undefined" || !cameraZone)
            return;
        if (step === "release") {
            cameraZone.clearTarget();
        } else if (step === "capture") {
            var look = typeof targetLook !== "undefined" ? targetLook : null;
            if (look && !look.enabled)
                return;
            var p = mainZoom.centreFrame();  // the picture point under the screen's centre: zoom/pan counted
            cameraZone.aim(p.x, p.y);  // always a fresh capture there, whatever the mouse held
        }
    }
    // The controller's switches in flight (the «Пульт» panel): what each one does.
    function controllerAction(key, pos) {
        // A station that only looks never changes the camera: the pilot station's switches do (owner 2026-12-11).
        if (w.readOnly && (key === "pip" || key === "ircut" || key === "preset"))
            return;
        if (key === "pip") {
            // The switch shows / hides the drone's second camera («Камера 2 · USB» first): closed = not sent.
            var videos = (extraWindows.sources || []).filter(function (s) {
                return s.kind !== "map";
            });
            var src = videos.filter(function (s) {
                return s.kind === "thermal";
            })[0] || videos[0];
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
                return r.key !== "1" && r.key !== "2" && !r.unavailable && !r.heavy;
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
        // `status` notifies the shared `changed` signal; show the toast only when the text really changes.
        property string lastStatus: ""
        function onChanged() {
            var status = dvrRuntime.status;
            if (status === lastStatus) return;
            lastStatus = status;
            if (status !== "") {
                w.dvrNoticeWarn = false;
                dvrNoticeTimer.interval = 6000;
                dvrNotice.text = dvrRuntime.status;
                dvrNoticeTimer.restart();
            }
        }
    }
    // «Мало місця для запису» (owner 2026-12-10): said once at «Почати політ», only when the recording disk is really
    // short of space (dvr_runtime.lowSpace: under about half an hour left); never an OSD warning in flight.
    property bool dvrNoticeWarn: false
    function sayLowSpaceOnce() {
        if (!dvrRuntime.lowSpace)
            return;
        w.dvrNoticeWarn = true;
        dvrNoticeTimer.interval = 10000;
        dvrNotice.text = "Мало місця для запису (" + dvrRuntime.freeSpaceText + "): запис польоту може зупинитися. Звільніть диск або виберіть іншу теку: «Налаштування станції» → «Запис відео».";
        dvrNoticeTimer.restart();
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
        videoOutput: secondaryDetached ? secondaryStreamWindow.videoOut : secondaryVideoOut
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
            backupFailurePopup.message = message;
            backupFailurePopup.open();
        }
    }
    // The list of cameras was damaged and put back at this start (station_db): said once, on the home screen.
    Timer {
        interval: 1500
        running: (devicesModel.storageNotice || "") !== ""
        onTriggered: {
            backupFailurePopup.message = devicesModel.storageNotice;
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
    PrimaryVideoWindow {
        id: primaryStreamWindow
    }
    SecondaryVideoWindow {
        id: secondaryStreamWindow
    }
    property bool flightBarHidden: false
    // «Чистий екран» (H / F10, owner 2026-12-10): the bar and the side panel hidden, only the video and the OSD. The
    // mouse at the screen's top or left edge shows both OVER the video (the video does not move) until it leaves them.
    property bool chromePeek: false
    // A red message (link lost, take-off banned…) shows the bar even in «Чистий екран»: it is said only there now.
    readonly property bool chromeShown: !flightBarHidden || chromePeek || flightMessages.hasBad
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
        w.chromePeek = false;
        if (w.videoFull && !w.flightBarHidden) {
            w.videoFull = false;
            w.videoFullBefore = null;
            w.rememberVideoFull(false);
        }
        // The pilot's own choice (F10, «▾ Панель»); «На весь екран» hides it as part of itself.
        if (!w.videoFull && w.prefs && !w.closingDown)
            w.prefs.remember("flightBarHidden", w.flightBarHidden);
    }
    // Arranging the OSD on the flight screen (P or the OSD settings): drag elements, they stick to each other.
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
    // T target capture on/off (owner 2026-12-11); Esc releases the held target.
    TargetKeys {
        active: pages.currentIndex === 1 && !w.osdMoving && !w.flightPopupOpen
        onEscaped: w.escapeFlight()
    }
    // Keys of the side panel's tiles (owner 2026-12-10: M map, O OSD, R record, H clean screen). The camera's
    // sound moved from M to S (M is the map now); L the landing area, U the USB picture, P arranging the OSD.
    Shortcut {
        objectName: "keyMap"
        sequence: "M"
        enabled: pages.currentIndex === 1 && !w.osdMoving
        onActivated: streamsSidebar.toggleMap()
    }
    Shortcut {
        objectName: "keySound"
        sequence: "S"
        enabled: pages.currentIndex === 1 && cameraAudio.available
        onActivated: cameraAudio.toggleMute()
    }
    Shortcut {
        objectName: "keyRecord"
        sequence: "R"
        enabled: pages.currentIndex === 1 && (dvrRuntime.recording || dvrRuntime.canStart)
        onActivated: dvrRuntime.toggle()
    }
    Shortcut {
        objectName: "keyCleanScreen"
        sequence: "H"
        enabled: pages.currentIndex === 1
        onActivated: w.flightBarHidden = !w.flightBarHidden
    }
    Shortcut {
        objectName: "keyLanding"
        sequence: "L"
        enabled: pages.currentIndex === 1
        onActivated: landingZoneRuntime.toggle()
    }
    Shortcut {
        objectName: "keyUsbPip"
        sequence: "U"
        enabled: pages.currentIndex === 1 && !w.readOnly && typeof cameraPip !== "undefined" && cameraPip !== null && cameraPip.listed
        onActivated: w.toggleUsbCamera()
    }
    Shortcut {
        // «Камера 2 · USB» and the main video change places and back (owner 2026-12-16): the generic swap with camera 1.
        objectName: "keyUsbPipFull"
        sequence: "Shift+U"
        enabled: pages.currentIndex === 1 && !w.readOnly && w.thermalWindowIndex() >= 0
        onActivated: w.swapThermal()
    }
    Shortcut {
        objectName: "keyArrangeOsd"
        sequence: "P"
        enabled: pages.currentIndex === 1
        onActivated: w.osdMoving ? w.finishOsdMove(true) : w.startOsdMove()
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
    // − / + step the bitrate of the stream on the big screen (the flight bar's buttons left it, owner 2026-12-07).
    function stepBitrate(direction) {
        if (keysChannel >= 0 && !w.readOnly && !videoPresets.busy && !videoPresets.autoFor(keysChannel))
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
    // Esc on the flight screen is ONE shortcut (TargetKeys: two enabled Esc would both do nothing, the capture's Esc never
    // worked while a target was there): the held target first (released, owner 2026-12-10), then this.
    function escapeFlight() {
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
    // F1 or «?» opens «Гарячі клавіші» (owner 2026-12-11): every key, from HotkeyList.qml. Not while arranging the OSD.
    Shortcut {
        objectName: "keyHotkeys"
        sequences: ["F1", "?"]
        enabled: !w.osdMoving
        onActivated: hotkeysPopup.opened ? hotkeysPopup.close() : hotkeysPopup.open()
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
            onOpenHotkeys: hotkeysPopup.open()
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
            onOpenStationSettings: w.openStationSettings("")
            onOpenFlights: flightsPopup.open()
            onOpenDevices: devices.open()
            onOpenUpdate: updatePopup.open()
            onOpenBackup: w.openStationSettings("backup")
            // The daily checks run silently (owner, 2026-12-05 «менше кнопок», option А); no window (owner,
            // 2026-12-08): a problem shows on the flight bar's «Обладнання» / «Зв’язок» with its reason.
            onConnectDevice: function (deviceId) {
                w.startFlight(deviceId);
            }
        }
        Item {
            id: flightPage
            objectName: "flightPage"
            // «Чистий екран»: the mouse at the top or left edge (≤ EDGE px) shows the panels over the video; they go
            // again 1 s after the mouse left them (never while a menu of theirs is open).
            readonly property int edge: 6
            function overChrome(p) {
                return (flightBar.visible && p.y <= flightBar.height + 4) || (streamsSidebar.visible && p.x <= streamsSidebar.width + 4);
            }
            HoverHandler {
                id: edgeWatch
                objectName: "cleanScreenEdge"
                enabled: w.flightBarHidden && !w.osdMoving
                onPointChanged: {
                    var p = point.position;
                    if (p.y <= flightPage.edge || p.x <= flightPage.edge) {
                        w.chromePeek = true;
                        peekHide.stop();
                    } else if (w.chromePeek) {
                        if (flightPage.overChrome(p))
                            peekHide.stop();
                        else if (!peekHide.running)
                            peekHide.start();
                    }
                }
                onHoveredChanged: if (!hovered && w.chromePeek) peekHide.start()
            }
            Timer {
                id: peekHide
                interval: 1000
                onTriggered: if (!streamSettingsPopup.opened && !audioPopup.opened) w.chromePeek = false
            }
            // Who steers the drone when several stations of the group see it (owner 2026-12-11, «А»).
            ControlHandover {
                id: controlHandover
                objectName: "controlHandover"
                allowed: !w.setupMode
                z: 41
                anchors.top: flightBar.bottom
                anchors.topMargin: 6
                anchors.horizontalCenter: parent.horizontalCenter
            }
            // «Чистий екран» hides the bar, never its signal (owner 2026-12-23): the same line at the top edge.
            Rectangle {
                objectName: "cleanScreenLine"
                visible: !flightBar.visible && flightBar.signalLevel !== "off"
                color: flightBar.signalColor
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                height: 4
                z: 39
            }
            FlightBar {
                id: flightBar
                objectName: "flightBar"
                messages: flightMessages.items
                mainTransport: player.transport
                visible: w.chromeShown
                z: 40  // shown by the screen's edge in «Чистий екран»: over the video, which does not move
                cleanScreen: w.flightBarHidden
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
                // Either camera: the station's one set of presets in «Відеопотоки» (owner 2026-12-17).
                onOpenPresets: function (stream, name) {
                    w.openPresetsOf(stream);
                }
                readOnlyWhy: w.readOnlyWhy
                onOpenHardware: w.toggleSheet(hardwarePopup)
                onOpenConnection: w.toggleSheet(connectionPopup)
                onOpenCharts: w.toggleSheet(streamChartsPopup)
                // The Starlink ban's row in the message line (#713): the Starlink window at «Керування антеною».
                onMessageAction: function (key) {
                    if (key === "starlinkBan")
                        starlinkPopup.openAtControls();
                }
                onOpenStarlink: w.toggleSheet(starlinkPopup)
                onOpenBroadcastSettings: w.openStationSettings("broadcast")
                onHideRequested: w.flightBarHidden = !w.flightBarHidden
                onOpenHotkeys: hotkeysPopup.open()
                screenCount: Qt.application.screens.length
                onMoveToScreenRequested: w.moveToNextScreen()
                onOpenOsdSettings: w.openOsdSettings()
                onLeaveFlight: {
                    if (w.setupMode)
                        setupScreen.stop();
                    else if (w.mayBeArmed())
                        leaveFlightConfirm.open();
                    else
                        disconnectDevice();
                }
            }
            StreamsSidebar {
                id: streamsSidebar
                objectName: "streamsSidebar"
                visible: w.chromeShown && extraWindows.sources.length > 0
                z: 40
                anchors.left: parent.left
                anchors.top: flightBar.visible ? flightBar.bottom : parent.top
                anchors.bottom: parent.bottom
                width: visible ? implicitWidth : 0
                mainDetached: primaryDetached
                canDetachMain: player.playbackState === MediaPlayer.PlayingState
                onDetachMainRequested: primaryDetached = !primaryDetached
                readOnlyWhy: w.readOnlyWhy
                onOpenOsdSettings: w.openOsdSettings()
                onOpenAudio: audioPopup.open()
                onOpenStreamSettings: function (stream) {
                    // Every stream's ⚙, the main one too, is its «Картинка» (owner, 2026-12-02): presets live on the top bar.
                    streamSettingsContent.stream = stream;
                    streamSettingsPopup.open();
                }
            }
            Popup {
                id: streamSettingsPopup
                objectName: "streamSettingsPopup"
                // Closed by a click outside or Esc through flightCatcher (FlightCatcher.qml, owner 2.1.14).
                closePolicy: Popup.NoAutoClose
                x: streamsSidebar.width + 6
                // Beside the stream whose ⚙ opened it, kept above the video's bottom 60 px (the OSD there).
                y: streamsSidebar.y + Math.max(6, Math.min(streamsSidebar.anchorTop, streamsSidebar.height - 54 - height))
                padding: 0
                // The concept window (owner 2026-12-15), slightly see-through: the video stays visible while the picture is set.
                background: Rectangle {
                    color: Qt.rgba(theme.winBg.r, theme.winBg.g, theme.winBg.b, 0.93)
                    border.color: theme.winBorder
                    radius: 12
                }
                contentItem: StreamSettingsPanel {
                    id: streamSettingsContent
                    // Never over the bottom of the video and the OSD there (owner's recording of 2.1.5): scrolls inside.
                    maxHeight: Math.max(240, (streamSettingsPopup.parent ? streamSettingsPopup.parent.height : 800) - streamsSidebar.y - 66)
                    onCloseRequested: streamSettingsPopup.close()
                }
            }
            Popup {
                id: audioPopup
                objectName: "audioPopup"
                // Closed by a click outside or Esc through flightCatcher (FlightCatcher.qml, owner 2.1.14).
                closePolicy: Popup.NoAutoClose
                x: streamsSidebar.width + 6
                // Beside the sound tile at the bottom of the side panel, its bottom level with the tile's, whole on
                // the screen (owner 2026-12-16: it opened at the top, by the camera buttons).
                y: streamsSidebar.y + streamsSidebar.popupY(streamsSidebar.anchorBottom - height, height)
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
            Item {
                id: flightArea
                objectName: "flightVideoArea"
                // The additional windows are kept apart and on screen for this shape of the video area.
                readonly property real windowsAspect: width > 0 && height > 0 ? width / height : 1.8
                onWindowsAspectChanged: extraWindows.setAspect(windowsAspect)
                // The panels shown by the edge in «Чистий екран» lie over the video: it keeps its place and size.
                anchors.left: parent.left
                anchors.leftMargin: w.flightBarHidden ? 0 : streamsSidebar.width
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.top: parent.top
                anchors.topMargin: w.flightBarHidden ? 0 : flightBar.height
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
                    layer.enabled: w.setupMode && extraWindows.mainDisplay.antifog === true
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
                    PlainText {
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
                    // A copy of an item leaves out the item's own effect: «Антитуман» and «Чіткість відео» are put on again.
                    // Swapped into a window (Shift+U, ⇄) on the screen, the recording and the broadcast keep the main
                    // video full size (owner 2026-12-16): what they carry never follows the swap.
                    ShaderEffectSource {
                        sourceItem: videoOut
                        live: true
                        x: videoOut.box ? 0 : videoOut.x
                        y: videoOut.box ? 0 : videoOut.y
                        width: videoOut.box ? recordComposite.width : videoOut.width
                        height: videoOut.box ? recordComposite.height : videoOut.height
                        textureSize: Qt.size(width, height)
                        z: videoOut.box ? 0 : videoOut.z
                        layer.enabled: extraWindows.mainDisplay.antifog === true || station.videoSharpen === true
                        layer.effect: PictureEffect {
                            settings: extraWindows.mainDisplay
                        }
                    }
                    Repeater {
                        model: 3
                        ShaderEffectSource {
                            readonly property Item win: extraRepeater.count > index ? extraRepeater.itemAt(index) : null
                            // the USB camera's window on air only when chosen (owner decision C: «основне + тепловізор»)
                            readonly property bool second: win !== null && (win.win || {}).streamKind === "thermal"
                            visible: (recordComposite.dvrWants && dvrRuntime.recordWindows && win !== null && win.visible) || (recordComposite.broadcastWants && win !== null && win.visible && (second ? broadcastRuntime.withSecond : recordComposite.bWindows))
                            sourceItem: visible ? win : null
                            live: true
                            x: win ? win.x : 0
                            y: win ? win.y : 0
                            width: win ? win.width : 0
                            height: win ? win.height : 0
                            z: win ? win.z : 0
                            // Its picture is on the big screen (swapped): in the recording it stays in the window's place.
                            ShaderEffectSource {
                                visible: parent.visible && parent.win !== null && parent.win.shownAsMain && parent.win.videoItem !== null
                                sourceItem: visible ? parent.win.videoItem : null
                                live: true
                                x: visible ? parent.win.windowRect.x : 0
                                y: visible ? parent.win.windowRect.y : 0
                                width: visible ? parent.win.windowRect.width : 0
                                height: visible ? parent.win.windowRect.height : 0
                            }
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
                    // The station's logo (owner 2026-12-09): in the recording and / or the broadcast, as the pilot chose;
                    // the same place and size as on the screen.
                    readonly property bool logoDvr: dvrWants && screenLogo.present && osdLogo.inRecording
                    readonly property bool logoBroadcast: broadcastWants && screenLogo.present && osdLogo.inBroadcast
                    // Both run and only one wants the logo: two pictures a tick, «dvr» then «broadcast».
                    property string logoFor: ""
                    OsdLogo {
                        objectName: "recordLogo"
                        follow: screenLogo
                        z: 60
                        visible: recordComposite.logoFor === "dvr" ? recordComposite.logoDvr : (recordComposite.logoFor === "broadcast" ? recordComposite.logoBroadcast : (recordComposite.logoDvr || recordComposite.logoBroadcast))
                    }
                    function grabFor(target, after) {
                        logoFor = target;
                        if (!recordComposite.grabToImage(function (result) {
                            if (target !== "broadcast" && recordComposite.dvrWants)
                                dvrRuntime.pushImage(result.image);
                            if (target !== "dvr" && recordComposite.broadcastWants)
                                broadcastRuntime.pushImage(result.image);
                            if (after)
                                after();
                            else {
                                recordComposite.logoFor = "";
                                recordComposite.grabbing = false;
                            }
                        })) {
                            logoFor = "";
                            grabbing = false;
                        }
                    }
                    Timer {
                        interval: Math.max(15, Math.round(1000 / Math.max(recordComposite.dvrWants ? dvrRuntime.composeFps : 0, recordComposite.broadcastWants ? broadcastRuntime.composeFps : 0, 1)))
                        repeat: true
                        running: recordComposite.visible
                        onTriggered: {
                            if (recordComposite.grabbing || recordComposite.width < 2)
                                return;
                            recordComposite.grabbing = true;
                            if (recordComposite.dvrWants && recordComposite.broadcastWants && recordComposite.logoDvr !== recordComposite.logoBroadcast)
                                recordComposite.grabFor("dvr", function () {
                                    recordComposite.grabFor("broadcast", null);
                                });
                            else
                                recordComposite.grabFor("", null);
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
                    // «Антитуман» (its ⚙) and «Чіткість відео» on the graphics card; the wheel zoom.
                    layer.enabled: extraWindows.mainDisplay.antifog === true || mainZoom.zoomed || station.videoSharpen === true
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
                        // Every window over the video keeps its clicks and wheel (owner 2.1.25): popups and side windows
                        // are found by VideoZoom itself, these panels of the flight screen are listed here.
                        blockers: [flightBar, streamsSidebar, controlHandover, mainVideoTools.buttons, readOnlyNotice, videoProblemCard, targetZoom]
                        // A RIGHT click captures the target, or releases the held one (owner 2026-12-16; the left
                        // button captures nothing), in any position of the radio's switch (camera_zone.click).
                        // Not while swapped into a window (the camera that is big then captures), nor while the OSD is arranged, nor with «Захват цілі»
                        // switched off (owner 2026-12-11, its tile / T).
                        pickEnabled: !w.readOnly && !videoOut.box && !w.osdMoving && (typeof targetLook === "undefined" || !targetLook || targetLook.enabled)
                        onPicked: function (fx, fy) {
                            if (typeof cameraZone !== "undefined" && cameraZone)
                                cameraZone.click(fx, fy);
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
                // The held target's frame over the main video, never inside its layer.
                TargetFrame {
                    objectName: "mainTargetFrame"
                    // Over the camera that is big now (the main one or a window's swapped in).
                    video: w.setupMode ? setupPicture : (w.bigWindow ? w.bigWindow.videoItem : videoOut)
                    zoom: w.setupMode ? null : (w.bigWindow ? w.bigWindow.zoomItem : mainZoom)
                    enabled: false
                    z: w.setupMode ? setupPicture.z + 0.5 : (w.bigWindow ? 2.5 : videoOut.z + 0.5)
                    opacity: w.setupMode ? (setupPicture.box ? 0 : 1) : 1
                }
                // The zoom window of the held target (owner 2026-12-16 «Разом із захватом»): opens with a capture (mouse or
                // switch), closes with the release; the free corner, never over the thermal picture or the OSD; it sticks to the
                // windows' frames (`box`) and the panels, flush, as the other windows. Not in
                // the recording or the broadcast (recordComposite copies only its own items).
                TargetZoom {
                    id: targetZoom
                    video: w.setupMode ? setupPicture : (w.bigWindow ? w.bigWindow.videoItem : videoOut)
                    area: flightArea
                    osd: flightOsd
                    pictureSettings: w.bigWindow ? (w.bigWindow.win.display || null) : extraWindows.mainDisplay
                    visible: active && frame.width > 0 && !primaryDetached && !w.osdMoving
                    // Over the main video's own buttons (mainVideoTools, z 29, as big as the whole video), under the windows
                    // (from 29.5): Qt gives the hover only to the topmost item, so under them the zoom window never knew of
                    // the mouse and its lock and ✕ never showed (bench 2.1.45, bug 7).
                    z: 29.2
                    obstacles: [flightBar, streamsSidebar, controlHandover, mainVideoTools.buttons, readOnlyNotice, videoProblemCard,
                        extraRepeater.count > 0 && extraRepeater.itemAt(0) ? extraRepeater.itemAt(0).box : null,
                        extraRepeater.count > 1 && extraRepeater.itemAt(1) ? extraRepeater.itemAt(1).box : null,
                        extraRepeater.count > 2 && extraRepeater.itemAt(2) ? extraRepeater.itemAt(2).box : null]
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
                        // A right click on a camera swapped onto the big screen captures on it (owner 2026-12-16).
                        pickAllowed: !w.readOnly && !w.osdMoving && (typeof targetLook === "undefined" || !targetLook || targetLook.enabled)
                        onPicked: function (fx, fy) {
                            if (typeof cameraZone !== "undefined" && cameraZone)
                                cameraZone.click(fx, fy);
                        }
                    }
                }
                // Nothing over the video (owner 2026-12-16: «ці вікна попередження потрібно прибрати з відео»): the banners'
                // messages are listed here and shown in the flight bar's message line (MessageLine.qml).
                FlightMessages {
                    id: flightMessages
                    readOnly: w.readOnly
                    displayNotice: w.displayFallbackNotice
                    lostSeconds: flightBar.linkLostSeconds
                }
                // A station that only looks (owner 2026-12-11): said in the middle of the screen, where the video is.
                ReadOnlyNotice {
                    id: readOnlyNotice
                    objectName: "readOnlyNotice"
                    visible: w.readOnly && player.playbackState !== MediaPlayer.PlayingState && !primaryDetached
                    anchors.centerIn: parent
                    width: Math.min(parent.width - 48, 560)
                    pilot: w.readOnly ? cameraAgent.pilotLabel : ""
                }
                // Only the state: the station starts and restarts the video by itself, F2 too (owner 2026-12-23).
                Column {
                    objectName: "videoStartOverlay"
                    visible: !w.setupMode && !w.readOnly && player.playbackState !== MediaPlayer.PlayingState && !primaryDetached && !linkMonitor.lost && videoRuntime.state !== "error"
                    anchors.centerIn: parent
                    spacing: 8
                    PlainText {
                        objectName: "videoStartText"
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: videoRuntime.state === "stopped" || videoRuntime.state === "" ? "Відео не запущено" : (videoRuntime.state === "reconnecting" || videoRuntime.state === "stalled" ? "Відновлюю відео…" : "Підключаю відео…")
                        color: theme.overlayText
                        font.pixelSize: 20
                        font.bold: true
                    }
                }
                // A video that did not open is told with the common problem template, not as raw text.
                ProblemCard {
                    id: videoProblemCard
                    objectName: "videoProblemCard"
                    visible: !w.readOnly && player.playbackState !== MediaPlayer.PlayingState && !primaryDetached && !linkMonitor.lost && videoRuntime.state === "error"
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
                    PlainText {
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
                    // No banners over the video any more (FlightMessages.qml): the landing card goes under the compass only.
                    topInset: compassBottom
                    // Above whatever is on the big screen (the main video or a swapped-in window), under the windows;
                    // above the windows while it is being arranged.
                    z: w.osdMoving ? 70 : 2
                    // The whole video area (it already starts right of the side panel): elements go anywhere, to the edge.
                    anchors.fill: parent
                    visible: w.osdMoving || (station.osdEnabled && station.osdSourceMode !== "video" && !primaryDetached) || (station.osdEnabled && landingZoneRuntime.enabled)
                    editing: w.osdMoving
                    source: station.osdSourceMode
                    fontColor: station.osdFontColor
                    osdStyle: station.osdStyle || "classic"
                    outline: station.osdOutline || station.osdFontColor === "auto"
                    thresholds: station.alertThresholds
                    fcActive: fcOsd.active
                    fcScreen: fcOsd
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
                    // «Скільки ще летіти» and the compass tape's marks; still samples while setting up the screen.
                    timeLeft: w.setupMode ? w.setupTimeLeft : (typeof flightTimeLeft !== "undefined" && flightTimeLeft !== null ? flightTimeLeft.state : ({}))
                    compassMarks: w.setupMode ? w.setupCompassMarks : (typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.marks : [])
                    compassReason: w.setupMode ? "" : (typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.reason : "")
                    compassNote: w.setupMode ? "" : (typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.note : "")
                    compassHome: w.setupMode ? ({}) : (typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.home : ({}))
                    compassWind: w.setupMode ? ({}) : (typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.wind : ({}))
                    compassHeadingSource: w.setupMode ? "fc" : (typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.headingSource : "fc")
                    compassHeading: w.setupMode ? -1 : (typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.heading : -1)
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
                // The station's logo on the screen (owner 2026-12-09): only when the pilot chose «на екрані»; while the
                // OSD is arranged it is shown and dragged like the elements. The recording's copy follows it.
                OsdLogo {
                    id: screenLogo
                    objectName: "screenLogo"
                    overlay: flightOsd
                    fc: fcOsd
                    editing: w.osdMoving
                    z: w.osdMoving ? 71 : 3
                    visible: present && !primaryDetached && (w.osdMoving || model.onScreen)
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
                            delegate: ItemDelegate {
                                id: presetChoice
                                required property var modelData
                                required property int index
                                width: ListView.view ? ListView.view.width : implicitWidth
                                highlighted: presetBox.highlightedIndex === index
                                contentItem: PlainText {
                                    text: presetChoice.modelData
                                    font: presetBox.font
                                    color: presetChoice.highlighted ? presetChoice.palette.highlightedText : presetChoice.palette.text
                                    elide: Text.ElideRight
                                }
                            }
                            contentItem: PlainText {
                                leftPadding: 8
                                rightPadding: 22
                                text: presetBox.displayText
                                font: presetBox.font
                                color: theme.overlayText
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                            }
                            indicator: PlainText {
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
                // «Чистий екран» (owner 2026-12-10): no button over the video; the mouse at the top or left edge shows the
                // panels over it (chromePeek), H / F10 or the bar's ▾ brings them back for good.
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
                    border.color: w.dvrNoticeWarn ? theme.warn : (dvrRuntime.statusLevel === "error" ? theme.overlayBad : theme.overlayOk)
                    PlainText {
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
            // A click outside a window open over the flight screen, or Esc, closes it and does nothing else (owner
            // 2.1.14). With a side window open the flight bar keeps its clicks (its blocks toggle the windows, two may
            // stand side by side); a side panel's menu alone covers the bar as well. Esc here goes first: the flight
            // screen's own Esc (TargetKeys) waits while a window is open (two enabled Esc both do nothing).
            FlightCatcher {
                id: flightCatcher
                objectName: "flightCatcher"
                anchors.fill: parent
                anchors.topMargin: w.sideSheets.length > 0 && flightBar.visible ? flightBar.height : 0
                keys: pages.currentIndex === 1 && !w.osdMoving
                popups: [hardwarePopup, connectionPopup, streamChartsPopup, controllerSidePopup, videoPresetsPopup, hotkeysPopup, starlinkPopup, streamSettingsPopup, audioPopup].concat(streamsSidebar.menus).concat(flightBar.menus)
                passThrough: [flightBar.leaveButton]
            }
        }
    }
    // Calm colours on the dark panel: dark buttons with a thin frame, «Готово» in the panel's green.
    component BarButton: Button {
        id: bb
        property bool primary: false
        implicitHeight: 28
        font.pixelSize: 12
        contentItem: PlainText {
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
    // «Розставити на екрані» from the OSD settings: without a drone the flight screen opens for it.
    function arrangeOsdOnScreen() {
        if (!w.connected && !w.setupMode)
            setupScreen.start();
        w.startOsdMove();
    }
    // «Налаштування пресетів» from either stream's menu (owner 2026-12-17): the station's one set, «Відеопотоки».
    function openPresetsOf(stream) {
        openStationSettings("streams");
    }
    function openStationSettings(key) {
        if (key === "backup") {
            openHub(stationSettingsPopup, stationSettingsPopup.content, "station");
            return;
        }
        openHub(stationSettingsPopup, stationSettingsPopup.content, key === "appearance" ? "" : key);
    }
    function openAccount(key) {
        if (key === "server") {
            serverSettingsPopup.content.active = true;
            serverSettingsPopup.open();
        } else {
            accountSettingsPopup.content.active = true;
            accountSettingsPopup.open();
        }
    }
    // Vehicle presets and OSD live in the one Settings section.
    // «Інструкції», with one of them opened (from «Пульт»: the radio one).
    property string instructionsGuide: ""
    property int instructionsStep: 0
    // openInstructions("radio", 5): opens that instruction and jumps to its step (the verdict that sent you there).
    function openInstructions(key, step) {
        instructionsGuide = key;
        instructionsStep = step || 0;
        instructionsPopup.open();
    }
    function openVehicleSettings(key) {
        openStationSettings(key || "controller");
    }
    // No «Сервіс» any more (owner, 2.0.44 tests): firmware = the camera card button; no «Діагностика» (2.0.46
    // tests): its file for the developer is the «Звіт» line in «Зв’язок».
    function openService(key) {
        if (key === "firmware") {
            devices.open();
            return;
        }
        connectionPopup.open();
    }
    StationSettingsPopup {
        id: stationSettingsPopup
    }
    // Flashing a camera that is not on the network (from «+ Додати пристрій»); the owner chose to drop «Сервіс».
    FlashPopup {
        id: flashPopup
    }
    // «Додавання камери»: one window from «found» to «on the home screen» (camera_add; owner, 2026-12-05).
    CameraAddPopup {
        id: cameraAddPopup
    }
    FlightLogsPopup {
        id: flightsPopup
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
    InstructionsPopup {
        id: instructionsPopup
    }
    WhatsNewPopup {
        id: whatsNewPopup
    }
    HotkeysPopup {
        id: hotkeysPopup
    }
    // Two separate windows: the account (⚙ next to the account) and the current server (⚙ next to the server).
    AccountSettingsPopup {
        id: accountSettingsPopup
    }
    ServerSettingsPopup {
        id: serverSettingsPopup
    }
    OsdSettingsPopup {
        id: osdSettingsPopup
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
    QuitConfirm {
        id: quitConfirm
    }
    LostConfirmDialog {
        id: lostConfirm
    }
    AskPopup {
        id: leaveFlightConfirm
        objectName: "leaveFlightConfirm"
        heading: t.connected === true && t.health !== "stale" && t.armed === true ? "Дрон заармлено. Вийти з польоту?" : "Дрон може бути заармлено. Вийти з польоту?"
        cancelText: "Лишитися"
        confirmText: "Вийти"
        textName: "leaveFlightText"
        cancelName: "leaveFlightStay"
        confirmName: "leaveFlightLeave"
        onConfirmed: disconnectDevice()
        readonly property string cameraWarning: typeof cameraAgent !== "undefined" && cameraAgent !== null ? (cameraAgent.leaveWarning || "") : ""
        warning: cameraWarning !== ""
        message: (t.connected === true && t.health !== "stale" ? "" : "Даних польотника зараз немає: станція не знає, чи дрон на землі. ")
            + (cameraWarning !== "" ? cameraWarning : "Відео і телеметрія на станції зупиняться. Керує дроном не ця станція, тож на сам дрон це не вплине.")
    }
    VideoPresetsPopup {
        id: videoPresetsPopup
    }
    // «Підсумок польоту» (owner, 2026-12-08, points 1, 2, 4, 6, 7; 2026-12-11: after EVERY flight): the coloured
    // verdict (green «✓ Політ без проблем» with no cause lines), one line per real cause, four numbers
    // (flight_verdict.py). blackBox says «finished» at EVERY exit from the flight screen (owner 2026-12-12), also a short one.
    Connections {
        target: blackBox
        function onFinished() {
            flightSummaryPopup.open();
        }
    }
    FlightSummaryPopup {
        id: flightSummaryPopup
        onReconnect: function (deviceId) {
            w.startFlight(deviceId);
        }
    }
    HardwareSheet {
        id: hardwarePopup
    }
    // Opened from the flight bar: a side sheet on the right, never a modal over the centre of the video.
    // «Зв’язок»: the last minute of the link as charts (opened from the link block on the flight bar).
    ControllerSidePopup {
        id: controllerSidePopup
    }
    VideoDelayPopup {
        id: delayPopup
    }
    ConnectionSheet {
        id: connectionPopup
    }
    StreamChartsSheet {
        id: streamChartsPopup
    }
    StarlinkPopup {
        id: starlinkPopup
    }
    UpdatePopup {
        id: updatePopup
    }
    DevicesPopup {
        id: devices
    }
    BackupFailurePopup {
        id: backupFailurePopup
    }
}
