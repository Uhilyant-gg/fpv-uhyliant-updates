import QtQuick
import QtQuick.Controls

// The mouse-wheel zoom of one video (owner, 2026-12-03; smooth, wheel only: 2026-12-07): the window under the
// mouse zooms, towards the point under the cursor. The station enlarges the video it has already received (no
// crop on the camera: any firmware). Put it inside the video item and give the item's PictureEffect its `rect`:
//   layer.enabled: ... || zoom.zoomed; layer.textureSize: zoom.layerSize
//   layer.effect: PictureEffect { ...; zoom: zoom.rect; sourceSize: zoom.layerSize }
// Only the picture zooms (the OSD and the window's buttons stay). The recording and the broadcast show the zoom only
// «як на екрані» (owner 2026-12-24), else the whole picture.
// A zoom held on one point: `centred` and `minFactor` 2.
Item {
 id: root
 Theme { id: theme }
 anchors.fill: parent
 property real factor: 1  // what is shown now, minFactor…maxFactor; follows targetFactor smoothly
 property real rx: 0      // the shown part's top-left corner, 0…1 of the picture
 property real ry: 0
 property real minFactor: 1
 readonly property real maxFactor: 8
 // Where the wheel is taking the zoom; `factor` glides to it (about a tenth of a second).
 property real targetFactor: 1
 readonly property bool zoomed: factor > 1.001 || targetFactor > 1.001
 readonly property bool animating: glide.running
 readonly property vector4d rect: Qt.vector4d(rx, ry, 1 / factor, 1 / factor)
 // Held on one point: the wheel zooms around focusX/focusY (fractions of this item), the
 // picture is not dragged.
 property bool centred: false
 property real focusX: 0.5
 property real focusY: 0.5
 property bool panEnabled: !centred
 // A RIGHT click on the picture says which point of the video it was (target capture, owner 2026-12-16; the left
 // button captures nothing: it only drags a zoomed picture).
 property bool pickEnabled: false
 signal picked(real fx, real fy)
 signal wheeled()  // the pilot turned the wheel here: targetFactor is the zoom he chose

 // The point the glide keeps still: the picture point (ax, ay) stays at (au, av) of this item.
 property real ax: 0
 property real ay: 0
 property real au: 0
 property real av: 0

 // The video's own pixels per pixel of this item (its VideoOutput's sourceRect / contentRect), 0 when unknown.
 readonly property real videoScale: {
  var p = parent
  if (!p || !p.sourceRect || !p.contentRect || p.sourceRect.height <= 0 || p.contentRect.height <= 0) return 0
  return p.sourceRect.height / p.contentRect.height
 }
 // «Чіткість відео» on a video smaller than its window (720p on a 1080p screen, owner chose «Б», 2026-12-06):
 // the layer keeps the stream's own pixels and the shader enlarges them (Catmull-Rom + sharpening, PictureEffect)
 // instead of the plain bilinear stretch of the video output. Counted with the zoom (owner 2026-12-09, «при русі
 // вікно призумлювання змазується»): a zoomed view smaller than the stream shows a fifth of it, so its
 // stream pixels are enlarged too; it used to stretch the stream twice with plain smoothing, unsharpened.
 readonly property bool upscale: typeof station !== "undefined" && station !== null && station.videoSharpen === true
                                 && videoScale > 0 && videoScale / Math.max(factor, targetFactor, 1) < 0.98
 // The layer's size: the stream's own pixels while enlarging, bigger while zoomed (the stream's detail kept).
 // Whole steps of the zoom: the layer is not made again on every frame of the glide.
 readonly property size layerSize: textureSize(width, height)
 function textureSize(w, h) {
  var k = upscale ? videoScale : Math.max(1, Math.min(Math.ceil(Math.max(factor, targetFactor) - 0.001), 4096 / Math.max(w, h, 1)))
  return Qt.size(Math.max(1, Math.round(w * k)), Math.max(1, Math.round(h * k)))
 }

 // Where the video frame lies in this item (fit / fill / an Image's painted picture): x, y, width, height.
 function frameBox() {
  var p = parent
  if (p && p.contentRect && p.contentRect.width > 0) return p.contentRect
  if (p && p.paintedWidth > 0 && p.paintedHeight > 0)
   return Qt.rect((width - p.paintedWidth) / 2, (height - p.paintedHeight) / 2, p.paintedWidth, p.paintedHeight)
  return Qt.rect(0, 0, width, height)
 }
 // A point of the video frame (0…1) as a fraction of this item, and back.
 function frameToItem(fx, fy) {
  var b = frameBox()
  return Qt.point((b.x + fx * b.width) / Math.max(width, 1), (b.y + fy * b.height) / Math.max(height, 1))
 }
 function itemToFrame(u, v) {
  var b = frameBox()
  return Qt.point(Math.max(0, Math.min(1, (u * width - b.x) / Math.max(b.width, 1))),
                  Math.max(0, Math.min(1, (v * height - b.y) / Math.max(b.height, 1))))
 }

 function clampTarget(f) {
  var next = Math.max(minFactor, Math.min(maxFactor, f))
  return minFactor <= 1 && next < 1.02 ? 1 : next
 }
 function place() {
  rx = Math.max(0, Math.min(1 - 1 / factor, ax - au / factor))
  ry = Math.max(0, Math.min(1 - 1 / factor, ay - av / factor))
 }
 function glideTo(next) {
  targetFactor = next
  if (Math.abs(next - factor) < 1e-6) { factor = next; place(); return }
  glide.last = Date.now()
  glide.start()
 }
 // Steps of the wheel at a point of this item (pixels): the point under the cursor stays where it is.
 function zoomAt(steps, px, py) {
  var next = clampTarget(targetFactor * Math.pow(1.25, steps))
  if (Math.abs(next - targetFactor) < 1e-6) return
  if (centred) {
   ax = focusX; ay = focusY; au = 0.5; av = 0.5
  } else {
   au = px / Math.max(width, 1); av = py / Math.max(height, 1)
   ax = rx + au / factor; ay = ry + av / factor
  }
  glideTo(next)
 }
 // Straight to a zoom, no glide (the tests).
 function jump() { glide.stop(); factor = targetFactor; place() }
 function reset() { glide.stop(); factor = minFactor; targetFactor = minFactor; ax = 0; ay = 0; au = 0; av = 0; rx = 0; ry = 0; if (centred) focusOn(focusX, focusY) }
 // A set zoom (the controller's knob), keeping the centre of what is shown.
 function setFactor(f) {
  var next = clampTarget(f)
  ax = centred ? focusX : rx + 0.5 / factor; ay = centred ? focusY : ry + 0.5 / factor; au = 0.5; av = 0.5
  glideTo(next)
 }
 // What is shown, to remember it (owner, 2026-12-08: the station remembers everything), and back at once.
 function view() { return { f: targetFactor, rx: rx, ry: ry } }
 function showView(v) {
  if (!v || !(Number(v.f) > 0)) return
  glide.stop()
  targetFactor = clampTarget(Number(v.f)); factor = targetFactor
  rx = Math.max(0, Math.min(1 - 1 / factor, Number(v.rx) || 0))
  ry = Math.max(0, Math.min(1 - 1 / factor, Number(v.ry) || 0))
 }
 // Held on one point: hold this point (fractions of this item) in the middle at once.
 function focusOn(u, v) {
  focusX = u; focusY = v
  ax = u; ay = v; au = 0.5; av = 0.5
  place()
 }
 onWidthChanged: if (centred) place()
 onHeightChanged: if (centred) place()

 // The glide: the zoom follows the wheel in a tenth of a second, evenly in steps of size (×1.25 looks the same
 // at 1× and at 6×), the chosen point staying under the cursor all the way.
 Timer {
  id: glide
  interval: 16
  repeat: true
  property real last: 0
  onTriggered: {
   var now = Date.now(), dt = Math.max(1, now - last)
   last = now
   var lf = Math.log(root.factor), lt = Math.log(root.targetFactor)
   var k = 1 - Math.exp(-dt / 70)
   lf += (lt - lf) * k
   var done = Math.abs(lt - lf) < 0.004
   if (done) stop()
   root.factor = done ? root.targetFactor : Math.exp(lf)
   root.place()
  }
 }

 WheelHandler {
  objectName: "videoZoomWheel"
  acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
  target: null
  onWheel: function(event) {
   if (root.covered(point.position.x, point.position.y)) return  // a window over the video: its wheel, not ours
   var steps = event.angleDelta.y !== 0 ? event.angleDelta.y / 120 : event.pixelDelta.y / 60
   if (steps === 0) return
   root.zoomAt(steps, point.position.x, point.position.y)
   root.wheeled()
   event.accepted = true
  }
 }
 TapHandler {
  objectName: "videoZoomPick"
  enabled: root.pickEnabled
  // the RIGHT button captures / releases (owner 2026-12-16); the left one does nothing here (it drags a zoomed picture)
  acceptedButtons: Qt.RightButton
  acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
  onTapped: function(eventPoint) {
   // Not a click inside a window drawn over the video (owner 2.1.25: clicks went through the windows to the video).
   if (!root.covered(eventPoint.position.x, eventPoint.position.y))
    root.pickAt(eventPoint.position.x, eventPoint.position.y)
  }
 }
 // THE one place that knows a point of this item is under a window (owner 2.1.25): every popup, side sheet and menu
 // (they all live in the Popup overlay: automatic, a new window cannot forget it) and the panels of the flight
 // screen that are no popups (`blockers`, set by Main). The click and the wheel there stay with that window.
 property var blockers: []
 function covered(px, py) {
  var ov = Overlay.overlay
  if (ov) {
   var kids = ov.children
   for (var i = 0; i < kids.length; i++) {
    var k = kids[i]
    if (!k.visible || k.opacity <= 0 || k.width <= 0 || k.height <= 0) continue
    var q = root.mapToItem(k, px, py)
    if (q.x >= 0 && q.y >= 0 && q.x < k.width && q.y < k.height) return true
   }
  }
  var bl = root.blockers || []
  for (var j = 0; j < bl.length; j++) {
   var b = bl[j]
   if (!b || !b.visible || b.opacity <= 0 || b.width <= 0 || b.height <= 0) continue
   var r = root.mapToItem(b, px, py)
   if (r.x >= 0 && r.y >= 0 && r.x < b.width && r.y < b.height) return true
  }
  return false
 }
 // The picture point under an item point (zoom and pan counted).
 function frameAt(px, py) {
  var u = root.rx + px / Math.max(root.width, 1) / root.factor
  var v = root.ry + py / Math.max(root.height, 1) / root.factor
  return root.itemToFrame(u, v)
 }
 // A right click at an item point: the picture point under it.
 function pickAt(px, py) {
  var f = root.frameAt(px, py)
  root.picked(f.x, f.y)
 }
 // The radio's «Захват цілі» switch (owner 2026-12-15): the picture point under the screen's centre, the reticle.
 function centreFrame() {
  return root.frameAt(root.width / 2, root.height / 2)
 }
 // Owner, 2.0.43 tests: a zoomed picture is dragged with the mouse to look at another part of it.
 // Only while zoomed: otherwise the drag stays with the window under it.
 function panBy(dx, dy) {
  glide.stop()
  targetFactor = factor
  rx = Math.max(0, Math.min(1 - 1 / factor, rx - dx / Math.max(width, 1) / factor))
  ry = Math.max(0, Math.min(1 - 1 / factor, ry - dy / Math.max(height, 1) / factor))
 }
 DragHandler {
  id: pan
  objectName: "videoZoomPan"
  enabled: root.zoomed && root.panEnabled
  acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
  acceptedButtons: Qt.LeftButton
  target: null
  cursorShape: active ? Qt.ClosedHandCursor : Qt.OpenHandCursor
  property point last: Qt.point(0, 0)
  property bool blocked: false
  onActiveChanged: {
   last = Qt.point(0, 0)
   if (active) blocked = root.covered(centroid.pressPosition.x, centroid.pressPosition.y)
  }
  onTranslationChanged: {
   if (blocked) return  // the drag began on a window over the video
   root.panBy(translation.x - last.x, translation.y - last.y)
   last = Qt.point(translation.x, translation.y)
  }
 }
 // How much it is zoomed: only a mark, no button (owner, 2026-12-07: the wheel only; all the way out = 1×).
 // It lies beside the video item, not in it: the item's own layer would zoom it away with the picture.
 readonly property Item markItem: mark  // the recording and the broadcast show it too (RecordComposite.qml)
 Rectangle {
  id: mark
  objectName: "videoZoomMark"
  readonly property Item video: root.parent
  parent: video && video.parent ? video.parent : root
  visible: root.zoomed && !root.centred && video !== null && video.visible
  z: video ? video.z + 1 : 1
  x: video ? video.x + (video.width - width) / 2 : 0
  y: video ? video.y + video.height - height - 8 : 0
  width: zoomText.implicitWidth + 16; height: 24; radius: 12
  color: theme.overlay
  PlainText {
   id: zoomText
   anchors.centerIn: parent
   text: (Math.round(root.targetFactor * 10) / 10).toString().replace(".", ",") + "×"
   color: theme.overlayText; font.pixelSize: 12; font.bold: true
  }
 }
}
