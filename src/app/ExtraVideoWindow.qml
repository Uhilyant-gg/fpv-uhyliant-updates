import QtQuick
import QtQuick.Controls
import QtQuick.Window
import QtMultimedia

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
 readonly property real boxX: (win.x || 0) * width
 readonly property real boxY: (win.y || 0) * height
 readonly property real boxW: (win.w || 0.3) * width
 readonly property real boxH: boxW * 9 / 16
 readonly property bool playing: player.playbackState === MediaPlayer.PlayingState
 // Where the main video goes when it changes places with this window.
 // The window's place as it is on screen now, also while it is being dragged or resized: what is
 // inside it (the map, the video, the main video swapped in) moves together with its frame.
 readonly property rect windowRect: Qt.rect(frame.x, frame.y, frame.width, frame.height)
 // This window lies over (or under) another open window of the flight screen.
 readonly property bool overOther: {
  if (fullscreen || detached || width <= 0 || height <= 0) return false
  var list = extraWindows.windows || []
  var aspect = width / height
  var ax = win.x || 0, ay = win.y || 0, aw = win.w || 0.3, ah = aw * 9 / 16 * aspect
  for (var i = 0; i < list.length; i++) {
   var o = list[i] || {}
   if (i === slot || o.open !== true || o.detached === true || o.fullscreen === true) continue
   var bx = o.x || 0, by = o.y || 0, bw = o.w || 0.3, bh = bw * 9 / 16 * aspect
   if (ax < bx + bw && bx < ax + aw && ay < by + bh && by < ay + ah) return true
  }
  return false
 }

 MediaPlayer {
  id: player
  source: root.win.url || ""
  // A teaching stream of the set-up is a file: it plays round and round.
  loops: String(root.win.url || "").indexOf("file:") === 0 ? MediaPlayer.Infinite : 1
  videoOutput: out
  onSourceChanged: if (source.toString() !== "") play(); else stop()
  onPlayingChanged: if (playing) { retry.stop(); extraWindows.markPlaying(root.slot) }
  onMediaStatusChanged: if (mediaStatus === MediaPlayer.BufferedMedia) root.demoSync()
  onErrorOccurred: function(error, errorString) { extraWindows.playbackError(root.slot, errorString); retry.restart() }
 }
 // Frames shown each second, for this stream's row on the flight bar.
 property int frames: 0
 Connections { target: out.videoSink; ignoreUnknownSignals: true; function onVideoFrameChanged() { root.frames++ } }
 Timer { interval: 1000; repeat: true; running: root.win.open === true && !root.isMap; onTriggered: { extraWindows.reportFps(root.slot, root.frames); root.frames = 0 } }
 // A teaching stream keeps to the same moment of the flight as the others (three cameras, one drone).
 // «Польотний екран з симуляцією»: the teaching stream misbehaves like the simulated link.
 readonly property var simEffect: extraWindows.demo && typeof setupSim !== "undefined" && setupSim
                                  ? Object.assign({}, setupSim.videoEffect, {soft: (setupSim.videoEffect.softs || {})[String(win.channel)] || 0}) : ({})
 readonly property bool simHold: extraWindows.demo && typeof setupSim !== "undefined" && setupSim !== null && (setupSim.paused || simEffect.frozen === true)
 onSimHoldChanged: if (root.win.url) { if (simHold) player.pause(); else { player.play(); root.demoSync() } }
 Timer { // lost packets: the picture sticks for a moment now and then
  interval: 400 + Math.random() * 700; repeat: true
  running: root.simEffect.stutter === true && !root.simHold && root.win.open === true
  onTriggered: { interval = 400 + Math.random() * 700; player.pause(); simResume.restart() }
 }
 Timer { id: simResume; interval: 160; onTriggered: if (!root.simHold && root.win.url) player.play() }
 function demoSync() {
  if ((typeof setupSim !== "undefined" && setupSim && setupSim.paused) || !extraWindows.demo || extraWindows.demoClock <= 0 || player.duration <= 0) return
  var want = (Date.now() - extraWindows.demoClock) % player.duration
  var off = Math.abs(player.position - want)
  if (off > 400 && off < player.duration - 400) player.position = want
 }
 Timer { interval: 3000; repeat: true; running: extraWindows.demo && root.playing; onTriggered: root.demoSync() }
 Timer {
  id: retry
  interval: 1500
  onTriggered: if (root.win.open && extraWindows.reconnect(root.slot)) { player.stop(); player.play() } else if (root.win.open) restart()
 }
 // Moving the picture to another display: the player is re-opened there once.
 onDetachedChanged: { player.stop(); player.videoOutput = detached ? detachedOut : out; if (root.win.url) player.play() }

 Rectangle { // backdrop behind the small picture
  visible: !root.detached && !root.fullscreen && !root.shownAsMain
  x: frame.x; y: frame.y; width: frame.width; height: frame.height
  radius: 8; color: "black"; z: root.baseZ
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
  visible: !root.detached
  x: big ? 0 : frame.x
  y: big ? 0 : frame.y
  width: big ? root.width : frame.width
  height: big ? root.height : frame.height
  z: root.fullscreen ? 60 : (root.shownAsMain ? 1 : root.baseZ + 1)
  // How the pilot wants this stream shown: fit or fill (the button by the number), and its picture
  // settings (brightness, contrast...: the stream's ⚙), drawn on the graphics card.
  fillMode: (root.win.display || {}).fill ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
  layer.enabled: (root.win.display || {}).adjusted === true || Number(root.simEffect.blocks) > 0 || Number(root.simEffect.noise) > 0 || Number(root.simEffect.soft) > 0
  layer.effect: PictureEffect { settings: root.win.display || ({}); signal: root.simEffect }
  clip: true
 }
 Rectangle { // the simulated link is lost: the window goes black
  visible: root.simEffect.lost === true && !root.isMap && !root.detached && root.win.open === true
  x: root.fullscreen || root.shownAsMain ? 0 : frame.x
  y: root.fullscreen || root.shownAsMain ? 0 : frame.y
  width: root.fullscreen || root.shownAsMain ? root.width : frame.width
  height: root.fullscreen || root.shownAsMain ? root.height : frame.height
  z: root.fullscreen ? 61 : root.baseZ + 2
  color: "black"
  Text { anchors.centerIn: parent; text: "немає сигналу · відновлюю"; color: root.fg; font.bold: true }
 }
 Text {
  visible: !root.isMap && !root.playing && !root.detached
  x: root.fullscreen || root.shownAsMain ? (root.width - width) / 2 : frame.x + (frame.width - width) / 2
  y: root.fullscreen || root.shownAsMain ? (root.height - height) / 2 : frame.y + (frame.height - height) / 2
  z: root.fullscreen ? 61 : root.baseZ + 2
  text: "немає сигналу · відновлюю"
  color: root.fg; font.bold: true
 }

 // The probable landing ring over this stream (never over the map).
 LandingAreaMarker {
  objectName: "extraLandingMarker" + root.slot
  visible: !root.isMap && !root.detached && root.win.open === true
  x: root.fullscreen || root.shownAsMain ? 0 : frame.x
  y: root.fullscreen || root.shownAsMain ? 0 : frame.y
  width: root.fullscreen || root.shownAsMain ? root.width : frame.width
  height: root.fullscreen || root.shownAsMain ? root.height : frame.height
  z: root.fullscreen ? 61.6 : root.baseZ + 2.6
  active: !root.isMap && root.win.open === true && root.playing
  prediction: typeof landingZoneRuntime !== "undefined" && landingZoneRuntime ? landingZoneRuntime.prediction : ({})
  heading: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? Number(telemetryRuntime.telemetry.heading) : NaN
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
  source: station.osdSourceMode; fontColor: station.osdFontColor; outline: station.osdOutline || station.osdFontColor === "auto"
  thresholds: station.alertThresholds
  fcLines: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.lines : []
  fcColumns: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.columns : 30
  fcRows: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.rows : 16
  positions: station.osdElements; enabledElements: station.osdEnabledElements; corner: station.osdPosition
  marks: station.osdMarks
  opacityValue: station.osdOpacity
  scaleFactor: station.osdScale * Math.max(0.6, Math.min(1, width / 900))
  telemetry: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? telemetryRuntime.telemetry : ({})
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
   frame.x = Math.max(0, Math.min(root.width - root.boxW, startX + dx))
   frame.y = Math.max(0, Math.min(root.height - root.boxH, startY + dy))
  }
  function endMove() {
   var snap = 16
   var x = frame.x, y = frame.y
   if (x < snap) x = 0
   if (root.width - root.boxW - x < snap) x = root.width - root.boxW
   if (y < snap) y = 0
   if (root.height - root.boxH - y < snap) y = root.height - root.boxH
   extraWindows.place(root.slot, x / root.width, y / root.height, root.boxW / root.width)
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
   Text { anchors.left: parent.left; anchors.leftMargin: 30; anchors.verticalCenter: parent.verticalCenter; text: "✥ Карта"; color: root.fg; font.pixelSize: 11 }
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
    onPressed: function(mouse) { startW = root.boxW; startX = mapToItem(root, mouse.x, mouse.y).x; rightEdge = root.boxX + root.boxW }
    onPositionChanged: function(mouse) {
     var w = Math.max(root.width * 0.12, Math.min(root.width * 0.7, rightEdge, startW - (mapToItem(root, mouse.x, mouse.y).x - startX)))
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
     kind: root.win.streamKind === "map" ? "map" : "main"  // every video: the camera icon (as in the sidebar)
     color: root.fg
    }
    Text { visible: (root.win.number || 0) > 0; text: root.win.number || ""; color: root.fg; font.pixelSize: 11; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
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
  title: (root.win.number ? root.win.number + " · " : "") + (root.win.name || (root.isMap ? "Карта" : "Відео")) + " · FPV Uhyliant"
  color: "black"
  // Closing the Windows window (✕) puts the picture back into the flight screen.
  onClosing: extraWindows.setDetached(root.slot, false)
  HoverHandler { id: detachedHover }
  VideoOutput {
   id: detachedOut; anchors.fill: parent
   fillMode: (root.win.display || {}).fill ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
   layer.enabled: (root.win.display || {}).adjusted === true
   layer.effect: PictureEffect { settings: root.win.display || ({}) }
  }
  LandingAreaMarker {
   objectName: "extraDetachedLandingMarker" + root.slot
   anchors.fill: parent
   active: !root.isMap && root.win.open === true
   prediction: typeof landingZoneRuntime !== "undefined" && landingZoneRuntime ? landingZoneRuntime.prediction : ({})
   heading: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? Number(telemetryRuntime.telemetry.heading) : NaN
   scaleFactor: 1.2
  }
  // The same icons and buttons as the small window on the flight screen (owner, 2026-12-02), under the
  // mouse and hidden after 6 s of a still mouse.
  OsdOverlay {
   objectName: "extraDetachedOsd" + root.slot
   visible: !root.isMap && (root.win.display || {}).osd === true && station.osdSourceMode !== "video"
   anchors.fill: parent; anchors.margins: 12
   z: 3
   source: station.osdSourceMode; fontColor: station.osdFontColor; outline: station.osdOutline || station.osdFontColor === "auto"
   thresholds: station.alertThresholds
   fcLines: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.lines : []
   fcColumns: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.columns : 30
   fcRows: typeof fcOsd !== "undefined" && fcOsd ? fcOsd.rows : 16
   positions: station.osdElements; enabledElements: station.osdEnabledElements; corner: station.osdPosition
   marks: station.osdMarks
   opacityValue: station.osdOpacity
   scaleFactor: station.osdScale * Math.max(0.6, Math.min(1, width / 900))
   telemetry: typeof telemetryRuntime !== "undefined" && telemetryRuntime ? telemetryRuntime.telemetry : ({})
   starlinkAvailable: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.available : false
   starlinkStatus: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.status : ({})
   starlinkSafety: typeof starlinkDish !== "undefined" && starlinkDish ? starlinkDish.safety : ({})
  }
  HoverHandler { onPointChanged: if (hovered) detachedTools.restart(); onHoveredChanged: if (hovered) detachedTools.restart(); else detachedTools.stop() }
  Timer { id: detachedTools; interval: 6000 }
  Rectangle { // which source this is: its icon and number, and fit/fill, as on the small window
   objectName: "extraDetachedBadge" + root.slot
   z: 5
   anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 8
   width: detachedBadgeRow.implicitWidth + 10; height: 26; radius: 6
   color: "#b30b1420"
   Row {
    id: detachedBadgeRow
    anchors.centerIn: parent
    spacing: 4
    SidebarIcon { width: 16; height: 16; kind: root.isMap ? "map" : "main"; color: root.fg; anchors.verticalCenter: parent.verticalCenter }
    Text { visible: (root.win.number || 0) > 0; text: root.win.number || ""; color: root.fg; font.pixelSize: 13; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
    Button {
     objectName: "extraDetachedFit" + root.slot
     readonly property bool fill: (root.win.display || {}).fill === true
     visible: !root.isMap && detachedTools.running
     width: 26; height: 20; padding: 0; font.pixelSize: 12
     anchors.verticalCenter: parent.verticalCenter
     text: fill ? "▣" : "▭"
     background: Rectangle { radius: 4; color: parent.hovered ? "#e040566e" : "#cc132235"; border.color: "#5f7f9e" }
     contentItem: Text { text: parent.text; font: parent.font; color: root.fg; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
     onClicked: extraWindows.setDisplay(root.win.streamId || "", "fill", !fill)
     HoverHint { text: parent.fill ? "Заповнено без чорних смуг. Натисніть — вписати весь кадр." : "Вписано весь кадр. Натисніть — заповнити вікно без чорних смуг." }
    }
   }
  }
  Row {
   objectName: "extraDetachedTools" + root.slot
   visible: detachedTools.running
   z: 5
   anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8
   spacing: 4
   component DTool: Button {
    width: 34; height: 28; padding: 0; font.pixelSize: 15
    background: Rectangle { radius: 6; color: parent.hovered || parent.checked ? "#e040566e" : "#cc132235"; border.color: "#5f7f9e" }
    contentItem: Text { text: parent.text; font: parent.font; color: root.fg; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   }
   DTool {
    objectName: "extraDetachedFullscreen" + root.slot
    readonly property bool full: detachedWindow.visibility === Window.FullScreen
    text: "⤢"
    onClicked: detachedWindow.visibility = full ? Window.Windowed : Window.FullScreen
    HoverHint { text: parent.full ? "Повернути у вікно (Esc)." : "На весь екран цього дисплея." }
   }
   DTool {
    objectName: "extraDetachedOsd" + root.slot + "Toggle"
    width: 44; font.pixelSize: 13
    visible: !root.isMap && station.osdSourceMode !== "video"
    text: "OSD"; checkable: true; checked: (root.win.display || {}).osd === true
    onClicked: extraWindows.setDisplay(root.win.streamId || "", "osd", !((root.win.display || {}).osd === true))
    HoverHint { text: (root.win.display || {}).osd === true ? "Сховати OSD у цьому вікні." : "Показати OSD у цьому вікні." }
   }
   DTool { // back into the flight screen
    objectName: "extraAttach" + root.slot
    text: "⧈"
    onClicked: extraWindows.setDetached(root.slot, false)
    HoverHint { text: "Повернути на польотний екран." }
   }
   DTool {
    objectName: "extraDetachedClose" + root.slot
    text: "✕"
    onClicked: { detachedWindow.visibility = Window.Windowed; extraWindows.close(root.slot) }
    HoverHint { text: "Закрити. Потік стане на паузу і не витрачатиме бітрейт." }
   }
  }
  Shortcut { sequence: "Esc"; enabled: detachedWindow.visibility === Window.FullScreen; onActivated: detachedWindow.visibility = Window.Windowed }
 }
}
