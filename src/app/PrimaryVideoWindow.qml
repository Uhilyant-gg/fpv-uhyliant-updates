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
