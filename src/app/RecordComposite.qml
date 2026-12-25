import QtQuick
import QtMultimedia
import Uhyliant.Video

// What the recording and the broadcast show (owner 2026-12-24: «запис і трансляція має показувати те, що бачить
// оператор, приховує тільки системну інформацію»): the same big picture and the same small windows, in the same places,
// as the flight screen, also after a swap (Shift+U, ⇄). Only its own copies are in it, so the bars, menus, panels,
// banners and buttons never are; of a window it takes the picture (recordItem), not the frame with its buttons.
// It lies under everything (never seen) and is grabbed at the chosen rate; its size never follows a swap.
// Each of the two gets only the layers of its own mode: while they are the same one picture is made for both, while they
// differ the broadcast's is made beside the recording's (in the same frame of the screen: neither waits for the other).
Item {
    id: root
    property Item mainVideo  // the main VideoOutput; its `box` is the window's place it was swapped into, or null
    property bool mainFill: false
    property Item mainZoom  // its wheel zoom (VideoZoom)
    // The main video moved to another monitor: `detachedVideo` gets the frames there, the picture here stays full size.
    property bool mainDetached: false
    property Item detachedVideo
    property Item targetFrame  // the held target's frame and its zoom window (only «Як на екрані» / «Усе як на екрані»)
    property Item targetZoom
    readonly property Item mainSource: mainDetached ? mirrored : mainVideo
    property var windows  // the Repeater of ExtraVideoWindow
    property Item osd
    property bool osdMoving: false
    property Item logo
    readonly property bool dvrWants: dvrRuntime.recording && dvrRuntime.composed
    readonly property bool broadcastWants: broadcastRuntime.needsFrames
    visible: dvrWants || broadcastWants
    // Minimised, Windows draws nothing of the window and no picture can be made: the camera's own goes on (camera_only).
    readonly property bool screenHidden: Window.visibility === Window.Minimized || Window.visibility === Window.Hidden
    onScreenHiddenChanged: tellHidden()
    Component.onCompleted: tellHidden()
    function tellHidden() {
        dvrRuntime.setScreenHidden(screenHidden);
        broadcastRuntime.setScreenHidden(screenHidden);
    }

    // An item of another Windows window cannot be copied here: its frames (shared, nothing decoded again) are shown in an
    // output of our own, under everything.
    VideoOutput {
        id: mirrored
        width: root.mainVideo ? root.mainVideo.width : 0
        height: root.mainVideo ? root.mainVideo.height : 0
        fillMode: root.mainFill && root.bigOnScreen < 0 ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
    }
    FrameMirror {
        active: root.mainDetached && root.visible
        source: root.detachedVideo
        target: mirrored
    }

    // --- which layers ---------------------------------------------------------------------------------------------
    function windowAt(i) {
        return windows && windows.count > i ? windows.itemAt(i) : null;
    }
    // The window whose picture is big on the screen (swapped with the main video), -1: the main video is.
    readonly property int bigOnScreen: {
        for (var i = 0; i < 3; i++) {
            var x = windowAt(i);
            if (x && x.visible && x.shownAsMain)
                return i;
        }
        return -1;
    }
    // osdOn, windowsOn, mapOn, secondOn (camera 2's window), secondBig (camera 2 may be the big picture), logoOn,
    // asSeen (the zoom and the target too): the mode's.
    // A mode without windows still follows a camera or a stream that is big, alone; never the map: such a mode does not
    // promise it, and it tells where the drone is. What may not be shown leaves the main video big.
    function layers(osdOn, windowsOn, mapOn, secondOn, secondBig, logoOn, asSeen) {
        var shown = [], big = bigOnScreen;
        for (var i = 0; i < 3; i++) {
            var x = windowAt(i);
            shown.push(!!x && x.visible && !x.detached && (x.isMap ? mapOn : (x.second ? secondOn : windowsOn)));
        }
        if (big >= 0 && !shown[big]) {
            var b = windowAt(big);
            if (b.isMap || !(b.second ? secondBig : osdOn))
                big = -1;
        }
        return {
            osd: osdOn && osd !== null && osd.visible && !osdMoving,
            logo: logoOn,
            asSeen: asSeen,
            windows: shown,
            big: big,
            boxed: big >= 0 && shown[big]
        };
    }
    readonly property bool logoThere: logo !== null && logo.present
    readonly property var dvrLayers: layers(dvrRuntime.recordOsd, dvrRuntime.recordWindows, dvrRuntime.recordWindows, dvrRuntime.recordWindows, true, logoThere && osdLogo.inRecording, dvrRuntime.recordAsSeen)
    readonly property var airLayers: layers(broadcastRuntime.withOsd, broadcastRuntime.withWindows, broadcastRuntime.withMap, broadcastRuntime.withSecond, broadcastRuntime.withSecond, logoThere && osdLogo.inBroadcast, broadcastRuntime.withWindows)
    readonly property bool apart: dvrWants && broadcastWants && JSON.stringify(dvrLayers) !== JSON.stringify(airLayers)

    // --- the pictures: [0] the recording's (or the only one), [1] the broadcast's own while the two differ -----------
    Repeater {
        model: 2
        Item {
            id: pic
            required property int index
            readonly property bool own: index === 1
            readonly property bool active: own ? root.apart : root.visible
            readonly property var now: own || !root.dvrWants ? root.airLayers : root.dvrLayers
            property bool grabbing: false
            width: root.width
            height: root.height
            visible: active
            Rectangle {
                anchors.fill: parent
                color: "black"
            }
            // A copy of an item leaves out the item's own effect: «Антитуман» and «Чіткість відео» are put on again.
            ShaderEffectSource {
                id: mainCopy
                objectName: "recordMain"
                readonly property bool swapped: root.bigOnScreen >= 0
                // Swapped on the screen but big here: its picture without the window's bars, fitted into the whole area.
                readonly property bool enlarged: swapped && pic.now.big < 0
                readonly property rect picture: root.mainSource.contentRect !== undefined && root.mainSource.contentRect.width > 0 ? root.mainSource.contentRect : Qt.rect(0, 0, root.mainVideo.width, root.mainVideo.height)
                readonly property real k: {
                    var kx = root.width / Math.max(1, picture.width), ky = root.height / Math.max(1, picture.height);
                    return root.mainFill ? Math.max(kx, ky) : Math.min(kx, ky);
                }
                readonly property bool zoomed: pic.now.asSeen && !enlarged && !root.mainDetached && root.mainZoom !== null && root.mainZoom.zoomed
                sourceItem: pic.active ? root.mainSource : null
                sourceRect: enlarged ? picture : Qt.rect(0, 0, 0, 0)
                live: true
                visible: !swapped || enlarged || pic.now.boxed
                width: enlarged ? picture.width * k : root.mainVideo.width
                height: enlarged ? picture.height * k : root.mainVideo.height
                x: enlarged ? (root.width - width) / 2 : root.mainVideo.x
                y: enlarged ? (root.height - height) / 2 : root.mainVideo.y
                textureSize: zoomed ? root.mainZoom.layerSize : Qt.size(Math.max(1, width), Math.max(1, height))
                z: enlarged ? 0 : root.mainVideo.z
                layer.enabled: zoomed || extraWindows.mainDisplay.antifog === true || station.videoSharpen === true
                layer.textureSize: textureSize
                layer.smooth: true
                layer.effect: PictureEffect {
                    settings: extraWindows.mainDisplay
                    zoom: mainCopy.zoomed ? root.mainZoom.rect : Qt.vector4d(0, 0, 1, 1)
                    sourceSize: mainCopy.textureSize
                }
            }
            // The window's picture that is big on the screen; under the OSD (z 2), as there.
            ShaderEffectSource {
                id: bigCopy
                objectName: "recordBig"
                readonly property Item win: root.windowAt(root.bigOnScreen)
                readonly property var picture: win ? win.picture : ({})
                readonly property bool zoomed: pic.now.asSeen && win !== null && !win.isMap && win.zoomItem.zoomed
                sourceItem: win && pic.active ? win.bigItem : null
                live: true
                visible: win !== null && pic.now.big >= 0
                width: root.width
                height: root.height
                z: 1
                textureSize: zoomed ? win.zoomItem.layerSize : Qt.size(Math.max(1, width), Math.max(1, height))
                layer.textureSize: textureSize
                layer.smooth: true
                layer.enabled: win !== null && !win.isMap && (zoomed || picture.antifog === true || win.pcPicture || station.videoSharpen === true)
                layer.effect: PictureEffect {
                    settings: bigCopy.picture
                    zoom: bigCopy.zoomed ? bigCopy.win.zoomItem.rect : Qt.vector4d(0, 0, 1, 1)
                    sourceSize: bigCopy.textureSize
                }
            }
            // A picture that stands still is dimmed, as on the screen: never shown as live.
            Rectangle {
                anchors.fill: parent
                visible: bigCopy.visible && bigCopy.win.frozen
                color: "#a0000000"
                z: 1.5
            }
            Repeater {
                model: 3
                ShaderEffectSource {
                    readonly property Item win: root.windowAt(index)
                    visible: pic.active && pic.now.windows[index]
                    sourceItem: win && visible ? win.recordItem : null
                    live: true
                    width: root.width
                    height: root.height
                    z: win ? win.z : 0
                }
            }
            ShaderEffectSource {
                visible: pic.active && pic.now.osd
                sourceItem: visible ? root.osd : null
                live: true
                x: root.osd ? root.osd.x : 0
                y: root.osd ? root.osd.y : 0
                width: root.osd ? root.osd.width : 0
                height: root.osd ? root.osd.height : 0
                z: 2
            }
            // How much the main and the big picture are zoomed («4×»), as beside them on the screen.
            Repeater {
                model: [mainCopy, bigCopy]
                ShaderEffectSource {
                    required property var modelData
                    readonly property Item zoomItem: modelData === mainCopy ? root.mainZoom : (bigCopy.win ? bigCopy.win.zoomItem : null)
                    readonly property Item mark: zoomItem ? zoomItem.markItem : null
                    visible: pic.active && modelData.visible && modelData.zoomed && mark !== null && mark.visible
                    sourceItem: visible ? mark : null
                    live: true
                    x: mark ? mark.x : 0
                    y: mark ? mark.y : 0
                    width: mark ? mark.width : 0
                    height: mark ? mark.height : 0
                    z: mark ? mark.z : 0
                }
            }
            // The held target's frame and its zoom window (without its buttons), over the camera they belong to.
            ShaderEffectSource {
                visible: pic.active && pic.now.asSeen && !mainCopy.enlarged && root.targetFrame !== null && root.targetFrame.visible && !root.mainDetached
                sourceItem: visible ? root.targetFrame : null
                live: true
                x: root.targetFrame ? root.targetFrame.x : 0
                y: root.targetFrame ? root.targetFrame.y : 0
                width: root.targetFrame ? root.targetFrame.width : 0
                height: root.targetFrame ? root.targetFrame.height : 0
                z: root.targetFrame ? root.targetFrame.z : 0
            }
            ShaderEffectSource {
                visible: pic.active && pic.now.asSeen && root.targetZoom !== null && root.targetZoom.visible
                sourceItem: visible ? root.targetZoom.recordItem : null
                live: true
                x: root.targetZoom ? root.targetZoom.x : 0
                y: root.targetZoom ? root.targetZoom.y : 0
                width: root.targetZoom ? root.targetZoom.width : 0
                height: root.targetZoom ? root.targetZoom.height : 0
                z: root.targetZoom ? root.targetZoom.z : 0
            }
            // The station's logo (owner 2026-12-09): in the recording and / or the broadcast, as the pilot chose; the same place
            // and size as on the screen.
            OsdLogo {
                objectName: "recordLogo" + index
                follow: root.logo
                z: 60
                visible: pic.now.logo
            }
            Timer {
                readonly property int fps: pic.own ? broadcastRuntime.composeFps : Math.max(root.dvrWants ? dvrRuntime.composeFps : 0, root.broadcastWants && !root.apart ? broadcastRuntime.composeFps : 0, 1)
                interval: Math.max(15, Math.round(1000 / Math.max(1, fps)))
                repeat: true
                running: pic.active && !root.screenHidden
                onTriggered: {
                    if (pic.grabbing || pic.width < 2)
                        return;
                    pic.grabbing = true;
                    var shared = !root.apart;
                    if (!pic.grabToImage(function (result) {
                        pic.grabbing = false;
                        if (!pic.own && root.dvrWants)
                            dvrRuntime.pushImage(result.image);
                        // Drawn a moment after it was asked for: a window opened meanwhile is not for the viewers.
                        if (root.broadcastWants && (pic.own ? root.apart : shared && !root.apart))
                            broadcastRuntime.pushImage(result.image);
                    }))
                        pic.grabbing = false;
                }
            }
        }
    }
}
