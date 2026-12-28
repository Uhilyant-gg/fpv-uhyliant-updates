import QtQuick
import QtQuick.Controls
import QtQuick.Window
import QtMultimedia
import Uhyliant.Video

// One additional video window over the flight video, placed by the pilot.
// A click on the picture swaps it with the main video; dragging moves it. Its size is locked until the pilot
// unlocks it; then every edge and corner resizes it. Small buttons appear while the mouse is over it and hide again.
Item {
 id: root
 property int slot: 0
 property var win: ({})
 property Item area
 property bool shownAsMain: false   // the main video sits in this window's place
 // Above the OSD; the window used last lies on top of the others. Full screen covers everything but the banners.
 property int baseZ: 30
 // The main video, swapped into this window, lies just under the window's frame and buttons.
 readonly property real contentZ: baseZ - 0.5
 property color fg: "#f4f7fb"
 property color green: "#27d59a"
 property color amber: "#ffb84d"
 signal swapRequested(int slot)
 // A right click on this window's picture, small, big (swapped) or full screen: the object is followed on this camera
 // (owner 2026-12-28, «клік супроводу на меншому екрані, наприклад камера 2, ставить супровід саме на ній»).
 signal picked(real fx, real fy)
 // Main says when a right click may capture (not read-only, «Захват цілі» on, the OSD not being arranged), whether
 // this camera is the followed one (its player feeds the tracker) and what lies over its picture while it is big.
 property bool pickAllowed: false
 property bool tracked: false
 property var pickBlockers: []
 // The picture's own item (the target's frame and zoom window draw over it while it is followed) and its wheel zoom.
 readonly property Item videoItem: out
 // For the recording and the broadcast (RecordComposite.qml): the window's picture with what is written on it, without
 // the frame and its buttons; what is on the big screen while swapped (the video or the map); camera 2's window or not.
 readonly property Item recordItem: content
 readonly property Item bigItem: isMap ? mapContent : out
 readonly property bool second: win.streamKind === "thermal"
 readonly property Item zoomItem: outZoom
 // The window itself on the flight screen (this item fills the whole area): what the zoom window sticks to.
 readonly property Item box: frame
 anchors.fill: parent
 visible: win.open === true
 // The whole window lies above the OSD; full screen covers everything but the banners.
 z: fullscreen ? 65 : baseZ

 readonly property bool fullscreen: win.fullscreen === true
 // A map window: the mouse pans and zooms the map; the window moves by its top strip.
 readonly property bool isMap: win.kind === "map"
 readonly property bool detached: win.detached === true
 readonly property var picture: win.display || ({})
 // Camera 2's brightness/contrast/saturation on this PC (its USB device cannot): the layer must be on for them.
 readonly property bool pcPicture: !!(picture.pcBrightness || picture.pcContrast || picture.pcSaturation)
 readonly property real boxX: (win.x || 0) * width
 readonly property real boxY: (win.y || 0) * height
 readonly property real boxW: (win.w || 0.3) * width
 readonly property real boxH: win.h ? win.h * height : boxW * 9 / 16  // 16:9 until the pilot shapes it
 // The picture's width / height: an unlocked or locked window takes this shape, so no black bands stay inside. 0: a map,
 // a filled (cropped) picture, the main video swapped in, or no frame yet.
 readonly property real pictureRatio: {
  if (isMap || shownAsMain || picture.fill === true) return 0
  if (!live) return still.implicitHeight > 0 ? still.implicitWidth / still.implicitHeight : 0
  return out.sourceRect.height > 0 ? out.sourceRect.width / out.sourceRect.height : 0
 }
 function fitToPicture() {
  if (opened && !fullscreen && !detached && !resizer.pressed && width > 0 && height > 0 && pictureRatio > 0)
   extraWindows.fitPicture(slot, pictureRatio)
 }
 onPictureRatioChanged: Qt.callLater(fitToPicture)
 onWidthChanged: Qt.callLater(fitToPicture)
 onHeightChanged: Qt.callLater(fitToPicture)
 onFullscreenChanged: Qt.callLater(fitToPicture)
 // A camera's stream goes through the station's own low-delay player. Setting up the flight screen there is no
 // stream: the window shows a still picture (setup-field.jpg, the thermal look for a thermal stream).
 readonly property bool live: !extraWindows.demo
 readonly property bool playing: live ? livePlayer.playbackState === MediaPlayer.PlayingState : true
 // Where the main video goes when it changes places with this window.
 // The window's place as it is on screen now, also while it is being dragged or resized: what is
 // inside it (the map, the video, the main video swapped in) moves together with its frame.
 readonly property rect windowRect: Qt.rect(frame.x, frame.y, frame.width, frame.height)
 // A window opens: a stream's remembered zoom (restoreSession), else 1×.
 readonly property bool opened: win.open === true
 onOpenedChanged: { if (opened && !isMap) { if (win.zoom) outZoom.showView(win.zoom); else outZoom.reset() } Qt.callLater(fitToPicture) }
 LowLatencyPlayer {
  id: livePlayer
  source: root.live ? (root.win.url || "") : ""
  videoOutput: out
  // The followed camera's player feeds the station's tracker (zone_tracker).
  tracked: root.tracked && !root.isMap
  onSourceChanged: if (source.toString() !== "") play(); else stop()
  onPlayingChanged: if (playing) { root.stillS = 0; retry.stop(); extraWindows.markPlaying(root.slot) }
  onTransportChanged: extraWindows.reportTransport(root.slot, transport)
  onErrorOccurred: function(error, errorString) { extraWindows.playbackError(root.slot, errorString); retry.restart() }
 }
 // Frames shown each second, for this stream's row on the flight bar.
 property int frames: 0
 Connections { target: root.detached ? detachedOut.videoSink : out.videoSink; ignoreUnknownSignals: true; function onVideoFrameChanged() { root.frames++ } }
 Timer { interval: 1000; repeat: true; running: root.win.open === true && !root.isMap; onTriggered: { extraWindows.reportFps(root.slot, root.frames); root.stillS = root.frames > 0 ? 0 : root.stillS + 1; root.frames = 0 } }
 // Seconds without a new frame. A picture that stands still is never shown as live (bench 2.1.48, bug 3: camera 2 paused
 // 15 s, its last picture looked alive): dimmed, with the reason.
 property int stillS: 0
 readonly property bool frozen: live && !isMap && opened && playing && why === "" && (stillS >= 2 || (stillS >= 1 && !!win.rest))
 readonly property string whyShown: why !== "" ? why : frozen ? (win.rest || "картинка стоїть · чекаю нову") : ""
 Timer {
  id: retry
  // Camera 2 comes over this PC's own loopback: opened again soon (nothing on the network is asked).
  interval: root.win.streamKind === "thermal" ? 500 : 1500
  onTriggered: {
   if (!root.win.open) return
   var before = livePlayer.source.toString()
   if (!extraWindows.reconnect(root.slot)) restart()
   // A new address (camera 2's port was taken) is already playing: a second play would fight it for the port.
   else if (livePlayer.source.toString() === before) { livePlayer.stop(); livePlayer.play() }
  }
 }
 // Moving the picture to another display: the player is re-opened there once.
 onDetachedChanged: { livePlayer.stop(); livePlayer.videoOutput = detached ? detachedOut : out; if (root.live && root.win.url) livePlayer.play(); Qt.callLater(fitToPicture) }

 // No picture: the player waits for it, or camera 2 cannot send it at all and says why (the player counts as playing
 // then, the window was only black).
 readonly property string why: root.win.why || ""
 component WhyText: PlainText {
  color: root.fg; font.bold: true
  horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
 }
 // Everything the window shows, apart from the frame with the buttons: what the recording copies.
 Item {
  id: content
  anchors.fill: parent
  Rectangle { // backdrop behind the small picture
   visible: !root.detached && !root.fullscreen && !root.shownAsMain
   x: frame.x; y: frame.y; width: frame.width; height: frame.height
   radius: 0; color: "black"; z: root.baseZ  // square: flush in the corner, no slit (owner 2026-12-10)
  }
  // A click or the wheel inside the window stays in it (owner, 2.1.0: a right click on the map also opened «Зона»
  // on the main video below). It lies under the window's own content: the map, the picture and the buttons get
  // the mouse first; whatever they leave ends here instead of on the main video.
  MouseArea {
   objectName: "extraWindowCatch" + root.slot
   visible: root.win.open === true && !root.detached && !root.shownAsMain
   x: frame.x; y: frame.y; width: frame.width; height: frame.height
   z: root.fullscreen ? 59.5 : root.baseZ
   acceptedButtons: Qt.AllButtons
   onWheel: function(wheel) { wheel.accepted = true }
  }
  Rectangle { // full screen hides the main video completely, even before the first frame
   visible: root.fullscreen && !root.detached
   anchors.fill: parent
   color: "black"
   z: 59
  }
  Loader {
   id: mapContent
   objectName: "extraMap" + root.slot
   active: root.isMap && root.win.open === true
   // Made over several frames (2.1.2, 2026-12-09: the screen stood ~420 ms at every flight start while the map the
   // pilot had open last time was made at once, inside the camera's choice).
   asynchronous: true
   // In its own Windows window the map moves there (the map itself stays, nothing is reloaded).
   parent: root.detached ? detachedWindow.contentItem : (root.shownAsMain && !root.fullscreen ? root.parent : content)
   readonly property bool big: root.fullscreen || root.shownAsMain
   x: root.detached || big ? 0 : frame.x
   y: root.detached || big ? 0 : frame.y
   width: root.detached ? detachedWindow.width : (big ? root.width : frame.width)
   height: root.detached ? detachedWindow.height : (big ? root.height : frame.height)
   z: root.fullscreen ? 60 : (root.shownAsMain ? 1 : root.baseZ + 1)
   // The map's own buttons too show only under the mouse, like the window's (or while its points are open).
   sourceComponent: Component { FlightMap { controlsShown: tools.running || (root.detached && detachedHover.hovered); chromeParent: mapChrome } }
  }
  VideoOutput {
   id: out
   // On the big screen the stream lies over the black background and under the OSD (z 2).
   parent: root.shownAsMain && !root.fullscreen ? root.parent : content
   objectName: "extraVideoOutput" + root.slot
   readonly property bool big: root.fullscreen || root.shownAsMain
   visible: !root.detached && !root.isMap  // a map window shows only the map
   x: big ? 0 : frame.x
   y: big ? 0 : frame.y
   width: big ? root.width : frame.width
   height: big ? root.height : frame.height
   z: root.fullscreen ? 60 : (root.shownAsMain ? 1 : root.baseZ + 1)
   // How the pilot wants this stream shown: fit or fill (the button by the number), and its picture
   // settings (brightness, contrast...: the stream's ⚙), drawn on the graphics card.
   fillMode: (root.win.display || {}).fill ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
   layer.enabled: root.picture.antifog === true || root.pcPicture || outZoom.zoomed || (station.videoSharpen === true && !root.isMap)
   layer.textureSize: outZoom.layerSize
   layer.smooth: true
   layer.effect: PictureEffect { settings: root.picture; zoom: outZoom.rect; sourceSize: outZoom.layerSize }
   clip: true
   // The mouse wheel zooms this window's picture, towards the cursor (owner, 2026-12-03).
   VideoZoom {
    id: outZoom; objectName: "extraVideoZoom" + root.slot; visible: !root.isMap
    // A right click captures here, as on the main video; the left button keeps swapping and moving the window.
    pickEnabled: root.pickAllowed && !root.isMap && !root.detached
    blockers: root.pickBlockers
    onPicked: function(fx, fy) { root.picked(fx, fy) }
    // A stream's zoom is remembered with the session (owner, 2026-12-08) and comes back with the window.
    onTargetFactorChanged: zoomSave.restart()
    onRxChanged: zoomSave.restart()
    onRyChanged: zoomSave.restart()
    Timer { id: zoomSave; interval: 500; onTriggered: if (root.win.open === true && !root.isMap) extraWindows.setWindowZoom(root.slot, outZoom.targetFactor, outZoom.rx, outZoom.ry) }
   }
  }
  Image { // setting up the flight screen: the still picture in place of the stream
   id: still
   objectName: "extraSetupPicture" + root.slot
   parent: out.parent
   visible: extraWindows.demo && !root.isMap && !root.detached && root.win.open === true
   x: out.x; y: out.y; width: out.width; height: out.height; z: out.z
   source: visible ? (root.win.streamKind === "thermal" ? "setup-field-thermal.jpg" : "setup-field.jpg") : ""
   asynchronous: true
   fillMode: (root.win.display || {}).fill ? Image.PreserveAspectCrop : Image.PreserveAspectFit
   layer.enabled: visible && (root.picture.antifog === true || root.pcPicture)
   layer.effect: PictureEffect { settings: root.picture }
  }
  WhyText {
   objectName: "extraNoPicture" + root.slot
   readonly property bool big: root.fullscreen || root.shownAsMain
   width: Math.min(implicitWidth, Math.max(80, Math.min(520, (big ? root.width : frame.width) - 24)))
   visible: !root.isMap && !root.detached && (root.whyShown !== "" || !root.playing)
   x: root.fullscreen || root.shownAsMain ? (root.width - width) / 2 : frame.x + (frame.width - width) / 2
   y: root.fullscreen || root.shownAsMain ? (root.height - height) / 2 : frame.y + (frame.height - height) / 2
   z: root.fullscreen ? 61 : root.baseZ + 2
   text: root.whyShown !== "" ? root.whyShown : "немає сигналу · відновлюю"
  }
  Rectangle { // the last picture of a stream that stands still
   objectName: "extraFrozen" + root.slot
   parent: out.parent
   visible: root.frozen && !root.detached
   x: out.x; y: out.y; width: out.width; height: out.height; z: out.z + 0.5
   color: "#a0000000"
  }

  // The probable landing ring over this stream (never over the map).
  LandingAreaMarker {
   objectName: "extraLandingMarker" + root.slot
   visible: !root.isMap && !root.detached && root.win.open === true && available  // no prediction: no mark in the middle
   x: root.fullscreen || root.shownAsMain ? 0 : frame.x
   y: root.fullscreen || root.shownAsMain ? 0 : frame.y
   width: root.fullscreen || root.shownAsMain ? root.width : frame.width
   height: root.fullscreen || root.shownAsMain ? root.height : frame.height
   z: root.fullscreen ? 61.6 : root.baseZ + 2.6
   active: !root.isMap && root.win.open === true && root.playing && root.whyShown === ""
   prediction: typeof landingZoneRuntime !== "undefined" && landingZoneRuntime ? landingZoneRuntime.prediction : ({})
   heading: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? Number(telemetryRuntime.fields.heading) : NaN
   scaleFactor: Math.max(0.6, Math.min(1.2, width / 900))
  }

  // The OSD in this window, when the pilot turned it on here (same look as on the main video).
  OsdOverlay {
   objectName: "extraOsd" + root.slot + "Overlay"
   visible: !root.isMap && !root.detached && (root.win.display || {}).osd === true && station.osdSourceMode !== "video"
   x: (root.fullscreen || root.shownAsMain ? 0 : frame.x) + 6
   y: (root.fullscreen || root.shownAsMain ? 0 : frame.y) + 6
   width: (root.fullscreen || root.shownAsMain ? root.width : frame.width) - 12
   height: (root.fullscreen || root.shownAsMain ? root.height : frame.height) - 12
   z: root.fullscreen ? 61.5 : root.baseZ + 2.5
   source: station.osdSourceMode; fontColor: station.osdFontColor; osdStyle: station.osdStyle || "classic"; outline: station.osdOutline || station.osdFontColor === "auto"
   thresholds: station.alertThresholds
   fcActive: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.active : false
   fcFrame: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.frame : 0
   fcScreen: typeof fcOsd !== "undefined" && fcOsd ? fcOsd : null
   fcColumns: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.columns : 30
   fcRows: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.rows : 16
   fcLook: station.osdFcLook
   videoItem: extraWindows.demo ? null : out  // the controller's OSD covers this stream's picture
   positions: station.osdElements; enabledElements: station.osdEnabledElements; corner: station.osdPosition
   marks: station.osdMarks
   opacityValue: station.osdOpacity
   scaleFactor: station.osdScale * Math.max(0.6, Math.min(1, width / 900))
   telemetry: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? telemetryRuntime.fields : ({})
   starlinkAvailable: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.available : false
   starlinkStatus: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.status : ({})
   starlinkSafety: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.safety : ({})
  }
 }
 // The map's own buttons, points panel and notices lie over it, outside of what is recorded.
 Item {
  id: mapChrome
  parent: root.detached ? detachedWindow.contentItem : (root.shownAsMain && !root.fullscreen ? root.parent : root)
  x: mapContent.x; y: mapContent.y; width: mapContent.width; height: mapContent.height
  z: mapContent.z + 0.5
  visible: root.isMap && root.win.open === true
 }

 // The frame the pilot handles: always where the window is (or over everything in full screen).
 Rectangle {
  id: frame
  objectName: "extraWindowFrame" + root.slot
  visible: !root.detached
  x: root.fullscreen ? 0 : root.boxX
  y: root.fullscreen ? 0 : root.boxY
  width: root.fullscreen ? root.width : root.boxW
  height: root.fullscreen ? root.height : root.boxH
  z: root.fullscreen ? 62 : root.baseZ + 3
  color: "transparent"
  radius: 0
  // Locked: no outline, only a shadow. Unlocked: a thin line under the mouse (owner 2026-12-16).
  WindowEdge {
   anchors.fill: parent
   visible: !root.fullscreen
   prefix: "extraEdge" + root.slot
   locked: root.win.locked !== false
   active: tools.running || resizer.pressed || drag.pressed || handleArea.pressed
  }

  // The buttons show while the mouse is over the window and hide the moment it leaves (owner,
  // 2026-12-02). A mouse resting still on the window hides them after 6 s, a move brings them back
  // (this also covers Qt keeping "hovered" on after the mouse has gone).
  HoverHandler { id: hover; onPointChanged: if (hovered) tools.restart(); onHoveredChanged: if (hovered) tools.restart(); else tools.stop() }
  StillTimer { id: tools; interval: 6000 }

  property point grab
  property real startX
  property real startY
  property bool moved: false
  function beginMove(item, mouse) { grab = item.mapToItem(root, mouse.x, mouse.y); startX = root.boxX; startY = root.boxY; moved = false }
  function moveTo(item, mouse) {
   var p = item.mapToItem(root, mouse.x, mouse.y)
   var dx = p.x - grab.x, dy = p.y - grab.y
   if (!moved && Math.abs(dx) + Math.abs(dy) < 10) return
   moved = true
   var fx = Math.max(0, Math.min(root.width - root.boxW, startX + dx))
   var fy = Math.max(0, Math.min(root.height - root.boxH, startY + dy))
   // It sticks to the edges and to the other windows already while it is dragged.
   var p2 = extraWindows.snapped(root.slot, fx / root.width, fy / root.height, root.boxW / root.width)
   frame.x = p2.x * root.width
   frame.y = p2.y * root.height
  }
  // The station decides where it lands (window_layout.py): snapped to the edges and the neighbours, and the windows
  // it would cover move aside: never one over another (owner, 2026-12-07).
  function endMove() {
   extraWindows.place(root.slot, frame.x / root.width, frame.y / root.height, root.boxW / root.width)
   frame.x = Qt.binding(function() { return root.fullscreen ? 0 : root.boxX })
   frame.y = Qt.binding(function() { return root.fullscreen ? 0 : root.boxY })
  }

  MouseArea {
   id: drag
   objectName: "extraWindowMouse" + root.slot
   anchors.fill: parent
   // On a video the picture itself is the handle; on a map the mouse belongs to the map,
   // unless the main video was swapped into this window.
   enabled: !root.fullscreen && (!root.isMap || root.shownAsMain)
   onPressed: function(mouse) { frame.beginMove(drag, mouse) }
   onPositionChanged: function(mouse) { frame.moveTo(drag, mouse) }
   onReleased: { if (!frame.moved) root.swapRequested(root.slot); else frame.endMove() }
  }

  Rectangle { // the map window's handle: a strip along the top, only under the mouse (owner, 2026-12-02)
   objectName: "extraWindowHandle" + root.slot
   visible: root.isMap && !root.shownAsMain && !root.fullscreen && (tools.running || handleArea.pressed)
   anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
   height: 22; radius: 8
   color: "#cc0b1420"
   PlainText { anchors.left: parent.left; anchors.leftMargin: 30; anchors.verticalCenter: parent.verticalCenter; text: "✥ Мапа"; color: root.fg; font.pixelSize: 11 }
   MouseArea {
    id: handleArea
    anchors.fill: parent
    // The map's own drag would take the mouse from the strip: the strip keeps it (the window moves).
    preventStealing: true
    cursorShape: Qt.SizeAllCursor
    onPressed: function(mouse) { frame.beginMove(handleArea, mouse) }
    onPositionChanged: function(mouse) { frame.moveTo(handleArea, mouse) }
    onReleased: if (frame.moved) frame.endMove()
   }
  }

  // Unlocked (the 🔒 button): any edge or corner resizes into any shape; the picture fits inside (owner 2026-12-16).
  // A moving edge sticks to the screen's edges and the other windows and never goes over one (window_layout.resize).
  ResizeHandles {
   id: resizer
   objectName: "extraResizers" + root.slot
   anchors.fill: parent
   visible: !root.fullscreen && root.win.locked === false
   space: root
   prefix: "extraResize" + root.slot
   marks: tools.running || pressed
   property rect from
   onStarted: from = Qt.rect(frame.x, frame.y, frame.width, frame.height)
   onDragged: function(dx, dy, left, top, right, bottom) {
    var W = root.width, H = root.height
    var got = extraWindows.resized(root.slot, from.x / W, from.y / H, from.width / W, from.height / H,
     (from.x + (left ? dx : 0)) / W, (from.y + (top ? dy : 0)) / H,
     (from.width + (right ? dx : 0) - (left ? dx : 0)) / W, (from.height + (bottom ? dy : 0) - (top ? dy : 0)) / H)
    frame.x = got.x * W; frame.y = got.y * H; frame.width = got.w * W; frame.height = got.h * H
   }
   onFinished: {
    if (frame.width !== from.width || frame.height !== from.height)
     extraWindows.finishResize(root.slot, frame.x / root.width, frame.y / root.height, frame.width / root.width, frame.height / root.height, root.pictureRatio, resizer.side, resizer.shift)
    frame.x = Qt.binding(function() { return root.fullscreen ? 0 : root.boxX })
    frame.y = Qt.binding(function() { return root.fullscreen ? 0 : root.boxY })
    frame.width = Qt.binding(function() { return root.fullscreen ? root.width : root.boxW })
    frame.height = Qt.binding(function() { return root.fullscreen ? root.height : root.boxH })
   }
  }

  Rectangle { // which source this is: its icon and number, the same as on the side panel
   objectName: "extraWindowBadge" + root.slot
   visible: !root.shownAsMain
   anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 5
   width: badgeRow.implicitWidth + 8; height: 20; radius: 6
   color: "#b30b1420"
   Row {
    id: badgeRow
    anchors.centerIn: parent
    spacing: 3
    SidebarIcon {
     width: 14; height: 14
     kind: root.isMap ? root.win.streamKind : "main"  // every video: the camera icon (as in the sidebar)
     color: root.fg
    }
    PlainText { visible: (root.win.number || 0) > 0; text: root.win.number || ""; color: root.fg; font.pixelSize: 11; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
    Button { // fit or fill: one button by the number (owner, 2026-12-02), under the mouse like the others
     objectName: "extraFit" + root.slot
     readonly property bool fill: (root.win.display || {}).fill === true
     visible: !root.isMap && tools.running
     width: 22; height: 16; padding: 0; font.pixelSize: 11
     anchors.verticalCenter: parent.verticalCenter
     text: fill ? "▣" : "▭"
     background: Rectangle { radius: 4; color: parent.hovered ? "#e040566e" : "#cc132235"; border.color: "#5f7f9e" }
     onClicked: extraWindows.setDisplay(root.win.streamId || "", "fill", !fill)
     HoverHint { text: parent.fill ? "Заповнено без чорних смуг. Натисніть — вписати весь кадр." : "Вписано весь кадр. Натисніть — заповнити вікно без чорних смуг." }
    }
   }
  }
  Row { // small buttons: only while the mouse is over the window, on a video and on a map alike
   objectName: "extraWindowTools" + root.slot
   visible: tools.running
   anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 4
   spacing: 3
   component Tool: Button {
    width: 28; height: 24; padding: 0; font.pixelSize: 13
    background: Rectangle { radius: 5; color: parent.hovered ? "#e040566e" : "#cc132235"; border.color: "#5f7f9e" }
   }
   Tool { objectName: "extraLock" + root.slot; visible: !root.fullscreen
    readonly property bool locked: root.win.locked !== false
    contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 15; height: 15; kind: parent.parent.locked ? "lock" : "lock-open"; color: parent.parent.locked ? root.fg : root.amber } }
    onClicked: extraWindows.setLocked(root.slot, !locked)
    HoverHint { text: parent.locked ? "Розмір замкнено. Натисніть, щоб змінювати його за краї й кути." : "Розмір можна змінювати за краї й кути. Натисніть, щоб замкнути." } }
   Tool { objectName: "extraSwap" + root.slot; visible: !root.fullscreen; text: "⇄"; onClicked: root.swapRequested(root.slot); HoverHint { text: "Поміняти з основним відео (Tab)." } }
   Tool { objectName: "extraFullscreen" + root.slot; text: "⤢"; onClicked: extraWindows.setFullscreen(root.slot, !root.fullscreen); HoverHint { text: root.fullscreen ? "Повернути у вікно (Esc)." : "На весь екран." } }
   // A separate Windows window, also with one display (owner, 2026-12-02): move it anywhere, any size.
   Tool { objectName: "extraDetach" + root.slot; visible: !root.fullscreen; text: "⧉"; onClicked: extraWindows.setDetached(root.slot, true); HoverHint { text: "Відкрити в окремому вікні Windows: його можна перенести куди завгодно, зокрема на інший дисплей." } }
   Tool { objectName: "extraOsd" + root.slot; width: 40; visible: !root.isMap && station.osdSourceMode !== "video"; text: "OSD"; checkable: true; checked: (root.win.display || {}).osd === true
    onClicked: extraWindows.setDisplay(root.win.streamId || "", "osd", !((root.win.display || {}).osd === true)); HoverHint { text: (root.win.display || {}).osd === true ? "Сховати OSD у цьому вікні." : "Показати OSD у цьому вікні." } }
   Tool { objectName: "extraClose" + root.slot; text: "✕"; onClicked: extraWindows.close(root.slot); HoverHint { text: "Закрити. Потік стане на паузу і не витрачатиме бітрейт." } }
  }
 }

 Window {
  id: detachedWindow
  visible: root.detached && root.win.open === true
  width: 960; height: 540
  minimumWidth: 240; minimumHeight: 135
  title: (root.win.number ? root.win.number + " · " : "") + (root.win.name || (root.isMap ? "Мапа" : "Відео")) + " · FPV Uhyliant"
  color: "black"
  // Closing the Windows window (✕) puts the picture back into the flight screen.
  onClosing: extraWindows.setDetached(root.slot, false)
  HoverHandler { id: detachedHover }
  VideoOutput {
   id: detachedOut; anchors.fill: parent
   fillMode: (root.win.display || {}).fill ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
   layer.enabled: root.picture.antifog === true || root.pcPicture || detachedZoom.zoomed || (station.videoSharpen === true && !root.isMap)
   layer.textureSize: detachedZoom.layerSize
   layer.smooth: true
   layer.effect: PictureEffect { settings: root.picture; zoom: detachedZoom.rect; sourceSize: detachedZoom.layerSize }
   VideoZoom {
    id: detachedZoom; visible: !root.isMap
   }
  }
  WhyText {
   objectName: "extraDetachedWhy" + root.slot
   anchors.centerIn: parent; width: Math.min(implicitWidth, parent.width - 24); z: 2
   // The same words as in the small window: a black window on the second monitor must say why.
   visible: !root.isMap && (root.whyShown !== "" || !root.playing)
   text: root.whyShown !== "" ? root.whyShown : "немає сигналу · відновлюю"
  }
  Rectangle { anchors.fill: parent; z: 1; visible: root.frozen; color: "#a0000000" }
  LandingAreaMarker {
   objectName: "extraDetachedLandingMarker" + root.slot
   anchors.fill: parent
   active: !root.isMap && root.win.open === true && root.whyShown === ""
   prediction: typeof landingZoneRuntime !== "undefined" && landingZoneRuntime ? landingZoneRuntime.prediction : ({})
   heading: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? Number(telemetryRuntime.fields.heading) : NaN
   scaleFactor: 1.2
  }
  // The same icons and buttons as the small window on the flight screen (owner, 2026-12-02), under the
  // mouse and hidden after 6 s of a still mouse.
  OsdOverlay {
   objectName: "extraDetachedOsd" + root.slot
   visible: !root.isMap && (root.win.display || {}).osd === true && station.osdSourceMode !== "video"
   anchors.fill: parent; anchors.margins: 12
   z: 3
   source: station.osdSourceMode; fontColor: station.osdFontColor; osdStyle: station.osdStyle || "classic"; outline: station.osdOutline || station.osdFontColor === "auto"
   thresholds: station.alertThresholds
   fcActive: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.active : false
  fcFrame: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.frame : 0
  fcScreen: typeof fcOsd !== "undefined" && fcOsd ? fcOsd : null
   fcColumns: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.columns : 30
   fcRows: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.rows : 16
   fcLook: station.osdFcLook
   videoItem: detachedOut
   positions: station.osdElements; enabledElements: station.osdEnabledElements; corner: station.osdPosition
   marks: station.osdMarks
   opacityValue: station.osdOpacity
   scaleFactor: station.osdScale * Math.max(0.6, Math.min(1, width / 900))
   telemetry: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? telemetryRuntime.fields : ({})
   starlinkAvailable: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.available : false
   starlinkStatus: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.status : ({})
   starlinkSafety: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.safety : ({})
  }
  DetachedWindowControls {
   window: detachedWindow
   objectPrefix: "extraDetached" + root.slot
   iconKind: root.isMap ? root.win.streamKind : "main"
   number: root.win.number || 0
   showFit: !root.isMap
   fill: (root.win.display || {}).fill === true
   showOsd: !root.isMap && station.osdSourceMode !== "video"
   osdOn: (root.win.display || {}).osd === true
   fg: root.fg
   onFitToggled: extraWindows.setDisplay(root.win.streamId || "", "fill", !fill)
   onOsdToggled: extraWindows.setDisplay(root.win.streamId || "", "osd", !osdOn)
   onAttachRequested: extraWindows.setDetached(root.slot, false)
   onCloseRequested: extraWindows.close(root.slot)
  }
 }
}
