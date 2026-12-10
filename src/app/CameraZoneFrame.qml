import QtQuick

// The camera's own zone window (camera_zone, owner 2026-12-10) while the OSD is arranged: a light frame where the
// camera lays the window into its picture, dragged like the OSD elements; the camera keeps that place (it still
// moves the window aside by itself when it would cover the target). The window itself is in the video: nothing is
// drawn here otherwise. Put it over the video item, as ZoneBrackets; `video` is the main VideoOutput, `zoom` its
// wheel zoom.
Item {
 id: root
 property Item video: null
 property Item zoom: null
 property bool editing: false
 readonly property var model: typeof cameraZone !== "undefined" && cameraZone ? cameraZone : null
 readonly property var win: model ? model.window : ({})
 x: video ? video.x : 0
 y: video ? video.y : 0
 width: video ? video.width : 0
 height: video ? video.height : 0
 visible: editing && video !== null && video.visible && model !== null && model.showing === true && win.valid === true
          && frame.width > 0

 readonly property rect frame: {
  var v = video
  if (!v) return Qt.rect(0, 0, 0, 0)
  if (v.contentRect !== undefined && v.contentRect.width > 0) return v.contentRect
  return Qt.rect(0, 0, v.width, v.height)
 }
 // Frame fractions ↔ this item's pixels, after the main video's own wheel zoom.
 function toItem(fx, fy) {
  var px = frame.x + fx * frame.width, py = frame.y + fy * frame.height
  if (zoom && zoom.factor > 1.0001) {
   px = (px - zoom.rx * width) * zoom.factor
   py = (py - zoom.ry * height) * zoom.factor
  }
  return Qt.point(px, py)
 }
 function toFrame(px, py) {
  if (zoom && zoom.factor > 1.0001) {
   px = px / zoom.factor + zoom.rx * width
   py = py / zoom.factor + zoom.ry * height
  }
  return Qt.point((px - frame.x) / frame.width, (py - frame.y) / frame.height)
 }
 readonly property real k: zoom && zoom.factor > 1.0001 ? zoom.factor : 1
 property bool moving: false
 property point movingAt: Qt.point(0, 0)
 readonly property point at: moving ? movingAt : toItem(win.x || 0, win.y || 0)

 Rectangle {
  objectName: "cameraZoneFrame"
  x: root.at.x
  y: root.at.y
  width: (root.win.w || 0) * root.frame.width * root.k
  height: (root.win.h || 0) * root.frame.height * root.k
  color: drag.containsMouse || root.moving ? "#3380c5ff" : "#1a80c5ff"
  border.color: "#80c5ff"; border.width: 1; radius: 3
  Text {
   anchors.centerIn: parent
   text: "Зона"
   color: "#e6f2ff"; font.pixelSize: 13; font.bold: true
   style: Text.Outline; styleColor: "#80000000"
  }
  MouseArea {
   id: drag
   anchors.fill: parent
   hoverEnabled: true
   cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
   property real offsetX: 0
   property real offsetY: 0
   onPressed: function(event) {
    offsetX = event.x; offsetY = event.y
    root.movingAt = root.toItem(root.win.x, root.win.y)
    root.moving = true
   }
   onPositionChanged: function(event) {
    if (!pressed) return
    var p = mapToItem(root, event.x, event.y)
    root.movingAt = Qt.point(p.x - offsetX, p.y - offsetY)
   }
   onReleased: {
    var f = root.toFrame(root.movingAt.x, root.movingAt.y)
    var maxX = 1 - (root.win.w || 0), maxY = 1 - (root.win.h || 0)
    root.model.setFree(Math.max(0, Math.min(maxX, f.x)), Math.max(0, Math.min(maxY, f.y)))
    root.moving = false
   }
   onCanceled: root.moving = false
  }
 }
}
