import QtQuick

// The held target's frame on the main video (owner 2026-12-11: «малозамітна і не мішає обзору», «розмір рамки не великий»):
// four short thin corner marks by default (or the pilot's shape: TargetMark), semi-transparent with a faint dark edge
// (readable on bright and dark ground). A FIXED size, never the object's: the square an N-metre box (1 m by default)
// makes 40 m away through the lens (lensHfovDeg; 1 m ≈ 0.72 % of the picture's width at 120°, ≈14 px of a 1920 px wide
// video), never under minSide px; the
// main video's own wheel zoom enlarges it with the picture. Its middle is the target (zoneTracker.shown's middle, set by
// camera_zone). Beside it a short word says what the capture does (owner 2026-12-16): «Ціль» (followed) or «Точка» (a
// fixed place on the screen). Green = held; amber = lost: no word inside the frame (the amber colour is the signal, owner 2026-12-17), «ціль за кадром» out of it, in
// place of the word (never on the frame). Put it over the video item (a sibling, never inside a layered video: the layer's zoom would cut
// it); `video` is a VideoOutput (fit or fill: its contentRect) or the setup screen's photo, `zoom` its wheel zoom
// (VideoZoom) or null.
Item {
 id: root
 property Item video: null
 property Item zoom: null
 readonly property var tracker: typeof zoneTracker !== "undefined" && zoneTracker ? zoneTracker : null
 readonly property var zoneModel: typeof cameraZone !== "undefined" && cameraZone ? cameraZone : null
 readonly property var shown: tracker ? tracker.shown : ({})
 // only a followed target is ever lost (a fixed point stays where it was put)
 readonly property bool lost: zoneModel !== null && zoneModel.kind === "track"
                              && ((tracker !== null && tracker.lost === true) || zoneModel.searching === true)
 readonly property bool outside: zoneModel !== null && zoneModel.outside === true
 // The pilot's look (targetLook, the «Захват цілі» ⚙, owner 2026-12-11): shape, colour, size as «N m at 40 m», opacity.
 readonly property var look: typeof targetLook !== "undefined" && targetLook ? targetLook : null
 property color colour: look ? look.colourHex : "#9cf0b4"  // a lost target is always amber
 property color lostColour: "#ffb84d"
 // The lens the station assumes (as the OSD's horizon and the landing area: 120°) and the object it sizes the box for.
 property string shape: look ? look.shape : "corners"
 property real markOpacity: look ? look.opacity / 100 : 0.6
 property real lensHfovDeg: 120
 property real objectMetres: look ? look.metres : 1.0
 property real distanceMetres: 40.0
 property real minSide: 12
 readonly property real sideFraction: objectMetres / 2 / distanceMetres / Math.tan(lensHfovDeg * Math.PI / 360)
 x: video ? video.x : 0
 y: video ? video.y : 0
 width: video ? video.width : 0
 height: video ? video.height : 0
 clip: true
 readonly property bool held: zoneModel !== null && zoneModel.hasTarget === true
 // «Ціль» / «Точка» (camera_zone.word)
 readonly property string word: zoneModel !== null && zoneModel.word ? zoneModel.word : ""
 visible: video !== null && video.visible && held && shown.valid === true && box.width > 0

 // Where the whole frame lies in the video item, before the wheel zoom.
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
 // The target's middle and the box's side, in this item's pixels, after the main video's own wheel zoom.
 readonly property real zoomFactor: zoom && zoom.factor > 1.0001 ? zoom.factor : 1.0
 readonly property real side: Math.max(minSide, sideFraction * frame.width * zoomFactor)
 readonly property rect box: {
  var f = frame
  if (!(shown.valid === true) || f.width <= 0 || width <= 0 || height <= 0) return Qt.rect(0, 0, 0, 0)
  var cx = f.x + (shown.x + shown.w / 2) * f.width, cy = f.y + (shown.y + shown.h / 2) * f.height
  if (zoomFactor > 1.0001) {
   cx = (cx - zoom.rx * width) * zoomFactor
   cy = (cy - zoom.ry * height) * zoomFactor
  }
  return Qt.rect(cx - side / 2, cy - side / 2, side, side)
 }
 readonly property color tint: root.lost ? root.lostColour : root.colour

 TargetMark {
  objectName: "targetMark"
  x: root.box.x; y: root.box.y
  side: root.box.width
  shape: root.shape
  tint: root.tint
  markOpacity: root.markOpacity
 }
 // A small label beside the box (never over it), kept inside the picture: what the capture does, or why it is amber.
 Text {
  objectName: "targetFrameWord"
  visible: text !== ""
  text: root.lost ? (root.outside ? "ціль за кадром" : "") : root.word
  color: root.tint
  opacity: root.lost ? 0.85 : Math.max(0.7, root.markOpacity)
  font.pixelSize: 11
  style: Text.Outline; styleColor: "#99000000"
  readonly property real rightX: root.box.x + root.box.width + 4
  x: Math.max(2, Math.min(root.width - implicitWidth - 2, rightX + implicitWidth + 2 <= root.width ? rightX : root.box.x - implicitWidth - 4))
  y: Math.max(2, Math.min(root.height - implicitHeight - 2, root.box.y + (root.box.height - implicitHeight) / 2))
 }
}
