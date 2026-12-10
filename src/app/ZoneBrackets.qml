import QtQuick

// The held target on the main video (owner 2026-12-11: «малозамітна і не мішає обзору», «розмір рамки не великий»):
// four short thin corner marks, no rectangle, nothing in the middle, semi-transparent with a faint dark edge (readable on
// bright and dark ground). A FIXED size, never the object's: the square a 1 × 1 m box makes 40 m away through the lens
// (lensHfovDeg; ≈0.72 % of the picture's width at 120°, ≈14 px of a 1920 px wide video), never under minSide px; the
// main video's own wheel zoom enlarges it with the picture. Its middle is the target (zoneTracker.shown's middle, set by
// camera_zone). Green = held; amber = lost: «шукаю…» inside the frame, «ціль за кадром» out of it, a small label beside
// it (never on it). Put it over the video item (a sibling, never inside a layered video: the layer's zoom would cut
// it); `video` is a VideoOutput (fit or fill: its contentRect) or the setup screen's photo, `zoom` its wheel zoom
// (VideoZoom) or null.
Item {
 id: root
 property Item video: null
 property Item zoom: null
 readonly property var tracker: typeof zoneTracker !== "undefined" && zoneTracker ? zoneTracker : null
 readonly property var zoneModel: typeof cameraZone !== "undefined" && cameraZone ? cameraZone : null
 readonly property var shown: tracker ? tracker.shown : ({})
 readonly property bool lost: (tracker !== null && tracker.lost === true) || (zoneModel !== null && zoneModel.searching === true)
 readonly property bool outside: zoneModel !== null && zoneModel.outside === true
 property color colour: "#9cf0b4"
 property color lostColour: "#ffb84d"
 // The lens the station assumes (as the OSD's horizon and the landing area: 120°) and the object it sizes the box for.
 property real lensHfovDeg: 120
 property real objectMetres: 1.0
 property real distanceMetres: 40.0
 property real minSide: 12
 readonly property real sideFraction: objectMetres / 2 / distanceMetres / Math.tan(lensHfovDeg * Math.PI / 360)
 x: video ? video.x : 0
 y: video ? video.y : 0
 width: video ? video.width : 0
 height: video ? video.height : 0
 clip: true
 // the camera lays the zone into the video (camera_zone)
 readonly property bool cameraShows: typeof cameraZone !== "undefined" && cameraZone !== null && cameraZone.showing === true
 visible: video !== null && video.visible && cameraShows && shown.valid === true && box.width > 0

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
 readonly property real arm: Math.max(4, side * 0.15)
 readonly property real thick: 1.5
 readonly property color tint: root.lost ? root.lostColour : root.colour

 Repeater {
  model: 4
  Item {
   objectName: "zoneBracket" + index
   readonly property bool atRight: index === 1 || index === 3
   readonly property bool atBottom: index >= 2
   x: atRight ? root.box.x + root.box.width - root.arm : root.box.x
   y: atBottom ? root.box.y + root.box.height - root.arm : root.box.y
   width: root.arm; height: root.arm
   opacity: 0.6
   Rectangle { // along: a faint dark edge under the mark
    x: -0.5; width: root.arm + 1; height: root.thick + 1
    y: (parent.atBottom ? root.arm - root.thick : 0) - 0.5
    color: "#66000000"
   }
   Rectangle { // across
    y: -0.5; height: root.arm + 1; width: root.thick + 1
    x: (parent.atRight ? root.arm - root.thick : 0) - 0.5
    color: "#66000000"
   }
   Rectangle {
    x: 0; width: root.arm; height: root.thick
    y: parent.atBottom ? root.arm - root.thick : 0
    color: root.tint
   }
   Rectangle {
    y: 0; height: root.arm; width: root.thick
    x: parent.atRight ? root.arm - root.thick : 0
    color: root.tint
   }
  }
 }
 // Lost: a small label beside the box (never over it), kept inside the picture.
 Text {
  objectName: "zoneBracketsState"
  visible: root.lost
  text: root.outside ? "ціль за кадром" : "шукаю…"
  color: root.lostColour
  opacity: 0.85
  font.pixelSize: 11
  style: Text.Outline; styleColor: "#99000000"
  readonly property real rightX: root.box.x + root.box.width + 4
  x: Math.max(2, Math.min(root.width - implicitWidth - 2, rightX + implicitWidth + 2 <= root.width ? rightX : root.box.x - implicitWidth - 4))
  y: Math.max(2, Math.min(root.height - implicitHeight - 2, root.box.y + (root.box.height - implicitHeight) / 2))
 }
}
