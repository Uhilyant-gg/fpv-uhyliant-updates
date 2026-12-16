import QtQuick

// The outline of a floating window over the video (owner 2026-12-16): a soft shadow separates it from the picture
// behind; a thin line shows only while the window is unlocked and under the mouse (or dragged), and fades 2 s after
// the mouse left. Fill the window with it.
Item {
 id: root
 property bool locked: true
 property bool active: false     // the mouse is over the window, or drags it
 property string prefix: ""      // the line's objectName: prefix + "Border"
 property bool lit: false
 onActiveChanged: if (active) { fade.stop(); lit = true } else fade.restart()
 Component.onCompleted: lit = active
 Timer { id: fade; interval: 2000; onTriggered: root.lit = false }

 Repeater { // the shadow: rings outside the window, weaker outwards
  model: 5
  Rectangle {
   anchors.fill: parent
   anchors.margins: -(index + 1)
   radius: index + 1
   color: "transparent"
   border.width: 1
   border.color: Qt.rgba(0, 0, 0, 0.3 * (1 - index / 5))
  }
 }
 Rectangle {
  objectName: root.prefix + "Border"
  anchors.fill: parent
  color: "transparent"
  border.width: 1
  border.color: "#b3ffffff"
  visible: opacity > 0
  opacity: !root.locked && root.lit ? 1 : 0
  Behavior on opacity { NumberAnimation { duration: 250 } }
 }
}
