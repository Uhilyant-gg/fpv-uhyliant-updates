import QtQuick

// The camera's own zone window (camera_zone, owner 2026-12-10). The window itself is in the video: nothing is drawn
// here in flight, only its input: the mouse wheel over it changes the zone's zoom, a left click on it releases the
// target (the window closes). While the OSD is arranged: a light frame where the camera lays the window, dragged like
// the OSD elements and dropped into the nearest of the 4 corners, flush against the edges (no free place, no gap).
// The camera keeps that corner and never moves the window by itself. Put it over the video item, as ZoneBrackets;
// `video` is the main VideoOutput, `zoom` its wheel zoom.
// The zone's state on its window (owner 2026-12-10), on the screen only (this item is outside recordComposite: never in
// the recording or the broadcast): the zoom «×4» (+ «авто») in its corner; the target lost: an amber frame and
// «ціль втрачено · шукаю…» while the station searches the frame for it.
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
 visible: video !== null && video.visible && model !== null && model.showing === true && win.valid === true
          && frame.width > 0 && (editing || model.active === true)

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
 // Where a drop at (fx, fy) (the window's top-left, frame fractions) lands: the corner its middle is nearest to,
 // flush against both edges ({x, y, place}: place "tl"/"tr"/"bl"/"br").
 function landing(fx, fy) {
  var w = win.w || 0, h = win.h || 0
  var left = fx + w / 2 < 0.5, top = fy + h / 2 < 0.5
  return { x: left ? 0 : Math.max(0, 1 - w), y: top ? 0 : Math.max(0, 1 - h), place: (top ? "t" : "b") + (left ? "l" : "r") }
 }
 property bool moving: false
 property point movingAt: Qt.point(0, 0)
 readonly property point at: moving ? movingAt : toItem(win.x || 0, win.y || 0)

 Rectangle {
  objectName: "cameraZoneFrame"
  x: root.at.x
  y: root.at.y
  width: (root.win.w || 0) * root.frame.width * root.k
  height: (root.win.h || 0) * root.frame.height * root.k
  color: !root.editing ? "transparent" : drag.containsMouse || root.moving ? "#3380c5ff" : "#1a80c5ff"
  border.color: "#80c5ff"; border.width: root.editing ? 1 : 0; radius: root.editing ? 3 : 0
  // In flight: the wheel zooms the zone, a left click on it releases the target (owner 2026-12-11).
  MouseArea {
   objectName: "cameraZoneInput"
   anchors.fill: parent
   enabled: !root.editing
   acceptedButtons: Qt.LeftButton
   onClicked: root.model.clearTarget()
   // Every notch counts (drone test 2.1.13: fast scrolling lost steps): the turn is added up, each whole notch is one
   // step (a fine wheel or a touchpad sends parts of one), several at once go as one call.
   property real wheelSum: 0
   onWheel: function(wheel) {
    wheelSum += wheel.angleDelta.y !== 0 ? wheel.angleDelta.y / 120 : wheel.pixelDelta.y / 60
    var steps = wheelSum > 0 ? Math.floor(wheelSum) : Math.ceil(wheelSum)
    if (steps !== 0) {
     wheelSum -= steps
     root.model.zoomBy(steps)
    }
    wheel.accepted = true
   }
  }
  // The target is lost and searched for: an amber frame round the window, the window stays on its last place.
  Rectangle {
   objectName: "cameraZoneSearching"
   anchors.fill: parent
   visible: !root.editing && root.model !== null && root.model.searching === true
   color: "transparent"
   border.color: "#ffb84d"; border.width: 2
   Rectangle { // a dark plate: readable on any ground
    anchors.horizontalCenter: parent.horizontalCenter
    anchors.bottom: parent.bottom; anchors.bottomMargin: 6
    width: Math.min(parent.width - 12, lostText.implicitWidth + 14); height: lostText.implicitHeight + 6
    radius: 4; color: "#a6000000"
    Text {
     id: lostText
     anchors.centerIn: parent
     width: parent.width - 14
     horizontalAlignment: Text.AlignHCenter
     elide: Text.ElideRight
     text: root.model !== null && root.model.outside === true ? "ціль за кадром" : "ціль втрачено · шукаю…"
     color: "#ffb84d"; font.pixelSize: 14; font.bold: true
    }
   }
  }
  // The window's zoom, small in its top-left corner.
  Rectangle {
   objectName: "cameraZoneZoom"
   readonly property string text: zoomText.text
   visible: !root.editing && root.model !== null && (root.model.zoomText || "") !== ""
   x: 6; y: 6
   width: zoomText.implicitWidth + 12; height: zoomText.implicitHeight + 4
   radius: 4; color: "#8c000000"
   Text {
    id: zoomText
    anchors.centerIn: parent
    text: root.model ? (root.model.zoomText || "") + (root.model.autoZoomNow === true ? " авто" : "") : ""
    color: root.model && root.model.searching === true ? "#ffb84d" : "#e6f2ff"
    font.pixelSize: 13; font.bold: true
   }
  }
  Text {
   visible: root.editing
   anchors.centerIn: parent
   text: "Зона"
   color: "#e6f2ff"; font.pixelSize: 13; font.bold: true
   style: Text.Outline; styleColor: "#80000000"
  }
  MouseArea {
   id: drag
   anchors.fill: parent
   enabled: root.editing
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
    var f = root.toFrame(p.x - offsetX, p.y - offsetY)
    var l = root.landing(f.x, f.y)  // shown where it will land: the nearest corner, flush
    root.movingAt = root.toItem(l.x, l.y)
   }
   onReleased: {
    var f = root.toFrame(root.movingAt.x, root.movingAt.y)
    var l = root.landing(f.x, f.y)
    root.model.setPlace(l.place)
    root.moving = false
   }
   onCanceled: root.moving = false
  }
 }
}
