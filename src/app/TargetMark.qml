import QtQuick

// The held target's mark, `side` px square, in one of the pilot's shapes (owner 2026-12-11, targetLook.shape):
// corners (four thin corner marks, arms 15 % of the side), frame (a thin square), circle, cross (a small plus with a gap
// in the middle: the target itself stays visible), dot. Thin lines with a faint dark edge (readable on any ground),
// nothing filled but the dot. Drawn by ZoneBrackets on the video and by the «Захват цілі» ⚙ as its preview.
Item {
 id: root
 property string shape: "corners"
 property real side: 14
 property color tint: "#9cf0b4"
 property real markOpacity: 0.6
 readonly property real thick: 1.5
 readonly property color edge: "#66000000"
 readonly property real arm: Math.max(4, side * 0.15)
 width: side
 height: side

 // corners: └ ┘ ┌ ┐
 Repeater {
  model: root.shape === "corners" ? 4 : 0
  Item {
   objectName: "zoneBracket" + index
   readonly property bool atRight: index === 1 || index === 3
   readonly property bool atBottom: index >= 2
   x: atRight ? root.side - root.arm : 0
   y: atBottom ? root.side - root.arm : 0
   width: root.arm; height: root.arm
   opacity: root.markOpacity
   Rectangle { // along: a faint dark edge under the mark
    x: -0.5; width: root.arm + 1; height: root.thick + 1
    y: (parent.atBottom ? root.arm - root.thick : 0) - 0.5
    color: root.edge
   }
   Rectangle { // across
    y: -0.5; height: root.arm + 1; width: root.thick + 1
    x: (parent.atRight ? root.arm - root.thick : 0) - 0.5
    color: root.edge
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
 // frame / circle: a thin outline over a slightly wider dark one
 Item {
  objectName: "targetMarkOutline"
  visible: root.shape === "frame" || root.shape === "circle"
  anchors.fill: parent
  opacity: root.markOpacity
  Rectangle {
   anchors.fill: parent; anchors.margins: -0.5
   color: "transparent"; radius: root.shape === "circle" ? width / 2 : 0
   border.color: root.edge; border.width: root.thick + 1
  }
  Rectangle {
   anchors.fill: parent
   color: "transparent"; radius: root.shape === "circle" ? width / 2 : 0
   border.color: root.tint; border.width: root.thick
  }
 }
 // cross: four short arms round an empty middle
 Repeater {
  model: root.shape === "cross" ? 4 : 0
  Item {
   objectName: "targetMarkCross" + index
   readonly property bool across: index < 2
   readonly property real len: root.side * 0.35
   readonly property real at: index % 2 === 0 ? 0 : root.side - len
   x: across ? at : (root.side - root.thick) / 2
   y: across ? (root.side - root.thick) / 2 : at
   width: across ? len : root.thick
   height: across ? root.thick : len
   opacity: root.markOpacity
   Rectangle { anchors.fill: parent; anchors.margins: -0.5; color: root.edge }
   Rectangle { anchors.fill: parent; color: root.tint }
  }
 }
 // dot: a small filled circle in the middle
 Rectangle {
  objectName: "targetMarkDot"
  visible: root.shape === "dot"
  readonly property real d: Math.max(4, root.side * 0.3)
  x: (root.side - d) / 2; y: (root.side - d) / 2
  width: d; height: d; radius: d / 2
  color: root.tint
  border.color: root.edge; border.width: 1
  opacity: root.markOpacity
 }
}
