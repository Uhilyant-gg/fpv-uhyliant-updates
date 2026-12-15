import QtQuick

// The station's logo over the video (owner 2026-12-09, osd_logo.py): in a free corner by itself — never over the
// station's tiles (overlay) or the controller's OSD (fc.busy) — or where the pilot dragged it while arranging the
// OSD; its size is a share of the area's width. Lies in its parent's whole area.
Item {
 id: logo
 property var model: typeof osdLogo !== "undefined" ? osdLogo : null
 property Item overlay: null
 property var fc: null
 property bool editing: false
 // A copy (the recording / broadcast picture) follows the screen's own logo exactly.
 property Item follow: null
 readonly property real areaW: parent ? parent.width : 0
 readonly property real areaH: parent ? parent.height : 0
 readonly property real margin: Math.min(areaW * 0.03, 24)
 property bool moving: false
 property real movingX: 0
 property real movingY: 0
 property var spot: [0, 0]
 readonly property bool present: model !== null && model.present === true
 width: follow ? follow.width : (present ? Math.round(areaW * model.size) : 0)
 height: follow ? follow.height : (present ? Math.round(width * model.aspect) : 0)
 x: follow ? follow.x : (moving ? movingX : (present && model.position ? Math.max(0, Math.min(areaW - width, areaW * model.position[0] / 100)) : spot[0]))
 y: follow ? follow.y : (moving ? movingY : (present && model.position ? Math.max(0, Math.min(areaH - height, areaH * model.position[1] / 100)) : spot[1]))
 opacity: present ? model.opacity : 0

 function hits(r, item) {
  return r.x < item.x + item.width && r.x + r.w > item.x && r.y < item.y + item.height && r.y + r.h > item.y
 }
 function free(r) {
  if (overlay) {
   for (var i = 0; i < overlay.children.length; i++) {
    var tile = overlay.children[i]
    if ((tile.objectName || "").indexOf("osd-") === 0 && tile.visible && tile.width > 0 && logo.hits(r, tile)) return false
   }
  }
  if (fc && fc.active === true && areaW > 0 && areaH > 0 && fc.busy(r.x / areaW, r.y / areaH, (r.x + r.w) / areaW, (r.y + r.h) / areaH)) return false
  return true
 }
 // The first free corner: bottom-right, top-right, bottom-left, top-left; none free — bottom-right.
 function findSpot() {
  if (follow || !present || areaW <= 0) return
  var w = width, h = height, m = margin
  var corners = [[areaW - w - m, areaH - h - m], [areaW - w - m, m], [m, areaH - h - m], [m, m]]
  for (var i = 0; i < corners.length; i++) {
   if (free({x: corners[i][0], y: corners[i][1], w: w, h: h})) { spot = corners[i]; return }
  }
  spot = corners[0]
 }
 onWidthChanged: findSpot()
 onAreaHChanged: findSpot()
 onPresentChanged: findSpot()
 Timer { interval: 1000; repeat: true; running: logo.present && !logo.follow && !(logo.model && logo.model.position); onTriggered: logo.findSpot() }

 Image {
  objectName: "osdLogoPicture"
  anchors.fill: parent
  source: logo.present ? logo.model.source : ""
  fillMode: Image.PreserveAspectFit
  smooth: true
  mipmap: true
  asynchronous: false
 }
 // While arranging: dragged like the OSD elements, a light frame shows it.
 Rectangle {
  anchors.fill: parent
  visible: logo.editing
  color: mouse.containsMouse || logo.moving ? "#3380c5ff" : "transparent"
  border.color: "#80c5ff"; border.width: 1; radius: 3
 }
 MouseArea {
  id: mouse
  anchors.fill: parent
  enabled: logo.editing && !logo.follow
  visible: enabled  // in flight no hand cursor over the logo
  hoverEnabled: true
  cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
  property real offsetX: 0
  property real offsetY: 0
  onPressed: function(event) { offsetX = event.x; offsetY = event.y; logo.movingX = logo.x; logo.movingY = logo.y; logo.moving = true }
  onPositionChanged: function(event) {
   if (!pressed) return
   var point = mapToItem(logo.parent, event.x, event.y)
   logo.movingX = Math.max(0, Math.min(logo.areaW - logo.width, point.x - offsetX))
   logo.movingY = Math.max(0, Math.min(logo.areaH - logo.height, point.y - offsetY))
  }
  onReleased: {
   if (logo.areaW > 0 && logo.areaH > 0)
    logo.model.setPosition(Math.round(logo.movingX * 10000 / logo.areaW) / 100, Math.round(logo.movingY * 10000 / logo.areaH) / 100)
   logo.moving = false
  }
  onCanceled: logo.moving = false
 }
}
