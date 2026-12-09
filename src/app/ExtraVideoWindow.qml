import QtQuick
import QtQuick.Controls
import QtQuick.Window
import QtMultimedia
import Uhyliant.Video

// One additional video window over the flight video, placed by the pilot.
// A click on the picture swaps it with the main video; dragging moves it; the corner
// handle resizes it. Small buttons appear while the mouse is over it and hide again.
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
 anchors.fill: parent
 visible: win.open === true
 // The whole window lies above the OSD; full screen covers everything but the banners.
 z: fullscreen ? 65 : baseZ

 readonly property bool fullscreen: win.fullscreen === true
 // A map window: the mouse pans and zooms the map; the window moves by its top strip.
 readonly property bool isMap: win.kind === "map"
 readonly property bool detached: win.detached === true
 // The zone window (owner, 2026-12-07): a part of the main video, cut by the station from the picture it already
 // shows (no stream, no bitrate). A right click on the main video sets its middle; the wheel here: 2…8×.
 readonly property bool isZone: win.kind === "zone"
 property var mainSink: null  // the main video's frames (Main.qml: the main player's videoSink)
 readonly property var zone: extraWindows.zone || ({})
 // The zone follows the ground the pilot right-clicked (zone_tracker.py): its middle moves with that ground; when
 // the ground is out of sight it stands on the last good spot and says so.
 readonly property var tracker: typeof zoneTracker !== "undefined" && zoneTracker ? zoneTracker : null
 readonly property bool tracked: isZone && live && tracker !== null && (tracker.following || tracker.lost)
 readonly property bool targetLost: isZone && live && tracker !== null && tracker.lost
 readonly property real zoneX: tracked ? tracker.x : Number(zone.x === undefined ? 0.5 : zone.x)
 readonly property real zoneY: tracked ? tracker.y : Number(zone.y === undefined ? 0.5 : zone.y)
 // The picture settings: the zone shows the main stream's own (brightness, contrast...).
 readonly property var picture: isZone ? (extraWindows.mainDisplay || ({})) : (win.display || ({}))
 readonly property real boxX: (win.x || 0) * width
 readonly property real boxY: (win.y || 0) * height
 readonly property real boxW: (win.w || 0.3) * width
 readonly property real boxH: boxW * 9 / 16
 // A camera's stream goes through the station's own low-delay player. Setting up the flight screen there is no
 // stream: the window shows a still picture (setup-field.jpg, the thermal look for a thermal stream).
 readonly property bool live: !extraWindows.demo
 readonly property bool playing: isZone ? true : (live ? livePlayer.playbackState === MediaPlayer.PlayingState : true)
 // Where the main video goes when it changes places with this window.
 // The window's place as it is on screen now, also while it is being dragged or resized: what is
 // inside it (the map, the video, the main video swapped in) moves together with its frame.
 readonly property rect windowRect: Qt.rect(frame.x, frame.y, frame.width, frame.height)
 // The zone: the main video's own frames, into this window's output (here or in its own Windows window).
 FrameMirror {
  source: root.mainSink
  target: root.detached ? detachedOut : out
  active: root.isZone && root.live && root.win.open === true
  // its cut moves with the place found in this very frame (owner, 2026-12-08: no shaking while the drone sways)
  onMirrored: (startTime) => { if (root.tracker !== null) root.tracker.showFrame(startTime) }
 }
 // Where the zone's middle lies in each output, and its zoom: the shown part follows them.
 function aimZone() {
  if (!isZone) return
  var targets = [outZoom, detachedZoom, setupZoom]
  for (var i = 0; i < targets.length; i++) {
   var z = targets[i]
   var p = z.frameToItem(zoneX, zoneY)
   if (Math.abs(z.targetFactor - Number(zone.f || 3)) > 0.001 && !z.animating) { z.targetFactor = Number(zone.f || 3); z.jump() }
   z.focusOn(p.x, p.y)
  }
  publishZone()
 }
 // The part of the main video's frame this window shows, for the corner marks on the main video and the small
 // overview: taken from the very zoom that cuts the picture here, so they never lag behind it.
 readonly property Item zoneZoom: detached ? detachedZoom : (live ? outZoom : setupZoom)
 function publishZone() {
  if (!isZone || tracker === null) return
  if (win.open !== true) { tracker.clearShown(); return }
  var z = zoneZoom, f = Math.max(z.factor, 1)
  var a = z.itemToFrame(z.rx, z.ry), b = z.itemToFrame(z.rx + 1 / f, z.ry + 1 / f)
  tracker.setShown(a.x, a.y, b.x - a.x, b.y - a.y)
 }
 Connections { target: root.isZone ? root.zoneZoom : null; ignoreUnknownSignals: true; function onRectChanged() { root.publishZone() } }
 onVisibleChanged: publishZone()
 Component.onDestruction: if (isZone && tracker !== null) tracker.clearShown()
 onZoneChanged: aimZone()
 onZoneXChanged: aimZone()
 onZoneYChanged: aimZone()
 // A window is reused for whatever opens in its place (owner, 2.0.64: the map opened where the zone had been showed
 // the zone's last frame zoomed 8× over the map): a new kind starts from 1× (the zone then aims its own zoom).
 onIsZoneChanged: { outZoom.reset(); detachedZoom.reset(); setupZoom.reset(); aimZone() }
 // A window opens: a stream's remembered zoom (restoreSession), else 1×.
 readonly property bool opened: win.open === true
 onOpenedChanged: if (opened && !isZone && !isMap) { if (win.zoom) outZoom.showView(win.zoom); else outZoom.reset() }
 LowLatencyPlayer {
  id: livePlayer
  source: root.live ? (root.win.url || "") : ""
  videoOutput: out
  onSourceChanged: if (source.toString() !== "") play(); else stop()
  onPlayingChanged: if (playing) { retry.stop(); extraWindows.markPlaying(root.slot) }
  onTransportChanged: extraWindows.reportTransport(root.slot, transport)
  onErrorOccurred: function(error, errorString) { extraWindows.playbackError(root.slot, errorString); retry.restart() }
 }
 // Frames shown each second, for this stream's row on the flight bar.
 property int frames: 0
 Connections { target: out.videoSink; ignoreUnknownSignals: true; function onVideoFrameChanged() { root.frames++ } }
 Timer { interval: 1000; repeat: true; running: root.win.open === true && !root.isMap && !root.isZone; onTriggered: { extraWindows.reportFps(root.slot, root.frames); root.frames = 0 } }
 Timer {
  id: retry
  interval: 1500
  onTriggered: if (root.win.open && extraWindows.reconnect(root.slot)) { livePlayer.stop(); livePlayer.play() } else if (root.win.open) restart()
 }
 // Moving the picture to another display: the player is re-opened there once.
 onDetachedChanged: { livePlayer.stop(); livePlayer.videoOutput = detached ? detachedOut : out; if (root.live && root.win.url) livePlayer.play(); aimZone() }

 Rectangle { // backdrop behind the small picture
  visible: !root.detached && !root.fullscreen && !root.shownAsMain
  x: frame.x; y: frame.y; width: frame.width; height: frame.height
  radius: 8; color: "black"; z: root.baseZ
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
  parent: root.detached ? detachedWindow.contentItem : (root.shownAsMain && !root.fullscreen ? root.parent : root)
  readonly property bool big: root.fullscreen || root.shownAsMain
  x: root.detached || big ? 0 : frame.x
  y: root.detached || big ? 0 : frame.y
  width: root.detached ? detachedWindow.width : (big ? root.width : frame.width)
  height: root.detached ? detachedWindow.height : (big ? root.height : frame.height)
  z: root.fullscreen ? 60 : (root.shownAsMain ? 1 : root.baseZ + 1)
  // The map's own buttons too show only under the mouse, like the window's (or while its points are open).
  sourceComponent: Component { FlightMap { controlsShown: tools.running || (root.detached && detachedHover.hovered) } }
 }
 VideoOutput {
  id: out
  // On the big screen the stream lies over the black background and under the OSD (z 2).
  parent: root.shownAsMain && !root.fullscreen ? root.parent : root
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
  fillMode: (root.win.display || {}).fill && !root.isZone ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
  layer.enabled: root.picture.adjusted === true || outZoom.zoomed || (station.videoSharpen === true && !root.isMap)
  layer.textureSize: outZoom.layerSize
  layer.smooth: true
  layer.effect: PictureEffect { settings: root.picture; zoom: outZoom.rect; sourceSize: outZoom.layerSize }
  clip: true
  onContentRectChanged: root.aimZone()
  // The mouse wheel zooms this window's picture, towards the cursor (owner, 2026-12-03); the zone's around its middle.
  VideoZoom {
   id: outZoom; objectName: "extraVideoZoom" + root.slot; visible: !root.isMap
   centred: root.isZone; minFactor: root.isZone ? 2 : 1
   onWheeled: if (root.isZone) extraWindows.setZoneFactor(targetFactor)
   // A stream's zoom is remembered with the session (owner, 2026-12-08) and comes back with the window.
   onTargetFactorChanged: zoomSave.restart()
   onRxChanged: zoomSave.restart()
   onRyChanged: zoomSave.restart()
   Timer { id: zoomSave; interval: 500; onTriggered: if (root.win.open === true && !root.isZone && !root.isMap) extraWindows.setWindowZoom(root.slot, outZoom.targetFactor, outZoom.rx, outZoom.ry) }
  }
 }
 // The followed ground is out of sight: the zone stands still (a new right click aims anew).
 Rectangle {
  objectName: "extraZoneLost" + root.slot
  parent: out.parent
  visible: root.targetLost && !root.detached && root.win.open === true
  x: out.x + 6; y: out.y + out.height - height - 6; z: out.z + 1
  width: zoneLostText.implicitWidth + 12; height: zoneLostText.implicitHeight + 6; radius: 4
  color: "#cc000000"; border.color: "#f5a524"
  Text { id: zoneLostText; anchors.centerIn: parent; text: "ціль втрачено"; color: "#f5a524"; font.pixelSize: 11; font.bold: true }
  HoverHint { text: "Зона не бачить місцевість, за якою стежила: стоїть на останньому місці. Правий клік на відео — нова ціль." }
 }
 // Full screen: a small overview of the whole frame in a corner with the zone's part on it (owner, 2026-12-07).
 Rectangle {
  id: zoneOverview
  objectName: "zoneOverview" + root.slot
  visible: root.isZone && root.fullscreen && !root.detached && root.win.open === true
  width: Math.round(Math.min(root.width * 0.22, 360)); height: Math.round(width * 9 / 16)
  anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.rightMargin: 16; anchors.bottomMargin: 64
  z: 61.8; color: "black"; border.color: "#99ffffff"; border.width: 1
  // Where the frame lies in the overview (fit): from the video output, or the still photo of the setup screen.
  readonly property rect box: root.live ? overviewOut.contentRect
                                        : Qt.rect(overviewPhoto.x + (overviewPhoto.width - overviewPhoto.paintedWidth) / 2,
                                                  overviewPhoto.y + (overviewPhoto.height - overviewPhoto.paintedHeight) / 2,
                                                  overviewPhoto.paintedWidth, overviewPhoto.paintedHeight)
  VideoOutput { id: overviewOut; anchors.fill: parent; anchors.margins: 1; visible: root.live; fillMode: VideoOutput.PreserveAspectFit }
  FrameMirror { source: root.mainSink; target: overviewOut; active: zoneOverview.visible && root.live }
  Image { id: overviewPhoto; anchors.fill: parent; anchors.margins: 1; visible: !root.live; source: visible ? "setup-field.jpg" : ""; fillMode: Image.PreserveAspectFit; asynchronous: true }
  Rectangle {
   objectName: "zoneOverviewRect" + root.slot
   readonly property var s: root.tracker ? root.tracker.shown : ({})
   visible: s.valid === true && zoneOverview.box.width > 0
   x: 1 + zoneOverview.box.x + s.x * zoneOverview.box.width; y: 1 + zoneOverview.box.y + s.y * zoneOverview.box.height
   width: Math.max(4, s.w * zoneOverview.box.width); height: Math.max(4, s.h * zoneOverview.box.height)
   color: "transparent"; border.width: 2; border.color: root.targetLost ? root.amber : "#9cf0b4"
  }
 }
 Image { // setting up the flight screen: the still picture in place of the stream
  objectName: "extraSetupPicture" + root.slot
  parent: out.parent
  visible: extraWindows.demo && !root.isMap && !root.detached && root.win.open === true
  x: out.x; y: out.y; width: out.width; height: out.height; z: out.z
  source: visible ? (root.win.streamKind === "thermal" ? "setup-field-thermal.jpg" : "setup-field.jpg") : ""
  asynchronous: true
  fillMode: (root.win.display || {}).fill && !root.isZone ? Image.PreserveAspectCrop : Image.PreserveAspectFit
  layer.enabled: visible && (root.picture.adjusted === true || root.isZone)
  layer.textureSize: setupZoom.layerSize
  layer.smooth: true
  layer.effect: PictureEffect { settings: root.picture; zoom: setupZoom.rect; sourceSize: setupZoom.layerSize }
  onPaintedWidthChanged: root.aimZone()
  onPaintedHeightChanged: root.aimZone()
  VideoZoom {
   id: setupZoom; visible: root.isZone; enabled: root.isZone
   centred: true; minFactor: 2
   onWheeled: extraWindows.setZoneFactor(targetFactor)
  }
 }
 Text {
  visible: !root.isMap && !root.isZone && !root.playing && !root.detached
  x: root.fullscreen || root.shownAsMain ? (root.width - width) / 2 : frame.x + (frame.width - width) / 2
  y: root.fullscreen || root.shownAsMain ? (root.height - height) / 2 : frame.y + (frame.height - height) / 2
  z: root.fullscreen ? 61 : root.baseZ + 2
  text: "немає сигналу · відновлюю"
  color: root.fg; font.bold: true
 }

 // The probable landing ring over this stream (never over the map).
 LandingAreaMarker {
  objectName: "extraLandingMarker" + root.slot
  visible: !root.isMap && !root.isZone && !root.detached && root.win.open === true
  x: root.fullscreen || root.shownAsMain ? 0 : frame.x
  y: root.fullscreen || root.shownAsMain ? 0 : frame.y
  width: root.fullscreen || root.shownAsMain ? root.width : frame.width
  height: root.fullscreen || root.shownAsMain ? root.height : frame.height
  z: root.fullscreen ? 61.6 : root.baseZ + 2.6
  active: !root.isMap && root.win.open === true && root.playing
  prediction: typeof landingZoneRuntime !== "undefined" && landingZoneRuntime ? landingZoneRuntime.prediction : ({})
  heading: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? Number(telemetryRuntime.fields.heading) : NaN
  scaleFactor: Math.max(0.6, Math.min(1.2, width / 900))
 }

 // The OSD in this window, when the pilot turned it on here (same look as on the main video).
 OsdOverlay {
  objectName: "extraOsd" + root.slot + "Overlay"
  visible: !root.isMap && !root.isZone && !root.detached && (root.win.display || {}).osd === true && station.osdSourceMode !== "video"
  x: (root.fullscreen || root.shownAsMain ? 0 : frame.x) + 6
  y: (root.fullscreen || root.shownAsMain ? 0 : frame.y) + 6
  width: (root.fullscreen || root.shownAsMain ? root.width : frame.width) - 12
  height: (root.fullscreen || root.shownAsMain ? root.height : frame.height) - 12
  z: root.fullscreen ? 61.5 : root.baseZ + 2.5
  source: station.osdSourceMode; fontColor: station.osdFontColor; outline: station.osdOutline || station.osdFontColor === "auto"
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
  radius: root.fullscreen ? 0 : 8
  border.width: root.fullscreen ? 0 : 2
  border.color: root.isMap || root.playing || root.shownAsMain ? root.green : root.amber

  // The buttons show while the mouse is over the window and hide the moment it leaves (owner,
  // 2026-12-02). A mouse resting still on the window hides them after 6 s, a move brings them back
  // (this also covers Qt keeping "hovered" on after the mouse has gone).
  HoverHandler { id: hover; onPointChanged: if (hovered) tools.restart(); onHoveredChanged: if (hovered) tools.restart(); else tools.stop() }
  Timer { id: tools; interval: 6000 }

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
   onReleased: { if (!frame.moved) { if (!root.isZone) root.swapRequested(root.slot) } else frame.endMove() }
  }

  Rectangle { // the map window's handle: a strip along the top, only under the mouse (owner, 2026-12-02)
   objectName: "extraWindowHandle" + root.slot
   visible: root.isMap && !root.shownAsMain && !root.fullscreen && (tools.running || handleArea.pressed)
   anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
   height: 22; radius: 8
   color: "#cc0b1420"
   Text { anchors.left: parent.left; anchors.leftMargin: 30; anchors.verticalCenter: parent.verticalCenter; text: "✥ Мапа"; color: root.fg; font.pixelSize: 11 }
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

  Rectangle { // resize handle in the corner
   objectName: "extraWindowResize" + root.slot
   // Only under the mouse, on a map too (owner, 2026-12-02).
   visible: !root.fullscreen && tools.running
   width: 18; height: 18; radius: 4
   anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 2
   color: "#cc22364b"; border.color: "#7897b5"
   Text { anchors.centerIn: parent; text: "◣"; color: root.fg; font.pixelSize: 11 }
   MouseArea {
    // Bottom-left corner: the window grows to the left and down, its top-right corner stays.
    anchors.fill: parent
    cursorShape: Qt.SizeBDiagCursor
    preventStealing: true
    property real startW
    property real startX
    property real rightEdge
    property real limit
    onPressed: function(mouse) {
     startW = root.boxW; startX = mapToItem(root, mouse.x, mouse.y).x; rightEdge = root.boxX + root.boxW
     limit = extraWindows.maxWidth(root.slot, rightEdge / root.width, root.boxY / root.height) * root.width
    }
    onPositionChanged: function(mouse) {
     // Never past a neighbour or the area's edge (the station knows where the others stand).
     var w = Math.max(Math.min(root.width * 0.12, limit), Math.min(limit, startW - (mapToItem(root, mouse.x, mouse.y).x - startX)))
     frame.width = w; frame.height = w * 9 / 16; frame.x = rightEdge - w
    }
    onReleased: {
     extraWindows.place(root.slot, frame.x / root.width, root.boxY / root.height, frame.width / root.width)
     frame.x = Qt.binding(function() { return root.fullscreen ? 0 : root.boxX })
     frame.width = Qt.binding(function() { return root.fullscreen ? root.width : root.boxW })
     frame.height = Qt.binding(function() { return root.fullscreen ? root.height : root.boxH })
    }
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
     kind: root.isMap || root.isZone ? root.win.streamKind : "main"  // every video: the camera icon (as in the sidebar)
     color: root.fg
    }
    Text { visible: root.isZone; text: "Зона " + (Math.round(Number(root.zone.f || 3) * 10) / 10).toString().replace(".", ",") + "×"; color: root.fg; font.pixelSize: 11; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
    Text { visible: (root.win.number || 0) > 0; text: root.win.number || ""; color: root.fg; font.pixelSize: 11; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
    Button { // fit or fill: one button by the number (owner, 2026-12-02), under the mouse like the others
     objectName: "extraFit" + root.slot
     readonly property bool fill: (root.win.display || {}).fill === true
     visible: !root.isMap && !root.isZone && tools.running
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
   Tool { objectName: "extraSwap" + root.slot; visible: !root.fullscreen && !root.isZone; text: "⇄"; onClicked: root.swapRequested(root.slot); HoverHint { text: "Поміняти з основним відео (Tab)." } }
   Tool { objectName: "extraFullscreen" + root.slot; text: "⤢"; onClicked: extraWindows.setFullscreen(root.slot, !root.fullscreen); HoverHint { text: root.fullscreen ? "Повернути у вікно (Esc)." : "На весь екран." } }
   // A separate Windows window, also with one display (owner, 2026-12-02): move it anywhere, any size.
   Tool { objectName: "extraDetach" + root.slot; visible: !root.fullscreen; text: "⧉"; onClicked: extraWindows.setDetached(root.slot, true); HoverHint { text: "Відкрити в окремому вікні Windows: його можна перенести куди завгодно, зокрема на інший дисплей." } }
   Tool { objectName: "extraOsd" + root.slot; width: 40; visible: !root.isMap && !root.isZone && station.osdSourceMode !== "video"; text: "OSD"; checkable: true; checked: (root.win.display || {}).osd === true
    onClicked: extraWindows.setDisplay(root.win.streamId || "", "osd", !((root.win.display || {}).osd === true)); HoverHint { text: (root.win.display || {}).osd === true ? "Сховати OSD у цьому вікні." : "Показати OSD у цьому вікні." } }
   Tool { objectName: "extraClose" + root.slot; text: "✕"; onClicked: extraWindows.close(root.slot); HoverHint { text: root.isZone ? "Закрити зону. Правий клік на відео відкриє її знову." : "Закрити. Потік стане на паузу і не витрачатиме бітрейт." } }
  }
 }

 Window {
  id: detachedWindow
  visible: root.detached && root.win.open === true
  width: 960; height: 540
  minimumWidth: 240; minimumHeight: 135
  title: (root.win.number ? root.win.number + " · " : "") + (root.win.name || (root.isMap ? "Мапа" : "Відео")) + (root.isZone ? " " + (Math.round(Number(root.zone.f || 3) * 10) / 10).toString().replace(".", ",") + "×" : "") + " · FPV Uhyliant"
  color: "black"
  // Closing the Windows window (✕) puts the picture back into the flight screen.
  onClosing: extraWindows.setDetached(root.slot, false)
  HoverHandler { id: detachedHover }
  VideoOutput {
   id: detachedOut; anchors.fill: parent
   fillMode: (root.win.display || {}).fill && !root.isZone ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
   layer.enabled: root.picture.adjusted === true || detachedZoom.zoomed || (station.videoSharpen === true && !root.isMap)
   layer.textureSize: detachedZoom.layerSize
   layer.smooth: true
   layer.effect: PictureEffect { settings: root.picture; zoom: detachedZoom.rect; sourceSize: detachedZoom.layerSize }
   onContentRectChanged: root.aimZone()
   VideoZoom {
    id: detachedZoom; visible: !root.isMap
    centred: root.isZone; minFactor: root.isZone ? 2 : 1
    onWheeled: if (root.isZone) extraWindows.setZoneFactor(targetFactor)
   }
  }
  // The followed ground is out of sight: the zone stands still (a new right click aims anew).
  Rectangle {
   objectName: "extraDetachedZoneLost" + root.slot
   visible: root.targetLost
   x: detachedOut.x + 6; y: detachedOut.y + detachedOut.height - height - 6; z: detachedOut.z + 1
   width: detachedZoneLostText.implicitWidth + 12; height: detachedZoneLostText.implicitHeight + 6; radius: 4
   color: "#cc000000"; border.color: "#f5a524"
   Text { id: detachedZoneLostText; anchors.centerIn: parent; text: "ціль втрачено"; color: "#f5a524"; font.pixelSize: 11; font.bold: true }
   HoverHint { text: "Зона не бачить місцевість, за якою стежила: стоїть на останньому місці. Правий клік на відео — нова ціль." }
  }
  LandingAreaMarker {
   objectName: "extraDetachedLandingMarker" + root.slot
   anchors.fill: parent
   visible: !root.isZone
   active: !root.isMap && !root.isZone && root.win.open === true
   prediction: typeof landingZoneRuntime !== "undefined" && landingZoneRuntime ? landingZoneRuntime.prediction : ({})
   heading: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? Number(telemetryRuntime.fields.heading) : NaN
   scaleFactor: 1.2
  }
  // The same icons and buttons as the small window on the flight screen (owner, 2026-12-02), under the
  // mouse and hidden after 6 s of a still mouse.
  OsdOverlay {
   objectName: "extraDetachedOsd" + root.slot
   visible: !root.isMap && !root.isZone && (root.win.display || {}).osd === true && station.osdSourceMode !== "video"
   anchors.fill: parent; anchors.margins: 12
   z: 3
   source: station.osdSourceMode; fontColor: station.osdFontColor; outline: station.osdOutline || station.osdFontColor === "auto"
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
   iconKind: root.isMap || root.isZone ? root.win.streamKind : "main"
   number: root.win.number || 0
   showFit: !root.isMap && !root.isZone
   fill: (root.win.display || {}).fill === true
   showOsd: !root.isMap && !root.isZone && station.osdSourceMode !== "video"
   osdOn: (root.win.display || {}).osd === true
   fg: root.fg
   onFitToggled: extraWindows.setDisplay(root.win.streamId || "", "fill", !fill)
   onOsdToggled: extraWindows.setDisplay(root.win.streamId || "", "osd", !osdOn)
   onAttachRequested: extraWindows.setDetached(root.slot, false)
   onCloseRequested: extraWindows.close(root.slot)
  }
 }
}
