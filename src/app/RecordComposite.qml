import QtQuick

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
    property var windows  // the Repeater of ExtraVideoWindow
    property Item osd
    property bool osdMoving: false
    property Item logo
    readonly property bool dvrWants: dvrRuntime.recording && dvrRuntime.composed
    readonly property bool broadcastWants: broadcastRuntime.needsFrames
    visible: dvrWants || broadcastWants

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
    // osdOn, windowsOn, mapOn, secondOn (camera 2's window), secondBig (camera 2 may be the big picture), logoOn: the mode's.
    // A mode without windows still follows a camera or a stream that is big, alone; never the map: such a mode does not
    // promise it, and it tells where the drone is. What may not be shown leaves the main video big.
    function layers(osdOn, windowsOn, mapOn, secondOn, secondBig, logoOn) {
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
            windows: shown,
            big: big,
            boxed: big >= 0 && shown[big]
        };
    }
    readonly property bool logoThere: logo !== null && logo.present
    readonly property var dvrLayers: layers(dvrRuntime.recordOsd, dvrRuntime.recordWindows, dvrRuntime.recordWindows, dvrRuntime.recordWindows, true, logoThere && osdLogo.inRecording)
    readonly property var airLayers: layers(broadcastRuntime.withOsd, broadcastRuntime.withWindows, broadcastRuntime.withMap, broadcastRuntime.withSecond, broadcastRuntime.withSecond, logoThere && osdLogo.inBroadcast)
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
                readonly property rect picture: root.mainVideo.contentRect !== undefined && root.mainVideo.contentRect.width > 0 ? root.mainVideo.contentRect : Qt.rect(0, 0, root.mainVideo.width, root.mainVideo.height)
                readonly property real k: {
                    var kx = root.width / Math.max(1, picture.width), ky = root.height / Math.max(1, picture.height);
                    return root.mainFill ? Math.max(kx, ky) : Math.min(kx, ky);
                }
                sourceItem: pic.active ? root.mainVideo : null
                sourceRect: enlarged ? picture : Qt.rect(0, 0, 0, 0)
                live: true
                visible: !swapped || enlarged || pic.now.boxed
                width: enlarged ? picture.width * k : root.mainVideo.width
                height: enlarged ? picture.height * k : root.mainVideo.height
                x: enlarged ? (root.width - width) / 2 : root.mainVideo.x
                y: enlarged ? (root.height - height) / 2 : root.mainVideo.y
                textureSize: Qt.size(Math.max(1, width), Math.max(1, height))
                z: enlarged ? 0 : root.mainVideo.z
                layer.enabled: extraWindows.mainDisplay.antifog === true || station.videoSharpen === true
                layer.effect: PictureEffect {
                    settings: extraWindows.mainDisplay
                }
            }
            // The window's picture that is big on the screen; under the OSD (z 2), as there.
            ShaderEffectSource {
                id: bigCopy
                objectName: "recordBig"
                readonly property Item win: root.windowAt(root.bigOnScreen)
                readonly property var picture: win ? win.picture : ({})
                sourceItem: win && pic.active ? win.bigItem : null
                live: true
                visible: win !== null && pic.now.big >= 0
                width: root.width
                height: root.height
                z: 1
                layer.enabled: win !== null && !win.isMap && (picture.antifog === true || win.pcPicture || station.videoSharpen === true)
                layer.effect: PictureEffect {
                    settings: bigCopy.picture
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
                z: root.osd ? root.osd.z : 0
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
                running: pic.active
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
