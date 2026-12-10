import QtQuick

// Where the zone is, on the main video (owner, 2026-12-07): four thin corner marks └ ┘ ┌ ┐, no full rectangle and
// nothing in the middle. They lie on the part of the frame the zone window shows (zoneTracker.shown, published by
// that window from its own zoom), so they move with the tracked ground in the same frame as the zone's picture.
// Lost ground: they stand still and turn amber (the zone says «ціль втрачено»). Put it over the video item (a
// sibling, never inside a layered video: the layer's zoom would cut it); `video` is a VideoOutput (fit or fill: its
// contentRect) or the setup screen's photo, `zoom` its wheel zoom (VideoZoom) or null.
Item {
 id: root
 property Item video: null
 property Item zoom: null
 readonly property var tracker: typeof zoneTracker !== "undefined" && zoneTracker ? zoneTracker : null
 readonly property var shown: tracker ? tracker.shown : ({})
 readonly property bool lost: tracker !== null && tracker.lost === true
 property color colour: "#9cf0b4"
 property color lostColour: "#ffb84d"
 x: video ? video.x : 0
 y: video ? video.y : 0
 width: video ? video.width : 0
 height: video ? video.height : 0
 clip: true
 // the station's zone window is open, or the camera lays the zone into the video itself (camera_zone; not while
 // swapped: the main picture is the zone then)
 readonly property bool cameraShows: typeof cameraZone !== "undefined" && cameraZone !== null && cameraZone.showing === true
                                     && cameraZone.swapped !== true
 visible: video !== null && video.visible && typeof extraWindows !== "undefined"
          && (extraWindows.zoneOpen === true || cameraShows) && shown.valid === true && box.width > 0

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
 // The zone's part of the frame, in this item's pixels, after the main video's own wheel zoom.
 readonly property rect box: {
  var f = frame
  if (!(shown.valid === true) || f.width <= 0 || width <= 0 || height <= 0) return Qt.rect(0, 0, 0, 0)
  var x0 = f.x + shown.x * f.width, y0 = f.y + shown.y * f.height
  var x1 = x0 + shown.w * f.width, y1 = y0 + shown.h * f.height
  if (zoom && zoom.factor > 1.0001) {
   var z = zoom.factor, rx = zoom.rx * width, ry = zoom.ry * height
   x0 = (x0 - rx) * z; x1 = (x1 - rx) * z; y0 = (y0 - ry) * z; y1 = (y1 - ry) * z
  }
  return Qt.rect(x0, y0, x1 - x0, y1 - y0)
 }
 readonly property real arm: Math.max(8, Math.min(26, Math.min(box.width, box.height) * 0.22))
 readonly property real thick: 2

 Repeater {
  model: 4
  Item {
   objectName: "zoneBracket" + index
   readonly property bool atRight: index === 1 || index === 3
   readonly property bool atBottom: index >= 2
   x: atRight ? root.box.x + root.box.width - root.arm : root.box.x
   y: atBottom ? root.box.y + root.box.height - root.arm : root.box.y
   width: root.arm; height: root.arm
   opacity: 0.75
   Rectangle { // along
    x: 0; width: root.arm; height: root.thick
    y: parent.atBottom ? root.arm - root.thick : 0
    color: root.lost ? root.lostColour : root.colour
   }
   Rectangle { // across
    y: 0; height: root.arm; width: root.thick
    x: parent.atRight ? root.arm - root.thick : 0
    color: root.lost ? root.lostColour : root.colour
   }
  }
 }
}
