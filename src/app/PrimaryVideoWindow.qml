import QtQuick
import QtQuick.Window
import QtMultimedia

Window {
    id: primaryStreamWindow
    property alias videoOut: detachedPrimaryVideoOut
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
        layer.enabled: extraWindows.mainDisplay.antifog === true || detachedPrimaryZoom.zoomed || station.videoSharpen === true
        layer.textureSize: detachedPrimaryZoom.layerSize
        layer.smooth: true
        layer.effect: PictureEffect {
            settings: extraWindows.mainDisplay
            zoom: detachedPrimaryZoom.rect
            sourceSize: detachedPrimaryZoom.layerSize
        }
        VideoZoom {
            id: detachedPrimaryZoom
            blockers: [detachedTargetZoom]
            // A RIGHT click captures the target or releases the held one (owner 2026-12-16; the left button captures
            // nothing; any switch position, its next move wins: camera_zone.click). Not with «Захват цілі» switched off.
            pickEnabled: (typeof targetLook === "undefined" || !targetLook || targetLook.enabled)
            onPicked: function (fx, fy) {
                if (typeof cameraZone !== "undefined" && cameraZone)
                    cameraZone.click(fx, fy);
            }
        }
    }
    TargetFrame {
        objectName: "detachedTargetFrame"
        video: detachedPrimaryVideoOut
        zoom: detachedPrimaryZoom
        enabled: false
    }
    // The held target enlarged in a corner (TargetZoom: with a capture, never in the recording).
    TargetZoom {
        id: detachedTargetZoom
        objectName: "detachedTargetZoom"
        video: detachedPrimaryVideoOut
        area: detachedPrimaryVideoOut
        pictureSettings: extraWindows.mainDisplay
    }
    // The video goes to the station that flies the camera: the last frame of before is no live video here either.
    Rectangle {
        objectName: "detachedVideoElsewhereCover"
        anchors.fill: parent
        visible: linkMonitor.videoElsewhere
        color: "black"
        PlainText {
            objectName: "detachedReadOnly"
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 80
            width: parent.width - 48
            text: "Лише перегляд · керує " + (w.readOnly && cameraAgent.pilotLabel ? cameraAgent.pilotLabel : "інша станція") + " · відео, тепловізор і звук ідуть лише їй"
            color: theme.overlayText
            font.pixelSize: 14
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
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
        timeLeft: typeof flightTimeLeft !== "undefined" && flightTimeLeft !== null ? flightTimeLeft.state : ({})
        compassMarks: typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.marks : []
        compassReason: typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.reason : ""
        compassNote: typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.note : ""
        compassHome: typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.home : ({})
        compassWind: typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.wind : ({})
        compassHeadingSource: typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.headingSource : "fc"
        compassHeading: typeof osdCompass !== "undefined" && osdCompass !== null ? osdCompass.heading : -1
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
