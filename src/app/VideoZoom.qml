import QtQuick

// The mouse-wheel zoom of one video (owner, 2026-12-03): the window under the mouse zooms, towards the
// point under the cursor. Put it inside the video item and give the item's PictureEffect its `rect`:
//   layer.enabled: ... || zoom.zoomed; layer.textureSize: zoom.textureSize(width, height)
//   layer.effect: PictureEffect { ...; zoom: zoom.rect }
// Only the picture zooms (the OSD and the window's buttons stay); the recording keeps the whole picture.
Item {
 id: root
 Theme { id: theme }
 anchors.fill: parent
 property real factor: 1  // 1…8
 property real rx: 0      // the shown part's top-left corner, 0…1 of the picture
 property real ry: 0
 readonly property real maxFactor: 8
 readonly property bool zoomed: factor > 1.001
 readonly property vector4d rect: Qt.vector4d(rx, ry, 1 / factor, 1 / factor)

 // The video's own pixels per pixel of this item (its VideoOutput's sourceRect / contentRect), 0 when unknown.
 readonly property real videoScale: {
  var p = parent
  if (!p || !p.sourceRect || !p.contentRect || p.sourceRect.height <= 0 || p.contentRect.height <= 0) return 0
  return p.sourceRect.height / p.contentRect.height
 }
 // «Чіткість відео» on a video smaller than its window (720p on a 1080p screen, owner chose «Б», 2026-12-06):
 // the layer keeps the stream's own pixels and the shader enlarges them (Catmull-Rom + sharpening, PictureEffect)
 // instead of the plain bilinear stretch of the video output.
 readonly property bool upscale: typeof station !== "undefined" && station !== null && station.videoSharpen === true
                                 && videoScale > 0 && videoScale < 0.98
 // The layer's size: the stream's own pixels while enlarging, bigger while zoomed (the stream's detail kept).
 readonly property size layerSize: textureSize(width, height)
 function textureSize(w, h) {
  var k = upscale ? videoScale : Math.max(1, Math.min(factor, 4096 / Math.max(w, h, 1)))
  return Qt.size(Math.max(1, Math.round(w * k)), Math.max(1, Math.round(h * k)))
 }
 // Steps of the wheel at a point of this item (pixels): the point under the cursor stays where it is.
 function zoomAt(steps, px, py) {
  var next = Math.max(1, Math.min(maxFactor, factor * Math.pow(1.25, steps)))
  if (Math.abs(next - factor) < 1e-6) return
  var u = px / Math.max(width, 1), v = py / Math.max(height, 1)
  var cx = rx + u / factor, cy = ry + v / factor
  factor = next < 1.02 ? 1 : next
  rx = Math.max(0, Math.min(1 - 1 / factor, cx - u / factor))
  ry = Math.max(0, Math.min(1 - 1 / factor, cy - v / factor))
 }
 function reset() { factor = 1; rx = 0; ry = 0 }
 // A set zoom (the controller's knob), keeping the centre of what is shown.
 function setFactor(f) {
  var next = Math.max(1, Math.min(maxFactor, f))
  var cx = rx + 0.5 / factor, cy = ry + 0.5 / factor
  factor = next < 1.02 ? 1 : next
  rx = Math.max(0, Math.min(1 - 1 / factor, cx - 0.5 / factor))
  ry = Math.max(0, Math.min(1 - 1 / factor, cy - 0.5 / factor))
 }

 WheelHandler {
  objectName: "videoZoomWheel"
  acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
  target: null
  onWheel: function(event) {
   var steps = event.angleDelta.y !== 0 ? event.angleDelta.y / 120 : event.pixelDelta.y / 60
   if (steps === 0) return
   root.zoomAt(steps, point.position.x, point.position.y)
   event.accepted = true
  }
 }
 // Owner, 2.0.43 tests: a zoomed picture is dragged with the mouse to look at another part of it.
 // Only while zoomed: otherwise the drag stays with the window under it.
 function panBy(dx, dy) {
  rx = Math.max(0, Math.min(1 - 1 / factor, rx - dx / Math.max(width, 1) / factor))
  ry = Math.max(0, Math.min(1 - 1 / factor, ry - dy / Math.max(height, 1) / factor))
 }
 DragHandler {
  id: pan
  objectName: "videoZoomPan"
  enabled: root.zoomed
  acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
  acceptedButtons: Qt.LeftButton
  target: null
  cursorShape: active ? Qt.ClosedHandCursor : Qt.OpenHandCursor
  property point last: Qt.point(0, 0)
  onActiveChanged: last = Qt.point(0, 0)
  onTranslationChanged: {
   root.panBy(translation.x - last.x, translation.y - last.y)
   last = Qt.point(translation.x, translation.y)
  }
 }
 // How much it is zoomed; a click goes back to the whole picture. It lies beside the video item, not in
 // it: the item's own layer would zoom it away with the picture.
 Rectangle {
  objectName: "videoZoomReset"
  readonly property Item video: root.parent
  parent: video && video.parent ? video.parent : root
  visible: root.zoomed && video !== null && video.visible
  z: video ? video.z + 1 : 1
  x: video ? video.x + (video.width - width) / 2 : 0
  y: video ? video.y + video.height - height - 8 : 0
  width: zoomText.implicitWidth + 16; height: 24; radius: 12
  color: theme.overlay
  Text {
   id: zoomText
   anchors.centerIn: parent
   text: (Math.round(root.factor * 10) / 10).toString().replace(".", ",") + "×  ✕"
   color: theme.overlayText; font.pixelSize: 12; font.bold: true
  }
  MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.reset() }
 }
}
