import QtQuick

// The delay to the drone in each of the last seconds (1 minute), newest on the right.
// Green up to 100 ms, yellow 100–200 ms, red over 200 ms; a second without an answer is a full red bar.
Item {
 Theme { id: theme }
 id: root
 property var values: []   // ms, -1 no answer, null not known yet
 property int slots: Math.max(10, Math.min(60, Math.floor((width - 4) / 2)))
 readonly property var shown: values.length > slots ? values.slice(values.length - slots) : values
 readonly property real peak: {
  var top = 150
  for (var i = 0; i < shown.length; i++) if (shown[i] !== null && shown[i] >= 0) top = Math.max(top, Number(shown[i]))
  return top
 }
 function colorFor(ms) { return ms < 0 || ms > 200 ? theme.bad : (ms > 100 ? theme.warn : theme.ok) }
 implicitWidth: 120
 implicitHeight: 22

 Rectangle { anchors.fill: parent; color: theme.surface2; radius: 3 }
 Row {
  anchors.fill: parent
  anchors.margins: 2
  spacing: 0
  Repeater {
   model: root.slots
   Item {
    readonly property int offset: index - (root.slots - root.shown.length)
    readonly property var value: offset >= 0 ? root.shown[offset] : null
    width: (root.width - 4) / root.slots
    height: root.height - 4
    Rectangle {
     visible: value !== null && value !== undefined
     anchors.bottom: parent.bottom
     anchors.horizontalCenter: parent.horizontalCenter
     width: Math.max(1, parent.width - 1)
     height: value < 0 ? parent.height : Math.max(2, parent.height * value / root.peak)
     color: root.colorFor(value)
     opacity: value < 0 ? 0.75 : 1
    }
   }
  }
 }
}
