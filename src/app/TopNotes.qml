import QtQuick

// Every top-centre note in one column (owner, 2026-12-07: a banner hid «Прогноз недоступний»):
// the safety ban first, the flight alert, the link, then the smaller notes; the OSD's landing card
// goes under the column (flightOsd.topInset), so nothing is ever drawn over another. The column starts under the
// OSD's compass strip (Main.qml, owner 2026-12-16): a banner never covers the compass or the wind.
Column {
    id: topNotes
    objectName: "topNotes"
    z: 72
    anchors.top: parent.top
    anchors.topMargin: 16
    anchors.left: parent.left
    anchors.right: parent.right
    spacing: 8
    // The widest note shown now (the OSD's top corners move down only when it does not fit between them).
    readonly property real widest: {
        var most = 0;
        for (var i = 0; i < children.length; i++) {
            if (children[i].visible)
                most = Math.max(most, children[i].width);
        }
        return most;
    }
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
            // Owner 2026-12-16: «Starlink оновлюється: 42 % · арм заборонено» / «Starlink: потрібен перезапуск · арм
            // заборонено»; in the air only told (nothing is changed then).
            text: (starlinkDish.safety && starlinkDish.safety.message) || "Starlink оновлюється · арм заборонено"
            color: "white"
            font.pixelSize: 15
            font.bold: true
        }
        // A click: the Starlink window at «Керування антеною» (its «Перезавантажити» asks first).
        MouseArea {
            objectName: "starlinkSafetyOpen"
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: starlinkPopup.openAtControls()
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
        // No video comes to a station that only looks (another station flies the camera): no video notes there.
        visible: !w.readOnly && (linkMonitor.text !== "" || warning)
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
                text: linkMonitor.lastFramePhoto
                      ? "На екрані — фото з камери" + (linkMonitor.photoSeconds > 0 ? " · " + linkMonitor.photoSeconds + " с тому" : "")
                      : "На екрані — останній кадр перед втратою" + (flightBar.linkLostSeconds > 0 ? " · " + flightBar.linkLostSeconds + " с тому" : "")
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
        visible: !w.readOnly && longHold && linkMonitor.held === true && !linkBanner.visible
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
    // A right click on a window's picture swapped onto the big screen (owner 2026-12-16): the capture works on the main
    // video only — said for a few seconds, with the way back.
    function showCaptureHint() {
        captureHint.shown = true;
        captureHintTimer.restart();
    }
    Timer {
        id: captureHintTimer
        interval: 4000
        onTriggered: captureHint.shown = false
    }
    Rectangle {
        id: captureHint
        objectName: "captureSwapHint"
        property bool shown: false
        visible: shown
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(parent.width - 32, captureHintText.implicitWidth + 28)
        height: 36
        radius: 9
        color: theme.overlay
        border.color: theme.overlayWarn
        Text {
            id: captureHintText
            anchors.centerIn: parent
            text: "Захват цілі — лише на основному відео. Shift+U — повернути його на весь екран"
            color: theme.overlayText
            font.pixelSize: 14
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
