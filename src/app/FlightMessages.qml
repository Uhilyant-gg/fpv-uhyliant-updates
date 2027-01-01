import QtQuick

// The flight screen's messages (owner 2026-12-16: «ці вікна попередження потрібно прибрати з відео»): nothing is drawn
// over the video any more. What the banners said — the Starlink take-off ban, the flight alert (a hot camera too), the
// link lost / getting worse / back, the held frame, the capture hint, the display gone — is a list here, and the flight
// bar's message line (MessageLine.qml) shows the most serious one. Events and the black box log them as before
// (flight_alerts.py, link_monitor.py): only the drawing moved.
//
// Each message: {key, level: "bad" | "warn" | "info" | "ok", text, detail, action (optional: a button in its row)}.
Item {
    id: root
    objectName: "flightMessages"
    visible: false
    // A station that only looks (another station flies the camera): no video notes there.
    property bool readOnly: false
    property string displayNotice: ""
    property int lostSeconds: 0

    readonly property bool dishKnown: typeof starlinkDish !== "undefined" && starlinkDish !== null
    readonly property bool dishBlocked: dishKnown && starlinkDish.safety !== undefined && starlinkDish.safety.blocked === true
    // updating / rebooting is a process (info), a dish asking for a restart is a warning, a failed update is an error.
    readonly property string dishBanLevel: !dishBlocked ? "info" : (starlinkDish.safety.reason === "faulted" ? "bad" : (starlinkDish.safety.reason === "reboot-required" ? "warn" : "info"))
    readonly property bool linkWarning: !linkMonitor.lost && !linkMonitor.justRestored && linkDoctor.level === "warning" && station.alertThresholds.showLink !== 0

    // The flight bar's judgement of the link (link_panel.py): red is only its own two causes (owner 2026-12-23).
    readonly property var panel: typeof linkPanel !== "undefined" && linkPanel !== null ? linkPanel.state : ({})
    readonly property bool judged: panel.line !== undefined
    readonly property bool linkRed: panel.videoRed === true || panel.controlsRed === true || panel.cameraRed === true
    // Every alert but the red message's own cause; the data of the controller gone over a live picture are a warning,
    // not a third red.
    readonly property var alertOrder: ({"failsafe": 1, "return-home": 1, "disarmed-air": 1, "disarmed": 1,
                                        "cell-voltage-low": 2, "camera-hot": 3, "camera-restarted": 4,
                                        "link-quality-low": 4, "telemetry-lost": 4, "telemetry-stale": 4})
    function alerts() {
        var all = flightAlerts.alerts || [], out = [];
        if (!all.length)
            return flightAlerts.active ? [{level: flightAlerts.level, text: flightAlerts.text}] : [];
        for (var i = 0; i < all.length; i++) {
            var telemetry = all[i].code === "telemetry-lost" || all[i].code === "telemetry-stale";
            if (!root.judged || !telemetry)
                out.push(all[i]);
            else if (!root.linkRed)
                out.push({code: all[i].code, level: "warning", text: all[i].text});
        }
        return out;
    }

    readonly property var items: {
        var out = [];
        if (root.dishBlocked)
            // «Starlink оновлюється: 42 % · арм заборонено» / «Starlink: потрібен перезапуск · арм заборонено» (#713); its row
            // opens the Starlink window at «Керування антеною».
            out.push({ key: "starlinkBan", level: root.judged && root.dishBanLevel === "bad" ? "warn" : root.dishBanLevel, text: (starlinkDish.safety && starlinkDish.safety.message) || "Starlink оновлюється · ARM заборонено",
                       detail: "", action: "Керування антеною ›" });
        var alerts = root.alerts();
        for (var i = 0; i < alerts.length; i++)
            out.push({ key: "flightAlert_" + (alerts[i].code || "note"), level: alerts[i].level === "critical" ? "bad" : "warn",
                       text: alerts[i].text, detail: "", order: root.alertOrder[alerts[i].code] });
        // Control from the USB radio started / stopped / lost (control_notice.py, owner 2026-12-16).
        if (typeof controlNotice !== "undefined" && controlNotice !== null && controlNotice.message.text)
            out.push({ key: "control", order: 0, level: controlNotice.message.level, text: controlNotice.message.text, detail: controlNotice.message.detail || "" });
        // Nothing of this pilot's reaches the drone for 30 s and another station watches: it may take it (audit, M2).
        if (typeof cameraAgent !== "undefined" && cameraAgent !== null && cameraAgent.idleNote)
            out.push({ key: "idle", order: 0, level: "warn", text: cameraAgent.idleNote, detail: "Щоб дрон лишився у вас, команди вашого пульта мають доходити до нього" });
        if (!root.readOnly && linkMonitor.lost && linkMonitor.rebooting === true) {
            // The station's own reboot of the camera (bench 2.1.36 row 16): no red loss, no causes from the doctor.
            out.push({ order: 4, key: "link", level: "info", text: linkMonitor.text,
                       detail: "Перезапуск замовила станція: відео повернеться саме" });
        } else if (!root.readOnly && linkMonitor.lost) {
            var frozen = linkMonitor.lastFrameShown ? (linkMonitor.lastFramePhoto
                ? "На екрані — фото з камери" + (linkMonitor.photoSeconds > 0 ? " · " + linkMonitor.photoSeconds + " с тому" : "")
                : "На екрані — останній кадр перед втратою" + (root.lostSeconds > 0 ? " · " + root.lostSeconds + " с тому" : "")) : "";
            out.push({ order: 4, key: "link", level: "bad", text: linkMonitor.text, detail: [frozen, linkDoctor.text].filter(function (s) { return s !== "" }).join(". ") });
        } else if (!root.readOnly && root.linkWarning) {
            out.push({ order: 4, key: "linkWarn", level: "warn", text: linkDoctor.text, detail: "" });
        } else if (!root.readOnly && linkMonitor.text !== "") {
            out.push({ order: 4, key: "linkBack", level: "ok", text: linkMonitor.text,
                       detail: linkMonitor.justRestored && root.dishKnown && starlinkDish.lastOutageCause !== "" ? "Причина за даними Starlink: " + starlinkDish.lastOutageCause : "" });
        }
        if (!root.readOnly && videoHeld.longHold && linkMonitor.held === true && !linkMonitor.lost)
            out.push({ order: 4, key: "held", level: "info", text: "⏸ втрати: на екрані останній чистий кадр", detail: "Частина пакетів загубилась: станція вже попросила в камери повний кадр." });
        if (captureHint.shown && captureHint.text !== "")
            out.push({ key: "capture", level: "info", text: captureHint.text, detail: "" });
        // The journal of this flight cannot be written, or goes on in the spare folder (flight_files.py).
        if (typeof blackBox !== "undefined" && blackBox !== null && blackBox.notice)
            out.push({ key: "blackBox", level: "warn", text: blackBox.notice, detail: "" });
        if (root.displayNotice !== "")
            out.push({ key: "display", level: "info", text: root.displayNotice, detail: "" });
        return out.filter(function (m) { return m.text !== "" });
    }

    readonly property bool hasBad: items.some(function (m) { return m.level === "bad" })

    // Owner, 2026-12-08 («Б»): the held frame is said only when the picture stands for over a second.
    Timer {
        id: videoHeldTimer
        interval: 1000
        running: linkMonitor.held === true
        onRunningChanged: if (!running) videoHeld.longHold = false
        onTriggered: videoHeld.longHold = true
    }
    QtObject {
        id: videoHeld
        property bool longHold: false
    }
    // A short line about the capture for a few seconds (owner 2026-12-16): the big view changed and a held target was let
    // go, so the pilot knows why the frame went away.
    function showCaptureHint(text) {
        captureHint.text = text;
        captureHint.shown = true;
        captureHintTimer.restart();
    }
    Timer {
        id: captureHintTimer
        interval: 4000
        onTriggered: captureHint.shown = false
    }
    QtObject {
        id: captureHint
        property bool shown: false
        property string text: ""
    }
}
