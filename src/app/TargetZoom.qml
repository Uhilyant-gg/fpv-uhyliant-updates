import QtQuick
import QtQuick.Controls
import QtQuick.Window
import QtMultimedia

// The zoom window of a captured target (owner 2026-12-16: «при виборі цілі вікно зуму не з'являється», his choice
// «Разом із захватом»: no toggle of its own). A capture (right click or the radio's switch) opens it in a corner of the
// screen, a release closes it. It shows the held target's part of the MAIN video enlarged (targetLook.zoom, ×3 by
// default; the mouse wheel over it changes it, remembered): the station crops the decoded picture on the graphics card
// (a ShaderEffectSource of the video item: the decoded frame's own pixels, no second stream, nothing asked from the
// camera). «Вести об'єкт»: it follows the tracked target (zoneTracker.shown, as TargetFrame); «Точка на екрані»: the
// fixed point. In the recording «Як на екрані» and the broadcast «Усе як на екрані» only (owner 2026-12-24).
// Where: the free corner, by itself (`auto`): never over the other windows («Камера 2 · USB» too), the OSD's tiles, the
// flight screen's panels (`obstacles`) or the target itself; flush with the area's edges and the windows next to it (no
// slit, as the other windows: owner 2026-12-17 «не прилягає до країв екрану і не магнітиться до інших вікон»). Dragged
// with the left button it sticks to the area's edges and the windows' and panels' sides already while it moves
// (targetLook.zoomSpot, window_layout.snap) and stays where it lands, never over one of them (targetLook.zoomPlace). A
// right click on it releases the target, as on the video. Its size is locked until the pilot unlocks it (the button in
// its corner, owner 2026-12-16); then every edge and corner resizes it (stuck to the area's edges and the windows'),
// remembered (targetLook.zoomW / zoomH).
// Held still (owner 2026-12-17, «тремтіння картинки в вікні зуму, потрібна стабілізація»): while the station follows
// the target (zoneTracker.zoomSteady) the window shows the frame on the screen in its own video output with that
// frame's cut (zoneTracker.zoomPose, zoom_steady: carried with the ground around the target, turned against the roll,
// to a fraction of a pixel), set together in one step; the target leaving the picture freezes the last picture, dimmed.
// Otherwise («Точка на екрані», the camera's own tracker, the setup photo) it cuts the main video item as before.
// Put it over the video item as a sibling, never inside a layered video (the layer's own zoom would cut it).
Item {
 id: root
 objectName: "targetZoom"
 Theme { id: theme }
 // The video item (a VideoOutput, or the setup screen's photo) and the area whose corners it uses.
 property Item video: null
 property Item area: parent
 // Items it must not cover (the flight bar, the side panel, the tool buttons, the additional windows…) and the OSD
 // overlay whose «osd-» tiles it keeps clear of.
 property var obstacles: []
 property Item osd: null
 // «Антитуман» / «Чіткість відео» as on the main video (extraWindows.mainDisplay); none in the tests.
 property var pictureSettings: null
 property real margin: 0  // flush with the area's edges, as the other windows (window_layout.MARGIN)
 readonly property var tracker: typeof zoneTracker !== "undefined" && zoneTracker ? zoneTracker : null
 readonly property var zoneModel: typeof cameraZone !== "undefined" && cameraZone ? cameraZone : null
 readonly property var look: typeof targetLook !== "undefined" && targetLook ? targetLook : null
 readonly property var shown: tracker ? tracker.shown : ({})
 readonly property bool held: zoneModel !== null && zoneModel.hasTarget === true
 readonly property bool lost: zoneModel !== null && zoneModel.kind === "track"
                              && ((tracker !== null && tracker.lost === true) || zoneModel.searching === true)
 // held still: the frame on the screen with its own cut (zoneTracker.zoomPose), only while the station follows it
 readonly property var pose: tracker !== null && tracker.zoomPose ? tracker.zoomPose : ({})
 readonly property bool steady: tracker !== null && tracker.zoomSteady === true && pose.valid === true
                                && zoneModel !== null && zoneModel.kind === "track"
 readonly property bool frozen: steady && pose.frozen === true
 readonly property bool outside: (zoneModel !== null && zoneModel.outside === true) || frozen
 readonly property bool active: video !== null && video.visible && area !== null && held && shown.valid === true
 visible: active && frame.width > 0
 z: 5

 // The magnification: the pilot's (remembered), shown with a short glide.
 readonly property real factorWanted: look ? look.zoom : 3
 property real factor: factorWanted
 Behavior on factor { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }

 // A video-shaped window, about a quarter of the screen's width, until the pilot gives it his own shape.
 readonly property bool ownSize: look !== null && look.zoomW > 0 && area !== null
 readonly property real baseW: ownSize ? look.zoomW * area.width : Math.round(Math.max(200, Math.min(520, (area ? area.width : 800) * 0.26)))
 readonly property real baseH: ownSize ? look.zoomH * area.height : Math.round(baseW * 9 / 16)
 readonly property bool resizing: resizer.pressed
 width: baseW
 height: baseH

 // Where the whole frame lies in the video item (fit / fill / the photo).
 readonly property rect frame: {
  var v = video
  if (!v) return Qt.rect(0, 0, 0, 0)
  if (v.contentRect !== undefined && v.contentRect.width > 0) return v.contentRect
  if (v.sourceSize !== undefined && v.sourceSize.width > 0 && v.sourceSize.height > 0) {
   var sw = v.sourceSize.width, sh = v.sourceSize.height
   var k = v.fillMode === Image.PreserveAspectCrop ? Math.max(v.width / sw, v.height / sh) : Math.min(v.width / sw, v.height / sh)
   return Qt.rect((v.width - sw * k) / 2, (v.height - sh * k) / 2, sw * k, sh * k)
  }
  return Qt.rect(0, 0, v.width, v.height)
 }
 // The target's middle in the video item's pixels (the picture as received: no wheel zoom).
 readonly property point target: {
  var f = frame
  if (!(shown.valid === true) || f.width <= 0) return Qt.point(0, 0)
  return Qt.point(f.x + (shown.x + shown.w / 2) * f.width, f.y + (shown.y + shown.h / 2) * f.height)
 }
 // The part of the video item shown enlarged: the window's size / factor around the target, kept inside the picture.
 readonly property rect crop: {
  var v = video
  if (!v) return Qt.rect(0, 0, 1, 1)
  var f = frame
  var left = Math.max(0, f.x), top = Math.max(0, f.y)
  var right = Math.min(v.width, f.x + f.width), bottom = Math.min(v.height, f.y + f.height)
  var cw = Math.min(width / Math.max(factor, 1), right - left), ch = Math.min(height / Math.max(factor, 1), bottom - top)
  var cx = Math.max(left, Math.min(right - cw, target.x - cw / 2))
  var cy = Math.max(top, Math.min(bottom - ch, target.y - ch / 2))
  return Qt.rect(cx, cy, Math.max(1, cw), Math.max(1, ch))
 }

 // --- held still ----------------------------------------------------------------------------------------------------
 // The cut's size, fractions of the frame (as `crop`, before its turn and scale): the station works out where it goes.
 readonly property real cutW: frame.width > 0 ? Math.min(1, width / Math.max(factor, 1) / frame.width) : 0
 readonly property real cutH: frame.height > 0 ? Math.min(1, height / Math.max(factor, 1) / frame.height) : 0
 function tellCut() {
  if (tracker && tracker.setZoomCut !== undefined && visible && zoneModel !== null && zoneModel.kind === "track")
   tracker.setZoomCut(cutW, cutH)
 }
 onCutWChanged: tellCut()
 onCutHChanged: tellCut()
 onVisibleChanged: tellCut()
 // The frame's own pixels; the cut in them (turned, scaled); the square around it copied from the frame (as big as
 // any turn of the cut needs, so its size changes only with the zoom), at most the window's own pixels.
 readonly property real frameW: Math.max(1, pose.frameW || 1)
 readonly property real frameH: Math.max(1, pose.frameH || 1)
 readonly property real steadyScale: pose.scale || 1
 readonly property real steadyAngle: pose.angle || 0
 readonly property real regionSide: Math.ceil(Math.sqrt(Math.pow(cutW * frameW, 2) + Math.pow(cutH * frameH, 2)) * 1.6) + 8
 readonly property rect region: {
  var w = Math.min(frameW, regionSide), h = Math.min(frameH, regionSide)
  var x = Math.max(0, Math.min(frameW - w, (pose.x || 0) * frameW - w / 2))
  var y = Math.max(0, Math.min(frameH - h, (pose.y || 0) * frameH - h / 2))
  return Qt.rect(Math.floor(x), Math.floor(y), Math.round(w), Math.round(h))
 }
 readonly property real regionK: Math.min(1, width * Screen.devicePixelRatio / Math.max(1, cutW * frameW))
 readonly property size regionPixels: Qt.size(Math.max(1, Math.round(region.width * regionK)), Math.max(1, Math.round(region.height * regionK)))
 // the cut in the region (fractions of it), before its turn: the shader turns it about its middle
 readonly property vector4d steadyZoom: {
  var r = region
  var cx = ((pose.x || 0) * frameW - r.x) / r.width, cy = ((pose.y || 0) * frameH - r.y) / r.height
  var zw = cutW * frameW * steadyScale / r.width, zh = cutH * frameH * steadyScale / r.height
  return Qt.vector4d(cx - zw / 2, cy - zh / 2, zw, zh)
 }

 // --- the corner ------------------------------------------------------------------------------------------------
 // "tl" / "tr" / "bl" / "br": where it stands now.
 property string corner: "tl"
 readonly property string chosen: look ? look.zoomCorner : "auto"
 function cornerRect(c) {
  var a = area
  if (!a) return Qt.rect(0, 0, width, height)
  var x = c === "tr" || c === "br" ? a.width - width - margin : margin
  var y = c === "bl" || c === "br" ? a.height - height - margin : margin
  return Qt.rect(x, y, width, height)
 }
 function overlap(r, x, y, w, h) {
  var ox = Math.min(r.x + r.width, x + w) - Math.max(r.x, x)
  var oy = Math.min(r.y + r.height, y + h) - Math.max(r.y, y)
  return ox > 0 && oy > 0 ? ox * oy : 0
 }
 // The corners in the order tried: top left first (opposite «Камера 2 · USB», which opens top right), then top right,
 // then the bottom ones.
 function order() {
  var first = "tl"
  var second = first === "tl" ? "tr" : "tl"
  return [first, second, first === "tl" ? "bl" : "br", first === "tl" ? "br" : "bl"]
 }
 // How bad a corner is: the target, the windows and panels and the OSD tiles it would cover.
 function score(c) {
  var r = cornerRect(c), s = 0, i
  if (video && area && shown.valid === true) {
   var t = video.mapToItem(area, target.x, target.y)
   s += 20 * overlap(r, t.x - 30, t.y - 30, 60, 60)
  }
  var obs = obstacles || []
  for (i = 0; i < obs.length; i++) {
   var o = obs[i]
   if (!o || !o.visible || o.opacity <= 0 || o.width <= 0 || o.height <= 0 || o === root) continue
   var q = o.mapToItem(area, 0, 0)
   s += overlap(r, q.x, q.y, o.width, o.height)
  }
  if (osd && osd.visible) {
   var kids = osd.children
   for (i = 0; i < kids.length; i++) {
    var k = kids[i], name = k.objectName || ""
    if (name.indexOf("osd-") !== 0 || name === "osd-horizon" || name === "osd-reticle" || !k.visible || k.width <= 0) continue
    var m = k.mapToItem(area, 0, 0)
    s += 4 * overlap(r, m.x, m.y, k.width, k.height)
   }
  }
  return s
 }
 // The obstacles that take room (the windows' frames, the panels) as [x, y, w, h] fractions of the area.
 function boxes() {
  var a = area, out = [], obs = obstacles || []
  if (!a || a.width <= 0 || a.height <= 0) return out
  for (var i = 0; i < obs.length; i++) {
   var o = obs[i]
   if (!o || !o.visible || o.opacity <= 0 || o.width <= 0 || o.height <= 0 || o === root) continue
   var q = o.mapToItem(a, 0, 0)
   out.push([q.x / a.width, q.y / a.height, o.width / a.width, o.height / a.height])
  }
  return out
 }
 // Where its top left corner goes for (x, y): stuck to the area's edges and the obstacles' sides; `free`: never over one.
 function spot(px, py, free) {
  var a = area
  if (!a || a.width <= 0 || a.height <= 0) return Qt.point(px, py)
  var W = a.width, H = a.height
  if (!look || look.zoomSpot === undefined)
   return Qt.point(Math.max(0, Math.min(W - width, px)), Math.max(0, Math.min(H - height, py)))
  var got = look.zoomSpot(px / W, py / H, width / W, height / H, boxes(), W / H, free)
  return Qt.point(got.x * W, got.y * H)
 }
 // The station's own corner, moved flush against the window or panel that faces it (no slit under the map: 2.1.36 bench).
 function flushed(px, py) {
  var a = area
  if (!a || a.width <= 0 || a.height <= 0 || !look || look.zoomFlush === undefined) return Qt.point(px, py)
  var W = a.width, H = a.height
  var got = look.zoomFlush(px / W, py / H, width / W, height / H, boxes(), W / H)
  return Qt.point(got.x * W, got.y * H)
 }
 // The pilot's corner if he chose one; else the least covered one. The window
 // moves only for a clearly better corner (no jumping between two nearly equal ones).
 function pick() {
  if (!active || drag.active || resizing) return
  if (chosen !== "auto") { if (chosen !== "place") corner = chosen; refit(); return }
  var cs = order(), best = cs[0], bestScore = score(cs[0])
  for (var i = 1; i < cs.length; i++) {
   var s = score(cs[i])
   if (s < bestScore) { best = cs[i]; bestScore = s }
  }
  var now = score(corner)
  if (best !== corner && (bestScore === 0 || bestScore < now * 0.5)) corner = best
  refit()
 }
 onActiveChanged: if (active) { corner = order()[0]; pick() }
 onChosenChanged: pick()
 Timer {
  objectName: "targetZoomPlace"
  interval: 1000
  repeat: true
  running: root.active
  onTriggered: root.pick()
 }
 // Where it wants to stand: the pilot's place, else the corner; `place`: that, moved flush to the windows and panels
 // around it and off them (refit: on a change and every second, as the windows around it move).
 readonly property rect wanted: chosen === "place" && look !== null && area !== null
                                ? Qt.rect(look.zoomX * area.width, look.zoomY * area.height, width, height) : cornerRect(corner)
 property rect place: wanted
 function refit() {
  if (drag.active || resizing) return
  var p = spot(wanted.x, wanted.y, true)
  if (chosen !== "place") p = flushed(p.x, p.y)
  var r = Qt.rect(p.x, p.y, width, height)
  if (Math.abs(r.x - place.x) > 0.5 || Math.abs(r.y - place.y) > 0.5 || r.width !== place.width || r.height !== place.height) place = r
 }
 onWantedChanged: refit()
 function settle() { if (!drag.active && !resizing) { x = place.x; y = place.y } }
 onPlaceChanged: settle()
 Component.onCompleted: { refit(); settle() }
 Behavior on x { enabled: !drag.active && !root.resizing && root.visible; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
 Behavior on y { enabled: !drag.active && !root.resizing && root.visible; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

 // The nearest corner to where it was dropped.
 function nearest() {
  var a = area
  var cx = x + width / 2, cy = y + height / 2
  return (cy > (a ? a.height : 0) / 2 ? "b" : "t") + (cx > (a ? a.width : 0) / 2 ? "r" : "l")
 }
 // Dropped: it stays where it landed (stuck to the edges and the windows, never over one), remembered.
 function dropAt() {
  var a = area
  if (!look || look.setZoomPlace === undefined || !a || a.width <= 0 || a.height <= 0) {
   corner = nearest()
   if (look) look.setZoomCorner(corner)
   return
  }
  var p = spot(x, y, true)
  look.setZoomPlace(p.x / a.width, p.y / a.height)
  refit()
  settle()
 }
 // The wheel over the window: ×1.25 a step, ×2…×8.
 function zoomBy(steps) {
  if (!look) return
  look.setZoom(Math.max(look.zoomMin, Math.min(look.zoomMax, look.zoom * Math.pow(1.25, steps))))
 }

 // --- the picture ---------------------------------------------------------------------------------------------------
 // Sharp (owner 2026-12-17 «картинка в області зуму не чітка»): the cut is copied at the video's OWN pixels (never
 // stretched to the window first: that was a bilinear ×3 blur) and enlarged on the graphics card by the main video's
 // shader: Catmull-Rom (bicubic) + contrast-adaptive sharpening at the stream's pixels, «Антитуман» as on the main video.
 // The video's own pixels per item pixel (a VideoOutput: its frame's size; the setup photo: its picture's).
 readonly property size sourcePixels: {
  var v = video
  if (!v) return Qt.size(0, 0)
  if (v.sourceRect !== undefined && v.sourceRect.width > 0) return Qt.size(v.sourceRect.width, v.sourceRect.height)
  if (v.sourceSize !== undefined && v.sourceSize.width > 0) return Qt.size(v.sourceSize.width, v.sourceSize.height)
  return Qt.size(frame.width, frame.height)
 }
 readonly property real nativeScale: frame.width > 0 && sourcePixels.width > 0 ? sourcePixels.width / frame.width : 1
 // the copy's size: the cut in the video's own pixels, never more than the window's (a bigger cut is shrunk)
 readonly property size copySize: Qt.size(
  Math.max(1, Math.round(Math.min(crop.width * nativeScale, width * Screen.devicePixelRatio))),
  Math.max(1, Math.round(Math.min(crop.height * nativeScale, height * Screen.devicePixelRatio))))
 ShaderEffectSource {
  id: picture
  objectName: "targetZoomPicture"
  anchors.fill: parent
  visible: false  // drawn by the shader below
  sourceItem: root.visible && !root.steady ? root.video : null
  sourceRect: root.crop
  live: true
  hideSource: false
  smooth: true
  textureSize: root.copySize
 }
 // Held still: the frame on the screen in its own output (the frame's own pixels, 1:1), drawn only through the copy of
 // the square around the cut.
 VideoOutput {
  id: steadyVideo
  objectName: "targetZoomSteadyVideo"
  width: root.frameW / Screen.devicePixelRatio
  height: root.frameH / Screen.devicePixelRatio
  fillMode: VideoOutput.Stretch
  enabled: false
  Component.onCompleted: if (root.tracker && root.tracker.addZoomOutput !== undefined) root.tracker.addZoomOutput(steadyVideo)
  Component.onDestruction: if (root.tracker && root.tracker.removeZoomOutput !== undefined) root.tracker.removeZoomOutput(steadyVideo)
 }
 ShaderEffectSource {
  id: steadyPicture
  objectName: "targetZoomSteadyPicture"
  anchors.fill: parent
  visible: false  // drawn by the shader below
  sourceItem: root.visible && root.steady ? steadyVideo : null
  hideSource: true
  sourceRect: Qt.rect(root.region.x / Screen.devicePixelRatio, root.region.y / Screen.devicePixelRatio,
                      root.region.width / Screen.devicePixelRatio, root.region.height / Screen.devicePixelRatio)
  live: true
  smooth: true
  textureSize: root.regionPixels
 }
 // What the recording and the broadcast copy (RecordComposite.qml): the picture, not the edge, the buttons and handles.
 readonly property Item recordItem: recorded
 // Its real children, in the order drawn: moved here by a «parent:» binding they lie the other way round, and the black
 // one covered the picture and the label (bench 2.1.53, F11).
 Item {
  id: recorded
  anchors.fill: parent
  Rectangle {
   anchors.fill: parent
   color: "black"
  }
  PictureEffect {
   objectName: "targetZoomSharp"
   anchors.fill: parent
   property var source: root.steady ? steadyPicture : picture
   settings: root.pictureSettings
   sourceSize: root.steady ? root.regionPixels : root.copySize
   zoom: root.steady ? root.steadyZoom : Qt.vector4d(0, 0, 1, 1)
   spin: root.steady ? Qt.vector2d(Math.cos(root.steadyAngle), Math.sin(root.steadyAngle)) : Qt.vector2d(1, 0)
   // the target left the picture: its last picture stays, dimmed (no stale crop sliding along the frame's edge)
   opacity: root.frozen ? 0.4 : 1
   Behavior on opacity { NumberAnimation { duration: 250 } }
   // always the bicubic enlarging (cas above 0); sharpened as the main video («Чіткість відео», weaker in the dark)
   cas: Math.max(0.001, (typeof station !== "undefined" && station && station.videoSharpen === true)
                        ? ((typeof cameraGain !== "undefined" && cameraGain) ? cameraGain.sharpen : 1) : 0)
  }
  Rectangle {
   objectName: "targetZoomFactor"
   anchors.left: parent.left
   anchors.bottom: parent.bottom
   anchors.margins: 6
   width: factorText.implicitWidth + 12; height: 20; radius: 10
   color: theme.overlay
   PlainText {
    id: factorText
    anchors.centerIn: parent
    text: "×" + (Math.round(root.factorWanted * 10) / 10).toString().replace(".", ",")
    color: theme.overlayText; font.pixelSize: 11; font.bold: true
   }
  }
 }
 // The target in the window (off the middle only at the picture's edge).
 // Where the target is in the window (off the middle only at the picture's edge). No frame drawn here (owner
 // 2026-12-17 «ця рамка в центрі вікна зуму не потрібна»): no words beside it either; the main video keeps its frame.
 Item {
  id: zoomMark
  objectName: "targetZoomSpot"
  readonly property real side: Math.max(18, Math.min(root.height / 3, (root.look ? root.look.sideFraction : 0.0072) * root.frame.width * root.width / Math.max(root.crop.width, 1)))
  readonly property color tint: root.lost ? "#ffb84d" : (root.look ? root.look.colourHex : "#9cf0b4")
  readonly property real markOpacity: root.look ? root.look.opacity / 100 : 0.6
  width: side; height: side
  x: (root.steady ? root.pose.spotX * root.width : (root.target.x - root.crop.x) * root.width / Math.max(root.crop.width, 1)) - side / 2
  y: (root.steady ? root.pose.spotY * root.height : (root.target.y - root.crop.y) * root.height / Math.max(root.crop.height, 1)) - side / 2
 }
 // Locked: no outline, only a shadow. Unlocked: a thin line under the mouse (owner 2026-12-16). A lost target shows
 // by its amber mark.
 WindowEdge {
  anchors.fill: parent
  prefix: "targetZoomEdge"
  locked: root.look === null || root.look.zoomLocked
  active: tools.running || resizer.pressed || drag.active
 }

 // --- the mouse -----------------------------------------------------------------------------------------------------
 WheelHandler {
  objectName: "targetZoomWheel"
  acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
  target: null
  onWheel: function (event) {
   var steps = event.angleDelta.y !== 0 ? event.angleDelta.y / 120 : event.pixelDelta.y / 60
   if (steps !== 0) root.zoomBy(steps)
   event.accepted = true
  }
 }
 DragHandler {
  id: drag
  objectName: "targetZoomDrag"
  enabled: !resizer.pressed
  target: null  // moved here: stuck to the edges and the windows while it moves, as the other windows
  acceptedButtons: Qt.LeftButton
  acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
  cursorShape: active ? Qt.ClosedHandCursor : Qt.OpenHandCursor
  property point from
  onActiveChanged: if (active) from = Qt.point(root.x, root.y); else root.dropAt()
  onTranslationChanged: if (active) {
   var p = root.spot(from.x + translation.x, from.y + translation.y, false)
   root.x = p.x; root.y = p.y
  }
 }
 TapHandler {
  objectName: "targetZoomRelease"
  acceptedButtons: Qt.RightButton
  acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
  // as a right click on the video: releases (not while the radio's switch holds the capture: camera_zone.click)
  onTapped: if (root.zoneModel) root.zoneModel.click(0.5, 0.5)
 }
 // --- the lock and the resize (owner 2026-12-16) ----------------------------------------------------------------
 ResizeHandles {
  id: resizer
  anchors.fill: parent
  visible: root.look !== null && !root.look.zoomLocked
  space: root.area
  prefix: "targetZoomResize"
  marks: tools.running || pressed
  property rect from
  onStarted: from = Qt.rect(root.x, root.y, root.width, root.height)
  onDragged: function(dx, dy, left, top, right, bottom) {
   var W = root.area.width, H = root.area.height
   var x = from.x + (left ? dx : 0), y = from.y + (top ? dy : 0)
   var w = from.width + (right ? dx : 0) - (left ? dx : 0), h = from.height + (bottom ? dy : 0) - (top ? dy : 0)
   var got = root.look && root.look.zoomResize !== undefined
    ? root.look.zoomResize(from.x / W, from.y / H, from.width / W, from.height / H, x / W, y / H, w / W, h / H, root.boxes(), W / H)
    : ({ x: x / W, y: y / H, w: Math.max(0.12, w / W), h: Math.max(0.12, h / H) })
   // As the video windows: the shape it had stays (Shift = free), the dragged edge stays put.
   if (!resizer.shift && root.look && root.look.zoomKeepShape !== undefined && from.height > 0) {
    var kept = root.look.zoomKeepShape(got.x, got.y, got.w, got.h, from.width / from.height, resizer.side, root.boxes(), W / H)
    got = kept
   }
   root.x = got.x * W; root.y = got.y * H; root.width = got.w * W; root.height = got.h * H
  }
  onFinished: {
   if (root.width !== from.width || root.height !== from.height)
    root.look.setZoomSize(root.width / root.area.width, root.height / root.area.height)
   if (root.x !== from.x || root.y !== from.y)  // a left or top edge moved it: it stays there
    root.look.setZoomPlace(root.x / root.area.width, root.y / root.area.height)
   root.width = Qt.binding(function() { return root.baseW })
   root.height = Qt.binding(function() { return root.baseH })
   root.settle()
  }
 }
 // The buttons show while the mouse is over the window and hide again after 6 s of a still mouse (as the other windows).
 HoverHandler { id: toolsHover; onPointChanged: if (hovered) tools.restart(); onHoveredChanged: if (hovered) tools.restart(); else tools.stop() }
 StillTimer { id: tools; interval: 6000 }
 Row {
  objectName: "targetZoomTools"
  visible: root.look !== null && (tools.running || resizer.pressed)
  anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 4
  spacing: 3
  component Tool: Button {
   width: 28; height: 24; padding: 0
   hoverEnabled: true
   background: Rectangle { radius: 5; color: parent.hovered ? "#e040566e" : "#cc132235"; border.color: "#5f7f9e" }
  }
  Tool {
   objectName: "targetZoomLock"
   readonly property bool locked: root.look === null || root.look.zoomLocked
   contentItem: Item { SidebarIcon { anchors.centerIn: parent; width: 15; height: 15; kind: parent.parent.locked ? "lock" : "lock-open"; color: parent.parent.locked ? "#f4f7fb" : "#ffb84d" } }
   onClicked: root.look.setZoomLocked(!locked)
   HoverHint { text: parent.locked ? "Розмір замкнено. Натисніть, щоб змінювати його за краї й кути." : "Розмір можна змінювати за краї й кути (Shift — вільна форма). Натисніть, щоб замкнути." }
  }
  Tool {
   objectName: "targetZoomClose"
   text: "✕"; font.pixelSize: 13
   contentItem: PlainText { text: parent.text; color: "#f4f7fb"; font.pixelSize: 13; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
   onClicked: if (root.zoneModel) root.zoneModel.click(0.5, 0.5)
   HoverHint { text: "Закрити вікно: відпустити об’єкт." }
  }
 }
 HoverHint {
  z: -1  // under the buttons: over them it took their hover, so they never lit up nor showed their own hints
  text: "Збільшений об’єкт. Колесо — збільшення, перетягніть — в інше місце (прилипає до країв і вікон), права кнопка — відпустити об’єкт."
  delay: 800
 }
}
