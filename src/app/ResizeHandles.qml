import QtQuick

// The edges and corners of an unlocked flight-screen window (owner 2026-12-16): any of the eight resizes it into any
// shape. Only the video windows, the map and the target zoom window have them; the data windows are not resizable.
// Fill the window with it; the owner answers `started` / `dragged` / `finished`. dx, dy are how far the mouse went,
// in `space`'s pixels; left … bottom say which edges move with it. Invisible (locked) it takes nothing.
Item {
 id: root
 property Item space: null          // the pixels the drag is measured in (the window itself moves under the mouse)
 property string prefix: ""         // objectName of a handle: prefix + "-l", "-tr"…
 property bool marks: false         // small corner marks: these edges can be dragged now
 property int thickness: 8
 property int corner: 18
 readonly property alias pressed: mem.pressed
 readonly property alias side: mem.side   // the edges being dragged ("l", "br"…)
 property bool shift: false               // Shift held: keep the free shape
 signal started()
 signal dragged(real dx, real dy, bool left, bool top, bool right, bool bottom)
 signal finished()

 QtObject { id: mem; property bool pressed: false; property point grab; property string side: "" }

 component Handle: MouseArea {
  property string side: ""
  objectName: root.prefix + "-" + side
  preventStealing: true
  cursorShape: side === "l" || side === "r" ? Qt.SizeHorCursor
             : side === "t" || side === "b" ? Qt.SizeVerCursor
             : side === "tl" || side === "br" ? Qt.SizeFDiagCursor : Qt.SizeBDiagCursor
  onPressed: function(mouse) {
   mem.grab = mapToItem(root.space, mouse.x, mouse.y); mem.side = side
   root.shift = (mouse.modifiers & Qt.ShiftModifier) !== 0
   mem.pressed = true; root.started()
  }
  onPositionChanged: function(mouse) {
   var p = mapToItem(root.space, mouse.x, mouse.y)
   root.shift = (mouse.modifiers & Qt.ShiftModifier) !== 0
   root.dragged(p.x - mem.grab.x, p.y - mem.grab.y,
                side.indexOf("l") >= 0, side.indexOf("t") >= 0, side.indexOf("r") >= 0, side.indexOf("b") >= 0)
  }
  onReleased: function(mouse) { root.shift = (mouse.modifiers & Qt.ShiftModifier) !== 0; mem.pressed = false; root.finished() }
  onCanceled: { mem.pressed = false; root.finished() }
 }

 Handle { side: "l"; x: 0; y: root.corner; width: root.thickness; height: parent.height - 2 * root.corner }
 Handle { side: "r"; x: parent.width - width; y: root.corner; width: root.thickness; height: parent.height - 2 * root.corner }
 Handle { side: "t"; x: root.corner; y: 0; width: parent.width - 2 * root.corner; height: root.thickness }
 Handle { side: "b"; x: root.corner; y: parent.height - height; width: parent.width - 2 * root.corner; height: root.thickness }
 Handle { side: "tl"; width: root.corner; height: root.corner }
 Handle { side: "tr"; x: parent.width - width; width: root.corner; height: root.corner }
 Handle { side: "bl"; y: parent.height - height; width: root.corner; height: root.corner }
 Handle { side: "br"; x: parent.width - width; y: parent.height - height; width: root.corner; height: root.corner }

 Repeater { // the corner marks: an L in each corner
  model: root.marks ? 4 : 0
  Item {
   readonly property bool onRight: index % 2 === 1
   readonly property bool below: index >= 2
   x: onRight ? root.width - 14 : 2
   y: below ? root.height - 14 : 2
   width: 12; height: 12
   Rectangle { width: 12; height: 3; y: parent.below ? 9 : 0; color: "#f4f7fb" }
   Rectangle { width: 3; height: 12; x: parent.onRight ? 9 : 0; color: "#f4f7fb" }
  }
 }
}
