import QtQuick
import QtQuick.Layouts

// A state shown as colour + icon + word (never colour alone): ready / attention / problem / unknown.
// `label` replaces the default word when a more precise one is known ("Немає даних", "Шукаю…").
Rectangle {
 id: root
 property string level: "unknown"
 property string label: ""
 property bool compact: false
 property bool onVideo: false
 Theme { id: theme }
 readonly property color tone: onVideo
  ? (theme.normalize(level) === "ready" ? theme.overlayOk : (theme.normalize(level) === "problem" ? theme.overlayBad : (theme.normalize(level) === "attention" ? theme.overlayWarn : theme.overlayDim)))
  : theme.stateColor(level)
 implicitHeight: compact ? 26 : 30
 implicitWidth: row.implicitWidth + (compact ? 14 : 18)
 radius: height / 2
 color: onVideo ? theme.overlay : theme.stateTint(level)
 border.color: root.tone
 border.width: 1
 Accessible.name: (label || theme.stateWord(level))
 RowLayout {
  id: row
  anchors.centerIn: parent
  spacing: 6
  Text {
   objectName: "statusChipIcon"
   text: theme.stateIcon(root.level)
   color: root.tone
   font.pixelSize: root.compact ? 12 : 14
   font.bold: true
  }
  Text {
   objectName: "statusChipLabel"
   text: root.label || theme.stateWord(root.level)
   color: root.onVideo ? theme.overlayText : theme.text
   font.pixelSize: root.compact ? 12 : 13
   font.bold: true
  }
 }
}
