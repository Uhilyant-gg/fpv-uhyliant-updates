import QtQuick
import QtQuick.Window
import QtMultimedia

Window {
    id: secondaryStreamWindow
    property alias videoOut: detachedSecondaryVideoOut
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
        objectName: "detachedSecondaryLandingMarker"
    }
}
